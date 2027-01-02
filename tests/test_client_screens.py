import asyncio
import json
import unittest
from typing import Any
from unittest import mock

from fakepicture import SMALL, front
from fakescreen import DUMP, PACKAGE, element, hierarchy
from test_clients import BACK, CLIENTS, CONFIG, Gatewayed, client
from test_popups import NOTICE, RULE
from test_screen_apps_owner import OTHER, OUTSIDE, SETTINGS, SHOP

from puppetroid import screens as screens_module
from puppetroid import socket as socket_module
from puppetroid.audit import Held

AFTER = {"then": "read", "rest": 0}
ROW = {"text": "milk"}
SEND = {"text": "send"}
ON_PIN = {"x": 51, "y": 102}
UNKNOWN = "unknown_screen"


def page(*texts: str) -> str:
    return hierarchy(
        element(
            "FrameLayout",
            *(
                element("Button", text=text, clickable="true", bounds="[0,0][9,9]")
                for text in texts
            ),
            bounds="[0,0][99,99]",
        )
    )


NOTES = page("milk", "send")
TWINS = hierarchy(
    *(
        element(
            "LinearLayout",
            element(
                "Button",
                text="delete",
                clickable="true",
                bounds=f"[240,{top}][320,{top + 48}]",
            ),
            content_desc=f"row {row}",
            bounds=f"[0,{top}][320,{top + 48}]",
        )
        for row, top in ((1, 56), (2, 104))
    )
)
MIXED = hierarchy(
    element(
        "FrameLayout",
        element("Button", text="milk", clickable="true", bounds="[0,0][9,9]"),
        element(
            "LinearLayout",
            element(
                "Button",
                text="pay",
                package=SHOP,
                clickable="true",
                bounds="[20,0][40,20]",
            ),
            package=SHOP,
            content_desc="till",
            bounds="[20,0][40,20]",
        ),
        content_desc="list",
        bounds="[0,0][99,99]",
    )
)


def elements(read: dict[str, Any]) -> dict[str, int]:
    return {
        node["text"]: node["element"] for node in read["nodes"] if "element" in node
    }


class Named(Gatewayed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers[DUMP] = NOTES

    async def read(self, name: str = "alice", **args: Any) -> dict[str, Any]:
        return await self.get(name, "screen.read", **{"all": True} | args)

    async def refused(self, name: str, op: str, **args: Any) -> str:
        response = await self.ask(name, op, **args)
        self.assertFalse(response["ok"], response)
        return response.get("reason", response["error"])

    def taps(self) -> list[Any]:
        return [params for method, params in self.phone.calls if method == "click"]


class Names(Named):
    async def test_a_read_names_the_screen_and_no_version_and_no_record(self):
        read = await self.read()
        self.assertEqual(set(read), {"name", "nodes", "package"})
        self.assertRegex(read["name"], "^[b-z]{5}$")
        self.assertNotEqual(read["name"], (await self.read())["name"])

    async def test_a_write_over_another_connection_is_linked_to_its_read(self):
        first = await self.read()
        shown = self.ops("screen.read")[-1]["id"]
        await self.read()
        tapped = await self.get(
            "alice", "input.tap", screen=first["name"], element=elements(first)["milk"]
        )
        self.assertEqual(tapped, {"outcome": "done"})
        record = self.ops("input.tap")[-1]
        self.assertEqual(record["saw"], shown)
        self.assertEqual(
            record["args"]["screen"], self.recorded.audit.hash(first["name"])
        )
        self.assertEqual(record["args"]["element"], elements(first)["milk"])
        self.assertEqual(
            record["args"]["selector"]["text"], self.recorded.audit.hash("milk")
        )
        self.assertNotIn("seen", record["args"])

    async def test_a_write_on_a_screen_that_changed_runs_nothing(self):
        first = await self.read()
        await self.get("alice", "input.key", **BACK, screen=first["name"])
        await self.read()
        self.assertEqual(
            await self.get("alice", "input.tap", selector=ROW, screen=first["name"]),
            {"outcome": "failed", "reason": "stale"},
        )
        self.assertEqual(self.taps(), [])

    async def test_a_redraw_in_the_same_window_goes_through(self):
        read = await self.read()
        taken = await self.get("alice", "screen.capture")
        self.phone.answers[DUMP] = page("milk", "drawn anew")
        self.assertEqual(
            await self.get("alice", "input.tap", at=ON_PIN, screen=taken["name"]),
            {"outcome": "done"},
        )
        read = await self.read()
        self.phone.answers[DUMP] = page("milk", "drawn again")
        self.assertEqual(
            await self.get("alice", "input.tap", selector=ROW, screen=read["name"]),
            {"outcome": "done"},
        )
        self.assertEqual(len(self.taps()), 2)

    async def test_a_name_that_no_screen_of_the_client_has_is_refused(self):
        await self.read()
        for given in (
            {},
            {"screen": "zzzzzz"},
            {"screen": None},
            {"screen": ["x"]},
            {"seen": self.owner.turns["phone"].version},
        ):
            with self.subTest(given=given):
                reason = await self.refused("alice", "input.key", **BACK, **given)
                self.assertEqual(reason, UNKNOWN)
        self.assertNotIn("pressKeyCode", self.touched())

    async def test_the_name_of_another_client_is_refused(self):
        name = (await self.read("agent"))["name"]
        await self.get("agent", "screen.done")
        await self.read()
        self.assertEqual(
            await self.refused("alice", "input.key", **BACK, screen=name), UNKNOWN
        )

    async def test_a_name_of_an_older_start_is_refused(self):
        name = (await self.read())["name"]
        await self.asyncSetUp()
        await self.read()
        self.assertEqual(
            await self.refused("alice", "input.key", **BACK, screen=name), UNKNOWN
        )

    async def test_a_name_that_dropped_out_of_the_table_is_refused(self):
        self.enterContext(mock.patch.object(screens_module, "SCREENS", 2))
        self.phone.answers[DUMP] = page("milk", "first")
        first = await self.read()
        self.phone.answers[DUMP] = NOTES
        second, _ = await self.read(), await self.read()
        self.assertEqual(
            await self.refused("alice", "input.key", **BACK, screen=first["name"]),
            UNKNOWN,
        )
        reason = await self.refused(
            "alice",
            "input.tap",
            screen=second["name"],
            element=elements(first)["first"],
        )
        self.assertEqual(reason, "unknown_element")
        await self.get("alice", "input.key", **BACK, screen=second["name"])

    async def test_a_name_that_the_client_never_got_takes_no_place(self):
        self.enterContext(mock.patch.object(screens_module, "SCREENS", 2))
        kept = [(await self.read())["name"] for _ in range(2)]
        with mock.patch.object(socket_module, "MAX_RESPONSE", 500):
            await self.refused("alice", "screen.read", all=True)
        self.assertEqual(list(self.owner.screens["alice"].shown), kept)
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        with mock.patch.object(ledger.contents, "append", side_effect=OSError("full")):
            self.assertIn(
                "audit unavailable",
                await self.refused("alice", "screen.read", all=True),
            )
        self.assertEqual(list(self.owner.screens["alice"].shown), kept)

    async def test_a_write_without_the_right_is_linked_to_the_screen_it_names(self):
        name = (await self.read("looker"))["name"]
        shown = self.ops("screen.read")[-1]["id"]
        errors = {
            await self.refused("looker", "input.key", **BACK, screen=given)
            for given in (name, "zzzzz")
        }
        self.assertEqual(errors, {"client 'looker' has no right to input.key"})
        known, unknown = self.ops("input.key")
        self.assertEqual((known.get("saw"), unknown.get("saw")), (shown, None))

    async def test_the_right_is_checked_before_the_screen(self):
        self.assertIn(
            "has no right to input.key",
            await self.refused("looker", "input.key", **BACK, screen="zzzzz"),
        )


class Reloaded(Named):
    async def named_after(self, **change: Any) -> str:
        self.declare(**CLIENTS)
        name = (await self.read())["name"]
        changed = CLIENTS["alice"] | change
        self.declare(**CLIENTS | {"alice": changed})
        return name

    async def test_a_name_from_before_the_client_lost_a_right_is_refused(self):
        for change in (
            {"apps": [PACKAGE], "capture": []},
            {"capture": []},
            {"shell": False},
        ):
            with self.subTest(change=change):
                name = await self.named_after(**change)
                self.assertEqual(
                    await self.refused("alice", "input.key", **BACK, screen=name),
                    UNKNOWN,
                )

    async def test_a_right_that_came_back_brings_no_name_back(self):
        name = await self.named_after(readOnly=True)
        self.declare(**CLIENTS)
        self.assertEqual(
            await self.refused("alice", "input.key", **BACK, screen=name), UNKNOWN
        )

    async def test_a_new_token_another_phone_and_a_return_start_with_no_screen(self):
        for change in (
            {"tokenHash": client("other")["tokenHash"]},
            {"device": "tablet"},
        ):
            with self.subTest(change=change):
                await self.named_after(**change)
                self.assertEqual(len(self.owner.screens["alice"].shown), 0)
        self.declare(**CLIENTS)
        await self.read()
        self.declare(agent=CLIENTS["agent"])
        self.assertEqual(set(self.owner.screens), {"agent"})
        self.declare(**CLIENTS)
        self.assertEqual(len(self.owner.screens["alice"].shown), 0)

    async def test_a_reload_that_leaves_the_client_alone_keeps_its_screens(self):
        name = (await self.read())["name"]
        self.declare(alice=CLIENTS["alice"])
        await self.get("alice", "input.key", **BACK, screen=name)

    async def test_a_read_that_the_loss_overtook_names_no_screen(self):
        self.phone.hold(DUMP)
        reading = self.start(await self.come("alice"), "screen.read", all=True)
        await self.until(lambda: DUMP in self.phone.log)
        self.declare(**CLIENTS | {"alice": CLIENTS["alice"] | {"shell": False}})
        self.phone.release()
        name = (await asyncio.wait_for(reading, 5))["result"]["name"]
        self.assertEqual(
            await self.refused("alice", "input.key", **BACK, screen=name), UNKNOWN
        )


class Numbers(Named):
    async def test_a_node_keeps_its_number_and_no_number_comes_twice(self):
        self.phone.answers[DUMP] = page("a", "b")
        self.assertEqual(elements(await self.read()), {"a": 1, "b": 2})
        self.phone.answers[DUMP] = page("c", "b")
        self.assertEqual(elements(await self.read()), {"c": 3, "b": 2})
        await self.get("alice", "screen.done")
        self.assertEqual(elements(await self.read("agent")), {"c": 1, "b": 2})

    async def test_a_number_that_dropped_out_goes_to_no_other_node(self):
        self.enterContext(mock.patch.object(screens_module, "SCREENS", 1))
        for texts, numbers in (
            (("a", "b"), {"a": 1, "b": 2}),
            (("a",), {"a": 1}),
            (("a", "c"), {"a": 1, "c": 3}),
        ):
            self.phone.answers[DUMP] = page(*texts)
            self.assertEqual(elements(await self.read()), numbers)

    async def test_a_number_from_within_a_node_finds_it_on_the_whole_screen(self):
        self.phone.answers[DUMP] = TWINS
        read = await self.read(within={"desc": "row 2"})
        tapped = await self.get(
            "alice",
            "input.tap",
            screen=read["name"],
            element=elements(read)["delete"],
        )
        self.assertEqual(tapped, {"outcome": "done"})
        self.assertEqual(self.taps(), [[280, 128, 100]])

    async def test_a_number_finds_a_node_of_a_second_package(self):
        self.declare(**CLIENTS | {"agent": client("agent", apps=[PACKAGE, SHOP])})
        self.phone.answers[DUMP] = MIXED
        for name in ("alice", "agent"):
            with self.subTest(name=name):
                self.phone.calls.clear()
                read = await self.read(name)
                tapped = await self.get(
                    name,
                    "input.tap",
                    screen=read["name"],
                    element=elements(read)["pay"],
                )
                self.assertEqual(tapped, {"outcome": "done"})
                self.assertEqual(self.taps(), [[30, 10, 100]])
                await self.get(name, "screen.done")

    async def test_a_number_of_an_earlier_screen_finds_its_node(self):
        first = await self.read()
        within = {"text": "milk"}
        last = await self.read(within=within)
        await self.get(
            "alice", "input.tap", screen=last["name"], element=elements(first)["send"]
        )
        self.assertEqual(len(self.taps()), 1)

    async def test_a_number_whose_node_is_gone_touches_nothing(self):
        read = await self.read()
        self.phone.answers[DUMP] = page("milk")
        tapped = await self.get(
            "alice", "input.tap", screen=read["name"], element=elements(read)["send"]
        )
        self.assertEqual(tapped["reason"], "no_match")
        self.assertEqual(self.taps(), [])

    async def test_a_number_that_no_screen_has_and_one_beside_a_selector(self):
        name = (await self.read())["name"]
        for given, why in (
            ({"element": 99}, "unknown_element"),
            ({"element": "1"}, "element is not a int"),
            (
                {"element": 1, "selector": ROW},
                "give an element or a selector, not both",
            ),
        ):
            with self.subTest(given=given):
                self.assertEqual(
                    await self.refused("alice", "input.tap", screen=name, **given), why
                )
        self.assertEqual(self.taps(), [])


class Before(Named):
    async def after(self, read: dict[str, Any]) -> dict[str, Any]:
        result = await self.get(
            "alice", "input.key", **BACK, screen=read["name"], **AFTER
        )
        return result["screen"]

    async def test_the_read_after_a_write_brings_the_screen_that_it_named(self):
        first = await self.read()
        self.phone.answers[DUMP] = page("milk", "new")
        screen = await self.after(first)
        self.assertEqual(set(screen), {"name", "nodes", "package", "rested", "before"})
        self.assertEqual(
            screen["before"], {"nodes": first["nodes"], "package": PACKAGE}
        )
        self.assertEqual(elements(screen)["milk"], elements(first)["milk"])
        self.assertEqual((await self.after(screen))["before"]["nodes"], screen["nodes"])

    async def test_a_screen_that_was_shown_in_part_is_not_brought(self):
        parts: list[dict[str, Any]] = [{"within": ROW}, {"all": False}]
        for part in parts:
            with self.subTest(part=part):
                read = await self.read(**part)
                self.assertNotIn("before", await self.after(read))

    async def test_it_is_left_out_before_the_screen_when_the_line_is_too_long(self):
        read = await self.read()
        size = len(json.dumps(read["nodes"], ensure_ascii=False).encode())
        with mock.patch.object(socket_module, "MAX_RESPONSE", size * 3 // 2):
            screen = await self.after(read)
        self.assertNotIn("before", screen)
        self.assertEqual(screen["nodes"], read["nodes"])

    async def test_a_screen_too_large_for_the_line_gets_no_name(self):
        read = await self.read()
        with mock.patch.object(socket_module, "MAX_RESPONSE", 500):
            result = await self.get(
                "alice", "input.key", **BACK, screen=read["name"], **AFTER
            )
        self.assertEqual(result, {"outcome": "done", "unread": "too_large"})


class Unshown(Named):
    async def test_an_app_that_the_client_may_not_use_has_a_name_and_no_node(self):
        self.phone.answers |= {
            DUMP: SETTINGS,
            "deviceInfo": {"currentPackageName": OTHER},
        }
        for op, args in (
            ("screen.read", {}),
            ("screen.wait", {"selector": ROW, "until": "present", "timeout": 0}),
            ("screen.info", {}),
        ):
            with self.subTest(op=op):
                hidden = await self.get("agent", op, **args)
                self.assertEqual(hidden, OUTSIDE | {"name": hidden["name"]})
        home = await self.get(
            "agent", "input.key", key="home", screen=hidden["name"], **AFTER
        )
        self.assertEqual(
            home, {"outcome": "done", "unread": "outside_grant", "name": home["name"]}
        )
        self.assertNotIn("saw", self.ops("input.key")[-1])
        behind = await self.get("agent", "input.tap", selector=ROW, screen=home["name"])
        self.assertEqual(behind, OUTSIDE | {"name": behind["name"]})

    async def test_a_refused_write_whose_screen_was_not_read_names_none(self):
        name = (await self.read("agent"))["name"]
        self.phone.answers |= {
            DUMP: SETTINGS,
            "deviceInfo": {"currentPackageName": OTHER},
        }
        self.phone.fails = {"waitForWindowUpdate"}
        self.assertEqual(
            await self.get(
                "agent", "input.key", **BACK, screen=name, then="read", rest=1
            ),
            OUTSIDE,
        )

    async def test_an_op_that_shows_no_screen_names_none(self):
        for op, args, fields in (
            ("screen.wait", {"until": "idle", "timeout": 0}, {"met"}),
            (
                "screen.wait",
                {"selector": ROW, "until": "present", "timeout": 0},
                {"met", "nodes"},
            ),
            ("screen.info", {}, {"width", "height", "rotation", "package"}),
        ):
            self.phone.answers["deviceInfo"] = {
                "displayWidth": 320,
                "displayHeight": 640,
                "displayRotation": 0,
                "currentPackageName": PACKAGE,
            }
            with self.subTest(op=op):
                self.assertEqual(set(await self.get("alice", op, **args)), fields)

    async def test_the_screen_after_a_known_popup_has_a_name(self):
        devices = {
            "phone": {"popups": {PACKAGE: {"notice": RULE}}, "holdIdle": 30},
            "tablet": {},
        }
        self.config.write_text(json.dumps(CONFIG | {"devices": devices}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers[DUMP] = NOTICE
        name = (await self.read())["name"]
        call = self.phone.call

        def closing(method: str, params: list[Any], timeout: float) -> Any:
            if method == "click":
                self.phone.answers[DUMP] = NOTES
            return call(method, params, timeout)

        self.phone.call = closing
        closed = await self.get(
            "alice", "input.tap", selector=SEND, screen=name, **AFTER
        )
        self.assertEqual((closed["reason"], closed["popup"]), ("stale", "notice"))
        again = await self.get(
            "alice", "input.tap", selector=SEND, screen=closed["screen"]["name"]
        )
        self.assertEqual(again, {"outcome": "done"})

    async def test_a_screen_that_the_audit_did_not_keep_has_no_name(self):
        name = (await self.read())["name"]
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        call = self.phone.call

        def breaking(method: str, params: list[Any], timeout: float) -> Any:
            if method == "pressKeyCode":
                [path] = ledger.directory.glob("content-*")
                ledger.contents.close()
                path.unlink()
                path.mkdir()
            return call(method, params, timeout)

        self.phone.call = breaking
        self.assertEqual(
            await self.get("alice", "input.key", **BACK, screen=name, **AFTER),
            {"outcome": "done", "unread": "not_recorded"},
        )


class Pictured(Named):
    async def test_a_picture_is_a_screen_with_a_name(self):
        taken = await self.get("alice", "screen.capture")
        self.assertEqual(set(taken), {"name", "picture", "package", *SMALL})
        shown = self.ops("screen.capture")[-1]["id"]
        self.assertEqual(
            await self.get("alice", "input.tap", at=ON_PIN, screen=taken["name"]),
            {"outcome": "done"},
        )
        record = self.ops("input.tap")[-1]
        self.assertEqual(record["saw"], shown)
        self.assertNotIn("at", record["args"])
        held = self.recorded.audit.content(record["id"])
        assert isinstance(held, Held)
        on = {"at": ON_PIN, "screen": taken["name"]}
        self.assertEqual(held.content["args"], on)

    async def test_an_older_picture_takes_a_tap_until_something_changes(self):
        older = await self.get("alice", "screen.capture")
        newer = await self.get("alice", "screen.capture")
        self.phone.answers["front"] = front(windows=["another"])
        on = {"at": ON_PIN}
        moved = await self.get("alice", "input.tap", **on, screen=older["name"])
        self.assertEqual(moved["reason"], "stale")
        self.assertEqual(self.taps(), [])
        self.phone.answers["front"] = front()
        older, newer = [await self.get("alice", "screen.capture") for _ in range(2)]
        await self.get("alice", "input.tap", **on, screen=older["name"])
        late = await self.get("alice", "input.tap", **on, screen=newer["name"])
        self.assertEqual(late["reason"], "stale")
        self.assertEqual(len(self.taps()), 1)

    async def test_a_point_needs_a_screen_that_is_a_picture(self):
        name = (await self.read())["name"]
        self.assertEqual(
            await self.refused("alice", "input.tap", at=ON_PIN, screen=name),
            "no_picture",
        )


if __name__ == "__main__":
    unittest.main()
