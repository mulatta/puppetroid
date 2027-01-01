import base64
from collections.abc import Callable
from dataclasses import dataclass

from . import phone
from .adapter.nodes import Failed, Failure
from .phone import Call, Outcome, Point
from .reconcile import CommandFailed
from .uiautomator import CALL_TIMEOUT

LONGEST = 1200
MOST = 300_000

type Allowed = Callable[[str], bool]


class Outside(ValueError):
    pass


@dataclass(frozen=True)
class Pixel:
    x: int
    y: int


@dataclass(frozen=True)
class Front:
    package: str
    width: int
    height: int
    rotation: int
    windows: tuple[str, ...]


@dataclass(frozen=True)
class Taken:
    front: Front
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class Captured:
    taken: Taken
    jpeg: bytes


@dataclass(frozen=True)
class Kept:
    id: str
    version: int
    taken: Taken
    record: int | None = None


def _front(call: Call) -> Front:
    match call("front", [], CALL_TIMEOUT):
        case {
            "package": str(package),
            "width": int(width),
            "height": int(height),
            "rotation": int(rotation),
            "windows": list(windows),
        }:
            phone.in_front(package)
            return Front(package, width, height, rotation, tuple(map(str, windows)))
        case other:
            raise CommandFailed(f"front answered no window: {other!r}")


def _shot(call: Call, front: Front) -> Captured | Failed:
    match call("capture", [LONGEST, MOST], CALL_TIMEOUT):
        case {"secure": True}:
            return Failed(Failure.CAPTURE_BLOCKED)
        case {
            "top": int(top),
            "width": int(width),
            "height": int(height),
            "picture": str(picture),
        }:
            try:
                jpeg = base64.b64decode(picture)
            except ValueError as e:
                raise CommandFailed(f"capture answered no picture: {e}") from e
            return Captured(Taken(front, top, width, height), jpeg)
        case _:
            raise CommandFailed("capture answered no picture")


def capture(call: Call, allowed: Allowed) -> Captured | Failed:
    front = _front(call)
    if not allowed(front.package):
        return Failed(Failure.CAPTURE_NOT_ALLOWED)
    shot = _shot(call, front)
    after = _front(call)
    if not allowed(after.package):
        return Failed(Failure.CAPTURE_NOT_ALLOWED)
    if after != front:
        return Failed(Failure.MOVED)
    return shot


def point(taken: Taken, pixel: Pixel) -> Point:
    width, height, front = taken.width, taken.height, taken.front
    if not (0 <= pixel.x < width and 0 <= pixel.y < height):
        raise Outside(f"the point is outside the picture of {width}x{height}")
    return Point(
        (2 * pixel.x + 1) * front.width // (2 * width),
        taken.top + (2 * pixel.y + 1) * (front.height - taken.top) // (2 * height),
    )


def tap(call: Call, taken: Taken, at: Point, allowed: Allowed) -> Outcome:
    if _front(call) != taken.front:
        return Failed(Failure.STALE)
    if not allowed(taken.front.package):
        return Failed(Failure.CAPTURE_NOT_ALLOWED)
    return phone.tap(call, at, False)
