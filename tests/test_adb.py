import errno
import json
import os
import shlex
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fakephone import FakePhone
from recorded import Recorded

from puppetroid import adb as adb_module
from puppetroid.adb import Adb, TimedOut
from puppetroid.model import AddWifi, Desired, Finding, RemoveWifi, WifiNetwork
from puppetroid.reconcile import CommandFailed, apply, reconcile

SERIAL = "TESTSERIAL01"
SSID = "test-network"
PASSPHRASE = "correct horse battery"
WAIT_BOOTED = 'until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 1; done'

FAKE_ADB = """\
import json
import sys
args = sys.argv[1:]
if args[2:] == ["shell", "slow"]:
    import time
    time.sleep(30)
if args[2:] in (["shell"], ["shell", "export PUPPETROID_SHELL=1; cat"]):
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
        self.recorded = Recorded()

    def adb_records(self) -> list[dict]:
        return [
            {k: v for k, v in r.items() if k not in ("id", "time", "prev", "ms")}
            for r in self.recorded.records("adb")
        ]

    def test_each_entry_point_records_each_command_once(self):
        output = self.enterContext(tempfile.TemporaryFile())
        hidden = self.recorded.audit.hash("localabstract:a")
        for entry, call, argv, status in (
            (
                "shell",
                lambda: self.adb.shell("pm", "grant", "--user", "0", "a.b", "a.B"),
                ["shell", "pm", "grant", "--user", "0", "a.b", "a.B"],
                0,
            ),
            (
                "run_shell",
                lambda: self.adb.run_shell(["sh", "-c", "exit 3"]),
                ["shell", self.recorded.audit.hash("sh -c 'exit 3'")],
                0,
            ),
            (
                "shell_stdin",
                lambda: self.adb.shell_stdin("cmd", "wifi", "list-suggestions"),
                ["shell", "cmd", "wifi", "list-suggestions"],
                0,
            ),
            (
                "install",
                lambda: self.adb.install(Path("/apks/app.apk")),
                ["install", "-r", "--user", "0", "/apks/app.apk"],
                0,
            ),
            ("wait_booted", self.adb.wait_booted, ["shell", WAIT_BOOTED], 0),
            (
                "reverse",
                lambda: self.adb.reverse("localabstract:a", "localfilesystem:/r/a"),
                ["reverse", hidden, "localfilesystem:/r/a"],
                0,
            ),
            (
                "unreverse",
                lambda: self.adb.unreverse("localabstract:a"),
                ["reverse", "--remove", hidden],
                0,
            ),
            (
                "push",
                lambda: self.adb.push("/apks/app.apk", "/data/local/tmp/app.apk"),
                ["push", "/apks/app.apk", "/data/local/tmp/app.apk"],
                0,
            ),
            (
                "forward",
                lambda: self.adb.forward("/r/f.sock", "localabstract:f"),
                ["forward", "localfilesystem:/r/f.sock", "localabstract:f"],
                0,
            ),
            (
                "unforward",
                lambda: self.adb.unforward("/r/f.sock"),
                ["forward", "--remove", "localfilesystem:/r/f.sock"],
                0,
            ),
            (
                "spawn",
                lambda: self.addCleanup(self.adb.spawn("echo started", output).wait),
                ["shell", "echo started"],
                "started",
            ),
            ("problem", self.adb.problem, ["get-state"], 0),
        ):
            with self.subTest(entry=entry):
                self.recorded.lines.clear()
                with self.recorded.under(parent=7):
                    call()
                self.assertEqual(
                    self.adb_records(),
                    [
                        {
                            "kind": "adb",
                            "device": "phone",
                            "argv": argv,
                            "status": status,
                            "parent": 7,
                        }
                    ],
                )
                self.assertIsInstance(self.recorded.records()[0]["ms"], int)

    def test_a_failed_command_is_recorded_with_its_exit_status(self):
        with self.recorded.under(), self.assertRaises(CommandFailed):
            self.adb.shell("missing")
        self.assertEqual(
            self.adb_records(),
            [
                {
                    "kind": "adb",
                    "device": "phone",
                    "argv": ["shell", "missing"],
                    "status": 1,
                }
            ],
        )

    def test_a_wifi_network_reaches_neither_sink(self):
        written = self.recorded.to_real_sinks(self)
        network = WifiNetwork("wpa2", SSID, PASSPHRASE)
        with self.recorded.under():
            apply(self.adb, AddWifi("home", network))
            apply(self.adb, RemoveWifi(SSID))
        added, removed = (r["argv"] for r in self.recorded.records("adb"))
        hidden = self.recorded.audit.hash(SSID)
        self.assertEqual(
            added,
            [
                "shell",
                "cmd",
                "wifi",
                "add-suggestion",
                hidden,
                "wpa2",
                self.recorded.audit.hash(PASSPHRASE),
            ],
        )
        self.assertEqual(removed, ["shell", "cmd", "wifi", "remove-suggestion", hidden])
        data = written()
        self.assertIn(b"add-suggestion", data)
        for value in (SSID, PASSPHRASE, SERIAL):
            self.assertNotIn(value.encode(), data)

    def test_without_an_audit_a_command_runs_and_leaves_no_record(self):
        self.assertEqual(json.loads(self.adb.shell("true"))[2:], ["shell", "true"])
        self.assertEqual(self.recorded.lines, [])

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

    def test_a_shell_with_input_passes_it_and_records_neither(self):
        with self.recorded.under(parent=7):
            ran = self.adb.run_shell(["cat"], "echo 'a script'\n")
        self.assertEqual(
            json.loads(ran.stdout)[2:],
            ["shell", "export PUPPETROID_SHELL=1; cat", "echo 'a script'\n"],
        )
        self.assertEqual(
            [r["argv"] for r in self.adb_records()],
            [["shell", self.recorded.audit.hash("cat")]],
        )

    def test_error_names_the_device_not_the_serial(self):
        with self.assertRaises(CommandFailed) as raised:
            self.adb.shell("missing")
        self.assertNotIn(SERIAL, str(raised.exception))
        self.assertIn("phone", str(raised.exception))

    def test_a_command_past_its_timeout_fails_and_stops(self):
        self.enterContext(mock.patch.object(adb_module, "TIMEOUT", 0.5))
        started = time.monotonic()
        with self.recorded.under(), self.assertRaises(TimedOut) as raised:
            self.adb.shell("slow")
        [record] = self.recorded.records("adb")
        self.assertEqual(record["status"], "timed out")
        self.assertLess(record["ms"], 2000)
        self.assertGreater(time.monotonic() - started, 2.5)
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
pid = log + ".pid"
if args[0] == "shell":
    with open(pid + ".tmp", "w") as f:
        f.write(str(os.getpid()))
    os.rename(pid + ".tmp", pid)
    for _ in range(200):
        if os.path.exists(done):
            sys.exit(os.environ.get("FAKE_PANEL") == "fail")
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
    while not os.path.exists(pid):
        time.sleep(0.01)
    mode = os.environ.get("FAKE_PANEL")
    if mode == "silent":
        connection.settimeout(15)
        connection.recv(1)
        sys.exit(0)
    if mode == "linger":
        time.sleep(3)
    connection.sendall(b"\\0")
    if mode == "hangup":
        sys.exit(0)
    record(list(connection.recv(2)))
    if mode != "linger":
        open(done, "w").close()
"""


class ReadsPastHangup(socket.socket):
    def recv(self, *args: int) -> bytes:
        first = super().recv(*args)
        while super().recv(1):
            pass
        return first


class PanelOverAdb(FakePhone):
    def set_panel(self, on: bool) -> None:
        Adb("phone", SERIAL).set_panel(on)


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
        self.processes: list[subprocess.Popen] = []
        self.refused: str | None = None
        popen = subprocess.Popen

        def spawn(command: list[str], **kwargs) -> subprocess.Popen:
            if self.refused in command:
                raise OSError(errno.ENOMEM, "cannot allocate memory")
            process = popen(command, **kwargs)
            self.processes.append(process)
            return process

        self.enterContext(mock.patch.object(subprocess, "Popen", spawn))

    def entries(self) -> list[list]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_sends_the_display_power_message_and_leaves_no_forward(self):
        recorded = Recorded()
        with recorded.under(parent=7):
            Adb("phone", SERIAL).set_panel(False)
        entries = self.entries()
        commands = [entry for entry in entries if isinstance(entry[0], str)]
        records = recorded.records("adb")
        self.assertEqual(
            sorted(json.dumps(r["argv"]) for r in records),
            sorted(json.dumps(command) for command in commands),
        )
        self.assertEqual([r["status"] for r in records], [0, "started", 0, 0])
        self.assertEqual({r["parent"] for r in records}, {7})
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

    def assert_only_the_panel_fails(self, mode: str = "") -> Finding:
        self.enterContext(mock.patch.dict(os.environ, {"FAKE_PANEL": mode}))
        phone = PanelOverAdb(settings={"global": {"k": "0"}}, panel="on")
        findings = reconcile(
            phone, Desired(settings={("global", "k"): "1"}, panel="off")
        )
        self.assertEqual(
            [(f.path, f.reason) for f in findings], [("panel", "COMMAND_FAILED")]
        )
        self.assertEqual(phone.settings["global"]["k"], "1")
        self.assertEqual([p.args for p in self.processes if p.poll() is None], [])
        return findings[0]

    def assert_forward_removed(self) -> None:
        self.assertEqual(self.entries()[-1][:2], ["forward", "--remove"])

    def test_a_server_that_stays_silent_fails_only_the_panel(self):
        self.enterContext(mock.patch.object(adb_module, "PANEL_TIMEOUT", 2))
        started = time.monotonic()
        self.assert_only_the_panel_fails("silent")
        self.assertLess(time.monotonic() - started, 10)
        self.assert_forward_removed()

    def test_a_late_server_that_does_not_exit_gets_one_timeout(self):
        self.enterContext(mock.patch.object(adb_module, "PANEL_TIMEOUT", 4))
        started = time.monotonic()
        self.assert_only_the_panel_fails("linger")
        self.assertGreater(time.monotonic() - started, 5.5)
        self.assertLess(time.monotonic() - started, 8)
        self.assertIn([10, 0], self.entries())
        self.assert_forward_removed()

    def test_a_server_that_hangs_up_fails_only_the_panel(self):
        self.enterContext(mock.patch.object(socket, "socket", ReadsPastHangup))
        self.assert_only_the_panel_fails("hangup")
        self.assert_forward_removed()

    def test_a_server_that_exits_with_an_error_fails_and_is_not_tried_again(self):
        self.assert_only_the_panel_fails("fail")
        self.assertEqual(self.entries().count([10, 0]), 1)
        self.assert_forward_removed()

    def test_a_full_disk_fails_only_the_panel(self):
        full = OSError(errno.ENOSPC, "no space left on device")
        self.enterContext(
            mock.patch.object(tempfile, "TemporaryDirectory", side_effect=full)
        )
        self.assert_only_the_panel_fails()

    def test_a_forward_that_cannot_be_removed_fails_only_the_panel(self):
        self.refused = "--remove"
        finding = self.assert_only_the_panel_fails()
        self.assertIn("cannot allocate memory", str(finding.detail))

    def test_a_forward_that_cannot_be_removed_keeps_the_first_failure(self):
        self.refused = "--remove"
        finding = self.assert_only_the_panel_fails("fail")
        self.assertIn("exited with 1", str(finding.detail))

    def test_without_the_scrcpy_server_it_fails(self):
        del os.environ["PUPPETROID_SCRCPY_SERVER"]
        with self.assertRaises(CommandFailed):
            Adb("phone", SERIAL).set_panel(False)


if __name__ == "__main__":
    unittest.main()
