import asyncio
import itertools
import json
import re
import unittest
from collections.abc import AsyncGenerator, Coroutine
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from types import MappingProxyType
from typing import Any
from unittest import mock

from audio_helper.clock import Clock
from bench import DIALS, NUMBER, RATE, RING, STRANGER, TOKENS, FakeLink, Phone, Service
from fakecompanion import described

from puppetroid import companion
from puppetroid.adapter.call_service import desk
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
    Unknown,
)

HELLO = b"\x01\x00" * RATE
TAKEN = b"\x02\x00" * RATE
FRAME = b"\x05\x00" * (RATE // 50)


class Door:
    def __init__(self, port: int) -> None:
        self.port = port
        self.open = asyncio.Event()
        self.open.set()
        self.sockets: list[asyncio.StreamWriter] = []
        self.handshakes: list[float] = []
        self.takes: list[bool] = []
        self.dials: list[asyncio.StreamWriter] = []
        self.replies_to_lose = 0
        self.pipes: set[asyncio.Task[None]] = set()

    async def enter(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        path, _, asked = head.split(b" ", 2)[1].partition(b"?")
        if path.endswith(b"/audio"):
            self.handshakes.append(asyncio.get_running_loop().time())
            self.takes.append(asked == b"take=true")
            self.sockets.append(writer)
        there, out = await asyncio.open_connection("127.0.0.1", self.port)
        out.write(head)
        if path == b"/v1/dials":
            self.dials.append(out)
            if len(self.dials) <= self.replies_to_lose:
                length = re.search(rb"(?i)content-length: (\d+)", head)
                assert length is not None
                out.write(await reader.readexactly(int(length[1])))
                writer.transport.abort()
                await out.drain()
                out.close()
                return
        for pipe in (self.pipe(reader, out), self.pipe(there, writer)):
            task = asyncio.create_task(pipe)
            self.pipes.add(task)
            task.add_done_callback(self.pipes.discard)

    async def pipe(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        open = self.open
        try:
            while data := await reader.read(65536):
                await open.wait()
                writer.write(data)
        except ConnectionError:
            pass
        await open.wait()
        writer.close()

    def strand(self) -> None:
        self.open.clear()
        self.open = asyncio.Event()
        self.open.set()

    def cut(self) -> None:
        self.sockets[-1].transport.abort()


class Program:
    def __init__(self, url: str, name: str = "first", hello: bytes = HELLO) -> None:
        self.line = Line(url, TOKENS[name])
        self.hello = hello
        self.calls: list[Call] = []
        self.starts: list[Audio] = []
        self.heard = bytearray()
        self.greeted = asyncio.Event()
        self.failed: list[NotHeld] = []
        self.done = asyncio.Event()

    async def run(self) -> None:
        async with self.line, asyncio.TaskGroup() as talks:
            async for call in self.line:
                self.calls.append(call)
                talks.create_task(self.talk(call.answer()))

    async def talk(self, holding: AbstractAsyncContextManager[Call]) -> None:
        try:
            async with holding as call:
                async for audio in call.audio:
                    self.starts.append(audio)
                    if not self.greeted.is_set() and await audio.send(self.hello):
                        asyncio.create_task(self.greet(audio))
                    async for samples in audio:
                        self.heard += samples
        except NotHeld as failed:
            self.failed.append(failed)
        self.done.set()

    async def greet(self, audio: Audio) -> None:
        if await audio.mark():
            self.greeted.set()


class Dialer(Program):
    def __init__(self, url: str, name: str = "first") -> None:
        super().__init__(url, name)
        self.outcomes: list[Outcome] = []
        self.found: list[Placed] = []

    async def run(self) -> None:
        async with self.line:
            finding = asyncio.create_task(self.find())
            try:
                outcome = await self.line.dial(NUMBER, "k1")
                self.outcomes.append(outcome)
                if isinstance(outcome, Placed):
                    await self.talk(self.holding(outcome))
                self.done.set()
            finally:
                finding.cancel()

    async def find(self) -> None:
        async for placed in self.line.placed():
            self.found.append(placed)

    @asynccontextmanager
    async def holding(self, placed: Placed) -> AsyncGenerator[Call]:
        async with placed.hold() as call:
            self.calls.append(call)
            yield call


class Finder(Dialer):
    async def run(self) -> None:
        async with self.line, asyncio.TaskGroup() as talks:
            async for placed in self.line.placed():
                talks.create_task(self.talk(self.holding(placed)))


class Taker(Program):
    async def run(self) -> None:
        async with self.line, asyncio.TaskGroup() as talks:
            async for elsewhere in self.line.elsewhere():
                talks.create_task(self.talk(self.taking(elsewhere)))

    @asynccontextmanager
    async def taking(self, elsewhere: Elsewhere) -> AsyncGenerator[Call]:
        async with elsewhere.take() as call:
            self.calls.append(call)
            yield call


class Scene(Service):
    loop_factory = Clock
    reopen_s = 5
    longest_s = 180

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1.0))
        self.asked_for: list[str] = []
        self.answers: list[float] = []
        self.refusals: list[float] = []
        self.played = bytearray()
        self.answer_after = 0
        self.outcome = "executed"
        self.active_first = False
        self.front = Door(int(self.url.rpartition(":")[2]))
        server = await asyncio.start_server(self.front.enter, "127.0.0.1", 0)
        self.addCleanup(server.close)
        self.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"

    def keep(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self.addAsyncCleanup(self.drop, task)
        return task

    async def drop(self, task: asyncio.Task[None]) -> None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def handset(self, phone: Phone) -> None:
        while not phone.writer.is_closing():
            try:
                asked = await phone.receive()
            except TimeoutError:
                continue
            if asked is None:
                return
            self.asked_for.append(asked["type"])
            if asked["type"] == "answer":
                self.answers.append(asyncio.get_running_loop().time())
                self.keep(self.picked_up(phone, asked))
            else:
                phone.send(type="result", id=asked["id"], outcome="executed")
                phone.call("c7", "ended", NUMBER, cause="host", ms=900)

    async def picked_up(self, phone: Phone, asked: dict[str, Any]) -> None:
        if self.active_first:
            phone.call("c7", "active", NUMBER)
        await asyncio.sleep(self.answer_after)
        phone.send(type="result", id=asked["id"], outcome=self.outcome)
        if self.outcome != "executed":
            self.refusals.append(asyncio.get_running_loop().time())
        elif not self.active_first:
            phone.call("c7", "active", NUMBER)

    async def beat(self, phone: Phone) -> None:
        while not phone.writer.is_closing():
            phone.send(type="pong")
            await asyncio.sleep(1)

    async def pump(self, link: FakeLink) -> None:
        while True:
            self.played += await link.exchange(FRAME)
            await asyncio.sleep(0.02)

    async def sound(self) -> None:
        self.wire = await self.sounding()
        self.pumping = self.keep(self.pump(self.wire))

    async def begin(self, sound: bool = True) -> Phone:
        self.phone = await self.up()
        if sound:
            await self.sound()
        self.serve()
        await self.said("the owner tells of calls")
        self.keep(self.handset(self.phone))
        self.keep(self.beat(self.phone))
        return self.phone

    async def program(self, hello: bytes = HELLO, name: str = "first") -> Program:
        program = Program(self.url, name, hello)
        self.keep(program.run())
        await asyncio.sleep(0.1)
        return program

    async def taker(self, name: str = "second") -> Taker:
        taker = Taker(self.url, name, TAKEN)
        self.keep(taker.run())
        await asyncio.sleep(0.1)
        return taker

    async def rings(self, sound: bool = True) -> Program:
        await self.begin(sound)
        program = await self.program()
        self.phone.call("c7", "ringing", NUMBER)
        return program

    async def greeted(self) -> Program:
        program = await self.rings()
        await asyncio.wait_for(program.greeted.wait(), 15)
        return program

    async def goes_on(self, program: Program, seconds: float) -> None:
        before = len(program.heard)
        await asyncio.sleep(seconds)
        call = (await self.first.get(f"/v1/calls/{program.calls[-1].id}"))[1]
        self.assertEqual((call["state"], call["held_by"]), ("active", "you"))
        self.assertGreater(len(program.heard), before)
        self.assertNotIn("end", self.asked_for)

    async def hangs_up(self, program: Program) -> None:
        await asyncio.wait_for(program.calls[-1].end(), 5)
        await self.over(program, Ended("client"))

    async def over(self, program: Program, standing: Ended | Lost) -> None:
        await asyncio.wait_for(program.done.wait(), 15)
        self.assertEqual(program.calls[-1].standing, standing)

    def paused(self) -> None:
        tries = self.front.handshakes
        gaps = [b - a for a, b in itertools.pairwise(tries)]
        self.assertGreater(min(gaps), 0.499)


class Whole(Scene):
    async def test_a_call_from_the_ring_to_the_end(self):
        program = await self.greeted()
        self.assertEqual(program.calls[0].caller, "listed")
        self.assertEqual(self.played.count(b"\x01\x00"), RATE)
        await self.goes_on(program, 0.5)
        await self.hangs_up(program)

    async def test_a_tone_of_ten_seconds_is_said_before_the_end(self):
        await self.begin()
        program = await self.program(HELLO * 10)
        self.phone.call("c7", "ringing", NUMBER)
        await asyncio.wait_for(program.greeted.wait(), 15)
        await asyncio.sleep(0.5)
        await self.hangs_up(program)
        self.assertEqual(self.played.count(b"\x01\x00"), RATE * 10)

    async def test_an_end_while_no_websocket_is_open(self):
        program = await self.greeted()
        self.front.cut()
        await asyncio.sleep(0.1)
        await self.hangs_up(program)
        self.assertEqual(self.asked_for, ["answer", "end"])


class Strangers(Scene):
    others = "serve"

    async def test_the_call_of_a_number_that_is_not_listed(self):
        await self.begin()
        program = await self.program()
        self.phone.call("c7", "ringing", STRANGER)
        await asyncio.sleep(0.5)
        self.assertEqual(program.calls[0].caller, "stranger")


class Broken(Scene):
    async def test_a_websocket_that_breaks_is_opened_again(self):
        program = await self.greeted()
        self.front.cut()
        await self.goes_on(program, 6)
        self.assertEqual(len(program.starts), 2)
        self.paused()
        await self.hangs_up(program)

    async def test_a_websocket_that_breaks_while_the_answer_waits(self):
        self.answer_after, self.active_first = 6, True
        program = await self.rings()
        await asyncio.sleep(0.5)
        self.front.cut()
        await asyncio.wait_for(program.greeted.wait(), 15)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_network_that_is_out_for_eight_seconds(self):
        program = await self.greeted()
        self.front.open.clear()
        await asyncio.sleep(8)
        self.front.open.set()
        await asyncio.sleep(2)
        self.assertEqual(len(program.starts), 2)
        await self.goes_on(program, 6)
        self.paused()
        await self.hangs_up(program)

    async def test_connections_that_die_without_a_sign(self):
        program = await self.greeted()
        self.front.strand()
        await asyncio.sleep(12)
        self.assertEqual(len(program.starts), 2)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_link_that_is_silent_for_eight_seconds(self):
        program = await self.greeted()
        await self.drop(self.pumping)
        await asyncio.sleep(8)
        self.pumping = self.keep(self.pump(self.wire))
        await self.goes_on(program, 3)
        await self.hangs_up(program)

    async def test_a_link_that_drops_in_the_call(self):
        program = await self.greeted()
        await self.drop(self.pumping)
        self.wire.drop()
        await self.over(program, Ended("audio_link"))

    async def test_a_link_that_is_out_while_the_answer_is_slow(self):
        self.answer_after, self.active_first = 7, True
        program = await self.rings(sound=False)
        await asyncio.sleep(8)
        await self.sound()
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.goes_on(program, 6)
        self.paused()
        await self.hangs_up(program)

    async def test_a_link_that_comes_four_seconds_after_the_answer(self):
        program = await self.rings(sound=False)
        await asyncio.sleep(4)
        await self.sound()
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_link_that_never_comes(self):
        program = await self.rings(sound=False)
        await self.over(program, Ended("unattended"))
        self.paused()

    async def test_a_phone_that_is_out_of_reach_for_good(self):
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 1))
        program = await self.greeted()
        self.phone.close()
        await asyncio.sleep(12)
        self.phone = await self.up()
        self.phone.call("c7", "ended", NUMBER, cause="link", ms=900)
        self.phone.calls()
        await self.over(program, Ended("link"))
        self.paused()

    async def test_a_phone_that_comes_back_in_time(self):
        program = await self.greeted()
        self.phone.close()
        await asyncio.sleep(8)
        self.phone = await self.up()
        self.keep(self.handset(self.phone))
        self.keep(self.beat(self.phone))
        self.listed(self.phone, "active", answered=True)
        await self.goes_on(program, 3)
        await self.hangs_up(program)


class Answers(Scene):
    async def test_the_call_is_active_before_a_slow_reply(self):
        self.answer_after, self.active_first = 7, True
        began = asyncio.get_running_loop().time()
        program = await self.greeted()
        self.assertLess(self.front.handshakes[0] - began, 1)
        await self.goes_on(program, 8)
        self.assertEqual(len(self.front.handshakes), 1)
        await self.hangs_up(program)

    async def test_a_person_was_faster(self):
        self.answer_after, self.active_first, self.outcome = 3, True, "failed"
        program = await self.rings()
        await self.over(program, Lost("not_held"))
        await asyncio.sleep(6)
        self.assertEqual(self.asked_for, ["answer"])


class Two(Scene):
    async def test_two_programs_of_one_token_answer_together(self):
        self.answer_after = 1
        await self.begin()
        one, two = await self.program(), await self.program()
        self.phone.call("c7", "ringing", NUMBER)
        await asyncio.sleep(20)
        self.assertEqual((len(one.calls), len(two.calls)), (1, 1))
        winner, loser = (two, one) if one.done.is_set() else (one, two)
        self.assertFalse(winner.done.is_set())
        self.assertEqual(loser.calls[0].standing, Lost("replaced"))
        self.assertEqual(len(self.front.handshakes), 2)
        await self.goes_on(winner, 7)
        await self.hangs_up(winner)
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_two_clients_wait_after_the_phone_refused_either_of_them(self):
        self.outcome, self.answer_after = "failed", 0.3
        await self.begin()
        await self.program()
        await self.program(name="second")
        self.phone.call("c7", "ringing", NUMBER)
        await asyncio.sleep(20)
        asked = [
            op["ref"] for op in self.recorded.records("op") if op["op"] == "call.answer"
        ]
        turns = sum(one != next for one, next in itertools.pairwise(asked))
        self.assertGreater(turns, 3)
        refused_before: set[str] = set()
        for who, at, refused in zip(asked, self.answers, [0, *self.refusals]):
            if who in refused_before:
                self.assertGreater(at - refused, 0.499, who)
            refused_before.add(who)

    async def test_a_newer_program_takes_the_place(self):
        program = await self.greeted()
        async with self.first.session.ws_connect(
            f"{self.url}/v1/calls/c7/audio"
        ) as newer:
            self.assertEqual(json.loads((await newer.receive()).data)["type"], "start")
            await self.over(program, Lost("replaced"))
            await program.calls[0].end()
            for _ in range(300):
                await asyncio.wait_for(newer.receive(), 1)
        self.assertEqual(len(self.front.handshakes), 2)
        self.assertEqual(self.asked_for, ["answer"])

    async def test_the_service_starts_again_and_forgets_the_call(self):
        program = await self.greeted()
        self.desk._calls.clear()
        self.front.cut()
        await self.over(program, Lost("not_found"))


class Taken(Scene):
    takers = frozenset({"second"})

    async def test_a_line_takes_the_call_of_another_line(self):
        holder = await self.greeted()
        taker = await self.taker()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.over(holder, Lost("taken"))
        self.assertEqual(self.played.count(b"\x02\x00"), RATE)
        self.front.cut()
        await asyncio.sleep(7)
        self.assertEqual(self.front.takes, [False, True, False])
        self.assertEqual((await self.second.calls())[0]["held_by"], "you")
        self.assertEqual(self.asked_for, ["answer"])
        await asyncio.wait_for(taker.calls[0].end(), 5)
        self.assertEqual(taker.calls[0].standing, Ended("client"))
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_take_waits_until_the_phone_confirmed_the_answer(self):
        self.answer_after, self.active_first = 3, True
        taker = await self.taker()
        await self.rings()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        first, second = (
            at
            for at, take in zip(self.front.handshakes, self.front.takes, strict=True)
            if take
        )
        self.assertGreater(second - first, 2.5)

    async def test_a_client_that_may_not_take_calls_leaves_the_call_alone(self):
        taker = await self.taker("third")
        holder = await self.greeted()
        await self.goes_on(holder, 6)
        self.assertEqual(
            [failed.standing for failed in taker.failed], [Lost("held_by_another")]
        )
        self.assertEqual(self.front.takes.count(True), 1)
        await self.hangs_up(holder)

    async def test_another_client_takes_the_call(self):
        program = await self.greeted()
        taken = await self.second.take()
        self.addAsyncCleanup(taken.close)
        await self.over(program, Lost("taken"))
        await program.calls[0].end()
        for _ in range(300):
            await asyncio.wait_for(taken.receive(), 1)
        self.assertEqual((await self.second.calls())[0]["held_by"], "you")
        self.assertEqual(self.front.takes, [False, True])
        self.assertEqual(self.asked_for, ["answer"])


class Dials(Scene):
    config = DIALS
    dialers = MappingProxyType({"first": "listed"})
    takers = frozenset({"second"})
    rings_there = True

    async def handset(self, phone: Phone) -> None:
        while not phone.writer.is_closing():
            try:
                asked = await phone.receive()
            except TimeoutError:
                continue
            if asked is None:
                return
            self.asked_for.append(asked["type"])
            if asked["type"] == "dial":
                self.dialed = asked
                phone.send(type="result", id=asked["id"], outcome=self.outcome)
                if self.rings_there and self.outcome == "executed":
                    self.shows("dialing")
            else:
                phone.send(type="result", id=asked["id"], outcome="executed")
                self.shows("ended", cause="host", ms=900)

    def shows(self, state: str, **said: Any) -> None:
        marked = described("c9", state, self.dialed["number"], dialed=True, **said)
        self.phone.send(type="call", **marked, request=self.dialed["request"])

    async def dialer(self) -> Dialer:
        dialer = Dialer(self.url)
        self.keep(dialer.run())
        await asyncio.sleep(0.1)
        return dialer

    async def line(self) -> Line:
        return await self.enterAsyncContext(Line(self.url, TOKENS["first"]))

    async def test_a_program_places_a_call_and_talks_from_the_pickup(self):
        await self.begin()
        program = await self.dialer()
        await asyncio.sleep(2 * self.reopen_s)
        self.assertTrue(program.calls[0].placed)
        self.assertEqual((len(self.front.handshakes), program.starts), (1, []))
        self.shows("active")
        await asyncio.wait_for(program.greeted.wait(), 15)
        self.assertEqual(self.played.count(b"\x01\x00"), RATE)
        await self.goes_on(program, 6)
        await self.hangs_up(program)
        self.assertEqual(len(self.front.handshakes), 1)
        self.assertEqual(self.asked_for, ["dial", "end"])
        self.assertEqual(program.found, [])

    async def test_a_call_that_nobody_picks_up_ends_with_the_time_limit(self):
        await self.begin()
        program = await self.dialer()
        await asyncio.wait_for(program.done.wait(), RING + 15)
        self.assertEqual(program.calls[0].standing, Ended("time_limit"))
        self.assertEqual(program.starts, [])
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_the_dialer_hangs_up_before_the_pickup(self):
        await self.begin()
        program = await self.dialer()
        await asyncio.sleep(2)
        await self.hangs_up(program)
        self.assertEqual(program.starts, [])
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_reply_that_is_lost_brings_the_same_call_and_dials_once(self):
        self.front.replies_to_lose = 1
        await self.begin()
        program = await self.dialer()
        await asyncio.sleep(2)
        self.assertEqual([call.id for call in program.calls], ["c9"])
        self.assertEqual((len(self.front.dials), self.asked_for), (2, ["dial"]))
        self.assertEqual(program.found, [])

    async def test_a_program_that_starts_again_gets_the_call_that_it_placed(self):
        await self.begin()
        self.assertEqual((await self.first.dial(NUMBER))[1]["state"], "placed")
        program = Finder(self.url)
        self.keep(program.run())
        await asyncio.sleep(2 * self.reopen_s)
        self.assertEqual((len(self.front.handshakes), program.starts), (1, []))
        self.shows("active")
        await asyncio.wait_for(program.greeted.wait(), 15)
        self.assertTrue(program.calls[0].placed)
        await self.goes_on(program, 6)
        await self.hangs_up(program)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_another_line_takes_a_placed_call_once_it_was_picked_up(self):
        await self.begin()
        taker = await self.taker()
        program = await self.dialer()
        await asyncio.sleep(3)
        self.assertEqual(self.front.takes, [False])
        self.shows("active")
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.over(program, Lost("taken"))
        self.assertEqual(self.front.takes, [False, True])
        self.assertEqual(self.played.count(b"\x02\x00"), RATE)

    async def test_a_dial_beside_a_ringing_call_is_sent_again_with_its_key(self):
        await self.begin()
        line = await self.line()
        self.phone.call("c7", "ringing", NUMBER)
        await asyncio.sleep(0.5)
        self.assertEqual(await line.dial(NUMBER, "k1"), Refusal(409, "busy"))
        self.phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        await asyncio.sleep(0.5)
        self.assertIsInstance(await line.dial(NUMBER, "k1"), Placed)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_a_dial_without_the_phone_is_sent_again_with_its_key(self):
        line = await self.line()
        self.assertEqual(await line.dial(NUMBER, "k1"), Refusal(503, "not_connected"))
        await self.begin()
        self.assertIsInstance(await line.dial(NUMBER, "k1"), Placed)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_a_dial_that_the_service_refuses_dials_nothing(self):
        await self.begin()
        line = await self.line()
        refused = Refusal(403, "number_not_allowed")
        self.assertEqual(await line.dial(STRANGER, "k1"), refused)
        self.assertEqual(self.asked_for, [])

    async def test_a_phone_that_does_not_dial(self):
        self.outcome = "failed"
        await self.begin()
        program = await self.dialer()
        self.assertEqual(program.outcomes, [Failed("rejected")])
        self.assertEqual(self.front.handshakes, [])

    async def test_a_dial_without_an_answer_is_left_to_the_program(self):
        self.rings_there = False
        await self.begin()
        program = await self.dialer()
        await asyncio.wait_for(program.done.wait(), 30)
        self.assertEqual(program.outcomes, [Unknown()])
        await asyncio.sleep(120)
        self.assertEqual((len(self.front.dials), self.asked_for), (1, ["dial"]))


del Service, Scene

if __name__ == "__main__":
    unittest.main()
