import unittest

from puppetroid.config import ConfigError, parse_config


def parse(device: dict, requires: dict | None = None) -> int:
    config = parse_config(
        {
            "version": 1,
            "devices": {"p": device},
            "adapters": {"a": {"device": "p", "user": "a", "requires": requires or {}}},
        }
    )
    return config.share_bytes["p"]


class Share(unittest.TestCase):
    def test_limit_with_its_default(self):
        self.assertEqual(parse({}), 100 << 20)
        self.assertEqual(parse({"share": {"maxBytes": 5}}), 5)

    def test_only_whole_bytes(self):
        for share in ({"maxBytes": -1}, {"maxBytes": "9"}, {"maxFileBytes": 5}, []):
            with self.subTest(share=share), self.assertRaises(ConfigError):
                parse({"share": share})

    def test_an_adapter_cannot_require_it(self):
        with self.assertRaises(ConfigError):
            parse({}, {"share": {"maxBytes": 5}})


if __name__ == "__main__":
    unittest.main()
