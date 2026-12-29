import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from credentials import credentials

from puppetroid import uiautomator
from puppetroid.adb import PhoneGone
from puppetroid.reconcile import CommandFailed
from puppetroid.uiautomator import MAIN, MethodFailed, Uiautomator, Unanswered

SERIAL = "TESTSERIAL01"

FAKE_ADB = """\
import json
import os
import signal
import socket
import sys
import time
root = os.environ["FAKE_PHONE"]
def path(name):
    return os.path.join(root, name)
def has(name):
    return os.path.exists(path(name))
def record(*entry):
    with open(path("log"), "a") as f:
        f.write(json.dumps(entry) + "\\n")
def processes():
    for pid in os.listdir(path("processes")):
        alive = True
        try:
            os.kill(int(pid), 0)
        except OSError:
            alive = False
        if alive or has("orphans-stay"):
            yield pid
        else:
            os.unlink(path(f"processes/{pid}"))
args = sys.argv[3:]
if has("unplugged"):
    sys.stderr.write(f"adb: device '{sys.argv[2]}' not found\\n")
    sys.exit(1)
if args[0] == "get-state":
    print("device")
elif args[0] == "push":
    record("push", args[2])
elif args[0] == "forward" and args[1] == "--remove":
    record("unforward")
    os.unlink(args[2].removeprefix("localfilesystem:"))
elif args[0] == "forward":
    record("forward", args[1].split(":")[0], args[2].split(":")[0])
    name = args[2].removeprefix("localabstract:")
    os.symlink(path(name), args[1].removeprefix("localfilesystem:"))
elif "getprop" in args[1]:
    pass
elif args[1].startswith("ps "):
    if has("ps-silent"):
        sys.exit(0)
    print("  PID ARGS")
    if has("ps-cut"):
        sys.exit(0)
    print("    1 init second_stage")
    for pid in processes():
        print(f"{pid:>5}", open(path(f"processes/{pid}")).read())
elif args[1].startswith("kill -9 "):
    record("kill")
    if not has("immortal"):
        for pid in args[1].split()[2:]:
            os.unlink(path(f"processes/{pid}"))
elif args[1].startswith("input "):
    record(args[1])
else:
    with open(path(f"processes/{os.getpid()}"), "w") as f:
        f.write(args[1].split(" exec ")[1])
    if has("name-taken"):
        os.unlink(path(f"processes/{os.getpid()}"))
        print("java.io.IOException: Address already in use")
        sys.exit(1)
    server = socket.socket(socket.AF_UNIX)
    os.chdir(root)
    server.bind(args[1].split()[-1])
    server.listen()
    time.sleep(0.3)
    record("listening")
    print("listening", flush=True)
    while True:
        peer, _ = server.accept()
        stream = peer.makefile("rwb")
        size = 0
        while (line := stream.readline().strip()):
            if line.lower().startswith(b"content-length:"):
                size = int(line.split(b":")[1])
        request = json.loads(stream.read(size))
        record("request", request["method"])
        answer = {"jsonrpc": "2.0", "id": request["id"], "result": request["params"]}
        if request["method"] == "missing":
            del answer["result"]
            answer["error"] = {"code": -32001, "message": "UiObjectNotFoundException"}
        body = json.dumps(answer, ensure_ascii=False).encode()
        odd = {"null": b"null", "empty": b"{}", "other": b'{"id": 7, "result": 1}'}
        body = odd.get(request["method"], body)
        head = b"HTTP/1.1 200 OK\\r\\nContent-Length: %d\\r\\n\\r\\n" % len(body)
        if request["method"] == "cut":
            body = body[:-5]
        if request["method"] == "trickle":
            for byte in head + body:
                stream.write(bytes([byte]))
                stream.flush()
                time.sleep(0.2)
        elif request["method"] == "hang":
            time.sleep(30)
        elif request["method"] != "drop":
            stream.write(head + body)
            stream.flush()
        stream.close()
        peer.close()
"""


class OnePhone(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "processes").mkdir()
        adb = self.root / "adb"
        adb.write_text(f"#!{sys.executable}\n{FAKE_ADB}")
        adb.chmod(adb.stat().st_mode | stat.S_IXUSR)
        environment = {
            "PATH": f"{self.root}{os.pathsep}{os.environ.get('PATH', '')}",
            "FAKE_PHONE": str(self.root),
            "PUPPETROID_UIAUTOMATOR_APK": "/uiautomator.apk",
        }
        self.enterContext(mock.patch.dict(os.environ, environment))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(uiautomator, "STOP_TIMEOUT", 0.5))
        self.server = Uiautomator("phone")
        self.addCleanup(self.clean)

    def clean(self) -> None:
        for entry in self.root.iterdir():
            if entry.name in (
                "unplugged",
                "immortal",
                "orphans-stay",
                "ps-silent",
                "ps-cut",
            ):
                entry.unlink()
        self.server.stop()

    def phone(self, state: str) -> None:
        (self.root / state).touch()

    def log(self) -> list[list[str]]:
        log = self.root / "log"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def running(self) -> list[str]:
        return [p.read_text() for p in (self.root / "processes").iterdir()]


class Start(OnePhone):
    def test_it_forwards_a_unix_socket_only_after_the_server_listens(self):
        self.server.start()
        self.assertEqual(
            self.log(),
            [
                ["push", "/data/local/tmp/puppetroid-uiautomator.apk"],
                ["listening"],
                ["forward", "localfilesystem", "localabstract"],
            ],
        )

    def test_each_start_has_a_new_name(self):
        self.server.start()
        first = self.running()
        self.server.stop()
        self.server.start()
        self.assertNotEqual(self.running(), first)

    def test_a_server_that_exits_fails_the_start_and_nothing_is_forwarded(self):
        self.phone("name-taken")
        with self.assertRaisesRegex(CommandFailed, "already in use"):
            self.server.start()
        self.assertNotIn("forward", [entry[0] for entry in self.log()])

    def test_without_the_apk_it_fails(self):
        del os.environ["PUPPETROID_UIAUTOMATOR_APK"]
        with self.assertRaises(CommandFailed):
            self.server.start()

    def test_an_unplugged_phone_is_gone(self):
        self.phone("unplugged")
        with self.assertRaises(PhoneGone) as raised:
            self.server.start()
        self.assertEqual(raised.exception.finding.reason, "DEVICE_GONE")
        self.assertNotIn(SERIAL, str(raised.exception))


class Call(OnePhone):
    def setUp(self):
        super().setUp()
        self.server.start()

    def test_it_returns_the_result(self):
        self.assertEqual(self.server.call("echo", ["안녕", 1], 5), ["안녕", 1])

    def test_each_call_has_its_own_connection(self):
        self.assertEqual(self.server.call("echo", [1], 5), [1])
        self.assertEqual(self.server.call("echo", [2], 5), [2])

    def test_an_error_answer_is_told_from_a_lost_call(self):
        with self.assertRaisesRegex(MethodFailed, "UiObjectNotFoundException"):
            self.server.call("missing", [], 5)

    def test_a_call_that_gets_no_whole_answer_is_unanswered(self):
        for method in ("drop", "cut", "null", "empty", "other"):
            with self.subTest(method=method), self.assertRaises(Unanswered):
                self.server.call(method, [], 5)

    def test_an_answer_cut_in_a_character_is_not_in_the_error(self):
        with self.assertRaises(Unanswered) as raised:
            self.server.call("cut", ["invented 설정"], 5)
        self.assertIsInstance(raised.exception.__cause__, UnicodeDecodeError)
        self.assertNotIn("invented", str(raised.exception))

    def test_a_call_that_cannot_connect_did_not_leave(self):
        assert self.server.client is not None
        self.server.client.kill()
        self.server.client.wait()
        with self.assertRaises(CommandFailed) as raised:
            self.server.call("echo", [], 5)
        self.assertNotIsInstance(raised.exception, Unanswered)
        self.assertEqual(self.log().count(["request", "echo"]), 0)

    def test_the_timeout_covers_the_whole_call(self):
        for method in ("hang", "trickle"):
            self.server.stop()
            self.server.start()
            started = time.monotonic()
            with self.subTest(method=method), self.assertRaises(Unanswered):
                self.server.call(method, [], 0.5)
            self.assertLess(time.monotonic() - started, 3)


class Stop(OnePhone):
    def assert_no_server(self) -> None:
        self.assertEqual(self.running(), [])
        self.assertIn(["input motionevent CANCEL 0 0"], self.log())

    def test_it_ends_the_server_then_releases_the_touch_and_the_forward(self):
        self.server.start()
        self.server.stop()
        self.assert_no_server()
        self.assertEqual(
            self.log()[-2:], [["input motionevent CANCEL 0 0"], ["unforward"]]
        )

    def test_it_ends_a_server_that_an_earlier_owner_left(self):
        self.phone("orphans-stay")
        (self.root / "processes" / "99999").write_text(f"app_process / {MAIN} old")
        self.server.stop()
        self.assert_no_server()
        self.assertIn(["kill"], self.log())

    def test_it_leaves_other_processes_alone(self):
        for other in (f"app_process / {MAIN}.Other", f"logcat -s {MAIN}"):
            with self.subTest(other=other):
                (self.root / "processes" / str(os.getpid())).write_text(other)
                self.server.stop()
                self.assertEqual(self.running(), [other])
        self.assertNotIn(["kill"], self.log())

    def test_twice_is_the_same_as_once(self):
        self.server.start()
        self.server.stop()
        self.server.stop()
        self.assert_no_server()

    def test_a_server_that_does_not_die_is_not_confirmed(self):
        self.phone("immortal")
        self.phone("orphans-stay")
        (self.root / "processes" / "99999").write_text(f"app_process / {MAIN} old")
        with self.assertRaises(CommandFailed):
            self.server.stop()
        self.assertEqual(self.log(), [["kill"]])

    def test_a_process_list_that_cannot_be_read_is_not_confirmed(self):
        for state in ("ps-silent", "ps-cut"):
            self.phone(state)
            with self.subTest(state=state), self.assertRaises(CommandFailed):
                self.server.stop()
            (self.root / state).unlink()
        self.assertEqual(self.log(), [])

    def test_an_unplugged_phone_is_confirmed_once_it_is_back(self):
        self.server.start()
        self.phone("unplugged")
        with self.assertRaises(PhoneGone):
            self.server.stop()
        (self.root / "unplugged").unlink()
        self.server.stop()
        self.assert_no_server()

    def test_the_forward_directory_is_private_and_goes_away(self):
        base = self.root / "tmp"
        base.mkdir()
        self.enterContext(mock.patch.object(tempfile, "tempdir", str(base)))
        self.server.start()
        [directory] = base.iterdir()
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.server.stop()
        self.assertEqual(list(base.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
