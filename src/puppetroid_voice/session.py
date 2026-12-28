from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from puppetroid_voice.brief import Brief


@dataclass(frozen=True, slots=True)
class CallId:
    value: str


@dataclass(frozen=True, slots=True)
class HoldValue:
    value: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("a hold has a value")


class Audio(Protocol):
    @property
    def rate(self) -> int: ...


class Reason(Enum):
    ENDED = "ended"
    LOST = "lost"
    ASKED = "asked"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Idle:
    def prepare(self, call: CallId, brief: Brief) -> "Prepared":
        return Prepared(call, brief)


@dataclass(frozen=True, slots=True)
class Prepared:
    call: CallId
    brief: Brief

    def run[A: Audio](self, hold: HoldValue, audio: A) -> "Running[A]":
        return Running(self.call, hold, audio)

    def close(self, reason: Reason) -> "Closing":
        return Closing(self.call, reason)


@dataclass(frozen=True, slots=True)
class Running[A: Audio]:
    call: CallId
    hold: HoldValue
    audio: A

    def close(self, reason: Reason) -> "Closing":
        return Closing(self.call, reason)


@dataclass(frozen=True, slots=True)
class Closing:
    call: CallId
    reason: Reason

    def rest(self) -> Idle:
        return Idle()


type Session[A: Audio] = Idle | Prepared | Running[A] | Closing
