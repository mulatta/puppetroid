import asyncio
import logging
import mimetypes
import os
import re
import sys
from collections.abc import Mapping
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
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
from gateway.session_context import get_session_env
from hermes_cli.config import load_config_readonly
from plugins.plugin_storage import plugin_data_dir
from utils import fast_safe_load

from .client import (
    Client,
    Cursor,
    File,
    Inbound,
    Lost,
    Names,
    NoFile,
    Outbound,
    Refused,
    Replies,
    Reply,
    Unreachable,
    finish,
    follow,
    made_ms,
)
from .gate import is_on, read_gate, read_length
from .pieces import end, split
from .text import plain

log = logging.getLogger(__name__)

NO_ANSWER = "the {label} adapter did not answer: timed out"
REFUSED = "the {label} adapter refused the message: {error}"
NOTICES = {
    "notice_not_arrived": "Your {time} reply did not arrive ({reason}).",
    "notice_cut_off": 'Your {time} reply was cut off after: "{quote}" ({reason}).',
    "notice_not_known": (
        'Your {time} reply may not have arrived in full. Last confirmed: "{quote}"'
    ),
}
PLACE = re.compile(r"\{(time|quote|reason)\}")
QUOTE = 40
LONGEST = 10_000
QUESTION = re.compile("puppetroid:([^:]*):")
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
CUT = "[{label} cut this message off here. The rest did not arrive.]"
HINT = "You are chatting through {label}, which shows plain text only. Do not use Markdown."


@dataclass(frozen=True, slots=True)
class Channel:
    name: str
    label: str
    max_message_length: int | None

    def variable(self, key: str) -> str:
        return f"{self.name.upper().replace('-', '_')}_{key.upper()}"


def read_channel(manifest: Path) -> Channel:
    read = fast_safe_load(manifest.read_text())
    return Channel(
        str(read["name"]),
        str(read["label"]),
        read_length(read.get("max_message_length"), None),
    )


CHANNEL = read_channel(Path(__file__).with_name("plugin.yaml"))

# Hermes imports the plugin once for each profile, and a routed chat is answered by another profile's copy.
ROOMS: dict[tuple[str, ...], tuple[Replies, str, Mapping[str, str]]] = vars(
    sys.modules.setdefault("puppetroid_rooms", ModuleType("puppetroid_rooms"))
).setdefault("rooms", {})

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
            self._pieces,
            _quote,
            self._cursor.read().generation,
        )
        self._replies = Replies(data / "replies", self._client)
        self._notices = {key: _notice(config, key) for key in NOTICES}
        self._names = Names(data / "names")
        self._length = read_length(
            _setting(config, "max_message_length"), CHANNEL.max_message_length
        )
        self._strips_markdown = is_on(_setting(config, "strip_markdown"))
        self._gate = read_gate(
            _setting(config, "require_mention"),
            _setting(config, "mention_patterns"),
            _setting(config, "free_response_chats"),
        )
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
            reply = await self._outbound.deliver(room, content, store)
        except Unreachable:
            return SendResult(
                success=False, error=NO_ANSWER.format(label=CHANNEL.label)
            )
        except Refused as e:
            error = REFUSED.format(label=CHANNEL.label, error=e)
            return SendResult(success=False, error=error)
        try:
            await finish(asyncio.to_thread(self._replies.note, reply))
        except OSError as e:
            log.warning(
                "cannot note a reply, so the model will not hear what becomes of it: %s",
                type(e).__name__,
            )
        return SendResult(success=True, message_id=str(reply.items[-1]))

    def _pieces(self, text: str) -> list[str]:
        if self._strips_markdown:
            text = plain(text)
        return split(text, min(self._length or LONGEST, LONGEST)) or [text]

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
        room = self._names.rooms.get(name, name)
        if room is None:
            raise Refused(404, "no_chat_has_the_alias")
        return room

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
        message_id = f"puppetroid:{store}:{message.message_id}"
        chat_type = _chat_type(message.chat_kind)
        if not self._gate.answers(chat, chat_type == "group", message.text):
            if self._gate.mute and not self._told_mute:
                self._told_mute = True
                log.warning(
                    "require_mention is on and mention_patterns holds no pattern, so a"
                    " group chat gets no answer unless free_response_chats lists it"
                )
            return
        source = self.build_source(
            chat_id=chat,
            chat_name=message.chat_name,
            chat_type=chat_type,
            user_id=message.sender_key or f"chat:{chat}",
            user_name=message.sender,
            message_id=message_id,
        )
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
        room = CHANNEL.name, source.profile or "", chat
        ROOMS[room] = self._replies, message.chat_id, self._notices
        ASKED.set((chat, store))
        await self.handle_message(
            MessageEvent(
                text=text,
                message_type=message_type,
                source=source,
                message_id=message_id,
                media_urls=images,
                media_types=types,
                timestamp=datetime.fromtimestamp(message.time_ms / 1000, UTC),
            )
        )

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


class Told:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._given: dict[str, tuple[Replies, Reply, set[str]]] = {}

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
        replies, chat_id, notices = ROOMS[room]
        lost = replies.lost(chat_id)
        for one in lost:
            told = self._given.setdefault(one.reply.key, (replies, one.reply, set()))
            told[2].add(turn_id)
        lines = [line for one in lost if (line := _said(notices, one))]
        return {"context": "\n".join(lines)} if lines else None

    def given(self, turn_id: str, **_: Any) -> None:
        for key, (replies, reply, turns) in list(self._given.items()):
            if turn_id in turns:
                replies.forget([reply])
                self._given.pop(key, None)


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
        platform_hint=HINT.format(label=CHANNEL.label),
    )
    told = Told(ctx)
    ctx.register_hook("pre_llm_call", told.give)
    ctx.register_hook("post_llm_call", told.given)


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


def _said(notices: Mapping[str, str], lost: Lost) -> str:
    if lost.state == "unknown":
        notice = notices["notice_not_known"]
    elif lost.arrived:
        notice = notices["notice_cut_off"]
    else:
        notice = notices["notice_not_arrived"]
    told = {
        "time": _time(made_ms(lost.reply.key)),
        "quote": lost.reply.ends[lost.arrived - 1] if lost.arrived else "",
        "reason": lost.reason or lost.state,
    }
    return PLACE.sub(lambda found: told[found[1]], notice)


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
        message_type, sent, noun = KINDS[message.message_kind]
        number = re.search("[0-9]+", message.text)
        sent = sent.format(count=number.group() if number else "several")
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


def _offered(file: File | NoFile) -> tuple[MessageType, str, str]:
    return OFFERED.get((file.mime or "").partition("/")[0], A_FILE)


def _why(file: File | NoFile) -> str:
    if isinstance(file, File):
        return NOT_LOADED
    return NOT_READY if file.reason is None else WHY.get(file.reason, UNREADABLE)


def _name(file: File | NoFile) -> str:
    line = " ".join((file.name or "").split())
    name = clean_attachment_filename(line).replace('"', "'")
    return f' "{inert_references(name)}"' if name else ""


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
