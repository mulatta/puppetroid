import asyncio
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any

from .voice import BROKEN, Place, Refused, Then, Voice, connected, reason

AGAIN_S = 0.5
IN_A_CALL = "another call is on, so place this one when it is over"

type Record = list[dict[str, str]]


class Feed:
    def __init__(self) -> None:
        self.record: Record = []
        self.ended: dict[str, Any] | None = None
        self._events: deque[tuple[str, dict[str, Any]]] = deque()
        self._news = asyncio.Event()

    def put(self, name: str, told: dict[str, Any]) -> None:
        match name:
            case "call":
                self.record = list(told["record"])
                self.ended = told if told["state"] == "ended" else None
            case "turn":
                self._adds("person", told["text"])
            case "heard":
                self._adds("agent", told["text"])
            case _:
                return
        self._events.append((name, told))
        self._news.set()

    def breaks_off(self, why: str) -> None:
        ended = {"state": "ended", "why": "lost", "detail": why}
        self.put("call", ended | {"record": self.record})

    async def get(self) -> tuple[str, dict[str, Any]]:
        while not self._events:
            self._news.clear()
            await self._news.wait()
        return self._events.popleft()

    def _adds(self, who: str, text: str) -> None:
        if text.strip():
            self.record.append({"who": who, "text": text})


@dataclass(frozen=True, slots=True)
class Starting:
    pass


@dataclass(frozen=True, slots=True)
class There:
    voice: Voice


@dataclass(frozen=True, slots=True)
class Away:
    why: str


class Line:
    def __init__(
        self,
        socket: str,
        keys: Mapping[str, str],
    ) -> None:
        self.socket = socket
        self.state: Starting | There | Away = Starting()
        self.place: Place | None = None
        self._keys = keys
        # A call that nobody follows any more stays as None, so that its events begin no second one.
        self._feeds: dict[str, Feed | None] = {}
        self._dialed: dict[str, Feed] = {}
        self._news = asyncio.Event()

    async def stay_once(self) -> None:
        self._breaks_off(await self._hold())

    async def arrives(self) -> None:
        while isinstance(self.state, Starting):
            await self._news.wait()
        self._voice()

    def takes_a_call(self) -> None:
        if any(self._feeds.values()) or self._dialed:
            raise ConnectionError(IN_A_CALL)
        self._voice()

    async def dial(
        self, key: str, number: str, brief: Mapping[str, Any]
    ) -> tuple[str, Feed]:
        self.takes_a_call()
        feed = self._dialed[key] = Feed()
        try:
            id = await self._voice().dial(key, number, brief)
        except BaseException:
            for id in [id for id, one in self._feeds.items() if one is feed]:
                self._feeds[id] = None
                await self.hang_up(id)
            raise
        finally:
            self._dialed.pop(key, None)
        self._feeds.setdefault(id, feed)
        return id, feed

    async def say(self, call: str, turn: int, at: int, text: str, then: Then) -> None:
        await self._asks(lambda voice: voice.say(call, turn, at, text, then))

    async def end(self, call: str) -> None:
        await self._asks(lambda voice: voice.end(call))

    async def hang_up(self, call: str) -> None:
        if isinstance(self.state, There):
            with suppress(*BROKEN):
                await self.state.voice.end(call)

    async def _asks(self, ask: Callable[[Voice], Awaitable[None]]) -> None:
        while True:
            while not isinstance(self.state, There):
                await self._news.wait()
            try:
                return await ask(self.state.voice)
            except Refused:
                raise
            except BROKEN:
                await asyncio.sleep(AGAIN_S)

    def _voice(self) -> Voice:
        match self.state:
            case There(voice):
                return voice
            case Away(why):
                raise ConnectionError(why)
        raise ConnectionError("the voice program was not reached yet")

    async def _hold(self) -> str:
        try:
            async with connected(self.socket) as voice:
                await self._reads(voice)
            why = "the voice program closed the events"
        # An event that cannot be read must not leave the phone without an agent.
        except Exception as failure:  # noqa: BLE001
            why = reason(failure)
        self._is(Away(why))
        return why

    async def _reads(self, voice: Voice) -> None:
        begins = await voice.register(self._keys)
        if self.place is None or self.place.run != begins.run:
            self._breaks_off("the voice program started again")
            self.place = begins
        try:
            async with voice.events(self.place) as events:
                self._is(There(voice))
                async for name, told in events:
                    await self._tells(voice, name, told)
                    self.place = Place(begins.run, told["seq"])
        except Refused as no:
            if no.error == "lost_place":
                for id in [id for id, feed in self._feeds.items() if feed]:
                    with suppress(*BROKEN):
                        await voice.end(id)
                self._breaks_off(reason(no))
                self.place = None
            raise

    async def _tells(self, voice: Voice, name: str, told: dict[str, Any]) -> None:
        id = told["id"] if name == "call" else told["call"]
        if name == "call" and id not in self._feeds:
            self._feeds[id] = self._meets(told)
            if self._feeds[id] is None and told["state"] != "ended":
                with suppress(*BROKEN):
                    await voice.end(id)
        if (feed := self._feeds.get(id)) is not None:
            feed.put(name, told)
            if feed.ended is not None:
                self._feeds[id] = None

    def _meets(self, told: dict[str, Any]) -> Feed | None:
        return self._dialed.get(told["client_key"])

    def _breaks_off(self, why: str) -> None:
        for id, feed in self._feeds.items():
            if feed is not None:
                feed.breaks_off(why)
                self._feeds[id] = None

    def _is(self, state: There | Away) -> None:
        self.state = state
        self._news.set()
        self._news = asyncio.Event()


@asynccontextmanager
async def line_of_one_call(
    socket: str, keys: Mapping[str, str]
) -> AsyncGenerator[Line]:
    line = Line(socket, keys)
    staying = asyncio.create_task(line.stay_once())
    try:
        await line.arrives()
        yield line
    finally:
        staying.cancel()
        await asyncio.gather(staying, return_exceptions=True)
