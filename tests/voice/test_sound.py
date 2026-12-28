import unittest

from puppetroid_voice.sound import RateMismatch, Sound

HALF = b"\x01\x00\x02\x00"


class Sounds(unittest.TestCase):
    def test_a_sound_counts_samples_of_two_bytes(self):
        self.assertEqual(Sound(16000, HALF).samples, 2)
        self.assertEqual(Sound(16000, b"").samples, 0)

    def test_a_sound_has_the_rate_of_a_call_or_of_a_vendor(self):
        for rate in (8000, 16000, 24000, 48000):
            with self.subTest(rate=rate):
                self.assertEqual(Sound(rate, HALF).rate, rate)

    def test_half_a_sample_is_no_sound(self):
        with self.assertRaises(ValueError):
            Sound(16000, b"\x01\x00\x02")

    def test_a_sound_needs_a_rate_above_zero(self):
        for rate in (0, -8000, True):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                Sound(rate, HALF)

    def test_two_sounds_of_one_rate_join_in_order(self):
        joined = Sound(8000, HALF) + Sound(8000, b"\x03\x00")
        self.assertEqual(joined, Sound(8000, HALF + b"\x03\x00"))

    def test_sounds_of_two_rates_do_not_join(self):
        slow, fast = Sound(8000, HALF), Sound(16000, HALF)
        with self.assertRaises(RateMismatch) as refused:
            slow + fast
        self.assertEqual(
            (refused.exception.wanted, refused.exception.got), (8000, 16000)
        )


if __name__ == "__main__":
    unittest.main()
