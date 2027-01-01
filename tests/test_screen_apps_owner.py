import asyncio
import json
import unittest
from collections.abc import Callable
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakescreen import (
    DUMP,
    EXIST,
    IDLE,
    INFO,
    INFOS,
    PACKAGE,
    TOAST,
    element,
    hierarchy,
)
from test_lease import OnePhone

from puppetroid import phone
from puppetroid.adapter.access import Apps, Whole
from puppetroid.config import ConfigError, parse_config
from puppetroid.phone import Failed, Failure

SHOP = "org.example.shop"
OTHER = "org.example.settings"
SECRET = "비밀 설정"
FIELD = {"class": "android.widget.EditText"}
LIST = {"class": "android.widget.ListView"}
ROW = {"text": "우유"}
AFTER = {"then": "read", "rest": 0}
OUTSIDE = {"outcome": "failed", "reason": "outside_grant"}
WRITES = ("click", "setText", "pressKeyCode", "swipe", "scrollTo", "am start")


def app(package: str, *texts: str) -> str:
    return hierarchy(
        element(
            "FrameLayout",
            *(
                element(
                    "Button",
                    text=text,
                    package=package,
                    clickable="true",
                    bounds=f"[0,{40 * n}][320,{40 * n + 40}]",
                )
                for n, text in enumerate(texts)
            ),
            element("EditText", package=package, bounds="[0,400][320,440]"),
            element("ListView", package=package, bounds="[0,440][320,600]"),
            package=package,
        )
    )


NOTES = app(PACKAGE, "우유", "보내기")
STORE = app(SHOP, "우유", "담기")
SETTINGS = app(OTHER, "우유", SECRET)


def declared(apps: Any, **device: Any) -> dict[str, Any]:
    right = {"requires": {"screen": True}} if apps == "all" else {"apps": apps}
    return {
        "version": 1,
        "devices": {"phone": device},
        "adapters": {"test": {"device": "phone", "user": "test"} | right},
    }


class Declared(unittest.TestCase):
    def test_a_list_of_apps_is_a_right_of_its_own(self):
        for apps, right in (
            ([PACKAGE, SHOP], Apps(frozenset({PACKAGE, SHOP}))),
            ("all", Whole()),
        ):
            with self.subTest(apps=apps):
                config = parse_config(declared(apps))
                self.assertEqual(config.adapters["test"].screen, right)

    def test_a_list_that_limits_nothing_or_names_no_app_is_an_error(self):
        for given, where in (
            ({"apps": []}, "apps: "),
            ({"apps": PACKAGE}, "apps: "),
            ({"apps": {PACKAGE: True}}, "apps: "),
            ({"apps": ["com..example"]}, "apps[0]: "),
            ({"apps": [PACKAGE, 1]}, "apps[1]: "),
            ({"apps": [PACKAGE], "requires": {"screen": True}}, "apps: "),
            ({"apps": [PACKAGE], "grants": {"send": {"app": PACKAGE}}}, "apps: "),
        ):
            config = declared([PACKAGE])
            config["adapters"]["test"] = {"device": "phone", "user": "test"} | given
            with self.subTest(given=given), self.assertRaises(ConfigError) as refused:
                parse_config(config)
            self.assertTrue(
                str(refused.exception).startswith(f"adapters.test.{where}"),
                refused.exception,
            )


class Listed(OnePhone):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare([PACKAGE, SHOP])
        self.phone.answers = dict.fromkeys(WRITES, True) | {
            "waitForWindowUpdate": False,
            "getLastToast": TOAST,
        }
        self.show(NOTES, PACKAGE)

    def declare(self, apps: Any, **device: Any) -> None:
        self.config.write_text(json.dumps(declared(apps, **device)))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    def show(self, screen: str, front: str) -> None:
        self.phone.answers |= {
            DUMP: screen,
            "deviceInfo": INFO | {"currentPackageName": front},
        }

    def after(self, method: str, effect: Callable[[], None]) -> None:
        call = self.phone.call

        def called(asked: str, params: list[Any], timeout: float) -> Any:
            answer = call(asked, params, timeout)
            if asked == method:
                effect()
            return answer

        self.phone.call = called

    def written(self) -> list[str]:
        return [method for method, _ in self.phone.calls if method in WRITES]

    async def seen(self, adapter: Adapter) -> dict[str, Any]:
        return {"seen": (await adapter.call("screen.read"))["version"]}

    async def texts(self, adapter: Adapter) -> list[str]:
        nodes = (await adapter.call("screen.read"))["nodes"]
        return [node["text"] for node in nodes]


ACTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("input.tap", {"selector": ROW}),
    ("input.tap", {"selector": ROW, "long": True}),
    ("input.text", {"selector": FIELD, "text": "달걀"}),
    ("input.key", {"key": "back"}),
    ("input.key", {"key": "enter"}),
    ("input.swipe", {"selector": LIST, "direction": "up"}),
    ("screen.scroll", {"container": LIST, "target": ROW}),
)
READS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("screen.read", {}),
    ("screen.read", {"within": LIST, "all": True}),
    ("screen.wait", {"selector": ROW, "until": "present", "timeout": 0}),
    ("screen.wait", {"selector": ROW, "until": "absent", "timeout": 0}),
    ("screen.wait", {"until": "idle", "timeout": 1}),
    ("screen.info", {}),
)


class Ops(Listed):
    async def test_every_op_runs_without_a_lease_with_a_listed_app_in_front(self):
        adapter = await self.adapter()
        for screen, front in ((NOTES, PACKAGE), (STORE, SHOP)):
            self.show(screen, front)
            for op, args in READS:
                with self.subTest(op=op, args=args, front=front):
                    result = await adapter.call(op, **args)
                    self.assertNotIn("outcome", result)
            for op, args in ACTS:
                with self.subTest(op=op, args=args, front=front):
                    seen = await self.seen(adapter)
                    result = await adapter.call(op, **args, **AFTER, **seen)
                    self.assertEqual(result["outcome"], "done", result)
                    self.assertEqual(result["screen"]["package"], front)

    async def test_a_read_and_an_act_behind_another_app_get_nothing_and_do_nothing(
        self,
    ):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        for op, args in (*READS, *ACTS):
            self.show(SETTINGS, OTHER)
            writes = op.startswith("input.") or op == "screen.scroll"
            with self.subTest(op=op, args=args):
                result = await adapter.call(op, **args, **(seen if writes else {}))
                if writes:
                    seen = {"seen": seen["seen"] + 1}
                    self.assertEqual(result, OUTSIDE | {"version": seen["seen"]})
                else:
                    self.assertEqual(result, OUTSIDE | {"version": seen["seen"]})
                record = self.recorded.records("op")[-1]
                self.assertEqual(record["result"], "failed: outside_grant")
        self.assertEqual(self.written(), [])

    async def test_home_and_a_listed_app_work_behind_another_app(self):
        adapter = await self.adapter()
        self.show(SETTINGS, OTHER)
        version = (await adapter.call("screen.read"))["version"]
        for op, args in (
            ("input.key", {"key": "home"}),
            ("app.start", {"package": SHOP}),
            ("app.start", {"package": PACKAGE, "url": "https://example.org/a"}),
        ):
            with self.subTest(op=op):
                result = await adapter.call(op, **args, seen=version)
                self.assertEqual(result, {"outcome": "done"})
                version += 1
        self.assertEqual(self.written(), ["pressKeyCode", "am start", "am start"])

    async def test_what_no_rule_allows_reaches_no_phone(self):
        adapter = await self.adapter()
        for op, args in (
            ("app.start", {"package": OTHER, "seen": 0}),
            ("app.start", {"url": "https://example.org/a", "seen": 0}),
            ("input.tap", {"x": 1, "y": 2, "seen": 0}),
            ("screen.read", {"within": {"package": OTHER}}),
            ("screen.toast", {}),
        ):
            with self.subTest(op=op, args=args):
                error = await self.error(adapter, op, **args)
                self.assertIn(f"may use only {PACKAGE}, {SHOP}", error)
                self.assertNotIn(OTHER, error)
        self.assertEqual(self.phone.log, [])

    async def test_a_lease_is_held_to_the_same_apps(self):
        adapter = await self.leased()
        self.assertEqual(await self.texts(adapter), ["우유", "보내기"])
        self.show(SETTINGS, OTHER)
        for op, args in (*READS, *ACTS):
            with self.subTest(op=op, args=args):
                result = await adapter.call(op, **args)
                self.assertLessEqual(OUTSIDE.items(), result.items())
        self.assertEqual(self.written(), [])


class Shown(Listed):
    async def test_a_write_that_led_to_another_app_is_done_and_shows_nothing_of_it(
        self,
    ):
        self.after("click", lambda: self.show(SETTINGS, OTHER))
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        result = await adapter.call("input.tap", selector=ROW, **AFTER, **seen)
        self.assertEqual(
            result,
            {
                "outcome": "done",
                "unread": "outside_grant",
                "version": seen["seen"] + 1,
            },
        )
        home = await adapter.call("input.key", key="home", seen=result["version"])
        self.assertEqual(home, {"outcome": "done"})

    async def test_a_failed_write_shows_the_screen_after_it_by_the_same_rule(self):
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.show(SETTINGS, OTHER)
        result = await adapter.call("input.tap", selector=ROW, **AFTER, **seen)
        self.assertEqual(
            result,
            OUTSIDE | {"unread": "outside_grant", "version": seen["seen"] + 1},
        )

    async def test_the_wait_before_the_read_after_a_write_needs_no_listed_app(self):
        self.show(SETTINGS, OTHER)
        self.after("waitForWindowUpdate", lambda: self.show(STORE, SHOP))
        adapter = await self.adapter()
        version = (await adapter.call("screen.read"))["version"]
        result = await adapter.call(
            "app.start", package=SHOP, then="read", rest=1, seen=version
        )
        self.assertEqual(result["screen"]["package"], SHOP)

    async def test_no_error_and_no_failure_tells_of_another_app(self):
        adapter = await self.leased()
        self.phone.launches = Failed(Failure.ERROR, detail=f"Activity: {OTHER}")
        self.assertEqual(
            await adapter.call("app.start", package=PACKAGE),
            {"outcome": "failed", "reason": "error"},
        )
        self.phone.errors = dict.fromkeys(
            (INFOS, EXIST, DUMP, IDLE, "scrollTo", "swipe", "setText"), SECRET
        )
        for op, args in (*READS, *ACTS):
            with self.subTest(op=op, args=args):
                response = await adapter.request(op, **args)
                self.assertNotIn(SECRET, json.dumps(response, ensure_ascii=False))

    async def test_error_beside_a_popup_tells_nothing_of_it(self):
        rule = {"when": {"text": SECRET}, "tap": {"text": SECRET}}
        self.declare([PACKAGE], popups={OTHER: {"notice": rule}})
        adapter = await self.adapter()
        seen = await self.seen(adapter)
        self.phone.errors = {EXIST: f"UiSelector[TEXT={SECRET}, PACKAGE={OTHER}]"}
        said = await adapter.request("input.key", key="home", **seen)
        self.assertEqual(said["error"], f"{EXIST}: it failed on the phone")

    async def test_only_a_popup_of_a_listed_app_is_named(self):
        rule = {"when": ROW, "tap": ROW}
        for package, screen, told in (
            (PACKAGE, NOTES, {"popup": "notice"}),
            (OTHER, SETTINGS, {}),
        ):
            self.declare([PACKAGE], popups={package: {"notice": rule}})
            self.show(screen, package)
            adapter = await self.adapter()
            version = (await adapter.call("screen.read"))["version"]
            with (
                self.subTest(package=package),
                mock.patch.object(phone, "CLOSE_TIMEOUT", 0),
            ):
                result = await adapter.call(
                    "input.key", key="home", **AFTER, seen=version
                )
                result.pop("screen", None)
                result.pop("record", None)
                self.assertEqual(
                    result,
                    {"outcome": "failed", "reason": "stale", "version": version + 1}
                    | told,
                )
        self.assertEqual(self.written(), ["click", "click"])


class Reload(Listed):
    async def test_the_new_list_counts_from_the_next_request(self):
        for leased in (False, True):
            self.declare([PACKAGE, SHOP], serverIdle=60)
            adapter = await (self.leased() if leased else self.adapter())
            with self.subTest(leased=leased):
                self.assertEqual(await self.texts(adapter), ["우유", "보내기"])
                self.declare([SHOP], serverIdle=60)
                hidden = await adapter.call("screen.read")
                self.assertLessEqual(OUTSIDE.items(), hidden.items())
                self.declare([PACKAGE], serverIdle=60)
                self.assertEqual(await self.texts(adapter), ["우유", "보내기"])
            await adapter.close()
            await self.owner.settle()

    async def test_an_open_lease_of_the_whole_screen_gets_the_list(self):
        self.declare("all")
        self.show(SETTINGS, OTHER)
        adapter = await self.leased()
        self.assertEqual(await self.texts(adapter), ["우유", SECRET])
        self.declare([PACKAGE])
        hidden = await adapter.call("screen.read")
        self.assertLessEqual(OUTSIDE.items(), hidden.items())

    async def test_an_op_that_waited_for_the_turn_goes_by_the_new_list(self):
        adapter = await self.adapter()
        for op, args in (
            ("app.start", {"package": PACKAGE}),
            ("input.tap", {"selector": ROW}),
        ):
            self.declare([PACKAGE, SHOP])
            seen = await self.seen(adapter)
            holder = await self.leased()
            with self.subTest(op=op):
                asked = self.start(adapter, op, **args, **seen)
                await asyncio.sleep(0.05)
                self.declare([SHOP])
                await holder.close()
                result = (await asyncio.wait_for(asked, 5))["result"]
                self.assertLessEqual(OUTSIDE.items(), result.items())
        self.assertEqual(self.written(), [])


if __name__ == "__main__":
    unittest.main()
