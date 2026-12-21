import unittest
from typing import Any

from puppetroid.config import Config, ConfigError, parse_config


def parse(adapters: dict[str, Any]) -> Config:
    return parse_config(
        {
            "version": 1,
            "devices": {"phone1": {}, "phone2": {}},
            "adapters": {
                name: {"device": "phone1", "user": name} | adapter
                for name, adapter in adapters.items()
            },
        }
    )


MESSENGER = "notifications/com.example.messenger"
READS_MESSENGER = {"notifications": ["com.example.messenger"]}


class Claims(unittest.TestCase):
    def test_reads_the_claims_of_each_adapter(self):
        config = parse(
            {
                "agent": {
                    "claims": [MESSENGER, "sms", "calls"],
                    "requires": READS_MESSENGER | {"sms": True, "calls": True},
                },
                "reader": {"requires": READS_MESSENGER},
            }
        )
        self.assertEqual(config.adapters["agent"].claims, {MESSENGER, "sms", "calls"})
        self.assertEqual(config.adapters["reader"].claims, frozenset())

    def test_refuses_a_malformed_key(self):
        for key in (
            "mail",
            "notifications",
            "notifications/",
            "notifications/com..example",
            "notifications/com.example messenger",
            "sms/com.example.messenger",
        ):
            with self.subTest(key=key), self.assertRaises(ConfigError) as refused:
                parse({"agent": {"claims": [key], "requires": READS_MESSENGER}})
            self.assertIn("adapters.agent.claims", str(refused.exception))
            self.assertIn(repr(key), str(refused.exception))

    def test_refuses_claims_that_are_not_a_list_of_strings(self):
        for claims in ("sms", [1], {"sms": True}):
            with self.subTest(claims=claims), self.assertRaises(ConfigError) as refused:
                parse({"agent": {"claims": claims, "requires": {"sms": True}}})
            self.assertIn("adapters.agent.claims", str(refused.exception))

    def test_refuses_a_key_that_two_adapters_of_one_device_claim(self):
        claimant = {"claims": [MESSENGER], "requires": READS_MESSENGER}
        with self.assertRaises(ConfigError) as refused:
            parse({"agent": claimant, "summary": claimant})
        message = str(refused.exception)
        for word in ("agent", "summary", MESSENGER, "phone1"):
            self.assertIn(word, message)

    def test_the_same_key_on_two_devices(self):
        claimant = {"claims": [MESSENGER], "requires": READS_MESSENGER}
        config = parse({"agent": claimant, "other": claimant | {"device": "phone2"}})
        self.assertEqual(config.adapters["other"].claims, {MESSENGER})

    def test_refuses_a_key_without_its_read_requirement(self):
        for key, requires in (
            ("sms", {"calls": True}),
            ("calls", {"sms": True}),
            (MESSENGER, {"notifications": ["com.example.other"]}),
        ):
            with self.subTest(key=key), self.assertRaises(ConfigError) as refused:
                parse({"agent": {"claims": [key], "requires": requires}})
            self.assertIn("adapters.agent.claims", str(refused.exception))
            self.assertIn(key, str(refused.exception))


if __name__ == "__main__":
    unittest.main()
