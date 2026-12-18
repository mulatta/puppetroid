import base64
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PIECE = 180000


class StreamError(Exception):
    pass


@dataclass(frozen=True)
class Whole:
    data: bytes
    sha256: str


@dataclass(frozen=True)
class Refused:
    reason: str
    ended: bool


type Stream = bytearray | Whole | Refused


def _string(piece: Mapping[str, Any], name: str) -> str:
    value = piece.get(name)
    if not isinstance(value, str):
        raise StreamError(f"piece: {name} is not a string")
    return value


def _size(stream: Stream) -> int:
    match stream:
        case bytearray():
            return len(stream)
        case Whole(data):
            return len(data)
        case Refused():
            return 0


def receive(
    streams: dict[str, Stream], piece: Mapping[str, Any], file: int, total: int
) -> None:
    name = _string(piece, "stream")
    try:
        data = base64.b64decode(_string(piece, "data"), validate=True)
    except ValueError as e:
        raise StreamError("piece: data is not base64") from e
    last = piece.get("last", False)
    if not isinstance(last, bool):
        raise StreamError("piece: last is not a boolean")
    digest = _string(piece, "sha256") if last else ""
    match streams.setdefault(name, bytearray()):
        case bytearray() as arriving:
            arriving += data
            if len(arriving) > file:
                streams[name] = Refused("too_large", last)
            elif last and hashlib.sha256(arriving).hexdigest() != digest:
                streams[name] = Refused("lost", True)
            elif last:
                streams[name] = Whole(bytes(arriving), digest)
        case Refused(reason, False):
            streams[name] = Refused(reason, last)
        case _:
            raise StreamError(f"piece: stream {name!r} has ended")
    held = sum(_size(stream) for stream in streams.values())
    for other, stream in streams.items():
        if held <= total:
            break
        if not isinstance(stream, Refused):
            held -= _size(stream)
            streams[other] = Refused("dropped", isinstance(stream, Whole))
