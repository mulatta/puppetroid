import json
import unittest
from typing import Any

from fakescreen import DUMP, NOTES, PACKAGE, element, hierarchy
from test_seen import DECLARED, ROW, TAP, Seen

from puppetroid.config import Config, ConfigError, parse_config
from puppetroid.phone import Popup, Step

NOTICE_TEXT = "새 소식이 있습니다"
NOTICE = hierarchy(
    element(
        "FrameLayout",
        element("TextView", text=NOTICE_TEXT, bounds="[20,200][300,260]"),
        element("Button", text="닫기", clickable="true", bounds="[200,280][300,320]"),
        bounds="[0,180][320,340]",
    )
)
CLOSE = ("click", [250, 300, 100])
WRITE = ("click", [120, 80, 100])
RULE = {"when": {"text": NOTICE_TEXT}, "tap": {"text": "닫기"}}


def parse(popups: Any, requires: dict | None = None) -> Config:
    return parse_config(
        {
            "version": 1,
            "devices": {"p": {"popups": popups}},
            "adapters": {"a": {"device": "p", "user": "a", "requires": requires or {}}},
        }
    )


class Declared(unittest.TestCase):
    def test_a_rule_names_its_app_and_both_selectors_search_that_app(self):
        config = parse({"com.example.shop": {"notice": RULE}})
        self.assertEqual(
            config.popups["p"],
            (
                Popup(
                    "com.example.shop",
                    "notice",
                    (Step(text=NOTICE_TEXT, package="com.example.shop"),),
                    (Step(text="닫기", package="com.example.shop"),),
                ),
            ),
        )

    def test_a_device_without_rules_has_none(self):
        config = parse_config({"version": 1, "devices": {"p": {}}})
        self.assertEqual(config.popups, {"p": ()})

    def test_a_rule_needs_a_when_and_a_tap_that_are_selectors(self):
        for rule in (
            {"when": RULE["when"]},
            {"tap": RULE["tap"]},
            RULE | {"also": True},
            RULE | {"when": {"text": ""}},
            RULE | {"tap": {"colour": "red"}},
            RULE | {"tap": "닫기"},
        ):
            with self.subTest(rule=rule), self.assertRaises(ConfigError):
                parse({"com.example.shop": {"notice": rule}})

    def test_an_adapter_cannot_require_one(self):
        with self.assertRaises(ConfigError):
            parse({}, {"popups": {"com.example.shop": {"notice": RULE}}})


class Known(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare({PACKAGE: {"notice": RULE}})
        self.phone.answers[DUMP] = NOTICE
        call = self.phone.call

        def closing(method: str, params: list[Any], timeout: float) -> Any:
            if (method, params) == CLOSE:
                self.phone.answers[DUMP] = NOTES
            return call(method, params, timeout)

        self.phone.call = closing

    def declare(self, popups: dict[str, Any]) -> None:
        devices = {"phone": {"popups": popups}}
        self.config.write_text(json.dumps(DECLARED | {"devices": devices}))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    def closed(self) -> list[tuple[str, str, str, str]]:
        return [
            (r["device"], r["app"], r["popup"], r["result"])
            for r in self.recorded.records("popup")
        ]

    async def test_a_write_in_a_lease_closes_the_popup_and_then_finds_its_node(self):
        holder = await self.leased()
        before = await self.version(holder)
        self.assertEqual(await holder.call("input.tap", **TAP), {"outcome": "done"})
        self.assertEqual(self.clicks(), [CLOSE, WRITE])
        self.assertEqual(self.closed(), [("phone", PACKAGE, "notice", "done")])
        self.assertEqual(await self.version(holder), before + 2)

    async def test_the_record_of_the_popup_comes_before_the_record_of_the_write(self):
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        kinds = [
            r["kind"] if r["kind"] == "popup" else r.get("op")
            for r in self.recorded.records()
            if r["kind"] in ("popup", "op")
        ]
        self.assertEqual(kinds[-2:], ["popup", "input.tap"])

    async def test_a_write_with_seen_behind_a_popup_is_stale_and_names_it(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen),
            {
                "outcome": "failed",
                "reason": "stale",
                "version": seen + 1,
                "popup": "notice",
            },
        )
        self.assertEqual(self.clicks(), [CLOSE])
        self.assertEqual(self.closed(), [("phone", PACKAGE, "notice", "done")])
        seen = await self.version(agent)
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen), {"outcome": "done"}
        )
        self.assertEqual(self.clicks(), [CLOSE, WRITE])

    async def test_a_read_closes_nothing(self):
        holder = await self.leased()
        await holder.call("screen.read")
        await holder.call("screen.wait", selector=ROW, until="absent", timeout=0)
        self.assertEqual((self.clicks(), self.closed()), ([], []))

    async def test_a_screen_without_the_popup_gets_only_the_write(self):
        self.phone.answers[DUMP] = NOTES
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        self.assertEqual((self.clicks(), self.closed()), ([WRITE], []))

    async def test_the_rule_of_another_app_leaves_the_popup(self):
        self.declare({"org.example.other": {"notice": RULE}})
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        self.assertNotIn(CLOSE, self.clicks())
        self.assertEqual(self.closed(), [])

    async def test_a_popup_that_does_not_close_is_tapped_once_per_write(self):
        del self.phone.call
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        self.assertEqual(self.clicks().count(CLOSE), 1)
        self.assertEqual(self.closed(), [("phone", PACKAGE, "notice", "done")])

    async def test_a_device_without_rules_asks_the_phone_nothing_more(self):
        self.declare({})
        self.phone.answers[DUMP] = NOTES
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        self.assertNotIn("exist", [method for method, _ in self.phone.calls])


if __name__ == "__main__":
    unittest.main()
