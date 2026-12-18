import unittest

from puppetroid.config import ConfigError, MediaLimits, parse_config


def parse(device: dict, requires: dict | None = None) -> MediaLimits:
    config = parse_config(
        {
            "version": 1,
            "devices": {"p": device},
            "adapters": {"a": {"device": "p", "user": "a", "requires": requires or {}}},
        }
    )
    return config.media["p"]


class Media(unittest.TestCase):
    def test_limits_with_defaults(self):
        self.assertEqual(parse({}), MediaLimits(16 << 20, 64 << 20, 86400))
        self.assertEqual(
            parse({"media": {"maxFileBytes": 5, "maxTotalBytes": 9, "maxAge": 60}}),
            MediaLimits(5, 9, 60),
        )
        self.assertEqual(
            parse({"media": {"maxFileBytes": 0}}), MediaLimits(0, 64 << 20, 86400)
        )

    def test_only_whole_bytes_and_seconds(self):
        for media in (
            {"maxFileBytes": -1},
            {"maxFileBytes": 1.5},
            {"maxTotalBytes": "9"},
            {"maxTotalBytes": True},
            {"maxAge": 0},
            {"maxAge": 86401},
            {"maxBytes": 5},
            [],
        ):
            with self.subTest(media=media), self.assertRaises(ConfigError):
                parse({"media": media})

    def test_a_file_fits_the_total(self):
        with self.assertRaises(ConfigError):
            parse({"media": {"maxFileBytes": 10, "maxTotalBytes": 9}})

    def test_an_adapter_cannot_require_it(self):
        with self.assertRaises(ConfigError):
            parse({}, {"media": {"maxAge": 60}})


if __name__ == "__main__":
    unittest.main()
