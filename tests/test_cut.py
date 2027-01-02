import asyncio
import contextlib
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from recorded import Recorded

from puppetroid import adb
from puppetroid.adb import STOP_SHELLS, Adb, CutOff
from puppetroid.cut import ACTION, Action, NotRun, unless_cut, until_cut
from puppetroid.reconcile import CommandFailed
from puppetroid.uiautomator import Uiautomator, Unanswered

PHONE = Adb("phone", "SERIAL")
WHY = CommandFailed("cut")


class Cut(unittest.TestCase):
    def setUp(self):
        self.action = Action("input.tap", None)
        token = ACTION.set(self.action)
        self.addCleanup(ACTION.reset, token)
        bin = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ran = bin / "ran"
        script = bin / "adb"
        script.write_text(f'#!/bin/sh\necho "$@" >> {self.ran}\nexec sleep $SLEEPS\n')
        script.chmod(0o755)
        self.environment = {"PATH": f"{bin}:{adb.os.environ['PATH']}"}
        self.sleeps(30)

    def sleeps(self, seconds: float) -> None:
        environment = self.environment | {"SLEEPS": str(seconds)}
        self.enterContext(mock.patch.dict(adb.os.environ, environment))

    def cut_after(self, seconds: float) -> None:
        timer = threading.Timer(seconds, self.action.stop, (WHY,))
        timer.start()
        self.addCleanup(timer.join)

    def test_a_shell_command_that_runs_is_killed_at_once_and_may_go_on(self):
        self.cut_after(0.3)
        started = time.monotonic()
        with self.assertRaises(CutOff):
            PHONE.run_shell(["input", "swipe"])
        self.assertLess(time.monotonic() - started, 0.3 + adb.CUT_GRACE)
        self.assertTrue(self.action.may_go_on)

    def test_a_short_command_may_end_and_its_outcome_is_known(self):
        self.sleeps(0.5)
        self.cut_after(0.2)
        self.assertEqual(PHONE.shell("settings", "put"), "")
        self.assertFalse(self.action.may_go_on)

    def test_a_long_command_is_killed(self):
        self.cut_after(0.1)
        started = time.monotonic()
        with self.assertRaises(CutOff):
            PHONE.install(Path("a.apk"))
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(self.action.may_go_on)

    def test_after_the_cut_no_command_runs_and_none_is_recorded(self):
        self.action.stop(WHY)
        recorded = Recorded()
        with recorded.under(), self.assertRaises(NotRun):
            PHONE.shell("input", "tap")
        with self.assertRaises(NotRun):
            PHONE.problem()
        with recorded.under(), self.assertRaises(NotRun):
            PHONE.spawn("app_process", mock.Mock())
        self.assertFalse(self.ran.exists())
        self.assertEqual(recorded.records("adb"), [])

    def test_a_command_that_had_started_at_the_cut_may_go_on(self):
        start = subprocess.Popen

        def cut_at_the_start(*args: Any, **kwargs: Any) -> subprocess.Popen[str]:
            process = start(*args, **kwargs)
            self.action.stop(WHY)
            return process

        started = mock.patch("subprocess.Popen", cut_at_the_start)
        with started, self.assertRaises(CutOff):
            PHONE.shell("input", "tap")
        self.assertTrue(self.action.may_go_on)

    def test_the_record_of_a_command_says_that_it_was_cut_off(self):
        recorded = Recorded()
        self.cut_after(0.1)
        with recorded.under(), self.assertRaises(CutOff):
            PHONE.run_shell(["true"])
        [record] = recorded.records("adb")
        self.assertEqual(record["status"], "cut off")

    def test_a_call_that_the_server_does_not_answer_ends_with_the_cut(self):
        server = Uiautomator("phone")
        server.directory = tempfile.TemporaryDirectory()
        self.addCleanup(server.directory.cleanup)
        listening = socket.socket(socket.AF_UNIX)
        self.addCleanup(listening.close)
        listening.bind(server._path(server.directory))
        listening.listen()
        server.client = subprocess.Popen(["sleep", "30"])
        self.addCleanup(server.client.wait)
        self.addCleanup(server.client.kill)
        self.cut_after(0.2)
        started = time.monotonic()
        with self.assertRaises(Unanswered):
            server.call("swipe", [], 30)
        self.assertLess(time.monotonic() - started, 2)
        self.assertIsNotNone(server.client.wait(2))
        with self.assertRaises(NotRun):
            server.call("click", [], 30)


class Waits(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.action = Action("device.reconcile", None)
        ACTION.set(self.action)

    async def test_what_waits_in_the_loop_ends_with_the_cut(self):
        waiting = asyncio.create_task(unless_cut(asyncio.Event().wait()))
        await asyncio.sleep(0)
        self.action.stop(WHY)
        with self.assertRaises(NotRun):
            await waiting

    async def test_a_wait_that_its_caller_gives_up_is_no_cut(self):
        waiting = asyncio.create_task(unless_cut(asyncio.Event().wait()))
        await asyncio.sleep(0)
        waiting.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiting

    async def test_what_ended_is_not_stopped_later(self):
        stopped: list[Any] = []
        with until_cut(lambda: stopped.append(1)):
            pass
        self.action.stop(WHY)
        self.assertEqual(stopped, [])


class Shells(unittest.TestCase):
    def sleeping(self, seconds: bytes) -> list[Path]:
        found = []
        for process in Path("/proc").glob("[0-9]*/cmdline"):
            with contextlib.suppress(OSError):
                if process.read_bytes().split(b"\0")[1:2] == [seconds]:
                    found.append(process)
        return found

    def test_every_process_of_a_shell_command_ends_and_no_other(self):
        marked = ["sh", "-c", "export PUPPETROID_SHELL=1; sleep 30.125 & sleep 31"]
        ours = subprocess.Popen(marked, start_new_session=True)
        other = subprocess.Popen(["sleep", "32"])
        for process in (ours, other):
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
        time.sleep(0.2)
        self.assertEqual(len(self.sleeping(b"30.125")), 1)
        self.assertEqual(subprocess.call(["sh", "-c", STOP_SHELLS]), 0)
        self.assertEqual(ours.wait(2), -9)
        self.assertIsNone(other.poll())
        self.assertEqual(self.sleeping(b"30.125"), [])


if __name__ == "__main__":
    unittest.main()
