import unittest
from concurrent.futures import ProcessPoolExecutor

from faults import FAULTS, Fault
from report import Outcome, Run
from run import Net, ran

AT_ONCE = 3


def tried(fault: Fault) -> Run:
    build = (*fault.build, *fault.how.split())
    run, _ = ran(fault.name, fault.script, build, Net(delay_ms=1), 0, fault.calls)
    return run


class FaultsTest(unittest.TestCase):
    def test_the_report_says_what_is_wrong_with_each_build(self) -> None:
        with ProcessPoolExecutor(AT_ONCE) as pool:
            for fault, run in zip(FAULTS, pool.map(tried, FAULTS), strict=True):
                with self.subTest(fault=fault.name):
                    self.told(fault, run)

    def told(self, fault: Fault, run: Run) -> None:
        failed = {
            limit: one.why
            for limit, one in run.found.items()
            if one.outcome is Outcome.FAILED
        }
        if fault.breaks is None:
            self.assertEqual(failed, {})
        else:
            found = run.found[fault.breaks]
            self.assertIn(fault.says, found.why)
            if not run.disturbed:
                self.assertIs(found.outcome, Outcome.FAILED)
            self.assertIsNot(found.outcome, Outcome.PASSED)
        found = {name: run.numbers.get(name) for name in fault.exactly}
        self.assertEqual(found, fault.exactly)
        for name, least in fault.least.items():
            self.assertGreaterEqual(run.numbers[name] or 0, least, name)


if __name__ == "__main__":
    unittest.main()
