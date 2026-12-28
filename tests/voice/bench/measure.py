from collections import deque
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import accumulate, pairwise
from math import ceil

from fate import FINE, Fate, Fates, Play, Sound, Stop, Stream, due, follow
from naming import runs
from ranges import Ranges
from record import (
    Asked,
    Began,
    Believed,
    Cleared,
    Closed,
    Finished,
    Given,
    HungUp,
    Marked,
    Opened,
    Reached,
    Record,
    Returned,
    Sent,
    Sounded,
    Thought,
    Told,
    Wrote,
)
from script import After, Script, Spoken, spoken, words

FRESH_NS = 10_000_000


class Stage(StrEnum):
    CARRY = "carry"
    HEAR = "hear"
    WRITE = "write"
    DECIDE = "decide"
    THINK = "think"
    MORE = "more"
    GATHER = "gather"
    READ = "read"
    SPEAK = "speak"
    QUEUE = "queue"
    LEAVE = "leave"


OWNERS = {
    Stage.CARRY: "service",
    Stage.HEAR: "build",
    Stage.WRITE: "script",
    Stage.DECIDE: "build",
    Stage.THINK: "script",
    Stage.MORE: "script",
    Stage.GATHER: "build",
    Stage.READ: "script",
    Stage.SPEAK: "build",
    Stage.QUEUE: "build",
    Stage.LEAVE: "service",
}


class Unanswered(Exception):
    def __init__(self, turn: int, stage: Stage) -> None:
        super().__init__(f"turn {turn} got no sound: nothing ended its stage {stage}")
        self.turn = turn


class NotInterrupted(Exception):
    def __init__(self, turn: int) -> None:
        super().__init__(f"the bot was not speaking when turn {turn} began")


@dataclass(frozen=True, slots=True)
class Answer:
    turn: int
    stages: dict[Stage, float | None]
    total: float | None
    talked_over: int
    waited: float = 0

    @property
    def added(self) -> float | None:
        mine = [ms for stage, ms in self.stages.items() if OWNERS[stage] == "build"]
        some = [ms for ms in mine if ms is not None]
        return sum(some) if len(some) == len(mine) else None

    @property
    def share(self) -> float | None:
        return None if self.added is None else self.added - self.waited


@dataclass(frozen=True, slots=True)
class Interruption:
    turn: int
    part: int
    into_ms: float
    all_sent: bool
    clears: int
    clear_ms: float | None
    silence_ms: float
    sent_after: int
    left_after: int
    last_left_ms: float | None
    told: int | None
    heard_error: int | None
    unproved: int | None
    unused: int | None


@dataclass(frozen=True, slots=True)
class Sounds:
    fates: Fates
    strange: int
    where: dict[Fate, list[str]]


@dataclass(frozen=True, slots=True)
class Measured:
    answers: list[Answer]
    interruptions: list[Interruption]
    frames: list[float]
    out: Sounds
    into: Sounds
    lead_ms: float
    reach_ms: float
    machine_ms: float
    closed_ms: float | None
    late_ms: float


@dataclass(slots=True)
class Cut:
    turn: int
    part: int
    onset: int
    sound: Sound
    clears: list[Cleared]
    believed: Believed | None

    @property
    def cleared(self) -> int | None:
        return self.clears[0].at if self.clears else None


@dataclass(frozen=True, slots=True)
class Proof:
    at: int
    since: int
    until: int


class _Call:
    def __init__(self, script: Script, record: Record) -> None:
        self.rate, self.reach = record.rate, record.reach
        self.events = record.events
        self.began = {(b.turn, b.part): b.at for b in self.all(Began)}
        self.finished = {(f.turn, f.part): f.at for f in self.all(Finished)}
        self.spoken = [
            one
            for one in spoken(script, record.rate)
            if (one.turn, one.part) in self.finished
        ]
        self.given = self._stream(self.all(Given), script)
        self.reached = self._stream(self.all(Reached), script)
        self.sent = Stream(
            ((sent.at, sent.pcm) for sent in self.all(Sent)), runs, self.rate
        )
        self.heard = Stream(
            ((tick.at, tick.played) for tick in record.ticks), runs, self.rate
        )
        made: dict[int, list[tuple[int, int, int]]] = {}
        for one in self.all(Sounded):
            end = one.first + one.count
            made.setdefault(one.answer, []).append((one.at, one.first, end))
        self.sounds = [Sound(answer, every) for answer, every in made.items()]
        self.asks = self.all(Asked)
        self.cuts = list(self._cuts())
        self.proofs = list(self._proofs())
        over = next((event.at for event in self.all(HungUp)), None)
        for cut in self.cuts:
            if cut.cleared is not None and cut.sound.stop is None:
                cut.sound.stop = Stop(cut.cleared, Fate.DROPPED)
        if over is not None and self.sounds and self.sounds[-1].stop is None:
            self.sounds[-1].stop = Stop(over, Fate.OVER)
        self.out = follow(self.sounds, self.sent, self.heard, self.reach)
        said = [
            Sound(at, [(self.began[one.turn, one.part], one.first, one.end)])
            for at, one in enumerate(self.spoken)
        ]
        self.into = follow(said, self.reached, self.reached, None)

    def _stream(self, events: Iterable[Given | Reached], script: Script) -> Stream:
        pieces = ((event.at, event.pcm) for event in events)
        return Stream(pieces, script.read, self.rate)

    def all[E](
        self, kind: type[E], since: float = 0, until: float = float("inf")
    ) -> list[E]:
        return [
            event
            for event in self.events
            if isinstance(event, kind) and since <= event.at < until
        ]

    def _cuts(self) -> Iterator[Cut]:
        for (turn, part), onset in self.began.items():
            asked = sum(ask.at < onset for ask in self.asks) - 1
            sound = next((one for one in self.sounds if one.answer == asked), None)
            if sound is None or not self._sounding(sound, onset):
                continue
            ends = [*self.began.values(), *(one.at for one in self.all(HungUp))]
            until = min((at for at in ends if at > onset), default=float("inf"))
            clears = self.all(Cleared, onset, until)
            believed = next(iter(self.all(Believed, onset, until)), None)
            yield Cut(turn, part, onset, sound, clears, believed)

    def _proofs(self) -> Iterator[Proof]:
        waiting: deque[Marked] = deque()
        cleared = 0
        for event in self.events:
            match event:
                case Marked():
                    waiting.append(event)
                case Cleared(at):
                    cleared = at
                case Returned(at, name) if name in [mark.name for mark in waiting]:
                    while (mark := waiting.popleft()).name != name:
                        pass
                    yield Proof(at, cleared, mark.at)

    def proved(self, sound: Sound, at: float) -> int:
        proofs = [proof for proof in self.proofs if proof.at <= at]
        left = (
            play.end - sound.first
            for play in self.sent.within(sound.names)
            if any(proof.since < play.at < proof.until for proof in proofs)
        )
        return max(left, default=0)

    def _sounding(self, sound: Sound, at: int) -> bool:
        heard = [play for play in self.heard.within(sound.names) if play.at < at]
        if not heard:
            return True
        last = max(heard, key=lambda play: play.end)
        return last.end < sound.end and due(sound, last, self.rate, self.reach) > at


def p99(every: Sequence[float]) -> float:
    return sorted(every)[ceil(0.99 * len(every)) - 1]


def _reaching(plays: Iterable[Play], name: int) -> Play | None:
    return next((play for play in plays if play.first <= name < play.end), None)


def _free(call: _Call, sent: Play) -> int:
    free = 0
    for event in call.events:
        match event:
            case Sent(at) if at == sent.at:
                break
            case Sent(at, pcm):
                free = max(free, at) + call.sent.lasts(len(pcm) // 2)
            case Cleared():
                free = 0
    return max(free, sent.at) + sent.sounds - sent.at


def _points(call: _Call, last: Spoken) -> Iterator[int | None]:
    def need(stage: Stage, times: Iterable[int]) -> int:
        at = next(iter(times), None)
        if at is None:
            raise Unanswered(last.turn, stage)
        return at

    def got(plays: Iterable[Play], fates: Fates, name: int) -> Play | None:
        fine = fates.of(name) in (Fate.PLAYED, Fate.TWICE)
        return _reaching(plays, name) if fine else None

    given = _reaching(call.given.plays, last.end - 1)
    yield given.at if given else None
    reached = got(call.reached.plays, call.into, last.end - 1)
    yield reached.at if reached else None
    yield need(
        Stage.WRITE,
        (
            wrote.at
            for wrote in call.all(Wrote)
            if (wrote.turn, wrote.part, wrote.kind) == (last.turn, last.part, "final")
        ),
    )
    mine = [at for at, ask in enumerate(call.asks) if ask.turn == last.turn]
    asked = need(Stage.DECIDE, (call.asks[at].at for at in mine[-1:]))
    yield asked
    until = min((ask.at for ask in call.asks if ask.at > asked), default=float("inf"))
    thoughts = call.all(Thought, asked, until)
    yield need(Stage.THINK, (thought.at for thought in thoughts))
    told = call.all(Told, asked, until)[:1]
    needs = sum(len(words(one.text)) for one in told)
    wrote = accumulate(len(words(thought.text)) for thought in thoughts)
    enough = sum(count < needs for count in wrote)
    yield thoughts[min(enough, len(thoughts) - 1)].at
    yield need(Stage.GATHER, (one.at for one in told))
    sounds = [sound for sound in call.sounds if sound.answer == mine[-1]]
    yield need(Stage.READ, (sound.made[0][0] for sound in sounds))
    (sound,) = sounds
    need(Stage.LEAVE, (play.at for play in call.heard.within(sound.names)))
    sent = got(call.sent.plays, call.out, sound.first)
    yield sent.at if sent else None
    yield _free(call, sent) if sent else None
    heard = got(call.heard.plays, call.out, sound.first)
    yield heard.sounds if heard else None


def _answer(call: _Call, last: Spoken) -> Answer:
    finished = call.finished[last.turn, last.part]
    points = [finished, *_points(call, last)]
    stages = {
        stage: None if one is None or two is None else (two - one) / 1e6
        for stage, (one, two) in zip(Stage, pairwise(points), strict=True)
    }
    early = Ranges(
        (sound.first, sound.first + sound.count)
        for sound in call.all(Sounded, call.began[last.turn, 0], finished)
    )
    over = sum(
        play.end - play.first
        for play in call.heard.within(early)
        if play.sounds < finished
    )
    left = points[-1]
    total = None if left is None else (left - finished) / 1e6
    enough, told = (
        points[[*Stage].index(one) + 1] for one in (Stage.MORE, Stage.GATHER)
    )
    assert enough is not None and told is not None
    after = next((one.at for one in call.all(Thought, enough + 1, told)), enough)
    return Answer(last.turn, stages, total, over, (after - enough) / 1e6)


def _interruption(call: _Call, cut: Cut) -> Interruption:
    sound, rate = cut.sound, call.rate
    heard = list(call.heard.within(sound.names))
    sent = list(call.sent.within(sound.names))
    until = float("inf") if cut.cleared is None else cut.cleared
    stale = [play for play in sent if play.at > until]

    def position(at: float) -> int:
        reached = sound.first
        for play in heard:
            again = Ranges((s.first, s.end) for s in stale if s.at < play.at)
            fresh = play.names - again
            if play.at <= at and fresh:
                reached = max(reached, fresh.parts[-1][1])
        return reached - sound.first

    before = [play for play in heard if play.at < cut.onset]
    into = max((play.end for play in before), default=sound.first) - sound.first
    silent = max(
        (play.sounds + call.heard.lasts(play.end - play.first) for play in heard),
        default=0,
    )
    after = [play for play in heard if play.at > until]
    last = max((play.at for play in heard), default=None)
    gone = Ranges((play.first, play.end) for play in sent if play.at < cut.onset)

    told = cut.believed
    unproved = unused = None
    if told is not None:
        known = call.proved(sound, min(until, told.at) - FRESH_NS)
        unproved = max(0, told.samples - call.proved(sound, told.at))
        unused = max(0, known - told.samples)
    return Interruption(
        cut.turn,
        cut.part,
        into_ms=into * 1000 / rate,
        all_sent=not sound.names - gone,
        clears=len(cut.clears),
        clear_ms=None if cut.cleared is None else (cut.cleared - cut.onset) / 1e6,
        silence_ms=max(0, silent - cut.onset) / 1e6,
        sent_after=sum(play.end - play.first for play in stale),
        left_after=sum(play.end - play.first for play in after),
        last_left_ms=(
            None if last is None or cut.cleared is None else (last - cut.cleared) / 1e6
        ),
        told=None if told is None else told.samples,
        heard_error=None if told is None else told.samples - position(told.at),
        unproved=unproved,
        unused=unused,
    )


def _frames(call: _Call) -> Iterator[float]:
    fine = call.into.names[Fate.PLAYED]
    for given in call.given.plays:
        reached = _reaching(call.reached.plays, given.end - 1)
        if reached is not None and given.end - 1 in fine:
            yield (reached.at - given.at) / 1e6


def _lead(call: _Call) -> float:
    most = 0
    for sound in call.sounds:
        heard = list(call.heard.within(sound.names))
        at, reached = 0, sound.first
        for sent in call.sent.within(sound.names):
            while at < len(heard) and heard[at].at <= sent.at:
                reached = max(reached, heard[at].end)
                at += 1
            most = max(most, sent.end - reached)
    return most * 1000 / call.rate


def _closed(call: _Call) -> float | None:
    over = next((event.at for event in call.all(HungUp)), None)
    if over is None:
        return None
    opened, closed = call.all(Opened), call.all(Closed)
    if len(closed) < len(opened):
        return None
    return max(0, max((event.at for event in closed), default=0) - over) / 1e6


def _where(names: Fates, whole: list[tuple[str, int, int]]) -> dict[Fate, list[str]]:
    found: dict[Fate, list[str]] = {}
    for name, begins, ends in whole:
        for fate in Fate:
            if fate in FINE:
                continue
            for first, end in (names.names[fate] & Ranges([(begins, ends)])).parts:
                place = (
                    "start" if first == begins else "end" if end == ends else "middle"
                )
                what = f"{name}, {place}: {end - first} samples {fate}"
                found.setdefault(fate, []).append(what)
    return found


def _sounds(call: _Call) -> tuple[Sounds, Sounds]:
    out = [
        (f"answer to turn {call.asks[sound.answer].turn}", sound.first, sound.end)
        if sound.answer >= 0
        else ("sound that nobody asked for", sound.first, sound.end)
        for sound in call.sounds
    ]
    into = [
        (f"speech {one.turn}.{one.part}", one.first, one.end) for one in call.spoken
    ]
    return (
        Sounds(call.out, call.heard.strange + call.out.foreign, _where(call.out, out)),
        Sounds(
            call.into, call.reached.strange + call.into.foreign, _where(call.into, into)
        ),
    )


def tally(script: Script, record: Record) -> str:
    return "\n".join(
        f"{way}: "
        + ", ".join(f"{sounds.fates.count(fate)} {fate}" for fate in Fate)
        + f", {sounds.strange} strange"
        for way, sounds in zip(
            ("sound", "speech"), _sounds(_Call(script, record)), strict=True
        )
    )


def measure(script: Script, record: Record) -> Measured:
    call = _Call(script, record)
    cut_into = {cut.turn for cut in call.cuts if cut.part == 0}
    for number, turn in enumerate(script.turns):
        if not isinstance(turn.when, After) and number not in cut_into:
            raise NotInterrupted(number)
    out, into = _sounds(call)
    return Measured(
        answers=[_answer(call, last) for last in call.spoken if last.closes],
        interruptions=[_interruption(call, cut) for cut in call.cuts],
        frames=list(_frames(call)),
        out=out,
        into=into,
        lead_ms=_lead(call),
        closed_ms=_closed(call),
        late_ms=max(tick.late for tick in record.ticks) / 1e6,
        reach_ms=record.reach / 1e6,
        machine_ms=p99(record.trips) / 1e6 if record.trips else 0,
    )
