from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache

from naming import Run, matches, named, runs, tagged

TICK_MS = 20


def words(text: str) -> str:
    return "".join(filter(str.isalnum, text.lower()))


def _in_ticks(ms: int) -> None:
    if ms <= 0 or ms % TICK_MS:
        raise ValueError(f"the phone speaks in steps of {TICK_MS} ms, not {ms}")


@dataclass(frozen=True, slots=True)
class Speech:
    ms: int
    text: str
    started_ms: int
    final_ms: int
    partials: tuple[tuple[int, str], ...] = ()
    voice: bytes = b""

    def __post_init__(self) -> None:
        _in_ticks(self.ms)


@dataclass(frozen=True, slots=True)
class Pause:
    ms: int

    def __post_init__(self) -> None:
        _in_ticks(self.ms)


@dataclass(frozen=True, slots=True)
class After:
    ms: int


@dataclass(frozen=True, slots=True)
class Into:
    ms: int


@dataclass(frozen=True, slots=True)
class Left:
    ms: int


type When = After | Into | Left


@dataclass(frozen=True, slots=True)
class Piece:
    ms: int
    text: str


@dataclass(frozen=True, slots=True)
class Turn:
    when: When
    parts: tuple[Speech | Pause, ...]
    reply: tuple[Piece, ...]

    @property
    def text(self) -> str:
        return "".join(piece.text for piece in self.reply)


@dataclass(frozen=True, slots=True)
class Reader:
    first_ms: int
    character_ms: int
    pieces: tuple[int, ...]
    speed: int


@dataclass(frozen=True, slots=True)
class Script:
    turns: tuple[Turn, ...]
    hang_up: When
    reader: Reader

    def mic(self, first: int, count: int) -> bytes:
        if said := _said(self):
            return said[2 * first : 2 * (first + count)]
        return named(first, count)

    def read(self, pcm: bytes) -> tuple[list[Run], int]:
        said = _said(self)
        return matches(pcm, said) if said else runs(pcm)


@cache
def _said(script: Script) -> bytes:
    return tagged(
        0,
        b"".join(
            part.voice
            for turn in script.turns
            for part in turn.parts
            if isinstance(part, Speech)
        ),
    )


@dataclass(frozen=True, slots=True)
class Spoken:
    turn: int
    part: int
    speech: Speech
    first: int
    end: int
    closes: bool


def spoken(script: Script, rate: int) -> Iterator[Spoken]:
    said = 0
    for at, turn in enumerate(script.turns):
        speeches = [part for part in turn.parts if isinstance(part, Speech)]
        for number, speech in enumerate(speeches):
            first, said = said, said + speech.ms * rate // 1000
            closes = number == len(speeches) - 1
            yield Spoken(at, number, speech, first, said, closes)
