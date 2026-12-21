from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, get_args

from . import Connection

type Why = Literal["adapter", "remote", "link", "other"]
type Reason = Literal[
    "not_connected", "unknown_call", "not_ringing", "busy", "rejected"
]


@dataclass(frozen=True)
class Ringing:
    call: str
    number: str | None


@dataclass(frozen=True)
class Active:
    call: str


@dataclass(frozen=True)
class Ended:
    call: str
    why: Why


type Event = Ringing | Active | Ended


@dataclass(frozen=True)
class Executed:
    pass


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


async def answer(connection: Connection, call: str, ref: str | None = None) -> Outcome:
    return _outcome(await connection.call("call.answer", ref, call=call))


async def end(connection: Connection, call: str, ref: str | None = None) -> Outcome:
    return _outcome(await connection.call("call.end", ref, call=call))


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
