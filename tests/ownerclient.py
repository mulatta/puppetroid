import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import socket
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from fakecompanion import Adapter, Users

sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))

from puppetroid.adapter.access import Client, Power, Whole
from puppetroid.owner import Owner
from puppetroid.socket import ClientConnection, listen
from puppetroid_client import upkeep
from puppetroid_client.failure import Failure
from puppetroid_client.phone import OnEvent, Phone

GATEWAY = 4242
ALICE = Client("alice", "phone", Whole("all"), powers=frozenset(Power))


def token(name: str) -> str:
    return f"canary-token-of-{name}"


class SocketPhone(Phone):
    def __init__(self, path: Path) -> None:
        self.path = path

    def _answer(self, op: str, args: dict[str, Any], on_event: OnEvent) -> Any:
        hello = {"token": token("alice"), "protocol": 2}
        with socket.socket(socket.AF_UNIX) as connection:
            connection.connect(str(self.path))
            with connection.makefile("rw") as stream:

                def write(op: str, args: dict[str, Any]) -> None:
                    stream.write(json.dumps({"op": op, "args": args}) + "\n")
                    stream.flush()

                write("hello", hello)
                stream.readline()
                write(op, args)
                while "ok" not in (message := json.loads(stream.readline())):
                    on_event(message)
                return message


class WithClient(unittest.IsolatedAsyncioTestCase):
    owner: Owner
    users: Users
    socket: Path
    gateway: Path | None = None

    async def admit(self) -> Path:
        digest = hashlib.sha256(token("alice").encode()).digest()
        self.owner.peers = replace(self.owner.peers, gateway=GATEWAY)
        self.owner.clients = self.owner.clients | {"alice": ALICE}
        self.owner.tokens = self.owner.tokens | {"alice": digest}
        self.users.peer = GATEWAY
        if self.gateway is None:
            self.gateway = self.socket.with_name("client.sock")
            server = await listen(self.owner, self.gateway, ClientConnection)
            self.addAsyncCleanup(server.wait_closed)
            self.addCleanup(server.close)
        return self.gateway

    async def client(self) -> Adapter:
        connection = await Adapter.connect(await self.admit())
        self.addAsyncCleanup(connection.close)
        await connection.call("hello", token=token("alice"), protocol=2)
        return connection

    async def audit_show(self, id: int, picture: bool = False) -> tuple[int, str, str]:
        peer = self.users.peer
        phone = SocketPhone(await self.admit())
        args = argparse.Namespace(id=id, picture=picture)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = await asyncio.to_thread(upkeep.show, phone, args)
            except Failure as e:
                status = 1
                err.write(str(e))
        self.users.peer = peer
        return status, out.getvalue(), err.getvalue()
