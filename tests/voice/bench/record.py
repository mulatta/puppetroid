import time
from dataclasses import dataclass, field
from typing import Literal

now = time.monotonic_ns


@dataclass(frozen=True, slots=True)
class Began:
    at: int
    turn: int
    part: int


@dataclass(frozen=True, slots=True)
class Finished:
    at: int
    turn: int
    part: int


@dataclass(frozen=True, slots=True)
class Given:
    at: int
    pcm: bytes


@dataclass(frozen=True, slots=True)
class Reached:
    at: int
    pcm: bytes


@dataclass(frozen=True, slots=True)
class Wrote:
    at: int
    turn: int
    part: int
    kind: Literal["started", "partial", "final"]


@dataclass(frozen=True, slots=True)
class Asked:
    at: int
    turn: int


@dataclass(frozen=True, slots=True)
class Thought:
    at: int
    text: str


@dataclass(frozen=True, slots=True)
class Told:
    at: int
    text: str


@dataclass(frozen=True, slots=True)
class Sounded:
    at: int
    answer: int
    first: int
    count: int


@dataclass(frozen=True, slots=True)
class Sent:
    at: int
    pcm: bytes


@dataclass(frozen=True, slots=True)
class Cleared:
    at: int


@dataclass(frozen=True, slots=True)
class Marked:
    at: int
    name: str


@dataclass(frozen=True, slots=True)
class Returned:
    at: int
    name: str


@dataclass(frozen=True, slots=True)
class Believed:
    at: int
    samples: int


@dataclass(frozen=True, slots=True)
class HungUp:
    at: int


@dataclass(frozen=True, slots=True)
class Opened:
    at: int
    vendor: str


@dataclass(frozen=True, slots=True)
class Closed:
    at: int
    vendor: str


type Event = (
    Began
    | Finished
    | Given
    | Reached
    | Wrote
    | Asked
    | Thought
    | Told
    | Sounded
    | Sent
    | Cleared
    | Marked
    | Returned
    | Believed
    | HungUp
    | Opened
    | Closed
)


@dataclass(frozen=True, slots=True)
class Tick:
    at: int
    late: int
    played: bytes


@dataclass(slots=True)
class Record:
    rate: int
    events: list[Event] = field(default_factory=list)
    ticks: list[Tick] = field(default_factory=list)
    reach: int = 40_000_000
    trips: list[int] = field(default_factory=list)
