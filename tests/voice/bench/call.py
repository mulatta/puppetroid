import asyncio
import json
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import bench
from fakecompanion import Phone
from fakelink import FakeLink

from puppetroid.adapter.frames import Audio
from puppetroid.call_client import line

BEAT_S = 1

type Work = Callable[["Exchange"], Coroutine[Any, Any, None]]


def order(message: bytes) -> tuple[str, str | None]:
    told = json.loads(message)
    return told["type"], told.get("name")


class Exchange(bench.Service):
    longest_s = 600
    wire: FakeLink
    phone: Phone

    def __init__(self, rate: int, work: Work) -> None:
        super().__init__()
        self.rate = rate
        self.work = work
        self.failure: BaseException | None = None
        self.token = bench.TOKENS["first"]
        self.calls = 0

    async def runTest(self) -> None:
        self.phone = await self.up()
        await self.plug_helper()
        self.wire = self.link()
        self.wire.start(self.rate)
        self.swap(bytes(2))
        self.serve()
        await self.said("the owner tells of calls")
        tasks = [asyncio.create_task(self._obey()), asyncio.create_task(self._beat())]
        working = asyncio.create_task(self.work(self))
        await asyncio.wait({working})
        self.failure = working.exception()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def call(self) -> str:
        return f"c{self.calls}"

    def ring(self) -> None:
        self.calls += 1
        self.phone.call(self.call, "ringing", bench.NUMBER)

    def swap(self, spoken: bytes) -> bytes:
        self.wire._give(Audio(spoken))
        (given,) = self.wire.sent
        assert isinstance(given, Audio)
        self.wire.sent.clear()
        return given.samples

    def hang_up(self) -> None:
        self.phone.call(self.call, "ended", bench.NUMBER, cause="remote", ms=900)

    async def _obey(self) -> None:
        while (asked := await self._asked()) is not None:
            self.phone.send(type="result", id=asked["id"], outcome="executed")
            if asked["type"] == "answer":
                self.phone.call(self.call, "active", bench.NUMBER)
            else:
                self.phone.call(self.call, "ended", bench.NUMBER, cause="host", ms=900)

    async def _asked(self) -> dict[str, Any] | None:
        while True:
            try:
                return await self.phone.receive()
            except TimeoutError:
                continue

    async def _beat(self) -> None:
        while True:
            self.phone.send(type="pong")
            await asyncio.sleep(BEAT_S)


def carry(rate: int, work: Work) -> None:
    exchange = Exchange(rate, work)
    exchange.debug()
    if exchange.failure is not None:
        exchange.failure.add_note("\n".join(exchange.logs[-20:]))
        raise exchange.failure


class Voice:
    def __init__(self, audio: line.Audio) -> None:
        self.rate = audio.rate
        self._audio = audio

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self._audio

    async def send(self, pcm: bytes) -> None:
        await self._audio.send(pcm)

    async def clear(self) -> None:
        await self._audio.clear()

    async def mark(self, back: Callable[[], None]) -> None:
        def returned(left: asyncio.Future[bool]) -> None:
            if left.result():
                back()

        left = await self._audio.mark()
        left.add_done_callback(returned)


async def answer(
    places: dict[str, Any], talk: Callable[[Voice], Coroutine[Any, Any, None]]
) -> None:
    calls = 0
    async with line.Line(places["call"], places["token"]) as phone:
        async for ring in phone.rings():
            async with ring.answer() as call:
                await talk(Voice(await anext(call.audio)))
            calls += 1
            if calls == places["calls"]:
                return
