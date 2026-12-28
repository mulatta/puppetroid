import logging
import time
from collections.abc import Callable
from enum import Enum, StrEnum, auto
from functools import partial
from itertools import pairwise

from puppetroid_voice.aside import aside

log = logging.getLogger(__name__)


class Point(Enum):
    FINAL = auto()
    ASKED = auto()
    THOUGHT = auto()
    WHOLE = auto()
    TOLD = auto()
    READ = auto()
    SPOKE = auto()
    LEFT = auto()


class Stage(StrEnum):
    DECIDE = "decide"
    THINK = "think"
    MORE = "more"
    GATHER = "gather"
    READ = "read"
    SPEAK = "speak"
    LEAVE = "leave"


def _log(stages: dict[Stage, float]) -> None:
    told = ", ".join(f"{stage} {ms:.1f}" for stage, ms in stages.items())
    log.info("an answer took %s ms", told)


class Trace:
    def __init__(
        self, tell: Callable[[dict[Stage, float]], None] | None = None
    ) -> None:
        self._tell = tell or _log
        self._at: dict[Point, int] = {}
        self._thoughts: list[tuple[int, int]] = []

    def note(self, point: Point, at: int | None = None, text: str = "") -> None:
        at = time.monotonic_ns() if at is None else at
        if point is Point.FINAL:
            self._at.clear()
            self._thoughts.clear()
        if point is Point.THOUGHT and Point.TOLD not in self._at:
            before = self._thoughts[-1][0] if self._thoughts else 0
            self._thoughts.append((before + _letters(text), at))
        if point in self._at:
            return
        if point is Point.TOLD:
            wanted = _letters(text)
            whole = (at for letters, at in self._thoughts if letters >= wanted)
            if (known := next(whole, None)) is not None:
                self._at[Point.WHOLE] = known
        self._at[point] = at
        if point is Point.LEFT:
            aside(partial(self._tell, self._stages()))

    def _stages(self) -> dict[Stage, float]:
        return {
            stage: (self._at[end] - self._at[begin]) / 1e6
            for stage, (begin, end) in zip(Stage, pairwise(Point), strict=True)
            if begin in self._at and end in self._at
        }


def _letters(text: str) -> int:
    return sum(not letter.isspace() for letter in text)
