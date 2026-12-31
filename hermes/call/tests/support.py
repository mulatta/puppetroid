import asyncio
import tempfile
import unittest
from pathlib import Path

from call import register
from fakehermes import ATTACH, ENVIRONMENT, Context, Gateway
from fakevoice import Voice

SETTINGS = {
    "socket": "/invented/voice",
    "speech": {
        "kind": "cascade",
        "language": "en",
        "stt": {"vendor": "ears", "name": "ears-1"},
        "tts": {
            "vendor": "mouth",
            "name": "mouth-1",
            "voice": {"kind": "preset", "name": "calm"},
        },
    },
    "keys": {"ears": "EARS_KEY", "mouth": "MOUTH_KEY"},
    "confirm": "Dial {number} for {purpose}? {first}",
    "goodbye": "Goodbye.",
}
NUMBER = "+15550100"
PURPOSE = "a table for two"
FIRST = "Good evening, a table please."


class CallCase(unittest.IsolatedAsyncioTestCase):
    profile = None

    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.socket = Path(folder.name) / "voice"
        ENVIRONMENT.update(EARS_KEY="ears-key", MOUTH_KEY="mouth-key")
        self.addCleanup(ENVIRONMENT.clear)
        self.addCleanup(ATTACH.clear)
        self.voice, self.gateway = Voice(), Gateway()
        await self.voice.start(str(self.socket), self.addAsyncCleanup)
        await self.gateway.start(self.addAsyncCleanup)
        self.chat = Context(
            {**SETTINGS, "profile": self.profile, "socket": str(self.socket)}
        )
        register(self.chat)
        self.is_told = False

    async def asyncTearDown(self):
        if self.voice.dialed and not self.is_told:
            await self.voice.ended("hung_up")
            await self.result()
        self.assertEqual(self.voice.misfits, [])

    async def place(self):
        return await self.chat.call(
            "call_place", number=NUMBER, purpose=PURPOSE, first=FIRST
        )

    async def asks(self, text, starts=True):
        await self.voice.asks(text)
        turn = await soon(self.gateway.turns.get())
        if starts:
            await turn.starts()
        return turn

    async def result(self):
        self.is_told = True
        return await soon(self.chat.results.get())


async def soon(awaited):
    async with asyncio.timeout(20):
        return await awaited
