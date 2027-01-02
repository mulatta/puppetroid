import asyncio
import http.client
import io
import json
import random
import subprocess
import threading
import unittest
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from unittest import mock

from test_clients import ALL, CLIENTS, CONFIG, SERIALS, client, token
from test_gateway import NODES, READ, Opened

from puppetroid.gateway import OPS

SEED = 52711
ORDERS = 12
STEPS = 30
KINDS = ("shell", "shell", "read", "nodes")
ACTIONS = [*["send"] * 7, *["finish"] * 4, *["leave"] * 4, "stop"]


class Said:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def makefile(self, mode: str) -> io.BytesIO:
        return io.BytesIO(self.data)


@dataclass
class Asked:
    number: int
    name: str
    kind: str
    writer: asyncio.StreamWriter
    reading: asyncio.Task[bytes]


class Orders(Opened):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(
            mock.patch.dict(CONFIG, devices={name: {"holdIdle": 0} for name in SERIALS})
        )
        self.declare(alice=CLIENTS["alice"], bob=client("bob", **ALL))
        self.owner.shell = self.held
        self.gates: dict[int, threading.Event] = {}
        self.begun: list[int] = []
        self.running: int | None = None
        self.live: list[Asked] = []
        self.left: list[int] = []
        self.number = 0
        self.away = False

    def held(
        self, name: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        number = int(argv[1])
        gate = self.gates[number] = threading.Event()
        self.begun.append(number)
        self.running = number
        gate.wait(5)
        return subprocess.CompletedProcess(argv, 0, f"said for {number}", "")

    async def send(self, name: str, kind: str) -> Asked:
        self.number += 1
        number = self.number
        body: dict[str, Any] = NODES | {"id": number}
        if kind == "read":
            body = READ | {"id": number, "ref": f"mcp:{number}"}
        elif kind == "shell":
            args = {"argv": ["echo", str(number)]}
            body = {"op": "device.shell", "id": number, "args": args}
            body["ref"] = f"mcp:{number}"
        data = json.dumps(body)
        reader, writer = await asyncio.open_connection(*self.address)
        writer.write(
            f"POST {'/mcp' if kind == 'nodes' else OPS} HTTP/1.1\r\n"
            f"Authorization: Bearer {token(name)}\r\nConnection: close\r\n"
            f"Content-Length: {len(data)}\r\n\r\n{data}".encode()
        )
        return Asked(number, name, kind, writer, asyncio.create_task(reader.read()))

    async def response(self, asked: Asked) -> http.client.HTTPResponse:
        data = await asyncio.wait_for(asked.reading, 2)
        asked.writer.close()
        response = http.client.HTTPResponse(Said(data))  # ty: ignore[invalid-argument-type]
        response.begin()
        return response

    async def answered(self, asked: Asked) -> None:
        response = await self.response(asked)
        self.assertEqual(response.status, 200)
        answer = json.loads(response.read().splitlines()[-1])
        self.assertEqual(answer["id"], asked.number)
        if asked.kind == "nodes":
            self.assertFalse(answer["result"].get("isError"), answer)
        else:
            self.assertTrue(answer["ok"], answer)
        if asked.kind == "shell":
            self.assertEqual(answer["result"]["stdout"], f"said for {asked.number}")
        [record] = [
            record
            for record in self.recorded.records()
            if record.get("ref") == f"mcp:{asked.number}"
        ]
        self.assertEqual(record["peer"], f"client:{asked.name}")

    async def cut(self, asked: Asked) -> None:
        response = await self.response(asked)
        if response.status == 503:
            self.assertNotIn(asked.number, self.begun)
            return
        if asked.kind == "nodes":
            self.assertEqual(json.loads(response.read())["id"], asked.number)
            return
        try:
            answer = json.loads(response.read())
        except http.client.IncompleteRead as broken:
            self.assertEqual(broken.partial, b"")
        else:
            self.assertEqual((asked.kind, answer["id"]), ("read", asked.number))

    def leave(self, asked: Asked, ran: Counter[str]) -> None:
        runs = asked.number in self.begun
        if asked.kind == "shell" and not runs:
            self.left.append(asked.number)
        ran["left while it ran"] += runs

    async def quiet(self) -> None:
        def still() -> bool:
            open_ = [asked for asked in self.live if not asked.reading.done()]
            return len(self.owner.client_connections) == len(open_) and (
                self.running is not None or not open_
            )

        await self.until(still)
        for asked in [asked for asked in self.live if asked.reading.done()]:
            self.live.remove(asked)
            await self.answered(asked)

    async def finish(self) -> None:
        if self.running is None:
            return
        number, self.running = self.running, None
        self.gates[number].set()
        for asked in self.live:
            if asked.number == number:
                await asyncio.wait_for(asyncio.shield(asked.reading), 2)
        await self.quiet()

    async def step(self, rng: random.Random, action: str, ran: Counter[str]) -> None:
        if action == "start" and self.away:
            self.away = False
            self.gateway.with_name("away.sock").rename(self.gateway)
        elif action == "send":
            name, kind = rng.choice(("alice", "bob")), rng.choice(KINDS)
            asked = await self.send(name, kind)
            if self.away:
                self.assertEqual((await self.response(asked)).status, 503)
                ran["refused"] += 1
                return
            self.live.append(asked)
            await self.quiet()
            ran["overlap"] += len({asked.name for asked in self.live}) > 1
        elif action == "finish":
            await self.finish()
        elif action == "leave" and self.live:
            asked = rng.choice(self.live)
            self.live.remove(asked)
            self.leave(asked, ran)
            if rng.random() < 0.5:
                asked.writer.transport.abort()
            asked.writer.close()
            await asked.reading
            await self.quiet()
        elif action == "stop" and not self.away:
            self.away = True
            self.gateway.rename(self.gateway.with_name("away.sock"))
            for connection in list(self.owner.client_connections):
                connection.writer.close()
            for asked in self.live:
                self.leave(asked, ran)
                await self.cut(asked)
                ran["cut"] += 1
            self.live.clear()
            await self.quiet()

    async def test_any_order_gives_each_request_its_own_answer(self):
        rng = random.Random(SEED)
        ran: Counter[str] = Counter()
        for order in range(ORDERS):
            steps: list[str] = []
            with self.subTest(order=order, steps=steps):
                for _ in range(STEPS):
                    action = rng.choice(["start", *ACTIONS] if self.away else ACTIONS)
                    steps.append(action)
                    await self.step(rng, action, ran)
                await self.step(rng, "start", ran)
                while self.running is not None:
                    await self.finish()
                self.assertEqual(self.live, [])
        self.assertEqual(set(self.left) & set(self.begun), set())
        self.assertEqual(len(self.begun), len(set(self.begun)))
        for record in self.recorded.records():
            ref = record.get("ref") or ""
            if ref.startswith("mcp:") and int(ref.removeprefix("mcp:")) in self.left:
                self.assertEqual(record["result"], "cancelled")
        self.assertGreater(len(self.left), 5)
        for kind in ("refused", "overlap", "cut", "left while it ran"):
            self.assertGreater(ran[kind], 5, ran)


if __name__ == "__main__":
    unittest.main()
