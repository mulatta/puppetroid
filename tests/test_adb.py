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
if args[2:] == ["shell"]:
    args.append(sys.stdin.read())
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

    def test_stdin_shell_keeps_its_arguments_off_the_command_line(self):
        args = json.loads(self.adb.shell_stdin("cmd", "wifi", "add", "pass word"))
        self.assertEqual(args[:3], ["-s", SERIAL, "shell"])
        self.assertEqual(shlex.split(args[3]), ["cmd", "wifi", "add", "pass word"])
        self.assertEqual(len(args), 4)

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


PANEL_ADB = """\
import json
import os
import socket
import sys
import time
args = sys.argv[3:]
log = os.environ["FAKE_ADB_LOG"]
def record(entry):
    with open(log, "a") as f:
        f.write(json.dumps(entry) + "\\n")
record(args)
done = log + ".done"
if args[0] == "shell":
    for _ in range(100):
        if os.path.exists(done):
            sys.exit(0)
        time.sleep(0.05)
    sys.exit(1)
if args[0] == "forward" and args[1] != "--remove":
    server = socket.socket(socket.AF_UNIX)
    server.bind(args[1].removeprefix("localfilesystem:"))
    server.listen()
    server.settimeout(10)
    if os.fork():
        sys.exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    connection, _ = server.accept()
    connection.sendall(b"\\0")
    record(list(connection.recv(2)))
    open(done, "w").close()
"""


class Panel(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        adb = root / "adb"
        adb.write_text(f"#!{sys.executable}\n{PANEL_ADB}")
        adb.chmod(adb.stat().st_mode | stat.S_IXUSR)
        self.log = root / "log"
        self.jar = root / "scrcpy-server"
        environment = {
            "PATH": f"{root}{os.pathsep}{os.environ.get('PATH', '')}",
            "FAKE_ADB_LOG": str(self.log),
            "PUPPETROID_SCRCPY_SERVER": str(self.jar),
            "PUPPETROID_SCRCPY_VERSION": "9.9",
        }
        self.enterContext(mock.patch.dict(os.environ, environment))

    def entries(self) -> list[list]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_sends_the_display_power_message_and_leaves_no_forward(self):
        Adb("phone", SERIAL).set_panel(False)
        entries = self.entries()
        self.assertEqual(
            entries[0], ["push", str(self.jar), "/data/local/tmp/puppetroid-panel.jar"]
        )
        command = shlex.split(next(e for e in entries if e[0] == "shell")[1])
        self.assertIn("9.9", command)
        self.assertIn("cleanup=false", command)
        self.assertIn("video=false", command)
        self.assertIn([10, 0], entries)
        forward = next(e for e in entries if e[0] == "forward")
        self.assertEqual(entries[-1], ["forward", "--remove", forward[1]])

    def test_without_the_scrcpy_server_it_fails(self):
        del os.environ["PUPPETROID_SCRCPY_SERVER"]
        with self.assertRaises(CommandFailed):
            Adb("phone", SERIAL).set_panel(False)


if __name__ == "__main__":
    unittest.main()
