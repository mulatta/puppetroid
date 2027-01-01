import asyncio
import logging
import mimetypes
import os
import re
import sys
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

from agent.context_references import inert_references
from agent.secret_scope import is_multiplex_active
from gateway.config import Platform, PlatformConfig
from gateway.delivery_ledger import FLOOD_MARKER, RECONNECTED_MARKER, RECOVERED_MARKER
from gateway.platforms._shared import extra_or_secret
from gateway.platforms.base import (
    BasePlatformAdapter,
    SendResult,
    cache_image_from_bytes_async,
    validate_inbound_media_size,
)
from gateway.platforms.event import (
    MessageEvent,
    MessageType,
    clean_attachment_filename,
)
from gateway.session import SessionSource
from gateway.session_context import get_session_env
from gateway.session_ingress import executing_admission
from hermes_cli.config import load_config_readonly
from persistence import SessionId
from persistence.conversation.messages import (
    TranscriptRead,
    TranscriptRow,
    TranscriptView,
)
from persistence_assembly import Persistence, open_persistence, profile_scope
from plugins.plugin_storage import plugin_data_dir
from utils import fast_safe_load

from .client import (
    Client,
    Cursor,
    Ended,
    File,
    Inbound,
    Lost,
    Names,
    NoFile,
    Outbound,
    Position,
    Refused,
    Replies,
    Reply,
    SentFile,
    Shelf,
    Unreachable,
    finish,
    follow,
    made_ms,
)
from .gate import is_on, read_gate, read_length, read_limit
from .pieces import end, split
from .room import (
    NAME,
    OWN_MARK,
    REST_MISSING,
    SENT_FILES,
    CallId,
    Heard,
    Said,
    Stretch,
    line,
    speaker,
    tell,
    unforged,
)
from .text import plain

log = logging.getLogger(__name__)

NO_ANSWER = "the {label} adapter did not answer: timed out"
REFUSED = "the {label} adapter refused the message: {error}"
ONLY_TEXT = "{label} takes only text from outside the running gateway, and no file"
FILE_NOT_TAKEN = "the {label} adapter did not take the file: {error}"
HERMES_POSTS_NO_NOTICE = {"failure_notice_sent": True}
NOTICES = {
    "notice_not_arrived": "Your {time} reply did not arrive ({reason}).",
    "notice_cut_off": 'Your {time} reply was cut off after: "{quote}" ({reason}).',
    "notice_not_known": (
        'Your {time} reply may not have arrived in full. Last confirmed: "{quote}"'
    ),
}
FILE_NOT_ARRIVED = 'The file "{name}" of your {time} reply did not arrive ({reason}).'
FILE_NOT_KNOWN = 'The file "{name}" of your {time} reply may not have arrived.'
PLACE = re.compile(r"\{(time|quote|reason|name)\}")
QUOTE = 40
LONGEST = 10_000
READ_ROOM_S = 5.0
UNDER_WAY_S = 5.0
ROWS = 200
CALLS = 256
ANSWERS = 500
QUESTION = re.compile(f"{NAME}:([^:]*):")
TAKEN = (
    "chat %s has the alias %s, by which Hermes knows chat %s. Hermes knows it by its ID"
    " until it gets another alias"
)
KINDS = {
    "photo": (MessageType.PHOTO, "a photo", "picture"),
    "photos": (MessageType.PHOTO, "{count} photos", "pictures"),
    "video": (MessageType.VIDEO, "a video", "video"),
    "emoticon": (MessageType.STICKER, "an emoticon", "picture"),
}
OFFERED = {
    "image": (MessageType.PHOTO, "a picture", "picture"),
    "video": (MessageType.VIDEO, "a video", "video"),
}
A_FILE = (MessageType.DOCUMENT, "a file", "file")
SENT = "[The user sent {sent}.{rest}]"
NOT_PASSED_ON = " {label} passed on only this notice, not the {noun}."
NOT_ARRIVED = " The {noun}{name} did not arrive: {why}."
ONE_NOT_ARRIVED = "[{noun} {place} of {count}{name} did not arrive: {why}.]"
NOT_LOADED = "it could not be loaded"
NOT_READY = "it is not ready"
WHY = {
    "too_large": "it is too large",
    "unsupported_type": "its type is not supported",
    "evicted": "the adapter no longer keeps it",
    "not_carried": "this channel reports that it came but cannot fetch it",
}
UNREADABLE = "it could not be read from the phone"
NOT_READ = "cannot read what a group said, so the model gets it at its next turn: %s"
CUT = "[{label} cut this message off here. The rest did not arrive.]"
HINT = "You are chatting through {label}, which shows plain text only. Do not use Markdown."
FILE_HINT = (
    " To send a file, put `MEDIA:/absolute/path` on a line of its own in your answer."
)


@dataclass(frozen=True, slots=True)
class Channel:
    name: str
    label: str
    max_message_length: int | None
    sends_files: bool

    @property
    def hint(self) -> str:
        hint = HINT.format(label=self.label)
        return hint + FILE_HINT if self.sends_files else hint

    def variable(self, key: str) -> str:
        return f"{self.name.upper().replace('-', '_')}_{key.upper()}"


def read_channel(manifest: Path) -> Channel:
    read = fast_safe_load(manifest.read_text())
    return Channel(
        str(read["name"]),
        str(read["label"]),
        read_length(read.get("max_message_length"), None),
        read.get("sends_files") is True,
    )


CHANNEL = read_channel(Path(__file__).with_name("plugin.yaml"))


@dataclass(frozen=True, slots=True)
class Room:
    replies: Replies
    chat_id: str
    store: str
    say: Callable[[Lost], str]


# Hermes imports the plugin once for each profile, and a routed chat is answered by another profile's copy.
SHARED = vars(
    sys.modules.setdefault("puppetroid_rooms", ModuleType("puppetroid_rooms"))
)
ROOMS: dict[tuple[str, ...], Room] = SHARED.setdefault("rooms", {})
UNSETTLED: dict[tuple[str, int], str] = SHARED.setdefault("unsettled", {})


class Call(MessageEvent):
    def absorb_turn_input(self, other: MessageEvent) -> None:
        super().absorb_turn_input(other)
        mine, joined = CallId.read(self.message_id), CallId.read(other.message_id)
        if mine is not None and joined is not None:
            self.message_id = str(mine.joined(joined))
            self.raw_message = other.raw_message


@dataclass(frozen=True, slots=True)
class Brought:
    stretch: Stretch | None
    retried: Callable[[SessionSource], Awaitable[CallId | None]]


@dataclass(frozen=True, slots=True)
class Asked:
    session_key: str
    at: float


ASKED: ContextVar[tuple[str, str]] = ContextVar("asked", default=("", ""))


class ChatAdapter(BasePlatformAdapter):
    SUPPORTS_MESSAGE_EDITING = False
    serial_receive_loop = True
    splits_long_messages = True

    def __init__(self, config: PlatformConfig) -> None:
        super().__init__(config, Platform(CHANNEL.name))
        self._client = Client(_url(config), _token(config))
        data = plugin_data_dir(CHANNEL.name)
        self._cursor = Cursor(data / "seq")
        self._outbound = Outbound(
            self._client,
            (RECONNECTED_MARKER, FLOOD_MARKER, RECOVERED_MARKER),
            _cutting(config),
            _quote,
            self._cursor.read().generation,
        )
        self._replies = Replies(data / "replies", self._client)
        self._notices = {key: _notice(config, key) for key in NOTICES}
        self._names = Names(data / "names")
        self._gate = read_gate(
            _setting(config, "require_mention"),
            _setting(config, "mention_patterns"),
            _setting(config, "free_response_chats"),
        )
        self._shares_session = is_on(_setting(config, "group_shared_session"))
        self._backfill = read_limit(
            _setting(config, "history_backfill"),
            _setting(config, "history_backfill_limit"),
        )
        self._answers = Shelf(data / "answers", ANSWERS)
        self._asked: dict[int, Asked] = {}
        self._following: asyncio.Task[None] | None = None
        self._told_mute = False
        self._told_taken: set[str] = set()
        self._names_fixed = False

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        with suppress(Unreachable, Refused):
            await self._fix_names()
        self._following = asyncio.create_task(
            follow(self._client, self._cursor, self._accept)
        )
        self._mark_connected()
        self._wire_plugin_handlers(None)
        return True

    async def disconnect(self) -> None:
        self._mark_disconnected()
        if self._following is not None:
            self._following.cancel()
            await asyncio.gather(self._following, return_exceptions=True)
            self._following = None

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SendResult:
        try:
            room = await self._room(chat_id)
            store = _store_of_question(chat_id, reply_to)
            asked = self._final_answer_to(reply_to, metadata)
            reply = await self._outbound.deliver(room, content, store)
        except (Unreachable, Refused) as e:
            return SendResult(success=False, error=_not_sent(e))
        await self._note(partial(self._replies.note, reply))
        if asked is not None:
            pieces = dict(zip(map(str, reply.items), reply.texts, strict=True))
            answer = asked | {"pieces": pieces}
            await self._note(partial(self._answers.put, reply.key, answer))
        return SendResult(success=True, message_id=str(reply.items[-1]))

    async def _note(self, write: Callable[[], None]) -> None:
        try:
            await finish(asyncio.to_thread(write))
        except OSError as e:
            log.warning(
                "cannot note a reply, so the model will not hear what becomes of it: %s",
                type(e).__name__,
            )

    async def send_image_file(
        self,
        chat_id: str,
        image_path: str,
        caption: str | None = None,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
        **_: Any,
    ) -> SendResult:
        return await self.send_document(
            chat_id, image_path, caption, None, reply_to, metadata
        )

    async def send_voice(
        self,
        chat_id: str,
        audio_path: str,
        caption: str | None = None,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
        **_: Any,
    ) -> SendResult:
        return await self.send_document(
            chat_id, audio_path, caption, None, reply_to, metadata
        )

    async def send_video(
        self,
        chat_id: str,
        video_path: str,
        caption: str | None = None,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
        **_: Any,
    ) -> SendResult:
        return await self.send_document(
            chat_id, video_path, caption, None, reply_to, metadata
        )

    async def send_document(
        self,
        chat_id: str,
        file_path: str,
        caption: str | None = None,
        file_name: str | None = None,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
        **_: Any,
    ) -> SendResult:
        result = await self._send_file(chat_id, Path(file_path), file_name, reply_to)
        if caption:
            await self.send(chat_id, caption, reply_to, metadata)
        return result

    async def _send_file(
        self, chat_id: str, path: Path, name: str | None, reply_to: str | None
    ) -> SendResult:
        try:
            room = await self._room(chat_id)
        except (Unreachable, Refused) as e:
            log.warning("cannot tell which chat a file is for: %s", e)
            return _file_not_sent(str(e))
        store = _store_of_question(chat_id, reply_to)
        sent = await self._outbound.deliver_file(room, path, name or path.name, store)
        if not sent.store:
            sent = replace(sent, store=self._cursor.read().generation)
        await self._note(partial(self._replies.note, sent))
        if isinstance(sent.item, Ended):
            return _file_not_sent(sent.item.reason or sent.item.state)
        return SendResult(success=True, message_id=str(sent.item))

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        try:
            chat = await self._client.chat(await self._room(chat_id))
        except (Unreachable, Refused):
            chat = None
        if chat is None:
            return {"name": chat_id, "type": "dm"}
        return {"name": chat.name, "type": _chat_type(chat.chat_kind)}

    async def _room(self, name: str) -> str:
        await self._fix_names()
        return self._names.room(name)

    async def _name(self, message: Inbound) -> str:
        await self._fix_names()
        if (alias := message.chat_alias) is None:
            return message.chat_id
        if alias not in self._names.rooms:
            self._names.give(alias, message.chat_id)
        if (room := self._names.rooms[alias]) == message.chat_id:
            return alias
        if alias not in self._told_taken:
            self._told_taken.add(alias)
            log.warning(TAKEN, message.chat_id, alias, room)
        return message.chat_id

    async def _fix_names(self) -> None:
        if self._names_fixed:
            return
        sources = [entry.origin for entry in self._session_store.list_sessions()]
        held = {s.chat_id for s in sources if s and s.platform == self.platform}
        for name in held - self._names.rooms.keys():
            if name[:1].isalpha():
                chat = await self._client.chat(name)
                self._names.give(name, chat.chat_id if chat else None)
        self._names_fixed = True

    async def _accept(self, message: Inbound, store: str) -> None:
        chat = await self._name(message)
        chat_type = _chat_type(message.chat_kind)
        if not self._gate.answers(chat, chat_type == "group", message.text):
            if self._gate.mute and not self._told_mute:
                self._told_mute = True
                log.warning(
                    "require_mention is on and mention_patterns holds no pattern, so a"
                    " group chat gets no answer unless free_response_chats lists it"
                )
            return
        is_group = chat_type == "group"
        call = CallId(store, frozenset({message.seq}))
        message_id = str(call) if is_group else f"{NAME}:{store}:{message.message_id}"
        source = self.build_source(
            chat_id=chat,
            chat_name=message.chat_name,
            chat_type=chat_type,
            user_id=_user_id(message, chat),
            user_name=_speaker(message) if is_group else message.sender,
            message_id=message_id,
        )
        source.shared_session = is_group and self._shares_session
        images, types, missing = [], [], {}
        for place, file in enumerate(message.files, 1):
            image = await self._image(file) if isinstance(file, File) else None
            if image is None:
                missing[place] = file
            else:
                images.append(image)
                types.append(file.mime)
        message_type, text = _told(message, missing)
        if message.truncated:
            text = f"{text}\n\n{CUT.format(label=CHANNEL.label)}"
        if is_group:
            text = unforged(text).replace(f"{NAME}:{store}:", f"{NAME} {store}:")
        room = CHANNEL.name, source.profile or "", chat
        say = partial(_said, self._notices)
        ROOMS[room] = Room(self._replies, message.chat_id, store, say)
        ASKED.set((chat, store))
        event = (Call if is_group else MessageEvent)(
            text=text,
            message_type=message_type,
            source=source,
            message_id=message_id,
            media_urls=images,
            media_types=types,
            timestamp=datetime.fromtimestamp(message.time_ms / 1000, UTC),
        )
        if is_group and self._is_verified(message, chat):
            stretch = None
            if self._backfill:
                stretch = await self._look_back(message, store, source)
            event.raw_message = Brought(stretch, partial(self._retried, store))
            self._note_asked(call, source, time.monotonic())
            given = self._source_session_key(source), message.seq
            UNSETTLED[given] = self._session(source)
        await self.handle_message(event)

    async def _look_back(
        self, message: Inbound, store: str, source: SessionSource
    ) -> Stretch | None:
        chat_id = message.chat_id
        try:
            async with asyncio.timeout(READ_ROOM_S):
                heard = await asyncio.to_thread(self._heard_until_now, source, store)
                newest = await self._client.newest(
                    chat_id,
                    self._backfill + 1,
                    lambda one: (
                        one.seq < message.seq
                        and one.seq not in heard.calls
                        and not self._is_left_out(one, source.chat_id)
                    ),
                )
                after = heard.until
                if len(newest) > self._backfill:
                    after = max(after, min(one.seq for one in newest) - 1)
                events = await self._client.between(
                    chat_id, Position(after, store), message.seq
                )
                answers = await asyncio.to_thread(self._answers.read)
        # Hermes raises what its database raises, and an error that escapes hands the message over again.
        except Exception as e:  # noqa: BLE001
            log.warning(NOT_READ, type(e).__name__)
            return None
        said = []
        for event in events:
            if isinstance(event, Inbound):
                if not self._is_left_out(event, source.chat_id):
                    is_verified = self._is_verified(event, source.chat_id)
                    told = line(_speaker(event), _summary(event), is_verified)
                    said.append(Said(event.seq, told))
            elif (item := event.item) is not None and item.state == "executed":
                answer = answers.get(item.client_key)
                if answer is not None and item.chat_id == chat_id:
                    told = line(OWN_MARK, answer["pieces"].get(str(item.id), ""))
                    asked = answer["session"], answer["question"]
                    said.append(Said(event.seq, told, *asked))
        return Stretch(after, tuple(said))

    def claim_admission_turn(
        self, event: MessageEvent, raw_message: object
    ) -> AbstractContextManager[None]:
        if not executing_admission.get():
            return nullcontext()
        try:
            if isinstance(raw_message, CallId):
                self._note_asked(raw_message, event.source, float("-inf"))
                self._name_again(event, raw_message)
            call = CallId.read(event.message_id)
            if call is not None:
                self._note_asked(call, event.source, float("-inf"))
            stretch = raw_message.stretch if isinstance(raw_message, Brought) else None
            if call is not None and stretch is not None:
                self._hand_over(event, call, stretch)
        # Hermes raises what its database raises, and an error that escapes ends the turn.
        except Exception as e:  # noqa: BLE001
            log.warning(NOT_READ, type(e).__name__)
        return nullcontext()

    async def _retried(self, store: str, source: SessionSource) -> CallId | None:
        retried = await asyncio.to_thread(self._last_turn, store, source)
        if retried is not None:
            self._note_asked(retried, source, time.monotonic())
        return retried

    def _last_turn(self, store: str, source: SessionSource) -> CallId | None:
        session = SessionId(self._session(source))
        with open_persistence(profile_scope(source.profile)) as db:
            plan = db.messages.plan_user_turn_rewind(session, -1)
            rows = db.messages.read_transcript(session)
        rewound = (row for row in rows if row.id >= plan.target_row_id)
        return Heard().and_rows(_heard_in(rewound), store).as_call(store)

    def _name_again(self, event: MessageEvent, retried: CallId) -> None:
        with open_persistence(profile_scope()) as db:
            heard = self._heard(db, self._session(event.source), retried.store)
        if not retried.seqs <= heard.calls:
            event.message_id = str(retried)

    def _hand_over(self, event: MessageEvent, call: CallId, stretch: Stretch) -> None:
        session = self._session(event.source)
        with open_persistence(profile_scope()) as db:
            heard = self._heard(db, session, call.store)
            waiting = db.admissions.list(session_id=session)
            heard = replace(heard, calls=heard.calls | call.seqs)
            unheard = stretch.unheard(heard, session)
            key = self._source_session_key(event.source)
            joined = _joined(db, key, call.store, unheard)
        under_way = self._under_way(event.source) | joined
        for one in waiting:
            if (queued := CallId.read(one.request_id)) and queued.store == call.store:
                under_way |= queued.seqs
        is_whole = stretch.after <= heard.until or len(unheard) > self._backfill
        if not is_whole or any(one.seq in under_way for one in unheard):
            return
        lines = [one.line for one in unheard[-self._backfill :]]
        told = inert_references(tell(lines, len(unheard) > len(lines)))
        event.channel_context = told or None
        event.message_id = str(replace(call, has_the_room=True))

    def _heard_until_now(self, source: SessionSource, store: str) -> Heard:
        with open_persistence(profile_scope(source.profile)) as db:
            return self._heard(db, self._session(source), store)

    def _heard(self, db: Persistence, session: str | None, store: str) -> Heard:
        heard, own = Heard(), None
        while session and not heard.until:
            seen = set()
            for rows in _pages(db, SessionId(session)):
                seen |= {(row.timestamp, _words(row.content)) for row in rows}
                known = (
                    row
                    for row in rows
                    if own is None or (row.timestamp, _words(row.content)) in own
                )
                heard = heard.and_rows(_heard_in(known), store)
                if heard.until:
                    break
            # Hermes copies the rows of a session into its branch without their IDs.
            own = seen if own is None else own
            record = db.sessions.get(SessionId(session)) if own else None
            session = record.parent_session_id if record is not None else None
        return heard

    def _session(self, source: SessionSource) -> str:
        key = self._source_session_key(source)
        return self._session_store.peek_session_id(key) or ""

    def _note_asked(self, call: CallId, source: SessionSource, at: float) -> None:
        asked = Asked(self._source_session_key(source), at)
        self._asked |= dict.fromkeys(call.seqs, asked)
        while len(self._asked) > CALLS:
            del self._asked[next(iter(self._asked))]

    def _under_way(self, source: SessionSource) -> set[int]:
        key, now = self._source_session_key(source), time.monotonic()
        return {
            seq
            for seq, asked in self._asked.items()
            if asked.session_key == key and now - asked.at < UNDER_WAY_S
        }

    def _final_answer_to(
        self, reply_to: str | None, metadata: Mapping[str, Any] | None
    ) -> dict[str, Any] | None:
        if not (metadata or {}).get("notify"):
            return None
        call = CallId.read(reply_to or get_session_env("HERMES_SESSION_MESSAGE_ID"))
        asked = self._asked.get(call.last) if call is not None else None
        if call is None or asked is None:
            return None
        session = self._session_store.peek_session_id(asked.session_key)
        return {"session": session, "question": call.last}

    def _is_left_out(self, message: Inbound, chat: str) -> bool:
        return message.is_from_owner or (
            MessageEvent(message.text).get_command() is not None
            and self._gate.answers(chat, True, message.text)
            and self._is_verified(message, chat)
        )

    def _is_verified(self, message: Inbound, chat: str) -> bool:
        user = _user_id(message, chat)
        return self._is_sender_authorized(user, "group", chat) is not False

    async def _image(self, file: File) -> str | None:
        try:
            if not file.mime.startswith("image/"):
                raise ValueError("the file is no picture")
            validate_inbound_media_size(file.size, media_type="image")
            data = await self._client.file(file.id)
            extension = mimetypes.guess_extension(file.mime) or ".jpg"
            return await finish(cache_image_from_bytes_async(data, extension))
        except (Unreachable, Refused, ValueError) as e:
            log.warning("could not load a picture: %s", type(e).__name__)
            return None


async def send_standalone(
    config: PlatformConfig,
    chat_id: str,
    message: str,
    *,
    thread_id: str | None = None,
    media_files: Sequence[tuple[str, bool]] | None = None,
    force_document: bool = False,
) -> dict[str, Any]:
    if media_files:
        return {"error": ONLY_TEXT.format(label=CHANNEL.label)}
    names = Names(plugin_data_dir(CHANNEL.name) / "names")
    outbound = Outbound(Client(_url(config), _token(config)), cut=_cutting(config))
    try:
        reply = await outbound.deliver(names.room(chat_id), message)
    except (Unreachable, Refused) as e:
        return {"error": _not_sent(e)}
    return {"success": True, "message_id": str(reply.items[-1])}


class Told:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._given: dict[str, tuple[Replies, Reply | SentFile, set[str]]] = {}

    def give(self, turn_id: str, **_: Any) -> dict[str, str] | None:
        room = (
            get_session_env("HERMES_SESSION_PLATFORM"),
            get_session_env("HERMES_SESSION_PROFILE"),
            get_session_env("HERMES_SESSION_CHAT_ID"),
        )
        if (
            room[0] != CHANNEL.name
            or room not in ROOMS
            or self._ctx.in_delegated_child()
        ):
            return None
        here = ROOMS[room]
        lost = here.replies.lost(here.chat_id, here.store)
        for one in lost:
            given = (here.replies, one.reply, set())
            self._given.setdefault(one.reply.key, given)[2].add(turn_id)
        lines = [notice for one in lost if (notice := here.say(one))]
        return {"context": "\n".join(lines)} if lines else None

    def given(self, turn_id: str, **_: Any) -> None:
        call = CallId.read(get_session_env("HERMES_SESSION_MESSAGE_ID"))
        if call is not None and not self._ctx.in_delegated_child():
            here = get_session_env("HERMES_SESSION_KEY")
            _settle(lambda key, seq, _: key == here and seq <= call.last)
        for key, (replies, reply, turns) in list(self._given.items()):
            if turn_id in turns:
                replies.forget([reply])
                self._given.pop(key, None)


async def find_retried(event: MessageEvent, **_: Any) -> None:
    find = getattr(event.raw_message, "retried", None)
    is_ours = event.source.platform.value == CHANNEL.name
    if is_ours and event.message_id is None and find is not None:
        event.raw_message = await find(event.source)


def settle_stopped(session_key: str, **_: Any) -> None:
    _settle(lambda key, *_: key == session_key)


def settle_reset(old_session_id: str | None = None, **_: Any) -> None:
    _settle(lambda _key, _seq, session: session == old_session_id)


def _settle(is_settled: Callable[[str, int, str], bool]) -> None:
    for (key, seq), session in list(UNSETTLED.items()):
        if is_settled(key, seq, session):
            UNSETTLED.pop((key, seq), None)


def register(ctx: Any) -> None:
    ctx.register_platform(
        name=CHANNEL.name,
        label=CHANNEL.label,
        adapter_factory=ChatAdapter,
        check_fn=lambda: True,
        validate_config=_configured,
        is_connected=_configured,
        required_env=[CHANNEL.variable("url"), CHANNEL.variable("token")],
        allowed_users_env=CHANNEL.variable("allowed_users"),
        allow_all_env=CHANNEL.variable("allow_all_users"),
        allow_update_command=False,
        platform_hint=CHANNEL.hint,
        standalone_sender_fn=send_standalone,
    )
    told = Told(ctx)
    ctx.register_hook("pre_llm_call", told.give)
    ctx.register_hook("post_llm_call", told.given)
    ctx.register_hook("pre_gateway_dispatch", find_retried)
    ctx.register_hook("agent_loop_stopped", settle_stopped)
    ctx.register_hook("on_session_reset", settle_reset)


def _store_of_question(chat: str, reply_to: str | None) -> str:
    turn = (
        get_session_env("HERMES_SESSION_PLATFORM"),
        get_session_env("HERMES_SESSION_CHAT_ID"),
    )
    if turn == (CHANNEL.name, chat):
        reply_to = reply_to or get_session_env("HERMES_SESSION_MESSAGE_ID")
    if question := QUESTION.match(reply_to or ""):
        ASKED.set((chat, question[1]))
    asked_in, store = ASKED.get()
    return store if asked_in == chat else ""


def _cutting(config: PlatformConfig) -> Callable[[str], list[str]]:
    length = read_length(
        _setting(config, "max_message_length"), CHANNEL.max_message_length
    )
    strips_markdown = is_on(_setting(config, "strip_markdown"))

    def cut(text: str) -> list[str]:
        if strips_markdown:
            text = plain(text)
        return split(text, min(length or LONGEST, LONGEST)) or [text]

    return cut


def _not_sent(failure: Unreachable | Refused) -> str:
    if isinstance(failure, Unreachable):
        return NO_ANSWER.format(label=CHANNEL.label)
    return REFUSED.format(label=CHANNEL.label, error=failure)


def _file_not_sent(error: str) -> SendResult:
    return SendResult(
        success=False,
        error=FILE_NOT_TAKEN.format(label=CHANNEL.label, error=error),
        raw_response=HERMES_POSTS_NO_NOTICE,
    )


def _said(notices: Mapping[str, str], lost: Lost) -> str:
    reply = lost.reply
    told = {
        "time": _time(made_ms(reply.key)),
        "reason": lost.reason or lost.state,
    }
    if isinstance(reply, SentFile):
        told["name"] = _one_line(reply.name)
        notice = FILE_NOT_KNOWN if lost.state == "unknown" else FILE_NOT_ARRIVED
        return _filled(notice, told)
    told["quote"] = reply.ends[lost.arrived - 1] if lost.arrived else ""
    if lost.state == "unknown":
        notice = notices["notice_not_known"]
    elif lost.arrived:
        notice = notices["notice_cut_off"]
    else:
        notice = notices["notice_not_arrived"]
    return _filled(notice, told)


def _filled(notice: str, told: Mapping[str, str]) -> str:
    return PLACE.sub(lambda found: told.get(found[1], found[0]), notice)


def _time(ms: int) -> str:
    config = load_config_readonly()
    at = datetime.fromtimestamp(ms / 1000, UTC)
    shown = (config.get("gateway") or {}).get("message_timestamps")
    if not (shown.get("enabled") if isinstance(shown, Mapping) else shown):
        return f"{at.astimezone():%H:%M}"
    zone = "" if is_multiplex_active() else os.getenv("HERMES_TIMEZONE", "").strip()
    zone = zone or str(config.get("timezone") or "").strip()
    try:
        at = at.astimezone(ZoneInfo(zone) if zone else None)
    except (ValueError, KeyError, OSError):
        at = at.astimezone()
    return f"{at:%a %Y-%m-%d %H:%M:%S %Z}"


def _quote(text: str) -> str:
    return end(text, QUOTE).replace('"', "'")


def _told(
    message: Inbound, missing: dict[int, File | NoFile]
) -> tuple[MessageType, str]:
    words = ""
    count = len(message.files)
    if message.message_kind in KINDS:
        message_type, _, noun = KINDS[message.message_kind]
        sent = _sent(message)
    elif not missing:
        return (MessageType.PHOTO if count else MessageType.TEXT), message.text
    else:
        words = message.text
        message_type, sent, noun = _offered(next(iter(missing.values())))
        if count > 1:
            sent = f"{count} files"
        if len(missing) < count:
            message_type = MessageType.PHOTO
    rest, lines = "", []
    if not count:
        rest = NOT_PASSED_ON.format(label=CHANNEL.label, noun=noun)
    for place, file in missing.items():
        name, why = _name(file), _why(file)
        if count == 1:
            rest = NOT_ARRIVED.format(noun=noun, name=name, why=why)
        else:
            what = _offered(file)[2].capitalize()
            lines.append(
                ONE_NOT_ARRIVED.format(
                    noun=what, place=place, count=count, name=name, why=why
                )
            )
    note = "\n".join([SENT.format(sent=sent, rest=rest), *lines])
    return message_type, f"{words}\n\n{note}" if words else note


def _sent(message: Inbound) -> str:
    number = re.search("[0-9]+", message.text)
    count = number.group() if number else "several"
    return KINDS[message.message_kind][1].format(count=count)


def _offered(file: File | NoFile) -> tuple[MessageType, str, str]:
    return OFFERED.get((file.mime or "").partition("/")[0], A_FILE)


def _why(file: File | NoFile) -> str:
    if isinstance(file, File):
        return NOT_LOADED
    return NOT_READY if file.reason is None else WHY.get(file.reason, UNREADABLE)


def _name(file: File | NoFile) -> str:
    name = _one_line(file.name or "")
    return f' "{inert_references(name)}"' if name else ""


def _one_line(name: str) -> str:
    return clean_attachment_filename(" ".join(name.split())).replace('"', "'")


def _pages(db: Persistence, session: SessionId) -> Iterator[Sequence[TranscriptRow]]:
    offset, has_more = 0, True
    while has_more:
        asked = TranscriptRead(
            TranscriptView.ALL, ROWS, offset, latest=True, include_lineage=True
        )
        page = db.messages.read_transcript_page(session, asked)
        yield page.rows
        offset, has_more = offset + len(page.rows), page.has_more


def _joined(
    db: Persistence, session_key: str, store: str, said: Iterable[Said]
) -> set[int]:
    return {
        one.seq
        for one in said
        if (session_key, one.seq) in UNSETTLED
        and not db.admissions.match(
            request_id=str(CallId(store, frozenset({one.seq}))), include_retired=True
        )
    }


def _heard_in(rows: Iterable[TranscriptRow]) -> Iterator[tuple[str | None, str]]:
    return (
        (row.platform_message_id, _words(row.content))
        for row in rows
        if row.role == "user"
    )


def _user_id(message: Inbound, chat: str) -> str:
    return message.sender_key or f"chat:{chat}"


def _speaker(message: Inbound) -> str:
    return speaker(message.sender, message.sender_key)


def _summary(message: Inbound) -> str:
    parts = [message.text]
    if message.message_kind in KINDS:
        parts = [SENT_FILES.format(sent=_sent(message))]
    else:
        for file in message.files:
            sent = f"{_offered(file)[1]}{_name(file)}"
            parts.append(SENT_FILES.format(sent=sent))
    if message.truncated:
        parts.append(REST_MISSING)
    return " ".join(filter(None, parts))


def _words(content: object) -> str:
    if not isinstance(content, list):
        return str(content)
    return "\n".join(str(part.get("text", "")) for part in content)


def _chat_type(kind: str) -> str:
    return "group" if kind == "group" else "dm"


def _url(config: PlatformConfig) -> str:
    return str(extra_or_secret(config.extra, "url", CHANNEL.variable("url")))


def _token(config: PlatformConfig) -> str:
    return str(extra_or_secret(config.extra, "token", CHANNEL.variable("token")))


def _setting(config: PlatformConfig, key: str) -> object:
    return extra_or_secret(config.extra, key, CHANNEL.variable(key), None)


def _notice(config: PlatformConfig, key: str) -> str:
    text = str(
        extra_or_secret(
            config.extra,
            key,
            CHANNEL.variable(key),
            NOTICES[key],
            blank_is_unset=False,
        )
    )
    return text if text.strip() and is_on(text) else ""


def _configured(config: PlatformConfig) -> bool:
    return bool(_url(config) and _token(config))
