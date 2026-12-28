from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Literal, get_args

type Why = Literal[
    "client",
    "remote",
    "unattended",
    "time_limit",
    "audio_link",
    "link",
    "owner",
    "other",
]
type Caller = Literal["listed", "stranger"]
type Holder = Literal["you", "another"]
type Unplaced = Literal[
    "busy", "not_connected", "no_audio_link", "not_enabled", "rejected"
]

REMEMBERED = 100
WHYS: frozenset[Why] = frozenset(get_args(Why.__value__))
UNPLACED: frozenset[Unplaced] = frozenset(get_args(Unplaced.__value__))


class Unreadable(ValueError):
    pass


@dataclass(frozen=True, slots=True, kw_only=True)
class Seen:
    id: str
    run: int
    rev: int
    state: str
    held_by: Holder | None = None
    number: str | None = field(default=None, repr=False)
    caller: Caller | None = None
    hold: str | None = field(default=None, repr=False)
    hold_key: str | None = field(default=None, repr=False)
    dial_key: str | None = field(default=None, repr=False)
    why: Why | None = None
    since: int = field(default=0, compare=False)

    @property
    def on(self) -> bool:
        return self.state not in ("ended", "withdrawn")

    @property
    def free(self) -> bool:
        return self.state == "ringing" and self.held_by is None

    def held_with(self, key: str) -> bool:
        return self.on and self.hold is not None and self.hold_key == key


@dataclass(frozen=True, slots=True)
class Listed:
    run: int
    rev: int
    calls: tuple[Seen, ...]


@dataclass(frozen=True, slots=True)
class Missing:
    run: int
    rev: int
    id: str


@dataclass(frozen=True, slots=True)
class Started:
    run: int


type Fact = Seen | Listed | Missing | Started


@dataclass(frozen=True, slots=True)
class Known:
    run: int = 0
    listed: int = -1
    calls: Mapping[str, Seen] = MappingProxyType({})
    missing: Mapping[str, int] = MappingProxyType({})

    def on(self, id: str) -> Seen | None:
        call = self.calls.get(id)
        return call if call is not None and call.on else None


def learned(known: Known, fact: Fact) -> Known:
    if fact.run < known.run:
        return known
    if fact.run > known.run:
        known = Known(fact.run)
    match fact:
        case Seen():
            return _see(known, fact)
        case Listed():
            return _list(known, fact)
        case Missing():
            return _miss(known, fact)
        case Started():
            return known


def _see(known: Known, call: Seen) -> Known:
    before = known.calls.get(call.id)
    if before is not None and call.rev <= before.rev:
        return known
    absent = max(known.listed, known.missing.get(call.id, -1))
    if call.on and call.rev <= absent:
        return known
    missing = {
        id: rev for id, rev in known.missing.items() if id != call.id or rev >= call.rev
    }
    calls = {**known.calls, call.id: _since(before, call)}
    return replace(known, calls=calls, missing=missing)


def _since(before: Seen | None, call: Seen) -> Seen:
    goes_on = before is not None and before.on
    return replace(call, since=before.since if goes_on else call.rev)


def _list(known: Known, fact: Listed) -> Known:
    if fact.rev <= known.listed:
        return known
    missing = {id: rev for id, rev in known.missing.items() if rev > fact.rev}
    shown = {
        call.id: _since(known.calls.get(call.id), call)
        for call in fact.calls
        if call.rev > missing.get(call.id, -1)
    }
    newer = {id: call for id, call in known.calls.items() if call.rev > fact.rev}
    ended = [call for call in known.calls.values() if call.state == "ended"]
    newest = sorted(ended, key=lambda call: call.rev)[-REMEMBERED:]
    history = {call.id: call for call in newest}
    return Known(known.run, fact.rev, history | shown | newer, missing)


def _miss(known: Known, fact: Missing) -> Known:
    before = known.calls.get(fact.id)
    if before is not None and before.rev > fact.rev:
        return known
    if fact.rev <= known.missing.get(fact.id, -1):
        return known
    calls = {
        id: call for id, call in known.calls.items() if id != fact.id or not call.on
    }
    return replace(known, calls=calls, missing={**known.missing, fact.id: fact.rev})


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _holder(value: object) -> Holder | None:
    if value is None:
        return None
    return "you" if value == "you" else "another"


def _caller(value: object) -> Caller | None:
    if value is None:
        return None
    return "listed" if value == "listed" else "stranger"


def _why(value: Any) -> Why | None:
    if value is None:
        return None
    return value if value in WHYS else "other"


def seen(data: Any) -> Seen:
    match data:
        case {"id": str(id), "run": int(run), "rev": int(rev), "state": str(state)}:
            return Seen(
                id=id,
                run=run,
                rev=rev,
                state=state,
                held_by=_holder(data.get("held_by")),
                number=_text(data.get("number")),
                caller=_caller(data.get("caller")),
                hold=_text(data.get("hold")),
                hold_key=_text(data.get("hold_key")),
                dial_key=_text(data.get("dial_key")),
                why=_why(data.get("why")),
            )
    raise Unreadable("no call of the contract")


def listed(data: Any) -> Listed:
    match data:
        case {"run": int(run), "rev": int(rev), "calls": list(calls)}:
            return Listed(run, rev, tuple(map(seen, calls)))
    raise Unreadable("no list of calls of the contract")
