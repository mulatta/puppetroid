import asyncio
import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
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
MONTH = "2026-12"
CONFIG = {
    "version": 1,
    "devices": {"phone": {"sms": True}},
    "adapters": {
        "texts": {
            "device": "phone",
            "user": "texts",
            "requires": {"sms": True},
            "claims": ["sms"],
        },
    },
}


class AuditFile(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(CONFIG))
        self.state = root / "state"
        self.users = Users("texts")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.companion = FakeCompanion()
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

    async def adapter(self) -> Adapter:
        self.users.connect_as("texts")
        adapter = await Adapter.connect(self.socket, "texts")
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def asked(self, phone: Phone, type: str) -> dict[str, Any]:
        request = await phone.receive()
        assert request is not None
        self.assertEqual(request["type"], type)
        return request

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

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


if __name__ == "__main__":
    unittest.main()
