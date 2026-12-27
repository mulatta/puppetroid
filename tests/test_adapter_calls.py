import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from test_adapter_sms import WAIT, Library

from puppetroid.adapter import Refused, connect, frames
from puppetroid.adapter.calls import (
    Active,
    CallAudio,
    Ended,
    Executed,
    Failed,
    Ringing,
    Unknown,
    answer,
    audio,
    end,
    events,
)
from puppetroid.adapter.frames import (
    MAX_SAMPLES,
    Audio,
    Carried,
    Clear,
    Frame,
    FrameError,
    Given,
    Mark,
    Start,
)

NUMBER = "+15550100123"
UNREAD = "the owner left audio unread"
AT_ONCE = "a write fails before the first read"
BREAKS = (UNREAD, AT_ONCE, "a write fails after what arrived was taken in")


class Events(Library):
    async def test_it_subscribes_and_types_each_event(self):
        owner, connection = await self.connected(lambda request: {})
        following = events(connection)
        first = asyncio.ensure_future(anext(following))
        await asyncio.sleep(0.1)
        self.assertEqual(owner.requests, [{"op": "call.subscribe"}])
        owner.event(event="ringing", call="c7", number=NUMBER)
        owner.event(event="row", table="sms", id=8)
        owner.event(event="ringing", call="c8", number=None)
        owner.event(event="active", call="c7")
        owner.event(event="ended", call="c7", why="remote")
        got = [await asyncio.wait_for(first, WAIT)]
        got += [await asyncio.wait_for(anext(following), WAIT) for _ in range(3)]
        self.assertEqual(
            got,
            [
                Ringing("c7", NUMBER),
                Ringing("c8", None),
                Active("c7"),
                Ended("c7", "remote"),
            ],
        )

    async def test_an_end_of_an_unknown_kind_is_refused(self):
        owner, connection = await self.connected(lambda request: {})
        following = events(connection)
        first = asyncio.ensure_future(anext(following))
        await asyncio.sleep(0.1)
        owner.event(event="ended", call="c7", why="bored")
        with self.assertRaises(ValueError):
            await asyncio.wait_for(first, WAIT)

    async def test_a_refused_subscription_raises(self):
        _, connection = await self.connected(
            lambda request: {"error": "adapter 'texts' requires no calls"}
        )
        with self.assertRaises(Refused):
            await asyncio.wait_for(anext(events(connection)), WAIT)


class Ops(Library):
    async def test_each_outcome_is_typed(self):
        for result, outcome in (
            ({"outcome": "executed"}, Executed()),
            ({"outcome": "unknown"}, Unknown()),
            ({"outcome": "failed", "reason": "busy"}, Failed("busy")),
            ({"outcome": "failed", "reason": "unknown_call"}, Failed("unknown_call")),
            ({"outcome": "failed", "reason": "not_ringing"}, Failed("not_ringing")),
            ({"outcome": "failed", "reason": "not_connected"}, Failed("not_connected")),
            (
                {"outcome": "failed", "reason": "rejected", "detail": "not ringing"},
                Failed("rejected", "not ringing"),
            ),
        ):
            for op, run in (("call.answer", answer), ("call.end", end)):
                with self.subTest(op=op, result=result):
                    owner, connection = await self.connected(
                        lambda request, result=result: result
                    )
                    self.assertEqual(await run(connection, "c7"), outcome)
                    self.assertEqual(owner.requests, [{"op": op, "call": "c7"}])

    async def test_an_unknown_reason_is_refused(self):
        _, connection = await self.connected(
            lambda request: {"outcome": "failed", "reason": "asleep"}
        )
        with self.assertRaises(ValueError):
            await answer(connection, "c7")


class Sound(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.answers: dict[str, Any] = {"result": {"outcome": "executed"}}
        self.after = b""
        self.requests: list[tuple[int, str]] = []
        self.got: asyncio.Queue[Frame | None] = asyncio.Queue()
        self.writers: list[asyncio.StreamWriter] = []
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "owner.sock"
        server = await asyncio.start_unix_server(self.serve, path)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.connection = await connect("agent", path)
        self.addAsyncCleanup(self.connection.close)

    async def serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.writers.append(writer)
        own = len(self.writers)
        while line := await reader.readline():
            request = json.loads(line)
            self.requests.append((own, request["op"]))
            response = {"id": request["id"], "ok": True}
            if request["op"] == "hello":
                response |= {"result": {"device": "phone", "protocol": 2}}
                writer.write(json.dumps(response).encode() + b"\n")
                continue
            response |= self.answers
            writer.write(json.dumps(response).encode() + b"\n" + self.after)
            if response.get("result") != {"outcome": "executed"}:
                continue
            while (frame := await frames.read(reader)) is not None:
                self.got.put_nowait(frame)
            break
        self.got.put_nowait(None)
        writer.close()

    async def opened(self) -> CallAudio:
        got = await asyncio.wait_for(audio(self.connection, "c7"), WAIT)
        assert isinstance(got, CallAudio), got
        self.addAsyncCleanup(got.close)
        return got

    async def taken(self, count: int) -> list[Frame | None]:
        return [await asyncio.wait_for(self.got.get(), WAIT) for _ in range(count)]

    async def test_it_opens_a_connection_of_its_own(self):
        await self.opened()
        self.assertEqual(self.requests, [(1, "hello"), (2, "hello"), (2, "call.audio")])

    async def test_frames_that_come_with_the_answer_are_not_lost(self):
        told = [Start(8000), Given(b"\n\n"), Audio(b"\n\n{}\n\n"), Mark("a\n")]
        self.after = b"".join(frames.encode(frame) for frame in told)
        opened = await self.opened()
        got = [await asyncio.wait_for(opened.read(), WAIT) for _ in told]
        self.assertEqual(got, told)

    async def test_what_it_sends_arrives_as_frames(self):
        opened = await self.opened()
        long = bytes(range(256)) * 300
        await opened.play(long)
        await opened.mark("end")
        await opened.clear()
        self.assertEqual(
            await self.taken(4),
            [
                Audio(long[:MAX_SAMPLES]),
                Audio(long[MAX_SAMPLES:]),
                Mark("end"),
                Clear(),
            ],
        )

    async def test_a_connection_that_the_owner_closed_reads_as_none(self):
        opened = await self.opened()
        self.writers[1].close()
        self.assertIsNone(await asyncio.wait_for(opened.read(), WAIT))

    async def broken(self, how: str, tail: bytes) -> CallAudio:
        opened = await self.opened()
        owner = self.writers[-1].transport
        assert isinstance(owner, asyncio.Transport)
        far = owner.get_extra_info("socket")
        if how == UNREAD:
            owner.pause_reading()
            await opened.play(bytes(2))
        os.write(far.fileno(), tail)
        if how != AT_ONCE:
            await asyncio.sleep(0.05)
        if how == UNREAD:
            owner.abort()
            await asyncio.sleep(0.05)
        else:
            far.shutdown(socket.SHUT_RDWR)
        with self.assertRaises(ConnectionError):
            while True:
                await opened.play(bytes(2))
        return opened

    async def test_what_arrived_before_the_connection_broke_is_read(self):
        told = [Given(b"\1\2"), Audio(b"\3\4"), Carried(1)]
        tail = b"".join(frames.encode(frame) for frame in told)
        for how in BREAKS:
            with self.subTest(how=how):
                opened = await self.broken(how, tail)
                async with asyncio.timeout(WAIT):
                    got = [await opened.read() for _ in range(4)]
                self.assertEqual(got, [*told, None])

    async def test_a_frame_that_the_break_cut_off_is_no_end(self):
        tail = frames.encode(Carried(1)) + frames.encode(Audio(bytes(4)))[:4]
        for how in BREAKS:
            with self.subTest(how=how):
                opened = await self.broken(how, tail)
                async with asyncio.timeout(WAIT):
                    self.assertEqual(await opened.read(), Carried(1))
                    with self.assertRaises(FrameError):
                        await opened.read()

    async def test_an_aborted_connection_reads_nothing_more_and_ends_at_the_owner(self):
        whole = frames.encode(Start(8000)) + frames.encode(Audio(bytes(4)))
        for arrived in (whole, whole[:-2]):
            with self.subTest(arrived=len(arrived)):
                self.after = arrived
                opened = await self.opened()
                async with asyncio.timeout(WAIT):
                    self.assertEqual(await opened.read(), Start(8000))
                    reading = asyncio.ensure_future(opened.read())
                    opened.abort()
                    self.assertIsNone(await reading)
                    self.assertIsNone(await opened.read())
                with self.assertRaises(ConnectionError):
                    await opened.play(bytes(2))
                self.assertEqual(await self.taken(1), [None])

    async def test_a_failure_is_typed_and_leaves_no_connection(self):
        for reason in ("unknown_call", "not_holder", "busy", "no_audio_link"):
            with self.subTest(reason=reason):
                self.answers = {"result": {"outcome": "failed", "reason": reason}}
                self.assertEqual(await audio(self.connection, "c7"), Failed(reason))
                self.assertEqual(await self.taken(1), [None])

    async def test_a_refusal_raises_and_leaves_no_connection(self):
        self.answers = {"ok": False, "error": "adapter 'agent' holds no claim calls"}
        with self.assertRaises(Refused):
            await audio(self.connection, "c7")
        self.assertEqual(await self.taken(1), [None])

    async def test_an_end_by_the_audio_link_is_typed(self):
        following = events(self.connection)
        self.answers = {"result": {}}
        first = asyncio.ensure_future(anext(following))
        while (1, "call.subscribe") not in self.requests:
            await asyncio.sleep(0.005)
        told = {"event": "ended", "call": "c7", "why": "audio_link"}
        self.writers[0].write(json.dumps(told).encode() + b"\n")
        self.assertEqual(await asyncio.wait_for(first, WAIT), Ended("c7", "audio_link"))


class Layers(unittest.TestCase):
    def test_it_imports_nothing_of_a_chat(self):
        environment = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
        loaded = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, puppetroid.adapter.calls; print(*sys.modules)",
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertIn("puppetroid.adapter.calls", loaded)
        self.assertEqual(
            [name for name in loaded if name.startswith("puppetroid.adapter.chat")],
            [],
        )


if __name__ == "__main__":
    unittest.main()
