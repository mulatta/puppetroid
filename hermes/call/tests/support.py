import asyncio
import tempfile
import unittest
from pathlib import Path

from call import register
from fakehermes import ATTACH, CHATS, ENVIRONMENT, Chats, Context, Gateway, State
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
INCOMING = {
    "first": "Good morning, this is the phone of Kim.",
    "purpose": "Take a message for Kim.",
    "chat": {"platform": "invented", "chat_id": "me"},
}
NUMBER = "+15550100"
PURPOSE = "a table for two"
FIRST = "Good evening, a table please."


class VoiceCase(unittest.IsolatedAsyncioTestCase):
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

    async def asks(self, text, starts=True):
        await self.voice.asks(text)
        turn = await soon(self.gateway.turns.get())
        if starts:
            await turn.starts()
        return turn


class CallCase(VoiceCase):
    profile = None

    async def asyncSetUp(self):
        await super().asyncSetUp()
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

    async def result(self):
        self.is_told = True
        return await soon(self.chat.results.get())


class PhoneCase(VoiceCase):
    toolsets = ()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.owner = CHATS["invented"] = Chats()
        self.addCleanup(CHATS.clear)
        self.settings = SETTINGS | {
            "socket": str(self.socket),
            "profile": "phone",
            "incoming": INCOMING,
            "toolsets": list(self.toolsets),
        }
        self.state = State()
        await self.starts()

    async def asyncTearDown(self):
        await self.stops()
        self.assertEqual(self.voice.misfits, [])

    async def starts(self, settings=None):
        self.chat = Context(settings or self.settings, self.state)
        register(self.chat)
        self.adapter = self.chat.platforms["puppetroid-call"](None)
        self.assertTrue(await self.adapter.connect())

    async def stops(self):
        await self.adapter.disconnect()

    async def answers(self, turn, text):
        await turn.writes(text)
        await turn.completes(text)
        await soon(self.voice.answered())
        await self.voice.hears()

    async def accounts(self, text, status="complete"):
        turn = await soon(self.gateway.turns.get())
        await turn.starts()
        await turn.writes(text)
        await turn.completes(text, status)
        return turn

    async def message(self):
        chat, text = await soon(self.owner.sent.get())
        self.assertEqual(chat, "me")
        return text

    async def nothing_more(self):
        await asyncio.sleep(0.5)
        self.assertTrue(self.owner.sent.empty())
        self.assertTrue(self.gateway.turns.empty())
        self.assertTrue(self.chat.results.empty())


async def soon(awaited):
    async with asyncio.timeout(20):
        return await awaited
