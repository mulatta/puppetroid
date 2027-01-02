import asyncio
import threading
import time
import unittest
from unittest.mock import patch

from call.resident import Resident
from fakehermes import Adapter
from support import PhoneCase, soon

CALLER = "+821000000001"
ACCOUNT = "Lee wants a call back."


class Note(PhoneCase):
    async def is_answered_and_told(self):
        await soon(self.voice.comes_in(CALLER))
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        await self.accounts(ACCOUNT)
        message = await self.message()
        for told in (CALLER, ACCOUNT, "The caller hung up."):
            self.assertIn(told, message)

    async def cannot_be_read(self, failure):
        await self.stops()
        with patch.object(self.state, "get", side_effect=failure):
            await self.starts()
            await self.is_answered_and_told()

    async def test_a_note_that_the_system_cannot_read_stops_no_call(self):
        await self.cannot_be_read(OSError("invented"))

    async def test_a_note_that_the_store_cannot_read_stops_no_call(self):
        await self.cannot_be_read(RuntimeError("invented"))

    async def test_a_note_that_cannot_be_written_stops_no_call(self):
        with patch.object(self.state, "set", side_effect=OSError("invented")):
            for _ in range(2):
                await self.is_answered_and_told()

    async def test_a_note_that_cannot_be_written_at_the_stop_still_lets_the_line_go(
        self,
    ):
        with (
            patch.object(self.state, "set", side_effect=OSError("invented")),
            self.assertLogs("call", "ERROR") as logs,
        ):
            await self.voice.goes_unanswered("missed")
            await self.message()
            await self.stops()
        self.assertIn("at the stop", logs.output[-1])
        self.assertIsNone(self.voice._stream)
        await self.starts()

    async def test_a_write_that_waits_at_the_stop_does_not_undo_the_last_one(self):
        saves, waited = Resident._saves, threading.Event()

        def late(resident, turn, noted):
            if not waited.is_set():
                waited.set()
                time.sleep(0.3)
            saves(resident, turn, noted)

        with patch.object(Resident, "_saves", late):
            await self.voice.goes_unanswered("missed")
            await self.message()
            await self.stops()
            await asyncio.sleep(0.5)
        self.assertEqual(self.state.get("incoming")["calls"], {})
        await self.starts()
        await self.voice.is_heard()
        await self.nothing_more()

    async def test_a_call_that_ended_does_not_hold_the_place_of_the_note_back(self):
        self.owner.failures = ["invented"] * 9
        with patch("call.resident.AGAIN_S", ()), self.assertLogs("call", "ERROR"):
            await self.voice.goes_unanswered("missed")
            await self.voice.is_heard()
            await asyncio.sleep(0.2)
        noted = self.state.get("incoming")
        [call] = noted["calls"].values()
        self.assertIsNotNone(call["unsent"])
        self.assertGreater(noted["after"], call["since"])


class Recalled(PhoneCase):
    async def test_the_words_reach_the_chat_when_no_session_writes_the_account(self):
        await self.voice.comes_in(CALLER)
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        await soon(self.gateway.turns.get())
        await self.stops()
        self.gateway.refuses = True
        await self.starts()
        message = await self.message()
        for told in (CALLER, "The caller hung up.", "> This is Lee."):
            self.assertIn(told, message)
        await self.nothing_more()


class Logged(PhoneCase):
    async def fails_after_the_call(self):
        await self.voice.comes_in(CALLER)
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        with (
            patch("call.resident.AGAIN_S", ()),
            self.assertLogs("call", "ERROR") as logs,
        ):
            await self.accounts(ACCOUNT)
            await asyncio.sleep(0.2)
        [line] = logs.output
        return line

    async def test_a_failure_of_the_platform_itself_is_logged_by_its_name_only(self):
        async def fails(config, chat_id, message, *, thread_id=None):
            raise RuntimeError("cannot send: Lee wants")

        self.owner.entry.standalone_sender_fn = fails
        line = await self.fails_after_the_call()
        self.assertIn("RuntimeError", line)
        self.assertNotIn("Lee wants", line)

    async def test_an_account_that_cannot_be_cut_is_logged_without_its_words(self):
        def fails(content, length):
            raise ValueError(content)

        self.owner.entry.max_message_length = 10
        with patch.object(Adapter, "truncate_message", fails):
            line = await self.fails_after_the_call()
        self.assertIn("ValueError", line)
        self.assertNotIn(ACCOUNT, line)
        self.assertNotIn(CALLER, line)


if __name__ == "__main__":
    unittest.main()
