import asyncio
import contextlib
import io
import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakeadb import FakeAdb
from fakephone import FakeApp, FakePhone
from fakeserver import FakeServer
from recorded import Recorded
from test_lease import OnePhone
from test_maintenance import Operated

from puppetroid import companion
from puppetroid.owner import Owner, adb_shell, press_home
from puppetroid.phone import open_url, start_app

SERIAL = "TESTSERIAL01"
APP = "org.example.app"
CAMERA = "android.permission.CAMERA"
TOKEN = "a-token-made-for-this-test"
SECRET = "fedcba9876543210fedcba9876543210"
LINK = "puppetroid-test://open/a-ticket-of-the-test?b=c&d"
WAIT_BOOTED = 'until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 1; done'


class Run(unittest.IsolatedAsyncioTestCase):
    async def test_a_grant_is_recorded_with_its_package_and_permission_in_its_run(
        self,
    ):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        device = {"permissions": {APP: {CAMERA: "grant"}}}
        config.write_text(json.dumps({"version": 1, "devices": {"phone": device}}))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        phone = FakePhone(apps={APP: FakeApp(3, runtime={CAMERA: False})})
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb(phone)))
        recorded = Recorded()
        owner = Owner(
            config,
            root / "state",
            server=FakeServer,
            boot=lambda name: None,
            audit=recorded.audit,
        )
        owner.load()
        owner.on_devices({SERIAL: "device"})
        await owner.settle()
        start, end = recorded.records("run")
        commands = recorded.records("adb")
        grant = ["shell", "pm", "grant", "--user", "0", APP, CAMERA]
        [granted] = [r for r in commands if r["argv"] == grant]
        self.assertEqual((granted["device"], granted["status"]), ("phone", 0))
        self.assertEqual({r["parent"] for r in commands}, {start["id"]})
        self.assertTrue(all(start["id"] < r["id"] < end["id"] for r in commands))
        self.assertTrue(phone.apps[APP].runtime[CAMERA])


class Panels(unittest.IsolatedAsyncioTestCase):
    async def test_a_thousand_checks_of_a_dark_panel_leave_few_records(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        device = {"panel": "off"}
        config.write_text(json.dumps({"version": 1, "devices": {"phone": device}}))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        phone = FakePhone(panel="off")
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb(phone)))
        recorded = Recorded()
        owner = Owner(config, root / "state", server=FakeServer, audit=recorded.audit)
        owner.load()
        with recorded.under():
            for _ in range(1000):
                await owner.check_panels()
        await owner.stop()
        commands = recorded.records("adb")
        self.assertLessEqual(len(commands), 4)
        counts: dict[str, int] = {}
        for record in commands:
            argv = " ".join(record["argv"])
            counts[argv] = counts.get(argv, 0) + record.get("count", 1)
        self.assertEqual(
            counts,
            {"get-state": 1000, "shell dumpsys SurfaceFlinger --displays": 1000},
        )


class Lease(OnePhone):
    async def test_an_op_and_the_end_of_its_lease_record_their_commands(self):
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb()))
        self.owner.launch = start_app
        self.owner.home = press_home
        adapter = await self.leased()
        await adapter.call("app.start", package=APP)
        await adapter.call("lease.close")
        await self.owner.settle()
        opened, ended = self.recorded.records("lease")
        [op] = [r for r in self.recorded.records("op") if r.get("op") == "app.start"]
        commands = self.recorded.records("adb")
        by_op = [r for r in commands if r["id"] in op["adb"]]
        self.assertEqual(
            [r["argv"][:4] for r in by_op],
            [["get-state"], ["shell", "cmd", "package", "resolve-activity"]],
        )
        self.assertEqual({r["parent"] for r in by_op}, {opened["id"]})
        self.assertTrue(all(r["id"] < op["id"] for r in by_op))
        after = [r["argv"] for r in commands if r.get("parent") == ended["id"]]
        self.assertEqual(
            after,
            [
                ["get-state"],
                ["shell", WAIT_BOOTED],
                ["shell", "input", "keyevent", "KEYCODE_HOME"],
            ],
        )
        self.assertEqual(len(commands), len(by_op) + len(after))

    async def test_an_opened_link_reaches_neither_sink(self):
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb()))
        self.owner.view = open_url
        written = self.recorded.to_real_sinks(self)
        adapter = await self.leased()
        opened = await adapter.call("app.start", url=LINK, package=APP)
        self.assertEqual(opened, {"outcome": "failed", "reason": "no_handler"})
        await adapter.call("lease.close")
        await self.owner.settle()
        [op] = [r for r in self.recorded.records("op") if r.get("op") == "app.start"]
        hidden = self.recorded.audit.hash(LINK)
        self.assertEqual(op["args"]["url"], hidden)
        [resolved] = [
            r["argv"] for r in self.recorded.records("adb") if r["id"] in op["adb"][1:]
        ]
        self.assertEqual(resolved[resolved.index("-d") + 1], hidden)
        data = written()
        self.assertIn(b"resolve-activity", data)
        self.assertNotIn(b"a-ticket-of-the-test", data)


class Maintenance(Operated):
    async def test_each_device_shell_lists_its_own_command_on_its_record(self):
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb()))
        self.owner.shell = adb_shell
        argv = ["getprop", "ro.build.version.sdk"]
        for _ in range(2):
            await self.shell_as("alice", device="phone", argv=argv)
        commands = self.recorded.records("adb")
        for record in self.maintenance():
            mine = [r for r in commands if r["id"] in record["adb"]]
            self.assertEqual(
                [r["argv"] for r in mine],
                [["get-state"], ["shell", record["args"]["argv"]]],
            )
            self.assertTrue(all("parent" not in r for r in mine))
            self.assertTrue(all(r["id"] < record["id"] for r in mine))
        self.assertEqual(len(commands), 4)

    async def test_a_shell_that_waited_for_a_lease_lists_its_commands(self):
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb()))
        self.owner.shell = adb_shell
        texts = await self.peer("texts", "texts")
        await texts.call("lease.open")
        argv = ["getprop", "ro.build.version.sdk"]
        shell = asyncio.create_task(self.shell_as("alice", argv=argv))
        await asyncio.sleep(0.2)
        await texts.call("lease.close")
        self.assertTrue((await asyncio.wait_for(shell, 5))["ok"])
        [record] = self.maintenance()
        mine = [r for r in self.recorded.records("adb") if r["id"] in record["adb"]]
        self.assertEqual(
            [r["argv"] for r in mine],
            [["get-state"], ["shell", record["args"]["argv"]]],
        )
        self.assertTrue(all("parent" not in r for r in mine))


class Wakes(FakeAdb):
    def __init__(self, client: socket.socket):
        super().__init__()
        self.client = client
        self.local = ""

    def __call__(
        self, argv: list[str], *, input: str | None = None, **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        args = argv[3:]
        if args[0] == "reverse":
            self.local = args[2].removeprefix("localfilesystem:")
        if args == ["shell"]:
            self.client.connect(self.local)
        return super().__call__(argv, input=input, **kwargs)


class Link(unittest.IsolatedAsyncioTestCase):
    async def test_the_token_and_the_address_of_a_link_reach_neither_sink(self):
        for start in (companion.BROADCAST, companion.SERVICE):
            with self.subTest(start.command):
                await self.opened(start)

    async def opened(self, start: companion.Start) -> None:
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"RUNTIME_DIRECTORY": runtime}))
        self.enterContext(
            mock.patch.object(
                companion.secrets,
                "token_hex",
                side_effect=lambda n: SECRET if n == 16 else "0a1b2c3d",
            )
        )
        credentials(self, {"serial-phone": SERIAL})
        client = socket.socket(socket.AF_UNIX)
        self.addCleanup(client.close)
        self.enterContext(mock.patch.object(subprocess, "run", Wakes(client)))
        recorded = Recorded()
        written = recorded.to_real_sinks(self)
        with recorded.under():
            accepted = await companion.open_companion("phone", TOKEN, start)
        accepted.close()
        commands = [r["argv"] for r in recorded.records("adb")]
        self.assertEqual(
            [argv[0] for argv in commands], ["get-state", "reverse", "shell", "reverse"]
        )
        hidden = recorded.audit.hash(f"localabstract:puppetroid-{SECRET}")
        self.assertEqual(commands[1][1], hidden)
        self.assertIn(recorded.audit.hash(TOKEN), commands[2])
        self.assertIn(hidden, commands[2])
        self.assertEqual(commands[3], ["reverse", "--remove", hidden])
        data = written()
        self.assertIn(start.command.encode(), data)
        for value in (TOKEN, SECRET, SECRET[:8], SERIAL):
            self.assertNotIn(value.encode(), data)


if __name__ == "__main__":
    unittest.main()
