import json
import os
import shlex
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from puppetroid import adb as adb_module
from puppetroid.adb import Adb
from puppetroid.reconcile import CommandFailed

SERIAL = "TESTSERIAL01"

FAKE_ADB = """\
import json
import sys
args = sys.argv[1:]
if args[2:] == ["shell", "slow"]:
    import time
    time.sleep(30)
if args[2:] == ["shell", "missing"]:
    sys.stderr.write(f"adb: device '{args[1]}' not found\\n")
    sys.exit(1)
print(json.dumps(args))
"""


class AdbCommands(unittest.TestCase):
    def setUp(self):
        bin_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        adb = bin_dir / "adb"
        adb.write_text(f"#!{sys.executable}\n{FAKE_ADB}")
        adb.chmod(adb.stat().st_mode | stat.S_IXUSR)
        path = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
        self.enterContext(mock.patch.dict(os.environ, {"PATH": path}))
        self.adb = Adb("phone", SERIAL)

    def test_shell_arguments_survive_the_device_shell(self):
        value = "a b'c; $x"
        args = json.loads(self.adb.shell("settings", "put", "system", "k", value))
        self.assertEqual(args[:3], ["-s", SERIAL, "shell"])
        self.assertEqual(
            shlex.split(args[3]), ["settings", "put", "system", "k", value]
        )

    def test_error_names_the_device_not_the_serial(self):
        with self.assertRaises(CommandFailed) as raised:
            self.adb.shell("missing")
        self.assertNotIn(SERIAL, str(raised.exception))
        self.assertIn("phone", str(raised.exception))

    def test_a_command_past_its_timeout_fails_and_stops(self):
        self.enterContext(mock.patch.object(adb_module, "TIMEOUT", 0.5))
        started = time.monotonic()
        with self.assertRaises(CommandFailed) as raised:
            self.adb.shell("slow")
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("timed out", str(raised.exception))
        self.assertNotIn(SERIAL, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
