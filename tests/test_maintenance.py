import asyncio
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, Users
from fakeserver import FakeServer
from recorded import Recorded

from puppetroid import cli
from puppetroid import socket as socket_module
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SDK = ["getprop", "ro.build.version.sdk"]
CONFIG = {
    "version": 1,
    "devices": {"phone": {}},
    "adapters": {"texts": {"device": "phone", "user": "texts", "requires": {}}},
    "operators": ["alice"],
}


class Operated(unittest.IsolatedAsyncioTestCase):
    config: ClassVar[dict[str, Any]] = CONFIG

    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(self.config))
        self.users = Users("texts", "alice")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(
            self, {"serial-phone": "TESTSERIAL01", "serial-tablet": "TESTSERIAL02"}
        )
        self.recorded = Recorded()
        self.ran: list[tuple[str, Sequence[str]]] = []
        self.answer = subprocess.CompletedProcess(SDK, 0, "35\n", "")
        self.owner = Owner(
            config,
            root / "state",
            run=lambda name, desired, hold: Outcome([]),
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
            shell=self.shell,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)

    def shell(
        self, device: str, argv: Sequence[str]
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((device, argv))
        return self.answer

    async def peer(self, user: str, adapter: str | None = None) -> Adapter:
        self.users.connect_as(user)
        connected = await Adapter.connect(self.socket, adapter)
        self.addAsyncCleanup(connected.close)
        return connected

    async def shell_as(self, user: str, **args: Any) -> dict[str, Any]:
        peer = await self.peer(user)
        return await peer.request("phone.shell", **args)

    def maintenance(self) -> list[dict[str, Any]]:
        return self.recorded.records("maintenance")


class Shell(Operated):
    async def test_an_operator_gets_the_output_and_the_exit_status(self):
        self.answer = subprocess.CompletedProcess(SDK, 3, "35\n", "a warning\n")
        response = await self.shell_as("alice", device="phone", argv=SDK)
        self.assertEqual(
            response,
            {
                "ok": True,
                "result": {"status": 3, "stdout": "35\n", "stderr": "a warning\n"},
            },
        )
        self.assertEqual(self.ran, [("phone", SDK)])

    async def test_an_adapter_is_refused(self):
        texts = await self.peer("texts", "texts")
        response = await texts.request("phone.shell", device="phone", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("CLI", response["error"])
        self.assertEqual(self.ran, [])

    async def test_a_user_who_is_no_operator_is_not_served(self):
        self.users.peer = self.users.stranger
        reader, writer = await asyncio.open_unix_connection(self.socket)
        self.addCleanup(writer.close)
        self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
        self.assertEqual(self.ran, [])

    async def test_the_record_holds_the_command_and_not_the_output(self):
        self.answer = subprocess.CompletedProcess(SDK, 0, "an output\n", "a warning\n")
        await self.shell_as("alice", device="phone", argv=SDK)
        await self.owner.settle()
        self.assertEqual(len(self.recorded.lines), 1)
        [record] = self.maintenance()
        self.assertEqual(
            {k: record[k] for k in ("peer", "device", "op", "args", "result")},
            {
                "peer": f"cli:{self.users.uids['alice']}",
                "device": "phone",
                "op": "phone.shell",
                "args": {"argv": SDK},
                "result": "exit 0",
            },
        )
        self.assertNotIn("an output", json.dumps(record))
        self.assertNotIn("a warning", json.dumps(record))

    async def test_a_refused_shell_is_a_maintenance_record_with_its_error(self):
        texts = await self.peer("texts", "texts")
        await texts.request("phone.shell", device="phone", argv=SDK)
        await self.owner.settle()
        [record] = self.maintenance()
        self.assertEqual(record["peer"], "adapter:texts")
        self.assertTrue(record["result"].startswith("error: "), record)

    async def test_a_device_that_is_not_declared_or_a_bad_argv_is_refused(self):
        for args in (
            {"device": "other", "argv": SDK},
            {"device": "phone"},
            {"device": "phone", "argv": []},
            {"device": "phone", "argv": "getprop"},
            {"device": "phone", "argv": ["getprop", 5]},
        ):
            with self.subTest(args=args):
                response = await self.shell_as("alice", **args)
                self.assertFalse(response["ok"])
        self.assertEqual(self.ran, [])

    async def test_without_a_device_the_owner_runs_it_on_its_only_device(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertTrue(response["ok"], response)
        await self.owner.settle()
        self.assertEqual(self.ran, [("phone", SDK)])
        [record] = self.maintenance()
        self.assertEqual(record["device"], "phone")


class SeveralDevices(Operated):
    config = CONFIG | {"devices": {"phone": {}, "tablet": {}}}

    async def test_without_a_device_the_owner_names_its_devices(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("phone, tablet", response["error"])
        self.assertEqual(self.ran, [])


class NoDevice(Operated):
    config = CONFIG | {"devices": {}, "adapters": {}}

    async def test_without_a_device_the_owner_says_it_has_none(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("no device", response["error"])
        self.assertEqual(self.ran, [])


class Command(Operated):
    async def command(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        self.users.connect_as("alice")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(cli.main, list(argv))
        return status, out.getvalue(), err.getvalue()

    async def test_the_command_prints_the_output_and_exits_with_its_status(self):
        self.answer = subprocess.CompletedProcess(SDK, 3, "35\n", "a warning\n")
        ran = await self.command(
            "shell", "--socket", str(self.socket), "phone", "--", "ls", "-l", "/sdcard"
        )
        self.assertEqual(ran, (3, "35\n", "a warning\n"))
        self.assertEqual(self.ran, [("phone", ["ls", "-l", "/sdcard"])])

    async def test_without_a_device_the_command_runs_on_the_only_one(self):
        ran = await self.command("shell", "--socket", str(self.socket), "--", *SDK)
        self.assertEqual(ran, (0, "35\n", ""))
        self.assertEqual(self.ran, [("phone", SDK)])

    async def test_an_argv_that_starts_with_a_dash_is_the_command(self):
        await self.command("shell", "--socket", str(self.socket), "--", "-x", "y")
        self.assertEqual(self.ran, [("phone", ["-x", "y"])])

    async def test_a_refusal_is_one_line_and_exit_1(self):
        status, out, err = await self.command(
            "shell", "--socket", str(self.socket), "other", "--", *SDK
        )
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertIn("'other' is not declared", err)

    async def test_the_command_without_a_separator_or_under_phone_is_refused(self):
        for argv in (
            ["shell", "--socket", str(self.socket), "phone", *SDK],
            ["shell", "--socket", str(self.socket), "--"],
            ["phone", "phone", "shell", "--socket", str(self.socket), "--", *SDK],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as exited:
                await self.command(*argv)
            self.assertEqual(exited.exception.code, 2)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
