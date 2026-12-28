import asyncio
import json
import unittest
from collections.abc import AsyncIterator, Callable
from functools import partial
from typing import Any
from unittest import mock

from aiohttp import WSMessage, WSMsgType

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
from puppetroid.adapter.frames import MAX_SAMPLES, Audio, Frame, Mark, Start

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
        self.finished = asyncio.Event()

    async def read(self) -> Frame | None:
        if not self.frames:
            await self.finished.wait()
            return None
        return self.frames.pop(0)

    async def play(self, samples: bytes) -> None:
        self.did.append(len(samples))
        self.when_played()

    async def mark(self, name: str) -> None:
        self.did.append(name)

    async def clear(self) -> None:
        self.did.append("clear")

    def finish(self) -> None:
        self.finished.set()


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


class Gone(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        call = Call("c7", 1, 1, None, "active", served=True, hold=HOLD)
        self.held = Held(HOLD, 0.0)
        self.live = Live(call, self.held)
        self.seat = Seat(self.held)
        self.desk = mock.Mock()
        self.desk.seconds_left.return_value = 60

    def lost(self) -> None:
        self.held.ends("taken")

    def loses_the_owner(self) -> None:
        self.seat.lose()
        if self.held.gone is None:
            self.held.ends("ended")

    def ends(self, line: Line, gone: Fate) -> None:
        self.held.ends(gone)
        if gone == "ended":
            line.finish()

    async def talked(self, line: Line, socket: Socket) -> Close | None:
        talk = Talk(self.desk, self.live, self.seat, line, socket, rate=RATE)
        async with asyncio.timeout(1):
            return await talk.run(view(self.live.call, "first"))

    async def test_no_audio_and_no_mark_reaches_the_client_after_its_hold(self):
        line = Line(Start(RATE), Audio(b"\1\0"), Audio(b"\2\0"), Mark("m"))
        socket = Socket()
        read = line.read

        async def lost_before_the_second() -> Frame | None:
            frame = await read()
            if frame == Audio(b"\2\0"):
                self.lost()
            return frame

        line.read = lost_before_the_second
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


if __name__ == "__main__":
    unittest.main()
