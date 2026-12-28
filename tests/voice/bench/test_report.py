import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fate import Fate, Fates
from measure import Answer, Interruption, Measured, Sounds, Stage
from naming import named
from ranges import Ranges
from record import Cleared, Record, Sent, Tick
from report import (
    Finding,
    Limit,
    Outcome,
    Run,
    compared,
    decided,
    judged,
    load,
    moved,
    numbers,
    save,
    shown,
    summary,
    trace,
    verdicts,
)

RATE = 16000
STAGES = {
    Stage.CARRY: 1.0,
    Stage.HEAR: 2.0,
    Stage.WRITE: 200.0,
    Stage.DECIDE: 4.0,
    Stage.THINK: 250.0,
    Stage.MORE: 0.0,
    Stage.GATHER: 8.0,
    Stage.READ: 120.0,
    Stage.SPEAK: 16.0,
    Stage.QUEUE: 0.0,
    Stage.LEAVE: 10.0,
}
CUT = Interruption(
    turn=1,
    part=0,
    into_ms=100,
    all_sent=True,
    clears=1,
    clear_ms=30,
    silence_ms=40,
    sent_after=0,
    left_after=0,
    last_left_ms=-7,
    told=1600,
    heard_error=-320,
    unproved=0,
    unused=0,
)


def sounds(gaps: int = 0, strange: int = 0, **counts: int) -> Sounds:
    fates, at = Fates(gaps=gaps), 0
    for name, count in counts.items():
        fates.add(Fate[name], Ranges([(at, at + count)]))
        at += count
    return Sounds(fates, strange, {})


def measured(
    decide: float | None = 4,
    cut: Interruption = CUT,
    out: Sounds | None = None,
    into: Sounds | None = None,
    late: float = 1,
    lead: float = 280,
    machine: float = 0.5,
) -> Measured:
    stages = STAGES | {Stage.DECIDE: decide}
    known = [ms for ms in stages.values() if ms is not None]
    total = sum(known) if len(known) == len(stages) else None
    return Measured(
        answers=[Answer(0, stages, total, talked_over=0, waited=20)],
        interruptions=[cut],
        frames=[0.5, 0.25, 4.0],
        out=out or sounds(PLAYED=640),
        into=into or sounds(PLAYED=320),
        lead_ms=lead,
        reach_ms=44.5,
        machine_ms=machine,
        closed_ms=5,
        late_ms=late,
    )


def run(got: Measured, frames: tuple[float, ...] = (0.5, 0.25, 0.75)) -> Run:
    found = judged(got, RATE) | {str(Limit.NEXT): Finding(Outcome.PASSED)}
    return Run("plain", numbers(got), list(frames), found)


def ran(*decides: float | None) -> list[Run]:
    return [run(measured(decide=decide)) for decide in decides]


class NumbersTest(unittest.TestCase):
    def test_the_time_that_the_build_added(self):
        got = numbers(measured())
        self.assertEqual(got["turn 0 total ms"], 611)
        self.assertEqual(got["turn 0 build ms"], 30)
        self.assertEqual(got["turn 0 decide ms"], 4)
        self.assertEqual(got["cut 1.0 heard error samples"], -320)
        self.assertEqual(got["frame median ms"], 0.5)
        self.assertEqual(got["frame longest ms"], 4)
        self.assertEqual(got["late tick ms"], 1)
        self.assertEqual(got["largest lead ms"], 280)

    def test_every_fate_has_its_own_number(self):
        counts = {fate.name: 10 * at for at, fate in enumerate(Fate, 1)}
        got = numbers(measured(out=sounds(gaps=7, strange=3, **counts)))
        for fate in Fate:
            self.assertEqual(got[f"sound {fate} samples"], counts[fate.name])
        self.assertEqual(got["sound given out samples"], sum(counts.values()))
        self.assertEqual(got["sound gaps samples"], 7)
        self.assertEqual(got["sound strange samples"], 3)

        got = numbers(measured(into=sounds(strange=2, PLAYED=50, TWICE=20, LOST=30)))
        self.assertEqual(got["speech lost samples"], 30)
        self.assertEqual(got["speech twice samples"], 20)
        self.assertEqual(got["speech given out samples"], 100)
        self.assertEqual(got["speech strange samples"], 2)


class VerdictTest(unittest.TestCase):
    def of(self, outcome: Outcome, runs: list[Run]) -> dict[Limit, str]:
        return {one.limit: one.why for one in verdicts(runs) if one.outcome is outcome}

    def failed(self, runs: list[Run]) -> dict[Limit, str]:
        return self.of(Outcome.FAILED, runs)

    def undecided(self, runs: list[Run]) -> dict[Limit, str]:
        return self.of(Outcome.UNDECIDED, runs)

    def cut(self, changed: dict[str, Any], late: float = 1) -> list[Run]:
        return [run(measured(cut=replace(CUT, **changed), late=late), (0.2,) * 500)]

    def test_a_good_build_passes_every_limit(self):
        runs = [run(measured(), (0.2,) * 250)] * 2
        self.assertEqual(self.of(Outcome.PASSED, runs).keys(), set(Limit))
        self.assertIs(decided(runs), Outcome.PASSED)

    def test_a_limit_that_no_call_tried_is_undecided(self):
        got = replace(measured(), interruptions=[])
        runs = [run(got, (0.2,) * 500)]
        self.assertEqual(
            self.undecided(runs),
            dict.fromkeys(
                (Limit.CLEAR, Limit.OLD_SOUND, Limit.HEARD),
                "a call with an interruption is needed",
            ),
        )
        self.assertIs(decided(runs), Outcome.UNDECIDED)

    def test_a_call_that_broke_leaves_the_rest_undecided(self):
        runs = [Run("plain", {}, [], {Limit.WHOLE: Finding(Outcome.FAILED, "no")})]
        self.assertEqual(self.failed(runs), {Limit.WHOLE: "1 of 1: no"})
        self.assertEqual(self.undecided(runs).keys(), set(Limit) - {Limit.WHOLE})
        self.assertIs(decided(runs), Outcome.FAILED)

    def test_old_sound_that_leaves_late(self):
        for left, ms, why in (
            (320, 10, None),
            (321, 1, "20 ms of old sound left"),
            (320, 10.5, "left 10.5 ms after"),
        ):
            with self.subTest(left=left, ms=ms):
                late = {"left_after": left, "last_left_ms": ms}
                got = self.undecided(self.cut(late))
                self.assertEqual(self.failed(self.cut(late)), {})
                self.assertIn(why or "", got.get(Limit.OLD_SOUND, ""))
                self.assertEqual(Limit.OLD_SOUND in got, why is not None)
                mine = self.failed(self.cut(late | {"sent_after": 1}))
                self.assertEqual(Limit.OLD_SOUND in mine, why is not None)

    def test_an_interruption_with_no_clear(self):
        cut = self.cut({"clears": 0, "clear_ms": None, "last_left_ms": None})
        self.assertEqual(
            self.failed([*ran(4), *cut]), {Limit.CLEAR: "1 of 2: cut 1.0: 0 clears"}
        )

    def test_a_second_clear_and_a_sound_between_the_two(self):
        for changed, why in (
            ({"clears": 2}, "2 clears"),
            ({"sent_after": 1}, "1 samples of the old answer were sent after it"),
        ):
            with self.subTest(changed=changed):
                got = self.failed(self.cut(changed))
                self.assertEqual(list(got), [Limit.CLEAR])
                self.assertIn(why, got[Limit.CLEAR])

    def test_a_heard_position_that_the_marks_do_not_prove(self):
        nothing = {"told": None, "heard_error": None, "unproved": None, "unused": None}
        for changed, late in (
            (nothing, Outcome.FAILED),
            ({"unproved": 1}, Outcome.FAILED),
            ({"unused": 1}, Outcome.UNDECIDED),
        ):
            with self.subTest(changed=changed):
                self.assertEqual(list(self.failed(self.cut(changed))), [Limit.HEARD])
                self.assertIn(Limit.HEARD, self.of(late, self.cut(changed, late=6)))

    def test_an_answer_that_the_build_holds_back_fails(self):
        for decide, late, outcome in (
            (14, 1, Outcome.PASSED),
            (15, 1, Outcome.FAILED),
            (15, 6, Outcome.UNDECIDED),
        ):
            with self.subTest(decide=decide, late=late):
                got = [run(measured(decide=decide, late=late))]
                self.assertIn(Limit.ANSWER, self.of(outcome, got))

    def test_sound_that_nobody_named_fails(self):
        self.assertEqual(
            list(self.failed([run(measured(out=sounds(strange=1)))])), [Limit.SOUND]
        )

    def test_a_hole_is_the_fault_of_the_build_only_when_the_bench_was_in_time(self):
        hole = replace(sounds(gaps=16 * 50, LATE=9), where={Fate.LATE: ["a hole"]})
        for late, machine, outcome in (
            (5, 1, Outcome.FAILED),
            (6, 1, Outcome.UNDECIDED),
            (1, 1.1, Outcome.UNDECIDED),
        ):
            with self.subTest(late=late, machine=machine):
                got = measured(out=hole, late=late, machine=machine)
                self.assertIn("a hole", self.of(outcome, [run(got)])[Limit.HOLE])

    def test_a_build_that_sends_far_ahead(self):
        for lead, late, outcome in (
            (334.5, 1, Outcome.PASSED),
            (335, 5, Outcome.FAILED),
            (335, 6, Outcome.UNDECIDED),
            (381, 6, Outcome.FAILED),
        ):
            with self.subTest(lead=lead, late=late):
                got = self.of(outcome, [run(measured(lead=lead, late=late))])
                self.assertIn(Limit.LEAD, got)

    def test_an_undecided_call_is_set_aside_when_others_decide(self):
        hole = replace(sounds(gaps=16 * 50, LATE=9), where={Fate.LATE: ["a hole"]})
        runs = [run(measured(out=hole, late=10)), *ran(4, 5)]
        (why,) = (one.why for one in verdicts(runs) if one.limit is Limit.HOLE)
        self.assertNotIn(Limit.HOLE, self.undecided(runs) | self.failed(runs))
        self.assertTrue(why.startswith("2 of 3, the rest undecided: a hole"), why)

    def test_the_time_of_the_frames_is_judged_over_all_runs(self):
        good, bad = (0.2,) * 99 + (1.5,), (0.2,) * 98 + (1.5,) * 2
        for frames, failed in ((good, []), (bad, [Limit.FRAME])):
            runs = [run(measured(), frames)] * 5
            self.assertEqual(list(self.failed(runs)), failed)

    def test_too_few_frames_say_how_many_more_are_needed(self):
        for slow in (0.2, 1.5):
            with self.subTest(slow=slow):
                runs = [run(measured(), (0.2,) * 200 + (slow,) * 60)]
                self.assertIn(
                    "240 more frames are needed", self.undecided(runs)[Limit.FRAME]
                )

    def test_a_disturbed_run_gives_no_delay_but_is_judged_on_its_sound(self):
        late = run(measured(decide=90, late=6, out=sounds(strange=1)), (50.0,) * 500)
        got = [*ran(4, 5), late]
        self.assertEqual(list(self.failed(got)), [Limit.SOUND])
        lines = {line.name: line for line in summary(got)}
        self.assertEqual(lines["turn 0 decide ms"].most, 5)
        self.assertEqual(lines["late tick ms"].most, 6)
        self.assertEqual(lines["sound strange samples"].most, 1)
        self.assertIn("1 of 3 runs", shown(got))
        self.assertIn("500 more frames", self.undecided([late])[Limit.FRAME])

    def test_a_machine_that_is_slow_by_itself_leaves_the_frames_undecided(self):
        slow = (1.5,) * 500
        quiet, busy = (run(measured(machine=ms), slow) for ms in (1, 1.1))
        self.assertIn(Limit.FRAME, self.failed([quiet]))
        self.assertIn(
            "1 of 1 calls gave none for a slow machine",
            self.undecided([busy])[Limit.FRAME],
        )
        self.assertIn(
            "1.50 ms over 500 frames", self.failed([quiet, busy])[Limit.FRAME]
        )

    def test_the_shown_p99_is_that_of_the_slowest_frames(self):
        frames = tuple(at / 100 for at in range(1, 101))
        self.assertIn("p99 0.99 ms", shown([run(measured(), frames)]))


class CompareTest(unittest.TestCase):
    def found(self, base: list[Run], other: list[Run]) -> dict[str, int]:
        return {move.name: move.outside for move in moved(base, other)}

    def test_a_build_with_a_delay_in_one_stage(self):
        found = moved(ran(4, 5, 6), ran(304, 306, 305))
        by = {
            move.name: move.now.median - move.was.median
            for move in found
            if move.now is not None and move.was is not None
        }
        slower = (f"turn 0 {name} ms" for name in ("decide", "build", "share", "total"))
        self.assertEqual(by, dict.fromkeys(slower, 300))

    def test_a_stage_that_is_slow_only_sometimes(self):
        base, other = ran(4, 4.2, 4.1, 4.3), ran(4.1, 4, 114, 4.2)
        for found in (self.found(base, other), self.found(other, base)):
            self.assertIn("turn 0 decide ms", found)
        self.assertEqual(self.found(base, other)["turn 0 decide ms"], 1)
        self.assertRegex(compared(base, other), r"decide ms.*114.00\] +1/4 +0/4(\n|$)")
        self.assertRegex(compared(other, base), r"decide ms.*4.30\] +0/4 +1/4(\n|$)")

    def test_a_value_that_is_missing_in_some_runs(self):
        got = compared(ran(4, 5, 4), ran(4, None, 5))
        self.assertIn("turn 0 decide ms", got)
        self.assertIn("never 1/3", got)

    def test_one_lost_sample_in_one_run(self):
        lost = run(measured(out=sounds(PLAYED=639, LOST=1)))
        found = self.found(ran(4, 4, 4), [*ran(4, 4), lost])
        self.assertEqual(found["sound lost samples"], 1)

    def test_a_difference_inside_the_spread_has_not_moved(self):
        base, other = ran(4, 5, 9), ran(7, 8, 10)
        self.assertEqual(moved(base, other), [])
        self.assertIn("the widest median apart is", compared(base, other))
        self.assertIn("+3.00", compared(base, other))

    def test_a_thing_that_no_longer_happens_has_moved(self):
        other = [run(measured(cut=replace(CUT, clears=0, clear_ms=None)))] * 3
        got = compared(ran(4, 4, 4), other)
        self.assertEqual(
            list(self.found(ran(4, 4, 4), other)),
            ["cut 1.0 clears", "cut 1.0 clear ms"],
        )
        self.assertIn(f"other FAILS {Limit.CLEAR}", got)


class KeptTest(unittest.TestCase):
    def test_the_trace_has_every_event_and_tick_on_one_clock(self):
        record = Record(
            RATE,
            [Cleared(7_000_000), Sent(3_000_000, bytes(4) + named(40, 4))],
            [Tick(0, 9, bytes(8)), Tick(5_000_000, 0, named(40, 4) + b"\1\0")],
        )
        lines = [json.loads(line) for line in trace(record).splitlines()]
        self.assertEqual(
            [(line["ms"], line["what"], line.get("named")) for line in lines],
            [
                (0, "Tick", []),
                (3, "Sent", [[2, 40, 44]]),
                (5, "Tick", [[0, 40, 44]]),
                (7, "Cleared", None),
            ],
        )
        self.assertEqual((lines[0]["late"], lines[2]["strange"]), (9, 1))

    def test_the_trace_names_a_sound_that_was_cut_into_small_messages(self):
        sound = named(40, 4)
        record = Record(
            RATE, [Sent(1_000_000, sound[:7]), Sent(2_000_000, sound[7:] + b"\1\0")]
        )
        lines = [json.loads(text) for text in trace(record).splitlines()]
        self.assertEqual(
            [(line["named"], line["strange"]) for line in lines],
            [([[0, 40, 43]], 0), ([[0, 43, 44]], 1)],
        )

    def test_a_summary_counts_what_never_happened(self):
        missing = run(measured(cut=replace(CUT, clear_ms=None)))
        lines = {line.name: line for line in summary([*ran(4, 6, 5), missing])}
        clear = lines["cut 1.0 clear ms"]
        self.assertEqual((clear.count, clear.never), (4, 1))
        decide = lines["turn 0 decide ms"]
        self.assertEqual((decide.least, decide.median, decide.most), (4, 4.5, 6))

    def test_a_run_is_read_back_as_it_was_saved(self):
        one = replace(run(measured()), conditions={"rate": RATE}, load=[0.5, 1.5])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "runs.jsonl"
            save(path, one)
            save(path, one)
            self.assertEqual(load(path), {"plain": [one, one]})


if __name__ == "__main__":
    unittest.main()
