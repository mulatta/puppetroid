import asyncio
import json
import unittest
from collections.abc import AsyncIterator, Callable
from functools import partial
from typing import Any
from unittest import mock

from aiohttp import WSMessage, WSMsgType

from puppetroid import audio
from puppetroid.adapter.call_service import talk
from puppetroid.adapter.call_service.call import Call, Hold, Name, view
from puppetroid.adapter.call_service.desk import Gone as Fate
from puppetroid.adapter.call_service.desk import Held, Live, Seat
from puppetroid.adapter.call_service.talk import (
    OVER,
    RELEASED,
    REPLACED,
    TAKEN,
    Close,
    Talk,
)
from puppetroid.adapter.frames import (
    MAX_SAMPLES,
    SAMPLE,
    Audio,
    Carried,
    Frame,
    Mark,
    Start,
)

HOLD = Hold("a-hold", Name("first", "a-key"), "answer")
RATE = 16000
ENDS: tuple[tuple[Fate, Close], ...] = (
    ("taken", TAKEN),
    ("released", RELEASED),
    ("ended", OVER),
)


class Line:
    def __init__(self, *frames: Frame) -> None:
        self.frames = list(frames)
        self.did: list[Any] = []
        self.when_played = lambda: None
        self.reads = 0
        self.finished = asyncio.Event()
        self.aborted = False
        self.closed = False

    async def read(self) -> Frame | None:
        self.reads += 1
        if not self.frames and not self.aborted:
            await self.finished.wait()
        return None if self.aborted or not self.frames else self.frames.pop(0)

    async def play(self, samples: bytes) -> None:
        self.did.append(len(samples))
        self.when_played()

    async def mark(self, name: str) -> None:
        self.did.append(name)

    async def clear(self) -> None:
        self.did.append("clear")

    def finish(self) -> None:
        self.finished.set()

    def abort(self) -> None:
        self.aborted = True
        self.finished.set()

    async def close(self) -> None:
        self.closed = True


class Socket:
    def __init__(self, *messages: Any) -> None:
        self.messages = messages
        self.sent: list[Any] = []
        self.when_sent: Callable[[], None] = lambda: None

    async def __aiter__(self) -> AsyncIterator[WSMessage]:
        for each in self.messages:
            if callable(each):
                each()
            elif isinstance(each, bytes):
                yield WSMessage(WSMsgType.BINARY, each, None)
            else:
                yield WSMessage(WSMsgType.TEXT, json.dumps(each), None)
        await asyncio.Event().wait()

    async def send_json(self, message: dict[str, Any]) -> None:
        self.sent.append(message["type"])

    async def send_bytes(self, samples: bytes) -> None:
        self.sent.append(samples)
        self.when_sent()


class Talked(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        call = Call("c7", 1, 1, None, "active", served=True, hold=HOLD)
        self.held = Held(HOLD, 0.0)
        self.live = Live(call, self.held)
        self.seat = Seat(self.held)
        self.desk = mock.Mock()
        self.desk.seconds_left.return_value = 60
        self.desk.record.return_value = None
        self.desk.hears = asyncio.create_task

    def talk(self, line: Line, socket: Socket) -> Talk:
        self.seat.audio = line
        return Talk(self.desk, self.live, self.seat, line, socket, rate=RATE)

    def loses_the_owner(self) -> None:
        self.seat.lose()
        if self.held.gone is None:
            self.held.ends("ended")


class Gone(Talked):
    def lost(self) -> None:
        self.held.ends("taken")

    def ends(self, line: Line, gone: Fate) -> None:
        self.held.ends(gone)
        if gone == "ended":
            line.finish()

    async def talked(self, line: Line, socket: Socket) -> Close | None:
        async with asyncio.timeout(1):
            return await self.talk(line, socket).run(view(self.live.call, "first"))

    async def test_no_audio_and_no_mark_reaches_the_client_after_its_hold(self):
        line = Line(Start(RATE), Audio(b"\1\0"), Audio(b"\2\0"), Mark("m"))
        socket = Socket()
        socket.when_sent = self.lost
        self.assertEqual(await self.talked(line, socket), TAKEN)
        self.assertEqual(socket.sent, ["held", "start", b"\1\0"])
        self.assertEqual(self.held.samples_in, 1)

    async def test_no_message_of_the_client_reaches_the_phone_after_its_hold(self):
        for gone, close in ENDS:
            with self.subTest(gone=gone):
                self.setUp()
                line = Line()
                ends = partial(self.ends, line, gone)
                later = (b"\2\0", {"type": "mark", "name": "m"}, {"type": "clear"})
                socket = Socket(b"\1\0", ends, *later, {"type": "end"})
                self.assertEqual(await self.talked(line, socket), close)
                self.assertEqual(line.did, [2])
                self.assertEqual(self.held.samples_out, 1)
                self.desk.hang_up.assert_not_called()

    async def test_what_came_before_the_end_of_the_call_still_reaches_the_client(self):
        line = Line(Start(RATE), Audio(b"\1\0"), Audio(b"\2\0"), Mark("m"))
        socket = Socket()
        socket.when_sent = partial(self.ends, line, "ended")
        self.assertEqual(await self.talked(line, socket), OVER)
        self.assertEqual(
            socket.sent, ["held", "start", b"\1\0", b"\2\0", "mark", "ended"]
        )

    async def test_a_start_that_comes_after_the_end_of_the_call_reaches_the_client(
        self,
    ):
        line, socket = Line(Start(RATE), Audio(b"\1\0")), Socket()
        self.ends(line, "ended")
        self.assertEqual(await self.talked(line, socket), OVER)
        self.assertEqual(socket.sent, ["held", "start", b"\1\0", "ended"])

    async def test_no_start_reaches_a_client_whose_hold_ended_in_another_way(self):
        for gone, close in ENDS:
            if gone == "ended":
                continue
            with self.subTest(gone=gone):
                self.setUp()
                line, socket = Line(Start(RATE), Audio(b"\1\0")), Socket()
                self.ends(line, gone)
                self.assertEqual(await self.talked(line, socket), close)
                self.assertEqual(socket.sent[:1], ["held"])
                self.assertEqual(socket.sent[1:], ["ended"] if close is OVER else [])

    async def test_what_waited_for_the_client_is_dropped_once_the_owner_is_lost(self):
        for ended in (False, True):
            with self.subTest(ended=ended):
                self.setUp()
                line = Line(Start(RATE), Audio(b"\1\0"), Audio(b"\2\0"), Mark("m"))
                socket = Socket()
                if ended:
                    self.held.ends("ended")
                socket.when_sent = self.loses_the_owner
                self.assertEqual(await self.talked(line, socket), OVER)
                self.assertEqual(socket.sent, ["held", "start", b"\1\0", "ended"])

    async def test_a_long_message_stops_where_the_hold_ended(self):
        line = Line()
        line.when_played = self.lost
        socket = Socket(b"\1\0" * MAX_SAMPLES)
        self.assertEqual(await self.talked(line, socket), TAKEN)
        self.assertEqual(line.did, [MAX_SAMPLES])
        self.assertEqual(self.held.samples_out, MAX_SAMPLES // 2)

    async def test_the_close_code_says_what_became_of_the_hold(self):
        self.seat.shut.set()
        self.assertEqual(await self.talked(Line(), Socket()), REPLACED)
        for gone, close in ENDS:
            line = Line()
            self.ends(line, gone)
            self.assertEqual(await self.talked(line, Socket()), close)

    async def test_an_end_names_the_hold_of_its_websocket(self):
        socket = Socket({"type": "end"}, self.lost, {"type": "end"})
        await self.talked(Line(), socket)
        self.desk.hang_up.assert_called_once_with(self.live, self.held)


class Reading(Talked):
    def read(self, line: Line) -> asyncio.Task[None]:
        reader = self.talk(line, Socket())

        async def tells_each_start() -> None:
            while True:
                frame, _ = await reader.frames.get()
                if isinstance(frame, Start):
                    reader.starts += 1
                    reader.taken.set()

        telling = asyncio.create_task(tells_each_start())
        self.addCleanup(telling.cancel)
        return asyncio.create_task(reader._read())

    async def reads(self, *told: Frame) -> int:
        line = Line(*told)
        reading = self.read(line)
        for _ in range(len(told) + 10):
            await asyncio.sleep(0)
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)
        self.assertTrue(line.closed)
        return line.reads

    async def test_the_service_reads_no_audio_that_would_pass_its_bound(self):
        rate = 8000
        bound = talk.SLOW_S * rate * SAMPLE
        near, longest = Audio(bytes(bound - 2)), Audio(bytes(MAX_SAMPLES))
        self.assertGreater(MAX_SAMPLES, bound)
        self.assertEqual(await self.reads(Start(rate), near, longest, near), 3)
        little = Audio(bytes(2))
        self.assertEqual(await self.reads(Start(rate), near, little, near), 4)

    async def test_a_frame_that_is_longer_than_the_bound_passes_alone(self):
        longest, little = Audio(bytes(MAX_SAMPLES)), Audio(bytes(2))
        self.assertEqual(await self.reads(Start(8000), longest, little), 3)

    async def test_the_service_reads_no_more_marks_than_the_owner_holds(self):
        marks = [Mark(str(at)) for at in range(audio.MAX_MARKS + 3)]
        self.assertEqual(await self.reads(Start(RATE), *marks), 1 + audio.MAX_MARKS + 1)

    def carries(self, line: Line) -> asyncio.Task[None]:
        carrier = self.talk(line, Socket())
        reading = asyncio.create_task(carrier._read())
        shown = view(self.live.call, "first")
        hearing = asyncio.create_task(carrier._hear(shown, reading))
        self.addCleanup(hearing.cancel)
        return reading

    async def carried(self, *told: Frame) -> None:
        reading = self.carries(Line(*told))
        for _ in range(len(told) + 10):
            await asyncio.sleep(0)
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)

    async def test_the_audio_of_a_hold_is_recorded(self):
        await self.carried(Start(RATE), Audio(bytes(320)))
        self.desk.record.assert_called_once_with(self.live, self.held, RATE)

    async def test_a_start_that_comes_after_the_end_of_the_call_is_recorded(self):
        self.held.ends("ended")
        await self.carried(Start(RATE), Audio(bytes(320)))
        self.desk.record.assert_called_once_with(self.live, self.held, RATE)

    async def test_a_start_that_comes_after_another_end_of_the_hold_is_not_recorded(
        self,
    ):
        for gone, _ in ENDS:
            if gone == "ended":
                continue
            with self.subTest(gone=gone):
                self.setUp()
                self.held.ends(gone)
                await self.carried(Start(RATE), Audio(bytes(320)))
                self.desk.record.assert_not_called()

    async def test_a_count_that_was_read_before_the_owner_was_lost_is_no_count(self):
        for lost, told in ((False, 160), (True, None)):
            with self.subTest(lost=lost):
                self.setUp()
                tape = self.desk.record.return_value = mock.Mock()
                line = Line(Start(RATE), Audio(bytes(320)), Carried(160))
                reading = self.carries(line)
                while line.frames:
                    await asyncio.sleep(0)
                if lost:
                    self.seat.lose()
                else:
                    line.finish()
                await reading
                self.desk.recorded.assert_called_once_with(tape, told)

    async def test_a_start_is_recorded_once_the_client_was_told_it(self):
        line = Line(Start(RATE), Audio(bytes(320)))
        reader = self.talk(line, Socket())
        reading = asyncio.create_task(reader._read())
        for _ in range(10):
            await asyncio.sleep(0)
        self.desk.record.assert_not_called()
        self.assertEqual(line.reads, 1)
        hearing = asyncio.create_task(
            reader._hear(view(self.live.call, "first"), reading)
        )
        for _ in range(10):
            await asyncio.sleep(0)
        self.desk.record.assert_called_once_with(self.live, self.held, RATE)
        self.assertEqual(line.reads, 3)
        line.finish()
        await asyncio.gather(reading, hearing)

    async def test_a_start_that_comes_after_the_websocket_left_is_not_recorded(self):
        line = Line()
        reader = self.talk(line, Socket())
        reader._leave(asyncio.create_task(asyncio.sleep(0)))
        line.frames = [Start(RATE), Audio(bytes(320))]
        await reader._read()
        self.desk.record.assert_not_called()
        self.assertTrue(line.closed)


del Talked

if __name__ == "__main__":
    unittest.main()
