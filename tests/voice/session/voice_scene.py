import asyncio
import copy
import json
import logging
import tempfile
from pathlib import Path
from typing import Any

from bench import NUMBER
from fakevendors import FakeStt, FakeTts, Made
from line_scene import Scene
from small_agent import SmallAgent
from test_aside import Keeps

from puppetroid_voice.agent import listening
from puppetroid_voice.aside import aside
from puppetroid_voice.desk import Desk
from puppetroid_voice.note import NAME, Note

SECRET = "the-key-of-a-vendor"
KEYS = {"writer": f"{SECRET}-1", "reader": f"{SECRET}-2"}
BRIEF: dict[str, Any] = {
    "model": {
        "kind": "cascade",
        "language": "en",
        "stt": {"vendor": "writer", "name": "a-model"},
        "tts": {
            "vendor": "reader",
            "name": "a-model",
            "voice": {"kind": "preset", "name": "a-voice"},
        },
    },
    "announcement": None,
    "first": None,
    "goodbye": None,
    "end": {"seconds": 600},
}


def changed(brief: dict[str, Any], path: str, *value: Any) -> dict[str, Any]:
    data = copy.deepcopy(brief)
    *way, last = path.split(".")
    holder = data
    for key in way:
        holder = holder[key]
    if value:
        holder[last] = value[0]
    else:
        del holder[last]
    return data


class VoiceScene(Scene):
    incoming: Any = BRIEF

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        keeps, root = Keeps(), logging.getLogger()
        self.kept_records = keeps.records
        root.addHandler(keeps)
        self.addCleanup(root.removeHandler, keeps)
        self.addCleanup(root.setLevel, root.level)
        root.setLevel(logging.DEBUG)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.socket_path = Path(folder) / "agent.sock"
        self.agents: list[SmallAgent] = []
        self.addCleanup(self.kept_to_the_contract)

    def kept_to_the_contract(self) -> None:
        for one in self.agents:
            self.assertEqual(one.wrong, [])
            self.assertNotIn(SECRET, repr((one.answers, one.events)))
        self.assertTrue(aside.settle(5))
        for record in self.kept_records:
            self.assertNotIn(SECRET, repr(vars(record)))

    async def serves(self) -> None:
        await self.begin()
        self.made = Made()
        self.its_line = await self.line()
        note = Note(self.socket_path.parent)
        self.voice_desk = Desk(self.its_line, self.made.vendors, note=note)
        self.is_served = asyncio.Event()
        self.serving = self.keep(self._serve())
        await self.is_served.wait()
        await self.until(lambda: self.its_line._exchange.known.listed >= 0)

    def noted(self) -> list[str]:
        path = self.socket_path.parent / NAME
        rings = json.loads(path.read_text()) if path.exists() else []
        return [one["id"] for one in rings]

    async def _serve(self) -> None:
        async with listening(self.voice_desk, self.socket_path):
            self.is_served.set()
            await self.voice_desk.run()

    def small_agent(self, **more: Any) -> SmallAgent:
        hello = {"keys": KEYS, "incoming": self.incoming} | more
        agent = SmallAgent(self.socket_path, **hello)
        self.agents.append(agent)
        self.addAsyncCleanup(agent.closes)
        return agent

    async def connected(self, incoming: Any = BRIEF) -> SmallAgent:
        await self.serves()
        self.small = self.small_agent(incoming=incoming)
        await self.small.connects()
        return self.small

    async def takes_a_call(self, incoming: Any = BRIEF) -> str:
        await self.connected(incoming)
        self.shows("c7", "ringing")
        return await self.is_on()

    async def is_on(self, calls: int = 1) -> str:
        shown = await asyncio.wait_for(self.small.state("on"), 30)
        await self.until(lambda: len(self.made.stt) == calls)
        await asyncio.sleep(0.5)
        return shown["id"]

    async def dialed(self, brief: Any = BRIEF) -> str:
        await self.connected(None)
        status, shown = await self.small.dials(brief, NUMBER)
        self.assertEqual(status, 202)
        return shown["id"]

    async def ended(self, why: str, seconds: float = 30) -> dict[str, Any]:
        ended = await asyncio.wait_for(self.small.state("ended"), seconds)
        self.assertEqual(ended["why"], why)
        return ended

    @property
    def stt(self) -> FakeStt:
        return self.made.stt[-1]

    @property
    def tts(self) -> FakeTts:
        return self.made.tts[-1]

    def caller_hangs_up(self, call: str = "c7") -> None:
        self.shows(call, "ended", cause="remote", ms=900)
