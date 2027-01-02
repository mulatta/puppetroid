import asyncio
import json
import os
import signal
import sys
import tempfile
import time
from asyncio.subprocess import Process
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web
from line_scene import Scene
from small_agent import SmallAgent
from voice_scene import BRIEF, KEYS

HERE = Path(__file__).parent
CHARACTER_S = 0.05


class Vendors:
    def __init__(self) -> None:
        self.read: list[tuple[int, str]] = []
        self.stt: web.WebSocketResponse | None = None

    async def writes(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for _ in ws:
            self.stt = ws
        self.stt = None
        return ws

    async def reads(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        rate = int(request.query["rate"])
        async for message in ws:
            asked = json.loads(message.data) if message.type is WSMsgType.TEXT else {}
            match asked:
                case {"type": "say", "text": text}:
                    self.read.append((time.monotonic_ns(), text))
                    await ws.send_bytes(b"\1\2" * round(len(text) * CHARACTER_S * rate))
                    await ws.send_json({"type": "done"})
                case {"type": "stop"}:
                    await ws.send_json({"type": "stopped"})
        return ws

    async def notes(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for _ in ws:
            pass
        return ws

    async def begins(self) -> None:
        assert self.stt is not None
        await self.stt.send_json({"type": "started"})

    async def hears(self, text: str) -> None:
        assert self.stt is not None
        await self.begins()
        await self.stt.send_json({"type": "final", "text": text})


class LiveScene(Scene):
    loop_factory = None

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.socket_path = self.folder / "agent.sock"
        await self.begin()
        self.vendors = Vendors()
        app = web.Application()
        app.router.add_get("/stt", self.vendors.writes)
        app.router.add_get("/tts", self.vendors.reads)
        app.router.add_get("/notes", self.vendors.notes)
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        at = f"http://127.0.0.1:{runner.addresses[0][1]}"
        names = ("stt", "tts", "notes")
        self.places = {name: f"{at}/{name}" for name in names} | {
            "call": self.url,
            "token": "token-of-first",
        }
        self.voice = await self.spawns("program.py")
        await self.until(self.socket_path.exists)

    async def spawns(self, script: str, *arguments: str) -> Process:
        env = {
            "VOICE_BENCH": json.dumps(self.places),
            "VOICE_FOLDER": str(self.folder),
        }
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(HERE / script), *arguments, env=os.environ | env
        )
        self.addAsyncCleanup(self.stops, process)
        return process

    async def stops(
        self, process: Process, how: signal.Signals = signal.SIGTERM
    ) -> int:
        if process.returncode is None:
            process.send_signal(how)
        return await asyncio.wait_for(process.wait(), 15)

    async def dies(self, *agents: SmallAgent) -> None:
        await self.stops(self.voice, signal.SIGKILL)
        for agent in agents:
            await self.until(lambda agent=agent: not agent.listens)
        self.socket_path.unlink()

    async def starts_again(self) -> None:
        self.voice = await self.spawns("program.py")
        await self.until(self.socket_path.exists)

    async def small_agent(self, incoming: Any = BRIEF) -> SmallAgent:
        agent = SmallAgent(self.socket_path, KEYS, incoming)
        self.addAsyncCleanup(agent.closes)
        await agent.connects()
        return agent
