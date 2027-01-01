from typing import Any

from fakescreen import (
    DUMP,
    EXIST,
    IDLE,
    INFO,
    INFOS,
    NOTES,
    PACKAGE,
    TOAST,
    element,
    hierarchy,
)
from test_lease import OnePhone

from puppetroid.phone import Failed, Failure, Step, Unknown, server_selector

DELETE = {"text": "지우기"}
FRONT = "deviceInfo"
SECOND_ROW = {"desc": "둘째 줄"}
FIELD = {"class": "android.widget.EditText"}
LIST = {"class": "android.widget.FrameLayout"}
TOFU = {"text": "두부"}
OPS: dict[str, dict[str, Any]] = {
    "app.start": {"package": PACKAGE},
    "screen.read": {},
    "screen.wait": {"selector": DELETE, "until": "present", "timeout": 0},
    "input.tap": {"x": 1, "y": 2},
    "input.text": {"selector": FIELD, "text": "달걀"},
    "input.key": {"key": "back"},
    "input.swipe": {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50},
}
WRITES = {op: args for op, args in OPS.items() if not op.startswith("screen.")}


def met(waited: dict[str, Any]) -> tuple[list[Any] | None, bool]:
    return waited.get("nodes"), waited["met"]


class Ops(OnePhone):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers = {
            DUMP: NOTES,
            "click": True,
            "setText": True,
            "pressKeyCode": True,
            "swipe": True,
        }

    def writes(self) -> list[tuple[str, list[Any]]]:
        reads = (DUMP, IDLE, INFOS, EXIST, FRONT)
        return [call for call in self.phone.calls if call[0] not in reads]


class Refused(Ops):
    async def test_every_write_needs_a_lease(self):
        adapter = await self.adapter()
        for op, args in WRITES.items():
            with self.subTest(op=op):
                self.assertIn("lease.open", await self.error(adapter, op, **args))
        await adapter.call("lease.open")
        await adapter.call("lease.close")
        for op, args in WRITES.items():
            with self.subTest(op=op, after="close"):
                await self.error(adapter, op, **args)
        await self.owner.settle()
        self.assertEqual(self.phone.calls, [])

    async def test_a_selector_without_a_field_is_refused(self):
        adapter = await self.leased()
        for selector in (
            {},
            {"within": None},
            {"text": "지우기", "within": {}},
            {"label": "지우기"},
            {"text": ""},
            {"text": 5},
            {"index": -1},
            {"index": True},
            {"index": 0.5},
            {"within": "둘째 줄"},
            "지우기",
            None,
        ):
            with self.subTest(selector=selector):
                await self.error(adapter, "input.tap", selector=selector)
                await self.error(adapter, "input.text", selector=selector, text="달걀")
                await self.error(
                    adapter,
                    "screen.wait",
                    selector=selector,
                    until="present",
                    timeout=0,
                )
        await self.error(adapter, "screen.read", within={})
        self.assertEqual(self.phone.calls, [])

    async def test_arguments_of_another_shape_are_refused(self):
        adapter = await self.leased(timeout=5)
        for op, args in (
            ("app.start", {}),
            ("app.start", {"package": ""}),
            ("app.start", {"url": ""}),
            ("app.start", {"url": 5}),
            ("app.start", {"url": "example.org/a"}),
            ("app.start", {"url": "https://example.org/a b"}),
            ("app.start", {"url": "https://example.org/a\nb"}),
            ("app.start", {"url": "file:///sdcard/a"}),
            ("app.start", {"url": "Content://media/a"}),
            ("app.start", {"url": "intent:#Intent;end"}),
            ("app.start", {"url": "javascript:alert(1)"}),
            ("app.start", {"url": "https://example.org/", "package": ""}),
            ("screen.read", {"all": "yes"}),
            ("screen.wait", {"selector": DELETE, "until": "gone", "timeout": 1}),
            ("screen.wait", {"selector": DELETE, "until": "present"}),
            ("screen.wait", {"selector": DELETE, "until": "present", "timeout": -1}),
            ("screen.wait", {"selector": DELETE, "until": "present", "timeout": 6}),
            ("screen.wait", {"selector": DELETE, "timeout": 1}),
            ("screen.wait", {"until": "idle"}),
            ("screen.wait", {"until": "idle", "timeout": 6}),
            ("screen.wait", {"selector": DELETE, "until": "idle", "timeout": 1}),
            ("input.tap", {}),
            ("input.tap", {"x": 1}),
            ("input.tap", {"x": 1.5, "y": 2}),
            ("input.tap", {"selector": DELETE, "x": 1, "y": 2}),
            ("input.tap", {"x": 1, "y": 2, "long": 1}),
            ("input.text", {"selector": FIELD}),
            ("input.text", {"selector": FIELD, "text": 5}),
            ("input.key", {"key": "power"}),
            ("input.key", {}),
            ("input.swipe", {"from": [1, 2], "to": {"x": 3, "y": 4}, "ms": 50}),
            ("input.swipe", {"from": {"x": 1, "y": 2}, "ms": 50}),
            ("input.swipe", {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}}),
            (
                "input.swipe",
                {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 10001},
            ),
        ):
            with self.subTest(op=op, args=args):
                await self.error(adapter, op, **args)
        self.assertEqual(self.phone.calls, [])


class Writes(Ops):
    async def test_two_matches_without_an_index_are_listed_and_nothing_is_tapped(self):
        adapter = await self.leased()
        result = await adapter.call("input.tap", selector=DELETE)
        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(result["reason"], "ambiguous")
        self.assertEqual(
            result["nodes"],
            [
                {
                    "class": "android.widget.Button",
                    "res_id": "",
                    "text": "지우기",
                    "desc": "",
                    "bounds": [240, top, 320, top + 48],
                    "clickable": True,
                    "long_clickable": False,
                    "enabled": True,
                    "checkable": False,
                    "checked": False,
                    "selected": False,
                    "parent": None,
                }
                for top in (56, 104)
            ],
        )
        self.assertEqual(self.writes(), [])

    async def test_no_match_says_so_and_nothing_is_typed(self):
        adapter = await self.leased()
        result = await adapter.call(
            "input.text", selector={"text": "없는 것"}, text="달걀"
        )
        self.assertEqual(result, {"outcome": "failed", "reason": "no_match"})
        self.assertEqual(self.writes(), [])

    async def test_a_tap_names_its_node_by_within_or_by_index(self):
        adapter = await self.leased()
        for selector, centre in (
            ({**DELETE, "within": SECOND_ROW}, [280, 128]),
            ({**DELETE, "index": 0}, [280, 80]),
            (
                {**DELETE, "within": {"res_id": f"{PACKAGE}:id/row", "index": 1}},
                [280, 128],
            ),
        ):
            with self.subTest(selector=selector):
                self.phone.calls.clear()
                result = await adapter.call("input.tap", selector=selector)
                self.assertEqual(result, {"outcome": "done"})
                self.assertEqual(self.writes(), [("click", [*centre, 100])])

    async def test_a_tap_takes_a_point_and_may_be_long(self):
        adapter = await self.leased()
        self.assertEqual(
            await adapter.call("input.tap", x=30, y=40, long=True), {"outcome": "done"}
        )
        self.assertEqual(self.writes(), [("click", [30, 40, 1000])])

    async def test_a_server_that_does_not_answer_gives_unknown(self):
        adapter = await self.leased()
        self.phone.fails = {"click"}
        result = await adapter.call("input.tap", selector={**DELETE, "index": 1})
        self.assertEqual(result, {"outcome": "unknown"})
        self.phone.fails = set()
        self.assertEqual(
            await adapter.call("input.key", key="home"), {"outcome": "done"}
        )
        self.assertEqual(
            self.phone.log,
            ["start", FRONT, IDLE, INFOS, "click", "stop"]
            + ["start", FRONT, "pressKeyCode"],
        )

    async def test_an_app_start_that_does_not_end_gives_unknown(self):
        adapter = await self.leased()
        self.phone.launches = Unknown()
        self.assertEqual(
            await adapter.call("app.start", package=PACKAGE), {"outcome": "unknown"}
        )

    async def test_a_read_that_gets_no_answer_before_a_write_is_an_error(self):
        adapter = await self.leased()
        for method in (INFOS, DUMP):
            with self.subTest(method=method):
                self.phone.fails = {method}
                await self.error(adapter, "input.tap", selector=DELETE)
        self.assertEqual(self.writes(), [])

    async def test_a_disabled_node_is_named_and_nothing_is_tapped(self):
        adapter = await self.leased()
        self.phone.answers[DUMP] = hierarchy(
            element("Button", text="예약", enabled="false", bounds="[0,0][100,40]")
        )
        result = await adapter.call("input.tap", selector={"text": "예약"})
        del result["record"]
        self.assertEqual(
            result,
            {
                "outcome": "failed",
                "reason": "disabled",
                "nodes": [
                    {
                        "class": "android.widget.Button",
                        "res_id": "",
                        "text": "예약",
                        "desc": "",
                        "bounds": [0, 0, 100, 40],
                        "clickable": False,
                        "long_clickable": False,
                        "enabled": False,
                        "checkable": False,
                        "checked": False,
                        "selected": False,
                        "parent": None,
                    }
                ],
            },
        )
        self.assertEqual(self.writes(), [])

    async def test_a_write_that_the_phone_refuses_failed(self):
        adapter = await self.leased()
        self.phone.answers["click"] = False
        self.assertEqual(
            await adapter.call("input.tap", x=1, y=2),
            {"outcome": "failed", "reason": "rejected"},
        )
        self.phone.launches = Failed(Failure.NO_LAUNCHER)
        self.assertEqual(
            await adapter.call("app.start", package=PACKAGE),
            {"outcome": "failed", "reason": "no_launcher"},
        )
        self.phone.launches = Failed(Failure.NO_HANDLER)
        self.assertEqual(
            await adapter.call("app.start", url="puppetroid-test://open"),
            {"outcome": "failed", "reason": "no_handler"},
        )
        self.phone.answers_error = {"swipe"}
        result = await adapter.call(
            "input.swipe",
            **{"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50},
        )
        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(result["reason"], "error")
        self.assertIn("not found", result["detail"])

    async def test_text_goes_to_the_server_with_its_selector(self):
        adapter = await self.leased()
        result = await adapter.call("input.text", selector=FIELD, text="달걀 한 판")
        self.assertEqual(result, {"outcome": "done"})
        selector = server_selector((Step(class_name=FIELD["class"]),))
        self.assertEqual(self.writes(), [("setText", [selector, "달걀 한 판"])])

    async def test_each_write_reaches_the_server(self):
        adapter = await self.leased()
        for op, args, call in (
            ("app.start", {"package": PACKAGE}, ("am start", [PACKAGE])),
            (
                "app.start",
                {"url": "https://example.org/a?b=c&d"},
                ("am start", ["https://example.org/a?b=c&d", None]),
            ),
            (
                "app.start",
                {"url": "puppetroid-test://open", "package": PACKAGE},
                ("am start", ["puppetroid-test://open", PACKAGE]),
            ),
            ("input.key", {"key": "back"}, ("pressKeyCode", [4])),
            ("input.key", {"key": "home"}, ("pressKeyCode", [3])),
            ("input.key", {"key": "enter"}, ("pressKeyCode", [66])),
            (
                "input.swipe",
                {"from": {"x": 160, "y": 400}, "to": {"x": 160, "y": 100}, "ms": 300},
                ("swipe", [160, 400, 160, 100, 60]),
            ),
            ("input.text", {"selector": FIELD, "text": ""}, None),
        ):
            with self.subTest(op=op, args=args):
                self.phone.calls.clear()
                self.assertEqual(await adapter.call(op, **args), {"outcome": "done"})
                if call is not None:
                    self.assertEqual(self.writes(), [call])


class Scrolls(Ops):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers["scrollTo"] = True

    async def test_a_scroll_names_the_container_and_the_target_to_the_server(self):
        adapter = await self.leased()
        result = await adapter.call("screen.scroll", container=LIST, target=TOFU)
        self.assertEqual(result, {"outcome": "done", "found": True})
        container = server_selector((Step(class_name=LIST["class"]),))
        target = server_selector((Step(text=TOFU["text"]),))
        self.assertEqual(self.writes(), [("scrollTo", [container, target, True])])

    async def test_a_scroll_tells_the_server_its_direction(self):
        adapter = await self.leased()
        container = server_selector((Step(class_name=LIST["class"]),))
        target = server_selector((Step(text=TOFU["text"]),))
        for direction, vertical in (("horizontal", False), ("vertical", True)):
            with self.subTest(direction=direction):
                self.phone.calls.clear()
                result = await adapter.call(
                    "screen.scroll", container=LIST, target=TOFU, direction=direction
                )
                self.assertEqual(result, {"outcome": "done", "found": True})
                self.assertEqual(
                    self.writes(), [("scrollTo", [container, target, vertical])]
                )

    async def test_a_scroll_in_no_known_direction_scrolls_nothing(self):
        adapter = await self.leased()
        error = await self.error(
            adapter, "screen.scroll", container=LIST, target=TOFU, direction="left"
        )
        self.assertIn("direction", error)
        self.assertEqual(self.writes(), [])

    async def test_a_scroll_that_ends_without_the_target_says_so(self):
        adapter = await self.leased()
        self.phone.answers["scrollTo"] = False
        result = await adapter.call("screen.scroll", container=LIST, target=TOFU)
        self.assertEqual(result, {"outcome": "done", "found": False})

    async def test_a_container_that_is_missing_or_ambiguous_scrolls_nothing(self):
        adapter = await self.leased()
        missing = await adapter.call(
            "screen.scroll", container={"class": "android.widget.ListView"}, target=TOFU
        )
        self.assertEqual(missing, {"outcome": "failed", "reason": "no_match"})
        rows = await adapter.call(
            "screen.scroll", container={"res_id": f"{PACKAGE}:id/row"}, target=TOFU
        )
        self.assertEqual((rows["outcome"], rows["reason"]), ("failed", "ambiguous"))
        self.assertEqual(len(rows["nodes"]), 2)
        self.assertEqual(self.writes(), [])

    async def test_a_scroll_needs_a_lease(self):
        adapter = await self.adapter()
        error = await self.error(adapter, "screen.scroll", container=LIST, target=TOFU)
        self.assertIn("lease.open", error)
        self.assertEqual(self.phone.calls, [])


class Swipes(Ops):
    async def test_a_swipe_across_a_node_runs_inside_it_the_way_named(self):
        adapter = await self.leased()
        row = {"desc": "첫째 줄"}
        for selector, direction, points in (
            (LIST, "left", [256, 240, 64, 240]),
            (LIST, "right", [64, 240, 256, 240]),
            (LIST, "up", [160, 384, 160, 96]),
            (LIST, "down", [160, 96, 160, 384]),
            (row, "left", [256, 80, 64, 80]),
            (row, "up", [160, 94, 160, 66]),
        ):
            with self.subTest(selector=selector, direction=direction):
                self.phone.calls.clear()
                result = await adapter.call(
                    "input.swipe", selector=selector, direction=direction
                )
                self.assertEqual(result, {"outcome": "done"})
                self.assertEqual(self.writes(), [("swipe", [*points, 60])])

    async def test_a_node_that_is_missing_or_ambiguous_gets_no_swipe(self):
        adapter = await self.leased()
        missing = await adapter.call(
            "input.swipe",
            selector={"class": "android.widget.ListView"},
            direction="left",
        )
        self.assertEqual(missing, {"outcome": "failed", "reason": "no_match"})
        rows = await adapter.call(
            "input.swipe", selector={"res_id": f"{PACKAGE}:id/row"}, direction="left"
        )
        self.assertEqual((rows["outcome"], rows["reason"]), ("failed", "ambiguous"))
        self.assertEqual(self.writes(), [])

    async def test_a_swipe_takes_a_node_and_a_direction_or_two_points(self):
        adapter = await self.leased()
        start, end = {"x": 1, "y": 2}, {"x": 3, "y": 4}
        for args in (
            {"selector": LIST, "direction": "left", "from": start, "to": end},
            {"direction": "left"},
            {"selector": LIST},
            {"selector": LIST, "direction": "sideways"},
        ):
            with self.subTest(args=args):
                await self.error(adapter, "input.swipe", **args)
        self.assertEqual(self.writes(), [])


class Window(Ops):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers |= {"deviceInfo": INFO, "getLastToast": TOAST}

    async def test_info_gives_the_size_the_rotation_and_the_app_in_front(self):
        adapter = await self.leased()
        info = await adapter.call("screen.info")
        self.assertEqual(
            info,
            {
                "width": 320,
                "height": 640,
                "rotation": 1,
                "package": PACKAGE,
                "version": info["version"],
            },
        )
        self.assertIsInstance(info["version"], int)
        self.assertEqual(self.phone.calls, [(FRONT, [])])

    async def test_toast_gives_the_last_toast_or_none(self):
        adapter = await self.leased()
        toast = await adapter.call("screen.toast")
        self.assertEqual(toast["text"], TOAST)
        self.assertIsInstance(toast["version"], int)
        self.phone.answers["getLastToast"] = None
        self.assertIsNone((await adapter.call("screen.toast"))["text"])
        self.assertEqual(self.writes(), [("getLastToast", [])] * 2)

    async def test_an_answer_of_another_shape_is_an_error(self):
        adapter = await self.leased()
        for method, answer in (
            ("deviceInfo", {**INFO, "displayWidth": "320"}),
            ("deviceInfo", {"displayWidth": 320}),
            ("deviceInfo", "info"),
            ("getLastToast", 5),
        ):
            with self.subTest(method=method, answer=answer):
                self.phone.answers[method] = answer
                op = "screen.info" if method == "deviceInfo" else "screen.toast"
                self.assertIn(method, await self.error(adapter, op))
            self.phone.answers |= {"deviceInfo": INFO, "getLastToast": TOAST}


class Reads(Ops):
    async def test_a_read_returns_the_nodes_that_say_something(self):
        adapter = await self.leased()
        nodes = (await adapter.call("screen.read"))["nodes"]
        self.assertEqual(
            [node["text"] for node in nodes],
            ["장보기", "", "우유", "지우기", "", "두부", "지우기", ""],
        )
        self.assertEqual(
            nodes[0],
            {
                "class": "android.widget.TextView",
                "res_id": f"{PACKAGE}:id/title",
                "text": "장보기",
                "desc": "",
                "bounds": [0, 24, 320, 56],
                "clickable": False,
                "long_clickable": False,
                "enabled": True,
                "checkable": False,
                "checked": False,
                "selected": False,
                "parent": None,
            },
        )
        self.assertEqual(
            [node["parent"] for node in nodes], [None, None, 1, 1, None, 4, 4, None]
        )
        every = await adapter.call("screen.read", all=True)
        self.assertEqual(len(every["nodes"]), 9)
        self.assertEqual(every["package"], PACKAGE)

    async def test_a_read_within_a_selector_returns_what_lies_under_it(self):
        adapter = await self.leased()
        nodes = (await adapter.call("screen.read", within=SECOND_ROW))["nodes"]
        self.assertEqual([node["text"] for node in nodes], ["두부", "지우기"])
        none = await adapter.call("screen.read", within={"text": "없는 것"})
        self.assertEqual(none["nodes"], [])

    async def test_a_wait_tells_whether_its_condition_was_met(self):
        adapter = await self.leased(timeout=5)
        present = await adapter.call(
            "screen.wait", selector=SECOND_ROW, until="present", timeout=5
        )
        self.assertTrue(present["met"])
        self.assertEqual([node["desc"] for node in present["nodes"]], ["둘째 줄"])
        missing = {"text": "없는 것"}
        self.assertEqual(
            met(
                await adapter.call(
                    "screen.wait", selector=missing, until="present", timeout=0
                )
            ),
            ([], False),
        )
        self.assertEqual(
            met(
                await adapter.call(
                    "screen.wait", selector=missing, until="absent", timeout=0
                )
            ),
            (None, True),
        )
        self.assertEqual(
            met(
                await adapter.call(
                    "screen.wait", selector=DELETE, until="absent", timeout=0
                )
            ),
            (None, False),
        )
        self.assertEqual(self.writes(), [])

    async def test_a_wait_until_idle_says_whether_the_screen_came_to_rest(self):
        adapter = await self.leased(timeout=5)
        version = (await adapter.call("screen.read"))["version"]
        for changing, timeout, met in ((False, 5, True), (True, 1, False)):
            with self.subTest(changing=changing):
                self.phone.answers["waitForWindowUpdate"] = changing
                self.assertEqual(
                    await adapter.call("screen.wait", until="idle", timeout=timeout),
                    {"met": met, "version": version},
                )
        self.assertEqual(
            {method for method, _ in self.phone.calls},
            {DUMP, "waitForWindowUpdate", FRONT},
        )

    async def test_a_screen_that_fits_no_line_is_an_error_and_the_connection_stays(
        self,
    ):
        adapter = await self.leased()
        long = "가" * 3000
        self.phone.answers[DUMP] = hierarchy(
            *(element("TextView", text=long) for _ in range(100))
        )
        self.assertIn("524288", await self.error(adapter, "screen.read"))
        self.phone.answers[DUMP] = NOTES
        self.assertEqual(len((await adapter.call("screen.read"))["nodes"]), 8)
