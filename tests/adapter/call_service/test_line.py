import asyncio
import contextlib
import itertools
import json
import unittest
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import WSMsgType, web
from audio_helper.clock import Clock

from puppetroid.call_client.line import (
    Audio,
    Call,
    Elsewhere,
    Ended,
    Failed,
    Line,
    Lost,
    NotHeld,
    Outcome,
    Placed,
    Refusal,
    Refused,
    Unknown,
)

TOKEN = "token-of-first"
NUMBER = "+821000000001"
RATE = 8000
SOUND = b"\x01\x00" * 80

type Answer = Callable[[web.Request], Awaitable[web.StreamResponse]]


def told(state: str, held_by: str | None = None, **more: object) -> dict[str, Any]:
    call = {"id": "c7", "number": NUMBER, "state": state, "held_by": held_by}
    return call | {"caller": "listed", "why": None} | more


def dialed(state: str, **more: object) -> Answer:
    dial = {"id": "d1", "number": NUMBER, "state": state, "call": None, "reason": None}

    async def answer(_: web.Request) -> web.Response:
        return web.json_response(dial | more)

    return answer


def error(status: int, name: str) -> Answer:
    async def answer(_: web.Request) -> web.Response:
        return web.json_response({"error": name}, status=status)

    return answer


async def no_reply(request: web.Request) -> web.Response:
    assert request.transport is not None
    request.transport.abort()
    return web.Response()


async def never(_: web.Request) -> web.Response:
    await asyncio.Event().wait()
    raise AssertionError


class Service:
    def __init__(self) -> None:
        self.call: dict[str, Any] | None = None
        self.streams: list[web.StreamResponse] = []
        self.silent = False
        self.answers: list[Answer] = []
        self.reads: list[Answer] = []
        self.handshakes: list[Answer] = []
        self.ends: list[Answer] = []
        self.dials: list[Answer] = []
        self.sent: list[object] = []
        self.asked: list[tuple[float, str]] = []
        self.got: list[object] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.token = TOKEN
        self.marks_return = True
        self.hangs_up = True
        self.changed = asyncio.Condition()

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/v1/events", self.events)
        app.router.add_get("/v1/calls/c7", self.read)
        app.router.add_post("/v1/calls/c7/answer", self.answer)
        app.router.add_post("/v1/calls/c7/end", self.end)
        app.router.add_get("/v1/calls/c7/audio", self.audio)
        app.router.add_post("/v1/dials", self.dial)
        return app

    async def note(self, what: str) -> None:
        async with self.changed:
            self.asked.append((asyncio.get_running_loop().time(), what))
            self.changed.notify_all()

    def times(self, what: str) -> list[float]:
        return [at for at, name in self.asked if name == what]

    async def events(self, request: web.Request) -> web.StreamResponse:
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return web.json_response({"error": "unauthorized"}, status=401)
        stream = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await stream.prepare(request)
        if self.call is not None and self.call["state"] != "ended":
            await stream.write(b": hello\n\nevent: news\ndata: {}\n\n")
            await self.write(stream, self.call | {"colour": "red"})
        self.streams.append(stream)
        await self.note("events")
        await asyncio.Event().wait()
        return stream

    async def write(self, stream: web.StreamResponse, call: dict[str, Any]) -> None:
        await stream.write(b"event: call\ndata: " + json.dumps(call).encode() + b"\n\n")

    async def tell(self, state: str, held_by: str | None = None, **more: Any) -> None:
        self.call = told(state, held_by, **more)
        if not self.silent:
            for stream in self.streams:
                with contextlib.suppress(ConnectionError):
                    await self.write(stream, self.call)

    def break_the_streams(self) -> None:
        for stream in self.streams:
            transport = stream._req.transport if stream._req else None
            if transport is not None:
                transport.abort()
        self.streams.clear()

    async def read(self, request: web.Request) -> web.StreamResponse:
        await self.note("read")
        if self.reads:
            return await self.reads.pop(0)(request)
        if self.call is None:
            return web.json_response({"error": "not_found"}, status=404)
        return web.json_response(self.call)

    async def answer(self, request: web.Request) -> web.StreamResponse:
        await self.note("answer")
        if self.answers:
            return await self.answers.pop(0)(request)
        await self.tell("active", "you")
        return web.json_response(self.call)

    async def end(self, request: web.Request) -> web.StreamResponse:
        await self.note("end")
        if self.ends:
            return await self.ends.pop(0)(request)
        held_by = self.call["held_by"] if self.call else None
        await self.tell("ended", held_by, why="client")
        return web.json_response(self.call)

    async def dial(self, request: web.Request) -> web.StreamResponse:
        self.sent.append(await request.json())
        await self.note("dial")
        if self.dials:
            return await self.dials.pop(0)(request)
        await self.tell("dialing", "you")
        return await dialed("placed", call="c7")(request)

    async def audio(self, request: web.Request) -> web.StreamResponse:
        await self.note("audio")
        take = request.query.get("take") == "true"
        if take:
            await self.note("take")
        if self.handshakes:
            return await self.handshakes.pop(0)(request)
        if take:
            await self.tell("active", "you")
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        with contextlib.suppress(ConnectionError):
            await ws.send_json({"type": "warming", "since": 1})
            await ws.send_json({"type": "start", "rate": RATE, "seconds_left": 178})
        await self.note("start")
        async for message in ws:
            if message.type is WSMsgType.BINARY:
                self.got.append(message.data)
                continue
            said = json.loads(message.data)
            self.got.append(said)
            if said["type"] == "mark" and self.marks_return:
                await ws.send_json(said)
            if said["type"] == "end" and self.hangs_up:
                await self.tell("ended", "you", why="client")
                await ws.send_json({"type": "ended", "why": "client"})
                await ws.close(message=b"ended")
        return ws


class Scripted(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def asyncSetUp(self) -> None:
        self.service = Service()
        self.runner = web.AppRunner(self.service.app(), shutdown_timeout=0.01)
        await self.runner.setup()
        self.addAsyncCleanup(self.runner.cleanup)
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{self.runner.addresses[0][1]}"

    async def line(self) -> Line:
        return await self.enterAsyncContext(Line(self.url, TOKEN))

    async def ringing(self, **more: Any) -> Call:
        self.service.call = told("ringing", **more)
        self.line_ = await self.line()
        return await self.next()

    async def next(self) -> Call:
        async with asyncio.timeout(5):
            return await anext(aiter(self.line_))

    async def answered(self) -> Call:
        call = await self.ringing()
        await self.enterAsyncContext(call.answer())
        return call

    async def dial(self) -> Outcome:
        if not hasattr(self, "line_"):
            self.line_ = await self.line()
        return await asyncio.wait_for(self.line_.dial("010-0000-0001", "k1"), 300)

    async def placed(self) -> Placed:
        placed = await self.dial()
        assert isinstance(placed, Placed), placed
        return placed

    async def until(self, what: str, times: int = 1, within: float = 10) -> None:
        service = self.service
        async with asyncio.timeout(within), service.changed:
            await service.changed.wait_for(lambda: len(service.times(what)) >= times)

    def now(self) -> float:
        return asyncio.get_running_loop().time()


class Answering(Scripted):
    async def lose(self, request: web.Request) -> web.Response:
        self.service.silent = True
        await self.service.tell("active", "you")
        return await no_reply(request)

    async def test_a_read_opens_the_audio_when_reply_and_event_are_lost(self):
        self.service.answers.append(self.lose)
        call = await self.ringing()
        began = self.now()
        async with call.answer():
            audio = await anext(call.audio)
        self.assertEqual(audio.rate, RATE)
        self.assertLess(self.now() - began, 5)
        self.assertEqual(len(self.service.times("audio")), 1)
        self.assertEqual(len(self.service.times("answer")), 1)

    async def test_a_read_opens_the_audio_while_the_reply_hangs(self):
        async def hang(request: web.Request) -> web.StreamResponse:
            self.service.silent = True
            await self.service.tell("active", "you")
            return await never(request)

        self.service.answers.append(hang)
        call = await self.ringing()
        began = self.now()
        async with call.answer():
            await anext(call.audio)
        self.assertLess(self.now() - began, 5)

    async def test_an_event_opens_the_audio_before_a_slow_reply(self):
        async def slow(_: web.Request) -> web.Response:
            await self.service.tell("active", "you")
            await asyncio.sleep(7)
            return web.json_response(self.service.call)

        self.service.answers.append(slow)
        call = await self.ringing()
        began = self.now()
        async with call.answer():
            await anext(call.audio)
            self.assertLess(self.now() - began, 0.5)
            await asyncio.sleep(10)
            self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_request_that_never_arrived_is_sent_again(self):
        self.service.answers += [never, no_reply]
        call = await self.ringing()
        async with call.answer():
            first, second, third = self.service.times("answer")
        self.assertGreaterEqual(second - first, 1)
        self.assertGreaterEqual(third - second, 0.5)
        self.assertLess(third - first, 3)

    async def test_an_error_that_passes_is_waited_out(self):
        waits = {
            (409, "busy"): 2,
            (502, "rejected"): 0.5,
            (503, "no_audio_link"): 0.5,
            (503, "not_connected"): 1,
            (500, "invented"): 0.5,
        }
        self.service.answers += [error(*wrong) for wrong in waits]
        call = await self.ringing()
        async with call.answer():
            asked = self.service.times("answer")
        gaps = [b - a for a, b in itertools.pairwise(asked)]
        self.assertEqual(len(gaps), len(waits))
        for gap, (wrong, wait) in zip(gaps, waits.items(), strict=True):
            with self.subTest(wrong):
                self.assertGreaterEqual(gap, wait)
                self.assertLess(gap, wait + 0.2)

    async def test_an_event_of_the_free_call_starts_the_wait_of_the_error_again(self):
        self.service.answers.append(error(409, "busy"))
        call = await self.ringing()
        answering = asyncio.create_task(self.enterAsyncContext(call.answer()))
        await self.until("answer")
        await asyncio.sleep(1.5)
        await self.service.tell("ringing")
        await asyncio.wait_for(answering, 5)
        first, second = self.service.times("answer")
        self.assertGreaterEqual(second - first, 3.5)
        self.assertLess(second - first, 3.7)

    async def test_an_error_that_is_new_ends_the_try(self):
        self.service.answers.append(error(409, "invented"))
        call = await self.ringing()
        with self.assertRaises(NotHeld) as failed:
            await self.enterAsyncContext(call.answer())
        self.assertEqual(failed.exception.standing, Lost("invented"))
        await asyncio.sleep(5)
        self.assertEqual(len(self.service.times("answer")), 1)

    async def test_a_person_at_the_phone_was_faster(self):
        async def late(request: web.Request) -> web.StreamResponse:
            await self.service.tell("active")
            return await error(409, "not_ringing")(request)

        self.service.answers.append(late)
        call = await self.ringing()
        with self.assertRaises(NotHeld) as failed:
            await self.enterAsyncContext(call.answer())
        self.assertEqual(failed.exception.standing, Lost("not_held"))
        self.assertEqual(self.service.times("audio"), [])

    async def test_an_answer_the_phone_may_have_taken_holds_until_an_event(self):
        self.service.answers.append(error(504, "unknown"))
        call = await self.ringing()
        async with call.answer():
            first = await anext(call.audio)
            self.assertEqual(len(self.service.times("answer")), 1)
            await self.service.tell("ringing")
            await self.service.sockets[0].close(code=4003)
            self.assertFalse(await first.mark())
            await anext(call.audio)
            self.assertEqual(len(self.service.times("answer")), 2)

    async def test_a_call_that_another_client_could_not_take(self):
        self.service.answers.append(error(409, "held_by_another"))
        call = await self.ringing()
        self.service.silent = True
        await self.service.tell("ringing", "someone_new")
        answering = asyncio.create_task(self.enterAsyncContext(call.answer()))
        await asyncio.sleep(4.5)
        self.assertEqual(len(self.service.times("answer")), 1)
        self.assertGreaterEqual(len(self.service.times("read")), 3)
        await self.service.tell("ringing")
        await asyncio.wait_for(answering, 3)

    async def test_a_state_that_is_new_is_neither_answered_nor_over(self):
        call = await self.ringing()
        await self.service.tell("paused")
        await asyncio.sleep(0.1)
        answering = asyncio.create_task(self.enterAsyncContext(call.answer()))
        await asyncio.sleep(5)
        self.assertEqual(self.service.times("answer"), [])
        await self.service.tell("ringing")
        await asyncio.wait_for(answering, 3)

    async def test_a_call_that_ends_before_the_answer(self):
        for state, why, standing in (
            ("ended", "remote", Ended("remote")),
            ("ended", "invented", Ended("other")),
            ("withdrawn", None, Lost("withdrawn")),
        ):
            with self.subTest(state, why=why):
                call = await self.ringing()
                await self.service.tell(state, why=why)
                await asyncio.sleep(0.1)
                with self.assertRaises(NotHeld) as failed:
                    await self.enterAsyncContext(call.answer())
                self.assertEqual(failed.exception.standing, standing)
        self.assertEqual(self.service.times("answer"), [])


class Sounding(Scripted):
    async def sounding(self) -> tuple[Call, Audio]:
        call = await self.answered()
        return call, await asyncio.wait_for(anext(call.audio), 5)

    async def over(self, call: Call) -> None:
        async with asyncio.timeout(5):
            self.assertEqual([audio async for audio in call.audio], [])

    async def test_audio_goes_both_ways(self):
        _, audio = await self.sounding()
        self.assertEqual((audio.rate, audio.seconds_left), (RATE, 178))
        for sample in (b"\x01\x00", b"\x02\x00"):
            await self.service.sockets[0].send_bytes(sample)
        await self.service.sockets[0].send_json({"type": "invented"})
        await self.service.sockets[0].send_bytes(b"\x03\x00")
        heard = [await anext(audio) for _ in range(3)]
        self.assertEqual(b"".join(heard), b"\x01\x00\x02\x00\x03\x00")
        self.assertTrue(await audio.send(SOUND))
        self.assertTrue(await audio.clear())
        self.assertTrue(await audio.mark())
        self.assertEqual(self.service.got[:2], [SOUND, {"type": "clear"}])

    async def test_long_audio_goes_in_messages_that_the_service_takes(self):
        _, audio = await self.sounding()
        said = SOUND * 10000
        self.assertTrue(await audio.send(said))
        self.assertTrue(await audio.mark())
        pieces = [got for got in self.service.got if isinstance(got, bytes)]
        self.assertEqual(b"".join(pieces), said)
        self.assertLess(max(map(len, pieces)), 1048576)
        self.assertEqual({len(piece) % 2 for piece in pieces}, {0})

    async def test_half_a_sample_is_refused_here(self):
        _, audio = await self.sounding()
        with self.assertRaises(ValueError):
            await audio.send(b"\x01")
        self.assertTrue(await audio.mark())

    async def test_a_mark_waits_until_it_comes_back(self):
        self.service.marks_return = False
        _, audio = await self.sounding()
        marks = [asyncio.create_task(audio.mark()) for _ in range(2)]
        await asyncio.sleep(3)
        self.assertEqual([mark.done() for mark in marks], [False, False])
        await self.service.sockets[0].send_json(self.service.got[0])
        self.assertTrue(await asyncio.wait_for(marks[0], 1))
        self.assertFalse(marks[1].done())
        await self.service.sockets[0].close(code=4003)
        self.assertFalse(await asyncio.wait_for(marks[1], 1))
        self.assertFalse(await audio.send(SOUND))
        self.assertFalse(await audio.clear())
        self.assertFalse(await audio.mark())

    async def test_a_close_that_leaves_the_call_opens_the_audio_again(self):
        for code in (1000, 1011, 4002, 4003, 4777):
            with self.subTest(code):
                self.service.__init__()
                call, audio = await self.sounding()
                closed = self.now()
                await self.service.sockets[0].close(code=code)
                self.assertEqual([samples async for samples in audio], [])
                again = await asyncio.wait_for(anext(call.audio), 5)
                self.assertTrue(await again.mark())
                gap = self.service.times("audio")[1] - closed
                self.assertGreaterEqual(gap, 0.5)
                self.assertLess(gap, 1)

    async def test_a_close_code_that_is_new_when_another_holds_the_call(self):
        call, _ = await self.sounding()
        self.service.silent = True
        await self.service.tell("active", "another")
        await self.service.sockets[0].close(code=4777)
        await self.over(call)
        self.assertEqual(call.standing, Lost("taken"))
        await call.end()
        await asyncio.sleep(5)
        self.assertEqual(len(self.service.times("audio")), 1)
        self.assertEqual(self.service.times("end"), [])

    async def test_a_newer_websocket_stops_this_one(self):
        for code, why in ((4001, "replaced"), (4005, "taken")):
            with self.subTest(code):
                self.service.__init__()
                call, _ = await self.sounding()
                await self.service.sockets[0].close(code=code)
                await self.over(call)
                self.assertEqual(call.standing, Lost(why))
                await self.service.tell("active", "you")
                await call.end()
                await asyncio.sleep(5)
                self.assertEqual(len(self.service.times("audio")), 1)
                self.assertEqual(self.service.times("end"), [])

    async def test_a_handshake_that_is_refused_for_good(self):
        for status in (401, 404, 426):
            with self.subTest(status):
                self.service.__init__()
                self.service.handshakes.append(error(status, "invented"))
                call = await self.answered()
                await self.over(call)
                self.assertIsInstance(call.standing, Lost)
                self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_handshake_is_tried_until_the_audio_is_there(self):
        wrong = [no_reply, error(503, "no_audio_link"), never]
        self.service.handshakes += [*wrong, *[error(409, "busy")] * 8]
        self.service.reads += [no_reply, error(500, "invented"), never]
        call = await self.answered()
        await asyncio.wait_for(anext(call.audio), 30)
        tries = self.service.times("audio")
        gaps = [b - a for a, b in itertools.pairwise(tries)]
        self.assertEqual(len(tries), 12)
        self.assertGreaterEqual(min(gaps[1:]), 0.5)
        self.assertGreaterEqual(min(gaps[-3:]), 1)
        self.assertLess(max(gaps[-3:]), 1.5)

    async def test_the_other_party_hangs_up(self):
        call, audio = await self.sounding()
        ws = self.service.sockets[0]
        await ws.send_bytes(SOUND)
        await ws.send_json({"type": "ended", "why": "remote"})
        await ws.close(message=b"ended")
        self.assertEqual([samples async for samples in audio], [SOUND])
        await self.over(call)
        self.assertEqual(call.standing, Ended("remote"))
        self.assertEqual(len(self.service.times("audio")), 1)


class Ending(Scripted):
    async def test_the_audio_carries_the_end(self):
        call = await self.answered()
        await anext(call.audio)
        await asyncio.wait_for(call.end(), 1)
        self.assertEqual(call.standing, Ended("client"))
        self.assertEqual(self.service.got, [{"type": "end"}])
        self.assertEqual(self.service.times("end"), [])

    async def test_an_end_that_does_nothing_is_sent_again(self):
        self.service.hangs_up = False
        call = await self.answered()
        await anext(call.audio)
        ending = asyncio.create_task(call.end())
        await asyncio.sleep(4)
        self.assertEqual(self.service.got, [{"type": "end"}] * 2)
        await self.service.tell("ended", "you", why="client")
        await asyncio.wait_for(ending, 1)

    async def test_a_call_without_a_websocket_ends_by_a_request(self):
        self.service.handshakes += [error(503, "no_audio_link")] * 9
        self.service.ends += [error(502, "rejected"), no_reply]
        call = await self.answered()
        await asyncio.wait_for(call.end(), 5)
        self.assertEqual(call.standing, Ended("client"))
        ends = self.service.times("end")
        gaps = [b - a for a, b in itertools.pairwise(ends)]
        self.assertEqual(len(ends), 3)
        self.assertGreaterEqual(min(gaps), 0.5)

    async def test_a_ringing_call_is_declined(self):
        call = await self.ringing()
        await asyncio.wait_for(call.end(), 1)
        self.assertEqual(call.standing, Ended("client"))
        self.assertEqual(self.service.times("answer"), [])

    async def test_a_call_that_someone_took_is_not_ended(self):
        for state, held_by in (
            ("active", None),
            ("ringing", "another"),
            ("ringing", "you"),
        ):
            with self.subTest(state, held_by=held_by):
                self.service.__init__()
                self.service.ends.append(error(409, "not_held"))
                call = await self.ringing()
                self.service.silent = True
                await self.service.tell(state, held_by)
                await asyncio.wait_for(call.end(), 5)
                self.assertIsInstance(call.standing, Lost)
                self.assertEqual(len(self.service.times("end")), 1)

    async def test_an_end_while_the_answer_is_on_its_way(self):
        self.service.answers.append(never)
        call = await self.ringing()
        answering = asyncio.create_task(self.enterAsyncContext(call.answer()))
        await self.until("answer")
        await asyncio.wait_for(call.end(), 1)
        with self.assertRaises(NotHeld):
            await answering
        self.assertEqual(call.standing, Ended("client"))

    async def test_a_program_that_leaves_closes_the_audio_and_ends_nothing(self):
        call = await self.ringing()
        with self.assertRaises(ZeroDivisionError):
            async with call.answer():
                await anext(call.audio)
                raise ZeroDivisionError
        await asyncio.sleep(5)
        self.assertTrue(self.service.sockets[0].closed)
        self.assertEqual(self.service.sockets[0].close_code, 1000)
        self.assertEqual(self.service.got, [])
        self.assertEqual(len(self.service.times("audio")), 1)
        self.assertEqual(self.service.times("end"), [])


class Taking(Scripted):
    async def elsewhere(self) -> Elsewhere:
        self.service.call = told("active", "another")
        self.line_ = await self.line()
        return await self.next_elsewhere()

    async def next_elsewhere(self) -> Elsewhere:
        async with asyncio.timeout(5):
            return await anext(self.line_.elsewhere())

    async def refused(self, elsewhere: Elsewhere) -> Ended | Lost:
        with self.assertRaises(NotHeld) as failed:
            await self.enterAsyncContext(elsewhere.take())
        await asyncio.sleep(6)
        standing = failed.exception.standing
        assert isinstance(standing, Ended | Lost)
        return standing

    async def test_a_call_that_another_client_holds_is_offered_apart(self):
        elsewhere = await self.elsewhere()
        self.assertEqual(
            (elsewhere.id, elsewhere.number, elsewhere.caller),
            ("c7", "+821000000001", "listed"),
        )
        with self.assertRaises(TimeoutError):
            await self.next()
        with self.assertRaises(TimeoutError):
            await self.next_elsewhere()
        self.assertEqual(self.service.times("audio"), [])

    async def test_a_refused_stream_ends_the_offers_to_take_too(self):
        self.service.token = "another"
        self.line_ = await self.line()
        with self.assertRaises(Refused) as refused:
            await self.next_elsewhere()
        self.assertEqual(refused.exception.status, 401)

    async def test_a_ringing_call_is_not_offered_as_one_to_take(self):
        self.service.call = told("ringing", "another")
        self.line_ = await self.line()
        with self.assertRaises(TimeoutError):
            await self.next_elsewhere()
        await self.service.tell("active", "another")
        await self.next_elsewhere()

    async def test_a_call_that_another_client_answered_can_be_taken(self):
        call = await self.ringing()
        await self.service.tell("active", "another")
        elsewhere = await self.next_elsewhere()
        self.assertEqual(call.standing, Lost("another"))
        async with elsewhere.take() as taken:
            await anext(taken.audio)

    async def test_the_take_goes_with_the_first_websocket_only(self):
        elsewhere = await self.elsewhere()
        async with elsewhere.take() as call:
            audio = await anext(call.audio)
            self.assertEqual(audio.rate, RATE)
            closed = self.now()
            await self.service.sockets[0].close(code=4003)
            await anext(call.audio)
            opened = self.service.times("audio")
            self.assertEqual(len(opened), 2)
            self.assertGreaterEqual(opened[1] - closed, 0.5)
            self.assertEqual(self.service.times("take"), opened[:1])
            await asyncio.wait_for(call.end(), 1)
        self.assertEqual(call.standing, Ended("client"))

    async def test_a_take_holds_the_call_when_no_event_says_so(self):
        elsewhere = await self.elsewhere()
        self.service.silent = True
        async with asyncio.timeout(1), elsewhere.take() as call:
            await anext(call.audio)

    async def test_a_take_before_the_answer_is_confirmed_waits_for_an_event(self):
        self.service.handshakes.append(error(409, "not_active"))
        elsewhere = await self.elsewhere()
        taking = asyncio.create_task(self.enterAsyncContext(elsewhere.take()))
        await asyncio.sleep(20)
        self.assertEqual(len(self.service.times("take")), 1)
        await self.service.tell("active", "another")
        await asyncio.wait_for(taking, 1)
        self.assertEqual(len(self.service.times("take")), 2)

    async def test_a_take_of_a_call_that_is_ending_waits_as_long_as_the_end_holds(self):
        self.service.handshakes.append(error(409, "ending"))
        elsewhere = await self.elsewhere()
        await self.enterAsyncContext(elsewhere.take())
        first, second = self.service.times("take")
        self.assertGreaterEqual(second - first, 5)
        self.assertLess(second - first, 5.2)

    async def test_a_take_of_a_call_that_ends_takes_nothing(self):
        self.service.handshakes.append(error(409, "ending"))
        elsewhere = await self.elsewhere()
        taking = asyncio.create_task(self.refused(elsewhere))
        await self.until("take")
        await self.service.tell("ended", "another", why="client")
        self.assertEqual(await taking, Ended("client"))
        self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_take_that_the_service_does_not_allow_stops(self):
        self.service.handshakes.append(error(409, "held_by_another"))
        elsewhere = await self.elsewhere()
        self.assertEqual(await self.refused(elsewhere), Lost("held_by_another"))
        self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_refused_take_that_took_the_call_opens_without_take(self):
        async def took(request: web.Request) -> web.StreamResponse:
            self.service.silent = True
            await self.service.tell("active", "you")
            return await error(503, "no_audio_link")(request)

        self.service.handshakes.append(took)
        elsewhere = await self.elsewhere()
        async with elsewhere.take() as call:
            await anext(call.audio)
        refused, opened = self.service.times("audio")
        self.assertGreaterEqual(opened - refused, 0.5)
        self.assertEqual(self.service.times("take"), [refused])

    async def test_a_take_without_a_reply_that_took_nothing_is_not_sent_again(self):
        for wrong in (never, error(503, "not_connected")):
            with self.subTest(wrong):
                self.service.__init__()
                self.service.handshakes.append(wrong)
                elsewhere = await self.elsewhere()
                self.assertEqual(await self.refused(elsewhere), Lost("another"))
                self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_call_that_is_no_longer_with_another_client_is_not_taken(self):
        for state, held_by, why, standing in (
            ("ended", "another", "remote", Ended("remote")),
            ("active", None, None, Lost("not_held")),
            ("active", "you", None, Lost("another")),
            ("ringing", None, None, Lost("not_held")),
        ):
            with self.subTest(state, held_by=held_by):
                self.service.__init__()
                elsewhere = await self.elsewhere()
                await self.service.tell(state, held_by, why=why)
                await asyncio.sleep(0.1)
                self.assertEqual(await self.refused(elsewhere), standing)
                self.assertEqual(self.service.times("audio"), [])

    async def test_a_taken_call_that_is_taken_back_is_offered_and_left_alone(self):
        elsewhere = await self.elsewhere()
        async with elsewhere.take() as call:
            await anext(call.audio)
            await self.service.tell("active", "another")
            await self.service.sockets[0].close(code=4005)
            async with asyncio.timeout(5):
                self.assertEqual([audio async for audio in call.audio], [])
            self.assertEqual(call.standing, Lost("taken"))
            again = await self.next_elsewhere()
            await asyncio.sleep(6)
            self.assertEqual(len(self.service.times("audio")), 1)
        async with again.take():
            self.assertEqual(len(self.service.times("take")), 2)


class Dialing(Scripted):
    async def test_a_dial_sends_the_number_and_the_key_and_names_its_call(self):
        placed = await self.placed()
        self.assertEqual(
            self.service.sent, [{"number": "010-0000-0001", "client_key": "k1"}]
        )
        self.assertEqual(
            (placed.id, placed.number, placed.caller), ("c7", NUMBER, "listed")
        )

    async def test_the_call_of_a_dial_is_held_without_an_answer(self):
        placed = await self.placed()
        self.assertEqual(self.service.times("audio"), [])
        async with placed.hold() as call:
            self.assertTrue(call.placed)
            self.assertEqual((await anext(call.audio)).rate, RATE)
            with self.assertRaises(NotHeld):
                await self.enterAsyncContext(placed.hold())
            await self.service.tell("active", "you")
            await asyncio.sleep(6)
            self.assertEqual(len(self.service.times("audio")), 1)
            await asyncio.wait_for(call.end(), 1)
        self.assertEqual(call.standing, Ended("client"))
        self.assertEqual(self.service.times("answer"), [])

    async def test_the_same_key_names_the_same_call(self):
        first = await self.placed()
        async with first.hold() as call:
            await anext(call.audio)
            again = await self.placed()
            with self.assertRaises(NotHeld):
                await self.enterAsyncContext(again.hold())
            await asyncio.sleep(1)
        self.assertEqual(len(self.service.times("audio")), 1)

    async def test_a_call_that_was_answered_is_not_one_that_was_placed(self):
        self.assertFalse((await self.answered()).placed)

    async def test_a_dial_without_a_reply_is_sent_again_with_the_same_key(self):
        async def broken(_: web.Request) -> web.Response:
            return web.Response(status=502, text="no json")

        wrong = {never: 60.5, no_reply: 0.5, error(500, "invented"): 0.5, broken: 0.5}
        self.service.dials += wrong
        await self.placed()
        self.assertEqual(
            self.service.sent, [{"number": "010-0000-0001", "client_key": "k1"}] * 5
        )
        gaps = [b - a for a, b in itertools.pairwise(self.service.times("dial"))]
        for gap, wait in zip(gaps, wrong.values(), strict=True):
            self.assertGreaterEqual(gap, wait)
            self.assertLess(gap, wait + 0.2)

    async def test_a_dial_that_failed_says_why(self):
        reasons = ("busy", "not_connected", "no_audio_link", "not_enabled", "rejected")
        said = {reason: reason for reason in reasons} | {"invented": "rejected"}
        for sent, reason in said.items():
            with self.subTest(sent):
                self.service.dials.append(dialed("failed", reason=sent))
                self.assertEqual(await self.dial(), Failed(reason))
        await asyncio.sleep(5)
        self.assertEqual(len(self.service.times("dial")), len(said))

    async def test_a_dial_that_is_unknown_is_not_sent_again(self):
        self.service.dials.append(dialed("unknown"))
        self.assertEqual(await self.dial(), Unknown())
        await asyncio.sleep(120)
        self.assertEqual(len(self.service.times("dial")), 1)
        self.assertEqual(self.service.times("audio"), [])

    async def test_each_error_of_the_route_comes_as_a_value(self):
        async def wordless(_: web.Request) -> web.Response:
            return web.Response(status=409, text="no json")

        errors = (
            (400, "invalid_request"),
            (401, "unauthorized"),
            (403, "dial_not_allowed"),
            (403, "number_not_allowed"),
            (404, "not_found"),
            (409, "idempotency_conflict"),
            (409, "busy"),
            (418, "invented"),
            (422, "invalid_number"),
            (429, "dial_limit"),
            (503, "not_connected"),
        )
        for status, name in errors:
            with self.subTest(name):
                self.service.dials.append(error(status, name))
                self.assertEqual(await self.dial(), Refusal(status, name))
        self.service.dials.append(wordless)
        self.assertEqual(await self.dial(), Refusal(409, None))
        await asyncio.sleep(5)
        self.assertEqual(len(self.service.times("dial")), len(errors) + 1)

    async def test_a_dial_in_a_state_that_is_new_is_read_until_it_is_over(self):
        self.service.dials += [dialed("sent"), dialed("invented", call="c7")]
        await self.placed()
        first, second, third = self.service.times("dial")
        self.assertGreaterEqual(min(second - first, third - second), 1)
        self.assertEqual(len(self.service.sent), 3)

    async def test_a_dial_whose_call_is_over_holds_nothing(self):
        over = {
            Ended("remote"): told("ended", "you", why="remote"),
            Lost("not_found"): None,
        }
        for standing, call in over.items():
            with self.subTest(standing):
                self.service.call = call
                self.service.dials.append(dialed("placed", call="c7"))
                placed = await self.placed()
                with self.assertRaises(NotHeld) as failed:
                    await self.enterAsyncContext(placed.hold())
                self.assertEqual(failed.exception.standing, standing)
        self.assertEqual(self.service.times("audio"), [])


class Found(Scripted):
    async def found(self) -> Placed:
        async with asyncio.timeout(5):
            return await anext(self.line_.placed())

    async def nothing_found(self) -> None:
        with self.assertRaises(TimeoutError):
            await self.found()

    async def started_again(self, held_by: str = "you") -> None:
        self.service.call = told("dialing", held_by)
        self.line_ = await self.line()

    async def test_a_call_that_the_client_placed_before_is_handed_over(self):
        await self.started_again()
        placed = await self.found()
        self.assertEqual(
            (placed.id, placed.number, placed.caller), ("c7", NUMBER, "listed")
        )
        await self.nothing_found()
        with self.assertRaises(TimeoutError):
            await self.next()
        self.assertEqual(self.service.times("audio"), [])
        await self.service.tell("active", "you")
        async with placed.hold() as call:
            self.assertTrue(call.placed)
            await anext(call.audio)
        self.assertEqual(self.service.times("answer"), [])

    async def test_a_call_that_the_client_holds_and_that_is_active_is_left_alone(self):
        self.service.call = told("active", "you")
        self.line_ = await self.line()
        await self.nothing_found()

    async def test_a_found_call_that_ended_before_it_was_taken_up_is_not_handed_over(
        self,
    ):
        await self.started_again()
        await self.until("events")
        await self.service.tell("ended", "you", why="remote")
        await self.nothing_found()

    async def test_a_refused_stream_ends_the_handing_over_too(self):
        self.service.token = "another"
        self.line_ = await self.line()
        with self.assertRaises(Refused) as refused:
            await self.found()
        self.assertEqual(refused.exception.status, 401)

    async def test_the_call_of_a_dial_is_not_handed_over_beside_it(self):
        async def event_first(request: web.Request) -> web.StreamResponse:
            await self.service.tell("dialing", "you")
            await asyncio.sleep(1)
            return await dialed("placed", call="c7")(request)

        async def reply_first(request: web.Request) -> web.StreamResponse:
            self.service.call = told("dialing", "you")
            return await dialed("placed", call="c7")(request)

        for order in (event_first, reply_first):
            with self.subTest(order):
                self.service.__init__()
                self.service.dials.append(order)
                self.line_ = await self.line()
                finding = asyncio.create_task(self.found())
                placed = await self.placed()
                await self.service.tell("dialing", "you")
                with self.assertRaises(TimeoutError):
                    await finding
                await self.enterAsyncContext(placed.hold())

    async def test_a_call_that_is_not_the_one_of_the_dial_waits_for_its_reply(self):
        async def busy(request: web.Request) -> web.StreamResponse:
            await self.service.tell("dialing", "you")
            await asyncio.sleep(3)
            return await error(409, "busy")(request)

        self.service.dials.append(busy)
        dialing = asyncio.create_task(self.dial())
        await self.until("dial")
        began = self.now()
        await self.found()
        self.assertGreaterEqual(self.now() - began, 3)
        self.assertEqual(await dialing, Refusal(409, "busy"))

    async def test_a_dial_that_the_program_gives_up_leaves_its_call_to_be_found(self):
        async def silent(request: web.Request) -> web.StreamResponse:
            await self.service.tell("dialing", "you")
            return await never(request)

        self.service.dials.append(silent)
        self.line_ = await self.line()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(2):
                await self.line_.dial(NUMBER, "k1")
        self.assertEqual((await self.found()).id, "c7")

    async def test_a_found_call_that_is_no_longer_the_clients_holds_nothing(self):
        for state, held_by, why, standing in (
            ("ended", "you", "time_limit", Ended("time_limit")),
            ("active", None, None, Lost("not_held")),
            ("active", "another", None, Lost("taken")),
        ):
            with self.subTest(standing):
                self.service.__init__()
                await self.started_again()
                placed = await self.found()
                await self.service.tell(state, held_by, why=why)
                await asyncio.sleep(0.1)
                with self.assertRaises(NotHeld) as failed:
                    await self.enterAsyncContext(placed.hold())
                self.assertEqual(failed.exception.standing, standing)
        self.assertEqual(self.service.times("audio"), [])
        async with asyncio.timeout(5):
            await anext(self.line_.elsewhere())

    async def test_a_call_that_another_client_placed_is_taken_once_it_is_active(self):
        await self.started_again("another")
        await self.nothing_found()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(5):
                await anext(self.line_.elsewhere())
        await self.service.tell("active", "another")
        async with asyncio.timeout(5):
            elsewhere = await anext(self.line_.elsewhere())
        await self.nothing_found()
        async with elsewhere.take() as call:
            self.assertFalse(call.placed)


class Following(Scripted):
    async def nothing_new(self) -> None:
        with self.assertRaises(TimeoutError):
            await self.next()

    async def test_a_call_that_is_told_twice_is_offered_once(self):
        await self.ringing()
        await self.service.tell("ringing")
        await self.nothing_new()

    async def test_only_a_free_ringing_call_is_offered(self):
        self.service.call = told("active", "you")
        self.line_ = await self.line()
        await self.until("events")
        await self.service.tell("ringing", "another")
        await self.nothing_new()
        await self.service.tell("ringing")
        self.assertEqual((await self.next()).number, "+821000000001")

    async def test_a_call_says_whether_the_operator_listed_its_number(self):
        for sent, caller in (
            ("listed", "listed"),
            ("stranger", "stranger"),
            ("invented", "stranger"),
        ):
            with self.subTest(sent):
                self.assertEqual((await self.ringing(caller=sent)).caller, caller)

    async def test_a_service_older_than_the_caller_shows_listed_numbers_only(self):
        self.service.call = told("ringing")
        del self.service.call["caller"]
        self.line_ = await self.line()
        self.assertEqual((await self.next()).caller, "listed")

    async def test_a_number_that_leaves_the_list_turns_its_caller_into_a_stranger(self):
        call = await self.ringing()
        await self.service.tell("ringing", caller="stranger")
        await asyncio.sleep(0.1)
        self.assertEqual(call.caller, "stranger")

    async def test_a_call_that_ended_before_it_was_taken_up_is_not_offered(self):
        self.service.call = told("ringing")
        self.line_ = await self.line()
        await self.until("events")
        await self.service.tell("ended", why="remote")
        await self.nothing_new()

    async def test_a_stream_that_breaks_is_opened_again(self):
        call = await self.ringing()
        for times in (2, 3):
            broken = self.now()
            self.service.break_the_streams()
            await self.until("events", times)
            gap = self.now() - broken
            self.assertGreaterEqual(gap, 0.5)
            self.assertLess(gap, 1)
        await self.service.tell("ended", why="remote")
        await asyncio.sleep(0.1)
        self.assertEqual(call.standing, Ended("remote"))

    async def test_an_end_that_no_stream_told_is_read(self):
        call = await self.ringing()
        self.service.break_the_streams()
        await self.service.tell("ended", why="remote")
        self.service.reads.append(no_reply)
        await self.until("events", 2)
        await asyncio.sleep(1)
        self.assertEqual(call.standing, Ended("remote"))

    async def test_a_silent_stream_is_given_up(self):
        await self.ringing()
        await self.until("events", 2, within=60)

    async def test_a_call_that_rings_again_is_offered_again(self):
        call = await self.answered()
        await self.service.tell("ended", why="owner")
        await self.service.tell("ringing")
        again = await self.next()
        self.assertEqual(call.standing, Ended("owner"))
        async with again.answer():
            await anext(again.audio)

    async def test_a_service_that_starts_again_forgets_a_held_call(self):
        call = await self.answered()
        await anext(call.audio)
        self.service.call = None
        self.service.break_the_streams()
        for ws in self.service.sockets:
            transport = ws._req.transport if ws._req else None
            assert transport is not None
            transport.abort()
        async with asyncio.timeout(5):
            self.assertEqual([audio async for audio in call.audio], [])
        self.assertEqual(call.standing, Lost("not_found"))
        self.assertEqual(len(self.service.times("audio")), 1)
        await self.service.tell("ringing")
        await self.next()

    async def test_a_token_that_the_service_does_not_know(self):
        self.service.token = "another"
        self.line_ = await self.line()
        with self.assertRaises(Refused) as refused:
            await self.next()
        self.assertEqual(refused.exception.status, 401)
        await asyncio.sleep(5)
        self.assertEqual(self.service.times("events"), [])


if __name__ == "__main__":
    unittest.main()
