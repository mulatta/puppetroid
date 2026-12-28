import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from faults import CUT, TALK
from measure import Measured, measure
from report import Outcome, judged
from run import Net, take

from puppetroid_voice.trace import Stage

CASCADE = (sys.executable, str(Path(__file__).with_name("cascade.py")))
ALONE = (*CASCADE, "--alone")
INSIDE = [stage for stage in Stage if stage is not Stage.LEAVE]


class OnTheBench(unittest.TestCase):
    def judge(self, got: Measured) -> None:
        found = judged(got, 16000)
        failed = [one.why for one in found.values() if one.outcome is Outcome.FAILED]
        self.assertEqual(failed, [])

    def test_the_bench_finds_no_fault_in_a_call_that_is_interrupted(self):
        for build in (CASCADE, ALONE):
            with self.subTest(build=build):
                got = measure(CUT, take(CUT, build, Net(delay_ms=1), seed=0))
                self.judge(got)
                self.assertEqual([cut.turn for cut in got.interruptions], [1])

    def test_the_trace_says_what_the_bench_measured(self):
        with TemporaryDirectory() as folder:
            kept = Path(folder) / "trace"
            with mock.patch.dict("os.environ", {"VOICE_TRACE": str(kept)}):
                got = measure(TALK, take(TALK, CASCADE, Net(delay_ms=1), seed=0))
            told = [json.loads(line) for line in kept.read_text().splitlines()]
        self.judge(got)
        self.assertEqual(len(told), len(got.answers))
        for answer, stages in zip(got.answers, told, strict=True):
            bench = {str(stage): ms for stage, ms in answer.stages.items()}
            for stage in INSIDE:
                ms = bench[stage]
                assert ms is not None
                self.assertAlmostEqual(stages[stage], ms, delta=15, msg=stage)


if __name__ == "__main__":
    unittest.main()
