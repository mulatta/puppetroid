import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from statistics import median
from typing import Any

from fate import Fate, Read, Stream
from measure import Interruption, Measured, Sounds, p99
from naming import runs
from record import Given, Reached, Record, Sent, Tick
from script import TICK_MS

DISTURBED_MS = 5
FRAME_MS = 1
OLD_SOUND_MS = 10
ENOUGH_FRAMES = 500
LEAD_MS = 250
PIECE_MS = 40
ANSWER_MS = 20

type Numbers = dict[str, float | None]


class Limit(StrEnum):
    WHOLE = "the build carries the call to its end"
    SOUND = "every sample of an answer is played once and in order"
    HOLE = "no answer breaks off while its sound is there"
    SPEECH = "the vendor gets the samples of the caller as sent, once and in order"
    CLEAR = "every interruption gets one clear and nothing of the old answer after it"
    OLD_SOUND = f"at most one tick of old sound leaves, within {OLD_SOUND_MS} ms of it"
    HEARD = "the heard position is where the sound ends that the last mark covers"
    LEAD = f"at most {LEAD_MS} ms and a piece of an answer wait to leave"
    LET_GO = "every connection is let go after the call"
    ANSWER = f"the build adds at most {ANSWER_MS} ms to an answer that has its text"
    NEXT = "the same process carries the next call too"
    FRAME = f"p99 of the time added to a frame is at most {FRAME_MS} ms"


OF_THE_BENCH = ("late tick ms", "machine p99 ms")
OF_A_CUT = {Limit.CLEAR, Limit.OLD_SOUND, Limit.HEARD}


def _disturbed(late_ms: float, machine_ms: float) -> bool:
    return late_ms > DISTURBED_MS or machine_ms > FRAME_MS


class Outcome(StrEnum):
    PASSED = "passed"
    UNDECIDED = "undecided"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Finding:
    outcome: Outcome
    why: str = ""


@dataclass(frozen=True, slots=True)
class Run:
    script: str
    numbers: Numbers
    frames: list[float]
    found: dict[str, Finding] = field(default_factory=dict)
    conditions: dict[str, Any] = field(default_factory=dict)
    load: list[float] = field(default_factory=list)
    seconds: float = 0

    @property
    def disturbed(self) -> bool:
        late, machine = (self.numbers.get(name) or 0 for name in OF_THE_BENCH)
        return _disturbed(late, machine)


@dataclass(frozen=True, slots=True)
class Line:
    name: str
    count: int
    never: int
    least: float
    median: float
    most: float


@dataclass(frozen=True, slots=True)
class Move:
    name: str
    was: Line | None
    now: Line | None
    outside: int
    back: int


@dataclass(frozen=True, slots=True)
class Verdict:
    limit: Limit
    outcome: Outcome
    why: str


def numbers(got: Measured) -> Numbers:
    found: Numbers = {}
    for answer in got.answers:
        turn = f"turn {answer.turn}"
        found[f"{turn} total ms"] = answer.total
        found[f"{turn} build ms"] = answer.added
        found[f"{turn} share ms"] = answer.share
        found |= {f"{turn} {stage} ms": ms for stage, ms in answer.stages.items()}
        found[f"{turn} talked over samples"] = answer.talked_over
    for one in got.interruptions:
        cut = f"cut {one.turn}.{one.part}"
        found |= {
            f"{cut} into ms": one.into_ms,
            f"{cut} all sent": one.all_sent,
            f"{cut} clears": one.clears,
            f"{cut} clear ms": one.clear_ms,
            f"{cut} silence ms": one.silence_ms,
            f"{cut} sent after clear samples": one.sent_after,
            f"{cut} left after clear samples": one.left_after,
            f"{cut} last old tick ms": one.last_left_ms,
            f"{cut} heard error samples": one.heard_error,
            f"{cut} unproved samples": one.unproved,
            f"{cut} unused samples": one.unused,
        }
    for way, sounds in (("sound", got.out), ("speech", got.into)):
        fates = {
            fate: sounds.fates.count(fate)
            for fate in Fate
            if way == "sound" or fate not in (Fate.STALE, Fate.DROPPED, Fate.OVER)
        }
        found[f"{way} given out samples"] = sum(fates.values())
        found |= {f"{way} {fate} samples": count for fate, count in fates.items()}
        found[f"{way} gaps samples"] = sounds.fates.gaps
        found[f"{way} strange samples"] = sounds.strange
    found |= {
        "frame median ms": median(got.frames) if got.frames else None,
        "frame longest ms": max(got.frames, default=None),
        "largest lead ms": got.lead_ms,
        "let go ms": got.closed_ms,
        "late tick ms": got.late_ms,
        "machine p99 ms": got.machine_ms,
    }
    return found


def _broken(why: str, otherwise: Outcome = Outcome.FAILED) -> Finding:
    return Finding(otherwise, why) if why else Finding(Outcome.PASSED)


def _spoilt(sounds: Sounds, fates: Iterable[Fate]) -> Finding:
    strange = [f"{sounds.strange} strange samples"] if sounds.strange else []
    where = [why for fate in fates for why in sounds.where.get(fate, [])]
    return _broken("; ".join([*where, *strange]))


def _clear(cut: Interruption) -> Finding:
    after = f"{cut.sent_after} samples of the old answer were sent after it"
    wrong = [f"{cut.clears} clears"] if cut.clears != 1 else []
    return _broken(", ".join([*wrong, *([after] if cut.sent_after else [])]))


def _old_sound(cut: Interruption, rate: int) -> Finding:
    ms = cut.left_after * 1000 / rate
    why = ""
    if ms > TICK_MS:
        why = f"{ms:.0f} ms of old sound left after the clear"
    elif cut.last_left_ms is not None and cut.last_left_ms > OLD_SOUND_MS:
        why = f"old sound left {cut.last_left_ms:.1f} ms after the clear"
    if cut.sent_after:
        return _broken(why)
    return _broken(
        why and f"{why}, but the build sent none after it", Outcome.UNDECIDED
    )


def judged(got: Measured, rate: int) -> dict[str, Finding]:
    disturbed = _disturbed(got.late_ms, got.machine_ms)

    def in_time(why: str) -> Finding:
        if not why or not disturbed:
            return _broken(why)
        slow = f"{got.late_ms:.1f} ms for a tick, {got.machine_ms:.1f} ms for a trip"
        return Finding(Outcome.UNDECIDED, f"{why}, but the machine was slow: {slow}")

    def lead() -> Finding:
        most = LEAD_MS + PIECE_MS + got.reach_ms
        why = f"{got.lead_ms:.0f} ms, over the {most:.1f} ms allowed"
        if got.lead_ms > most + PIECE_MS + got.late_ms:
            return _broken(why)
        return in_time(why if got.lead_ms > most else "")

    def heard(cut: Interruption) -> Finding:
        if cut.told is None:
            return _broken("the build told no heard position")
        if cut.unproved:
            return _broken(f"{cut.unproved} samples more than the marks had proved")
        less = f"{cut.unused} samples less than the marks had proved"
        return in_time(less if cut.unused else "")

    late = [
        f"turn {one.turn}: {one.share:.1f} ms"
        for one in got.answers
        if one.share is not None and one.share > ANSWER_MS
    ]
    found = {
        Limit.WHOLE: Finding(Outcome.PASSED),
        Limit.ANSWER: in_time("; ".join(late)),
        Limit.SOUND: _spoilt(got.out, (fate for fate in Fate if fate is not Fate.LATE)),
        Limit.HOLE: in_time("; ".join(got.out.where.get(Fate.LATE, []))),
        Limit.SPEECH: _spoilt(got.into, Fate),
        Limit.LEAD: lead(),
        Limit.LET_GO: _broken(
            "a connection stayed open" if got.closed_ms is None else ""
        ),
    }
    cuts = got.interruptions
    found |= _each(Limit.CLEAR, cuts, _clear)
    found |= _each(
        Limit.OLD_SOUND,
        [cut for cut in cuts if cut.clears],
        lambda cut: _old_sound(cut, rate),
    )
    found |= _each(Limit.HEARD, cuts, heard)
    return {str(limit): finding for limit, finding in found.items()}


def _each(
    limit: Limit, cuts: list[Interruption], judge: Callable[[Interruption], Finding]
) -> dict[Limit, Finding]:
    found = [(cut, judge(cut)) for cut in cuts]
    if not found:
        return {}
    worst = _worst(finding.outcome for _, finding in found)
    said = (
        f"cut {cut.turn}.{cut.part}: {finding.why}"
        for cut, finding in found
        if finding.why and finding.outcome is worst
    )
    return {limit: Finding(worst, "; ".join(said))}


def _worst(outcomes: Iterable[Outcome]) -> Outcome:
    return max(outcomes, key=[*Outcome].index)


def _frames(taken: Iterable[Run]) -> list[float]:
    return [ms for run in taken if not run.disturbed for ms in run.frames]


def _speed(taken: list[Run]) -> Verdict:
    frames = _frames(taken)
    if missing := max(0, ENOUGH_FRAMES - len(frames)):
        slow = sum(run.disturbed for run in taken)
        why = (
            f"{missing} more frames are needed for a p99, {len(frames)} are here"
            f" and {slow} of {len(taken)} calls gave none for a slow machine"
        )
        return Verdict(Limit.FRAME, Outcome.UNDECIDED, why)
    slowest = p99(frames)
    outcome = Outcome.PASSED if slowest <= FRAME_MS else Outcome.FAILED
    why = f"{slowest:.2f} ms over {len(frames)} frames"
    return Verdict(Limit.FRAME, outcome, why)


def verdicts(taken: list[Run]) -> Iterator[Verdict]:
    for limit in Limit:
        if limit is Limit.FRAME:
            yield _speed(taken)
            continue
        found = [run.found[limit] for run in taken if limit in run.found]
        by = {
            outcome: [one for one in found if one.outcome is outcome]
            for outcome in Outcome
        }
        failed, passed, open_ = (
            by[one] for one in (Outcome.FAILED, Outcome.PASSED, Outcome.UNDECIDED)
        )
        if failed:
            why = f"{len(failed)} of {len(found)}: {failed[0].why}"
            yield Verdict(limit, Outcome.FAILED, why)
        elif passed:
            rest = f", the rest undecided: {open_[0].why}" if open_ else ""
            yield Verdict(limit, Outcome.PASSED, f"{len(passed)} of {len(found)}{rest}")
        elif open_:
            yield Verdict(limit, Outcome.UNDECIDED, open_[0].why)
        else:
            what = (
                "with an interruption" if limit in OF_A_CUT else "that comes to its end"
            )
            yield Verdict(limit, Outcome.UNDECIDED, f"a call {what} is needed")


def decided(taken: list[Run]) -> Outcome:
    return _worst(one.outcome for one in verdicts(taken))


def _by_name(taken: Iterable[Run]) -> dict[str, list[float | None]]:
    found: dict[str, list[float | None]] = {}
    for run in taken:
        for name, number in run.numbers.items():
            found.setdefault(name, []).append(number)
    return found


def _steady(taken: list[Run]) -> dict[str, list[float | None]]:
    calm = [run for run in taken if not run.disturbed] or taken
    timed = _by_name(calm)
    return {
        name: timed[name]
        if name.endswith(" ms") and name not in OF_THE_BENCH
        else every
        for name, every in _by_name(taken).items()
    }


def _line(name: str, every: list[float | None]) -> Line:
    some = [number for number in every if number is not None] or [float("nan")]
    never = every.count(None)
    return Line(name, len(every), never, min(some), median(some), max(some))


def summary(taken: list[Run]) -> Iterator[Line]:
    for name, every in _steady(taken).items():
        yield _line(name, every)


def _beyond(name: str, was: Line, every: list[float | None]) -> int:
    room = max(was.most - was.least, 1 if name.endswith(" ms") else 0)
    return sum(
        number is not None and (number > was.most + room or number < was.least - room)
        for number in every
    )


def moved(base: list[Run], other: list[Run]) -> list[Move]:
    was, now = _steady(base), _steady(other)
    found = []
    for name in was | now:
        if name not in was or name not in now:
            one = _line(name, was[name]) if name in was else None
            two = _line(name, now[name]) if name in now else None
            found.append(Move(name, one, two, 0, 0))
            continue
        one, two = _line(name, was[name]), _line(name, now[name])
        outside = _beyond(name, one, now[name])
        back = _beyond(name, two, was[name])
        apart = one.most < two.least or two.most < one.least
        if apart or outside or back or one.never * two.count != two.never * one.count:
            found.append(Move(name, one, two, outside, back))
    return found


def _spread(line: Line | None) -> str:
    if line is None:
        return f"{'absent':>34}"
    spread = f"{line.median:.2f} [{line.least:.2f}, {line.most:.2f}]"
    if line.never == line.count:
        spread = "never"
    elif line.never:
        spread += f" never {line.never}/{line.count}"
    return f"{spread:>34}"


def compared(base: list[Run], other: list[Run]) -> str:
    lines = [f"{len(base)} runs against {len(other)}"]
    for side, taken in (("base", base), ("other", other)):
        lines.append(f"  {side}: {_state(taken)}")
        lines += [
            f"  {side} FAILS {one.limit}: {one.why}"
            for one in verdicts(taken)
            if one.outcome is Outcome.FAILED
        ]
    found = moved(base, other)
    if found:
        lines.append(f"  {'':32}{'base':>34}{'other':>34}  other and base runs apart")
    for move in found:
        count = ""
        if move.was is not None and move.now is not None:
            count = (
                f"{f'{move.outside}/{move.now.count}':>7}"
                f"{f'{move.back}/{move.was.count}':>7}"
            )
        lines.append(f"  {move.name:32}{_spread(move.was)}{_spread(move.now)}  {count}")
    if not found:
        lines.append(f"  nothing left the spread of the base; {_widest(base, other)}")
    return "\n".join(lines)


def _widest(base: list[Run], other: list[Run]) -> str:
    now = {line.name: line for line in summary(other)}
    apart = {
        line.name: now[line.name].median - line.median
        for line in summary(base)
        if line.name.endswith(" ms") and line.never < line.count
    }
    name = max(apart, key=lambda one: abs(apart[one]))
    return f"the widest median apart is {name}, {apart[name]:+.2f}"


def _state(taken: list[Run]) -> str:
    loads = [load for run in taken for load in run.load]
    load = f"load {min(loads):.1f} to {max(loads):.1f}" if loads else "load unknown"
    disturbed = sum(run.disturbed for run in taken)
    return (
        f"{load}; {disturbed} of {len(taken)} runs had a slow machine and give no delay"
    )


def shown(taken: list[Run]) -> str:
    lines = [f"{key}: {value}" for key, value in taken[0].conditions.items()]
    lines.append(_state(taken))
    lines.append(f"{'':40}{'median':>10}{'least':>10}{'most':>10}{'never':>7}")
    for line in summary(taken):
        spread = f"{line.median:10.2f}{line.least:10.2f}{line.most:10.2f}"
        lines.append(f"{line.name:40}{spread}{line.never:7}")
    frames = _frames(taken)
    if len(frames) > 1:
        lines.append(
            f"{len(frames)} frames: median {median(frames):.2f} ms,"
            f" p99 {p99(frames):.2f} ms, longest {max(frames):.2f} ms"
        )
    return "\n".join(lines)


def ruled(taken: list[Run]) -> str:
    return "\n".join(
        f"{one.outcome:10}{one.limit} ({one.why})" for one in verdicts(taken)
    )


type Heard = Given | Reached | Sent | Tick


def _pcm(one: Heard) -> bytes:
    return one.played if isinstance(one, Tick) else one.pcm


def trace(record: Record, read: Read = runs) -> str:
    happened = sorted([*record.events, *record.ticks], key=lambda one: one.at)
    begun = record.ticks[0].at if record.ticks else 0
    sounds: dict[type[Heard], list[tuple[int, bytes]]] = {}
    for one in happened:
        if isinstance(one, Given | Reached | Sent | Tick):
            sounds.setdefault(type(one), []).append((one.at, _pcm(one)))
    streams = {
        kind: Stream(pieces, read if kind in (Given, Reached) else runs, record.rate)
        for kind, pieces in sounds.items()
    }
    lines = []
    for one in happened:
        line: dict[str, object] = {
            "ms": round((one.at - begun) / 1e6, 3),
            "what": type(one).__name__,
        }
        for name in one.__slots__[1:]:
            value = getattr(one, name)
            if not isinstance(value, bytes):
                line[name] = value
        if isinstance(one, Given | Reached | Sent | Tick):
            line["samples"] = len(_pcm(one)) // 2
            line["named"], line["strange"] = streams[type(one)].piece(one.at)
        lines.append(json.dumps(line, ensure_ascii=False) + "\n")
    return "".join(lines)


def load(path: Path) -> dict[str, list[Run]]:
    found: dict[str, list[Run]] = {}
    for text in path.read_text().splitlines():
        kept = json.loads(text)
        kept["found"] = {
            limit: Finding(Outcome(one["outcome"]), one["why"])
            for limit, one in kept["found"].items()
        }
        run = Run(**kept)
        found.setdefault(run.script, []).append(run)
    return found


def save(path: Path, run: Run) -> None:
    with path.open("a") as file:
        file.write(json.dumps(asdict(run)) + "\n")
