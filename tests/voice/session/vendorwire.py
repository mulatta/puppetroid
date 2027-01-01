import asyncio
import base64
import io
import json
import wave
from array import array
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
from aiohttp.test_utils import TestServer
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve

HEARD = "Four people."
SOUND_S = 0.1
OPENAI_RATE = 24000


def sound(rate: int, seconds: float = SOUND_S) -> bytes:
    return (array("h", [1000]) * round(rate * seconds)).tobytes()


@dataclass(frozen=True, slots=True)
class Opened:
    key: str
    model: str
    language: str
    rate: int
    voice: str | None = None


@dataclass(slots=True)
class Reading:
    text: str = ""
    finished: bool = False


@dataclass
class ElevenLabs:
    holds: bool = False
    breaks: bool = False
    paths: list[str] = field(default_factory=list)
    opened: list[Opened] = field(default_factory=list)
    heard: bytes = b""
    finals: int = 0
    asked: list[str] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    cancelled: int = 0
    most: int = 0
    _reading: dict[str, Reading] = field(default_factory=dict)
    _tasks: set[asyncio.Task[None]] = field(default_factory=set)

    @asynccontextmanager
    async def open(self) -> AsyncGenerator["ElevenLabs"]:
        async with serve(self._answer, "127.0.0.1", 0) as server:
            port = next(iter(server.sockets)).getsockname()[1]

            async def reaches(uri: str, **more: Any) -> Any:
                here = uri.replace("wss://", f"ws://127.0.0.1:{port}/")
                return await connect(here, **more)

            name = "pipecat.services.websocket_service.websocket_connect"
            with mock.patch(name, reaches):
                yield self
            for task in self._tasks:
                task.cancel()

    async def _answer(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        self.paths.append(ws.request.path)
        place = urlsplit(ws.request.path)
        query = {name: value[0] for name, value in parse_qs(place.query).items()}
        key = ws.request.headers["xi-api-key"]
        match place.path.strip("/").split("/"):
            case ["api.elevenlabs.io", "v1", "speech-to-text", *_]:
                await self._hears(ws, key, query)
            case ["api.elevenlabs.io", "v1", "text-to-speech", voice, *_]:
                await self._speaks(ws, key, voice, query)

    async def _hears(
        self, ws: ServerConnection, key: str, query: dict[str, str]
    ) -> None:
        rate = int(query["audio_format"].removeprefix("pcm_"))
        self.opened.append(Opened(key, query["model_id"], query["language_code"], rate))
        async for message in ws:
            asked = json.loads(message)
            self.heard += base64.b64decode(asked["audio_base_64"])
            if asked["commit"]:
                told = {"message_type": "committed_transcript", "text": HEARD}
                await ws.send(json.dumps(told))
                self.finals += 1

    async def _speaks(
        self, ws: ServerConnection, key: str, voice: str, query: dict[str, str]
    ) -> None:
        rate = int(query["output_format"].removeprefix("pcm_"))
        opened = Opened(key, query["model_id"], query["language_code"], rate, voice)
        async for message in ws:
            asked = json.loads(message)
            name = asked.get("context_id")
            if asked.get("close_socket"):
                return
            if name is None:
                continue
            if asked.get("close_context"):
                reading = self._reading.get(name)
                if reading is not None and not reading.finished:
                    self._reads(ws, name, reading, rate)
                elif self._reading.pop(name, None) is not None:
                    self.cancelled += 1
                    self.holds = False
            elif text := asked.get("text", "").strip():
                if name not in self._reading:
                    self.opened.append(opened)
                    self._reading[name] = Reading()
                    self.most = max(self.most, len(self._reading))
                self._reading[name].text += text

    def _reads(
        self, ws: ServerConnection, name: str, reading: Reading, rate: int
    ) -> None:
        reading.finished = True
        self.asked.append(reading.text)

        async def reads() -> None:
            data = base64.b64encode(sound(rate)).decode()
            await ws.send(json.dumps({"contextId": name, "audio": data}))
            if self.breaks:
                self.breaks = False
                del self._reading[name]
                await ws.close()
                return
            await asyncio.sleep(0.05)
            if self.holds or name not in self._reading:
                return
            del self._reading[name]
            await ws.send(json.dumps({"contextId": name, "isFinal": True}))
            self.read.append(reading.text)

        task = asyncio.create_task(reads())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


@dataclass
class OpenAi:
    status: int = 200
    holds: bool = False
    url: str = ""
    keys: list[str] = field(default_factory=list)
    asked: list[dict[str, str]] = field(default_factory=list)
    heard: list[tuple[int, bytes]] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    cancelled: int = 0
    says: str = HEARD
    length_s: float = SOUND_S

    @asynccontextmanager
    async def open(self) -> AsyncGenerator["OpenAi"]:
        app = web.Application()
        app.router.add_get("/v1/models", self._lists)
        app.router.add_post("/v1/audio/transcriptions", self._hears)
        app.router.add_post("/v1/audio/speech", self._speaks)
        async with TestServer(app) as server:
            self.url = str(server.make_url("/"))
            yield self

    async def _lists(self, request: web.Request) -> web.Response:
        return web.Response(status=200 if "Authorization" in request.headers else 401)

    async def _hears(self, request: web.Request) -> web.Response:
        form = await request.post()
        sent = form["file"]
        assert isinstance(sent, web.FileField)
        with wave.open(io.BytesIO(sent.file.read())) as said:
            pcm = said.readframes(said.getnframes())
            self.heard.append((said.getframerate(), pcm))
        self.keys.append(request.headers["Authorization"])
        self.asked.append({name: str(form[name]) for name in form if name != "file"})
        if self.status != 200:
            return web.Response(status=self.status)
        while self.holds:
            await asyncio.sleep(0.01)
        return web.json_response({"text": self.says})

    async def _speaks(self, request: web.Request) -> web.StreamResponse:
        asked = await request.json()
        self.keys.append(request.headers["Authorization"])
        self.asked.append(asked)
        if self.status != 200:
            return web.Response(status=self.status)
        answer = web.StreamResponse()
        await answer.prepare(request)
        pcm = sound(OPENAI_RATE, self.length_s)
        await answer.write(pcm[:1001])
        await asyncio.sleep(0.01)
        await answer.write(pcm[1001:])
        try:
            while self.holds:
                await asyncio.sleep(0.01)
                await answer.write(bytes(2))
        except (ConnectionError, asyncio.CancelledError):
            self.cancelled += 1
            self.holds = False
            raise
        self.read.append(asked["input"])
        return answer
