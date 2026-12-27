import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import AbstractAsyncContextManager
from types import MappingProxyType
from typing import Any
from unittest import mock

from audio_helper.clock import Clock
from bench import DIALS, NUMBER, RATE, TOKENS, FakeLink, Phone, Service
from between import Between
from fakecompanion import described

from puppetroid.adapter.call_service import desk
from puppetroid.call_client.facts import Known
from puppetroid.call_client.line import Audio, Call, Ended, Line, NotHeld, Over

HELLO = b"\x01\x00" * RATE
OTHER = b"\x02\x00" * RATE
FRAME = b"\x05\x00" * (RATE // 50)


class Program:
    def __init__(self, line: Line, hello: bytes = HELLO) -> None:
        self.line = line
        self.hello = hello
        self.calls: list[Call] = []
        self.sounds: list[Audio] = []
        self.not_held: list[Over] = []
        self.heard = bytearray()
        self.greeted = asyncio.Event()
        self.had = asyncio.Event()
        self.done = asyncio.Event()

    @property
    def known(self) -> Known:
        return self.line._exchange.known

    @property
    def call(self) -> Call:
        return self.calls[-1]

    async def answers(self) -> None:
        async with asyncio.TaskGroup() as talks:
            async for ring in self.line.rings():
                talks.create_task(self.talks(ring.answer()))

    async def takes(self) -> None:
        async with asyncio.TaskGroup() as talks:
            async for elsewhere in self.line.elsewhere():
                talks.create_task(self.talks(elsewhere.take()))

    async def talks(self, having: AbstractAsyncContextManager[Call]) -> None:
        self.done.clear()
        try:
            async with having as call:
                self.calls.append(call)
                self.had.set()
                await self.converses(call.audio)
        except NotHeld as failed:
            self.not_held.append(failed.over)
        finally:
            self.done.set()

    async def converses(self, sounds: AsyncIterator[Audio]) -> None:
        async for audio in sounds:
            self.sounds.append(audio)
            if not self.greeted.is_set() and await audio.send(self.hello):
                left = await audio.mark()
                left.add_done_callback(self._greeted)
            async for samples in audio:
                self.heard += samples

    def _greeted(self, left: asyncio.Future[bool]) -> None:
        if not left.cancelled() and left.result():
            self.greeted.set()


class Scene(Service):
    config = DIALS
    dialers = MappingProxyType({"first": "listed", "second": "listed"})
    takers = frozenset({"second"})
    loop_factory = Clock
    reopen_s = 5
    longest_s = 180

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 1.0))
        self.asked_for: list[str] = []
        self.answers: list[float] = []
        self.refusals: list[float] = []
        self.requests: dict[str, str] = {}
        self.played = bytearray()
        self.answer_after: float = 0
        self.end_after: float = 0
        self.ends_there = True
        self.outcome = "executed"
        self.active_first = False
        self.rings_there = True
        self.front = await self.between()

    async def between(self) -> Between:
        front = Between(lambda: int(self.url.rpartition(":")[2]))
        await front.listen()
        self.addAsyncCleanup(front.close)
        return front

    def keep(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.create_task(work)
        self.addAsyncCleanup(self.drop, task)
        return task

    async def drop(self, task: asyncio.Task[Any]) -> None:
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
            match asked["type"]:
                case "answer":
                    self.answers.append(self.now())
                    self.keep(self.picked_up(phone, asked))
                case "dial":
                    self.requests["c9"] = asked["request"]
                    phone.send(type="result", id=asked["id"], outcome=self.outcome)
                    if self.rings_there and self.outcome == "executed":
                        self.shows("c9", "dialing")
                case _:
                    self.keep(self.hung_up(phone, asked))

    async def hung_up(self, phone: Phone, asked: dict[str, Any]) -> None:
        await asyncio.sleep(self.end_after)
        phone.send(type="result", id=asked["id"], outcome="executed")
        if self.ends_there:
            self.shows(asked["call"], "ended", cause="host", ms=900)

    async def picked_up(self, phone: Phone, asked: dict[str, Any]) -> None:
        outcome = self.outcome
        if self.active_first:
            self.shows(asked["call"], "active")
        await asyncio.sleep(self.answer_after)
        phone.send(type="result", id=asked["id"], outcome=outcome)
        if outcome != "executed":
            self.refusals.append(self.now())
        elif not self.active_first:
            self.shows(asked["call"], "active")

    def shows(self, call: str, state: str, number: str = NUMBER, **said: Any) -> None:
        if call in self.requests:
            marked = described(call, state, number, dialed=True, **said)
            self.phone.send(type="call", **marked, request=self.requests[call])
        else:
            self.phone.call(call, state, number, **said)

    def now(self) -> float:
        return asyncio.get_running_loop().time()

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

    async def line(self, name: str = "first", front: Between | None = None) -> Line:
        line = Line((front or self.front).url, TOKENS[name])
        return await self.enterAsyncContext(line)

    async def program(
        self,
        name: str = "first",
        hello: bytes = HELLO,
        front: Between | None = None,
    ) -> Program:
        return Program(await self.line(name, front), hello)

    async def answering(self, **more: Any) -> Program:
        program = await self.program(**more)
        self.keep(program.answers())
        await self.follows(program)
        return program

    async def taking(self, name: str = "second", **more: Any) -> Program:
        program = await self.program(name, OTHER, **more)
        self.keep(program.takes())
        await self.follows(program)
        return program

    async def dialing(self, key: str | None = "key-1", **more: Any) -> Program:
        program = await self.program(**more)
        self.keep(program.talks(program.line.dial(NUMBER, key)))
        return program

    async def follows(self, program: Program) -> None:
        await self.until(lambda: program.known.listed >= 0)

    async def until(self, ready: Any, seconds: float = 30) -> None:
        async with asyncio.timeout(seconds):
            while not ready():
                await asyncio.sleep(0.01)

    async def rings(self, sound: bool = True) -> Program:
        await self.begin(sound)
        program = await self.answering()
        self.shows("c7", "ringing")
        return program

    async def greeted(self) -> Program:
        program = await self.rings()
        await asyncio.wait_for(program.greeted.wait(), 15)
        return program

    async def service_says(self, call: str = "c7", name: str = "first") -> Any:
        return (await getattr(self, name).show(call))[1]

    async def goes_on(self, program: Program, seconds: float) -> None:
        before = len(program.heard)
        await asyncio.sleep(seconds)
        shown = await self.service_says(program.call.id)
        self.assertEqual((shown["state"], shown["held_by"]), ("active", "you"))
        self.assertIsNone(program.call.over)
        self.assertGreater(len(program.heard), before)
        self.assertNotIn("end", self.asked_for)

    async def hangs_up(self, program: Program) -> None:
        over = await asyncio.wait_for(program.call.end(), 5)
        self.assertEqual(over, Ended("client"))
        await asyncio.wait_for(program.done.wait(), 5)

    async def over(self, program: Program, over: Over) -> None:
        await asyncio.wait_for(program.done.wait(), 30)
        self.assertEqual(program.call.over, over)

    async def gets_nothing(self, program: Program, over: Over) -> None:
        await asyncio.wait_for(program.done.wait(), 90)
        self.assertEqual((program.calls, program.not_held), ([], [over]))
