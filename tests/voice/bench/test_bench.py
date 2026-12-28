import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import report
import run
from faults import CUT, TALK
from measure import OWNERS, Measured, measure
from phone import Stuck
from report import Outcome, judged
from run import PLAIN, Net, take
from scripts import scripts

DELAY_MS = 400
CHUNK = 640
OFF = 16000


class BenchTest(unittest.TestCase):
    def ran(self, *faults: str) -> Measured:
        record = take(CUT, (*PLAIN, *faults), Net(delay_ms=1), seed=0)
        return measure(CUT, record)

    def assert_none_failed(self, got: Measured) -> None:
        found = judged(got, 16000)
        failed = [one.why for one in found.values() if one.outcome is Outcome.FAILED]
        self.assertEqual(failed, [])

    def test_a_plain_build_and_the_same_one_with_known_faults(self) -> None:
        good = self.ran()
        self.assertEqual([cut.turn for cut in good.interruptions], [1])
        (cut,) = good.interruptions
        self.assertIsNotNone(cut.clear_ms)
        self.assertEqual(cut.sent_after, 0)
        assert cut.heard_error is not None
        self.assertLessEqual(cut.heard_error, 0)
        self.assert_none_failed(good)
        self.assertIsNotNone(good.closed_ms)
        self.assertEqual(len(good.frames), 20)
        self.assertGreater(good.machine_ms, 0)
        for answer in good.answers:
            for stage, ms in answer.stages.items():
                self.assertGreaterEqual(-1 if ms is None else ms, 0, stage)

        bad = self.ran(
            f"--decide-ms={DELAY_MS}", "--stale-chunks=1", f"--heard-off={OFF}"
        )
        for answer in bad.answers:
            build = {
                stage: ms or 0
                for stage, ms in answer.stages.items()
                if OWNERS[stage] == "build"
            }
            slowest = max(build, key=lambda stage: build[stage])
            self.assertEqual(slowest, "decide")
            self.assertGreaterEqual(build[slowest], DELAY_MS)
        (cut,) = bad.interruptions
        self.assertEqual(cut.sent_after, CHUNK)
        assert cut.heard_error is not None
        self.assertGreater(cut.heard_error, 0)

    def test_a_build_that_ends_at_once_is_no_number(self) -> None:
        stderr = sys.stderr
        with self.assertRaisesRegex(Stuck, "the build ended with 3"):
            take(TALK, (sys.executable, "-c", "raise SystemExit(3)"), Net(), seed=0)
        self.assertIs(sys.stderr, stderr)

    @unittest.skipUnless("VOICE_BENCH_LINES" in os.environ, "no lines were made")
    def test_a_caller_with_a_voice(self) -> None:
        script = scripts()["voice"]
        got = measure(script, take(script, PLAIN, Net(delay_ms=1), seed=0))
        self.assert_none_failed(got)
        self.assertEqual([cut.turn for cut in got.interruptions], [1])
        self.assertTrue(all(answer.added is not None for answer in got.answers))


class CommandTest(unittest.TestCase):
    def command(self, *words: str) -> tuple[int, str]:
        said = io.StringIO()
        known = patch.object(run, "scripts", lambda: {"talk": TALK, "cut": CUT})
        with patch.object(sys, "argv", ["run", *words]), redirect_stdout(said), known:
            return run.main(), said.getvalue()

    def test_judge_takes_calls_until_every_limit_is_decided(self) -> None:
        enough = patch.object(report, "ENOUGH_FRAMES", 100)
        calm = patch.object(report.Run, "disturbed", False)
        fast = patch.object(report, "FRAME_MS", 1000)
        with TemporaryDirectory() as folder, enough, calm, fast:
            for build, code, rounds in ((PLAIN, 0, 2), ((*PLAIN, "--deaf"), 1, 1)):
                with self.subTest(build=build):
                    out = f"{folder}/{code}"
                    got, said = self.command("judge", out, "--", *build)
                    self.assertEqual(got, code, said)
                    kept = Path(out, "runs.jsonl").read_text().splitlines()
                    self.assertGreaterEqual(len(kept), 2 * rounds)
                    self.assertEqual(self.command("show", f"{out}/runs.jsonl")[0], code)

    def test_judge_gives_up_after_its_rounds(self) -> None:
        with TemporaryDirectory() as folder:
            got, said = self.command("judge", folder, "--rounds", "1", "--", *PLAIN)
        self.assertEqual(got, 3, said)

    def test_runs_of_other_conditions_are_not_mixed(self) -> None:
        with TemporaryDirectory() as folder:
            one, two = (str(Path(folder) / name) for name in ("one", "two"))
            take = ("take", one, "--script", "talk")
            code, said = self.command(*take)
            self.assertEqual(code, 3)
            self.assertRegex(said, r"(480|500) more frames are needed")
            self.assertIn(f"run.py judge {one} -- {' '.join(PLAIN)}", said)
            (kept,) = (Path(one) / "runs.jsonl").read_text().splitlines()
            conditions = json.loads(kept)["conditions"]
            self.assertEqual((conditions["rate"], conditions["delay_ms"]), (16000, 3))
            self.assertIn("plain.py", str(conditions["build"]))
            self.assertEqual(len(json.loads(kept)["load"]), 2)
            for other in (("--delay-ms", "9"), ("--", *PLAIN, "--decide-ms", "5")):
                with self.assertRaisesRegex(SystemExit, "differ in"):
                    self.command(*take, *other)
            code, said = self.command(
                "take", two, "--script", "talk", "--", *PLAIN, "--spoil", "5:drop"
            )
            self.assertEqual(code, 1)
            self.assertIn("answer to turn 0, middle: 640 samples lost", said)
            runs = [str(Path(at) / "runs.jsonl") for at in (one, two)]
            self.assertIn("sound lost samples", self.command("compare", *runs)[1])
            text = Path(runs[1]).read_text()
            Path(runs[1]).write_text(text.replace('"delay_ms": 3', '"delay_ms": 4'))
            with self.assertRaisesRegex(SystemExit, "differ in delay_ms"):
                self.command("compare", *runs)


if __name__ == "__main__":
    unittest.main()
