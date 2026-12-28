import asyncio
import json
from collections import deque
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
)
from contextlib import asynccontextmanager
from dataclasses import dataclass
from itertools import cycle
from typing import Any, Literal

from aiohttp import WSMsgType, web
from naming import WINDOW, named
from record import (
    Asked,
    Believed,
    Closed,
    Event,
    Opened,
    Reached,
    Record,
    Sounded,
    Thought,
    Told,
    Wrote,
    now,
)
from script import Script, Spoken, spoken, words

type Kind = Literal["started", "partial", "final"]
type Tell = Callable[[Spoken, Kind, str | None], Awaitable[None]]


@dataclass(slots=True)
class Reply:
    answer: int
    turn: int
    words: str
    first: int
    end: int
    said: str = ""
    waiting: int = 0

    @property
    def made(self) -> bool:
        return not self.waiting and self.said == self.words


class Vendors:
    def __init__(self, script: Script, record: Record) -> None:
        self.script = script
        self.rate = record.rate
        self._tasks: set[asyncio.Task[None]] = set()
        self.begin(record)

    def begin(self, record: Record) -> None:
        for task in self._tasks:
            task.cancel()
        self.record = record
        self.reply: Reply | None = None
        self.listening = False
        self.sockets = 0
        self.unscripted: str | None = None
        self._spoken = list(spoken(self.script, self.rate))
        self._waiting = deque(self._spoken)
        self._begun: Spoken | None = None
        self._heard = b""
        self._named = 0
        self._asks = 0

    @asynccontextmanager
    async def open(self) -> AsyncGenerator[dict[str, str]]:
        app = web.Application()
        routes = {
            "stt": self._stt,
            "agent": self._agent,
            "tts": self._tts,
            "alone": self._alone,
            "notes": self._notes,
        }
        for name, handler in routes.items():
            app.router.add_get(f"/{name}", handler)
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            at = f"http://127.0.0.1:{runner.addresses[0][1]}"
            yield {name: f"{at}/{name}" for name in routes}
        finally:
            for task in self._tasks:
                task.cancel()
            await runner.cleanup()

    def _note(self, event: Event) -> None:
        self.record.events.append(event)

    def _spawn(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @asynccontextmanager
    async def _socket(
        self, request: web.Request, name: str
    ) -> AsyncGenerator[web.WebSocketResponse]:
        if name in ("stt", "tts", "alone") and request.query.get("rate") != str(
            self.rate
        ):
            raise web.HTTPBadRequest(text=f"this call has {self.rate} samples a second")
        ws = web.WebSocketResponse(max_msg_size=0)
        await ws.prepare(request)
        self._note(Opened(now(), name))
        self.sockets += 1
        try:
            yield ws
        finally:
            self.sockets -= 1
            self._note(Closed(now(), name))

    async def _stt(self, request: web.Request) -> web.WebSocketResponse:
        async with self._socket(request, "stt") as ws:

            async def tell(heard: Spoken, kind: Kind, text: str | None) -> None:
                told = {"type": kind} if text is None else {"type": kind, "text": text}
                await ws.send_json(told)

            await self._listen(ws, tell)
        return ws

    async def _alone(self, request: web.Request) -> web.WebSocketResponse:
        answering: asyncio.Task[None] | None = None
        reading: list[asyncio.Task[None]] = []
        async with self._socket(request, "alone") as ws:

            async def tell(heard: Spoken, kind: Kind, text: str | None) -> None:
                nonlocal answering
                if kind == "started":
                    if answering is not None:
                        answering.cancel()
                    for task in reading:
                        task.cancel()
                    reading.clear()
                    await ws.send_json({"type": "interrupt"})
                elif kind == "final" and heard.closes:
                    self._ask(heard.turn)
                    answering = self._spawn(self._answer(ws, heard.turn, reading))

            await self._listen(ws, tell)
        return ws

    async def _answer(
        self, ws: web.WebSocketResponse, turn: int, reading: list[asyncio.Task[None]]
    ) -> None:
        text = ""
        async for piece in self._thoughts(turn):
            text += piece
            if text.rstrip().endswith((".", "?", "!")):
                self._say(ws, text, reading)
                text = ""

    async def _listen(self, ws: web.WebSocketResponse, tell: Tell) -> None:
        self.listening = True
        async for message in ws:
            if message.type is WSMsgType.BINARY:
                self._note(Reached(now(), message.data))
                self._hear(tell, message.data)

    def waits_for(self, turn: int) -> bool:
        return bool(self._waiting) and self._waiting[0].turn <= turn

    def _hear(self, tell: Tell, pcm: bytes) -> None:
        heard = self._heard + pcm
        whole = len(heard) // 2 * 2
        self._heard = heard[max(0, whole - 2 * WINDOW) :]
        reach = max((run.end for run in self.script.read(heard[:whole])[0]), default=0)
        while self._waiting and reach > self._waiting[0].first:
            heard = self._waiting[0]
            if self._begun is not heard:
                self._begun = heard
                self._spawn(self._starts(tell, heard))
            if reach < heard.end:
                break
            self._waiting.popleft()
            self._spawn(self._finishes(tell, heard))

    async def _starts(self, tell: Tell, heard: Spoken) -> None:
        speech, past = heard.speech, 0
        for ms, text in ((speech.started_ms, None), *speech.partials):
            await asyncio.sleep((ms - past) / 1000)
            past = ms
            kind = "started" if text is None else "partial"
            self._note(Wrote(now(), heard.turn, heard.part, kind))
            await tell(heard, kind, text)

    async def _finishes(self, tell: Tell, heard: Spoken) -> None:
        await asyncio.sleep(heard.speech.final_ms / 1000)
        self._note(Wrote(now(), heard.turn, heard.part, "final"))
        await tell(heard, "final", heard.speech.text)

    async def _agent(self, request: web.Request) -> web.WebSocketResponse:
        thinking: asyncio.Task[None] | None = None
        async with self._socket(request, "agent") as ws:
            async for asked in _told(ws):
                if thinking is not None:
                    thinking.cancel()
                if asked["type"] == "turn":
                    turn = self._turn(asked["text"])
                    self._ask(turn)
                    thinking = self._spawn(self._think(ws, turn, asked["id"]))
        return ws

    def _ask(self, turn: int) -> None:
        self._note(Asked(now(), turn))
        said = words(self.script.turns[turn].text)
        self._named += self._named % 2
        self.reply = Reply(self._asks, turn, said, self._named, self._named)
        self._asks += 1

    def _turn(self, text: str) -> int:
        said = words(text)
        found = [one.turn for one in self._spoken if words(one.speech.text) in said]
        if not found:
            self.unscripted = text
            raise ValueError(f"nobody in the script said {text!r}")
        return max(found)

    async def _think(self, ws: web.WebSocketResponse, turn: int, id: object) -> None:
        async for text in self._thoughts(turn):
            await ws.send_json({"type": "text", "id": id, "text": text})
        await ws.send_json({"type": "done", "id": id})

    async def _thoughts(self, turn: int) -> AsyncIterator[str]:
        for piece in self.script.turns[turn].reply:
            await asyncio.sleep(piece.ms / 1000)
            self._note(Thought(now(), piece.text))
            yield piece.text

    async def _tts(self, request: web.Request) -> web.WebSocketResponse:
        reading: list[asyncio.Task[None]] = []
        async with self._socket(request, "tts") as ws:
            async for asked in _told(ws):
                if asked["type"] == "say":
                    self._say(ws, asked["text"], reading)
                else:
                    for task in reading:
                        task.cancel()
                    reading.clear()
                    await ws.send_json({"type": "stopped"})
        return ws

    def _say(
        self, ws: web.WebSocketResponse, text: str, reading: list[asyncio.Task[None]]
    ) -> None:
        self._note(Told(now(), text))
        if self.reply is not None:
            self.reply.said += words(text)
            self.reply.waiting += 1
        before = reading[-1] if reading else None
        reading.append(self._spawn(self._read(ws, text, self.reply, before)))

    async def _read(
        self,
        ws: web.WebSocketResponse,
        text: str,
        reply: Reply | None,
        before: asyncio.Task[None] | None,
    ) -> None:
        reader = self.script.reader
        loop = asyncio.get_running_loop()
        ready = loop.time() + reader.first_ms / 1000
        if before is not None:
            await before
        await asyncio.sleep(ready - loop.time())
        left = len(text) * reader.character_ms * self.rate // 1000
        due = loop.time()
        sizes = cycle(reader.pieces)
        while left:
            count = min(left, next(sizes))
            first, self._named = self._named, self._named + count
            left -= count
            sound = named(first, count)
            answer = -1 if reply is None else reply.answer
            self._note(Sounded(now(), answer, first, count))
            if reply is not None:
                reply.end = self._named
            await ws.send_bytes(sound)
            due += count / self.rate / reader.speed
            await asyncio.sleep(due - loop.time())
        if reply is not None:
            reply.waiting -= 1
        await ws.send_json({"type": "done"})

    async def _notes(self, request: web.Request) -> web.WebSocketResponse:
        async with self._socket(request, "notes") as ws:
            async for told in _told(ws):
                if told["type"] == "heard":
                    self._note(Believed(now(), told["samples"]))
        return ws


async def _told(ws: web.WebSocketResponse) -> AsyncIterator[dict[str, Any]]:
    async for message in ws:
        if message.type is WSMsgType.TEXT:
            yield json.loads(message.data)
