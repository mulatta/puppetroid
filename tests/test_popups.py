import json
import unittest
from typing import Any
from unittest import mock

from fakescreen import DUMP, EXIST, INFOS, NOTES, PACKAGE, element, hierarchy
from test_seen import DECLARED, ROW, TAP, Seen

from puppetroid import phone
from puppetroid.config import Config, ConfigError, parse_config
from puppetroid.phone import Popup, Step
from puppetroid.uiautomator import MethodFailed, Unanswered

NOTICE_TEXT = "새 소식이 있습니다"
NOTICE = hierarchy(
    element(
        "FrameLayout",
        element("TextView", text=NOTICE_TEXT, bounds="[20,200][300,260]"),
        element("Button", text="닫기", clickable="true", bounds="[200,280][300,320]"),
        bounds="[0,180][320,340]",
    )
)
LEAVING = hierarchy(element("FrameLayout", bounds="[0,180][320,340]"))
OFFER_TEXT = "오늘만 할인"
OFFER = hierarchy(
    element(
        "FrameLayout",
        element("TextView", text=OFFER_TEXT, bounds="[20,200][300,260]"),
        element("Button", text="나중에", clickable="true", bounds="[20,280][120,320]"),
        bounds="[0,180][320,340]",
    )
)
CLOSE = ("click", [250, 300, 100])
DECLINE = ("click", [70, 300, 100])
WRITE = ("click", [120, 80, 100])
RULE = {"when": {"text": NOTICE_TEXT}, "tap": {"text": "닫기"}}
DECLINED = {"when": {"text": OFFER_TEXT}, "tap": {"text": "나중에"}}
TEXT = {"selector": {"class": "android.widget.EditText"}, "text": "달걀"}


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


def declare(test: Seen, popups: dict[str, Any], **device: Any) -> None:
    devices = {"phone": {"popups": popups, **device}}
    test.config.write_text(json.dumps(DECLARED | {"devices": devices}))
    test.assertTrue(test.owner.load(), test.owner.config_error)


def cover(test: Seen) -> None:
    declare(test, {PACKAGE: {"notice": RULE}})
    test.phone.answers[DUMP] = NOTICE
    call = test.phone.call

    def closing(method: str, params: list[Any], timeout: float) -> Any:
        if (method, params) == CLOSE:
            test.phone.answers[DUMP] = NOTES
        return call(method, params, timeout)

    test.phone.call = closing


class Known(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        cover(self)

    def declare(self, popups: dict[str, Any]) -> None:
        declare(self, popups)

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

    async def test_a_write_with_then_behind_a_popup_is_stale_with_the_screen_after(
        self,
    ):
        self.phone.answers["waitForWindowUpdate"] = False
        agent = await self.agent()
        seen = await self.version(agent)
        stale = await agent.call("input.tap", **TAP, seen=seen, then="read")
        self.assertEqual(
            (stale["outcome"], stale["reason"], stale["popup"]),
            ("failed", "stale", "notice"),
        )
        read = await agent.call("screen.read", all=True)
        del read["record"]
        self.assertEqual(stale["screen"], read | {"rested": True})
        self.assertEqual(stale["screen"]["version"], stale["version"])
        self.assertEqual(self.clicks(), [CLOSE])
        tapped = await agent.call(
            "input.tap", **TAP, seen=stale["screen"]["version"], then="read"
        )
        self.assertEqual(tapped["outcome"], "done")
        self.assertEqual(self.clicks(), [CLOSE, WRITE])

    def unanswered(self) -> None:
        self.phone.answers["waitForWindowUpdate"] = False
        call = self.phone.call

        def closing(method: str, params: list[Any], timeout: float) -> Any:
            answer = call(method, params, timeout)
            if (method, params) == CLOSE:
                raise Unanswered("click got no answer")
            return answer

        self.phone.call = closing

    async def test_a_popup_tap_without_an_answer_makes_a_write_in_a_lease_unknown(
        self,
    ):
        self.unanswered()
        holder = await self.leased()
        self.assertEqual(
            await holder.call("input.tap", **TAP, then="read"), {"outcome": "unknown"}
        )
        self.assertEqual(self.clicks(), [CLOSE])
        self.assertEqual(self.closed(), [("phone", PACKAGE, "notice", "unknown")])
        self.phone.log.clear()
        self.assertEqual(await holder.call("input.tap", **TAP), {"outcome": "done"})
        self.assertEqual(self.phone.log[:2], ["stop", "start"])
        self.assertEqual(self.clicks(), [CLOSE, WRITE])

    async def test_a_popup_tap_without_an_answer_makes_a_write_with_seen_stale(self):
        declare(self, {PACKAGE: {"notice": RULE}}, serverIdle=10)
        self.unanswered()
        agent = await self.agent()
        seen = await self.version(agent)
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen, then="read"),
            {
                "outcome": "failed",
                "reason": "stale",
                "version": seen + 1,
                "popup": "notice",
            },
        )
        await self.owner.settle()
        self.assertEqual(self.clicks(), [CLOSE])
        self.assertEqual(self.phone.log[-2:], ["click", "stop"])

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
        with mock.patch.object(phone, "CLOSE_TIMEOUT", 0.3):
            await holder.call("input.tap", **TAP)
        self.assertEqual(self.clicks().count(CLOSE), 1)
        self.assertEqual(self.closed(), [("phone", PACKAGE, "notice", "done")])

    async def test_a_device_without_rules_asks_the_phone_nothing_more(self):
        self.declare({})
        self.phone.answers[DUMP] = NOTES
        holder = await self.leased()
        await holder.call("input.tap", **TAP)
        self.assertNotIn("exist", [method for method, _ in self.phone.calls])


class Leaving(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        declare(self, {PACKAGE: {"notice": RULE, "offer": DECLINED}})
        self.phone.answers["waitForWindowUpdate"] = False

    def show(self, *closing: str, declining: tuple[str, ...] = ()) -> None:
        self.phone.answers[DUMP] = NOTICE
        self.looks = []
        call = self.phone.call

        def leaving(method: str, params: list[Any], timeout: float) -> Any:
            if method in (EXIST, INFOS, DUMP) and self.looks:
                self.phone.answers[DUMP] = self.looks.pop(0)
            answer = call(method, params, timeout)
            for tapped, looks in ((CLOSE, closing), (DECLINE, declining)):
                if (method, params) == tapped:
                    self.looks = list(looks)
            return answer

        self.phone.call = leaving

    async def test_a_write_waits_until_the_window_of_the_popup_is_gone(self):
        for op, args, method in (
            ("input.tap", TAP, "click"),
            ("input.text", TEXT, "setText"),
        ):
            for looks in (
                (NOTICE, NOTICE, NOTICE, NOTES),
                (NOTICE, LEAVING, NOTES),
                (LEAVING, LEAVING, LEAVING, NOTES),
            ):
                with self.subTest(op=op, looks=len(looks)):
                    self.phone.calls.clear()
                    self.show(*looks)
                    holder = await self.leased()
                    answer = await holder.call(op, **args)
                    await holder.call("lease.close")
                    await self.owner.settle()
                    del self.phone.call
                    self.assertEqual(answer, {"outcome": "done"})
                    writes = [call for call in self.phone.calls if call[0] == method]
                    self.assertEqual(len([w for w in writes if w != CLOSE]), 1)
                    self.assertEqual(self.clicks().count(CLOSE), 1)

    async def test_a_stale_behind_a_popup_shows_the_screen_after_its_window_is_gone(
        self,
    ):
        self.show(NOTICE, NOTICE, LEAVING, NOTES)
        agent = await self.agent()
        seen = await self.version(agent)
        stale = await agent.call("input.tap", **TAP, seen=seen, then="read")
        self.assertEqual((stale["reason"], stale["popup"]), ("stale", "notice"))
        self.assertIn("우유", [node["text"] for node in stale["screen"]["nodes"]])
        self.assertEqual(self.clicks(), [CLOSE])

    async def test_a_popup_behind_a_popup_closes_too(self):
        self.show(NOTICE, LEAVING, OFFER, declining=(OFFER, LEAVING, NOTES))
        holder = await self.leased()
        self.assertEqual(await holder.call("input.tap", **TAP), {"outcome": "done"})
        self.assertEqual(self.clicks(), [CLOSE, DECLINE, WRITE])

    async def test_a_popup_that_stays_ends_the_wait_and_the_write_tells_the_truth(self):
        self.show()
        holder = await self.leased()
        with mock.patch.object(phone, "CLOSE_TIMEOUT", 0.3):
            self.assertEqual(
                await holder.call("input.text", **TEXT),
                {"outcome": "failed", "reason": "no_match"},
            )
        self.assertEqual(self.clicks(), [CLOSE])
        self.assertNotIn("setText", [method for method, _ in self.phone.calls])

    async def fails_after_the_tap(self, failure: Exception, told: str) -> None:
        call = self.phone.call
        self.phone.answers[DUMP] = NOTICE

        def failing(method: str, params: list[Any], timeout: float) -> Any:
            if method == EXIST and CLOSE in self.phone.calls:
                raise failure
            return call(method, params, timeout)

        self.phone.call = failing
        holder = await self.leased()
        with self.assertRaisesRegex(AssertionError, told):
            await holder.call("input.tap", **TAP)
        [record] = self.recorded.records("popup")
        self.assertEqual((record["popup"], record["result"]), ("notice", "done"))
        self.assertEqual(self.clicks(), [CLOSE])

    async def test_the_tap_is_recorded_when_the_server_fails_after_it(self):
        await self.fails_after_the_tap(MethodFailed("exist failed"), "it failed")

    async def test_the_tap_is_recorded_when_the_server_does_not_answer_after_it(self):
        await self.fails_after_the_tap(Unanswered("no answer"), "no answer")

    async def test_a_node_the_app_lacks_is_looked_up_once_after_the_popup(self):
        self.show(NOTICE, LEAVING, NOTES)
        holder = await self.leased()
        absent = {"selector": {"text": "없는 글"}, "text": "달걀"}
        self.phone.calls.clear()
        self.assertEqual(
            await holder.call("input.text", **absent),
            {"outcome": "failed", "reason": "no_match"},
        )
        lookups = [
            params
            for method, params in self.phone.calls
            if method == INFOS and params[0].get("text") == "없는 글"
        ]
        self.assertEqual(len(lookups), 1)


if __name__ == "__main__":
    unittest.main()
