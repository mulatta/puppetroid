import subprocess
import sys
import unittest
from pathlib import Path

import puppetroid_voice

PACKAGE = Path(puppetroid_voice.__file__).parent


class EngineTypes(unittest.TestCase):
    def test_the_package_and_its_tests_pass_the_type_checker(self):
        here = Path(__file__).parent
        tests = here.parents[1]
        paths = (
            PACKAGE.parent,
            tests,
            tests / "adapter/call_service",
            here,
            here.parent / "bench",
        )
        told = subprocess.run(
            [
                "ty",
                "check",
                "--output-format=concise",
                f"--python={sys.prefix}",
                *(f"--extra-search-path={path}" for path in paths),
                PACKAGE,
                here,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(told.returncode, 0, told.stdout + told.stderr)


if __name__ == "__main__":
    unittest.main()
