import unittest
from unittest import mock

from puppetroid_voice import speech
from puppetroid_voice.speech import Context, Contexts, WrongSpeech

RATE = 24000


class Scene(unittest.TestCase):
    def setUp(self) -> None:
        self.contexts, self.at = Contexts(), 0

    def begins(self, name: str | None, kept: bool = False) -> Context | None:
        self.at += 1
        return self.contexts.begin(name, kept, self.at)

    def sounds(
        self, name: str | None, kept: bool = False, rate: int = RATE
    ) -> Context | None:
        return self.contexts.sound(name, kept, rate)

    def ends(self, name: str | None, kept: bool = False) -> Context | None:
        return self.contexts.end(name, kept)

    def says(self, name: str, kept: bool = False, heard: bool = True) -> None:
        context = self.begins(name, kept)
        assert context is not None
        self.sounds(name, kept)
        context.made = 10
        context.heard = 10 if heard else 4
        self.ends(name, kept)

    def interrupts(self, passes: bool = True) -> list[str]:
        self.at += 1
        cut = self.contexts.cut(self.at)
        assert cut is not None
        if passes:
            self.contexts.passes(self.at)
        return [context.name for context in cut]


class Refuses(Scene):
    def refuses(self, what: str) -> unittest.case._AssertRaisesContext[WrongSpeech]:
        return self.assertRaisesRegex(WrongSpeech, what)

    def test_speech_without_a_name(self):
        for does in (self.begins, self.sounds, self.ends):
            for name in (None, ""):
                with self.subTest(does=does.__name__), self.refuses("no name"):
                    does(name)

    def test_speech_before_its_start(self):
        for does in (self.sounds, self.ends):
            with self.subTest(does=does.__name__), self.refuses("not begun"):
                does("a")

    def test_a_name_that_comes_twice(self):
        self.begins("a")
        with self.refuses("began twice"):
            self.begins("a")
        self.ends("a")
        with self.refuses("began twice"):
            self.begins("a")
        self.says("b", heard=False)
        self.interrupts()
        with self.refuses("began twice"):
            self.begins("b")

    def test_a_context_that_ends_twice(self):
        self.says("a")
        with self.refuses("ended twice"):
            self.ends("a")

    def test_a_context_that_begins_inside_another_one(self):
        self.begins("a")
        with self.refuses("before the last one ended"):
            self.begins("b")

    def test_a_context_of_two_rates(self):
        self.begins("a")
        self.sounds("a", rate=24000)
        with self.refuses("changed its rate"):
            self.sounds("a", rate=16000)

    def test_a_context_that_may_be_cut_in_part(self):
        for kept in (True, False):
            with self.subTest(kept=kept):
                self.setUp()
                self.begins("a", kept)
                with self.refuses("cut in part"):
                    self.sounds("a", not kept)
                with self.refuses("cut in part"):
                    self.ends("a", not kept)

    def test_the_refusal_knows_the_name_and_does_not_say_it(self):
        with self.assertRaises(WrongSpeech) as refused:
            self.sounds("a table for nine")
        self.assertEqual(refused.exception.context_id, "a table for nine")
        self.assertNotIn("nine", str(refused.exception))


class Cuts(Scene):
    def test_an_interruption_ends_what_is_still_to_be_heard(self):
        self.says("heard")
        self.says("made", heard=False)
        self.begins("open")
        self.assertEqual(self.interrupts(), ["made", "open"])
        self.assertEqual(self.interrupts(), [])
        self.assertIsNone(self.contexts.open)

    def test_what_none_may_cut_goes_on(self):
        self.says("notice", kept=True, heard=False)
        self.begins("open", kept=True)
        self.assertEqual(self.interrupts(), [])
        self.assertIsNotNone(self.sounds("open", kept=True))
        self.assertIsNotNone(self.ends("open", kept=True))

    def test_late_speech_is_dropped(self):
        self.says("heard")
        self.begins("cut")
        self.interrupts()
        for name in ("heard", "cut"):
            self.assertIsNone(self.sounds(name, rate=8000))
        self.assertIsNone(self.ends("cut"))

    def test_one_interruption_that_comes_both_ways_cuts_once(self):
        self.begins("a")
        self.interrupts(passes=False)
        self.assertIsNone(self.contexts.cut(self.at))

    def test_a_voice_that_has_not_heard_of_the_interruption_speaks_for_nobody(self):
        self.interrupts(passes=False)
        self.assertTrue(self.contexts.lag)
        self.assertIsNone(self.begins("late"))
        self.assertIsNone(self.sounds("late"))
        self.assertIsNotNone(self.begins("notice", kept=True))
        self.ends("notice", kept=True)
        self.contexts.passes(self.at)
        self.assertFalse(self.contexts.lag)
        self.assertIsNone(self.sounds("late"))
        self.assertIsNotNone(self.begins("new"))

    def test_a_context_that_began_first_and_comes_behind_is_cut(self):
        began = self.at
        self.interrupts()
        self.assertIsNone(self.contexts.begin("old", False, began))
        self.assertIsNotNone(self.begins("new"))


class Remembers(Scene):
    def test_a_long_call_makes_no_list_without_end(self):
        with mock.patch.object(speech, "KNOWN", 5):
            waits = self.begins("waits", kept=True)
            self.ends("waits", kept=True)
            assert waits is not None
            waits.made = 10
            for number in range(20):
                self.says(str(number))
                self.assertIsNone(self.sounds(str(number)))
        known = [str(number) for number in range(20) if self.contexts.of(str(number))]
        self.assertEqual(known, ["16", "17", "18", "19"])
        self.assertIs(self.contexts.of("waits"), waits)


if __name__ == "__main__":
    unittest.main()
