import asyncio
import contextlib
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, get_args

from . import Connection, frames
from .frames import MAX_SAMPLES, Audio, Clear, Frame, Mark

type Why = Literal["adapter", "remote", "link", "audio_link", "unattended", "other"]
type DialedWhy = Literal[
    "adapter", "remote", "link", "audio_link", "unattended", "limit", "other"
]
type Noted = Literal["closed", "exported"]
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
    request: str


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
    request: str


@dataclass(frozen=True)
class DialedEnded:
    call: str
    request: str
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


class CallAudio:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self._reader = reader
        self._writer = writer

    async def read(self) -> Frame | None:
        try:
            return await frames.read(self._reader)
        except OSError:
            return None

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

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(OSError):
            await self._writer.wait_closed()


async def audio(
    connection: Connection, call: str, ref: str | None = None
) -> CallAudio | Failed | Unknown:
    own = await connection.another()
    try:
        result, reader, writer = await own.leave("call.audio", ref, call=call)
        outcome = _outcome(result)
    except BaseException:
        await own.close()
        raise
    if isinstance(outcome, Executed):
        return CallAudio(reader, writer)
    await own.close()
    return outcome


async def recording(
    connection: Connection, call: str, event: Noted, pcm: str, file: str, ref: str
) -> None:
    await connection.call(
        "call.recording",
        ref,
        call=call,
        event=event,
        pcm=f"sha256:{pcm}",
        file=f"sha256:{file}",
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
