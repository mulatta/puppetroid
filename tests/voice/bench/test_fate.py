import random
import unittest
from collections.abc import Sequence

from fate import Fate, Fates, Sound, Stop, Stream, follow
from naming import named, runs

RATE = 1000
MS = 1_000_000
REACH = 40 * MS
END = 100


def pieces(*sounds: bytes, since: int = 0, every: int = 20) -> list[tuple[int, bytes]]:
    return [((since + every * at) * MS, pcm) for at, pcm in enumerate(sounds)]


def quiet(count: int) -> bytes:
    return bytes(2 * count)


def answer(*, first: int = 0, end: int = END, at: int = 0) -> Sound:
    return Sound(0, [(at * MS, first, end)])


def ticks(pcm: bytes) -> list[bytes]:
    return [pcm[at : at + 40].ljust(40, b"\0") for at in range(0, len(pcm), 40)]


class FateTest(unittest.TestCase):
    def followed(
        self,
        sent: Sequence[tuple[int, bytes]],
        heard: Sequence[tuple[int, bytes]],
        *sounds: Sound,
    ) -> Fates:
        got = follow(
            list(sounds), Stream(sent, runs, RATE), Stream(heard, runs, RATE), REACH
        )
        made = sum(sound.end - sound.first for sound in sounds)
        self.assertEqual(sum(got.count(fate) for fate in Fate), made)
        return got

    def one(self, sent: bytes) -> dict[Fate, tuple[tuple[int, int], ...]]:
        got = self.followed(pieces(sent), pieces(*ticks(sent)), answer())
        return {fate: names.parts for fate, names in got.names.items() if names}

    def test_a_whole_answer_is_played(self):
        self.assertEqual(self.one(named(0, 100)), {Fate.PLAYED: ((0, 100),)})

    def test_a_sound_may_be_cut_between_any_two_bytes(self):
        whole = named(0, 100)
        for cut in (1, 2, 3, 101):
            with self.subTest(cut=cut):
                parts = [whole[at : at + cut] for at in range(0, len(whole), cut)]
                sent = Stream(pieces(*parts, every=1), runs, RATE)
                self.assertEqual(sent.names.parts, ((0, 100),))
                last = max(sent.plays, key=lambda play: play.end)
                self.assertEqual(last.at, (len(parts) - 1) * MS)

    def test_what_is_left_out_is_lost_at_any_place(self):
        for first, end in ((0, 20), (40, 60), (80, 100)):
            with self.subTest(first=first):
                sent = named(0, first) + named(end, 100 - end)
                got = self.one(sent)
                self.assertEqual(got.pop(Fate.LOST), ((first, end),))
                self.assertEqual(list(got), [Fate.PLAYED])

    def test_what_was_sent_and_never_played_is_lost(self):
        played = ticks(named(0, 40) + quiet(20) + named(60, 40))
        got = self.followed(pieces(named(0, 100)), pieces(*played), answer())
        self.assertEqual(got.names[Fate.LOST].parts, ((40, 60),))
        self.assertEqual(got.count(Fate.PLAYED), 80)

    def test_silence_in_the_place_of_a_sound_is_told_from_a_loss(self):
        for first, end in ((0, 20), (40, 60), (80, 100)):
            with self.subTest(first=first):
                sent = named(0, first) + quiet(end - first) + named(end, 100 - end)
                got = self.one(sent)
                self.assertEqual(got.pop(Fate.SILENCED), ((first, end),))
                self.assertEqual(list(got), [Fate.PLAYED])

    def test_an_answer_of_nothing_but_silence(self):
        self.assertEqual(self.one(quiet(100)), {Fate.SILENCED: ((0, 100),)})

    def test_a_piece_that_is_played_twice(self):
        got = self.one(named(0, 60) + named(40, 60))
        self.assertEqual(
            got, {Fate.PLAYED: ((0, 40), (60, 100)), Fate.TWICE: ((40, 60),)}
        )

    def test_a_piece_that_comes_too_late_or_too_early_is_the_one_out_of_order(self):
        for sent in (
            named(0, 20) + named(30, 70) + named(20, 10),
            named(20, 10) + named(0, 20) + named(30, 70),
        ):
            with self.subTest(sent=runs(sent)):
                self.assertEqual(self.one(sent)[Fate.DISORDERED], ((20, 30),))

    def test_two_pieces_that_changed_places(self):
        got = self.one(named(0, 40) + named(60, 20) + named(40, 20) + named(80, 20))
        self.assertEqual(sum(end - first for first, end in got[Fate.DISORDERED]), 20)

    def test_what_follows_a_hole_is_late_when_the_sound_was_there(self):
        heard = pieces(*ticks(named(0, 40) + quiet(20) + named(40, 60)), since=60)
        got = self.followed(pieces(named(0, 100)), heard, answer())
        self.assertEqual(got.names[Fate.LATE].parts, ((40, 100),))
        self.assertEqual(got.gaps, 20)

    def test_what_waited_for_the_vendor_is_not_late(self):
        sound = Sound(0, [(0, 0, 40), (90 * MS, 40, 100)])
        for hole, late in ((60, 0), (120, 60)):
            with self.subTest(hole=hole):
                played = ticks(named(0, 40) + quiet(hole) + named(40, 60))
                got = self.followed([], pieces(*played), sound)
                self.assertEqual(got.count(Fate.LATE), late)

    def test_a_sound_of_the_answer_before_that_is_played_after_the_next_one(self):
        sent = named(0, 80) + named(100, 20) + named(80, 20)
        got = self.followed(
            pieces(sent),
            pieces(*ticks(sent)),
            answer(),
            answer(first=100, end=120, at=1),
        )
        self.assertEqual(got.count(Fate.DISORDERED), 20)

    def test_what_a_clear_took_back_is_dropped(self):
        sound = answer()
        sound.stop = Stop(41 * MS, Fate.DROPPED)
        got = self.followed(
            pieces(named(0, 80)), pieces(named(0, 20), named(20, 20)), sound
        )
        self.assertEqual(got.names[Fate.DROPPED].parts, ((40, 100),))

    def test_what_was_skipped_before_a_clear_is_no_drop(self):
        sound = answer()
        sound.stop = Stop(41 * MS, Fate.DROPPED)
        sent = named(0, 50) + named(60, 20)
        got = self.followed(pieces(sent), pieces(named(0, 20), named(20, 20)), sound)
        self.assertEqual(got.names[Fate.LOST].parts, ((50, 60),))
        self.assertEqual(got.names[Fate.DROPPED].parts, ((40, 50), (60, 100)))

    def test_a_sound_that_stopped_long_before_the_clear_was_lost(self):
        sound = answer()
        sound.stop = Stop(300 * MS, Fate.DROPPED)
        got = self.followed(
            pieces(named(0, 40)), pieces(named(0, 20), named(20, 20)), sound
        )
        self.assertEqual(got.names[Fate.LOST].parts, ((40, 100),))

    def test_a_sound_that_was_sent_after_its_clear(self):
        sound = answer()
        sound.stop = Stop(41 * MS, Fate.DROPPED)
        sent = [*pieces(named(0, 60)), (42 * MS, named(60, 20))]
        heard = pieces(named(0, 20), named(20, 20), quiet(20), named(60, 20))
        got = self.followed(sent, heard, sound)
        self.assertEqual(got.names[Fate.STALE].parts, ((60, 80),))
        self.assertEqual(got.names[Fate.DROPPED].parts, ((40, 60), (80, 100)))

    def test_what_the_end_of_the_call_cut_off(self):
        sound = answer()
        sound.stop = Stop(41 * MS, Fate.OVER)
        got = self.followed(
            pieces(named(0, 80)), pieces(named(0, 20), named(20, 20)), sound
        )
        self.assertEqual(got.names[Fate.OVER].parts, ((40, 100),))

    def test_an_answer_that_never_began(self):
        for fate, got in ((Fate.DROPPED, Fate.DROPPED), (Fate.OVER, Fate.LOST)):
            with self.subTest(fate=fate):
                sound = answer()
                sound.stop = Stop(41 * MS, fate)
                played = pieces(quiet(20), quiet(20))
                self.assertEqual(self.followed([], played, sound).count(got), 100)

    def test_every_sample_has_one_fate_whatever_is_done_to_the_sound(self):
        for seed in range(300):
            dice = random.Random(seed)
            parts = [named(at, 10) for at in range(0, 200, 10)]
            for _ in range(dice.randrange(6)):
                at = dice.randrange(len(parts))
                match dice.randrange(5):
                    case 0:
                        del parts[at]
                    case 1:
                        parts.insert(at, dice.choice(parts))
                    case 2:
                        parts[at] = quiet(10)
                    case 3:
                        parts.insert(at, quiet(dice.randrange(1, 30)))
                    case _:
                        parts.append(parts.pop(at))
            first, second = answer(end=120), answer(first=120, end=200, at=1)
            if dice.random() < 0.5:
                first.stop = Stop(dice.randrange(200) * MS, Fate.DROPPED)
            if dice.random() < 0.5:
                second.stop = Stop(dice.randrange(200) * MS, Fate.OVER)
            sent = pieces(*parts, every=10)
            heard = pieces(*ticks(b"".join(parts)))
            with self.subTest(seed=seed):
                got = self.followed(sent, heard, first, second)
                for one in Fate:
                    for two in Fate:
                        if one is not two:
                            self.assertFalse(got.names[one] & got.names[two])


if __name__ == "__main__":
    unittest.main()
