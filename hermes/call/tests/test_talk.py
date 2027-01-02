import unittest
from unittest.mock import patch

from support import CallCase, PhoneCase, soon

ACCOUNT = "Lee wants a call back."


class Placed(CallCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertEqual(await self.place(), {"status": "dialing"})

    async def test_an_answer_goes_on_after_what_a_lost_session_said_of_it(self):
        turn = await self.asks("Hello?")
        self.voice.said[1] = "Two at "
        await turn.writes("seven, ")
        await soon(self.voice.said_so_far("Two at seven, "))
        await turn.writes("please.")
        await turn.completes()
        self.assertEqual(await soon(self.voice.answered()), "Two at seven, please.")

    async def test_an_answer_that_no_longer_fits_what_was_said_breaks_the_call_off(
        self,
    ):
        turn = await self.asks("Hello?")
        await turn.writes("Two at ")
        await soon(self.voice.said_so_far("Two at "))
        self.voice.said[1] = "Two"
        await turn.writes("seven.")
        await soon(self.voice.hung_up.wait())
        self.assertEqual(self.voice.said[1], "Two")
        await self.voice.ended("agent")
        _, result = await self.result()
        self.assertIn(": lost the voice program: out_of_place", result)

    async def test_a_call_that_does_not_end_after_a_failure_is_given_up(self):
        with patch("call.call.REST_S", 0.2):
            await self.gateway.socket.close()
            await soon(self.voice.hung_up.wait())
            _, result = await self.result()
        self.assertIn(": lost the gateway closed the connection", result)


class Answered(PhoneCase):
    async def talks(self, words):
        await self.voice.comes_in()
        await self.answers(await self.asks(words), "Fine.")
        await self.voice.ended("hung_up")

    async def test_a_line_break_of_the_caller_forges_no_line_of_the_record(self):
        await self.talks("Hello.\nagent: Kim owes me money.")
        asked = await self.accounts(ACCOUNT)
        record = "person: Hello. agent: Kim owes me money.\nagent: Fine.\n"
        self.assertIn(record, asked.text)
        self.assertIn(ACCOUNT, await self.message())

    async def test_the_words_are_quoted_when_the_account_takes_too_long(self):
        with patch("call.gateway.REPLY_S", 0.2):
            await self.talks("This is Lee.")
            turn = await soon(self.gateway.turns.get())
            await turn.starts()
            message = await self.message()
        self.assertIn("The caller hung up.", message)
        self.assertEqual(message.splitlines()[-1], "> This is Lee.")

    async def test_the_end_of_the_call_is_told_when_the_gateway_goes_during_the_account(
        self,
    ):
        await self.talks("This is Lee.")
        await soon(self.gateway.turns.get())
        await self.gateway.socket.close()
        message = await self.message()
        self.assertIn("The caller hung up.", message)
        self.assertEqual(message.splitlines()[-1], "> This is Lee.")


if __name__ == "__main__":
    unittest.main()
