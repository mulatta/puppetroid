import asyncio
import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, Users
from fakeserver import FakeServer
from isolation import isolate_user_config
from ownerclient import WithClient
from recorded import Recorded

from puppetroid import socket as socket_module
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import MAX_STDIN, listen

SDK = ["getprop", "ro.build.version.sdk"]
SCRIPT = "getprop ro.build.version.sdk\necho \"$HOME\" 'done'\n"
CONFIG = {
    "version": 1,
    "devices": {"phone": {}},
    "adapters": {
        "texts": {"device": "phone", "user": "texts", "requires": {"screen": True}}
    },
}


def setUpModule() -> None:
    isolate_user_config()


class Operated(WithClient):
    config: ClassVar[dict[str, Any]] = CONFIG

    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(self.config))
        self.users = Users("texts")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(
            self, {"serial-phone": "TESTSERIAL01", "serial-tablet": "TESTSERIAL02"}
        )
        self.recorded = Recorded()
        self.ran: list[tuple[str, Sequence[str], str | None]] = []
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
        self, device: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((device, argv, stdin))
        return self.answer

    async def peer(self, user: str, adapter: str | None = None) -> Adapter:
        if adapter is None:
            return await self.client()
        self.users.connect_as(user)
        connected = await Adapter.connect(self.socket, adapter)
        self.addAsyncCleanup(connected.close)
        return connected

    async def shell_as(self, user: str, **args: Any) -> dict[str, Any]:
        peer = await self.peer(user)
        return await peer.request("device.shell", **args)

    def maintenance(self) -> list[dict[str, Any]]:
        return self.recorded.records("maintenance")


class Shell(Operated):
    async def test_a_client_gets_the_output_and_the_exit_status(self):
        self.answer = subprocess.CompletedProcess(SDK, 3, "35\n", "a warning\n")
        response = await self.shell_as("alice", device="phone", argv=SDK)
        self.assertEqual(
            response,
            {
                "ok": True,
                "result": {"status": 3, "stdout": "35\n", "stderr": "a warning\n"},
            },
        )
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_an_adapter_is_refused(self):
        texts = await self.peer("texts", "texts")
        response = await texts.request("device.shell", device="phone", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("a client only", response["error"])
        self.assertEqual(self.ran, [])

    async def test_root_the_owner_and_a_stranger_are_not_served(self):
        await self.admit()
        for uid in (0, os.getuid(), self.users.stranger):
            for path in (self.socket, self.gateway):
                with self.subTest(uid=uid, path=path):
                    self.users.peer = uid
                    reader, writer = await asyncio.open_unix_connection(path)
                    self.addCleanup(writer.close)
                    self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
        self.assertEqual(self.ran, [])

    async def test_the_record_holds_the_command_and_not_the_output(self):
        self.answer = subprocess.CompletedProcess(SDK, 0, "an output\n", "a warning\n")
        await self.shell_as("alice", device="phone", argv=SDK)
        await self.owner.settle()
        [record] = self.maintenance()
        self.assertEqual(
            {k: record[k] for k in ("peer", "device", "op", "args", "result")},
            {
                "peer": "client:alice",
                "device": "phone",
                "op": "device.shell",
                "args": self.recorded.args("device.shell", argv=SDK),
                "result": "exit 0",
            },
        )
        self.assertNotIn("an output", json.dumps(record))
        self.assertNotIn("a warning", json.dumps(record))

    async def test_a_refused_shell_is_a_maintenance_record_with_its_error(self):
        texts = await self.peer("texts", "texts")
        await texts.request("device.shell", device="phone", argv=SDK)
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

    async def test_a_script_on_stdin_reaches_the_shell_and_its_record(self):
        response = await self.shell_as("alice", argv=["sh"], stdin=SCRIPT)
        self.assertTrue(response["ok"], response)
        await self.owner.settle()
        self.assertEqual(self.ran, [("phone", ["sh"], SCRIPT)])
        [record] = self.maintenance()
        self.assertEqual(
            record["args"],
            self.recorded.args("device.shell", argv=["sh"], stdin=SCRIPT),
        )

    async def test_stdin_that_is_no_text_or_too_long_is_refused(self):
        for stdin in (
            5,
            ["echo"],
            "x" * (MAX_STDIN + 1),
            "가" * (MAX_STDIN // 3 + 1),
        ):
            with self.subTest(length=len(stdin) if isinstance(stdin, str) else 0):
                response = await self.shell_as("alice", argv=["sh"], stdin=stdin)
                self.assertFalse(response["ok"])
        self.assertEqual(self.ran, [])

    async def test_without_a_device_the_owner_runs_it_on_its_only_device(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertTrue(response["ok"], response)
        await self.owner.settle()
        self.assertEqual(self.ran, [("phone", SDK, None)])
        [record] = self.maintenance()
        self.assertEqual(record["device"], "phone")


class Turn(Operated):
    async def leased(self) -> Adapter:
        texts = await self.peer("texts", "texts")
        await texts.call("lease.open")
        return texts

    async def test_a_shell_waits_for_a_lease_and_runs_when_it_ends(self):
        texts = await self.leased()
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.sleep(0.2)
        self.assertFalse(shell.done())
        self.assertEqual(self.ran, [])
        await texts.call("lease.close")
        self.assertTrue((await asyncio.wait_for(shell, 5))["ok"])
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_a_lease_waits_for_a_shell_that_runs(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow(
            device: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            entered.set()
            release.wait(5)
            return self.answer

        self.owner.shell = slow
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.to_thread(entered.wait, 5)
        texts = await self.peer("texts", "texts")
        self.assertFalse((await texts.request("lease.open", wait=0))["ok"])
        release.set()
        self.assertTrue((await asyncio.wait_for(shell, 5))["ok"])
        await texts.call("lease.open", wait=5)

    async def test_a_shell_stops_a_server_that_may_still_run_before_it_runs(self):
        server = self.owner.servers["phone"]
        assert isinstance(server, FakeServer)
        self.assertTrue((await self.shell_as("alice", argv=SDK))["ok"])
        self.assertEqual(server.log, ["stop"])
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_a_shell_that_breaks_the_owner_gets_an_error_and_frees_the_turn(self):
        def broken(
            device: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            raise ValueError("secret output")

        self.owner.shell = broken
        response = await asyncio.wait_for(self.shell_as("alice", argv=SDK), 5)
        self.assertEqual(
            response, {"ok": False, "error": "the owner failed: ValueError"}
        )
        self.assertEqual(
            self.maintenance()[-1]["result"], "error: the owner failed: ValueError"
        )
        texts = await self.peer("texts", "texts")
        await texts.call("lease.open", wait=5)

    async def test_a_shell_waiting_when_the_owner_stops_gets_an_error(self):
        await self.leased()
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.sleep(0.2)
        await self.owner.stop()
        response = await asyncio.wait_for(shell, 5)
        self.assertFalse(response["ok"])
        self.assertIn("stopping", response["error"])
        self.assertEqual(self.ran, [])

    async def test_a_shell_whose_client_left_while_it_waited_never_runs(self):
        texts = await self.leased()
        alice = await self.peer("alice")
        waiting = asyncio.create_task(alice.request("device.shell", argv=SDK))
        await asyncio.sleep(0.2)
        await alice.close()
        with contextlib.suppress(ConnectionError):
            await asyncio.wait_for(waiting, 5)
        await texts.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.ran, [])
        self.assertTrue((await self.shell_as("alice", argv=SDK))["ok"])
        self.assertEqual(self.ran, [("phone", SDK, None)])


if __name__ == "__main__":
    unittest.main()
