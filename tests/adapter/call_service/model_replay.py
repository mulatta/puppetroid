import json
import os
import unittest
from pathlib import Path
from typing import ClassVar

from itf import read
from replay import Replay

TRACES = os.environ.get("CALL_SERVICE_TRACES")
SUMMARY = os.environ.get("CALL_SERVICE_REPLAY_SUMMARY")
SAMPLED = ("ringing_", "talking_", "free_", "dialed_")


class Traces(Replay):
    cut: ClassVar[dict[str, str]] = {}

    async def replay(self, path: Path) -> None:
        gap = await self.follows(read(path, "s"))
        if gap is not None:
            Traces.cut[path.name] = gap


def trace(path: Path):
    async def test(self: Traces) -> None:
        await self.replay(path)

    return test


written = sorted(Path(TRACES).glob("*.itf.json")) if TRACES else []
for path in written:
    setattr(Traces, f"test_{path.name.removesuffix('.itf.json')}", trace(path))


class Counted(unittest.TestCase):
    def test_every_action_was_replayed(self):
        self.assertEqual(sorted(set(Traces.plays) - set(Traces.played)), [])

    def test_every_scenario_was_replayed_whole(self):
        cut = {
            name: gap
            for name, gap in Traces.cut.items()
            if not name.startswith(SAMPLED)
        }
        self.assertEqual(cut, {})


def load_tests(
    loader: unittest.TestLoader, tests: unittest.TestSuite, pattern: str | None
) -> unittest.TestSuite:
    suite = unittest.TestSuite()
    for case in (Traces, Counted) if written else ():
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


def tearDownModule() -> None:
    summary = {
        "written": len(written),
        "whole": Traces.whole,
        "cut": len(Traces.cut),
        "cuts": dict(Traces.cuts.most_common()),
        "played": dict(Traces.played.most_common()),
        "where": Traces.cut,
    }
    if SUMMARY:
        Path(SUMMARY).write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != "where"}, indent=1))


del Replay

if __name__ == "__main__":
    unittest.main()
