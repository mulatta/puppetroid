import asyncio
import json
import struct
from dataclasses import dataclass
from typing import Any

HEADER = struct.Struct("!BH")
KINDS = START, AUDIO, MARK, CLEAR, STOP, TELL, GIVEN, CARRIED = range(1, 9)
SAMPLE = 2
MAX_SAMPLES = 65534
MAX_MARK = 64
MAX_TELL = 1024
MAX_RATE = 48000


class FrameError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Start:
    rate: int


@dataclass(frozen=True, slots=True)
class Audio:
    samples: bytes


@dataclass(frozen=True, slots=True)
class Mark:
    name: str


@dataclass(frozen=True, slots=True)
class Clear:
    pass


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class Tell:
    text: bytes


@dataclass(frozen=True, slots=True)
class Given:
    samples: bytes


@dataclass(frozen=True, slots=True)
class Carried:
    samples: int


type Frame = Start | Audio | Mark | Clear | Stop | Tell | Given | Carried


def _rate(value: Any) -> int:
    if type(value) is not int or not 0 < value <= MAX_RATE:
        raise FrameError(f"start: the rate is not between 1 and {MAX_RATE}")
    return value


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise FrameError("carried: the samples are not a count")
    return value


def _samples(samples: bytes, kind: str = "audio") -> bytes:
    if not 0 < len(samples) <= MAX_SAMPLES or len(samples) % SAMPLE:
        raise FrameError(
            f"{kind}: {len(samples)} bytes are not 1 to {MAX_SAMPLES // SAMPLE} samples"
        )
    return samples


def _name(name: bytes) -> bytes:
    if len(name) > MAX_MARK:
        raise FrameError(f"mark: a name of {len(name)} bytes is over {MAX_MARK}")
    return name


def _text(text: bytes) -> bytes:
    if len(text) > MAX_TELL:
        raise FrameError(f"tell: {len(text)} bytes are over {MAX_TELL}")
    return text


def encode(frame: Frame) -> bytes:
    match frame:
        case Start(rate):
            kind, payload = START, json.dumps({"rate": _rate(rate)}).encode()
        case Audio(samples):
            kind, payload = AUDIO, _samples(samples)
        case Mark(name):
            kind, payload = MARK, _name(name.encode())
        case Clear():
            kind, payload = CLEAR, b""
        case Stop():
            kind, payload = STOP, b""
        case Tell(text):
            kind, payload = TELL, _text(text)
        case Given(samples):
            kind, payload = GIVEN, _samples(samples, "given")
        case Carried(samples):
            kind, payload = CARRIED, json.dumps({"samples": _count(samples)}).encode()
    return HEADER.pack(kind, len(payload)) + payload


def _field(payload: bytes, name: str) -> Any:
    try:
        given = json.loads(payload)
    except (ValueError, RecursionError):
        given = None
    return given.get(name) if isinstance(given, dict) else None


def _decode(kind: int, payload: bytes) -> Frame:
    if kind == START:
        return Start(_rate(_field(payload, "rate")))
    if kind == CARRIED:
        return Carried(_count(_field(payload, "samples")))
    if kind == AUDIO:
        return Audio(_samples(payload))
    if kind == MARK:
        try:
            return Mark(_name(payload).decode())
        except UnicodeDecodeError:
            raise FrameError("mark: the name is not UTF-8") from None
    if kind == TELL:
        return Tell(_text(payload))
    if kind == GIVEN:
        return Given(_samples(payload, "given"))
    if payload:
        raise FrameError(f"a frame of kind {kind} has a payload")
    return Clear() if kind == CLEAR else Stop()


async def read(reader: asyncio.StreamReader) -> Frame | None:
    try:
        kind, size = HEADER.unpack(await reader.readexactly(HEADER.size))
    except asyncio.IncompleteReadError as e:
        if e.partial:
            raise FrameError("the stream ended inside a frame") from None
        return None
    if kind not in KINDS:
        raise FrameError(f"unknown kind {kind}")
    try:
        return _decode(kind, await reader.readexactly(size))
    except asyncio.IncompleteReadError:
        raise FrameError("the stream ended inside a frame") from None
