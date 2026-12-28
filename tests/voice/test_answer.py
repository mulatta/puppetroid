import random
import unittest
from functools import partial

from puppetroid_voice.answer import Heard, OutOfPlace, Script, Speech
from puppetroid_voice.speech import Contexts

ANSWER = "Two tables are free. Shall I book one? "


class Voice:
    def __init__(self) -> None:
        self.script = Script()
        self.contexts = Contexts()

    def reads(
        self, speech: Speech, context: str, words: str, samples: int, ends: bool = True
    ) -> None:
        self.script.reads(speech, context, words)
        begun = self.contexts.begin(context, kept=False, at=0)
        assert begun is not None
        begun.made = samples
        if ends:
            self.contexts.end(context, kept=False)

    def says(self, text: str, *sentences: tuple[str, str, int]) -> Speech:
        speech = self.script.begins(1)
        speech.take(0, text)
        for context, words, samples in sentences:
            self.reads(speech, context, words, samples)
        speech.passed = True
        return speech

    def two(self) -> Speech:
        return self.says(
            ANSWER,
            ("a", "Two tables are free.", 2000),
            ("b", "Shall I book one?", 1700),
        )

    def reached(self, **heard: int) -> dict[Speech, Heard]:
        for name, samples in heard.items():
            context = self.contexts.of(name)
            assert context is not None
            context.heard = samples
        return self.script.reached(self.contexts)


class Takes(unittest.TestCase):
    def test_pieces_in_their_places_make_the_text(self):
        speech = Speech(1)
        new = [speech.take(at, text) for at, text in ((0, "Two "), (4, "tables."))]
        self.assertEqual(new, ["Two ", "tables."])
        self.assertEqual(speech.text, "Two tables.")

    def test_a_piece_that_comes_twice_is_new_once(self):
        speech = Speech(1)
        speech.take(0, "Two ")
        self.assertEqual(speech.take(0, "Two "), "")
        self.assertEqual(speech.text, "Two ")

    def test_the_whole_text_brings_what_was_missing(self):
        speech = Speech(1)
        speech.take(0, "Two ")
        self.assertEqual(speech.take(0, "Two tables."), "tables.")
        self.assertEqual(speech.text, "Two tables.")

    def test_a_piece_past_the_end_says_where_the_text_goes_on(self):
        speech = Speech(1)
        speech.take(0, "Two ")
        with self.assertRaises(OutOfPlace) as no:
            speech.take(5, "tables.")
        self.assertEqual(no.exception.at, 4)
        self.assertEqual(speech.text, "Two ")

    def test_another_text_in_the_place_of_the_first_is_refused(self):
        speech = Speech(1)
        speech.take(0, "Two tables")
        for at, text in ((0, "Three tables"), (4, "chairs"), (4, "x")):
            with self.subTest(text=text), self.assertRaises(OutOfPlace) as no:
                speech.take(at, text)
            self.assertEqual(no.exception.at, 10)
        self.assertEqual(speech.text, "Two tables")

    def test_a_place_counts_characters_and_not_bytes(self):
        speech = Speech(1)
        speech.take(0, "네, ")
        self.assertEqual(speech.take(3, "두 자리요."), "두 자리요.")

    def test_any_cut_of_a_text_with_repeats_gives_the_text(self):
        chance = random.Random(1)
        for _ in range(200):
            speech, new = Speech(1), ""
            while speech.text != ANSWER:
                at = chance.randint(0, len(speech.text))
                new += speech.take(at, ANSWER[at : at + chance.randint(0, 9)])
            self.assertEqual(new, ANSWER)


class Hears(unittest.TestCase):
    def setUp(self) -> None:
        self.voice = Voice()

    def test_an_answer_that_was_played_to_its_end_is_heard_whole(self):
        speech = self.voice.two()
        heard = self.voice.reached(a=2000, b=1700)
        self.assertEqual(heard, {speech: Heard(ANSWER, True)})

    def test_an_answer_that_goes_on_is_not_whole(self):
        speech = self.voice.two()
        speech.passed = False
        heard = self.voice.reached(a=2000, b=1700)
        text = "Two tables are free. Shall I book one?"
        self.assertEqual(heard, {speech: Heard(text, False)})

    def test_a_cut_sentence_is_heard_up_to_a_whole_word(self):
        speech = self.voice.two()
        for heard, text in (
            (0, ""),
            (200, ""),
            (400, "Two"),
            (1050, "Two tables"),
            (1999, "Two tables are"),
            (2000, "Two tables are free."),
        ):
            with self.subTest(heard=heard):
                told = self.voice.reached(a=heard)
                self.assertEqual(told, {speech: Heard(text, False)})

    def test_a_sentence_whose_sound_still_comes_counts_only_once_it_is_whole(self):
        speech = self.voice.script.begins(1)
        speech.take(0, ANSWER)
        self.voice.reads(speech, "a", "Two tables are free.", 1000, ends=False)
        self.assertEqual(self.voice.reached(a=900), {speech: Heard("", False)})

    def test_sentences_in_one_context_share_its_sound(self):
        speech = self.voice.says(ANSWER, ("a", "Two tables are free.", 3800))
        self.voice.script.reads(speech, "a", "Shall I book one?")
        text = "Two tables are free. Shall"
        self.assertEqual(self.voice.reached(a=2600), {speech: Heard(text, False)})

    def test_the_same_words_twice_are_two_places_of_the_text(self):
        speech = self.voice.says(
            "Yes. Yes. No.", ("a", "Yes.", 400), ("b", "Yes.", 400), ("c", "No.", 300)
        )
        told = self.voice.reached(a=400, b=400)
        self.assertEqual(told, {speech: Heard("Yes. Yes.", False)})

    def test_words_that_the_text_does_not_hold_are_no_place_in_it(self):
        speech = self.voice.says("Dr. No.", ("a", "Doctor No.", 900))
        self.assertEqual(self.voice.reached(a=800), {speech: Heard("", False)})

    def test_an_answer_with_nothing_to_say_was_heard_whole(self):
        for text in ("", " \n"):
            with self.subTest(text=text):
                voice = Voice()
                speech = voice.says(text)
                self.assertEqual(voice.reached(), {speech: Heard(text, True)})

    def test_words_that_brought_no_sound_were_not_heard(self):
        for sentences in ((), (("a", "Hello.", 0),)):
            with self.subTest(sentences=sentences):
                voice = Voice()
                speech = voice.says("Hello.", *sentences)
                self.assertEqual(voice.reached(), {speech: Heard("", False)})

    def test_a_sentence_without_sound_is_no_end_of_what_was_heard(self):
        speech = self.voice.says("One. Two.", ("a", "One.", 400), ("b", "Two.", 0))
        self.assertEqual(self.voice.reached(a=400), {speech: Heard("One.", False)})

    def test_what_is_settled_is_not_told_again(self):
        self.voice.script.settled(self.voice.two())
        self.assertEqual(self.voice.reached(a=2000, b=1700), {})

    def test_a_sentence_on_its_way_does_not_bring_a_settled_answer_back(self):
        speech = self.voice.two()
        self.voice.script.settled(speech)
        self.voice.reads(speech, "c", "Shall I book one?", 1700)
        after = self.voice.script.begins(2)
        self.assertEqual(self.voice.reached(c=10), {after: Heard("", False)})

    def test_a_later_answer_is_told_beside_an_earlier_one(self):
        first = self.voice.two()
        second = self.voice.says("Hello there.", ("c", "Hello there.", 1200))
        self.assertEqual(
            self.voice.reached(a=2000, b=1700, c=700),
            {first: Heard(ANSWER, True), second: Heard("Hello", False)},
        )

    def test_an_answer_sounds_until_its_last_context_is_heard_or_cut(self):
        speech = self.voice.two()
        sounds = partial(self.voice.script.sounds, speech, self.voice.contexts)
        self.voice.reached(a=2000, b=100)
        self.assertTrue(sounds())
        self.voice.contexts.cut(1)
        self.assertFalse(sounds())

    def test_more_sound_never_gives_less_text(self):
        speech = self.voice.two()
        before = ""
        for heard in range(0, 3701, 7):
            told = self.voice.reached(a=min(heard, 2000), b=max(heard - 2000, 0))
            now = told[speech].text
            self.assertTrue(ANSWER.startswith(now))
            self.assertGreaterEqual(len(now), len(before))
            before = now


if __name__ == "__main__":
    unittest.main()
