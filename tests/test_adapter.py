import asyncio
import base64
import hashlib
import json
import tempfile
import unittest
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from puppetroid.adapter import (
    MAX_LINE,
    MAX_REQUEST,
    Connection,
    Mismatch,
    NotSent,
    Refused,
    UnknownProtocol,
    connect,
)

WAIT = 2

type Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


def line(message: dict[str, Any]) -> bytes:
    return json.dumps(message).encode() + b"\n"


def padded(message: dict[str, Any], size: int) -> bytes:
    empty = len(json.dumps({**message, "pad": ""}).encode())
    return line({**message, "pad": "x" * (size - empty)})


async def greet(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, **result: Any
) -> dict[str, Any]:
    request = json.loads(await reader.readline())
    writer.write(line({"id": request["id"], "ok": True, "result": result}))
    return request


class Owner(unittest.IsolatedAsyncioTestCase):
    async def owner(self, handler: Handler) -> Path:
        writers: list[asyncio.StreamWriter] = []

        async def serve(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            writers.append(writer)
            try:
                await handler(reader, writer)
            finally:
                writer.close()

        def hang_up() -> None:
            for writer in writers:
                writer.close()

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = await asyncio.start_unix_server(
            serve, root / "owner.sock", limit=2 * MAX_LINE
        )
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(hang_up)
        return root / "owner.sock"

    async def connected(self, handler: Handler) -> Connection:
        async def greeted(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            await greet(reader, writer, device="phone", protocol=2)
            await handler(reader, writer)

        connection = await asyncio.wait_for(
            connect("messenger", await self.owner(greeted)), WAIT
        )
        self.addAsyncCleanup(connection.close)
        return connection


class Hello(Owner):
    async def test_it_names_the_adapter_and_the_protocol(self):
        said: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )

        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            said.set_result(await greet(reader, writer, device="phone", protocol=2))
            await reader.read()

        connection = await asyncio.wait_for(
            connect("messenger", await self.owner(owner)), WAIT
        )
        self.addAsyncCleanup(connection.close)
        request = await said
        self.assertEqual(
            (request["op"], request["args"]),
            ("hello", {"adapter": "messenger", "protocol": 2}),
        )
        self.assertEqual(connection.device, "phone")

    async def test_an_owner_of_an_unknown_protocol_is_refused(self):
        for result in ({"device": "phone", "protocol": 1}, {"device": "phone"}):
            closed: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

            async def owner(
                reader: asyncio.StreamReader,
                writer: asyncio.StreamWriter,
                result: dict[str, Any] = result,
                closed: asyncio.Future[bytes] = closed,
            ) -> None:
                await greet(reader, writer, **result)
                closed.set_result(await reader.read())

            with self.subTest(result=result):
                with self.assertRaises(UnknownProtocol):
                    await asyncio.wait_for(
                        connect("messenger", await self.owner(owner)), WAIT
                    )
                self.assertEqual(await asyncio.wait_for(closed, WAIT), b"")

    async def test_an_owner_that_refuses_the_adapter_is_an_error(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            request = json.loads(await reader.readline())
            writer.write(line({"id": request["id"], "ok": False, "error": "no"}))
            await reader.read()

        with self.assertRaises(Refused):
            await asyncio.wait_for(connect("messenger", await self.owner(owner)), WAIT)

    async def test_an_owner_that_closes_at_once_is_an_error(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            pass

        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(connect("messenger", await self.owner(owner)), WAIT)


class Requests(Owner):
    async def test_a_result_comes_back_and_a_refusal_is_raised(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            while data := await reader.readline():
                request = json.loads(data)
                if request["op"] == "lease.open":
                    answer = {
                        "ok": True,
                        "result": {"timeout": request["args"]["timeout"]},
                    }
                else:
                    answer = {"ok": False, "error": "this op needs lease.open first"}
                writer.write(line({"id": request["id"], **answer}))

        connection = await self.connected(owner)
        self.assertEqual(await connection.call("lease.open", timeout=7), {"timeout": 7})
        with self.assertRaises(Refused) as refused:
            await connection.call("lease.close")
        self.assertEqual(str(refused.exception), "this op needs lease.open first")

    async def test_each_response_reaches_its_own_request(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            first = json.loads(await reader.readline())
            second = json.loads(await reader.readline())
            for request in (second, first):
                writer.write(
                    line({"id": request["id"], "ok": True, "result": request["op"]})
                )
            await reader.read()

        connection = await self.connected(owner)
        slow = asyncio.create_task(connection.call("lease.open"))
        await asyncio.sleep(0)
        fast = asyncio.create_task(connection.call("device.wait_ready"))
        self.assertEqual(
            await asyncio.wait_for(asyncio.gather(slow, fast), WAIT),
            ["lease.open", "device.wait_ready"],
        )

    async def test_a_request_over_the_limit_is_not_sent(self):
        received: list[int] = []

        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            while data := await reader.readline():
                received.append(len(data) - 1)
                writer.write(
                    line({"id": json.loads(data)["id"], "ok": True, "result": {}})
                )

        connection = await self.connected(owner)
        empty = len(
            json.dumps({"id": 2, "op": "notifications.reply", "args": {"text": ""}})
        )
        with self.assertRaises(ValueError):
            await connection.call(
                "notifications.reply", text="x" * (MAX_REQUEST - empty + 1)
            )
        await connection.call("notifications.reply", text="x" * (MAX_REQUEST - empty))
        self.assertEqual(received, [MAX_REQUEST])

    async def test_text_that_is_not_unicode_is_not_sent(self):
        received: list[str] = []

        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            while data := await reader.readline():
                request = json.loads(data)
                received.append(request["op"])
                writer.write(line({"id": request["id"], "ok": True, "result": {}}))

        connection = await self.connected(owner)
        with self.assertRaises(ValueError):
            await connection.call("notifications.reply", text="\ud800")
        await connection.call("lease.close")
        self.assertEqual(received, ["lease.close"])


class Events(Owner):
    async def test_events_arrive_in_order_around_a_response(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            request = json.loads(await reader.readline())
            writer.write(line({"event": "posted", "seq": 1}))
            writer.write(line({"id": request["id"], "ok": True, "result": {}}))
            writer.write(line({"event": "posted", "seq": 2}))
            await reader.read()

        connection = await self.connected(owner)
        self.assertEqual(await connection.call("notifications.subscribe"), {})
        events = [await asyncio.wait_for(connection.event(), WAIT) for _ in range(2)]
        self.assertEqual([event["seq"] for event in events], [1, 2])

    async def test_an_event_line_of_the_longest_size_is_read(self):
        event = {"event": "posted", "seq": 1}

        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            writer.write(padded(event, MAX_LINE))
            await reader.read()

        connection = await self.connected(owner)
        received = await asyncio.wait_for(connection.event(), WAIT)
        self.assertEqual(received["seq"], 1)
        self.assertEqual(len(line(received)) - 1, MAX_LINE)

    async def test_a_longer_line_ends_the_connection(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            writer.write(padded({"event": "posted"}, MAX_LINE + 1))
            await reader.read()

        connection = await self.connected(owner)
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(connection.event(), WAIT)

    async def test_an_owner_that_goes_away_ends_requests_and_events(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            await reader.readline()
            writer.write(line({"event": "posted", "seq": 1}))

        connection = await self.connected(owner)
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(connection.call("device.wait_ready"), WAIT)
        self.assertEqual((await connection.event())["seq"], 1)
        for _ in range(2):
            with self.assertRaises(ConnectionError):
                await asyncio.wait_for(connection.event(), WAIT)
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(connection.call("device.wait_ready"), WAIT)

    async def test_only_a_request_after_the_end_is_known_unsent(self):
        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            await reader.readline()

        connection = await self.connected(owner)
        with self.assertRaises(ConnectionError) as written:
            await asyncio.wait_for(connection.call("device.wait_ready"), WAIT)
        self.assertNotIsInstance(written.exception, NotSent)
        with self.assertRaises(NotSent):
            await asyncio.wait_for(connection.call("device.wait_ready"), WAIT)

    async def test_a_request_that_was_made_before_the_close_still_leaves(self):
        got: list[bytes] = []
        ended = asyncio.Event()

        async def handler(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            got.append(await reader.read())
            ended.set()

        connection = await self.connected(handler)
        asking = asyncio.create_task(connection.call("sms.send"))
        await connection.close()
        with self.assertRaises(ConnectionError) as cut:
            await asking
        self.assertNotIsInstance(cut.exception, NotSent)
        async with asyncio.timeout(WAIT):
            await ended.wait()
        self.assertEqual(json.loads(got[0])["op"], "sms.send")

    async def test_a_close_that_is_cancelled_still_ends_the_connection(self):
        ended = asyncio.Event()

        async def handler(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            await reader.read()
            ended.set()

        connection = await self.connected(handler)
        closing = asyncio.create_task(connection.close())
        await asyncio.sleep(0)
        closing.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await closing
        async with asyncio.timeout(WAIT):
            await ended.wait()


if __name__ == "__main__":
    unittest.main()


class Media(Owner):
    DATA = bytes(range(250)) * 4

    def entry(self, data: bytes) -> dict[str, Any]:
        return {
            "state": "ready",
            "id": "m1",
            "uri": "content://com.example.messenger.files/pictures/7",
            "mime": "image/jpeg",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    async def serving(self, data: bytes, piece: int) -> tuple[Connection, list[Any]]:
        asked: list[Any] = []

        async def owner(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            while received := await reader.readline():
                request = json.loads(received)
                asked.append((request["op"], request["args"]))
                offset = request["args"]["offset"]
                cut = data[offset : offset + piece]
                result = {
                    "data": base64.b64encode(cut).decode(),
                    "last": offset + len(cut) == len(data),
                }
                writer.write(line({"id": request["id"], "ok": True, "result": result}))

        return await self.connected(owner), asked

    async def test_it_reads_every_piece_from_where_the_last_one_ended(self):
        connection, asked = await self.serving(self.DATA, 400)
        self.assertEqual(
            await connection.media("s1", 12, self.entry(self.DATA)), self.DATA
        )
        at = {"session": "s1", "seq": 12, "media": "m1"}
        self.assertEqual(
            asked,
            [("notifications.media", at | {"offset": n}) for n in (0, 400, 800)],
        )

    async def test_bytes_that_do_not_match_the_entry_are_an_error(self):
        for wrong in (self.DATA[:-1], self.DATA[:-1] + b"\x00"):
            connection, _ = await self.serving(wrong, 400)
            with self.subTest(size=len(wrong)), self.assertRaises(Mismatch):
                await connection.media("s1", 12, self.entry(self.DATA))
