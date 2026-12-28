import random
import unittest
from array import array

from naming import Run, matches, named, runs, tagged


class NamingTest(unittest.TestCase):
    def test_an_answer_that_is_cut_anywhere_keeps_its_last_sample(self):
        for end in (7192, 7193):
            with self.subTest(end=end):
                found, strange = runs(named(6766, end - 6766) + named(16220, 640))
                self.assertEqual(
                    [(run.first, run.end) for run in found],
                    [(6766, end), (16220, 16860)],
                )
                self.assertEqual(strange, 0)

    def test_a_sound_read_from_any_sample_on_says_where_it_is(self):
        for cut in (0, 1, 2, 639):
            with self.subTest(cut=cut):
                self.assertEqual(
                    runs(named(0, 1280)[2 * cut :]), ([Run(0, cut, 1280 - cut)], 0)
                )

    def test_the_name_stays_exact_where_the_low_part_starts_again(self):
        for first in ((1 << 15) - 1, (1 << 15) - 2, 3 << 15):
            with self.subTest(first=first):
                self.assertEqual(runs(named(first, 10)), ([Run(0, first, 10)], 0))

    def test_silence_and_a_jump_part_the_runs(self):
        played = bytes(8) + named(100, 6) + bytes(4) + named(200, 4) + named(50, 4)
        self.assertEqual(
            runs(played), ([Run(4, 100, 6), Run(12, 200, 4), Run(16, 50, 4)], 0)
        )

    def test_a_sample_that_nobody_named_is_counted(self):
        played = named(0, 4) + b"\x01\x00\x02\x00" + named(4, 4)
        self.assertEqual(runs(played), ([Run(0, 0, 4), Run(6, 4, 4)], 2))

    def test_every_named_sample_is_loud(self):
        samples = memoryview(named(0, 40000)).cast("h")
        self.assertGreaterEqual(min(abs(sample) for sample in samples), 1 << 14)


class SaidTest(unittest.TestCase):
    COUNT = 40000

    @classmethod
    def setUpClass(cls):
        dice = random.Random(1)
        cls.voice = array("h", (dice.randrange(-900, 900) for _ in range(cls.COUNT)))
        cls.said = tagged(0, cls.voice.tobytes())

    def part(self, first: int, count: int) -> bytes:
        return self.said[2 * first : 2 * (first + count)]

    def test_a_voice_read_from_any_sample_on_says_where_it_is(self):
        for first, count in ((0, 400), (1, 400), (30000, 400), (39980, 20)):
            with self.subTest(first=first):
                self.assertEqual(
                    matches(self.part(first, count), self.said),
                    ([Run(0, first, count)], 0),
                )

    def test_a_tag_changes_a_sample_by_no_more_than_three(self):
        got = memoryview(self.said).cast("h")
        self.assertLessEqual(
            max(abs(one - two) for one, two in zip(self.voice, got, strict=True)), 3
        )
        self.assertNotIn(0, got)

    def test_a_voice_that_is_silent_through_and_through_still_has_its_places(self):
        said = tagged(0, bytes(8000))
        self.assertEqual(matches(said[2000:4000], said), ([Run(0, 1000, 1000)], 0))

    def test_silence_a_loss_and_a_stranger_part_the_runs(self):
        played = (
            bytes(8)
            + self.part(100, 200)
            + bytes(4)
            + self.part(500, 200)
            + self.part(900, 200)
        )
        self.assertEqual(
            matches(played, self.said),
            ([Run(4, 100, 200), Run(206, 500, 200), Run(406, 900, 200)], 0),
        )
        other = bytes(array("h", [5] * 50))
        self.assertEqual(matches(other, self.said), ([], 50))

    def test_a_voice_that_is_no_longer_the_one_that_was_sent(self):
        sent = memoryview(self.said).cast("h")[:400]
        for name, change in (
            ("faint", lambda sample: 2 | sample & 1),
            ("loud", lambda sample: 32766 | sample & 1),
            ("shifted", lambda sample: sample + 1000),
        ):
            with self.subTest(name=name):
                got = array("h", map(change, sent)).tobytes()
                self.assertEqual(matches(got, self.said), ([], 400))


if __name__ == "__main__":
    unittest.main()
