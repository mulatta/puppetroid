import asyncio
import contextlib
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Self, get_args

from . import MAX_LINE, Connection, frames
from .frames import MAX_SAMPLES, Audio, Clear, Frame, Mark

type Why = Literal["adapter", "remote", "link", "audio_link", "unattended", "other"]
type DialedWhy = Literal[
    "adapter", "remote", "link", "audio_link", "unattended", "limit", "other"
]
type Noted = Literal["closed", "exported"]
type Kept = Literal["closed", "cut"]
type Reason = Literal[
    "not_connected",
    "unknown_call",
    "not_ringing",
    "not_holder",
    "busy",
    "no_audio_link",
    "not_declared",
    "rejected",
]


@dataclass(frozen=True)
class Ringing:
    call: str
    number: str | None


@dataclass(frozen=True)
class Dialing:
    call: str
    request: str | None


@dataclass(frozen=True)
class Active:
    call: str


@dataclass(frozen=True)
class Ended:
    call: str
    why: Why


@dataclass(frozen=True)
class DialedActive:
    call: str
    request: str | None


@dataclass(frozen=True)
class DialedEnded:
    call: str
    request: str | None
    why: DialedWhy


type Event = Ringing | Active | Ended
type AnyEvent = Event | Dialing | DialedActive | DialedEnded


@dataclass(frozen=True)
class Executed:
    pass


@dataclass(frozen=True)
class Dialed:
    call: str


@dataclass(frozen=True)
class Failed:
    reason: Reason
    detail: str | None = None


@dataclass(frozen=True)
class Unknown:
    pass


type Outcome = Executed | Failed | Unknown


def _one_of[T](value: Any, kind: Any, name: str) -> T:
    if value not in get_args(kind.__value__):
        raise ValueError(f"{name} {value!r} is not one of {get_args(kind.__value__)}")
    return value


async def subscribe(connection: Connection) -> None:
    await connection.call("call.subscribe")


async def event(connection: Connection) -> Event:
    while True:
        told = await connection.event()
        if "request" in told:
            continue
        match told["event"]:
            case "ringing":
                return Ringing(told["call"], told["number"])
            case "active":
                return Active(told["call"])
            case "ended":
                return Ended(told["call"], _one_of(told["why"], Why, "why"))


async def events(connection: Connection) -> AsyncIterator[Event]:
    await subscribe(connection)
    while True:
        yield await event(connection)


async def any_event(connection: Connection) -> AnyEvent:
    while True:
        told = await connection.event()
        match told:
            case {"event": "ringing", "call": call, "number": number}:
                return Ringing(call, number)
            case {"event": "dialing", "call": call, "request": request}:
                return Dialing(call, request)
            case {"event": "active", "call": call, "request": request}:
                return DialedActive(call, request)
            case {"event": "active", "call": call}:
                return Active(call)
            case {"event": "ended", "call": call, "why": why, "request": request}:
                return DialedEnded(call, request, _one_of(why, DialedWhy, "why"))
            case {"event": "ended", "call": call, "why": why}:
                return Ended(call, _one_of(why, Why, "why"))


async def all_events(connection: Connection) -> AsyncIterator[AnyEvent]:
    await subscribe(connection)
    while True:
        yield await any_event(connection)


async def answer(connection: Connection, call: str, ref: str | None = None) -> Outcome:
    return _outcome(await connection.call("call.answer", ref, call=call))


def new_request() -> str:
    return secrets.token_hex(16)


async def dial(
    connection: Connection, number: str, request: str, ref: str | None = None
) -> Dialed | Failed | Unknown:
    result = await connection.call("call.dial", ref, number=number, request=request)
    outcome = _outcome(result)
    return Dialed(result["call"]) if isinstance(outcome, Executed) else outcome


async def end(
    connection: Connection, call: str, ref: str | None = None, held: bool = False
) -> Outcome:
    only = {"held": True} if held else {}
    return _outcome(await connection.call("call.end", ref, call=call, **only))


class Arriving(asyncio.StreamReader):
    def set_exception(self, exc: Exception) -> None:
        self.feed_eof()


class CallAudio:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        reading: asyncio.Transport,
        writer: asyncio.StreamWriter,
    ):
        self._reader = reader
        self._reading = reading
        self._writer = writer
        self._aborted = False

    @classmethod
    async def over(
        cls, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> Self:
        writing = writer.transport
        assert isinstance(writing, asyncio.Transport)
        writing.pause_reading()
        reader.feed_eof()
        arriving = Arriving(limit=MAX_LINE)
        arriving.feed_data(await reader.read())
        reading, _ = await asyncio.get_running_loop().create_unix_connection(
            lambda: asyncio.StreamReaderProtocol(arriving),
            sock=writer.get_extra_info("socket").dup(),
        )
        return cls(arriving, reading, writer)

    async def read(self) -> Frame | None:
        try:
            frame = await frames.read(self._reader)
        except frames.FrameError:
            if self._aborted:
                return None
            raise
        return None if self._aborted else frame

    async def _send(self, frame: Frame) -> None:
        self._writer.write(frames.encode(frame))
        await self._writer.drain()

    async def play(self, samples: bytes) -> None:
        for at in range(0, len(samples), MAX_SAMPLES):
            await self._send(Audio(samples[at : at + MAX_SAMPLES]))

    async def mark(self, name: str) -> None:
        await self._send(Mark(name))

    async def clear(self) -> None:
        await self._send(Clear())

    def finish(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            self._writer.write_eof()

    def abort(self) -> None:
        self._aborted = True
        self._reading.abort()
        self._writer.transport.abort()

    async def close(self) -> None:
        self._reading.close()
        self._writer.close()
        with contextlib.suppress(OSError):
            await self._writer.wait_closed()


async def audio(
    connection: Connection, call: str, ref: str | None = None, given: bool = False
) -> CallAudio | Failed | Unknown:
    own = await connection.another()
    only = {"given": True} if given else {}
    try:
        result, reader, writer = await own.leave("call.audio", ref, call=call, **only)
        outcome = _outcome(result)
        if isinstance(outcome, Executed):
            return await CallAudio.over(reader, writer)
    except BaseException:
        await own.close()
        raise
    await own.close()
    return outcome


async def recording(
    connection: Connection,
    call: str,
    event: Noted,
    pcm: str,
    file: str,
    ref: str,
    state: Kept,
    dropped: int,
    missing: int | None,
) -> None:
    known = {} if missing is None else {"missing": missing}
    await connection.call(
        "call.recording",
        ref,
        call=call,
        event=event,
        pcm=f"sha256:{pcm}",
        file=f"sha256:{file}",
        state=state,
        dropped=dropped,
        **known,
    )


def _outcome(result: dict[str, Any]) -> Outcome:
    match result["outcome"]:
        case "executed":
            return Executed()
        case "unknown":
            return Unknown()
        case "failed":
            return Failed(
                _one_of(result["reason"], Reason, "reason"), result.get("detail")
            )
        case other:
            raise ValueError(f"outcome {other!r} is not known")
