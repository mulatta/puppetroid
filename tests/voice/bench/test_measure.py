import unittest
from collections.abc import Sequence

from fate import Fate
from measure import (
    Interruption,
    Measured,
    NotInterrupted,
    Stage,
    Unanswered,
    measure,
)
from naming import named
from record import (
    Asked,
    Began,
    Believed,
    Cleared,
    Closed,
    Event,
    Finished,
    Given,
    HungUp,
    Marked,
    Opened,
    Reached,
    Record,
    Returned,
    Sent,
    Sounded,
    Thought,
    Tick,
    Told,
    Wrote,
)
from script import After, Into, Pause, Piece, Reader, Script, Speech, Turn

RATE = 1000
READER = Reader(first_ms=0, character_ms=1, pieces=(16,), speed=1)
MS = 1_000_000


def speech(ms: int = 40) -> Speech:
    return Speech(ms, "hello", started_ms=0, final_ms=0)


def script(*turns: Turn) -> Script:
    return Script(turns, After(0), READER)


ONE = script(Turn(After(0), (speech(),), (Piece(0, "yes"),)))
TWO = script(*ONE.turns, Turn(Into(40), (speech(),), (Piece(0, "yes"),)))


def answer(
    at: int, turn: int, first: int, count: int, *, ask: int | None = None
) -> list[Event]:
    return [
        Began((at - 40) * MS, turn, 0),
        Finished(at * MS, turn, 0),
        Given((at + 1) * MS, named(40 * turn, 40)),
        Reached((at + 3) * MS, named(40 * turn, 40)),
        Wrote((at + 7) * MS, turn, 0, "final"),
        Asked((at + 15) * MS, turn),
        Thought((at + 31) * MS, "yes"),
        Told((at + 63) * MS, "yes"),
        Sounded((at + 127) * MS, turn if ask is None else ask, first, count),
        Sent((at + 255) * MS, named(first, count)),
    ]


def ticks(start: int, *played: bytes) -> list[Tick]:
    return [
        Tick((start + 20 * at) * MS, 0, samples) for at, samples in enumerate(played)
    ]


def record(events: Sequence[Event], heard: Sequence[Tick]) -> Record:
    return Record(RATE, sorted(events, key=lambda event: event.at), list(heard))


class AnswerTest(unittest.TestCase):
    def test_the_stages_part_the_whole_wait(self):
        got = measure(
            ONE, record(answer(100, 0, 0, 20), ticks(340, bytes(40), named(0, 20)))
        )
        (told,) = got.answers
        self.assertEqual(
            told.stages,
            {
                Stage.CARRY: 1,
                Stage.HEAR: 2,
                Stage.WRITE: 4,
                Stage.DECIDE: 8,
                Stage.THINK: 16,
                Stage.MORE: 0,
                Stage.GATHER: 32,
                Stage.READ: 64,
                Stage.SPEAK: 128,
                Stage.QUEUE: 0,
                Stage.LEAVE: 5,
            },
        )
        self.assertEqual(told.total, 260)
        self.assertEqual(told.added, 2 + 8 + 32 + 128)
        self.assertEqual(told.share, told.added)

    def test_the_wait_for_the_rest_of_a_sentence_is_the_agents(self):
        events = answer(100, 0, 0, 20)
        events[6:7] = [
            Thought(101 * MS + 20 * MS, "Glad"),
            Thought(151 * MS, "ly. I"),
            Thought(153 * MS, " can"),
        ]
        events[8] = Told(163 * MS, "Gladly.")
        got = measure(ONE, record(events, ticks(340, bytes(40), named(0, 20))))
        stages = got.answers[0].stages
        self.assertEqual(
            [stages[one] for one in (Stage.THINK, Stage.MORE, Stage.GATHER)],
            [6, 30, 12],
        )

    def test_a_build_may_wait_for_the_text_that_follows_a_sentence(self):
        events = answer(100, 0, 0, 20)
        events[6:8] = [
            Thought(121 * MS, "Gladly."),
            Thought(141 * MS, " I"),
            Told(153 * MS, "Gladly."),
        ]
        got = measure(ONE, record(events, ticks(340, bytes(40), named(0, 20))))
        (told,) = got.answers
        assert told.added is not None and told.share is not None
        self.assertEqual(told.stages[Stage.GATHER], 32)
        self.assertEqual(told.added - told.share, 20)

    def test_silence_that_the_build_sends_first_is_its_own_delay(self):
        quiet = Sent(350 * MS, bytes(1000))
        sound = named(0, 20)
        cases = (
            ("sent at once", [quiet, Sent(355 * MS, sound)], 495),
            ("sent in time", [quiet, Sent(600 * MS, sound)], 250),
            ("in one piece", [Sent(350 * MS, bytes(1000) + sound)], 500),
            ("sent too early to matter", [quiet, Sent(850 * MS, sound)], 0),
        )
        for name, sent, queued in cases:
            with self.subTest(name):
                events = [*answer(100, 0, 0, 20)[:-1], *sent]
                played = ticks(355, *[bytes(40)] * 25, sound)
                (told,) = measure(ONE, record(events, played)).answers
                self.assertEqual(told.stages[Stage.QUEUE], queued)
                self.assertEqual(told.stages[Stage.SPEAK], 850 - 227 - queued)
                self.assertEqual(told.stages[Stage.LEAVE], 5)
                self.assertEqual(told.total, 755)

    def test_silence_that_was_cleared_holds_nothing_up(self):
        events = [
            *answer(100, 0, 0, 20)[:-1],
            Sent(350 * MS, bytes(1000)),
            Cleared(351 * MS),
            Sent(355 * MS, named(0, 20)),
        ]
        (told,) = measure(ONE, record(events, ticks(360, named(0, 20)))).answers
        self.assertEqual(told.stages[Stage.QUEUE], 0)

    def test_a_turn_with_no_sound_is_no_number(self):
        with self.assertRaises(Unanswered) as caught:
            measure(ONE, record(answer(100, 0, 0, 20), ticks(340, bytes(40))))
        self.assertEqual(caught.exception.turn, 0)

    def test_the_sound_of_a_later_turn_answers_no_earlier_one(self):
        late = script(*ONE.turns, Turn(After(0), (speech(),), (Piece(0, "yes"),)))
        events = [*answer(100, 0, 0, 20)[:6], *answer(200, 1, 0, 20)]
        with self.assertRaises(Unanswered) as caught:
            measure(late, record(events, ticks(500, named(0, 20))))
        self.assertEqual(caught.exception.turn, 0)

    def test_the_stages_are_those_of_the_last_ask(self):
        early = [Asked(90 * MS, 0), Thought(91 * MS, "yes"), Told(92 * MS, "yes")]
        got = measure(
            ONE,
            record(
                [*early, *answer(100, 0, 0, 20, ask=1)],
                ticks(340, bytes(40), named(0, 20)),
            ),
        )
        self.assertEqual(got.answers[0].stages[Stage.DECIDE], 8)

    def test_a_sound_in_the_pause_of_a_sentence_is_counted(self):
        paused = script(
            Turn(After(0), (speech(20), Pause(60), speech(20)), (Piece(0, "yes"),))
        )
        events = [
            Began(100 * MS, 0, 0),
            Finished(100 * MS, 0, 0),
            Asked(101 * MS, 0),
            Thought(102 * MS, "yes"),
            Told(103 * MS, "yes"),
            Sounded(104 * MS, 0, 0, 60),
            Sent(105 * MS, named(0, 60)),
            Began(180 * MS, 0, 1),
            Finished(180 * MS, 0, 1),
            Cleared(181 * MS),
            Believed(181 * MS, 40),
            *answer(180, 0, 60, 20)[2:4],
            Wrote(187 * MS, 0, 1, "final"),
            *answer(180, 0, 60, 20, ask=1)[5:],
        ]
        played = ticks(
            120,
            bytes(40),
            named(0, 20),
            named(20, 20),
            *[bytes(40)] * 13,
            named(60, 20),
        )
        got = measure(paused, record(events, played))
        self.assertEqual(got.answers[0].talked_over, 40)
        self.assertEqual([cut.part for cut in got.interruptions], [1])


class InterruptionTest(unittest.TestCase):
    def cut(
        self,
        *,
        clear: int | None = 605,
        after: bytes = b"",
        believed: int = 40,
        told: int = 606,
        played: Sequence[bytes] = (),
        first: Sequence[Event] = (),
        more: Sequence[Event] = (),
    ) -> Interruption:
        events = [
            *(first or answer(200, 0, 0, 100)),
            *answer(640, 1, 100, 20),
            Believed(told * MS, believed),
            *more,
        ]
        if clear is not None:
            events.append(Cleared(clear * MS))
        if after:
            events.append(Sent((clear or 0) * MS + 1, after))
        heard = ticks(560, *(played or (named(0, 20), named(20, 20), bytes(40))))
        answered = ticks(900, named(100, 20))
        got = measure(TWO, record(events, [*heard, *answered]))
        (found,) = got.interruptions
        return found

    def test_a_clean_cut(self):
        got = self.cut()
        self.assertEqual((got.turn, got.part), (1, 0))
        self.assertEqual(got.clear_ms, 5)
        self.assertEqual(got.silence_ms, 0)
        self.assertEqual((got.clears, got.sent_after, got.left_after), (1, 0, 0))
        self.assertEqual(got.last_left_ms, -25)
        self.assertEqual(got.heard_error, 0)
        self.assertTrue(got.all_sent)

    def test_sound_that_left_after_the_clear(self):
        four = tuple(named(20 * at, 20) for at in range(4))
        self.assertIsNone(self.cut(clear=595, played=(*four[:3], bytes(40))).clear_ms)

        got = self.cut(played=four, told=621)
        self.assertEqual(got.silence_ms, 40)
        self.assertEqual(got.left_after, 20)
        self.assertEqual(got.heard_error, 40 - 80)

    def test_the_old_sound_that_leaves_late_after_the_clear(self):
        for clear, late in ((619, 1), (601, 19)):
            with self.subTest(clear=clear):
                played = tuple(named(20 * at, 20) for at in range(4))
                got = self.cut(clear=clear, played=played)
                self.assertEqual((got.left_after, got.last_left_ms), (20, late))

    def test_a_piece_sent_after_the_clear_is_no_part_of_the_heard_position(self):
        got = self.cut(
            after=named(90, 10),
            played=(named(0, 20), named(20, 20), bytes(40), named(90, 10) + bytes(20)),
            told=630,
        )
        self.assertEqual(got.sent_after, 10)
        self.assertEqual(got.left_after, 10)
        self.assertEqual(got.heard_error, 0)

    def test_sound_that_is_sent_again_leaves_the_heard_position_as_it_was(self):
        for heard in (bytes(40), named(20, 20)):
            with self.subTest(heard=heard):
                got = self.cut(
                    after=named(20, 20), played=(named(0, 20), named(20, 20), heard)
                )
                self.assertEqual((got.sent_after, got.heard_error), (20, 0))

    def test_the_heard_position_is_that_of_the_moment_it_was_told(self):
        played = [named(20 * at, 20) for at in range(4)]
        self.assertEqual(self.cut(clear=639, told=610, played=played).heard_error, -20)
        self.assertEqual(self.cut(clear=639, told=630, played=played).heard_error, -40)

    def test_the_error_of_the_heard_position_has_a_sign(self):
        self.assertEqual(self.cut(believed=57).heard_error, 17)
        self.assertEqual(self.cut(believed=0).heard_error, -40)

    def test_what_the_marks_had_told_the_build(self):
        made = answer(200, 0, 0, 100)[:-1]
        sent = [Sent(455 * MS, named(0, 20)), Sent(460 * MS, named(20, 80))]
        one, two = Marked(456 * MS, "1"), Marked(470 * MS, "2")
        same = Marked(470 * MS, "1")
        after = Marked(605 * MS + 1, "3")
        cases = (
            ("none came back", [one, two], [], 40, 40, 0),
            ("nothing is claimed", [one, two], [], 0, 0, 0),
            ("less", [one, two], [Returned(581 * MS, "1")], 0, 0, 20),
            ("the same", [one, two], [Returned(581 * MS, "1")], 20, 0, 0),
            ("more", [one, two], [Returned(581 * MS, "1")], 40, 20, 0),
            ("just back, not used", [one, two], [Returned(604 * MS, "1")], 0, 0, 0),
            ("just back, used", [one, two], [Returned(604 * MS, "1")], 20, 0, 0),
            ("after the clear", [one, two], [Returned(605 * MS + 1, "1")], 20, 20, 0),
            ("sent after it", [after], [Returned(606 * MS - 1, "3")], 100, 100, 0),
            ("a name twice", [one, same], [Returned(581 * MS, "1")], 100, 80, 0),
            ("a name twice, used", [one, same], [Returned(581 * MS, "1")], 20, 0, 0),
        )
        for name, asked, back, believed, unproved, unused in cases:
            with self.subTest(name):
                got = self.cut(
                    first=[*made, *sent], believed=believed, more=[*asked, *back]
                )
                self.assertEqual((got.unproved, got.unused), (unproved, unused))

    def test_all_is_sent_only_when_every_piece_went_out_before_the_caller(self):
        head = answer(200, 0, 0, 100)[:-1]
        for first, late in ((0, 601), (20, 455)):
            with self.subTest(first=first):
                sent = Sent(late * MS, named(first, 100 - first))
                got = self.cut(first=[*head, Sent(455 * MS, named(80, 20)), sent])
                self.assertFalse(got.all_sent)

    def test_the_clears_of_one_interruption_are_counted(self):
        for at, clears in ((606, 2), (899, 2), (599, 1)):
            with self.subTest(at=at):
                got = self.cut(more=[Cleared(at * MS)])
                self.assertEqual((got.clears, got.clear_ms), (clears, 5))

    def test_a_build_that_never_clears(self):
        played = [named(20 * at, 20) for at in range(5)]
        got = self.cut(clear=None, played=played)
        self.assertIsNone(got.clear_ms)
        self.assertEqual(got.silence_ms, 60)

    def test_a_bot_that_was_silent_was_not_interrupted(self):
        for end in (40, 60):
            with self.subTest(end=end):
                events = [*answer(200, 0, 0, end), *answer(640, 1, end, 20)]
                heard = [
                    *ticks(480, named(0, 20), named(20, 20)),
                    *ticks(900, named(end, 20)),
                ]
                with self.assertRaises(NotInterrupted):
                    measure(TWO, record(events, heard))


class SoundTest(unittest.TestCase):
    def test_a_loss_a_silence_and_a_stranger(self):
        events = answer(100, 0, 0, 80)
        events[-1] = Sent(355 * MS, named(0, 20) + bytes(20) + named(30, 40))
        played = ticks(
            360,
            named(0, 20),
            bytes(20) + named(30, 10),
            named(40, 20),
            named(60, 10) + b"\x01\x00" * 3 + bytes(14),
        )
        got = measure(ONE, record(events, played))
        counts = {fate: got.out.fates.count(fate) for fate in Fate}
        self.assertEqual(
            {fate: count for fate, count in counts.items() if count},
            {Fate.PLAYED: 60, Fate.SILENCED: 10, Fate.LOST: 10},
        )
        self.assertEqual(got.out.strange, 3)
        self.assertEqual(
            got.out.where,
            {
                Fate.SILENCED: ["answer to turn 0, middle: 10 samples silenced"],
                Fate.LOST: ["answer to turn 0, end: 10 samples lost"],
            },
        )

    def test_the_delay_of_a_first_sound_that_never_came_is_no_number(self):
        events = answer(100, 0, 0, 40)
        events[-1] = Sent(355 * MS, named(20, 20))
        got = measure(ONE, record(events, ticks(360, named(20, 20))))
        (told,) = got.answers
        self.assertEqual(told.stages[Stage.READ], 64)
        self.assertIsNone(told.stages[Stage.SPEAK])
        self.assertEqual((told.added, told.total), (None, None))

    def test_the_delay_of_a_first_sound_out_of_its_place_is_no_number(self):
        events = answer(100, 0, 0, 60)
        events[-1] = Sent(355 * MS, named(20, 40) + named(0, 20))
        played = ticks(360, named(20, 20), named(40, 20), named(0, 20))
        (told,) = measure(ONE, record(events, played)).answers
        self.assertIsNone(told.stages[Stage.SPEAK])
        self.assertIsNone(told.total)

    def test_the_wait_between_two_sounds_is_no_gap(self):
        events = [
            *answer(100, 0, 0, 20),
            Told(400 * MS, "no"),
            Sounded(401 * MS, 0, 20, 20),
            Sent(402 * MS, named(20, 20)),
        ]
        played = ticks(340, named(0, 20), *[bytes(40)] * 3, named(20, 20))
        got = measure(ONE, record(events, played)).out.fates
        self.assertEqual((got.gaps, got.count(Fate.PLAYED)), (0, 40))

    def test_the_most_that_was_sent_ahead_of_the_phone(self):
        events = [
            *answer(100, 0, 0, 100)[:-1],
            Sent(330 * MS, named(0, 50)),
            Sent(361 * MS, named(50, 50)),
        ]
        played = ticks(340, *(named(20 * at, 20) for at in range(5)))
        self.assertEqual(measure(ONE, record(events, played)).lead_ms, 60)

    def test_the_time_of_a_frame_is_from_the_wire_to_the_vendor(self):
        events = answer(100, 0, 0, 20)
        events[2:4] = [
            Given(100 * MS, named(0, 20)),
            Reached(104 * MS, named(0, 20)),
            Given(120 * MS, named(20, 20)),
            Reached(121 * MS, named(20, 10)),
            Reached(127 * MS, named(30, 10)),
        ]
        got = measure(ONE, record(events, ticks(340, bytes(40), named(0, 20))))
        self.assertEqual(got.frames, [4, 7])
        self.assertEqual(got.into.fates.count(Fate.PLAYED), 40)

    def test_the_time_that_the_machine_takes_by_itself(self):
        taken = record(answer(100, 0, 0, 20), ticks(340, named(0, 20)))
        taken.trips += [at * MS for at in range(1, 201)]
        self.assertEqual(measure(ONE, taken).machine_ms, 198)

    def heard(self, *reached: bytes) -> Measured:
        events = answer(100, 0, 0, 20)
        events[2:4] = [
            *(Given((100 + at) * MS, named(10 * at, 10)) for at in range(4)),
            *(Reached((103 + at) * MS, pcm) for at, pcm in enumerate(reached)),
        ]
        return measure(ONE, record(events, ticks(340, named(0, 20))))

    def test_a_frame_that_never_arrived_has_no_time(self):
        got = self.heard(b"", named(10, 10), named(20, 10), named(30, 10))
        self.assertEqual(got.frames, [3, 3, 3])
        self.assertEqual(got.into.fates.count(Fate.LOST), 10)
        self.assertEqual(
            got.into.where, {Fate.LOST: ["speech 0.0, start: 10 samples lost"]}
        )

    def test_the_end_of_speech_that_never_arrived_starts_no_stage(self):
        (told,) = self.heard(named(0, 10), named(10, 10), named(20, 10)).answers
        self.assertIsNone(told.stages[Stage.HEAR])
        self.assertIsNone(told.added)
        self.assertEqual(told.total, 240)

    def test_speech_that_arrived_wrong(self):
        whole = [named(at, 10) for at in (0, 10, 20, 30)]
        cases = (
            (Fate.TWICE, [*whole[:2], whole[1], *whole[2:]]),
            (Fate.DISORDERED, [whole[0], whole[2], whole[1], whole[3]]),
            (Fate.SILENCED, [whole[0], bytes(20), *whole[2:]]),
            (Fate.LOST, [whole[0], b"\1\0" * 10, *whole[2:], bytes(80)]),
            (Fate.LOST, [*whole[:3], b"\1\0" * 10, bytes(80)]),
        )
        for fate, reached in cases:
            with self.subTest(fate=fate):
                got = self.heard(*reached)
                self.assertEqual(got.into.fates.count(fate), 10)
                self.assertEqual(len(got.frames), 3)


class EndTest(unittest.TestCase):
    def let_go(self, *closed: str) -> float | None:
        opened = ("stt", "tts", "tts", "agent")
        events = [
            *answer(100, 0, 0, 20),
            *(Opened(10 * MS, vendor) for vendor in opened),
            HungUp(500 * MS),
            *(Closed((501 + at) * MS, vendor) for at, vendor in enumerate(closed)),
        ]
        played = ticks(340, bytes(40), named(0, 20))
        return measure(ONE, record(events, played)).closed_ms

    def test_the_last_vendor_to_be_let_go_counts(self):
        self.assertEqual(self.let_go("stt", "tts", "tts", "agent"), 4)

    def test_a_connection_that_is_never_let_go(self):
        self.assertIsNone(self.let_go("stt", "tts", "agent"))


if __name__ == "__main__":
    unittest.main()
