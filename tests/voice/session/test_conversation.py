import asyncio
import unittest
from dataclasses import replace
from typing import Any, cast

from audio_helper.clock import Clock
from fakewire import BRIEF

from puppetroid.call_client.line import Ended, Lost, NotPlaced, Refused, Unsure
from puppetroid_voice.brief import Waits
from puppetroid_voice.conversation import Conversation, Leave, NoTurn, Say, cause
from puppetroid_voice.phone import Talk
from puppetroid_voice.session import CallId, HoldValue, Running
from puppetroid_voice.speech import Contexts

ANSWER = "Seven is free. Shall I book it?"
HOLD = HoldValue("h1")


class FakeTalk:
    def __init__(self, seconds_left: int = 600) -> None:
        self.contexts = Contexts()
        self.seconds_left = seconds_left

    def says(self, context: str, samples: int = 1000) -> None:
        begun = self.contexts.begin(context, kept=False, at=0)
        assert begun is not None
        begun.made = samples
        self.contexts.end(context, kept=False)

    def plays(self, context: str, heard: int) -> None:
        known = self.contexts.of(context)
        assert known is not None
        known.heard = heard


class Causes(unittest.TestCase):
    def test_each_end_of_a_call_has_a_cause(self):
        for over, placing, why, detail in (
            (Ended("remote"), False, "hung_up", "remote"),
            (Ended("remote"), True, "no_answer", "remote"),
            (Ended("time_limit"), True, "no_answer", "time_limit"),
            (Ended("time_limit"), False, "time", "time_limit"),
            (Ended("audio_link"), False, "phone", "audio_link"),
            (Ended("link"), True, "phone", "link"),
            (Ended("client"), False, "voice_failed", None),
            (None, False, "voice_failed", None),
            (Lost("taken"), False, "taken", "taken"),
            (Lost("answered"), False, "taken", "answered"),
            (Lost("restarted"), False, "phone", "restarted"),
            (NotPlaced("busy"), True, "not_placed", "busy"),
            (Refused(403, "dial_not_allowed"), True, "not_placed", "dial_not_allowed"),
            (Refused(500, None), True, "not_placed", "500"),
            (Refused(404, "not_found"), False, "phone", "not_found"),
            (Unsure(), True, "phone", "unknown"),
        ):
            with self.subTest(over=over, placing=placing):
                direction = "outgoing" if placing else "incoming"
                told = cause(over, direction, was_on=not placing)
                self.assertEqual(told, (why, detail))


class Scene(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock
    brief = BRIEF

    async def asyncSetUp(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.call = Conversation(self.brief, self._tell, "incoming")
        self.talk = FakeTalk()
        self.runs(self.talk)

    def _tell(self, name: str, data: dict[str, Any]) -> int:
        self.events.append((name, data))
        return len(self.events)

    def runs(self, talk: FakeTalk) -> None:
        self.call.takes(Running(CallId("c7"), HOLD, cast(Talk, talk)))


class Opens(Scene):
    brief = replace(BRIEF, patience=Waits(first_ms=1000))

    def said(self) -> list[str]:
        orders = [
            self.call.orders.get_nowait() for _ in range(self.call.orders.qsize())
        ]
        return [order.text for order in orders if isinstance(order, Say)]

    async def test_the_first_sentence_waits_for_a_silence(self):
        await asyncio.sleep(0.9)
        self.assertEqual(self.said(), [])
        await asyncio.sleep(0.2)
        self.assertEqual(self.said(), ["Hello."])

    async def test_a_greeting_is_answered_with_the_first_sentence_at_once(self):
        self.call.speaks(True)
        self.call.guesses("Yes?", final=True)
        self.call.speaks(False)
        self.assertEqual(self.said(), [])
        self.call.asks("Yes?")
        self.assertEqual(self.said(), ["Hello."])
        name, told = self.events[-1]
        self.assertEqual((name, told["state"]), ("call", "on"))
        self.assertEqual(told["record"], [{"who": "person", "text": "Yes?"}])
        await asyncio.sleep(5)
        self.assertEqual(self.said(), [])
        self.call.asks("Who is this?")
        name, told = self.events[-1]
        self.assertEqual((name, told["turn"]), ("turn", 1))

    async def test_a_greeting_holds_the_first_sentence_back_until_it_ends(self):
        await asyncio.sleep(0.9)
        self.call.speaks(True)
        await asyncio.sleep(3)
        self.assertEqual(self.said(), [])
        self.call.asks("Yes, this is the bakery.")
        self.assertEqual(self.said(), ["Hello."])

    async def test_a_noise_is_no_greeting(self):
        self.call.speaks(True)
        self.call.speaks(False)
        await asyncio.sleep(0.9)
        self.assertEqual(self.said(), [])
        self.call.asks("")
        self.assertEqual(self.said(), ["Hello."])
        self.assertEqual([told["record"] for name, told in self.events], [[]])

    async def test_a_noise_that_nothing_follows_begins_the_silence_again(self):
        await asyncio.sleep(0.5)
        self.call.speaks(True)
        await asyncio.sleep(2)
        self.call.speaks(False)
        await asyncio.sleep(0.9)
        self.assertEqual(self.said(), [])
        await asyncio.sleep(0.2)
        self.assertEqual(self.said(), ["Hello."])

    async def test_another_rate_of_the_call_begins_the_silence_again(self):
        self.call.speaks(True)
        self.runs(FakeTalk())
        await asyncio.sleep(1.1)
        self.assertEqual(self.said(), ["Hello."])

    async def test_a_call_that_ends_during_the_wait_says_no_first_sentence(self):
        self.call.finish("agent")
        await asyncio.sleep(2)
        self.call.asks("Yes?")
        self.assertEqual(self.said(), [])


class Turns(Scene):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.first = self.call.orders.get_nowait()
        self.events.clear()

    def answers(self, turn: int = 1, context: str = "a") -> None:
        self.call.asks("A table.")
        self.call.say(turn, 0, ANSWER, "end")
        said = self.call.orders.get_nowait()
        assert isinstance(said, Say)
        self.call.reads(said.speech, context, "Seven is free.")
        self.talk.says(context)

    def heard(self) -> list[tuple[int, str, bool]]:
        return [
            (told["turn"], told["text"], told["whole"])
            for name, told in self.events
            if name == "heard" and told["turn"]
        ]

    def stops(self) -> None:
        self.call.stops()

    def is_cut(self) -> None:
        self.talk.contexts.cut(1)
        self.call.was_cut()

    async def test_what_was_heard_is_told_in_whatever_order_a_cut_is_learned(self):
        for steps in ((self.stops, self.is_cut), (self.is_cut, self.stops)):
            with self.subTest(steps=[step.__name__ for step in steps]):
                await self.asyncSetUp()
                self.answers()
                self.talk.plays("a", 600)
                for step in steps:
                    self.assertEqual(self.heard(), [])
                    step()
                self.assertEqual(self.heard(), [(1, "Seven is", False)])

    async def test_a_cut_that_is_learned_late_leaves_the_next_turn_alone(self):
        self.answers()
        self.talk.plays("a", 600)
        self.call.stops()
        self.call.asks("For six.")
        self.assertEqual(self.heard(), [(1, "Seven is", False)])
        self.is_cut()
        self.assertEqual(len(self.heard()), 1)
        self.assertEqual(self.call.say(2, 0, "Six.", "more"), (4, "open"))

    async def test_an_answer_that_was_heard_so_far_is_settled_when_it_is_cut(self):
        self.answers()
        self.talk.plays("a", 1000)
        self.call.stops()
        self.assertEqual(self.heard(), [(1, "Seven is free.", False)])

    async def test_a_turn_that_got_no_answer_yet_is_settled_when_it_is_cut(self):
        self.call.asks("A table")
        self.call.stops()
        self.assertEqual(self.heard(), [(1, "", False)])

    async def test_a_turn_without_an_interruption_ends_the_answer_before_it(self):
        self.answers()
        self.talk.plays("a", 1000)
        self.call.asks("For six.")
        self.assertEqual(self.heard(), [(1, "Seven is free.", False)])

    async def test_another_rate_of_the_call_ends_the_answer_and_no_greeting_comes(self):
        self.answers()
        self.talk.plays("a", 600)
        self.runs(FakeTalk())
        self.assertEqual(self.heard(), [(1, "Seven is", False)])
        self.assertTrue(self.call.orders.empty())
        names = [name for name, _ in self.events]
        self.assertEqual(names, ["heard", "turn", "heard"])

    async def test_the_first_reason_to_end_a_call_is_the_one_that_is_told(self):
        self.call.finish("agent_silent")
        self.call.finish("agent")
        self.call.asks("Hello?")
        self.call.guesses("Hello?", final=True)
        self.assertIsInstance(self.call.orders.get_nowait(), Leave)
        self.assertTrue(self.call.orders.empty())
        self.call.ends(Ended("remote"))
        (*_, (name, told)) = self.events
        self.assertEqual((name, told["why"]), ("call", "agent_silent"))
        self.assertNotIn("turn", [name for name, _ in self.events])

    async def test_a_call_that_a_person_took_first_is_not_told(self):
        events: list[str] = []
        call = Conversation(
            BRIEF, lambda name, _: len(events.append(name) or "x"), "incoming"
        )
        call.ends(Lost("answered"))
        self.assertEqual(events, [])

    async def test_a_turn_has_an_answer_only_after_it_was_asked(self):
        with self.assertRaises(NoTurn):
            self.call.say(1, 0, "Hello.", "end")
        self.assertEqual(self.call.say(0, 0, "Hi.", "end"), (len("Hello."), "over"))

    async def test_a_guess_holds_what_was_said_of_the_turn_so_far(self):
        for text, final in (("A", False), ("A table", True), ("for", False)):
            self.call.guesses(text, final)
        self.call.guesses("for", final=False)
        self.call.asks("A table for four.")
        self.call.guesses("Yes", final=False)
        guesses = [told["text"] for name, told in self.events if name == "guess"]
        self.assertEqual(guesses, ["A", "A table", "A table for", "Yes"])

    async def test_a_call_ends_by_itself_after_the_time_of_its_brief(self):
        await asyncio.sleep(BRIEF.end.seconds - 1)
        self.assertFalse(self.call.leaving)
        await asyncio.sleep(2)
        self.assertTrue(self.call.leaving)

    async def test_the_agent_is_told_before_the_time_of_the_brief_is_over(self):
        await asyncio.sleep(BRIEF.end.seconds - BRIEF.end.notice_s - 1)
        self.assertEqual(self.events, [])
        await asyncio.sleep(2)
        told = {"call": self.call.id, "seconds_left": BRIEF.end.notice_s}
        self.assertEqual(self.events, [("closing", told)])

    async def test_a_call_that_ends_already_tells_no_notice(self):
        self.call.finish("agent")
        await asyncio.sleep(BRIEF.end.seconds - 1)
        self.assertEqual(self.events, [])

    async def test_a_talk_that_is_shorter_than_the_notice_tells_it_at_the_start(self):
        call = Conversation(BRIEF, self._tell, "incoming")
        call.takes(Running(CallId("c7"), HOLD, cast(Talk, FakeTalk(20))))
        await asyncio.sleep(0.1)
        told = [data["seconds_left"] for name, data in self.events if name == "closing"]
        self.assertEqual(told, [10])

    async def test_a_call_leaves_the_last_seconds_of_the_service_to_the_goodbye(self):
        for left, talks_s in ((600, 60), (75, 60), (50, 35), (10, 5), (0, 0)):
            with self.subTest(left=left):
                call = Conversation(BRIEF, self._tell, "incoming")
                talk = cast(Talk, FakeTalk(left))
                call.takes(Running(CallId("c7"), HOLD, talk))
                await asyncio.sleep(talks_s - 0.5)
                self.assertFalse(call.leaving)
                await asyncio.sleep(1)
                self.assertTrue(call.leaving)


if __name__ == "__main__":
    unittest.main()
