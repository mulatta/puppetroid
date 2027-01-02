import asyncio
from unittest.mock import patch

from call.line import IN_A_CALL, Feed, Line
from call.settings import read
from fakevoice import Voice
from support import FIRST, INCOMING, NUMBER, SETTINGS, VoiceCase, soon

CALLER = "+821000000001"
KEYS = {"ears": "ears-key", "mouth": "mouth-key"}


class Slow(Voice):
    def __init__(self):
        super().__init__()
        self.asked = asyncio.Event()
        self.rings, self.answers = asyncio.Event(), asyncio.Event()
        self.rings.set()
        self.answers.set()

    async def _dials(self, request, body):
        self.asked.set()
        await self.rings.wait()
        told = await super()._dials(request, body)
        await self.answers.wait()
        return told


class LineCase(VoiceCase):
    async def asyncSetUp(self):
        with patch("support.Voice", Slow):
            await super().asyncSetUp()
        settings = read((SETTINGS | {"socket": str(self.socket)}).get)
        self.brief, self.feed = settings.brief(FIRST), None
        self.line = Line(
            settings.socket,
            KEYS,
            settings.brief(INCOMING["first"]),
            lambda told: self.feed,
        )
        staying = asyncio.create_task(self.line.stay())
        self.addAsyncCleanup(asyncio.gather, staying, return_exceptions=True)
        self.addCleanup(staying.cancel)
        await soon(self.line.arrives())

    async def asyncTearDown(self):
        self.assertEqual(self.voice.misfits, [])

    async def dial(self, key="key-1"):
        return await soon(self.line.dial(key, NUMBER, self.brief))

    def dials(self, key="key-1"):
        dialing = asyncio.create_task(self.dial(key))
        self.addCleanup(dialing.cancel)
        return dialing

    async def reads(self, seq):
        async with asyncio.timeout(20):
            while self.line.place.after < seq:
                await asyncio.sleep(0.01)


class Free(LineCase):
    async def test_a_call_that_ended_makes_room_for_the_next(self):
        first, feed = await self.dial()
        await self.voice.ended("hung_up")
        await self.reads(2)
        self.assertEqual(feed.ended["why"], "hung_up")

        second, _ = await self.dial("key-2")
        self.assertNotEqual(second, first)
        self.assertEqual(self.voice.dialed["client_key"], "key-2")

    async def test_a_refused_dial_makes_room_for_the_next(self):
        self.voice.refusal = "/v1/dials", "busy"
        with self.assertRaisesRegex(ConnectionError, "busy"):
            await self.dial()
        self.voice.refusal = None

        id, _ = await self.dial("key-2")
        self.assertEqual(id, self.voice.call)

    async def test_a_call_that_ended_before_the_dial_was_answered_makes_room(self):
        self.voice.answers.clear()
        dialing = self.dials()
        await self.reads(1)
        await self.voice.ended("hung_up")
        await self.reads(2)
        self.voice.answers.set()
        first, feed = await soon(dialing)
        self.assertEqual(feed.ended["why"], "hung_up")

        second, _ = await self.dial("key-2")
        self.assertNotEqual(second, first)


class Busy(LineCase):
    async def test_a_dial_in_flight_keeps_the_line(self):
        self.voice.rings.clear()
        dialing = self.dials()
        await soon(self.voice.asked.wait())
        with self.assertRaisesRegex(ConnectionError, IN_A_CALL):
            self.line.takes_a_call()
        self.voice.rings.set()

        id, _ = await soon(dialing)
        self.assertEqual(id, self.voice.call)

    async def test_a_dial_during_an_incoming_call_never_reaches_the_voice(self):
        self.feed = Feed()
        await self.voice.comes_in(CALLER)
        await self.reads(2)
        with self.assertRaisesRegex(ConnectionError, IN_A_CALL):
            await self.dial()
        self.assertFalse(self.voice.asked.is_set())


class HungUp(LineCase):
    async def test_an_incoming_call_nobody_takes_is_hung_up(self):
        await self.voice.comes_in(CALLER)
        await self.reads(2)
        self.assertTrue(self.voice.hung_up.is_set())
        self.line.takes_a_call()

    async def test_a_dial_that_was_broken_off_is_hung_up(self):
        self.voice.answers.clear()
        dialing = self.dials()
        await self.reads(1)
        dialing.cancel()
        await asyncio.wait([dialing], timeout=20)
        self.assertTrue(dialing.cancelled())
        self.assertTrue(self.voice.hung_up.is_set())
        self.line.takes_a_call()
