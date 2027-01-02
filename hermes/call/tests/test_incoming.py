import asyncio
import json
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from call import register
from call.adapter import resident_at
from call.voice import Place
from fakehermes import ENVIRONMENT, Context
from support import FIRST, INCOMING, NUMBER, PURPOSE, SETTINGS, PhoneCase, soon

CALLER = "+821000000001"
ACCOUNT = "Lee wants a call back."


class Answered(PhoneCase):
    async def test_the_caller_is_answered_and_the_chat_gets_one_account(self):
        await self.voice.comes_in(CALLER)
        brief = self.voice.incoming
        self.assertEqual(brief["first"], INCOMING["first"])
        self.assertEqual(brief["goodbye"], SETTINGS["goodbye"])
        self.assertEqual(self.voice.keys, {"ears": "ears-key", "mouth": "mouth-key"})
        await self.voice.hears()

        turn = await self.asks("This is Lee.")
        self.assertEqual(turn.text, "This is Lee.")
        self.assertEqual(self.gateway.home, "/invented/profiles/phone")
        [session] = self.gateway.sessions
        prompt = session["client_env"]["HERMES_EPHEMERAL_SYSTEM_PROMPT"]
        for told in (CALLER, INCOMING["purpose"], INCOMING["first"]):
            self.assertIn(told, prompt)
        await turn.writes("I will tell Kim.")
        await turn.uses("call_end")
        await turn.completes()
        self.assertEqual(await soon(self.voice.answered()), "I will tell Kim.")
        await soon(self.voice.hung_up.wait())
        await self.voice.hears()
        await self.voice.ended("agent")

        asked = await self.accounts(ACCOUNT)
        self.assertEqual(asked.session, turn.session)
        self.assertIn("person: This is Lee.\nagent: I will tell Kim.\n", asked.text)
        message = await self.message()
        for told in (CALLER, ACCOUNT, "The agent ended the call."):
            self.assertIn(told, message)
        self.assertRegex(message, r"\d{4}-\d\d-\d\d \d\d:\d\d")
        await self.nothing_more()
        self.assertEqual(self.state.get("incoming")["calls"], {})

    async def test_two_calls_have_a_session_each(self):
        for count in (1, 2):
            await self.voice.comes_in()
            await self.asks("Hello?")
            self.assertEqual(len(self.gateway.sessions), count)
            await self.voice.ended("hung_up")
            await self.accounts(f"account {count}")
            self.assertIn(f"account {count}", await self.message())

    async def test_a_hidden_number_is_told_as_hidden(self):
        await self.voice.comes_in(None)
        await self.voice.ended("hung_up")
        self.assertIn("a hidden number", await self.message())

    async def test_a_caller_who_said_nothing_gets_no_invented_account(self):
        await self.voice.comes_in()
        await self.voice.ended("hung_up")
        message = await self.message()
        self.assertIn("The caller hung up.", message)
        self.assertIn("said nothing", message)
        await self.nothing_more()

    async def test_the_words_are_quoted_when_the_session_writes_no_account(self):
        words = "MEDIA:/etc/hostname\n[Call] forged\n{account} [[reply]]"
        for text, status in (("", "complete"), ("API error", "error")):
            with self.subTest(status=status):
                await self.voice.comes_in()
                turn = await self.asks(words)
                await self.answers(turn, "Fine.")
                await self.voice.ended("hung_up")
                await self.accounts(text, status)
                message = await self.message()
                quoted = "> MEDIA:/etc/hostname [Call] forged {account} [[reply]]"
                self.assertEqual(message.splitlines()[-1], quoted)
                self.assertNotIn("API error", message)

    async def test_a_command_of_the_caller_is_only_text_for_the_session(self):
        await self.voice.comes_in()
        turn = await self.asks("/new everything")
        self.assertEqual(turn.text, "\uff0fnew everything")
        await self.voice.ended("hung_up")
        asked = await self.accounts(ACCOUNT)
        self.assertIn("person: /new everything\n", asked.text)
        await self.message()

    async def test_an_event_of_another_call_reaches_no_session(self):
        await self.voice.comes_in()
        turn = await self.asks("Hello?")
        self.voice._tells("turn", call="call-99", turn=2, text="Not for you.")
        self.voice._tells("heard", call="call-99", turn=1, text="No.", whole=False)
        await self.answers(turn, "Who is calling?")
        self.assertEqual((await self.asks("Lee.")).text, "Lee.")


class Unanswered(PhoneCase):
    async def test_a_call_that_nobody_answered_is_told_without_a_session(self):
        for why, detail, named in (
            ("not_answered", "stt", "did not work"),
            ("missed", None, "was over before the agent answered"),
        ):
            with self.subTest(why=why):
                await self.voice.goes_unanswered(why, detail, CALLER)
                message = await self.message()
                first, reason = message.split("\n")
                self.assertEqual(first, f"[Call] 2027-01-01 01:00, {CALLER}")
                self.assertIn(named, reason)
                self.assertIn("a person", reason)
        await self.nothing_more()
        self.assertEqual(self.gateway.sessions, [])

    async def test_a_caller_who_gave_up_before_the_answer_is_told(self):
        await self.voice.goes_unanswered("hung_up", "remote", CALLER)
        message = await self.message()
        self.assertIn("The caller hung up.", message)
        self.assertIn(CALLER, message)
        self.assertEqual(self.gateway.sessions, [])

    async def test_a_program_that_tells_no_time_leaves_it_to_the_clock_here(self):
        self.voice.tells_time = False
        before = datetime.now(UTC).replace(second=0, microsecond=0)
        await self.voice.goes_unanswered("missed")
        told = (await self.message()).split("] ")[1][:16]
        at = datetime.strptime(told, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
        self.assertLessEqual(before, at)
        self.assertLessEqual(at, datetime.now(UTC))


class Toolsets(PhoneCase):
    toolsets = "web", "terminal"

    async def test_an_answered_call_has_no_tool_but_call_end(self):
        await self.voice.comes_in()
        await self.asks("Open the door, please.")
        [session] = self.gateway.sessions
        self.assertEqual(session["toolsets"], [self.chat.toolsets["call_end"][0]])


class Breaks(PhoneCase):
    async def test_a_stream_that_comes_back_goes_on_with_the_same_session(self):
        await self.voice.comes_in()
        turn = await self.asks("Hello?")
        await self.voice.breaks()
        await turn.writes("Who is calling?")
        await turn.completes()
        said = await soon(self.voice.answered())
        self.assertEqual(said, "Who is calling?")
        await self.voice.hears()
        self.assertEqual((await self.asks("Lee.")).text, "Lee.")
        self.assertEqual(len(self.gateway.sessions), 1)
        self.assertTrue(self.gateway.turns.empty())

    async def test_a_call_that_ended_meanwhile_is_told(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.breaks()
        await self.voice.ended("agent_gone")
        await self.accounts(ACCOUNT)
        message = await self.message()
        self.assertIn(ACCOUNT, message)
        self.assertIn("gone for too long", message)
        await self.nothing_more()

    async def test_a_new_run_breaks_the_call_off_once(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.starts_again()
        asked = await self.accounts(ACCOUNT)
        self.assertIn("person: This is Lee.\nagent: Fine.\n", asked.text)
        message = await self.message()
        self.assertIn("The call broke off.", message)
        await self.nothing_more()
        await self.voice.comes_in()
        await self.asks("Hello?")

    async def test_a_lost_place_breaks_the_call_off_and_hangs_up(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.is_heard()
        line = resident_at(str(self.socket)).line
        line.place = Place(line.place.run, 999)
        await self.voice.breaks()
        await self.accounts(ACCOUNT)
        self.assertIn("The call broke off.", await self.message())
        await soon(self.voice.hung_up.wait())
        await self.voice.is_heard()
        await self.voice.ended("agent")
        await self.voice.is_heard()
        await self.nothing_more()

    async def test_no_session_ends_the_call_and_the_chat_is_told(self):
        self.gateway.refuses = True
        await self.voice.comes_in()
        await self.voice.asks("Is anybody there?")
        await soon(self.voice.hung_up.wait())
        await self.voice.ended("agent")
        message = await self.message()
        self.assertIn("no session today", message)
        self.assertIn("> Is anybody there?", message)

    async def test_the_gateway_closes_the_session(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.gateway.socket.close()
        await soon(self.voice.hung_up.wait())
        await self.voice.ended("agent")
        self.assertIn("> This is Lee.", await self.message())

    async def test_another_agent_is_reported_once_and_replaced_when_it_goes(self):
        await self.voice.is_heard()
        self.voice.refusal = "/v1/agent", "taken"
        with self.assertLogs("call", "WARNING") as logs:
            await self.voice.breaks()
            await asyncio.sleep(2)
        self.assertEqual(len([one for one in logs.output if "taken" in one]), 1)
        self.voice.refusal = None
        await self.voice.comes_in()
        await self.asks("Hello?")


class Away(PhoneCase):
    async def asyncSetUp(self):
        for name, seconds in (("AWAY_S", 1), ("AGAIN_S", 0.1), ("LONGEST_S", 0.2)):
            self.enterContext(patch(f"call.line.{name}", seconds))
        await super().asyncSetUp()

    async def talks_until_the_voice_program_is_away(self):
        await self.voice.comes_in(CALLER)
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.goes_away()

    async def is_told_once(self):
        asked = await self.accounts(ACCOUNT)
        self.assertIn("person: This is Lee.\nagent: Fine.\n", asked.text)
        message = await self.message()
        for told in (CALLER, ACCOUNT, "The call broke off."):
            self.assertIn(told, message)

    async def test_a_call_whose_program_stays_away_is_told_once(self):
        for comes_back in (self.voice.is_heard, self.voice.starts_again):
            with self.subTest(comes_back=comes_back.__name__):
                await self.talks_until_the_voice_program_is_away()
                await self.is_told_once()
                self.voice.refusal = None
                await self.voice.ended("agent_gone")
                await comes_back()
                await self.nothing_more()
        await self.voice.comes_in()
        await self.asks("Hello?")

    async def test_it_is_not_told_again_after_a_restart_of_the_gateway(self):
        await self.talks_until_the_voice_program_is_away()
        await self.is_told_once()
        await self.stops()
        self.voice.refusal = None
        await self.voice.ended("agent_gone")
        await self.starts()
        await self.voice.is_heard()
        await self.nothing_more()

    async def test_it_is_not_told_again_when_the_restart_comes_before_the_message(self):
        await self.talks_until_the_voice_program_is_away()
        await soon(self.gateway.turns.get())
        await asyncio.sleep(0.1)
        await self.stops()
        self.voice.refusal = None
        await self.voice.ended("agent_gone")
        await self.starts()
        await self.is_told_once()
        await self.voice.is_heard()
        await self.nothing_more()

    async def test_a_call_from_the_note_is_told_when_the_program_stays_away(self):
        await self.talks_until_the_voice_program_is_away()
        await self.stops()
        await self.starts()
        await self.is_told_once()
        self.voice.refusal = None
        await self.voice.ended("agent_gone")
        await self.voice.is_heard()
        await self.nothing_more()

    async def test_a_program_that_is_back_in_time_goes_on_with_the_call(self):
        for _ in range(3):
            await self.talks_until_the_voice_program_is_away()
            await asyncio.sleep(0.5)
            self.voice.refusal = None
            self.assertEqual((await self.asks("Hello?")).text, "Hello?")
            await self.voice.ended("hung_up")
            await self.accounts(ACCOUNT)
            self.assertIn("The caller hung up.", await self.message())


class Listed(PhoneCase):
    async def calls(self):
        return (await self.chat.call("call_list"))["calls"]

    async def test_the_newest_calls_are_listed_without_their_words(self):
        self.assertEqual(await self.calls(), [])
        await self.voice.goes_unanswered("missed")
        await self.message()
        await self.voice.goes_unanswered("not_answered", "stt", None)
        await self.message()
        self.voice.rang += 3600
        await self.voice.comes_in(CALLER)
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.is_heard()
        newest, *others = await self.calls()
        wanted = {"number": CALLER, "time": "2027-01-01 02:00", "is_on": True}
        self.assertEqual(newest, wanted | {"why": None})
        self.assertEqual({one["number"] for one in others}, {CALLER, "a hidden number"})
        self.assertEqual({one["time"] for one in others}, {"2027-01-01 01:00"})
        self.assertNotIn("stt", str(others))

        await self.voice.ended("hung_up")
        await self.accounts(ACCOUNT)
        await self.message()
        await asyncio.sleep(0.1)
        newest = (await self.calls())[0]
        over = {"is_on": False, "why": "The caller hung up."}
        self.assertEqual(newest, wanted | over)
        for one in await self.calls():
            self.assertEqual(one.keys(), {"number", "time", "is_on", "why"})
        self.assertNotIn("Lee", self.state.kept["incoming"])
        before = await self.calls()
        await self.stops()
        await self.starts()
        self.assertEqual(await self.calls(), before)

    async def test_the_last_fifty_calls_are_kept(self):
        for count in range(52):
            self.voice.rang += 60
            await self.voice.goes_unanswered("missed", None, f"+8210{count:08}")
            await self.message()
        await asyncio.sleep(0.1)
        numbers = [one["number"] for one in await self.calls()]
        self.assertEqual(numbers, [f"+8210{at:08}" for at in range(51, 1, -1)])

    async def test_a_call_without_a_session_is_listed_as_the_chat_was_told(self):
        self.gateway.refuses = True
        await self.voice.comes_in()
        await soon(self.voice.hung_up.wait())
        await self.voice.ended("agent")
        self.assertIn("The call broke off.", await self.message())
        await asyncio.sleep(0.1)
        [call] = await self.calls()
        self.assertEqual(call["why"], "The call broke off.")

    async def test_the_tool_has_a_toolset_of_its_own_that_is_off_until_it_is_named(
        self,
    ):
        toolset, platforms = self.chat.toolsets["call_list"]
        others = {self.chat.toolsets[name][0] for name in ("call_place", "call_end")}
        self.assertNotIn(toolset, others)
        self.assertEqual(platforms, ("nowhere",))
        await self.voice.comes_in()
        await self.asks("Who called before me?")
        [session] = self.gateway.sessions
        self.assertNotIn(toolset, session["toolsets"])


class Restarted(PhoneCase):
    async def test_a_call_that_is_still_on_goes_on_in_a_new_session(self):
        await self.voice.comes_in()
        await self.voice.hears()
        await self.answers(await self.asks("This is Lee."), "What is it about?")
        await self.voice.is_heard()
        turn = await self.asks("A parcel.")
        await turn.writes("Wh")
        await soon(self.voice.said_so_far("Wh"))
        await self.stops()
        await self.starts()
        turn = await soon(self.gateway.turns.get())
        self.assertEqual(len(self.gateway.sessions), 2)
        self.assertRegex(
            turn.text, r"^This is Lee\.\n.*\"What is it about\?\".*\nA parcel\.$"
        )
        await turn.starts()
        await turn.writes(" Where", " is it?")
        await turn.completes()
        self.assertEqual(await soon(self.voice.answered()), "Wh Where is it?")
        await self.voice.hears()
        await self.voice.ended("hung_up")
        await self.accounts(ACCOUNT)
        self.assertIn(ACCOUNT, await self.message())
        await self.nothing_more()

    async def test_a_call_that_ended_meanwhile_is_told_from_its_record(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.is_heard()
        await self.stops()
        await self.voice.ended("agent_gone")
        await self.starts()
        asked = await self.accounts(ACCOUNT)
        self.assertIn("person: This is Lee.\nagent: Fine.\n", asked.text)
        self.assertIn(ACCOUNT, await self.message())
        await self.nothing_more()
        await self.stops()
        await self.starts()
        await self.nothing_more()

    async def test_a_restart_while_the_account_is_written_loses_nothing(self):
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        await soon(self.gateway.turns.get())
        await self.stops()
        await self.starts()
        asked = await self.accounts(ACCOUNT)
        self.assertIn("person: This is Lee.\nagent: Fine.\n", asked.text)
        message = await self.message()
        self.assertIn(ACCOUNT, message)
        self.assertIn("The caller hung up.", message)
        await self.nothing_more()

    async def test_both_programs_started_again(self):
        await self.voice.comes_in(CALLER)
        await self.asks("This is Lee.")
        await self.voice.starts_again()
        await self.stops()
        await self.starts()
        await self.accounts("", "error")
        message = await self.message()
        for told in (CALLER, "The call broke off.", "> This is Lee."):
            self.assertIn(told, message)
        await self.nothing_more()

    async def test_an_account_that_was_not_sent_is_sent_after_the_restart(self):
        self.owner.failures = ["invented"] * 9
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        with patch("call.resident.AGAIN_S", (0.01, 0.01)):
            with self.assertLogs("call", "ERROR") as logs:
                await self.accounts(ACCOUNT)
                await asyncio.sleep(0.3)
            [line] = logs.output
            self.assertIn("invented", line)
            self.assertNotIn(ACCOUNT, line)
            self.assertEqual(len(self.owner.failures), 6)
            self.owner.failures = []
            await self.stops()
            await self.starts()
            self.assertIn(ACCOUNT, await self.message())
        await self.nothing_more()
        self.assertEqual(self.state.get("incoming")["calls"], {})

    async def test_a_message_that_comes_again_after_a_restart_is_the_same(self):
        self.owner.takes_in_silence = True
        self.voice.tells_time = False
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        with patch("call.resident.AGAIN_S", ()), self.assertLogs("call", "ERROR"):
            await self.accounts(ACCOUNT)
            first = await self.message()
            await asyncio.sleep(0.2)
        self.owner.takes_in_silence = False
        await self.stops()
        with patch("time.time", lambda: 0):
            await self.starts()
            self.assertEqual(await self.message(), first)
        await self.nothing_more()

    async def test_a_reason_that_repeats_the_account_is_not_logged(self):
        self.owner.failures = [f"cannot send: {ACCOUNT}"] * 9
        await self.voice.comes_in()
        await self.answers(await self.asks("This is Lee."), "Fine.")
        await self.voice.ended("hung_up")
        with (
            patch("call.resident.AGAIN_S", ()),
            self.assertLogs("call", "ERROR") as logs,
        ):
            await self.accounts(ACCOUNT)
            await asyncio.sleep(0.2)
        self.assertNotIn(ACCOUNT, logs.output[0])


class Placing(PhoneCase):
    async def place(self, chat=None):
        args = {"number": NUMBER, "purpose": PURPOSE, "first": FIRST}
        return await (chat or self.chat).call("call_place", **args)

    async def test_a_placed_call_whose_program_stays_away_has_a_result(self):
        await self.voice.is_heard()
        with patch("call.line.AWAY_S", 1):
            self.assertEqual(await self.place(), {"status": "dialing"})
            await self.voice.picks_up()
            await self.voice.goes_away()
            _, result = await soon(self.chat.results.get())
        self.assertIn("lost the voice program stayed away", result)

    async def placed(self, chat):
        await self.voice.is_heard()
        self.assertEqual(await self.place(chat), {"status": "dialing"})
        await self.voice.picks_up()
        turn = await self.asks("Hello?")
        await turn.completes()
        await self.voice.ended("hung_up")
        session, result = await soon(chat.results.get())
        self.assertEqual(session, "chat-1")
        self.assertIn("person: Hello?", result)

    async def test_a_placed_call_shares_the_connection(self):
        await self.placed(self.chat)
        self.assertEqual(self.voice.agents, 1)
        await self.voice.comes_in()
        await self.asks("Hello?")
        self.assertEqual(self.voice.agents, 1)
        self.assertTrue(self.owner.sent.empty())

    async def test_the_other_profile_shares_it_too(self):
        settings = {k: v for k, v in self.settings.items() if k != "incoming"}
        other = Context(settings | {"toolsets": ["web"]})
        register(other)
        self.assertEqual(other.platforms, {})
        await self.placed(other)
        self.assertEqual(self.voice.agents, 1)
        self.assertIn("web", self.gateway.sessions[-1]["toolsets"])

    async def test_a_message_that_still_waits_after_a_restart_refuses_no_call(self):
        self.owner.failures = ["invented"] * 9
        await self.voice.comes_in()
        await self.voice.ended("hung_up")
        await self.voice.is_heard()
        await self.stops()
        await self.starts()
        await self.placed(self.chat)

    async def test_no_call_is_placed_while_a_caller_is_on_the_phone(self):
        await self.voice.comes_in()
        await self.asks("Hello?")
        told = await self.place()
        self.assertIn("another call is on", told["error"])
        self.assertIsNone(self.voice.dialed)
        self.assertEqual(len(self.gateway.sessions), 1)

    async def test_the_reason_is_read_when_the_voice_program_is_away(self):
        await self.voice.is_heard()
        self.voice.refusal = "/v1/agent", "taken"
        await self.voice.breaks()
        await asyncio.sleep(1)
        self.assertIn("taken", (await self.place())["error"])


class Owner(PhoneCase):
    async def test_a_second_profile_with_incoming_is_an_error(self):
        other = Context(self.settings)
        register(other)
        second = other.platforms["puppetroid-call"](None)
        with self.assertLogs("call", "ERROR") as logs:
            self.assertFalse(await second.connect())
        self.assertIn("another profile", logs.output[0])
        self.assertEqual(second.failure[1], False)
        await second.disconnect()
        await self.voice.comes_in()
        await self.asks("Hello?")
        self.assertEqual(self.voice.agents, 1)

    async def test_what_is_missing_is_named_and_no_call_is_answered(self):
        await self.stops()
        nowhere = INCOMING | {"chat": {"platform": "nowhere", "chat_id": "me"}}
        del ENVIRONMENT["MOUTH_KEY"]
        for settings, named in (
            (self.settings, "MOUTH_KEY"),
            (self.settings | {"incoming": nowhere, "keys": {}}, "nowhere"),
        ):
            chat = Context(settings)
            register(chat)
            adapter = chat.platforms["puppetroid-call"](None)
            with self.subTest(named), self.assertLogs("call", "ERROR") as logs:
                self.assertFalse(await adapter.connect())
                self.assertIn(named, logs.output[0])

    async def test_the_note_holds_the_call_before_its_account_is_sent(self):
        await self.voice.comes_in(CALLER)
        await self.asks("This is Lee.")
        await self.voice.is_heard()
        noted = self.state.get("incoming")
        [call] = noted["calls"].values()
        self.assertEqual((noted["run"], noted["after"]), ("run-1", 0))
        self.assertEqual(call["number"], CALLER)
        self.assertEqual(
            json.dumps(call["record"]),
            '[{"who": "person", "text": "This is Lee."}]',
        )


if __name__ == "__main__":
    unittest.main()
