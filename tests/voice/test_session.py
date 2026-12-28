import unittest
from dataclasses import dataclass

from puppetroid_voice.brief import Brief, Credential, End, Preset, Realtime
from puppetroid_voice.session import (
    CallId,
    Closing,
    HoldValue,
    Idle,
    Prepared,
    Reason,
    Running,
)


@dataclass(frozen=True)
class Phone:
    rate: int


CALL, HOLD = CallId("c7"), HoldValue("h1")
AUDIO = Phone(8000)
VOICE = Preset("a-vendor", "a-voice")
MODEL = Realtime("a-vendor", "a-model", Credential("a-key"), "Confirm.", VOICE, ())
BRIEF = Brief(MODEL, None, "Good evening.", None, End(300))


class Moves(unittest.TestCase):
    def test_a_call_takes_the_session_from_idle_back_to_idle(self):
        prepared = Idle().prepare(CALL, BRIEF)
        self.assertEqual(prepared, Prepared(CALL, BRIEF))
        running = prepared.run(HOLD, AUDIO)
        self.assertEqual(running, Running(CALL, HOLD, AUDIO))
        closing = running.close(Reason.ENDED)
        self.assertEqual(closing, Closing(CALL, Reason.ENDED))
        self.assertEqual(closing.rest(), Idle())

    def test_a_call_that_never_ran_closes_too(self):
        closing = Idle().prepare(CALL, BRIEF).close(Reason.LOST)
        self.assertEqual(closing, Closing(CALL, Reason.LOST))

    def test_a_running_session_closes_for_the_reason_it_is_given(self):
        running = Idle().prepare(CALL, BRIEF).run(HOLD, AUDIO)
        for reason in Reason:
            with self.subTest(reason=reason):
                self.assertEqual(running.close(reason), Closing(CALL, reason))

    def test_only_a_running_session_has_the_hold_and_the_audio(self):
        prepared = Idle().prepare(CALL, BRIEF)
        running = prepared.run(HOLD, AUDIO)
        self.assertIs(running.audio, AUDIO)
        self.assertEqual(running.hold, HOLD)
        for other in (Idle(), prepared, running.close(Reason.ASKED)):
            with self.subTest(other=type(other).__name__):
                self.assertFalse(hasattr(other, "hold"))
                self.assertFalse(hasattr(other, "audio"))
                self.assertNotIn("h1", repr(other))

    def test_a_move_leaves_the_state_it_started_from(self):
        prepared = Idle().prepare(CALL, BRIEF)
        prepared.run(HOLD, AUDIO)
        prepared.close(Reason.FAILED)
        self.assertEqual(prepared, Prepared(CALL, BRIEF))


class Holds(unittest.TestCase):
    def test_a_hold_has_a_value(self):
        for blank in ("", " \t"):
            with self.subTest(blank=blank), self.assertRaises(ValueError):
                HoldValue(blank)

    def test_a_hold_does_not_show_its_value(self):
        running = Idle().prepare(CALL, BRIEF).run(HOLD, AUDIO)
        for thing in (HOLD, running):
            for text in (repr(thing), str(thing), f"{thing}"):
                self.assertIn("HoldValue", text)
                self.assertNotIn("h1", text)


class Ids(unittest.TestCase):
    def test_two_ids_of_one_kind_with_one_value_are_the_same(self):
        self.assertEqual(CallId("x"), CallId("x"))
        self.assertEqual(len({HoldValue("x"), HoldValue("x")}), 1)

    def test_ids_of_two_kinds_are_never_the_same(self):
        ids = [CallId("1"), HoldValue("1")]
        self.assertEqual(len(set(ids)), 2)
        for at, one in enumerate(ids):
            for other in ids[at + 1 :]:
                self.assertNotEqual(one, other)


if __name__ == "__main__":
    unittest.main()
