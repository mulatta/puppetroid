from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import Literal
from uuid import uuid4

from .facts import Fact, Known, Seen, Unplaced, Why

PAUSE_S = 0.5
SETTLE_S = 3.0
LONG_PAUSE_S = 1.0
PAUSES = {
    "busy": 2.0,
    "not_connected": LONG_PAUSE_S,
    "ending": SETTLE_S,
    "unknown": SETTLE_S,
}
SPENT = {"not_held", "not_connected", "busy", "no_audio_link", "rejected"}
PASSING = {
    "another_run",
    "busy",
    "ended",
    "ending",
    "held_by_another",
    "not_active",
    "not_found",
    "not_held",
    "not_ringing",
}
REPLACED = 4001
HOLD_IS_OVER = {4005, 4006}

type Loss = Literal[
    "taken",
    "answered",
    "released",
    "replaced",
    "withdrawn",
    "gone",
    "restarted",
    "closed",
]


@dataclass(frozen=True, slots=True)
class Ended:
    why: Why


@dataclass(frozen=True, slots=True)
class Lost:
    why: Loss


@dataclass(frozen=True, slots=True)
class Refused:
    status: int
    error: str | None


@dataclass(frozen=True, slots=True)
class NotPlaced:
    reason: Unplaced


@dataclass(frozen=True, slots=True)
class Unsure:
    pass


type Over = Ended | Lost | Refused | NotPlaced | Unsure


@dataclass(frozen=True, slots=True)
class Keyed:
    id: str
    run: int
    key: str = field(repr=False)


class Answer(Keyed):
    pass


class Take(Keyed):
    pass


class End(Keyed):
    pass


@dataclass(frozen=True, slots=True)
class Decline:
    id: str
    run: int


@dataclass(frozen=True, slots=True)
class PlaceDial:
    number: str = field(repr=False)
    key: str = field(repr=False)
    given_up: bool = False


@dataclass(frozen=True, slots=True)
class Open:
    id: str
    run: int
    hold: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Read:
    id: str


@dataclass(frozen=True, slots=True)
class ReadDial:
    key: str = field(repr=False)


type Act = Answer | Decline | End | PlaceDial
type Look = Read | ReadDial
type Handshake = Open | Take
type Request = Act | Look | Handshake


@dataclass(frozen=True, slots=True)
class Dial:
    state: str
    run: int = 0
    call: str | None = None
    hold: str | None = field(default=None, repr=False)
    reason: Unplaced = "rejected"

    @property
    def waits(self) -> bool:
        return self.state not in ("placed", "failed", "unknown")


@dataclass(frozen=True, slots=True)
class Reply:
    status: int = 0
    error: str | None = None
    facts: tuple[Fact, ...] = ()
    dial: Dial | None = None
    arrived: bool = True

    @property
    def refused(self) -> bool:
        return 400 <= self.status < 500

    @property
    def settles(self) -> bool:
        said = self.status == 200 or self.refused or self.error is not None
        return said or not self.arrived


LOST = Reply()
NEVER_LEFT = Reply(arrived=False)


class How(Enum):
    ANSWER = auto()
    TAKE = auto()
    DIAL = auto()
    DECLINE = auto()


class Aim(Enum):
    HAVE = auto()
    END = auto()
    LEAVE = auto()
    NOTHING = auto()


def _new_key() -> str:
    return str(uuid4())


@dataclass(frozen=True, slots=True)
class Want:
    how: How
    id: str | None = None
    run: int = 0
    number: str = field(default="", repr=False)
    key: str = field(default_factory=_new_key, repr=False)
    sure: bool = True
    sought: bool = True
    aim: Aim = Aim.HAVE
    had: bool = False
    again: bool = False
    closing: bool = False
    loose: int = 0
    ghosts: int = 0
    dial: Dial | None = None
    deaf: str | None = field(default=None, repr=False)
    past: int = -1
    stop: Over | None = None


@dataclass(frozen=True, slots=True)
class Plan:
    over: Over | None = None
    held: bool = False
    act: Act | None = None
    audio: Handshake | None = None
    look: Look | None = None
    at_once: bool = False
    done: bool = False


def aimed(want: Want, aim: Aim) -> Want:
    return want if want.aim is Aim.NOTHING else replace(want, aim=aim)


def _renewed(want: Want) -> Want:
    return Want(want.how, want.id, want.run, aim=want.aim, again=True)


def _refused(want: Want, reply: Reply, aim: Aim) -> Want:
    stop = want.stop or Refused(reply.status, reply.error)
    return replace(want, stop=stop, aim=aim)


def follow(want: Want, known: Known) -> Want:
    if want.how is How.DIAL and want.id is None and want.sure:
        for call in known.calls.values():
            if call.dial_key == want.key:
                want = replace(want, id=call.id, run=call.run, loose=0)
    call = _shown(want, known)
    if call is None:
        return want
    if call.hold_key == want.key:
        return replace(want, had=True)
    if want.how is How.ANSWER and want.had and want.aim is Aim.HAVE and call.free:
        return _renewed(want)
    return want


def _shown(want: Want, known: Known) -> Seen | None:
    if want.id is None or want.run != known.run:
        return None
    return known.calls.get(want.id)


def planned(want: Want, known: Known) -> Plan:
    over, hold = _over(want, known), _hold(want, known)
    shown = _shown(want, known)
    act, look = _act(want, known, hold), _look(want, over)
    left = want.aim in (Aim.LEAVE, Aim.NOTHING)
    return Plan(
        over=over,
        held=shown is not None and hold is not None and over is None,
        act=act,
        audio=None if left or over else _audio(want, known, hold),
        look=look,
        at_once=shown is None and (want.id is not None or left and want.dial is None),
        done=left and act is None and look is None and not _may_come(want, known),
    )


def _over(want: Want, known: Known) -> Over | None:
    if want.stop is not None or want.id is None:
        return want.stop
    if known.run > want.run:
        return Lost("restarted")
    call = known.calls.get(want.id)
    if call is None:
        return Lost("gone") if want.id in known.missing else None
    if call.state == "ended":
        return Ended(call.why or "other")
    if call.state == "withdrawn":
        return Lost("withdrawn")
    if call.held_with(want.key):
        return None
    if call.held_by is None:
        loss = Lost("released")
    else:
        made = want.had or want.how is How.DIAL
        loss = Lost("taken" if made else "answered")
    match want.how:
        case How.DECLINE:
            return None if call.free else loss
        case How.ANSWER if want.aim is Aim.HAVE and call.state != "active":
            return None
        case How.TAKE if not want.had and call.held_by is not None:
            return None
        case _:
            return loss


def _hold(want: Want, known: Known) -> str | None:
    call = _shown(want, known)
    if call is not None:
        return call.hold if call.held_with(want.key) else None
    if want.dial is None or want.run != known.run or want.id in known.missing:
        return None
    return want.dial.hold


def _may_come(want: Want, known: Known) -> bool:
    if want.aim is Aim.NOTHING or want.had or not want.loose:
        return False
    return want.id is None or want.run == known.run


def _act(want: Want, known: Known, hold: str | None) -> Act | None:
    call = _shown(want, known)
    free = call is not None and call.free
    match want.aim, want.how, want.id:
        case Aim.HAVE, How.DIAL, None if want.dial is None or not want.sure:
            return PlaceDial(want.number, want.key)
        case Aim.LEAVE, How.DIAL, None if _dialed_before(want, known):
            return PlaceDial(want.number, want.key, given_up=True)
        case Aim.HAVE, How.ANSWER, str(id) if free:
            return Answer(id, want.run, want.key)
        case Aim.HAVE, How.DECLINE, str(id) if free:
            return Decline(id, want.run)
        case ((Aim.END | Aim.LEAVE), _, str(id)) if not want.closing and (
            hold is not None or (_may_come(want, known) and id not in known.missing)
        ):
            return End(id, want.run, want.key)
    return None


def _dialed_before(want: Want, known: Known) -> bool:
    if want.dial is not None and want.dial.call is not None:
        return True
    return any(call.on and call.dial_key == want.key for call in known.calls.values())


def _look(want: Want, over: Over | None) -> Look | None:
    if want.aim is Aim.NOTHING:
        return None
    if want.id is not None:
        return None if over else Read(want.id)
    has = want.aim is Aim.HAVE
    waits = want.dial.waits if want.dial else has or (want.loose > 0 and want.sought)
    return ReadDial(want.key) if waits or has and not want.sure else None


def _audio(want: Want, known: Known, hold: str | None) -> Handshake | None:
    if want.id is None:
        return None
    if hold is not None:
        return None if hold == want.deaf else Open(want.id, want.run, hold)
    call = _shown(want, known)
    if (
        want.how is How.TAKE
        and want.aim is Aim.HAVE
        and call is not None
        and call.state == "active"
        and call.rev > want.past
    ):
        return Take(want.id, want.run, want.key)
    return None


def _counted(want: Want, request: Request, copies: int) -> Want:
    loose = copies if isinstance(request, Answer | Take | PlaceDial) else 0
    ghosts = copies if isinstance(request, Open | Take) else 0
    return replace(
        want,
        loose=max(0, want.loose + loose),
        ghosts=max(0, want.ghosts + ghosts),
    )


def sent(want: Want, request: Request) -> Want:
    return _counted(want, request, 1)


def replied(want: Want, request: Request, reply: Reply) -> tuple[Want, float]:
    pause = PAUSES.get(reply.error or "", PAUSE_S)
    if isinstance(request, Answer | Take) and request.key != want.key:
        return want, pause
    if reply.settles:
        want = _counted(want, request, -1)
    final = reply.refused and reply.error not in PASSING
    match request:
        case Answer():
            if reply.error in SPENT:
                want = _renewed(want)
            elif final:
                want = _refused(want, reply, want.aim)
        case Take():
            want = _taking(want, reply, final)
        case PlaceDial() | ReadDial():
            want = _dialing(want, request, reply)
        case Open():
            pause = min(pause, LONG_PAUSE_S)
            nowhere = reply.status == 404 and reply.error != "not_found"
            wrong = reply.status in (401, 426) or reply.error == "invalid_request"
            if nowhere or wrong:
                want = _refused(want, reply, want.aim)
        case End():
            if reply.status == 200 or reply.error in ("not_held", "unknown"):
                want = replace(want, loose=0, closing=True)
            elif reply.status == 401 or reply.error == "invalid_request":
                want = _refused(want, reply, Aim.NOTHING)
        case Decline():
            if final:
                want = _refused(want, reply, Aim.NOTHING)
            elif reply.status == 200:
                pause = SETTLE_S
        case Read():
            if reply.status == 401:
                want = _refused(want, reply, Aim.NOTHING)
    return want, pause


def _taking(want: Want, reply: Reply, final: bool) -> Want:
    if final or reply.error == "held_by_another":
        return _refused(want, reply, want.aim)
    if reply.error == "not_held":
        return replace(want, had=True)
    if reply.error == "not_active":
        shown = [fact.rev for fact in reply.facts if isinstance(fact, Seen)]
        return replace(want, past=max(shown, default=want.past))
    return want


def _dialing(want: Want, request: PlaceDial | ReadDial, reply: Reply) -> Want:
    asked = isinstance(request, PlaceDial)
    if reply.dial is not None:
        want = replace(want, dial=reply.dial, loose=0, sure=want.sure or asked)
        return _dialed(want, reply.dial) if want.sure else want
    stranger = reply.status == 401
    refused = reply.refused or reply.error == "not_connected"
    if not stranger and not (asked and refused):
        return want
    other = reply.error == "idempotency_conflict"
    want = replace(want, dial=None)
    if want.loose and not other:
        want = replace(want, stop=want.stop or Unsure())
    return _refused(want, reply, Aim.NOTHING if stranger or other else want.aim)


def _dialed(want: Want, dial: Dial) -> Want:
    match dial.state:
        case "placed":
            id, run = want.id or dial.call, want.run or dial.run
            return replace(want, id=id, run=run, had=True)
        case "failed":
            return replace(want, stop=want.stop or NotPlaced(dial.reason))
        case "unknown":
            return replace(want, stop=want.stop or Unsure())
    return want


def closed(want: Want, hold: str | None, code: int | None, ended: bool) -> Want:
    if code == REPLACED and want.ghosts:
        return replace(want, ghosts=want.ghosts - 1)
    if code == REPLACED:
        return replace(want, stop=want.stop or Lost("replaced"), aim=Aim.NOTHING)
    if ended or code in HOLD_IS_OVER:
        return replace(want, deaf=hold)
    return want
