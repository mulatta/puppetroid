import base64
import json
import unittest
from typing import Any

from fakecompanion import Adapter
from fakepicture import BLOCKED, JPEG, SMALL, front, shot
from fakescreen import DUMP, NOTES, PACKAGE, element, hierarchy
from test_lease import OnePhone

from puppetroid.adapter.access import Apps, Whole
from puppetroid.config import ConfigError, parse_config

SHOP = "org.example.shop"
OTHER = "org.example.settings"
SECRET = "비밀 설정"
SETTINGS = hierarchy(
    element("Button", text=SECRET, package=OTHER, clickable="true", bounds="[0,0][9,9]")
)
ON_PIN = {"x": 51, "y": 102}
TOUCH = [206, 430, 100]
STALE = {"outcome": "failed", "reason": "stale"}


def declared(**right: Any) -> dict[str, Any]:
    adapters = {
        name: {"device": "phone", "user": name} | right for name in ("test", "agent")
    }
    return {
        "version": 1,
        "devices": {"phone": {"holdIdle": 0}},
        "adapters": adapters,
        "operators": ["alice"],
    }


LISTED = {"apps": [PACKAGE, SHOP], "capture": [PACKAGE]}
WHOLE = {"requires": {"screen": True}, "capture": [PACKAGE]}


class Declared(unittest.TestCase):
    def test_capture_is_off_until_the_host_names_an_app(self):
        both = frozenset({PACKAGE, SHOP})
        for right, screen in (
            ({"apps": [PACKAGE, SHOP]}, Apps(both)),
            (LISTED, Apps(both, frozenset({PACKAGE}))),
            ({"requires": {"screen": True}}, Whole()),
            (WHOLE, Whole(frozenset({PACKAGE}))),
            ({"apps": [PACKAGE, SHOP], "capture": "all"}, Apps(both, both)),
            ({"requires": {"screen": True}, "capture": "all"}, Whole("all")),
        ):
            with self.subTest(right=right):
                config = parse_config(declared(**right))
                self.assertEqual(config.adapters["test"].screen, screen)

    def test_a_capture_that_the_adapter_could_not_use_is_an_error(self):
        for right in (
            {"capture": [PACKAGE]},
            {"capture": "all"},
            {"apps": [SHOP], "capture": [PACKAGE]},
            {"grants": {"send": {"app": PACKAGE}}, "capture": [PACKAGE]},
            {"apps": [PACKAGE], "capture": PACKAGE},
            {"apps": [PACKAGE], "capture": ["com..example"]},
        ):
            with self.subTest(right=right), self.assertRaises(ConfigError) as refused:
                parse_config(declared(**right))
            self.assertIn("adapters.test.capture", str(refused.exception))


class Capturing(OnePhone):
    right: dict[str, Any] = LISTED

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["agent"] = self.users.stranger
        self.users.uids["alice"] = self.users.stranger + 1
        self.declare(**self.right)
        self.phone.answers = {
            DUMP: NOTES,
            "click": True,
            "pressKeyCode": True,
            "waitForWindowUpdate": False,
        }
        self.show()

    def declare(self, **right: Any) -> None:
        self.config.write_text(json.dumps(declared(**right)))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    def show(self, **changed: Any) -> None:
        shown = front(**changed)
        self.phone.answers |= {
            "capture": shot(),
            "front": shown,
            "deviceInfo": {"currentPackageName": shown["package"]},
        }

    async def named(self, name: str) -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def captured(self, adapter: Adapter) -> dict[str, Any]:
        taken = await adapter.call("screen.capture")
        return {
            "at": ON_PIN | {"capture": taken["capture"]},
            "seen": taken["version"],
        }

    def clicks(self) -> list[list[Any]]:
        return [params for method, params in self.phone.calls if method == "click"]

    def last(self) -> dict[str, Any]:
        return self.recorded.records("op")[-1]


class Pictures(Capturing):
    async def test_a_capture_answers_the_picture_its_size_and_the_version(self):
        adapter = await self.named("test")
        taken = await adapter.call("screen.capture")
        self.assertEqual(base64.b64decode(taken["picture"]), JPEG)
        self.assertEqual(
            {name: taken[name] for name in ("width", "height", "package")},
            SMALL | {"package": PACKAGE},
        )
        read = await adapter.call("screen.read")
        self.assertEqual(taken["version"], read["version"])

    async def test_only_an_app_that_the_host_names_is_captured(self):
        adapter = await self.named("test")
        for package, dump, reason in (
            (SHOP, NOTES.replace(PACKAGE, SHOP), "capture_not_allowed"),
            (OTHER, SETTINGS, "outside_grant"),
        ):
            self.show(package=package)
            self.phone.answers[DUMP] = dump
            self.phone.calls.clear()
            with self.subTest(package=package):
                answer = await adapter.call("screen.capture")
                version = answer.pop("version")
                self.assertIsInstance(version, int)
                self.assertEqual(answer, {"outcome": "failed", "reason": reason})
                called = [method for method, _ in self.phone.calls]
                self.assertNotIn("capture", called)
                self.assertEqual(self.last()["result"], f"failed: {reason}")
                self.assertNotIn("capture", self.last())

    async def test_a_host_that_names_no_app_refuses_before_the_phone_is_asked(self):
        adapter = await self.named("test")
        for right in ({"apps": [PACKAGE]}, {"requires": {"screen": True}}):
            self.declare(**right)
            self.phone.calls.clear()
            with self.subTest(right=right):
                error = await self.error(adapter, "screen.capture")
                self.assertIn("may capture no app", error)
                self.assertEqual(self.phone.calls, [])

    async def test_a_window_that_blocks_capture_is_named_as_the_reason(self):
        self.phone.answers["capture"] = BLOCKED
        adapter = await self.named("test")
        answer = await adapter.call("screen.capture")
        self.assertEqual(answer["reason"], "capture_blocked")
        self.assertNotIn("picture", answer)

    async def test_the_audit_holds_the_hash_and_the_size_and_no_picture(self):
        adapter = await self.named("test")
        taken = await adapter.call("screen.capture")
        record = self.last()
        self.assertEqual(
            record["capture"],
            {
                "id": taken["capture"],
                "hash": self.recorded.audit.hash(taken["picture"]),
                "bytes": len(JPEG),
            },
        )
        self.assertEqual((record["result"], record["app"]), ("ok", PACKAGE))
        self.assertNotIn(taken["picture"], "".join(self.recorded.lines))

    async def test_the_cli_and_an_adapter_with_grants_capture_nothing(self):
        self.users.connect_as("alice")
        operator = await Adapter.connect(self.socket)
        self.addAsyncCleanup(operator.close)
        await operator.call("lease.open")
        self.assertIn("hello", await self.error(operator, "screen.capture"))
        await operator.call("lease.close")
        self.declare(grants={"send": {"app": PACKAGE, "tap": ["send"]}})
        macros = await self.named("test")
        await macros.call("lease.open", grant="send")
        for op, args in (
            ("screen.capture", {}),
            ("input.tap", {"at": ON_PIN | {"capture": "x"}}),
        ):
            self.assertIn("no grant for", await self.error(macros, op, **args))


class Taps(Capturing):
    async def test_a_tap_at_a_point_of_the_picture_touches_the_phone_there(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        self.assertEqual(await adapter.call("input.tap", **tap), {"outcome": "done"})
        self.assertEqual(self.clicks(), [TOUCH])
        self.assertEqual(self.last()["args"]["at"], tap["at"])

    async def test_a_tap_answers_the_screen_after_it_as_other_writes_do(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        answer = await adapter.call("input.tap", **tap, then="read", rest=1)
        self.assertEqual(answer["outcome"], "done")
        self.assertEqual(answer["screen"]["version"], tap["seen"] + 1)

    async def test_the_next_tap_needs_a_new_capture(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        await adapter.call("input.tap", **tap)
        version = tap["seen"] + 1
        for seen in (tap["seen"], version):
            answer = await adapter.call("input.tap", **tap | {"seen": seen})
            self.assertEqual(answer["reason"], "stale")
        self.assertEqual(self.clicks(), [TOUCH])

    async def test_a_changed_window_is_stale_and_shows_nothing(self):
        for change in (
            {"height": 800},
            {"windows": ["1 20 90 380 700 notice"]},
            {"rotation": 2},
            {"package": SHOP},
        ):
            self.show()
            adapter = await self.named("test")
            tap = await self.captured(adapter)
            self.show(**change)
            with self.subTest(change=sorted(change)):
                answer = await adapter.call("input.tap", **tap, then="read", rest=1)
                self.assertEqual(answer, STALE | {"version": tap["seen"] + 1})
                self.assertEqual(self.last()["result"], "failed: stale")
        self.assertEqual(self.clicks(), [])

    async def test_a_write_of_another_makes_the_picture_stale(self):
        adapter, agent = await self.named("test"), await self.named("agent")
        tap, others = await self.captured(adapter), await self.captured(agent)
        await agent.call("input.tap", **others)
        answer = await adapter.call("input.tap", **tap)
        self.assertEqual(answer, STALE | {"version": tap["seen"] + 1})
        self.assertEqual(self.clicks(), [TOUCH])

    async def test_a_point_outside_the_picture_is_refused(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        for x, y in ((100, 0), (0, 200), (-1, 5)):
            with self.subTest(x=x, y=y):
                at = tap["at"] | {"x": x, "y": y}
                error = await self.error(adapter, "input.tap", **tap | {"at": at})
                self.assertIn("outside the picture of 100x200", error)
        self.assertEqual(await adapter.call("input.tap", **tap), {"outcome": "done"})

    async def test_a_malformed_tap_is_refused(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        for args in (
            tap | {"selector": {"text": "우유"}},
            tap | {"long": True},
            tap | {"at": ON_PIN},
            tap | {"at": [51, 102]},
            tap | {"at": tap["at"] | {"x": "51"}},
            {"at": tap["at"]},
            {"seen": tap["seen"]},
        ):
            with self.subTest(args=sorted(args)):
                await self.error(adapter, "input.tap", **args)
        self.assertEqual(self.clicks(), [])

    async def test_a_picture_is_no_way_to_tap_by_the_points_of_the_phone(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        error = await self.error(adapter, "input.tap", **tap, x=1, y=2)
        self.assertIn("asks for more", error)

    async def test_an_app_off_the_list_after_a_reload_is_not_tapped(self):
        for right, answer in (
            ({"apps": [PACKAGE, SHOP]}, {"reason": "capture_not_allowed"}),
            (
                {"apps": [SHOP], "capture": [SHOP]},
                {"reason": "outside_grant"},
            ),
        ):
            self.declare(**LISTED)
            adapter = await self.named("test")
            tap = await self.captured(adapter)
            self.declare(**right)
            with self.subTest(right=right):
                tapped = await adapter.call("input.tap", **tap)
                self.assertEqual(tapped["reason"], answer["reason"])
        self.assertEqual(self.clicks(), [])


class Kept(Capturing):
    async def test_the_picture_of_another_adapter_is_stale(self):
        adapter, agent = await self.named("test"), await self.named("agent")
        taps = [await self.captured(one) for one in (adapter, agent)]
        self.assertNotEqual(taps[0]["at"], taps[1]["at"])
        answer = await adapter.call("input.tap", **taps[1])
        self.assertEqual(answer["reason"], "stale")
        self.assertEqual(self.clicks(), [])

    async def test_a_picture_of_an_owner_that_ended_is_stale(self):
        adapter = await self.named("test")
        seen = (await adapter.call("screen.read"))["version"]
        at = ON_PIN | {"capture": "0123456789abcdef"}
        answer = await adapter.call("input.tap", at=at, seen=seen)
        self.assertEqual(answer["reason"], "stale")
        self.assertEqual(self.clicks(), [])

    async def test_only_the_newest_picture_takes_a_tap(self):
        adapter = await self.named("test")
        older, newer = [await self.captured(adapter) for _ in range(2)]
        self.assertEqual(older["seen"], newer["seen"])
        answer = await adapter.call("input.tap", **older)
        self.assertEqual(answer["reason"], "stale")
        self.assertEqual(self.clicks(), [])
        newest = await self.captured(adapter)
        self.assertEqual(await adapter.call("input.tap", **newest), {"outcome": "done"})

    async def test_a_tap_whose_answer_was_lost_runs_once(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        first, second = (self.start(adapter, "input.tap", **tap) for _ in range(2))
        outcomes = [(await one)["result"] for one in (first, second)]
        self.assertEqual([o["outcome"] for o in outcomes], ["done", "failed"])
        self.assertEqual(self.clicks(), [TOUCH])

    async def test_a_touch_without_an_answer_is_unknown(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        self.phone.fails.add("click")
        self.assertEqual(await adapter.call("input.tap", **tap), {"outcome": "unknown"})


class WholeScreen(Capturing):
    right = WHOLE

    async def test_an_adapter_with_the_whole_screen_captures_the_named_app_alone(self):
        adapter = await self.named("test")
        tap = await self.captured(adapter)
        self.assertEqual(await adapter.call("input.tap", **tap), {"outcome": "done"})
        self.show(package=SHOP)
        answer = await adapter.call("screen.capture")
        self.assertEqual(answer["reason"], "capture_not_allowed")

    async def test_all_is_every_app_that_the_adapter_may_use(self):
        for right, reason in (
            ({"requires": {"screen": True}}, None),
            ({"apps": [PACKAGE, SHOP]}, None),
            ({"apps": [PACKAGE]}, "outside_grant"),
        ):
            self.declare(**right, capture="all")
            self.show(package=SHOP)
            adapter = await self.named("test")
            with self.subTest(right=right):
                answer = await adapter.call("screen.capture")
                self.assertEqual(answer.get("reason"), reason)
                if reason is None:
                    tap = await self.captured(adapter)
                    done = await adapter.call("input.tap", **tap)
                    self.assertEqual(done, {"outcome": "done"})

    async def test_a_lease_takes_no_tap_by_picture(self):
        adapter = await self.named("test")
        await adapter.call("lease.open")
        tap = await self.captured(adapter)
        for args in (tap, {"at": tap["at"]}):
            await self.error(adapter, "input.tap", **args)
        self.assertEqual(self.clicks(), [])


if __name__ == "__main__":
    unittest.main()
