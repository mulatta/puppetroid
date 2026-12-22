import unittest
from typing import Any

from puppetroid.adapter.access import Grant, Grants, Whole
from puppetroid.config import Config, ConfigError, parse_config

APP = "com.example.messenger"


def parse(adapter: dict[str, Any]) -> Config:
    return parse_config(
        {
            "version": 1,
            "devices": {"phone1": {}},
            "adapters": {"agent": {"device": "phone1", "user": "agent"} | adapter},
        }
    )


class ScreenRight(unittest.TestCase):
    def test_none_whole_or_grants(self):
        fetch = {"app": APP, "tap": ["progress", "open"]}
        send = {"app": APP, "tap": ["submit_button"], "text": ["message"]}
        for adapter, screen in (
            ({}, None),
            ({"grants": {}}, None),
            ({"requires": {"screen": True}}, Whole()),
            ({"requires": {"screen": True}, "grants": {}}, Whole()),
            (
                {"grants": {"fetch": fetch, "send": send, "watch": {"app": APP}}},
                Grants(
                    {
                        "fetch": Grant(
                            APP, frozenset({f"{APP}:id/progress", f"{APP}:id/open"})
                        ),
                        "send": Grant(
                            APP,
                            frozenset({f"{APP}:id/submit_button"}),
                            frozenset({f"{APP}:id/message"}),
                        ),
                        "watch": Grant(APP),
                    }
                ),
            ),
        ):
            with self.subTest(adapter=adapter):
                self.assertEqual(parse(adapter).adapters["agent"].screen, screen)

    def test_refuses_grants_beside_the_whole_screen(self):
        with self.assertRaises(ConfigError) as refused:
            parse({"requires": {"screen": True}, "grants": {"fetch": {"app": APP}}})
        self.assertIn("adapters.agent.grants", str(refused.exception))
        self.assertIn("requires.screen", str(refused.exception))

    def test_refuses_a_malformed_grant_and_names_the_adapter_and_the_key(self):
        for grants, where in (
            (["fetch"], "grants"),
            ({"fetch": ["progress"]}, "grants.fetch"),
            ({"fetch": {"app": APP, "press": ["progress"]}}, "grants.fetch"),
            ({"fetch": {"tap": ["progress"]}}, "grants.fetch.app"),
            ({"fetch": {"app": "com..example"}}, "grants.fetch.app"),
            ({"fetch": {"app": APP, "tap": "progress"}}, "grants.fetch.tap"),
            ({"fetch": {"app": APP, "tap": ["progress", 1]}}, "grants.fetch.tap[1]"),
            ({"fetch": {"app": APP, "text": [""]}}, "grants.fetch.text[0]"),
            ({"fetch": {"app": APP, "tap": [f"{APP}:id/a"]}}, "grants.fetch.tap[0]"),
            (
                {"fetch": {"app": APP, "tap": ["0_resource_name_obfuscated"]}},
                "grants.fetch.tap[0]",
            ),
        ):
            with self.subTest(grants=grants), self.assertRaises(ConfigError) as refused:
                parse({"grants": grants})
            self.assertTrue(
                str(refused.exception).startswith(f"adapters.agent.{where}: "),
                refused.exception,
            )


if __name__ == "__main__":
    unittest.main()
