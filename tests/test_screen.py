import unittest
import warnings
from typing import Any

from fakescreen import element, hierarchy
from test_script import FUNCTIONS, NODE, OTHER, Owner

from puppetroid.adapter.screen import Device, Failed
from puppetroid.phone import parse_screen
from puppetroid.reconcile import CommandFailed

APP = "org.example.notes"
WINDOW = {"width": 320, "height": 640, "rotation": 1, "package": APP}


class Hierarchy(unittest.TestCase):
    def test_each_boolean_must_be_true_or_false(self):
        for name in (
            "clickable",
            "long-clickable",
            "enabled",
            "checkable",
            "checked",
            "selected",
        ):
            with self.subTest(name=name), self.assertRaises(CommandFailed):
                parse_screen(hierarchy(element("CheckBox", **{name: "unknown"})))

    def test_a_missing_check_state_is_not_unchecked(self):
        box = element("CheckBox", checkable="true").replace(' checked="false"', "")
        with self.assertRaises(CommandFailed):
            parse_screen(hierarchy(box))


class Later:
    def __init__(self, **answers: dict[str, Any]):
        self.owner = Owner(**answers)
        self.sent = self.owner.sent

    async def __call__(self, op: str, **args: Any) -> Any:
        return self.owner(op, **args)


class Functions(unittest.IsolatedAsyncioTestCase):
    async def test_each_function_of_a_run_sends_the_same_op_when_awaited(self):
        for name, function, op in FUNCTIONS:
            if name == "exists":
                continue
            with self.subTest(function=name):
                owner = Later()
                await function(Device(owner))
                self.assertEqual(owner.sent, [op])

    async def test_they_return_what_they_return_in_a_run(self):
        row = {"text": "우유"}
        d = Device(Later(**{"screen.info": WINDOW, "screen.toast": {"text": "저장"}}))
        self.assertIsNone(await d(**row).click())
        self.assertEqual(await d.nodes(), [NODE, OTHER])
        self.assertEqual(await d(**row).nodes(), [NODE, OTHER])
        self.assertEqual(await d(**row).count, 2)
        self.assertEqual(await d(**row).get_text(), "우유")
        self.assertIs(await d(**row).wait(timeout=1), True)
        self.assertEqual(await d.last_toast, "저장")
        self.assertEqual((await d.info)["currentPackageName"], APP)
        self.assertEqual(await d.window_size(), (320, 640))
        self.assertEqual(await d.app_current(), {"package": APP})

    async def test_exists_is_awaited_and_is_no_condition_by_itself(self):
        for met in (True, False):
            with self.subTest(met=met):
                d = Device(Later(**{"screen.wait": {"met": met, "nodes": []}}))
                self.assertIs(await d(text="우유").exists, met)
                self.assertIs(await d(text="우유").exists(timeout=1), met)
        with warnings.catch_warnings(action="ignore"), self.assertRaises(TypeError):
            bool(d(text="우유").exists)

    async def test_a_scroll_says_whether_its_target_is_in_view(self):
        owner = Later(**{"screen.scroll": {"outcome": "done", "found": False}})
        d = Device(owner)
        self.assertIs(await d(resourceId="a").scroll.horiz.to(text="끝"), False)
        self.assertEqual(owner.sent[0][1]["direction"], "horizontal")

    async def test_what_did_not_run_raises_with_its_reason(self):
        outside = {"outcome": "failed", "reason": "outside_grant"}
        ops = ("input.key", "screen.info", "screen.toast")
        d = Device(Later(**dict.fromkeys(ops, outside)))
        for op, function in (
            ("input.key", lambda: d.press("back")),
            ("screen.info", lambda: d.info),
            ("screen.info", lambda: d.window_size()),
            ("screen.toast", lambda: d.last_toast),
        ):
            with self.subTest(op=op), self.assertRaises(Failed) as failed:
                await function()
            self.assertEqual(
                (failed.exception.op, failed.exception.reason), (op, "outside_grant")
            )


class Names(unittest.TestCase):
    def sent(self, act: Any) -> dict[str, Any]:
        owner = Owner(**{"screen.scroll": {"outcome": "done", "found": True}})
        act(Device(owner, APP))
        [(_, args)] = owner.sent
        return args

    def test_the_app_stands_in_front_of_each_short_id(self):
        self.assertEqual(
            self.sent(
                lambda d: (
                    d(resourceId="list").child(resourceId="row", instance=1).click()
                )
            ),
            {
                "selector": {
                    "res_id": f"{APP}:id/row",
                    "index": 1,
                    "within": {"res_id": f"{APP}:id/list"},
                }
            },
        )
        self.assertEqual(
            self.sent(lambda d: d(resourceId="list").scroll.vert.to(resourceId="end")),
            {
                "container": {"res_id": f"{APP}:id/list"},
                "target": {"res_id": f"{APP}:id/end"},
                "direction": "vertical",
            },
        )

    def test_an_id_with_its_package_stays_as_it_is(self):
        self.assertEqual(
            self.sent(lambda d: d(resourceId="android:id/content").nodes()),
            {"within": {"res_id": "android:id/content"}, "all": False},
        )


if __name__ == "__main__":
    unittest.main()
