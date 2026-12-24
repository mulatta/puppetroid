import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .adapter.frames import FrameError, Tell

ADDRESS = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")
PASSKEY = re.compile(r"[0-9]{6}")
MAX_WINDOW = 600
MAX_WHY = 200


class LinkState(Enum):
    STARTING = "starting"
    UNBONDED = "unbonded"
    PAIRING = "pairing"
    AWAY = "away"
    HANDSHAKE = "handshake"
    IDLE = "idle"
    CARRYING = "carrying"
    DOWN = "down"


class Want(Enum):
    UP = "up"
    DOWN = "down"


@dataclass(frozen=True, slots=True)
class Moved:
    state: LinkState
    why: str | None = None


@dataclass(frozen=True, slots=True)
class Ends:
    host: str
    phone: str | None


@dataclass(frozen=True, slots=True)
class Asked:
    passkey: str


@dataclass(frozen=True, slots=True)
class Removed:
    pass


@dataclass(frozen=True, slots=True)
class Pair:
    seconds: int


@dataclass(frozen=True, slots=True)
class CancelPairing:
    pass


@dataclass(frozen=True, slots=True)
class Confirm:
    passkey: str


@dataclass(frozen=True, slots=True)
class Refuse:
    passkey: str


@dataclass(frozen=True, slots=True)
class CarriedNothing:
    pass


type FromHelper = Moved | Ends | Asked | Removed
type ToHelper = Want | Pair | CancelPairing | Confirm | Refuse | CarriedNothing


def _object(tell: Tell) -> dict[str, Any]:
    try:
        given = json.loads(tell.text)
    except (ValueError, RecursionError):
        given = None
    if not isinstance(given, dict):
        raise FrameError("tell: not a JSON object")
    return given


def _matching(value: Any, pattern: re.Pattern[str], what: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise FrameError(f"tell: {what} is malformed")
    return value


def _one_of[E: Enum](kind: type[E], value: Any, what: str) -> E:
    try:
        return kind(value)
    except ValueError:
        raise FrameError(f"tell: {what} is unknown") from None


def from_helper(tell: Tell) -> FromHelper:
    match _object(tell):
        case {"state": state, "why": None | str() as why, **rest} if not rest:
            if why is not None and len(why) > MAX_WHY:
                raise FrameError(f"tell: why is over {MAX_WHY} characters")
            if why is not None and not why.isprintable():
                raise FrameError("tell: why holds a character that does not print")
            return Moved(_one_of(LinkState, state, "the state"), why)
        case {"host": host, "phone": phone, **rest} if not rest:
            return Ends(
                _matching(host, ADDRESS, "the host's address"),
                None
                if phone is None
                else _matching(phone, ADDRESS, "the phone's address"),
            )
        case {"removed": "stranger", **rest} if not rest:
            return Removed()
        case {"passkey": passkey, **rest} if not rest:
            return Asked(_matching(passkey, PASSKEY, "the passkey"))
    raise FrameError("tell: unknown keys or a value of the wrong type")


def to_helper(tell: Tell) -> ToHelper:
    match _object(tell):
        case {"link": link, **rest} if not rest:
            return _one_of(Want, link, "the wanted link")
        case {"pair": "cancel", **rest} if not rest:
            return CancelPairing()
        case {"pair": seconds, **rest} if not rest and type(seconds) is int:
            if not 0 < seconds <= MAX_WINDOW:
                raise FrameError(f"tell: a window is 1 to {MAX_WINDOW} seconds")
            return Pair(seconds)
        case {"confirm": passkey, **rest} if not rest:
            return Confirm(_matching(passkey, PASSKEY, "the passkey"))
        case {"refuse": passkey, **rest} if not rest:
            return Refuse(_matching(passkey, PASSKEY, "the passkey"))
        case {"carried": "nothing", **rest} if not rest:
            return CarriedNothing()
    raise FrameError("tell: unknown keys or a value of the wrong type")


def tell(message: FromHelper | ToHelper) -> Tell:
    match message:
        case Moved(state, why):
            said = {"state": state.value, "why": why}
        case Ends(host, phone):
            said = {"host": host, "phone": phone}
        case Asked(passkey):
            said = {"passkey": passkey}
        case Removed():
            said = {"removed": "stranger"}
        case Want():
            said = {"link": message.value}
        case CancelPairing():
            said = {"pair": "cancel"}
        case Pair(seconds):
            said = {"pair": seconds}
        case Confirm(passkey):
            said = {"confirm": passkey}
        case Refuse(passkey):
            said = {"refuse": passkey}
        case CarriedNothing():
            said = {"carried": "nothing"}
    return Tell(json.dumps(said).encode())
