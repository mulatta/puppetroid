import asyncio
import unittest
from unittest.mock import patch

from call import register
from call.resident import Resident
from fakehermes import Context
from fakevoice import Voice
from support import FIRST, NUMBER, PURPOSE, PhoneCase, soon

CALLER = "+821000000001"
ACCOUNT = " ".join(["Lee wants a call back."] * 12)


class Cut(PhoneCase):
    async def pieces(self):
        await self.voice.comes_in(CALLER)
        await self.asks("This is Lee.")
        await self.voice.ended("hung_up")
        await self.accounts(ACCOUNT)
        pieces = [await self.message()]
        while ACCOUNT not in "".join(pieces):
            pieces.append(await self.message())
        return pieces

    async def test_a_long_account_is_cut_into_pieces_of_the_length_of_the_platform(
        self,
    ):
        self.owner.entry.max_message_length = 100
        pieces = await self.pieces()
        self.assertGreater(len(pieces), 1)
        self.assertLessEqual(max(map(len, pieces)), 100)

    async def test_the_length_without_a_turn_goes_before_the_common_one(self):
        self.owner.entry.max_message_length = 4000
        self.owner.entry.standalone_max_message_length = 100
        pieces = await self.pieces()
        self.assertGreater(len(pieces), 1)
        self.assertLessEqual(max(map(len, pieces)), 100)


class Refused(PhoneCase):
    async def refused(self):
        await self.stops()
        self.chat = Context(self.settings, self.state)
        register(self.chat)
        self.adapter = self.chat.platforms["puppetroid-call"](None)
        with self.assertLogs("call", "ERROR") as logs:
            self.assertFalse(await self.adapter.connect())
        return logs.output[0]

    async def test_a_platform_that_sends_nothing_without_a_turn_is_refused(self):
        self.owner.entry.standalone_sender_fn = None
        self.assertIn("invented sends nothing without a turn", await self.refused())

    async def test_a_platform_that_is_disabled_is_refused(self):
        self.owner.config.enabled = False
        self.assertIn("invented is not set up", await self.refused())


class Sent(PhoneCase):
    async def test_a_send_that_reports_no_success_counts_as_not_sent(self):
        told = asyncio.Queue()
        replies = [{"success": False}, {"success": True, "message_id": "1"}]

        async def sends(config, chat_id, message, *, thread_id=None):
            told.put_nowait(message)
            return replies.pop(0)

        self.owner.entry.standalone_sender_fn = sends
        with patch("call.resident.AGAIN_S", ()):
            with self.assertLogs("call", "ERROR") as logs:
                await self.voice.goes_unanswered("missed", None, CALLER)
                first = await soon(told.get())
            self.assertIn("the platform gave no reason", logs.output[0])
            await self.stops()
            await self.starts()
            self.assertEqual(await soon(told.get()), first)


class Elsewhere(PhoneCase):
    async def test_a_profile_with_another_voice_program_dials_there(self):
        there, socket = Voice(), self.socket.with_name("other")
        await there.start(str(socket), self.addAsyncCleanup)
        settings = {k: v for k, v in self.settings.items() if k != "incoming"}
        other = Context(settings | {"socket": str(socket)})
        register(other)
        args = {"number": NUMBER, "purpose": PURPOSE, "first": FIRST}
        self.assertEqual(await other.call("call_place", **args), {"status": "dialing"})
        self.assertIsNone(self.voice.dialed)
        self.assertEqual(there.dialed["number"], NUMBER)
        await there.ended("hung_up")
        await soon(other.results.get())
        self.assertEqual(there.misfits, [])


class Failed(PhoneCase):
    async def test_answering_that_fails_is_logged(self):
        async def fails(resident):
            raise RuntimeError("invented")

        await self.stops()
        with (
            patch.object(Resident, "run", fails),
            self.assertLogs("call", "ERROR") as logs,
        ):
            await self.starts()
            for _ in range(100):
                if logs.output:
                    break
                await asyncio.sleep(0.01)
        self.assertIn("answers no calls any more: RuntimeError", logs.output[0])


if __name__ == "__main__":
    unittest.main()
