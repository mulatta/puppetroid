import asyncio
import contextlib
import errno
import io
import json
import os
import subprocess
import tempfile
import threading
import types
import unittest
from collections.abc import Callable, Generator, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, FakeCompanion, Phone, Users
from fakescreen import DUMP, NOTES
from fakeserver import FakeServer
from test_audit import KEY, NUMBER, TEXT, Clock, at

from puppetroid import audit as audit_module
from puppetroid import companion
from puppetroid import socket as socket_module
from puppetroid.audit import Audit, Ledger
from puppetroid.model import Desired
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
MONTH = "2026-12"
CONFIG = {
    "version": 1,
    "devices": {"phone": {"sms": True}},
    "adapters": {
        "texts": {
            "device": "phone",
            "user": "texts",
            "requires": {"sms": True, "screen": True},
            "claims": ["sms"],
        },
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG]},
        },
    },
}
EVERYTHING = {"sms": 0, "mms": 0}
REFUSED = {
    "lease.open",
    "device.reconcile",
    "device.shell",
    "device.take",
    "app.start",
    "screen.scroll",
    "input.tap",
    "input.text",
    "input.key",
    "input.swipe",
    "notifications.reply",
    "notifications.act",
    "service.run",
    "share.send",
    "sms.send",
    "call.answer",
    "call.dial",
    "call.end",
    "call.audio",
    "call.recording",
}


class AuditFile(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(CONFIG))
        self.state = root / "state"
        self.users = Users("texts", "messenger")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.companion = FakeCompanion()
        self.addAsyncCleanup(self.companion.close)
        self.phone = FakeServer("phone")
        self.phone.answers = {DUMP: NOTES}
        self.ran: list[Sequence[str]] = []
        self.lines: list[str] = []
        self.logged: list[str] = []
        self.ledger = Ledger(self.state / "audit", log=self.logged.append)
        self.addCleanup(self.ledger.close)
        self.clock = Clock(at(2026, 12, 1))
        self.audit = Audit(
            KEY,
            [lambda line, at: self.lines.append(line)],
            self.ledger.last(),
            clock=self.clock,
            log=self.logged.append,
            ledger=self.ledger,
        )
        self.owner = Owner(
            config,
            self.state,
            run=self.run_device,
            open_link=self.companion.open,
            server=lambda name: self.phone,
            home=lambda name: self.phone.restore(),
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.audit,
            shell=self.shell,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(self.owner.on_devices, {})
        self.owner.on_devices({SERIAL: "device"})
        following = asyncio.create_task(self.owner.follow_audit())
        self.addCleanup(following.cancel)
        await self.owner.settle()

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        return Outcome([])

    def shell(
        self, device: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    async def up(self) -> Phone:
        phone = await self.companion.phone()
        phone.hello()
        await phone.receive()
        return phone

    async def adapter(self, name: str = "texts") -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def cli(self) -> Adapter:
        self.users.peer = os.getuid()
        cli = await Adapter.connect(self.socket)
        self.addAsyncCleanup(cli.close)
        return cli

    async def asked(self, phone: Phone, type: str) -> dict[str, Any]:
        request = await phone.receive()
        assert request is not None
        self.assertEqual(request["type"], type)
        return request

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    def status(self) -> dict[str, Any]:
        return json.loads((self.state / "phone" / "status.json").read_text())

    def written(self) -> None:
        self.audit.settled(self.audit.last()[0]).result(5)

    def kept(self, month: str = MONTH) -> list[dict[str, Any]]:
        path = self.state / "audit" / f"metadata-{month}.jsonl"
        return [json.loads(line) for line in path.read_bytes().splitlines()]

    @contextlib.contextmanager
    def slow_disk(self) -> Generator[tuple[threading.Event, threading.Event]]:
        syncing, release = threading.Event(), threading.Event()
        fsync = os.fsync

        def held(fd: int) -> None:
            syncing.set()
            release.wait(5)
            fsync(fd)

        try:
            with mock.patch.object(audit_module.os, "fsync", held):
                yield syncing, release
        finally:
            release.set()


class Durable(AuditFile):
    async def test_an_answer_waits_for_its_record_and_the_owner_serves_meanwhile(
        self,
    ):
        texts = await self.adapter()
        await texts.call("sms.subscribe")
        phone = await self.up()
        self.written()
        with self.slow_disk() as (syncing, release):
            sending = asyncio.create_task(
                texts.call("sms.send", address=NUMBER, text=TEXT)
            )
            request = await self.asked(phone, "send")
            phone.send(type="sent", id=request["id"], outcome="executed")
            self.assertTrue(await asyncio.to_thread(syncing.wait, 5))
            phone.send(type="row", table="sms", id=8)
            self.assertEqual((await texts.event())["id"], 8)
            self.assertFalse(sending.done())
            release.set()
            self.assertEqual(await sending, {"outcome": "executed"})
            sent = [r for r in self.kept() if r.get("op") == "sms.send"]
            self.assertEqual([r["result"] for r in sent], ["executed"])


class Unavailable(AuditFile):
    def block(self) -> Path:
        blocked = self.state / "audit" / "metadata-2027-01.jsonl"
        blocked.mkdir()
        self.clock.now = at(2027, 1, 1)
        return blocked

    async def read(self, texts: Adapter, phone: Phone) -> None:
        reading = asyncio.create_task(texts.call("sms.read", after=EVERYTHING))
        request = await self.asked(phone, "read")
        phone.send(type="rows", id=request["id"], rows=[])
        self.assertEqual(await reading, {"rows": []})

    async def send(self, texts: Adapter, phone: Phone) -> Any:
        sending = asyncio.create_task(texts.call("sms.send", address=NUMBER, text=TEXT))
        request = await self.asked(phone, "send")
        phone.send(type="sent", id=request["id"], outcome="executed")
        return await sending

    async def refused(self, peer: Adapter, op: str, **args: Any) -> str:
        response = await asyncio.wait_for(peer.request(op, **args), 5)
        self.assertFalse(response["ok"], response)
        return response["error"]

    def test_the_ops_refused_are_those_that_take_the_turn_write_or_act(self):
        self.assertEqual(socket_module.WRITES, REFUSED)

    async def test_while_the_file_fails_the_ops_that_act_are_refused(self):
        texts = await self.adapter()
        messenger = await self.adapter("messenger")
        leaser = await self.adapter()
        await leaser.call("lease.open")
        cli = await self.cli()
        phone = await self.up()
        self.block()
        await self.read(texts, phone)
        for peer, op, args in (
            (texts, "sms.send", {"address": NUMBER, "text": TEXT}),
            (texts, "lease.open", {}),
            (leaser, "input.tap", {"x": 1, "y": 2}),
            (cli, "device.shell", {"device": "phone", "argv": ["true"]}),
        ):
            with self.subTest(op=op):
                error = await self.refused(peer, op, **args)
                self.assertRegex(error, r"^audit unavailable: .*Is a directory")
        await self.read(texts, phone)
        self.assertEqual(self.ran, [])
        self.assertNotIn("click", [method for method, _ in self.phone.calls])
        self.assertEqual(await messenger.call("notifications.subscribe"), {})
        self.assertRegex(
            await self.refused(leaser, "screen.read"), r"^audit unavailable: "
        )
        self.assertEqual(await leaser.call("lease.close"), {})
        self.assertFalse((await cli.call("audit.verify"))["intact"])
        refusals = [
            r["result"]
            for r in map(json.loads, self.lines)
            if r.get("op") in REFUSED and r["result"].startswith("error: audit")
        ]
        self.assertEqual(len(refusals), 4)

    async def test_the_next_record_the_file_takes_ends_the_state(self):
        texts = await self.adapter()
        phone = await self.up()
        blocked = self.block()
        await self.read(texts, phone)
        await self.refused(texts, "sms.send", address=NUMBER, text=TEXT)
        blocked.rmdir()
        await self.read(texts, phone)
        self.assertEqual(await self.send(texts, phone), {"outcome": "executed"})
        self.assertEqual(
            [r.get("op") for r in self.kept("2027-01")], ["sms.read", "sms.send"]
        )
        self.assertEqual(len(self.logged), 2, self.logged)
        self.assertIn("Is a directory", self.logged[0])
        self.assertIn("again", self.logged[1])

    async def test_a_file_system_without_a_free_block_takes_no_record(self):
        texts = await self.adapter()
        phone = await self.up()
        self.written()
        full = types.SimpleNamespace(f_bavail=0)
        with mock.patch.object(audit_module.os, "fstatvfs", lambda fd: full):
            await self.read(texts, phone)
            error = await self.refused(texts, "sms.send", address=NUMBER, text=TEXT)
        self.assertRegex(error, r"^audit unavailable: .*No space left on device")
        self.assertNotIn("sms.read", [r.get("op") for r in self.kept()])

    async def test_the_status_shows_the_audit_unavailable_while_the_file_fails(
        self,
    ):
        texts = await self.adapter()
        phone = await self.up()
        self.assertNotIn("audit", self.status())
        blocked = self.block()
        await self.read(texts, phone)
        await self.until(lambda: self.status().get("audit") == "unavailable")
        self.assertIn("Is a directory", self.status()["auditError"])
        blocked.rmdir()
        await self.read(texts, phone)
        await self.until(lambda: "audit" not in self.status())
        self.assertNotIn("auditError", self.status())

    async def test_a_journal_that_fails_refuses_nothing(self):
        def broken(line: str, at: float) -> None:
            raise OSError(errno.ENOBUFS, os.strerror(errno.ENOBUFS))

        self.audit.sinks = [broken]
        texts = await self.adapter()
        phone = await self.up()
        self.assertEqual(await self.send(texts, phone), {"outcome": "executed"})
        self.assertEqual(await self.send(texts, phone), {"outcome": "executed"})

    async def test_an_op_admitted_before_the_file_failed_runs_to_its_end(self):
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(texts.call("sms.send", address=NUMBER, text=TEXT))
        request = await self.asked(phone, "send")
        self.block()
        await self.read(texts, phone)
        await self.refused(texts, "sms.send", address=NUMBER, text=TEXT)
        phone.send(type="sent", id=request["id"], outcome="executed")
        self.assertEqual(await sending, {"outcome": "executed"})


if __name__ == "__main__":
    unittest.main()
