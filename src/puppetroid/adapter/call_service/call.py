from collections.abc import Container
from dataclasses import dataclass, field
from enum import Enum, auto
from hmac import compare_digest
from typing import Literal

from .holds import Began
from .recordings import Record

type State = Literal["dialing", "ringing", "active", "ended"]
type Shown = State | Literal["withdrawn"]
type Caller = Literal["listed", "stranger"]
type HeldBy = Literal["you", "another"]
type Right = Literal["none", "listed", "any"]
type Cause = Literal["client", "unattended", "time_limit"]
type Why = Cause | Literal["remote", "link", "audio_link", "owner", "other"]
type Error = Literal[
    "another_run",
    "not_found",
    "held_by_another",
    "not_held",
    "not_ringing",
    "not_active",
    "ending",
    "ended",
    "busy",
    "no_audio_link",
    "rejected",
    "not_connected",
    "unknown",
    "dial_not_allowed",
    "number_not_allowed",
    "invalid_number",
    "idempotency_conflict",
    "dial_limit",
]


@dataclass(frozen=True, slots=True)
class Client:
    name: str
    take: bool = False
    dial: Right = "none"
    record: Record = "sent"


@dataclass(frozen=True, slots=True)
class Name:
    client: str
    key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Hold:
    value: str = field(repr=False)
    name: Name
    began: Began


@dataclass(frozen=True, slots=True)
class Call:
    id: str
    run: int
    rev: int
    number: str | None = field(repr=False)
    state: State
    served: bool = False
    listed: bool = False
    hold: Hold | None = None
    dial: Name | None = None
    why: Why | None = None

    @property
    def over(self) -> bool:
        return self.state == "ended"

    @property
    def visible(self) -> bool:
        return self.served or self.hold is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class View:
    id: str
    run: int
    rev: int
    number: str | None = field(default=None, repr=False)
    caller: Caller | None = None
    state: Shown
    held_by: HeldBy | None = None
    hold: str | None = field(default=None, repr=False)
    hold_key: str | None = field(default=None, repr=False)
    dial_key: str | None = field(default=None, repr=False)
    why: Why | None = None


def view(call: Call, client: str) -> View:
    if not call.visible:
        return View(id=call.id, run=call.run, rev=call.rev, state="withdrawn")
    hold, dial = call.hold, call.dial
    mine = hold if hold is not None and hold.name.client == client else None
    return View(
        id=call.id,
        run=call.run,
        rev=call.rev,
        number=call.number if call.served or mine else None,
        caller="listed" if call.listed else "stranger",
        state=call.state,
        held_by=None if hold is None else "you" if mine else "another",
        hold=mine.value if mine and not call.over else None,
        hold_key=mine.name.key if mine else None,
        dial_key=dial.key if dial is not None and dial.client == client else None,
        why=call.why,
    )


@dataclass(frozen=True, slots=True)
class Answer:
    run: int
    key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Take:
    run: int
    key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class GiveUp:
    run: int
    key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class End:
    run: int
    hold: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Open:
    run: int
    hold: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Decline:
    run: int


type Request = Answer | Take | GiveUp | End | Open | Decline


@dataclass(frozen=True, slots=True)
class Moment:
    run: int
    call: Call | None
    used: Container[Name] = ()
    answering: bool = False
    ending: bool = False


class Go(Enum):
    ACT = auto()
    SAME = auto()
    OVER = auto()


type Verdict = Go | Error


def judged(now: Moment, by: Client, request: Request) -> Verdict:
    if request.run != now.run:
        return "another_run"
    call = now.call
    if call is None or not call.visible:
        return "not_found"
    if call.over:
        return "ended" if isinstance(request, Answer | Take | Open) else Go.OVER
    hold = call.hold
    match request:
        case Answer(key=key) | Take(key=key):
            name = Name(by.name, key)
            if hold is not None and hold.name == name:
                return Go.SAME
            if name in now.used:
                return "not_held"
            if now.ending:
                return "ending"
            return _ringing(call) if isinstance(request, Answer) else _taking(now, by)
        case GiveUp(key=key):
            held = hold is not None and hold.name == Name(by.name, key)
            return Go.ACT if held else "not_held"
        case End(hold=value) | Open(hold=value):
            held = (
                hold is not None
                and hold.name.client == by.name
                and compare_digest(hold.value.encode(), value.encode())
            )
            return Go.ACT if held else "not_held"
        case Decline():
            return _ringing(call)


def _ringing(call: Call) -> Verdict:
    if call.state != "ringing":
        return "not_ringing"
    return Go.ACT if call.hold is None else "held_by_another"


def _taking(now: Moment, by: Client) -> Verdict:
    assert now.call is not None
    hold = now.call.hold
    if hold is None:
        return "not_held"
    if hold.name.client != by.name and not by.take:
        return "held_by_another"
    if now.call.state != "active" or now.answering:
        return "not_active"
    return Go.ACT
