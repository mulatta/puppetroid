import asyncio
import logging
import unittest
from array import array
from unittest import mock

from bench import NUMBER, RATE, STRANGER, TOKENS
from between import Fate
from fakevendors import CHARACTER_S, FakeTts
from line_scene import Program
from pipecat.utils.errors import ErrorCategory
from voice_scene import BRIEF, VoiceScene, changed

from puppetroid.call_client.line import Line
from puppetroid_voice import desk
from puppetroid_voice.brain import Vendors
from puppetroid_voice.cli import serve
from puppetroid_voice.desk import Desk
from puppetroid_voice.note import Note
from puppetroid_voice.phone import Stuck

GREETS = BRIEF | {"first": "Good evening.", "goodbye": "Goodbye."}
ANSWER = "Seven o'clock is free. Shall I book it for you?"
LONG = " ".join(["Seven is free."] * 60)


class Talks(VoiceScene):
    async def test_a_call_from_its_ring_to_its_record(self):
        call = await self.takes_a_call(GREETS)
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))
        await self.stt.begins()
        await self.stt.guesses("A table")
        await self.stt.writes("A table for four.")
        await self.stt.stops()
        turn = await self.small.turn(1)
        self.assertEqual(turn["text"], "A table for four.")
        await self.small.says(call, 1, 0, "Seven o'clock ", "more")
        await self.small.says(call, 1, 14, "is free.")
        self.assertEqual(await self.small.heard(1), ("Seven o'clock is free.", True))
        await self.small.ends(call)
        ended = await self.ended("agent")
        self.assertEqual(
            [name for name, _ in self.small.events],
            ["call", "call", "heard", "guess", "guess", "turn", "heard", "call"],
        )
        self.assertEqual(
            ended["record"],
            [
                {"who": "agent", "text": "Good evening."},
                {"who": "person", "text": "A table for four."},
                {"who": "agent", "text": "Seven o'clock is free."},
                {"who": "agent", "text": "Goodbye."},
            ],
        )
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_no_step_that_asyncio_tells_has_a_word_of_a_call(self):
        asyncio.get_running_loop().slow_callback_duration = 0
        sentences = {
            "announcement": "Quokkas are taped.",
            "first": "Wombats greet.",
            "goodbye": "Narwhals leave.",
        }
        call = await self.takes_a_call(BRIEF | sentences)
        await self.small.heard(0)
        await self.stt.hears("Axolotls ask.")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "Ocelots answer.")
        self.assertEqual(await self.small.heard(1), ("Ocelots answer.", True))
        await self.small.ends(call)
        ended = await self.ended("agent")
        self.assertEqual(len(ended["record"]), 5)
        told = [one.getMessage() for one in self.kept_records if one.name == "asyncio"]
        self.assertTrue(told)
        for word in ("uokka", "ombat", "arwhal", "xolotl", "celot"):
            self.assertEqual(sum(word in one for one in told), 0, word)

    async def test_a_step_that_asyncio_tells_has_no_word_once_the_program_serves(self):
        asyncio.get_running_loop().slow_callback_duration = 0
        logging.getLogger("asyncio").filters.clear()

        async def fails() -> None:
            raise ValueError("Quokkas are taped.")

        await self.begin()
        self.keep(
            serve(self.front.url, TOKENS["first"], self.socket_path, Vendors({}, {}))
        )
        await self.until(self.socket_path.exists)
        failed = asyncio.create_task(fails())
        await asyncio.wait({failed})
        self.assertIsInstance(failed.exception(), ValueError)
        told = [one.getMessage() for one in self.kept_records if one.name == "asyncio"]
        self.assertIn(f"Executing {fails.__qualname__} took 0.000 seconds", told)
        self.assertEqual(sum("uokka" in one for one in told), 0)

    async def test_the_announcement_is_said_first_and_nobody_cuts_it(self):
        announcement, begun = "This call is recorded.", self.now()
        await self.takes_a_call(GREETS | {"announcement": announcement})
        await self.stt.hears("Hello?")
        self.assertEqual(await self.small.heard(0), ("", False))
        self.assertEqual((await self.small.turn(1))["text"], "Hello?")
        await self.small.says((await self.small.state("on"))["id"], 1, 0, "Hello.")
        self.assertEqual(await self.small.heard(1), ("Hello.", True))
        spoken_s = CHARACTER_S * len(announcement + "Hello.")
        self.assertGreater(self.now() - begun, spoken_s)
        self.caller_hangs_up()
        ended = await self.ended("hung_up")
        said = [line["text"] for line in ended["record"] if line["who"] == "agent"]
        self.assertEqual(said, [announcement, "Hello."])

    async def test_a_brief_without_sentences_says_nothing_of_its_own(self):
        call = await self.takes_a_call()
        await asyncio.sleep(2)
        await self.small.ends(call)
        ended = await self.ended("agent")
        self.assertEqual((ended["record"], self.tts.read), ([], []))

    async def test_a_second_call_waits_for_the_end_of_the_first(self):
        await self.takes_a_call()
        self.shows("c8", "ringing")
        await asyncio.sleep(3)
        self.assertEqual(self.asked_for, ["answer"])
        self.caller_hangs_up()
        await self.until(lambda: len(self.made.stt) == 2)
        ids = [told["id"] for told in self.small.told("call")]
        self.assertEqual(len(set(ids)), 2)


class Opens(VoiceScene):
    waits = GREETS | {"patience": {"first_ms": 1500}}

    async def test_a_greeting_is_answered_with_the_first_sentence(self):
        await self.takes_a_call(self.waits)
        begun = self.now()
        await self.stt.hears("Yes?")
        await self.until(lambda: self.tts.read == ["Good evening."])
        self.assertLess(self.now() - begun, 0.5)
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))
        await self.stt.hears("Who is this?")
        self.assertEqual((await self.small.turn(1))["text"], "Who is this?")
        self.assertEqual(
            [name for name, _ in self.small.events],
            ["call", "call", "guess", "call", "heard", "guess", "turn"],
        )
        greeting = {"who": "person", "text": "Yes?"}
        self.assertEqual(self.small.told("call")[-1]["record"], [greeting])

    async def test_a_person_who_is_silent_hears_the_first_sentence_after_the_wait(self):
        await self.takes_a_call(self.waits)
        await asyncio.sleep(0.5)
        self.assertEqual(self.tts.read, [])
        await self.until(lambda: self.tts.read == ["Good evening."], 2)
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))

    async def test_a_person_who_talks_past_the_wait_is_not_talked_over(self):
        await self.takes_a_call(self.waits)
        await self.stt.begins()
        await self.stt.guesses("Yes, this is")
        await asyncio.sleep(4)
        self.assertEqual(self.tts.read, [])
        await self.stt.writes("Yes, this is the bakery.")
        await self.stt.stops()
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))
        self.assertEqual(self.small.told("turn"), [])

    async def test_a_noise_before_the_first_sentence_asks_the_agent_nothing(self):
        await self.takes_a_call(self.waits)
        await self.stt.hears("")
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))
        self.assertEqual(self.small.told("turn"), [])


class Answers(VoiceScene):
    async def is_asked(self) -> str:
        call = await self.takes_a_call()
        await self.stt.hears("A table for four.")
        await self.small.turn(1)
        return call

    async def test_a_sentence_is_read_before_the_answer_is_over(self):
        call = await self.is_asked()
        await self.small.says(call, 1, 0, "Seven is free. Sh", "more")
        await self.until(lambda: self.tts.read == ["Seven is free."])
        _, told = await self.small.says(call, 1, 17, "all I book it?")
        self.assertEqual(told, {"turn": 1, "at": 31, "state": "over"})
        self.assertEqual(
            await self.small.heard(1), ("Seven is free. Shall I book it?", True)
        )
        self.assertEqual(self.tts.read, ["Seven is free.", "Shall I book it?"])

    async def test_an_answer_that_pauses_is_read_at_once_and_goes_on(self):
        call = await self.is_asked()
        await self.small.says(call, 1, 0, "One moment.", "pause")
        await self.until(lambda: self.tts.read == ["One moment."], 1)
        await asyncio.sleep(10)
        self.assertEqual(self.small.told("heard"), [])
        await self.small.says(call, 1, 11, " Seven is free.")
        self.assertEqual(
            await self.small.heard(1), ("One moment. Seven is free.", True)
        )

    async def test_a_piece_that_comes_twice_is_read_once(self):
        call = await self.is_asked()
        for _ in range(2):
            status, told = await self.small.says(call, 1, 0, "Seven is ", "more")
            self.assertEqual((status, told["at"]), (200, 9))
        for _ in range(2):
            status, told = await self.small.says(call, 1, 9, "free.")
            self.assertEqual((status, told["at"], told["state"]), (200, 14, "over"))
        self.assertEqual(await self.small.heard(1), ("Seven is free.", True))
        self.assertEqual(self.tts.read, ["Seven is free."])

    async def test_the_whole_text_at_the_end_brings_what_was_lost(self):
        call = await self.is_asked()
        await self.small.says(call, 1, 0, "Seven ", "more")
        status, no = await self.small.says(call, 1, 9, "free.")
        self.assertEqual((status, no["error"], no["at"]), (409, "out_of_place", 6))
        await self.small.says(call, 1, 0, "Seven is free.")
        self.assertEqual(await self.small.heard(1), ("Seven is free.", True))

    async def test_an_agent_that_has_nothing_to_say_ends_its_answer(self):
        call = await self.is_asked()
        await self.small.says(call, 1, 0, "")
        self.assertEqual(await self.small.heard(1), ("", True))
        await asyncio.sleep(30)
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_turn_that_the_call_did_not_have_has_no_answer(self):
        call = await self.is_asked()
        for turn in (0, 2):
            status, no = await self.small.says(call, turn, 0, "Hello.")
            self.assertEqual((status, no["error"]), (404, "not_found"))


class Interrupted(VoiceScene):
    async def says_it(self, seconds: float) -> str:
        call = await self.takes_a_call()
        await self.stt.hears("A table for four.")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, ANSWER, "more")
        await self.small.says(call, 1, len(ANSWER), "")
        await asyncio.sleep(seconds)
        return call

    async def test_the_agent_is_told_what_was_heard(self):
        call = await self.says_it(1.7)
        begun = self.now()
        await self.stt.begins()
        text, whole = await self.small.heard(1)
        self.assertLess(self.now() - begun, 0.05)
        self.assertFalse(whole)
        self.assertEqual(text, "Seven o'clock is free. Shall I"[: len(text)])
        self.assertIn(len(text), range(len("Seven o'clock is free."), 31))
        await self.stt.writes("For six.")
        await self.stt.stops()
        self.assertEqual((await self.small.turn(2))["text"], "For six.")
        await self.small.says(call, 2, 0, "For six.")
        self.assertEqual(await self.small.heard(2), ("For six.", True))
        self.caller_hangs_up()
        ended = await self.ended("hung_up")
        self.assertEqual(ended["record"][1], {"who": "agent", "text": text})

    async def test_a_sentence_that_comes_twice_is_told_as_far_as_it_was_heard(self):
        call = await self.takes_a_call()
        await self.stt.hears("A table for four.")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "Seven is free. Seven is free.")
        await asyncio.sleep(1.1)
        await self.stt.begins()
        text, whole = await self.small.heard(1)
        self.assertFalse(whole)
        self.assertRegex(text, r"^Seven is free\.( Seven( is)?)?$")

    async def test_what_the_phone_played_is_what_the_agent_is_told(self):
        await self.says_it(0)
        for seconds in (0.4, 0.3, 0.9):
            await asyncio.sleep(seconds)
        await self.stt.begins()
        text, _ = await self.small.heard(1)
        await asyncio.sleep(1)
        played = array("h", bytes(self.played))
        reached = sum(map(bool, played)) / RATE / CHARACTER_S
        self.assertTrue(ANSWER.startswith(text))
        self.assertLessEqual(len(text), reached + 1)
        self.assertGreater(len(text), reached - len(" Shall ") - 1)

    async def test_pieces_that_come_after_the_cut_are_dropped(self):
        call = await self.takes_a_call()
        await self.stt.hears("A table for four.")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "Seven is free. Shall ", "more")
        await asyncio.sleep(0.3)
        await self.stt.begins()
        await self.small.heard(1)
        status, told = await self.small.says(call, 1, 21, "I book it?")
        self.assertEqual((status, told["state"], told["at"]), (200, "over", 21))
        await asyncio.sleep(3)
        self.assertEqual(self.tts.read, ["Seven is free."])
        self.assertEqual(len(self.small.told("heard")), 1)

    async def test_an_answer_that_nobody_heard_is_cut_too(self):
        await self.takes_a_call()
        await self.stt.hears("A table")
        await self.small.turn(1)
        await self.stt.begins()
        self.assertEqual(await self.small.heard(1), ("", False))
        await self.stt.writes("for four.")
        await self.stt.stops()
        self.assertEqual((await self.small.turn(2))["text"], "for four.")

    async def test_a_noise_that_cuts_an_answer_asks_the_agent_to_go_on(self):
        call = await self.says_it(1)
        await self.stt.hears("")
        self.assertFalse((await self.small.heard(1))[1])
        self.assertEqual((await self.small.turn(2))["text"], "")
        await self.small.says(call, 2, 0, "As I said.")
        self.assertEqual(await self.small.heard(2), ("As I said.", True))

    async def test_every_noise_that_cuts_an_answer_asks_the_agent_to_go_on(self):
        call = await self.says_it(1)
        for turn in range(2, 5):
            await self.stt.hears("")
            self.assertEqual((await self.small.turn(turn))["text"], "")
            await self.small.says(call, turn, 0, ANSWER)
            await asyncio.sleep(1)

    async def test_a_noise_in_the_silence_asks_nothing(self):
        await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.stt.hears("")
        await asyncio.sleep(5)
        self.assertEqual(self.small.told("turn"), [])

    async def test_every_turn_is_heard_once_and_before_the_next(self):
        call = await self.takes_a_call()
        for turn in range(1, 5):
            await self.stt.hears("Go on.")
            await self.small.turn(turn)
            await self.small.says(call, turn, 0, ANSWER)
            await asyncio.sleep(turn * 0.4)
        self.caller_hangs_up()
        await self.ended("hung_up")
        told = [
            (name, data["turn"])
            for name, data in self.small.events
            if name in ("turn", "heard")
        ]
        wanted = [(name, at) for at in range(1, 5) for name in ("turn", "heard")]
        self.assertEqual(told, wanted)


class Ends(VoiceScene):
    async def test_an_end_waits_for_the_answer_and_the_goodbye(self):
        call = await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.stt.hears("That is all.")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "You have a table.")
        status, shown = await self.small.ends(call)
        self.assertEqual((status, shown["state"], shown["why"]), (200, "on", None))
        ended = await self.ended("agent")
        self.assertEqual(
            [line["text"] for line in ended["record"]],
            ["Good evening.", "That is all.", "You have a table.", "Goodbye."],
        )
        status, again = await self.small.ends(call)
        self.assertEqual((status, again), (200, ended))

    async def test_an_end_reads_what_it_has_of_an_unfinished_answer(self):
        call = await self.takes_a_call()
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "I have to", "more")
        await self.small.ends(call)
        _, told = await self.small.says(call, 1, 9, " go.")
        self.assertEqual(told["state"], "over")
        await self.ended("agent")
        self.assertEqual(await self.small.heard(1), ("I have to", True))

    async def test_a_call_ends_after_the_time_of_its_brief(self):
        await self.takes_a_call(GREETS | {"end": {"seconds": 20}})
        for turn in range(1, 4):
            await asyncio.sleep(5)
            await self.stt.hears("And then?")
            await self.small.turn(turn)
            on = await self.small.state("on")
            await self.small.says(on["id"], turn, 0, "Nothing.")
        ended = await self.ended("time")
        self.assertEqual(ended["record"][-1], {"who": "agent", "text": "Goodbye."})

    async def ends_in_a_long_answer(
        self, goodbye: str | None, why: str = "time"
    ) -> list[str]:
        call = await self.takes_a_call(
            BRIEF | {"goodbye": goodbye, "end": {"seconds": 10}}
        )
        begun = self.now()
        await self.stt.hears("What is free?")
        await self.small.turn(1)
        await self.small.says(call, 1, 0, LONG)
        if why == "agent":
            await self.small.ends(call)
        ended = await self.ended(why)
        self.assertLess(self.now() - begun, 13)
        text, whole = await self.small.heard(1)
        self.assertTrue(text and LONG.startswith(text))
        self.assertFalse(whole)
        return [line["text"] for line in ended["record"][2:]]

    async def test_the_time_of_the_brief_cuts_the_answer_and_says_the_goodbye(self):
        self.assertEqual(await self.ends_in_a_long_answer("Goodbye."), ["Goodbye."])

    async def test_the_time_of_the_brief_ends_a_call_without_a_goodbye_at_once(self):
        self.assertEqual(await self.ends_in_a_long_answer(None), [])

    async def test_the_last_answer_of_the_agent_leaves_time_for_the_goodbye(self):
        said = await self.ends_in_a_long_answer("Goodbye.", "agent")
        self.assertEqual(said, ["Goodbye."])

    async def test_an_agent_that_does_not_answer_ends_the_call_politely(self):
        await self.takes_a_call(GREETS | {"patience": {"answer_s": 5}})
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        begun = self.now()
        ended = await self.ended("agent_silent")
        self.assertLess(self.now() - begun, 8)
        self.assertEqual(ended["record"][-1]["text"], "Goodbye.")

    async def test_a_voice_that_does_not_speak_ends_the_call(self):
        call = await self.takes_a_call(GREETS | {"patience": {"answer_s": 5}})
        await self.small.heard(0)
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        self.tts.speaks = False
        begun = self.now()
        await self.small.says(call, 1, 0, "Hello.")
        ended = await self.ended("voice_failed")
        self.assertEqual(ended["detail"], "tts")
        self.assertLess(self.now() - begun, 8)

    async def test_a_voice_that_is_mute_while_the_agent_works_is_the_one_blamed(self):
        call = await self.takes_a_call(GREETS | {"patience": {"answer_s": 5}})
        await self.small.heard(0)
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        self.tts.speaks = False
        begun = self.now()
        await self.small.says(call, 1, 0, "One moment.", "pause")
        ended = await self.ended("voice_failed")
        self.assertEqual(ended["detail"], "tts")
        self.assertLess(self.now() - begun, 8)

    async def test_the_words_before_a_hang_up_are_in_the_record(self):
        await self.takes_a_call()
        await self.stt.begins()
        await self.stt.guesses("I have to go, good")
        await self.small.until("guess")
        self.caller_hangs_up()
        ended = await self.ended("hung_up")
        self.assertEqual(
            ended["record"], [{"who": "person", "text": "I have to go, good"}]
        )

    async def test_the_words_beside_the_goodbye_are_in_the_record(self):
        call = await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.small.ends(call)
        await self.stt.hears("Bye.")
        ended = await self.ended("agent")
        self.assertIn({"who": "person", "text": "Bye."}, ended["record"])
        self.assertEqual(self.small.told("turn"), [])

    async def test_work_that_no_cancel_ends_stops_the_program_at_last(self):
        opened = asyncio.Event()
        self.addCleanup(opened.set)

        async def holds(_: object) -> None:
            while not opened.is_set():
                try:
                    await opened.wait()
                except asyncio.CancelledError:
                    continue

        with (
            mock.patch.object(FakeTts, "cleanup", holds),
            mock.patch.object(desk, "MOST_STUCK", 1),
        ):
            await self.takes_a_call()
            self.caller_hangs_up()
            await self.ended("hung_up")
            await asyncio.wait({self.serving}, timeout=10)
        failure = self.serving.exception()
        assert isinstance(failure, ExceptionGroup)
        self.assertIsInstance(failure.exceptions[0], Stuck)

    async def test_a_listener_that_dies_ends_the_call_with_the_goodbye(self):
        await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.stt.push_error("no key", category=ErrorCategory.AUTHENTICATION)
        ended = await self.ended("voice_failed", 5)
        self.assertEqual(ended["detail"], "stt")
        self.assertEqual(ended["record"][-1]["text"], "Goodbye.")

    async def test_a_voice_that_dies_ends_the_call_at_once(self):
        await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.tts.push_error("no key", category=ErrorCategory.AUTHENTICATION)
        ended = await self.ended("voice_failed", 1)
        self.assertEqual(ended["detail"], "tts")
        self.assertEqual(ended["record"][-1]["text"], "Good evening.")

    async def test_a_call_in_which_nobody_speaks_ends(self):
        await self.takes_a_call(GREETS | {"patience": {"quiet_s": 30}})
        await self.ended("quiet", 40)

    async def test_the_call_is_taken_by_someone_else(self):
        await self.takes_a_call()
        async with Line(self.front.url, TOKENS["second"]) as line:
            taker = Program(line)
            self.keep(taker.takes())
            ended = await self.ended("taken")
            self.assertEqual(ended["detail"], "taken")

    async def test_the_call_service_loses_the_owner_of_the_phone(self):
        await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.loses_the_owner()
        ended = await self.ended("phone", 1)
        self.assertEqual(ended["detail"], "owner")
        self.assertEqual(ended["record"], [{"who": "agent", "text": "Good evening."}])

    async def test_a_program_that_is_stopped_ends_the_call_and_says_so(self):
        await self.takes_a_call()
        self.serving.cancel()
        await self.ended("stopped", 5)
        await self.until(lambda: self.asked_for == ["answer", "end"], 5)
        await self.until(lambda: not self.small.listens, 5)


class Limited(VoiceScene):
    longest_s = 20

    async def test_the_goodbye_comes_before_the_limit_of_the_service(self):
        goodbye = " ".join(["Goodbye."] * 10)
        await self.takes_a_call(GREETS | {"goodbye": goodbye})
        ended = await self.ended("time")
        self.assertIsNone(ended["detail"])
        self.assertEqual(
            [line["text"] for line in ended["record"]], ["Good evening.", goodbye]
        )
        self.assertEqual(len(self.front.of("end")), 1)


class Dials(VoiceScene):
    async def test_a_dial_is_shown_at_once_and_talks_after_the_pick_up(self):
        call = await self.dialed(GREETS)
        self.assertEqual((await self.small.state("dialing"))["client_key"], "k1")
        await self.until(lambda: self.asked_for == ["dial"])
        await asyncio.sleep(3)
        self.assertEqual(self.made.tts, [])
        self.shows("c9", "active")
        self.assertEqual(await self.small.heard(0), ("Good evening.", True))
        self.caller_hangs_up("c9")
        ended = await self.ended("hung_up")
        self.assertEqual((ended["id"], ended["number"]), (call, NUMBER))
        self.assertEqual(ended["direction"], "outgoing")

    async def test_the_service_loses_the_owner_before_the_pick_up(self):
        await self.dialed()
        await self.until(lambda: self.asked_for == ["dial"])
        await asyncio.sleep(1)
        await self.loses_the_owner()
        ended = await self.ended("phone", 1)
        self.assertEqual(ended["detail"], "owner")

    async def test_nobody_picks_up(self):
        await self.dialed()
        await self.until(lambda: self.asked_for == ["dial"])
        self.caller_hangs_up("c9")
        ended = await self.ended("no_answer")
        self.assertEqual(ended["detail"], "remote")

    async def test_the_service_refuses_the_number(self):
        await self.connected(None)
        status, _ = await self.small.dials(BRIEF, STRANGER)
        self.assertEqual(status, 202)
        ended = await self.ended("not_placed")
        self.assertEqual(ended["detail"], "number_not_allowed")
        self.assertEqual(self.asked_for, [])

    async def test_an_end_gives_up_a_call_that_still_rings(self):
        call = await self.dialed()
        await self.until(lambda: self.asked_for == ["dial"])
        await asyncio.sleep(1)
        await self.small.ends(call)
        await self.ended("agent", 5)
        await self.until(lambda: self.asked_for == ["dial", "end"], 5)
        status, _ = await self.small.dials(BRIEF, NUMBER, "k2")
        self.assertEqual(status, 202)

    async def test_a_dial_that_is_sent_again_rings_once(self):
        call = await self.dialed()
        for _ in range(2):
            status, shown = await self.small.dials(BRIEF, NUMBER)
            self.assertEqual((status, shown["id"]), (202, call))
        other = changed(BRIEF, "end.seconds", 5)
        for brief, number in ((other, NUMBER), (BRIEF, STRANGER)):
            status, no = await self.small.dials(brief, number)
            self.assertEqual((status, no["error"]), (409, "idempotency_conflict"))
        await asyncio.sleep(2)
        self.assertEqual(self.asked_for, ["dial"])
        self.caller_hangs_up("c9")
        ended = await self.ended("no_answer")
        self.assertEqual(await self.small.dials(BRIEF, NUMBER), (202, ended))

    async def test_a_second_dial_waits_for_the_end_of_the_first(self):
        await self.dialed()
        status, no = await self.small.dials(BRIEF, NUMBER, "k2")
        self.assertEqual((status, no["error"]), (409, "busy"))

    async def test_no_phone_rings_while_a_speech_server_does_not_work(self):
        await self.connected(None)
        for broken, named in (
            ("stt", "for hearing does"),
            ("tts", "for speaking does"),
        ):
            with self.subTest(broken=broken):
                self.made.broken = {broken}
                status, no = await self.small.dials(GREETS, NUMBER)
                self.assertEqual((status, no["error"]), (503, "unavailable"))
                self.assertIn(named, no["message"])
        await asyncio.sleep(1)
        self.assertEqual((self.asked_for, self.small.events), ([], []))
        self.made.broken, self.made.asked = set(), []
        status, _ = await self.small.dials(GREETS, NUMBER)
        self.assertEqual(status, 202)
        self.assertEqual(self.made.asked, ["Good evening.", "heard Good evening."])
        await self.until(lambda: self.asked_for == ["dial"])

    async def test_a_dial_that_is_sent_again_during_the_check_rings_once(self):
        await self.connected(None)
        self.made.may_answer.clear()
        dials = [
            asyncio.create_task(self.small.dials(BRIEF, NUMBER, key))
            for key in ("k1", "k1", "k2")
        ]
        await self.until(lambda: len(self.made.asked) == 3)
        self.made.may_answer.set()
        told = await asyncio.gather(*dials)
        self.assertEqual([status for status, _ in told], [202, 202, 409])
        self.assertEqual(told[0][1]["id"], told[1][1]["id"])
        await asyncio.sleep(1)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_an_agent_that_left_during_the_check_dials_nobody(self):
        await self.connected(None)
        self.made.may_answer.clear()
        dial = asyncio.create_task(self.small.dials(BRIEF, NUMBER))
        await self.until(lambda: self.made.asked)
        await self.small.leaves()
        await self.until(lambda: not self.voice_desk._present)
        self.made.may_answer.set()
        status, no = await dial
        self.assertEqual((status, no["error"]), (409, "no_agent"))
        await asyncio.sleep(1)
        self.assertEqual(self.asked_for, [])

    async def test_a_dial_that_is_known_asks_no_speech_server(self):
        call = await self.dialed()
        self.made.asked.clear()
        self.made.broken = {"stt"}
        status, shown = await self.small.dials(BRIEF, NUMBER)
        self.assertEqual((status, shown["id"]), (202, call))
        self.assertEqual(self.made.asked, [])


class Rings(VoiceScene):
    async def rings_during_the_check(self) -> asyncio.Event:
        await self.connected(GREETS)
        self.made.may_answer.clear()
        self.shows("c7", "ringing")
        await self.until(lambda: self.made.asked == ["Good evening."])
        await asyncio.sleep(3)
        self.assertEqual((self.asked_for, self.small.events), ([], []))
        return self.made.may_answer

    async def test_the_phone_rings_until_the_speech_servers_passed(self):
        may_answer = await self.rings_during_the_check()
        may_answer.set()
        await self.is_on()
        self.assertEqual(self.made.asked, ["Good evening.", "heard Good evening."])
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_caller_who_gives_up_during_the_check_is_told(self):
        may_answer = await self.rings_during_the_check()
        self.caller_hangs_up()
        await self.until(lambda: self.noted() == [])
        may_answer.set()
        ended = await self.ended("hung_up")
        self.assertEqual((ended["number"], ended["record"]), (NUMBER, []))
        self.assertEqual(len(self.small.events), 1)

    async def test_a_ring_is_left_to_a_person_when_a_speech_server_does_not_work(self):
        await self.connected(GREETS)
        for call, part in (("c7", "stt"), ("c8", "tts")):
            self.made.broken = {part}
            self.shows(call, "ringing")
            await asyncio.sleep(10)
            told = self.small.told("call")[-1]
            self.assertEqual((told["state"], told["why"]), ("ended", "not_answered"))
            self.assertEqual((told["detail"], told["number"]), (part, NUMBER))
            self.assertEqual((told["direction"], told["record"]), ("incoming", []))
            self.assertEqual(await self.small.ends(told["id"]), (200, told))
            self.caller_hangs_up(call)
            await self.until(lambda: self.noted() == [])
        self.assertEqual(len(self.small.events), 2)
        self.assertEqual(self.asked_for, [])
        self.made.broken = set()
        self.shows("c9", "ringing")
        await self.is_on()
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_ring_that_was_over_before_an_agent_came_is_missed(self):
        await self.serves()
        self.made.broken = {"tts"}
        self.shows("c7", "ringing")
        await self.until(lambda: self.noted() == ["c7"])
        self.caller_hangs_up()
        await asyncio.sleep(1)
        self.assertEqual(self.noted(), ["c7"])
        self.small = self.small_agent()
        await self.small.connects()
        missed = await self.ended("missed")
        self.assertEqual((missed["number"], missed["record"]), (NUMBER, []))
        await self.until(lambda: self.noted() == [])
        await asyncio.sleep(1)
        self.assertEqual((self.made.asked, len(self.small.events)), ([], 1))

    async def test_a_caller_who_gives_up_while_another_call_is_on_is_missed(self):
        await self.connected(GREETS)
        self.shows("c7", "ringing")
        await self.is_on()
        self.shows("c8", "ringing")
        await self.until(lambda: self.noted() == ["c8"])
        self.caller_hangs_up("c8")
        await asyncio.sleep(1)
        before = len(self.small.told("call"))
        self.assertEqual(self.small.told("call")[-1]["state"], "on")
        self.caller_hangs_up("c7")
        await self.until(lambda: len(self.small.told("call")) == before + 2)
        first, missed = self.small.told("call")[before:]
        self.assertEqual((first["state"], first["why"]), ("ended", "hung_up"))
        self.assertEqual((missed["state"], missed["why"]), ("ended", "missed"))
        self.assertNotEqual(missed["id"], first["id"])
        await asyncio.sleep(1)
        self.assertEqual(len(self.small.told("call")), before + 2)

    async def test_a_caller_who_gives_up_during_a_check_that_fails_is_missed(self):
        may_answer = await self.rings_during_the_check()
        self.made.broken = {"tts"}
        self.caller_hangs_up()
        await asyncio.sleep(1)
        may_answer.set()
        await self.ended("missed")
        await asyncio.sleep(1)
        self.assertEqual(len(self.small.events), 1)

    async def test_a_ring_that_was_told_is_not_told_again_by_the_next_run(self):
        await self.connected(GREETS)
        self.made.broken = {"tts"}
        self.shows("c7", "ringing")
        await self.ended("not_answered")
        await self.small.leaves()
        self.serving.cancel()
        await asyncio.gather(self.serving, return_exceptions=True)
        note = Note(self.socket_path.parent)
        self.voice_desk = Desk(self.its_line, self.made.vendors, note=note)
        self.is_served = asyncio.Event()
        self.serving = self.keep(self._serve())
        await self.is_served.wait()
        self.made.asked.clear()
        self.small = self.small_agent(incoming=GREETS)
        await self.small.connects()
        await asyncio.sleep(3)
        self.assertEqual((self.made.asked, self.small.events), ([], []))
        self.caller_hangs_up()
        await self.until(lambda: self.noted() == [])
        self.assertEqual(self.small.events, [])

    async def test_two_rings_are_noted_while_nobody_answers(self):
        await self.serves()
        for call in ("c7", "c8"):
            self.shows(call, "ringing")
        await self.until(lambda: sorted(self.noted()) == ["c7", "c8"])

    async def test_an_agent_that_left_during_the_check_answers_when_it_is_back(self):
        may_answer = await self.rings_during_the_check()
        await self.small.leaves()
        await self.until(lambda: not self.voice_desk._present)
        self.made.broken = {"tts"}
        may_answer.set()
        await asyncio.sleep(3)
        self.assertEqual(self.asked_for, [])
        self.assertEqual(self.voice_desk.feed.last, 0)
        self.made.broken = set()
        await self.small.connects()
        await self.is_on()
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_dial_during_the_check_is_over_before_the_ring_is_answered(self):
        may_answer = await self.rings_during_the_check()
        self.made.may_answer = asyncio.Event()
        self.made.may_answer.set()
        self.front.give("dial", Fate(before=3))
        status, dialed = await self.small.dials(BRIEF, NUMBER)
        self.assertEqual(status, 202)
        may_answer.set()
        ended = await self.ended("not_placed")
        self.assertEqual((ended["id"], ended["detail"]), (dialed["id"], "busy"))
        await self.is_on()
        states = [told["state"] for told in self.small.told("call")]
        self.assertEqual(states, ["dialing", "ended", "ringing", "on"])


class Alone(VoiceScene):
    async def test_an_agent_that_is_gone_ends_the_call_with_the_goodbye(self):
        await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        await self.small.leaves()
        begun = self.now()
        await self.until(lambda: "end" in self.asked_for, 10)
        self.assertGreater(self.now() - begun, 3)
        self.assertLess(self.now() - begun, 5)
        await self.until(lambda: self.voice_desk._current is None, 10)
        await self.small.connects()
        ended = await self.ended("agent_gone")
        self.assertEqual(ended["record"][-1]["text"], "Goodbye.")

    async def test_an_agent_that_comes_back_goes_on_from_its_place(self):
        call = await self.takes_a_call()
        await self.small.leaves()
        await self.stt.hears("Hello?")
        await asyncio.sleep(2)
        await self.small.connects()
        await self.small.turn(1)
        await self.small.says(call, 1, 0, "I am here.")
        self.assertEqual(await self.small.heard(1), ("I am here.", True))
        await asyncio.sleep(5)
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_new_agent_reads_the_call_that_is_on_from_its_ring(self):
        call = await self.takes_a_call(GREETS)
        await self.small.heard(0)
        await self.stt.hears("Hello?")
        await self.small.turn(1)
        await self.small.leaves()
        other = self.small_agent()
        await other.connects()
        await other.turn(1)
        self.assertEqual(other.events, self.small.events)
        await other.says(call, 1, 0, "I took over.")
        self.assertEqual(await other.heard(1), ("I took over.", True))

    async def test_no_call_is_answered_without_a_brief_or_without_an_agent(self):
        await self.connected(None)
        self.shows("c7", "ringing")
        await asyncio.sleep(3)
        self.assertEqual(self.asked_for, [])
        await self.small.leaves()
        self.small.hello["incoming"] = BRIEF
        await self.small.ask("PUT", "/v1/agent", self.small.hello)
        await asyncio.sleep(3)
        self.assertEqual(self.asked_for, [])
        await self.small.connects()
        await self.is_on()
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_ring_that_is_over_is_told_once_and_the_next_is_answered(self):
        await self.serves()
        self.shows("c7", "ringing")
        await asyncio.sleep(1)
        self.caller_hangs_up()
        await asyncio.sleep(1)
        self.small = self.small_agent(incoming=GREETS)
        await self.small.connects()
        await self.ended("missed")
        await asyncio.sleep(1)
        self.assertEqual(len(self.small.events), 1)
        self.shows("c8", "ringing")
        await self.is_on()

    async def test_the_program_does_not_reach_the_call_service(self):
        await self.connected(None)
        with mock.patch.object(type(self.its_line), "contact") as contact:
            contact.state = "lost"
            status, no = await self.small.dials(BRIEF, NUMBER)
        self.assertEqual((status, no["error"]), (503, "unavailable"))


if __name__ == "__main__":
    unittest.main()
