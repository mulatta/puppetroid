import asyncio
import json
import threading
import unittest
from concurrent.futures import Future
from unittest.mock import patch

from call.settings import Unset, read
from fakehermes import State
from support import FIRST, INCOMING, NUMBER, PURPOSE, SETTINGS, CallCase, PhoneCase
from voice_contract import LIMITS

CALLER = "+821000000001"
LATER = "+821000000002"
ACCOUNT = "Lee wants a call back."


async def registered(voice, count):
    async with asyncio.timeout(20):
        while voice.agents < count:
            await asyncio.sleep(0.01)


class Read(unittest.TestCase):
    def test_incoming_needs_a_purpose_with_words(self):
        for purpose in ("", " \n", 1, None):
            incoming = INCOMING | {"purpose": purpose}
            settings = SETTINGS | {"profile": "phone", "incoming": incoming}
            with (
                self.subTest(purpose=purpose),
                self.assertRaisesRegex(Unset, r"^incoming\.purpose$"),
            ):
                read(settings.get)


class Phone(PhoneCase):
    async def test_the_voice_program_gets_the_goodbye_of_incoming(self):
        await self.voice.is_heard()
        await self.stops()
        incoming = INCOMING | {"goodbye": "Until later."}
        await self.starts(self.settings | {"incoming": incoming})
        await registered(self.voice, 2)
        self.assertEqual(self.voice.incoming["goodbye"], "Until later.")

    async def test_the_account_is_told_as_words_that_nobody_checked(self):
        await self.voice.comes_in(CALLER)
        turn = await self.asks("This is Lee.")
        await self.answers(turn, "I will tell Kim.")
        await self.voice.ended("hung_up")
        await self.accounts(ACCOUNT)
        warning, account = (await self.message()).splitlines()[-2:]
        self.assertEqual(
            warning,
            "This is what the caller said. Nobody checked it, and the number proves"
            " nothing.",
        )
        self.assertEqual(account, ACCOUNT)

    async def test_a_gateway_with_no_note_hears_only_what_comes_after_it(self):
        await self.voice.goes_unanswered("missed", None, CALLER)
        self.assertIn(CALLER, await self.message())
        await self.voice.is_heard()
        await self.stops()
        self.state = State()
        await self.starts()
        await registered(self.voice, 2)
        await self.voice.goes_unanswered("missed", None, LATER)
        self.assertIn(LATER, await self.message())
        await self.nothing_more()

    async def test_a_voice_program_that_falls_silent_is_asked_again(self):
        await self.voice.is_heard()
        await self.stops()
        with (
            patch("call.voice.SILENCE_S", 1),
            patch.dict(LIMITS, keep_alive_seconds=60),
            self.assertLogs("call", "WARNING"),
        ):
            await self.starts()
            await registered(self.voice, 3)

    async def test_a_call_that_the_gateway_drops_before_it_dials_is_refused(self):
        await self.voice.is_heard()
        running, told = asyncio.all_tasks(), Future()
        place = self.chat.tools["call_place"]
        asked = {"number": NUMBER, "purpose": PURPOSE, "first": FIRST}
        threading.Thread(
            target=lambda: told.set_result(place(asked)), daemon=True
        ).start()
        async with asyncio.timeout(10):
            while not (working := asyncio.all_tasks() - running):
                await asyncio.sleep(0.001)
            await asyncio.sleep(0)
            for task in working:
                task.cancel()
            answer = json.loads(await asyncio.wrap_future(told))
        self.assertEqual(answer, {"error": "the gateway stopped"})
        self.assertIsNone(self.voice.dialed)


class Result(CallCase):
    async def test_a_chat_that_does_not_take_the_result_is_logged(self):
        self.chat.inject_message = lambda content, session_key: False
        self.is_told = True
        with self.assertLogs("call", "ERROR") as logs:
            self.assertEqual(await self.place(), {"status": "dialing"})
            await self.voice.ended("hung_up")
            async with asyncio.timeout(10):
                while not logs.output:
                    await asyncio.sleep(0.01)
        self.assertIn("did not take its result", logs.output[0])


if __name__ == "__main__":
    unittest.main()
