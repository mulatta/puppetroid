import asyncio
import base64
import contextlib
import json
import os
import secrets
import socket
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal

from .adapter.request import RequestError
from .adb import Adb, connect
from .audio import UNATTENDED, CallAudio, Cause, Line, State, Talk, Turn
from .audit import Audit, CallEvent, CallRecord, LinkRecord
from .config import DialLimits, MediaLimits
from .cut import NotRun, unless_cut
from .files import Files, Ready, Shelf, lost
from .model import COMPANION, Finding
from .peer import AdapterUser, label
from .phone import Done, Failed, Unknown
from .phone import Outcome as Started
from .reconcile import CommandFailed
from .stream import Refused, Stream, StreamError, Whole, receive
from .tell import Want

if TYPE_CHECKING:
    from .helper import AudioLink

NAME = "puppetroid-"
VERSION = 15
MAX_LINE = 262144
PERIOD = 2
SILENCE = 6
PING = {"type": "ping"}
START_TIMEOUT = 15
REPLY_TIMEOUT = 30
SEND_TIMEOUT = 180
SHARE_TIMEOUT = 10
RETRY = 5
END_AGAIN = 5
CALL_GRACE = 30
LINK_WAIT = 10
DIAL_WAIT = 10
DIAL_SHOWS = 60
REPEATED_ENDS = 16
LIMIT = 500
CONNECTED = ("active", "held")
OUTCOMES = ("executed", "failed")
SEND_OUTCOMES = (*OUTCOMES, "unknown")
REMOVAL_REASONS = ("app", "user", "other")
SEND_REASONS = ("no_service", "radio_off", "generic_failure", "null_pdu")
TABLES = ("sms", "mms")
PART_REASONS = ("gone", "too_large", "unreadable")
SHARE_REASONS = ("locked", "asleep", "lost", "rejected")
WHYS = {"host": "adapter", "link": "link", "remote": "remote", "other": "other"}
KEPT_KEYS = 500
EXECUTED = {"outcome": "executed"}
UNKNOWN = {"outcome": "unknown"}
NOT_CONNECTED = {"outcome": "failed", "reason": "not_connected"}
UNKNOWN_KEY = {"outcome": "failed", "reason": "unknown_key"}
UNKNOWN_CALL = {"outcome": "failed", "reason": "unknown_call"}
NOT_RINGING = {"outcome": "failed", "reason": "not_ringing"}
BUSY = {"outcome": "failed", "reason": "busy"}
NOT_HOLDER = {"outcome": "failed", "reason": "not_holder"}
NO_AUDIO_LINK = {"outcome": "failed", "reason": "no_audio_link"}
NOT_DECLARED = {"outcome": "failed", "reason": "not_declared"}
WITHDRAWN = {"outcome": "failed", "reason": "rejected", "detail": "withdrawn"}
IMAGES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


@dataclass(frozen=True)
class Start:
    command: str
    component: str


BROADCAST = Start("broadcast", f"{COMPANION}/.TokenReceiver")
SERVICE = Start("start-foreground-service", f"{COMPANION}/.LinkService")

type Opener = Callable[[str, str, Start], Awaitable[socket.socket]]
type Message = dict[str, Any]
type Outcome = dict[str, str]
type Where = Literal["owner", "phone"]
type CallState = Literal["ringing", "dialing", "active", "held"]
type Ender = Literal["adapter"] | Cause

EVENTS: Mapping[CallState, CallEvent] = {
    "ringing": "ringing",
    "dialing": "dialed",
    "active": "answered",
    "held": "answered",
}


class LinkError(Exception):
    pass


class Unanswered(Exception):
    def __init__(self, error: str, reason: str | None = None):
        super().__init__(error)
        self.reason = reason


@dataclass(frozen=True)
class Down:
    pass


@dataclass(frozen=True)
class Starting:
    token: str


@dataclass(frozen=True)
class Up:
    session: str
    writer: asyncio.StreamWriter
    replies: dict[str, asyncio.Future[Message | None]] = field(default_factory=dict)
    streams: dict[str, Stream] = field(default_factory=dict)
    fetches: dict[str, asyncio.Future[bool]] = field(default_factory=dict)
    listed: asyncio.Event = field(default_factory=asyncio.Event)

    def send(self, message: Message) -> None:
        self.writer.write(encode(message))


type Link = Down | Starting | Up


def closed(error: BaseException) -> str:
    if isinstance(error, asyncio.CancelledError):
        return "the owner closed the link"
    return str(error) or type(error).__name__


def encode(message: Message) -> bytes:
    return json.dumps(message, ensure_ascii=False).encode() + b"\n"


async def read_message(reader: asyncio.StreamReader) -> Message | None:
    line = await reader.readline()
    if not line.endswith(b"\n"):
        return None
    message = json.loads(line)
    if not isinstance(message, dict):
        raise LinkError("a line is not a JSON object")
    return message


def _field[T](message: Message, name: str, kind: type[T]) -> T:
    value = message.get(name)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise LinkError(f"{message.get('type')}: {name} is not a {kind.__name__}")
    return value


@dataclass(frozen=True)
class Ending:
    link: Up
    by: Ender
    result: asyncio.Task[Outcome]
    asked: float

    def stands(self, link: Up) -> bool:
        if self.link is not link:
            return False
        if not self.result.done():
            return True
        recent = asyncio.get_running_loop().time() < self.asked + END_AGAIN
        return recent and self.result.result() == EXECUTED


@dataclass
class Reservation:
    call: str | None
    refusal: Callable[[], Outcome | None]
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    refused: Outcome | None = None

    def withdraw(self, reason: Outcome) -> None:
        self.refused = reason
        self.changed.set()


@dataclass(frozen=True)
class Dial:
    request: str
    number: str
    adapter: str
    control: object | None
    call: asyncio.Future[str | None]

    def settle(self, call: str | None) -> None:
        if not self.call.done():
            self.call.set_result(call)


@dataclass
class Installs:
    running: bool = False
    held_until: float = 0

    def start(self) -> bool:
        self.running = asyncio.get_running_loop().time() >= self.held_until
        return self.running

    def stop(self) -> None:
        self.running = False


@dataclass
class Call:
    number: str | None
    dialed: bool = False
    app: bool = False
    request: str | None = None
    state: CallState | None = None
    explained: bool = False
    holder: str | None = None
    control: object | None = None
    answering: asyncio.Task[Outcome] | None = None
    audio: CallAudio = field(default_factory=CallAudio)
    ending: Ending | None = None
    limit: asyncio.TimerHandle | None = None

    @property
    def connected(self) -> bool:
        return self.state in CONNECTED

    @property
    def taken(self) -> bool:
        return self.holder is not None or self.state not in (None, "ringing")


def _described(call: Message) -> tuple[str, Call]:
    id, number, request = call.get("call"), call.get("number"), call.get("request")
    if not isinstance(id, str) or not isinstance(number, str | None):
        raise LinkError("the ID or the number of a call is no string")
    if not isinstance(request, str | None):
        raise LinkError("the request of a call is no string")
    return id, Call(number, _flag(call, "dialed"), _flag(call, "app"), request)


def _form(number: str) -> str:
    digits = sum(c.isdecimal() for c in number)
    plus = "a" if number.startswith("+") else "no"
    return f"{len(number)} characters, {digits} digits, {plus} + in front"


def _difference(shown: str | None, asked: str) -> str:
    if shown is None:
        return "no number"
    ends = ["".join(filter(str.isdecimal, n))[::-1] for n in (shown, asked)]
    same = len(os.path.commonprefix(ends))
    return f"{_form(shown)}, for {_form(asked)}. The last {same} digits are the same"


def _call_state(call: Message) -> tuple[CallState, bool]:
    state = call.get("state")
    if state == "held":
        return state, _flag(call, "explained")
    if state == "ringing" or state == "dialing" or state == "active":
        return state, False
    raise LinkError(f"a call has the unknown state {state!r}")


def _flag(call: Message, name: str) -> bool:
    flag = call.get(name)
    if not isinstance(flag, bool):
        raise LinkError(f"{name} of a call is no boolean")
    return flag


def image_type(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for start, kind in IMAGES if data.startswith(start)), None)


def completed(mime: str | None, data: bytes) -> str | None:
    if mime is not None and not mime.endswith(("/", "/*")):
        return mime
    found = image_type(data)
    if found is None or not found.startswith((mime or "").removesuffix("*")):
        return mime
    return found


def refuse(media: Message, reason: str) -> None:
    given = {name: media.get(name) for name in ("uri", "mime")}
    media.clear()
    media.update({"state": "failed"} | given | {"reason": reason})


@dataclass(frozen=True)
class Kept:
    media: Message
    data: bytes
    since: float


@dataclass(frozen=True)
class Held:
    event: Message
    media: dict[str, Kept]


@dataclass
class Feed:
    readers: Mapping[str, AbstractSet[str]] = field(default_factory=dict)
    limits: MediaLimits = field(default_factory=MediaLimits)
    held: dict[tuple[str, int], Held] = field(default_factory=dict)
    acked: dict[str, dict[str, int]] = field(default_factory=dict)
    through: dict[str, int] = field(default_factory=dict)
    told: dict[str, int] = field(default_factory=dict)
    queues: dict[str, set[asyncio.Queue[Message]]] = field(default_factory=dict)
    dropped: dict[Where, int] = field(default_factory=lambda: {"owner": 0, "phone": 0})
    reported: dict[str, int] = field(default_factory=dict)
    missed: dict[str, dict[tuple[Where, str], int]] = field(default_factory=dict)
    changed: Callable[[], None] = lambda: None

    def _readers(self, package: str) -> set[str]:
        return {a for a, packages in self.readers.items() if package in packages}

    def _acked(self, adapter: str, session: str, seq: int) -> bool:
        return self.acked.get(adapter, {}).get(session, -1) >= seq

    def _send(self, adapter: str, event: Message) -> None:
        for queue in self.queues.get(adapter, ()):
            queue.put_nowait(event)

    def _lose(self, adapters: set[str], where: Where, session: str, count: int) -> None:
        for adapter in adapters:
            if self.queues.get(adapter):
                self._send(adapter, dropped(where, session, count))
            else:
                missed = self.missed.setdefault(adapter, {})
                missed[where, session] = missed.get((where, session), 0) + count

    def tell(self, package: str, event: Message) -> None:
        for adapter in self._readers(package):
            self._send(adapter, event)

    def fit(self) -> None:
        now = monotonic()
        kept = [
            (held.media, name)
            for held in self.held.values()
            for name in list(held.media)
        ]
        over = sum(len(of[name].data) for of, name in kept) - self.limits.total
        for of, name in kept:
            if now - of[name].since > self.limits.age:
                reason = "expired"
            elif over > 0:
                reason = "dropped"
            else:
                continue
            gone = of.pop(name)
            over -= len(gone.data)
            refuse(gone.media, reason)

    def post(self, event: Message, media: dict[str, Kept]) -> None:
        session, seq = event["session"], event["seq"]
        if (session, seq) in self.held or seq <= self.through.get(session, -1):
            return
        self.held[session, seq] = Held(event, media)
        self.fit()
        self.tell(event["package"], event)
        while len(self.held) > LIMIT:
            (old, n), oldest = next(iter(self.held.items()))
            del self.held[old, n]
            self.through[old] = n
            lost = {
                a
                for a in self._readers(oldest.event["package"])
                if not self._acked(a, old, n)
            }
            if lost:
                self.dropped["owner"] += 1
                self._lose(lost, "owner", old, 1)
                self.changed()

    def hello(self, session: str, total: int) -> None:
        count = total - self.reported.get(session, 0)
        if count <= 0:
            return
        self.reported[session] = total
        self.dropped["phone"] += count
        self._lose({a for a, p in self.readers.items() if p}, "phone", session, count)
        self.changed()

    def ack(self, adapter: str, session: str, seq: int) -> None:
        positions = self.acked.setdefault(adapter, {})
        positions[session] = max(positions.get(session, -1), seq)

    def advance(self, session: str) -> int | None:
        through = self.through.get(session, -1)
        for seq in sorted(seq for s, seq in self.held if s == session):
            readers = self._readers(self.held[session, seq].event["package"])
            if not all(self._acked(a, session, seq) for a in readers):
                break
            del self.held[session, seq]
            through = seq
        if through <= self.told.get(session, -1):
            return None
        self.through[session] = self.told[session] = through
        return through

    def subscribe(self, adapter: str) -> asyncio.Queue[Message]:
        queue: asyncio.Queue[Message] = asyncio.Queue()
        for (where, session), count in self.missed.pop(adapter, {}).items():
            queue.put_nowait(dropped(where, session, count))
        self.fit()
        for (session, seq), held in self.held.items():
            if adapter in self._readers(held.event["package"]) and not self._acked(
                adapter, session, seq
            ):
                queue.put_nowait(held.event)
        self.queues.setdefault(adapter, set()).add(queue)
        return queue

    def media(self, adapter: str, session: str, seq: int, name: str) -> bytes | None:
        self.fit()
        held = self.held.get((session, seq))
        if (
            held is None
            or adapter not in self._readers(held.event["package"])
            or self._acked(adapter, session, seq)
            or name not in held.media
        ):
            return None
        return held.media[name].data

    def unsubscribe(self, adapter: str, queue: asyncio.Queue[Message]) -> None:
        self.queues.get(adapter, set()).discard(queue)


def dropped(where: Where, session: str, count: int) -> Message:
    return {"event": "dropped", "where": where, "session": session, "count": count}


class Companion:
    def __init__(
        self,
        name: str,
        log: Callable[[str], None],
        changed: Callable[[], None] = lambda: None,
        audit: Audit | None = None,
        installs: Installs | None = None,
    ):
        self.name = name
        self.log = log
        self.audit = audit
        self.link: Link = Down()
        self.listened = False
        self.feed = Feed(changed=changed)
        self.texters: AbstractSet[str] = frozenset()
        self.watchers: dict[str, set[asyncio.Queue[Message]]] = {}
        self.takers: AbstractSet[str] = frozenset()
        self.followers: dict[str, set[asyncio.Queue[Message]]] = {}
        self.calls: dict[str, Call] = {}
        self.calls_ended = 0
        self.line: Line | None = None
        self.audio_link: AudioLink | None = None
        self.listed: Up | None = None
        self.knows_calls = asyncio.Event()
        self.pending: Reservation | None = None
        self.dial_limits: DialLimits | None = None
        self.placing: Dial | None = None
        self.installs = installs or Installs()
        self.over: deque[str] = deque(maxlen=REPEATED_ENDS)
        self.unlisted: asyncio.TimerHandle | None = None
        self.tasks: set[asyncio.Task[Any]] = set()
        self.keys: dict[str, dict[str, str]] = {}
        self.removed: set[str] = set()
        self.failure = ""
        self.may_go_on = True

    async def run(self, open: Opener) -> None:
        while True:
            try:
                await self._connect(open)
            except (
                LinkError,
                StreamError,
                CommandFailed,
                OSError,
                TimeoutError,
                ValueError,
            ) as e:
                reason = closed(e)
                if reason != self.failure:
                    self.log(f"{self.name}: companion link closed: {reason}")
                self.failure = reason
            await asyncio.sleep(RETRY)

    async def _connect(self, open: Opener) -> None:
        token = secrets.token_urlsafe(32)
        mine: Link = Starting(token)
        self.link = mine
        start = BROADCAST if self.listened else SERVICE
        writer: asyncio.StreamWriter | None = None
        try:
            sock = await asyncio.wait_for(open(self.name, token, start), START_TIMEOUT)
            reader, writer = await asyncio.open_connection(sock=sock, limit=MAX_LINE)
            hello = await asyncio.wait_for(read_message(reader), START_TIMEOUT)
            if hello is None:
                raise LinkError("closed before hello")
            if hello.get("type") != "hello" or not secrets.compare_digest(
                _field(hello, "token", str), token
            ):
                raise LinkError("the first line is not a hello with the token")
            if hello.get("version") != VERSION:
                raise LinkError(f"unsupported version {hello.get('version')!r}")
            up = Up(_field(hello, "session", str), writer)
            total = _field(hello, "dropped", int)
            keys = await asyncio.wait_for(_stated(reader), START_TIMEOUT)
            self.keys = {up.session: keys}
            self.removed = set()
            self.link = mine = up
            self.failure = ""
            self.log(f"{self.name}: companion link up, {total} notification(s) dropped")
            self._record(LinkRecord(self.name, "up", session=up.session))
            self.feed.hello(up.session, total)
            up.send(self._limits())
            if up.session in self.feed.through:
                up.send({"type": "ack", "seq": self.feed.through[up.session]})
            beating = asyncio.create_task(_beat(up))
            try:
                while (message := await _heard(reader)) is not None:
                    self._receive(up, message)
            finally:
                beating.cancel()
            raise LinkError("the companion closed the link")
        except BaseException as e:
            if isinstance(mine, Up):
                self._record(LinkRecord(self.name, "closed", why=closed(e)))
            raise
        finally:
            if self.link is mine:
                self.link = Down()
            if isinstance(mine, Up):
                self._lose_the_list()
                for future in mine.replies.values():
                    if not future.done():
                        future.set_result(None)
                for fetch in mine.fetches.values():
                    _settle(fetch, False)
                if self.placing is not None:
                    self.placing.settle(None)
            if writer is not None:
                writer.close()

    def _record(self, record: LinkRecord | CallRecord) -> None:
        if self.audit is not None:
            self.audit.record(record)

    def _receive(self, up: Up, message: Message) -> None:
        match message.get("type"):
            case "posted":
                seq = _field(message, "seq", int)
                if seq < 0:
                    raise LinkError(f"posted: seq {seq} is negative")
                key = _field(message, "key", str)
                keys = self.keys[up.session]
                keys.pop(key, None)
                keys[key] = _field(message, "package", str)
                self.removed.discard(key)
                if len(keys) > KEPT_KEYS:
                    oldest = next(iter(keys))
                    del keys[oldest]
                    self.removed.discard(oldest)
                event = {k: v for k, v in message.items() if k != "type"}
                self.feed.post(
                    {"event": "posted", "session": up.session} | event,
                    self._claim(up, message),
                )
                self._advance(up.session)
            case "pong":
                pass
            case "piece":
                limits = self.feed.limits
                receive(up.streams, message, limits.file, limits.total)
            case "removed":
                reason = _field(message, "reason", str)
                if reason not in REMOVAL_REASONS:
                    raise LinkError(f"removed: unknown reason {reason!r}")
                key = _field(message, "key", str)
                if key in self.keys[up.session]:
                    self.removed.add(key)
                self.feed.tell(
                    _field(message, "package", str),
                    {
                        "event": "removed",
                        "session": up.session,
                        "key": key,
                        "reason": reason,
                    },
                )
            case "result":
                outcome = _field(message, "outcome", str)
                if outcome not in OUTCOMES:
                    raise LinkError(f"result: unknown outcome {outcome!r}")
                self._answer(up, message)
            case "sent":
                outcome = _field(message, "outcome", str)
                if outcome not in SEND_OUTCOMES:
                    raise LinkError(f"sent: unknown outcome {outcome!r}")
                if outcome == "failed":
                    reason = _field(message, "reason", str)
                    if reason not in SEND_REASONS:
                        raise LinkError(f"sent: unknown reason {reason!r}")
                self._answer(up, message)
            case "stored":
                if "reason" in message:
                    _field(message, "reason", str)
                else:
                    _field(message, "size", int)
                    _field(message, "sha256", str)
                self._answer(up, message)
            case "shared":
                outcome = _field(message, "outcome", str)
                if outcome not in OUTCOMES:
                    raise LinkError(f"shared: unknown outcome {outcome!r}")
                if outcome == "failed":
                    reason = _field(message, "reason", str)
                    if reason not in SHARE_REASONS:
                        raise LinkError(f"shared: unknown reason {reason!r}")
                self._answer(up, message)
            case "withdrawn":
                streams = _field(message, "streams", list)
                if not all(isinstance(stream, str) for stream in streams):
                    raise LinkError("withdrawn: a stream is not a string")
                self._answer(up, message)
            case "fetched":
                _settle(up.fetches.get(_field(message, "stream", str)), True)
            case "rows":
                if "error" in message:
                    _field(message, "error", str)
                elif not all(
                    isinstance(row, dict) for row in _field(message, "rows", list)
                ):
                    raise LinkError("rows: a row is not an object")
                self._answer(up, message)
            case "part":
                if "reason" in message:
                    reason = _field(message, "reason", str)
                    if reason not in PART_REASONS:
                        raise LinkError(f"part: unknown reason {reason!r}")
                elif _field(message, "size", int) < 0:
                    raise LinkError(f"part: size {message['size']} is negative")
                stream = up.streams.pop(_field(message, "id", str), None)
                self._answer(up, message | {"stream": stream})
            case "row":
                table = _field(message, "table", str)
                if table not in TABLES:
                    raise LinkError(f"row: unknown table {table!r}")
                event = {
                    "event": "row",
                    "table": table,
                    "id": _field(message, "id", int),
                }
                for adapter in self.texters:
                    for queue in self.watchers.get(adapter, ()):
                        queue.put_nowait(event)
            case "call":
                id, described = _described(message)
                if message.get("state") != "ended":
                    state = _call_state(message)
                    self._seen(id, self._known(id, described), *state)
                    self.refresh_link()
                    return
                cause, ms = message.get("cause"), message.get("ms")
                if cause not in WHYS or not isinstance(ms, int | None):
                    raise LinkError("call: the cause or the time of an end is unknown")
                why = WHYS[cause]
                if id in self.over and id not in self.calls:
                    return
                call = self._known(id, described)
                if cause == "host" and call.ending is not None:
                    why = call.ending.by
                self._ended(id, call, why, ms)
                self.refresh_link()
            case "calls":
                listed = [
                    (*_described(call), _call_state(call), _flag(call, "answered"))
                    for call in _field(message, "calls", list)
                    if isinstance(call, dict)
                ]
                if len(listed) != len(message["calls"]):
                    raise LinkError("calls: a call is not an object")
                for id in self.calls.keys() - {id for id, *_ in listed}:
                    self._ended(id, self.calls[id], "other", None)
                for id, described, state, answered in listed:
                    call = self._known(id, described)
                    if state[0] == "ringing" and not answered:
                        self._answer_was_lost(id, call)
                    self._seen(id, call, *state)
                    lost = call.audio.lost
                    if lost is not None:
                        self._hang_up(id, lost, "its audio ended before this link")
                self.listed = up
                self.knows_calls.set()
                up.listed.set()
                if self.unlisted is not None:
                    self.unlisted.cancel()
                    self.unlisted = None
                self.refresh_link()
            case other:
                raise LinkError(f"unknown message type {other!r}")

    def _hashed(self, number: str | None) -> str | None:
        if number is None or self.audit is None:
            return None
        return self.audit.hash(number)

    def _tell(self, event: Message) -> None:
        for adapter in self.takers:
            for queue in self.followers.get(adapter, ()):
                queue.put_nowait(event)

    def _seen(self, id: str, call: Call, state: CallState, explained: bool) -> None:
        before, was_connected = call.state, call.connected
        if was_connected and state not in CONNECTED:
            return
        call.state, call.explained = state, explained
        if call.app or was_connected or state == before:
            return
        self._begin_audio(id, call)
        self._limit(id, call)
        self._record(
            CallRecord(
                self.name,
                EVENTS[state],
                id,
                self._hashed(call.number),
                self._peer(call),
            )
        )
        self._tell(_told(id, call))

    @staticmethod
    def _peer(call: Call) -> str | None:
        return None if call.holder is None else label(AdapterUser(call.holder))

    def _known(self, id: str, described: Call) -> Call:
        if id in self.calls:
            return self.calls[id]
        self.calls[id] = described
        dial, asked = self.placing, described.request
        described.request = None
        if described.app:
            self.log(
                f"{self.name}: call {id} counts as the call of an app, "
                "so no adapter hears of it"
            )
        if asked is None:
            return described
        if dial is None or dial.call.done() or dial.request != asked:
            self.log(
                f"{self.name}: call {id} went out for a dial that does not wait any more"
            )
            return described
        if dial.number != described.number:
            self.log(
                f"{self.name}: call {id} went out after a dial of another number: "
                f"{_difference(described.number, dial.number)}"
            )
            return described
        described.request, described.holder = asked, dial.adapter
        described.control = dial.control
        dial.settle(id)
        return described

    def _limit(self, id: str, call: Call) -> None:
        if call.limit is not None:
            call.limit.cancel()
            call.limit = None
        if call.state == "ringing" or (call.holder is not None and not call.dialed):
            return
        limits = self.dial_limits or DialLimits()
        cause: Cause = "limit"
        if call.holder is None:
            after, why = UNATTENDED, f"no adapter held it for {UNATTENDED} s"
            cause = "unattended"
        elif call.connected:
            after, why = limits.longest, f"it lasted {limits.longest} s"
        else:
            after, why = limits.ring, f"nobody picked it up in {limits.ring} s"
        loop = asyncio.get_running_loop()
        call.limit = loop.call_later(after, self._give_up, id, call, cause, why)

    def _give_up(self, id: str, call: Call, cause: Cause, why: str) -> None:
        if self.calls.get(id) is not call:
            return
        if self.line is None:
            call.audio.lost = cause
        else:
            self.line.lose(call.audio, cause)
        self._hang_up(id, cause, why)

    async def link_is_as_wanted(self) -> bool:
        link = self.audio_link
        return link is None or await link.until(
            lambda: link.ready or link.wanted is Want.DOWN, LINK_WAIT
        )

    def refresh_link(self) -> None:
        link = self.audio_link
        if link is None:
            return
        pending = self.pending
        if pending is not None:
            refused = pending.refusal()
            if refused is None and not link.may_come_up():
                refused = NO_AUDIO_LINK
            if refused:
                pending.withdraw(refused)
                self.pending = None
            elif link.ready:
                pending.changed.set()
        if self.listed is None:
            link.want(Want.DOWN, "unknown calls")
        elif any(call.app and call.taken for call in self.calls.values()):
            link.want(Want.DOWN, "app")
        elif not link.bonded():
            link.want(Want.DOWN, "no bond")
        else:
            link.want(Want.UP)

        if self.line is not None:
            self.line.take(self._turn(link.wanted))

    def _turn(self, wanted: Want) -> Turn:
        calls = self.calls.values()
        if self.unlisted is not None:
            return Turn.WAITS
        held = [call for call in calls if call.holder and call.state == "held"]
        if held:
            explained = all(call.explained for call in held)
            return Turn.WAITS if explained else Turn.LEFT_ON_HOLD
        beside = any(call.taken and call.holder is None for call in calls)
        return Turn.CARRIES if wanted is Want.UP and not beside else Turn.WAITS

    def disconnected(self) -> None:
        self.listed = None
        if self.audio_link is not None:
            self.audio_link.bonds = None

    def _lose_the_list(self) -> None:
        self.listed = None
        if self.unlisted is None:
            loop = asyncio.get_running_loop()
            self.unlisted = loop.call_later(CALL_GRACE, self._close_audio)
            self.refresh_link()

    def _close_audio(self) -> None:
        if self.line is None:
            return
        for id, call in self.calls.items():
            if call.holder is not None and call.audio.lost is None:
                self.log(
                    f"{self.name}: closed the audio of call {id}: "
                    f"no companion link for {CALL_GRACE} s"
                )
                self.line.lose(call.audio, "link")

    def _begin_audio(self, id: str, call: Call) -> None:
        if (
            self.line is not None
            and call.connected
            and call.holder is not None
            and call.audio.state is State.WAITING
        ):
            self.line.began(call.audio, partial(self._hang_up, id))

    def _answer_was_lost(self, id: str, call: Call) -> None:
        if call.answering is None or call.answering.done():
            self._disown(id, call)

    def _disown(self, id: str, call: Call) -> None:
        call.holder = call.control = None
        if self.line is not None:
            self.line.finished(call.audio)
        call.audio = CallAudio()
        self._limit(id, call)

    def _spawn[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def _hang_up(self, id: str, cause: Cause, why: str) -> None:
        link, call = self.link, self.calls[id]
        self.log(f"{self.name}: ending call {id}: {why}")
        if isinstance(link, Up):
            self._spawn(self._end_until_gone(link, id, call, cause))

    async def _end_until_gone(self, link: Up, id: str, call: Call, by: Cause) -> None:
        while self.link is link and self.calls.get(id) is call and call.audio.lost:
            await self.end_call(id, by)
            await asyncio.sleep(END_AGAIN)

    def carry_audio(self, link: "AudioLink | None") -> None:
        if link is self.audio_link:
            return
        if self.line is not None:
            self.line.close()
        if self.audio_link is not None:
            self.audio_link.want(Want.DOWN, "config changed")
        if self.pending is not None:
            self.pending.withdraw(NO_AUDIO_LINK)
            self.pending = None
        self.audio_link = link
        self.line = Line() if link is not None else None
        self.refresh_link()
        for id, call in self.calls.items():
            call.audio.release()
            self._begin_audio(id, call)
        now = asyncio.get_running_loop().time()
        if self.unlisted is not None and self.unlisted.when() <= now:
            self._close_audio()

    def audio_call(self) -> str | None:
        if self.line is None or self.line.turn is not Turn.CARRIES:
            return None
        for id, call in self.calls.items():
            if call.holder is not None and call.state == "active":
                return id
        return None

    def control_closed(self, control: object) -> None:
        if self.placing is not None and self.placing.control is control:
            self.placing = replace(self.placing, control=None)
        for call in self.calls.values():
            if call.control is control:
                call.control = None

    def open_audio(
        self, adapter: str, id: str, allowed: Callable[[], bool], given: bool
    ) -> Talk | Outcome:
        if self.line is None:
            return NO_AUDIO_LINK
        call = self._phone_call(id)
        if call is None:
            return UNKNOWN_CALL
        if call.holder != adapter or call.control is None:
            return NOT_HOLDER
        match self.line.open(call.audio, allowed, given, call.control):
            case "busy":
                return BUSY
            case "no_audio_link":
                return NO_AUDIO_LINK
            case talk:
                return talk

    def _ended(self, id: str, call: Call, why: str, ms: int | None) -> None:
        self.calls_ended += 1
        self.over.append(id)
        del self.calls[id]
        if call.limit is not None:
            call.limit.cancel()
        if self.line is not None:
            self.line.finished(call.audio)
        if call.app:
            return
        self._record(
            CallRecord(
                self.name,
                "ended",
                id,
                self._hashed(call.number),
                self._peer(call),
                why,
                ms,
                audio_in=call.audio.carried,
                audio_out=call.audio.carried,
            )
        )
        self._tell({"event": "ended", "call": id, "why": why} | _requested(call))

    def _answer(self, up: Up, message: Message) -> None:
        future = up.replies.get(_field(message, "id", str))
        if future is not None and not future.done():
            future.set_result(message)

    def _claim(self, up: Up, posted: Message) -> dict[str, Kept]:
        kept: dict[str, Kept] = {}
        messages = posted.get("messages")
        for entry in messages if isinstance(messages, list) else ():
            media = entry.get("media") if isinstance(entry, dict) else None
            if not isinstance(media, dict) or media.get("state") != "ready":
                continue
            name, mime = media.get("id"), media.get("mime")
            if not isinstance(name, str) or not isinstance(mime, str | None):
                raise LinkError("posted: the id or the mime of a medium is no string")
            match up.streams.pop(name, None):
                case Whole(data, digest) if (
                    media.get("size") == len(data) and media.get("sha256") == digest
                ):
                    media["mime"] = completed(mime, data)
                    kept[name] = Kept(media, data, monotonic())
                case Refused(reason):
                    refuse(media, reason)
                case _:
                    refuse(media, "lost")
        return kept

    def _limits(self) -> Message:
        limits = self.feed.limits
        return {"type": "limits", "file": limits.file, "total": limits.total}

    def limit(self, limits: MediaLimits) -> None:
        if limits == self.feed.limits:
            return
        self.feed.limits = limits
        self.feed.fit()
        if isinstance(self.link, Up):
            self.link.send(self._limits())

    def _advance(self, session: str) -> None:
        through = self.feed.advance(session)
        link = self.link
        if through is not None and isinstance(link, Up) and link.session == session:
            link.send({"type": "ack", "seq": through})

    def ack(self, adapter: str, session: str, seq: int) -> None:
        self.feed.ack(adapter, session, seq)
        self._advance(session)

    def posted(self, session: str) -> Mapping[str, str] | None:
        link = self.link
        if not isinstance(link, Up) or link.session != session:
            return None
        return self.keys[session]

    async def reply(self, session: str, key: str, action: int, text: str) -> Outcome:
        link = self._of(session, key)
        if not isinstance(link, Up):
            return link
        request = {"type": "reply", "key": key, "action": action, "text": text}
        outcome = await _result(link, request)
        if outcome["outcome"] == "failed" and key in self.removed:
            return UNKNOWN_KEY
        return outcome

    async def act(self, session: str, key: str, action: int) -> Outcome:
        link = self._shown(session, key)
        if not isinstance(link, Up):
            return link
        outcome = await _result(link, {"type": "act", "key": key, "action": action})
        if outcome == UNKNOWN:
            self.may_go_on = True
        return outcome

    def _of(self, session: str, key: str) -> Up | Outcome:
        link = self.link
        if not isinstance(link, Up):
            return NOT_CONNECTED
        if link.session != session:
            return {"outcome": "failed", "reason": "session_ended"}
        if key not in self.keys[session]:
            return UNKNOWN_KEY
        return link

    def _shown(self, session: str, key: str) -> Up | Outcome:
        link = self._of(session, key)
        return UNKNOWN_KEY if isinstance(link, Up) and key in self.removed else link

    def refusal(self, session: str, key: str) -> Outcome | None:
        link = self._shown(session, key)
        return None if isinstance(link, Up) else link

    def _phone_call(self, id: str) -> Call | None:
        call = self.calls.get(id)
        return None if call is None or call.app else call

    def _refusal(self, id: str, allowed: Callable[[], bool]) -> Outcome | None:
        if not allowed():
            return WITHDRAWN
        if not isinstance(self.link, Up) or (self.audio_link and self.listed is None):
            return NOT_CONNECTED
        call = self._phone_call(id)
        if call is None:
            return UNKNOWN_CALL
        if any(other.taken for other in self.calls.values() if other is not call):
            return BUSY
        if call.state != "ringing":
            return NOT_RINGING
        return BUSY if call.holder is not None or self.installs.running else None

    async def _link_is_ready(
        self, audio: "AudioLink", pending: Reservation
    ) -> Outcome | None:
        if not audio.may_come_up():
            return NO_AUDIO_LINK
        self.pending = pending
        self.refresh_link()
        try:
            async with asyncio.timeout(LINK_WAIT):
                while pending.refused is None and not audio.ready:
                    await pending.changed.wait()
                    pending.changed.clear()
            if pending.refused is None:
                self.pending = None
            return pending.refused
        except TimeoutError:
            return NO_AUDIO_LINK
        finally:
            if self.pending is pending:
                self.pending = None
                self.refresh_link()

    def _dial_refusal(self, allowed: Callable[[], bool]) -> Outcome | None:
        if not allowed():
            return WITHDRAWN
        if self.dial_limits is None:
            return NOT_DECLARED
        if not isinstance(self.link, Up) or self.listed is None:
            return NOT_CONNECTED
        return BUSY if self.calls or self.installs.running else None

    def declare_dial(self, limits: DialLimits | None) -> None:
        self.dial_limits = limits
        self.refresh_link()

    @property
    def has_a_call(self) -> bool:
        return bool(self.calls) or self.pending is not None

    async def dial_call(
        self,
        adapter: str,
        number: str,
        request: str,
        allowed: Callable[[], bool],
        control: object,
    ) -> Outcome:
        if refused := self._dial_refusal(allowed):
            return refused
        if self.pending is not None or self.placing is not None:
            return BUSY
        audio = self.audio_link
        if audio is None:
            return NO_AUDIO_LINK
        pending = Reservation(None, partial(self._dial_refusal, allowed))
        if refused := await self._link_is_ready(audio, pending):
            return refused
        link = self.link
        assert isinstance(link, Up)
        loop = asyncio.get_running_loop()
        shown: asyncio.Future[str | None] = loop.create_future()
        self.placing = dial = Dial(request, number, adapter, control, shown)
        self.installs.held_until = loop.time() + DIAL_SHOWS
        asked = {"type": "dial", "number": number, "request": request}
        answer = asyncio.ensure_future(_ask(link, asked, "result", DIAL_WAIT))
        waiting = loop.call_later(DIAL_WAIT, dial.settle, None)
        try:
            await asyncio.wait({answer, shown}, return_when=asyncio.FIRST_COMPLETED)
            showed = shown.done() and shown.result() is not None
            told = UNKNOWN if showed else _outcome(await answer)
            if told != EXECUTED:
                dial.settle(None)
            if (call := await shown) is not None:
                return EXECUTED | {"call": call}
            return UNKNOWN if told == EXECUTED else told
        finally:
            waiting.cancel()
            answer.cancel()
            self.placing = None

    async def answer_call(
        self, adapter: str, id: str, allowed: Callable[[], bool], control: object
    ) -> Outcome:
        if self.pending is not None or self.placing is not None:
            return BUSY
        if refused := self._refusal(id, allowed):
            return refused
        link = self.link
        assert isinstance(link, Up)
        call = self.calls[id]
        audio = self.audio_link
        if audio is not None:
            pending = Reservation(id, partial(self._refusal, id, allowed))
            if refused := await self._link_is_ready(audio, pending):
                return refused
        call.holder, call.control = adapter, control
        self.refresh_link()
        reply = _ask(link, {"type": "answer", "call": id}, "result", REPLY_TIMEOUT)
        call.answering = self._spawn(self._answer_call(id, call, reply))
        return await asyncio.shield(call.answering)

    async def _answer_call(
        self, id: str, call: Call, reply: Awaitable[Message | None]
    ) -> Outcome:
        outcome = _outcome(await reply)
        if outcome["outcome"] == "failed":
            self._disown(id, call)
        self.refresh_link()
        return outcome

    async def end_for_adapter(self, id: str, held: bool = False) -> Outcome:
        if self.pending is not None and self.pending.call == id:
            self.pending.withdraw(WITHDRAWN)
            self.pending = None
            self.refresh_link()
        call = self._phone_call(id)
        if call is not None and call.answering is not None:
            await asyncio.wait({call.answering})
        if held and call is not None and call.state == "ringing":
            if call.holder is None:
                return NOT_HOLDER
            if self.listed is None:
                return NOT_CONNECTED
        return await self.end_call(id)

    async def end_call(self, id: str, by: Ender = "adapter") -> Outcome:
        link, call = self.link, self._phone_call(id)
        if not isinstance(link, Up):
            return NOT_CONNECTED
        if call is None:
            return UNKNOWN_CALL
        if call.ending is None or not call.ending.stands(link):
            reply = _ask(link, {"type": "end", "call": id}, "result", REPLY_TIMEOUT)
            asking = self._spawn(_settled(reply))
            now = asyncio.get_running_loop().time()
            call.ending = Ending(link, by, asking, now)
        return await asyncio.shield(call.ending.result)

    def follow(self, adapter: str) -> asyncio.Queue[Message]:
        queue: asyncio.Queue[Message] = asyncio.Queue()
        for id, call in self.calls.items():
            if not call.app:
                queue.put_nowait(_told(id, call))
        self.followers.setdefault(adapter, set()).add(queue)
        return queue

    def unfollow(self, adapter: str, queue: asyncio.Queue[Message]) -> None:
        self.followers.get(adapter, set()).discard(queue)

    async def read_sms(self, after: Mapping[str, int], limit: int) -> list[Message]:
        request = {"type": "read", "after": dict(after), "limit": limit}
        answer = await self._read(request, "rows")
        if "error" in answer:
            raise Unanswered(f"the companion could not read: {answer['error']}")
        return answer["rows"]

    async def read_part(self, part: int, offset: int) -> tuple[bytes, int]:
        request = {"type": "part", "part": part, "offset": offset}
        answer = await self._read(request, "part")
        match answer:
            case {"reason": reason}:
                why = answer.get("detail", reason)
            case {"stream": Whole(data), "size": size}:
                return data, size
            case {"stream": Refused(reason)}:
                why = reason
            case _:
                why = reason = "lost"
        raise Unanswered(f"the companion could not read part {part}: {why}", reason)

    async def _read(self, request: Message, answer: str) -> Message:
        link = self.link
        if not isinstance(link, Up):
            raise Unanswered("the companion link is down", NOT_CONNECTED["reason"])
        message = await _ask(link, request, answer, REPLY_TIMEOUT)
        if message is None and self.link is not link:
            raise Unanswered(
                "the companion link closed before the answer", NOT_CONNECTED["reason"]
            )
        if message is None:
            raise Unanswered(f"the companion did not answer within {REPLY_TIMEOUT} s")
        return message

    async def send_sms(self, address: str, text: str) -> Outcome:
        link = self.link
        if not isinstance(link, Up):
            return NOT_CONNECTED
        request = {"type": "send", "address": address, "text": text}
        return _reasoned(await _ask(link, request, "sent", SEND_TIMEOUT))

    async def put(
        self, shelf: Shelf, files: Files, id: str, data: bytes, last: bool, most: int
    ) -> None:
        link = self.link
        if not isinstance(link, Up):
            raise RequestError("the companion link is down", NOT_CONNECTED["reason"])
        shelf.admit(files, link, id, data, most)
        file = files.append(link, secrets.token_hex(16), id, data)
        request = {
            "type": "piece",
            "stream": file.stream,
            "data": base64.b64encode(data).decode(),
            "last": last,
        }
        if not last:
            link.send(request)
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    await link.writer.drain()
            except (ConnectionError, TimeoutError):
                raise files.lose(id, file) from None
            return
        answer = await _ask(link, request, "stored", REPLY_TIMEOUT)
        if not file.stored(answer):
            if answer is not None and "reason" in answer:
                self.log(f"{self.name}: a file was not stored: {answer['reason']}")
            raise files.lose(id, file)
        files.end(id, file)
        link.fetches[file.stream] = asyncio.get_running_loop().create_future()

    def clear(self, files: Files) -> None:
        streams = [file.stream for file in files.all_on(self.link)]
        if isinstance(self.link, Up) and streams:
            self.link.send({"type": "clear", "streams": streams})
            for stream in streams:
                _settle(self.link.fetches.pop(stream, None), False)

    async def fetched(self, file: Ready, timeout: float) -> bool:
        assert isinstance(self.link, Up)
        fetch = self.link.fetches[file.stream]
        await asyncio.wait({fetch}, timeout=timeout)
        if fetch.done() and not fetch.result():
            raise lost()
        return fetch.done()

    async def share(
        self, link: Up, start: Callable[[str], Awaitable[Started]]
    ) -> Outcome:
        id = _awaited(link)
        self.may_go_on = True
        try:
            match await start(id):
                case Failed(reason, detail=detail):
                    failed = {"outcome": "failed", "reason": str(reason)}
                    return failed if detail is None else failed | {"detail": detail}
                case Done() | Unknown():
                    return _reasoned(await _reply(link, id, "shared", SHARE_TIMEOUT))
        finally:
            link.replies.pop(id, None)

    async def withdraw(self) -> list[str] | None:
        link = self.link
        if not self.may_go_on:
            return []
        if not isinstance(link, Up):
            return None
        answer = await _ask(link, {"type": "withdraw"}, "withdrawn", REPLY_TIMEOUT)
        if answer is None:
            return None
        self.may_go_on = False
        for stream in answer["streams"]:
            _settle(link.fetches.pop(stream, None), False)
        return answer["streams"]

    def watch(self, adapter: str) -> asyncio.Queue[Message]:
        queue: asyncio.Queue[Message] = asyncio.Queue()
        self.watchers.setdefault(adapter, set()).add(queue)
        return queue

    def unwatch(self, adapter: str, queue: asyncio.Queue[Message]) -> None:
        self.watchers.get(adapter, set()).discard(queue)


def _told(id: str, call: Call) -> Message:
    if call.state == "ringing":
        return {"event": "ringing", "call": id, "number": call.number}
    told = {"event": "dialing" if call.state == "dialing" else "active", "call": id}
    return told | _requested(call)


def _requested(call: Call) -> Message:
    return {"request": call.request} if call.dialed else {}


async def _beat(up: Up) -> None:
    await up.listed.wait()
    while True:
        up.send(PING)
        await asyncio.sleep(PERIOD)


async def _heard(reader: asyncio.StreamReader) -> Message | None:
    try:
        return await asyncio.wait_for(read_message(reader), SILENCE)
    except TimeoutError:
        raise LinkError(f"no line from the companion in {SILENCE} s") from None


async def _stated(reader: asyncio.StreamReader) -> dict[str, str]:
    keys: dict[str, str] = {}
    while (message := await read_message(reader)) is not None:
        if message.get("type") != "keys":
            raise LinkError(f"{message.get('type')!r} came before the keys")
        for entry in _field(message, "keys", list):
            if not isinstance(entry, dict):
                raise LinkError("keys: a key is not an object")
            keys[_field(entry, "key", str)] = _field(entry, "package", str)
        if message.get("last") is True:
            return keys
    raise LinkError("closed before the last of its keys")


async def _result(link: Up, request: Message) -> Outcome:
    return await _settled(_ask(link, request, "result", REPLY_TIMEOUT))


async def _settled(reply: Awaitable[Message | None]) -> Outcome:
    return _outcome(await reply)


def _outcome(answer: Message | None) -> Outcome:
    if answer is None:
        return UNKNOWN
    if answer["outcome"] == "executed":
        return EXECUTED
    result = {"outcome": "failed", "reason": "rejected"}
    if isinstance(detail := answer.get("reason"), str):
        result["detail"] = detail
    return result


def _reasoned(answer: Message | None) -> Outcome:
    if answer is None:
        return UNKNOWN
    return {k: answer[k] for k in ("outcome", "reason", "detail") if k in answer}


def _settle(fetch: asyncio.Future[bool] | None, fetched: bool) -> None:
    if fetch is not None and not fetch.done():
        fetch.set_result(fetched)


def _awaited(link: Up) -> str:
    id = secrets.token_hex(8)
    link.replies[id] = asyncio.get_running_loop().create_future()
    return id


def _ask(
    link: Up, request: Message, answer: str, timeout: float
) -> Awaitable[Message | None]:
    id = _awaited(link)
    link.send(request | {"id": id})
    return _reply(link, id, answer, timeout)


async def _reply(link: Up, id: str, answer: str, timeout: float) -> Message | None:
    future = link.replies[id]
    try:
        message = await unless_cut(asyncio.wait_for(future, timeout))
    except (TimeoutError, NotRun):
        return None
    finally:
        link.replies.pop(id, None)
    return message if message is not None and message["type"] == answer else None


async def _unreverse(phone: Adb, address: str, reversing: asyncio.Task[None]) -> None:
    with contextlib.suppress(CommandFailed):
        await reversing
    with contextlib.suppress(CommandFailed):
        await asyncio.to_thread(phone.unreverse, address)


async def open_companion(name: str, token: str, start: Start) -> socket.socket:
    phone = await asyncio.to_thread(connect, name)
    if isinstance(phone, Finding):
        raise LinkError(f"the phone is not ready: {phone.reason}")
    secret = secrets.token_hex(16)
    address = f"localabstract:{NAME}{secret}"
    directory = Path(os.environ["RUNTIME_DIRECTORY"]) / "companion"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f"{secrets.token_hex(4)}.sock"
    listener = socket.socket(socket.AF_UNIX)
    try:
        listener.bind(str(path))
        listener.listen(1)
        listener.setblocking(False)
        reversing = asyncio.create_task(
            asyncio.to_thread(phone.reverse, address, f"localfilesystem:{path}")
        )
        try:
            await asyncio.shield(reversing)
            await asyncio.to_thread(
                phone.shell_stdin,
                "am",
                start.command,
                "-n",
                start.component,
                "--es",
                "token",
                token,
                "--es",
                "address",
                address,
            )
            connection, _ = await asyncio.get_running_loop().sock_accept(listener)
            return connection
        finally:
            await asyncio.shield(_unreverse(phone, address, reversing))
    finally:
        listener.close()
        path.unlink(missing_ok=True)
