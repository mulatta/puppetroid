import math
from dataclasses import dataclass
from enum import Enum

from puppetroid_voice.speech import Context, Contexts


class Trouble(Enum):
    DEAD = "a service can no longer work"
    BEHIND = "the services do not take the sound of the caller"
    UNANSWERED = "the sound that the caller waits for does not come"
    QUIET = "nobody is heard"


@dataclass(frozen=True, slots=True)
class Patience:
    answer_s: float = 15.0
    quiet_s: float = 120.0
    ends: bool = True


@dataclass(slots=True)
class Vigil:
    patience: Patience
    contexts: Contexts
    heard: float
    moved: float = 0.0
    asked: int | None = None
    answering: bool = False
    worded: bool = False
    unread: bool = False
    ending: bool = False
    speaking: bool = False
    behind: float | None = None

    @property
    def owes(self) -> bool:
        return (
            self.asked is not None
            or self.answering
            or self.unread
            or self.ending
            or self.contexts.open is not None
        )

    def hears(self, at: float) -> None:
        self.heard = at

    def speaks(self, speaking: bool, at: float) -> None:
        self.speaking, self.heard = speaking, at

    def asks(self, question: int, at: float) -> None:
        if not self.owes:
            self.moved = at
        self.asked, self.worded = question, False

    def moves(self, at: float) -> None:
        self.moved = at

    def begins(self, at: float) -> None:
        self.moved, self.answering = at, True

    def words(self, at: float) -> None:
        self.moved = at
        if self.answering or self.asked is not None:
            self.worded = self.unread = True

    def says(self, context: Context, at: float) -> None:
        self.moved = at
        if self.asked is not None and context.began > self.asked:
            self.asked = None

    def has_read(self, at: float) -> None:
        self.moved, self.unread = at, False

    def answers_nothing_more(self, at: float) -> None:
        self.moved, self.answering = at, False
        if not self.worded:
            self.asked = None

    def is_cut(self, at: float = math.inf) -> None:
        if self.asked is not None and self.asked < at:
            self.asked = None
        self.answering = self.unread = False

    def ends(self, at: float) -> None:
        self.moved, self.ending = at, True

    def trouble(self, at: float, left: float) -> Trouble | None:
        self.moved = max(self.moved, left)
        self.heard = max(self.heard, left, at if self.speaking else 0.0)
        if self.behind is not None and at - self.behind >= self.patience.answer_s:
            self.behind = None
            return Trouble.BEHIND
        if self.owes and at - self.moved >= self.patience.answer_s:
            self.is_cut()
            self.moved = at
            return Trouble.UNANSWERED
        if at - self.heard >= self.patience.quiet_s:
            self.heard = at
            return Trouble.QUIET
        return None
