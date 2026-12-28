from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from naming import Run
from ranges import Ranges

type Read = Callable[[bytes], tuple[list[Run], int]]


class Fate(StrEnum):
    PLAYED = "played"
    LATE = "late"
    TWICE = "twice"
    DISORDERED = "out of order"
    STALE = "after its clear"
    SILENCED = "silenced"
    DROPPED = "dropped"
    OVER = "past the end"
    LOST = "lost"


FINE = {Fate.PLAYED, Fate.DROPPED, Fate.OVER}


@dataclass(frozen=True, slots=True)
class Play:
    at: int
    sounds: int
    place: int
    first: int
    end: int

    @property
    def names(self) -> Ranges:
        return Ranges([(self.first, self.end)])


class Stream:
    def __init__(
        self, pieces: Iterable[tuple[int, bytes]], read: Read, rate: int
    ) -> None:
        every = [(at, pcm) for at, pcm in pieces if pcm]
        self.rate = rate
        self.times = [at for at, _ in every]
        self.places: list[int] = []
        size = 0
        for _, pcm in every:
            self.places.append(size // 2)
            size += len(pcm)
        whole = b"".join(pcm for _, pcm in every)[: size // 2 * 2]
        self.samples = memoryview(whole).cast("h")
        found, self.strange = read(whole)
        self.plays = [play for run in found for play in self._split(run)]
        self.names = Ranges((run.first, run.end) for run in found)

    def _split(self, run: Run) -> Iterator[Play]:
        at, over = run.at, run.at + run.count
        while at < over:
            piece = bisect_right(self.places, at) - 1
            until = min([over, *self.places[piece + 1 : piece + 2]])
            first = run.first + at - run.at
            given = self.times[piece]
            sounds = given + self.lasts(at - self.places[piece])
            yield Play(given, sounds, at, first, first + until - at)
            at = until

    def lasts(self, samples: int) -> int:
        return samples * 1_000_000_000 // self.rate

    def silence(self, since: int, until: int) -> int:
        return self.samples[since:until].tolist().count(0)

    def piece(self, at: int) -> tuple[list[tuple[int, int, int]], int]:
        mine = [play for play in self.plays if play.at == at]
        since = self.place(at)
        until = self.place(at + 1)
        named = [(play.place - since, play.first, play.end) for play in mine]
        sounds = until - since - self.silence(since, until)
        return named, sounds - sum(end - first for _, first, end in named)

    def place(self, at: int) -> int:
        piece = bisect_left(self.times, at)
        return self.places[piece] if piece < len(self.places) else len(self.samples)

    def within(self, names: Ranges) -> Iterator[Play]:
        for play in self.plays:
            yield from cut(play, play.names & names, self.rate)


def cut(play: Play, names: Ranges, rate: int) -> Iterator[Play]:
    for first, end in names.parts:
        on = first - play.first
        sounds = play.sounds + on * 1_000_000_000 // rate
        yield Play(play.at, sounds, play.place + on, first, end)


@dataclass(frozen=True, slots=True)
class Stop:
    at: int
    fate: Fate


@dataclass(slots=True)
class Sound:
    answer: int
    made: list[tuple[int, int, int]]
    stop: Stop | None = None

    @property
    def first(self) -> int:
        return self.made[0][1]

    @property
    def end(self) -> int:
        return self.made[-1][2]

    @property
    def names(self) -> Ranges:
        return Ranges([(self.first, self.end)])

    def made_at(self, name: int) -> int:
        return next(at for at, _, end in self.made if name < end)


@dataclass(slots=True)
class Fates:
    names: dict[Fate, Ranges] = field(
        default_factory=lambda: dict.fromkeys(Fate, Ranges())
    )
    gaps: int = 0
    foreign: int = 0

    def add(self, fate: Fate, names: Ranges) -> None:
        self.names[fate] |= names

    def of(self, name: int) -> Fate:
        return next(fate for fate, names in self.names.items() if name in names)

    def count(self, fate: Fate) -> int:
        return self.names[fate].count


def due(sound: Sound, last: Play, rate: int, reach: int) -> int:
    dry = last.sounds + (last.end - last.first) * 1_000_000_000 // rate
    return max(dry, sound.made_at(last.end)) + reach


def _in_order(plays: list[Play]) -> set[int]:
    chains: list[list[int]] = []
    for at, play in enumerate(plays):
        if chains and plays[chains[-1][-1]].end == play.first:
            chains[-1].append(at)
        else:
            chains.append([at])
    best: list[tuple[int, int | None]] = []
    for number, chain in enumerate(chains):
        size = sum(plays[at].end - plays[at].first for at in chain)
        most, before = 0, None
        for earlier in range(number):
            fits = plays[chains[earlier][-1]].end <= plays[chain[0]].first
            if fits and best[earlier][0] > most:
                most, before = best[earlier][0], earlier
        best.append((most + size, before))
    kept: set[int] = set()
    at = max(range(len(best)), key=lambda one: best[one][0], default=None)
    while at is not None:
        kept.update(chains[at])
        at = best[at][1]
    return kept


def _silenced(sound: Sound, gone: tuple[int, int], sent: Stream, until: int) -> int:
    first, end = gone
    mine = [play for play in sent.within(sound.names)]
    before = [play for play in mine if play.end <= first]
    since = (
        before[-1].place + before[-1].end - before[-1].first
        if before
        else sent.place(sound.made[0][0])
    )
    later = (play.place for play in mine if play.first >= end and play.place >= since)
    until = min([*later, until, since + end - first])
    return sent.silence(since, until)


def follow(
    sounds: list[Sound], sent: Stream, heard: Stream, reach: int | None
) -> Fates:
    fates = Fates()
    rate = heard.rate
    made = Ranges(part for sound in sounds for part in sound.names.parts)
    old = [
        play
        for sound in sounds
        if sound.stop is not None and sound.stop.fate is Fate.DROPPED
        for play in sent.within(sound.names)
        if play.at > sound.stop.at
    ]
    played = Ranges()
    once: list[tuple[int, Play]] = []
    for play in heard.plays:
        mine = play.names & made
        fates.foreign += play.names.count - mine.count
        fates.add(Fate.TWICE, mine & played)
        fresh = mine - played
        played |= mine
        stale = fresh & Ranges((s.first, s.end) for s in old if s.at < play.at)
        fates.add(Fate.STALE, stale)
        for number, sound in enumerate(sounds):
            parts = (fresh - stale) & sound.names
            once += ((number, part) for part in cut(play, parts, rate))
    kept = _in_order([play for _, play in once])
    for at, (_, play) in enumerate(once):
        if at not in kept:
            fates.add(Fate.DISORDERED, play.names)
    fates.names[Fate.STALE] -= fates.names[Fate.TWICE]
    fates.names[Fate.DISORDERED] -= fates.names[Fate.TWICE]

    for number, sound in enumerate(sounds):
        mine = [once[at][1] for at in sorted(kept) if once[at][0] == number]
        last: Play | None = None
        late = False
        for play in mine:
            if last is not None:
                since = last.place + last.end - last.first
                missing = (Ranges([(last.end, play.first)]) - played).count
                extra = heard.silence(since, play.place) - missing
                if extra > 0:
                    dry = last.sounds + heard.lasts(last.end - last.first)
                    ready = sound.made_at(play.first)
                    late = (
                        reach is None
                        or ready + reach <= dry
                        or play.sounds - heard.lasts(missing) > max(dry, ready) + reach
                    )
                    fates.gaps += extra if late else 0
            fate = Fate.LATE if late else Fate.PLAYED
            fates.add(fate, play.names - fates.names[Fate.TWICE])
            last = play

        missing = sound.names - played
        reached = last.end if last is not None else sound.first
        tail = missing & Ranges([(reached, sound.end)])
        broken = missing - tail
        stop = sound.stop
        if tail and stop is not None:
            overdue = (
                stop.fate is Fate.OVER
                if last is None
                else reach is not None and due(sound, last, rate, reach) <= stop.at
            )
            before = Ranges(
                (play.first, play.end)
                for play in sent.within(sound.names)
                if play.at <= stop.at
            )
            furthest = before.parts[-1][1] if before else sound.first
            skipped = tail - before & Ranges([(sound.first, furthest)])
            broken |= tail if overdue else skipped
            fates.add(stop.fate, tail - broken)
        else:
            broken |= tail

        after = sounds[number + 1 :]
        until = sent.place(after[0].made[0][0]) if after else len(sent.samples)
        fates.add(Fate.LOST, broken & sent.names)
        for gone in (broken - sent.names).parts:
            silent = _silenced(sound, gone, sent, until)
            fates.add(Fate.SILENCED, Ranges([(gone[0], gone[0] + silent)]))
            fates.add(Fate.LOST, Ranges([(gone[0] + silent, gone[1])]))
    return fates
