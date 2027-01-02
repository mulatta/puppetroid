import base64
from collections.abc import Callable, Container
from enum import StrEnum
from typing import Any

from .selector import Selector, SelectorError, parse_selector

PROTOCOL = 2
MAX_REF = 128
PIECE = 180000
QUIET_MS = 1000
DAY = 86400
REST = 5
LEASE_TIMEOUT = 60
NO_LEASE = "this op needs lease.open first"
SECOND_LEASE = "this connection already holds or awaits a lease"
TIMED_OUT = "the lease timed out"
CLOSED = "the lease was closed"
IN_USE = "another party uses the screen"
SCREEN_IN_USE = "screen_in_use"

type Message = dict[str, Any]


class Until(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    IDLE = "idle"


class Axis(StrEnum):
    VERTICAL = "vertical"
    HORIZONTAL = "horizontal"


class Direction(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    UP = "up"
    DOWN = "down"


class RequestError(Exception):
    def __init__(self, error: str, reason: str | None = None, kept: str | None = None):
        super().__init__(error)
        self.reason = reason
        self.kept = error if kept is None else kept


def arg[T](args: Message, name: str, kind: type[T]) -> T:
    value = args.get(name)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise RequestError(f"{name} is not a {kind.__name__}")
    return value


def seconds(args: Message, name: str, least: int) -> int | None:
    if args.get(name) is None:
        return None
    value = arg(args, name, int)
    if not least <= value <= DAY:
        raise RequestError(f"{name} is not between {least} and {DAY}")
    return value


def flag(args: Message, name: str) -> bool:
    value = args.get(name, False)
    if not isinstance(value, bool):
        raise RequestError(f"{name} is not a boolean")
    return value


def named(args: Message, name: str) -> str:
    value = arg(args, name, str)
    if not value:
        raise RequestError(f"{name} is empty")
    return value


def whole(args: Message, name: str, most: int) -> int:
    value = arg(args, name, int)
    if not 0 <= value <= most:
        raise RequestError(f"{name} is not between 0 and {most}")
    return value


def choice[T](args: Message, name: str, choices: dict[str, T]) -> T:
    value = args.get(name)
    if not isinstance(value, str) or value not in choices:
        raise RequestError(f"{name} is not one of {', '.join(choices)}")
    return choices[value]


def selector(value: object, name: str) -> Selector:
    try:
        return parse_selector(value, name)
    except SelectorError as e:
        raise RequestError(str(e), kept=e.kept) from None


def ref(request: Message) -> str | None:
    given = request.get("ref")
    return given if isinstance(given, str) and 0 < len(given) <= MAX_REF else None


def _unknown_protocol(spoken: object, protocol: int) -> RequestError:
    speaks = f"is not known, the owner speaks {protocol}"
    return RequestError(f"protocol {spoken!r} {speaks}", kept=f"the protocol {speaks}")


def require_protocol(args: Message, protocol: int) -> None:
    spoken = arg(args, "protocol", int)
    if spoken != protocol:
        raise _unknown_protocol(spoken, protocol)


def request_args(
    request: Message, ops: Container[object], first: int, protocol: int
) -> Message:
    spoken = request.get("protocol", first)
    if type(spoken) is not int or spoken != protocol:
        raise _unknown_protocol(spoken, protocol)
    if request.get("op") not in ops:
        raise RequestError(f"unknown op {request.get('op')!r}", kept="unknown op")
    if request.get("ref") is not None and ref(request) is None:
        raise RequestError(f"ref is not a string of 1 to {MAX_REF} characters")
    args = request.get("args", {})
    if not isinstance(args, dict):
        raise RequestError("args is not an object")
    return args


def hello_name(args: Message, registered: Container[str], protocol: int) -> str:
    name = arg(args, "adapter", str)
    require_protocol(args, protocol)
    if name not in registered:
        raise RequestError(
            f"no adapter {name!r} is registered",
            kept="no adapter of this name is registered",
        )
    return name


def lease_times(args: Message, usual: int, longest: int) -> tuple[int, int | None]:
    timeout = seconds(args, "timeout", 1) or usual
    if timeout > longest:
        raise RequestError(f"timeout is more than the device's {longest} s")
    return timeout, seconds(args, "wait", 0)


def not_free(wait: int | None) -> str:
    return f"the write turn was not free within {wait} s"


def rest_time(args: Message, longest: Callable[[], int]) -> int | None:
    if args.get("then") is None:
        if args.get("rest") is not None:
            raise RequestError("rest goes with then")
        return None
    choice(args, "then", {"read": None})
    if args.get("rest") is None:
        return min(REST, longest())
    return whole(args, "rest", longest())


def awaited(
    args: Message, longest: Callable[[], int]
) -> tuple[Until, Selector | None, int]:
    until = choice(args, "until", {until.value: until for until in Until})
    timeout = whole(args, "timeout", longest())
    if until is not Until.IDLE:
        return until, selector(args.get("selector"), "selector"), timeout
    if args.get("selector") is not None:
        raise RequestError("a wait until idle takes no selector")
    return until, None, timeout


def axis(args: Message) -> Axis:
    if args.get("direction") is None:
        return Axis.VERTICAL
    return choice(args, "direction", {axis.value: axis for axis in Axis})


def direction(args: Message) -> Direction:
    return choice(args, "direction", {d.value: d for d in Direction})


def piece(data: bytes, offset: int, size: int) -> Message:
    return {
        "data": base64.b64encode(data).decode(),
        "last": offset + len(data) == size,
    }
