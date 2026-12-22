import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

from puppetroid.adapter import Refused, connect
from puppetroid.adapter.sms import (
    Batch,
    Cursor,
    Executed,
    Failed,
    Part,
    Row,
    Unknown,
    follow,
    media,
    read,
    send,
)

WAIT = 2

type Answer = Callable[[dict[str, Any]], dict[str, Any]]


def sms(id: int, body: str = "안녕") -> dict[str, Any]:
    return {
        "table": "sms",
        "id": id,
        "thread_id": 2,
        "address": "5550100",
        "date": 1000 + id,
        "type": "inbox",
        "body": body,
        "media": [],
    }


def mms(id: int) -> dict[str, Any]:
    return {
        "table": "mms",
        "id": id,
        "thread_id": 2,
        "address": None,
        "date": 2000 + id,
        "type": "sent",
        "body": None,
        "media": [{"part": 11, "mime": "image/jpeg", "name": None}],
    }


class FakeOwner:
    def __init__(self, answer: Answer) -> None:
        self.answer = answer
        self.requests: list[dict[str, Any]] = []
        self.writers: list[asyncio.StreamWriter] = []

    async def serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.writers.append(writer)
        while line := await reader.readline():
            request = json.loads(line)
            if request["op"] == "hello":
                result: dict[str, Any] = {"device": "phone", "protocol": 1}
            else:
                self.requests.append({"op": request["op"]} | request["args"])
                result = self.answer(request)
            if "error" in result:
                response = {"id": request["id"], "ok": False} | result
            else:
                response = {"id": request["id"], "ok": True, "result": result}
            writer.write(json.dumps(response).encode() + b"\n")
        writer.close()

    def event(self, **event: Any) -> None:
        for writer in self.writers:
            writer.write(json.dumps(event).encode() + b"\n")


class Library(unittest.IsolatedAsyncioTestCase):
    async def connected(self, answer: Answer):
        owner = FakeOwner(answer)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = await asyncio.start_unix_server(owner.serve, root / "owner.sock")
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        connection = await asyncio.wait_for(connect("texts", root / "owner.sock"), WAIT)
        self.addAsyncCleanup(connection.close)
        return owner, connection


class Read(Library):
    async def test_rows_are_typed_and_the_cursor_moves_past_them(self):
        owner, connection = await self.connected(
            lambda request: {"rows": [sms(7), mms(3), sms(8)]}
        )
        batch = await read(connection, Cursor(sms=6, mms=2), limit=3)
        self.assertEqual(
            owner.requests,
            [{"op": "sms.read", "after": {"sms": 6, "mms": 2}, "limit": 3}],
        )
        self.assertEqual(batch.cursor, Cursor(sms=8, mms=3))
        self.assertEqual(
            batch.rows[1],
            Row(
                table="mms",
                id=3,
                thread_id=2,
                address=None,
                date=2003,
                type="sent",
                body=None,
                media=(Part(part=11, mime="image/jpeg", name=None),),
            ),
        )
        self.assertEqual([row.body for row in batch.rows], ["안녕", None, "안녕"])

    async def test_no_rows_keep_the_cursor(self):
        _, connection = await self.connected(lambda request: {"rows": []})
        self.assertEqual(
            await read(connection, Cursor(sms=8, mms=3)),
            Batch(rows=(), cursor=Cursor(sms=8, mms=3)),
        )

    async def test_a_row_of_an_unknown_type_is_refused(self):
        _, connection = await self.connected(
            lambda request: {"rows": [sms(7) | {"type": "draft"}]}
        )
        with self.assertRaises(ValueError):
            await read(connection, Cursor())

    async def test_a_refused_read_raises(self):
        _, connection = await self.connected(
            lambda request: {"error": "adapter 'texts' requires no sms"}
        )
        with self.assertRaises(Refused):
            await read(connection, Cursor())


class Follow(Library):
    async def test_it_subscribes_reads_and_waits_for_a_new_row(self):
        store = [sms(7)]

        def answer(request: dict[str, Any]) -> dict[str, Any]:
            if request["op"] == "sms.subscribe":
                return {}
            after = request["args"]["after"]["sms"]
            return {"rows": [row for row in store if row["id"] > after]}

        owner, connection = await self.connected(answer)
        batches = follow(connection, Cursor(sms=6))
        first = await asyncio.wait_for(anext(batches), WAIT)
        self.assertEqual(
            ([row.id for row in first.rows], first.cursor), ([7], Cursor(sms=7))
        )
        waiting = asyncio.ensure_future(anext(batches))
        await asyncio.sleep(0.1)
        self.assertFalse(waiting.done())
        store.append(sms(8))
        owner.event(event="row", table="sms", id=8)
        second = await asyncio.wait_for(waiting, WAIT)
        self.assertEqual([row.id for row in second.rows], [8])
        self.assertEqual(
            [(r["op"], r.get("after")) for r in owner.requests],
            [
                ("sms.subscribe", None),
                ("sms.read", {"sms": 6, "mms": 0}),
                ("sms.read", {"sms": 7, "mms": 0}),
                ("sms.read", {"sms": 7, "mms": 0}),
            ],
        )

    async def test_it_raises_a_refusal_that_a_new_link_does_not_lift(self):
        _, connection = await self.connected(
            lambda request: (
                {} if request["op"] == "sms.subscribe" else {"error": "could not read"}
            )
        )
        with self.assertRaises(Refused):
            await asyncio.wait_for(anext(follow(connection, Cursor())), WAIT)


class Media(Library):
    DATA = bytes(range(250)) * 4

    async def test_it_reads_every_piece_of_a_part(self):
        def answer(request: dict[str, Any]) -> dict[str, Any]:
            offset = request["args"]["offset"]
            piece = self.DATA[offset : offset + 400]
            return {
                "data": base64.b64encode(piece).decode(),
                "last": offset + len(piece) == len(self.DATA),
            }

        owner, connection = await self.connected(answer)
        self.assertEqual(await media(connection, 11), self.DATA)
        self.assertEqual(
            owner.requests,
            [{"op": "sms.media", "part": 11, "offset": n} for n in (0, 400, 800)],
        )

    async def test_a_refusal_keeps_its_reason(self):
        _, connection = await self.connected(
            lambda request: {"error": "no part 11", "reason": "gone"}
        )
        with self.assertRaises(Refused) as refused:
            await media(connection, 11)
        self.assertEqual(refused.exception.reason, "gone")


class Send(Library):
    async def test_each_outcome_is_typed(self):
        for result, outcome in (
            ({"outcome": "executed"}, Executed()),
            ({"outcome": "unknown"}, Unknown()),
            ({"outcome": "failed", "reason": "no_service"}, Failed("no_service")),
            (
                {
                    "outcome": "failed",
                    "reason": "generic_failure",
                    "detail": "IllegalArgumentException",
                },
                Failed("generic_failure", "IllegalArgumentException"),
            ),
            (
                {"outcome": "failed", "reason": "not_connected"},
                Failed("not_connected"),
            ),
        ):
            with self.subTest(result=result):
                owner, connection = await self.connected(
                    lambda request, result=result: result
                )
                self.assertEqual(
                    await send(connection, "5550100", "안녕하세요"), outcome
                )
                self.assertEqual(
                    owner.requests,
                    [{"op": "sms.send", "address": "5550100", "text": "안녕하세요"}],
                )

    async def test_an_unknown_reason_is_refused(self):
        _, connection = await self.connected(
            lambda request: {"outcome": "failed", "reason": "busy"}
        )
        with self.assertRaises(ValueError):
            await send(connection, "5550100", "hi")


class Layers(unittest.TestCase):
    def test_it_imports_nothing_of_a_chat(self):
        environment = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
        loaded = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, puppetroid.adapter.sms; print(*sys.modules)",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertIn("puppetroid.adapter.sms", loaded)
        self.assertEqual(
            [
                name
                for name in loaded
                if name.startswith(
                    ("puppetroid.adapter.conversation", "puppetroid.adapter.chat")
                )
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
