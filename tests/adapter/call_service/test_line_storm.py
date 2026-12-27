import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SEEDS = 320
AT_ONCE = 10
TIME_S = 600


def weathers(first: int) -> str | None:
    storm = Path(__file__).with_name("storm.py")
    asked = [sys.executable, str(storm), str(first), str(first + AT_ONCE - 1)]
    path = os.pathsep.join(sys.path)
    told = subprocess.run(
        asked,
        check=False,
        env=os.environ | {"PYTHONPATH": path},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=TIME_S,
    )
    return None if told.returncode == 0 else told.stdout


class Seeds(unittest.TestCase):
    def test_what_a_line_believes_is_what_the_service_says_after_a_storm(self):
        cores = int(os.environ.get("NIX_BUILD_CORES") or 0) or os.cpu_count() or 1
        with ThreadPoolExecutor(min(cores, 8)) as pool:
            told = list(pool.map(weathers, range(0, SEEDS, AT_ONCE)))
        self.assertEqual([], [text for text in told if text is not None])


if __name__ == "__main__":
    unittest.main()
