import unittest

from fakehermes import ATTACH, ENVIRONMENT
from support import FIRST, NUMBER, PURPOSE, SETTINGS, CallCase, soon


class Talk(CallCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertEqual(await self.place(), {"status": "dialing"})

    async def test_the_model_talks_hangs_up_and_the_chat_gets_the_record(self):
        await self.voice.picks_up()
        [session] = self.gateway.sessions
        self.assertEqual(self.gateway.home, "/invented/home")
        self.assertEqual(session["toolsets"], [self.chat.toolsets["call_end"][0]])
        prompt = session["client_env"]["HERMES_EPHEMERAL_SYSTEM_PROMPT"]
        for told in (NUMBER, PURPOSE, FIRST):
            self.assertIn(told, prompt)
        self.assertEqual(self.voice.keys, {"ears": "ears-key", "mouth": "mouth-key"})
        self.assertEqual(self.voice.dialed["number"], NUMBER)
        brief = self.voice.dialed["brief"]
        self.assertEqual(brief["model"], SETTINGS["speech"])
        self.assertEqual(brief["goodbye"], "Goodbye.")
        self.assertEqual(brief["first"], FIRST)
        self.assertEqual(brief["patience"]["first_ms"], 1000)

        turn = await self.asks("Hello?")
        self.assertEqual(turn.text, "Hello?")
        await turn.writes("Two at ", "seven 🙂, ", "please.")
        await turn.uses("call_end")
        await turn.writes("Nobody hears this.")
        await turn.completes()
        said = await soon(self.voice.answered())
        self.assertEqual(said, "Two at seven 🙂, please.")
        await soon(self.voice.hung_up.wait())
        await self.voice.hears()
        await self.voice.ended("agent")

        chat, result = await self.result()
        self.assertEqual(chat, "chat-1")
        for told in (
            NUMBER,
            PURPOSE,
            ": agent \n",
            "\nperson: Hello?\nagent: Two at seven 🙂, please.\n",
        ):
            self.assertIn(told, result)

    async def test_the_model_learns_what_the_first_sentence_answered(self):
        await self.voice.picks_up()
        await self.voice.is_greeted("Hello?")
        await self.voice.hears()
        self.assertEqual((await self.asks("Who is this?")).text, "Hello?\nWho is this?")

    async def test_the_model_learns_how_much_of_the_first_sentence_was_heard(self):
        await self.voice.picks_up()
        await self.voice.hears("Good", whole=False)
        turn = await self.asks("Hello?")
        self.assertRegex(turn.text, r'"Good".*\nHello\?$')

    async def test_what_the_person_says_runs_no_command_and_reads_no_file(self):
        turn = await self.asks(" /new @file:notes")
        self.assertEqual(turn.text, "\uff0fnew \uff20file:notes")

    async def test_an_interruption_stops_the_turn_and_the_model_learns_what_was_heard(
        self,
    ):
        turn = await self.asks("Hello?")
        await turn.writes("Two at seven, please.")
        await soon(self.voice.said_so_far("Two at seven, please."))
        await self.voice.hears("Two at", whole=False)
        await soon(turn.interrupted.wait())
        following = await self.asks("Who is this?")
        self.assertRegex(following.text, r'"Two at".*\nWho is this\?$')

    async def test_words_that_the_model_never_answered_come_again(self):
        turn = await self.asks("Hello?", starts=False)
        await self.voice.hears("", whole=False)
        await turn.starts()
        await soon(turn.interrupted.wait())
        following = await self.asks("Anyone there?")
        self.assertEqual(following.text, "Hello?\nAnyone there?")
        await following.completes()
        await soon(self.voice.answered())
        await self.voice.hears()
        self.assertEqual((await self.asks("Well?")).text, "Well?")

    async def test_another_tool_lets_the_words_before_it_be_heard(self):
        turn = await self.asks("Is eight fine?")
        await turn.writes("One moment.")
        await turn.uses("calendar")
        self.assertEqual(await soon(self.voice.paused()), "One moment.")
        await turn.writes(" Eight is fine.")
        await turn.completes()
        said = await soon(self.voice.answered())
        self.assertEqual(said, "One moment. Eight is fine.")
        self.assertFalse(self.voice.hung_up.is_set())

    async def test_an_answer_ends_where_a_piece_of_it_was_lost(self):
        turn = await self.asks("Hello?")
        await turn.writes("Two at seven. ")
        turn.loses("Not on ")
        await turn.writes("Monday.")
        await turn.completes()
        self.assertEqual(await soon(self.voice.answered()), "Two at seven. ")
        await self.voice.hears()
        following = await self.asks("Fine.")
        self.assertRegex(following.text, r'"Two at seven\. ".*\nFine\.$')

    async def test_the_person_hangs_up_during_an_answer(self):
        turn = await self.asks("Hello?")
        await turn.writes("Two at seven")
        await self.voice.ended("hung_up")
        await soon(turn.interrupted.wait())
        _, result = await self.result()
        self.assertIn(": hung_up ", result)

    async def test_the_call_was_not_placed(self):
        await self.voice.ended("not_placed", "not_allowed")
        _, result = await self.result()
        self.assertIn(": not_placed not_allowed", result)

    async def test_the_voice_program_goes_away(self):
        await self.voice.breaks()
        _, result = await self.result()
        self.assertIn(": lost ", result)

    async def test_the_gateway_closes_the_connection(self):
        await self.gateway.socket.close()
        await soon(self.voice.hung_up.wait())
        await self.voice.ended("agent")
        _, result = await self.result()
        self.assertIn(": lost ", result)


class OtherProfile(CallCase):
    profile = "phone"

    async def test_the_session_of_the_call_is_one_of_the_profile(self):
        self.assertEqual(await self.place(), {"status": "dialing"})
        self.assertEqual(self.gateway.home, "/invented/profiles/phone")
        await self.voice.picks_up()
        await self.voice.ended("hung_up")
        chat, _ = await self.result()
        self.assertEqual(chat, "chat-1")


class Number(CallCase):
    async def test_the_number_that_was_shown_is_dialed(self):
        told = await self.chat.call(
            "call_place", number="+1 (555) 0100", purpose=PURPOSE, first=FIRST
        )
        self.assertEqual(told, {"status": "dialing"})
        self.assertEqual(self.voice.dialed["number"], NUMBER)


class NoCall(CallCase):
    async def refused(self):
        told = await self.place()
        self.assertIsNone(self.voice.dialed)
        self.assertTrue(self.chat.results.empty())
        return told["error"]

    async def test_another_call_is_on(self):
        self.voice.refusal = "/v1/agent", "taken"
        self.assertIn("taken", await self.refused())

    async def test_the_voice_program_does_not_dial(self):
        self.voice.refusal = "/v1/dials", "unavailable"
        self.assertIn("unavailable", await self.refused())

    async def test_the_voice_program_is_not_there(self):
        self.socket.unlink()
        self.assertIn(str(self.socket), await self.refused())

    async def test_the_gateway_takes_no_client(self):
        ATTACH.clear()
        ATTACH["message"] = "gateway stopped: not ready"
        self.assertIn("gateway stopped", await self.refused())

    async def test_a_key_is_missing(self):
        del ENVIRONMENT["MOUTH_KEY"]
        self.assertIn("MOUTH_KEY", await self.refused())


if __name__ == "__main__":
    unittest.main()
