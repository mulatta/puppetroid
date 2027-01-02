import unittest
from collections.abc import Callable
from typing import Any

from puppetroid.adapter.screen import Device, Failed, Unsupported

ROW = {"text": "우유"}
NODE = {"class": "android.widget.TextView", "text": "우유", "bounds": [0, 56, 240, 104]}
OTHER = NODE | {"text": "두부"}
FUNCTIONS: list[tuple[str, Callable[[Device], Any], tuple[str, dict[str, Any]]]] = [
    (
        "app_start",
        lambda d: d.app_start("org.example.notes"),
        ("app.start", {"package": "org.example.notes"}),
    ),
    (
        "app_start with a url",
        lambda d: d.app_start(url="https://example.org/a"),
        ("app.start", {"url": "https://example.org/a"}),
    ),
    (
        "app_start with a url in a package",
        lambda d: d.app_start("org.example.notes", url="https://example.org/a"),
        ("app.start", {"package": "org.example.notes", "url": "https://example.org/a"}),
    ),
    ("press", lambda d: d.press("back"), ("input.key", {"key": "back"})),
    ("click", lambda d: d.click(10, 20), ("input.tap", {"x": 10, "y": 20})),
    (
        "long_click",
        lambda d: d.long_click(10, 20),
        ("input.tap", {"x": 10, "y": 20, "long": True}),
    ),
    (
        "swipe",
        lambda d: d.swipe(1, 2, 3, 4, duration=0.5),
        ("input.swipe", {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 500}),
    ),
    ("nodes", lambda d: d.nodes(), ("screen.read", {"all": False})),
    ("all nodes", lambda d: d.nodes(all=True), ("screen.read", {"all": True})),
    (
        "element click",
        lambda d: d(text="우유").click(),
        ("input.tap", {"selector": ROW}),
    ),
    (
        "element long_click",
        lambda d: d(text="우유").long_click(),
        ("input.tap", {"selector": ROW, "long": True}),
    ),
    (
        "set_text",
        lambda d: d(text="우유").set_text("달걀"),
        ("input.text", {"selector": ROW, "text": "달걀"}),
    ),
    (
        "wait",
        lambda d: d(text="우유").wait(timeout=3),
        ("screen.wait", {"selector": ROW, "until": "present", "timeout": 3}),
    ),
    (
        "wait for it to go",
        lambda d: d(text="우유").wait(exists=False, timeout=3),
        ("screen.wait", {"selector": ROW, "until": "absent", "timeout": 3}),
    ),
    (
        "wait_gone",
        lambda d: d(text="우유").wait_gone(timeout=0.2),
        ("screen.wait", {"selector": ROW, "until": "absent", "timeout": 1}),
    ),
    (
        "exists",
        lambda d: bool(d(text="우유").exists),
        ("screen.wait", {"selector": ROW, "until": "present", "timeout": 0}),
    ),
    (
        "exists within a time",
        lambda d: d(text="우유").exists(timeout=2),
        ("screen.wait", {"selector": ROW, "until": "present", "timeout": 2}),
    ),
    (
        "get_text",
        lambda d: d(text="우유").get_text(),
        ("screen.wait", {"selector": ROW, "until": "present", "timeout": 0}),
    ),
    (
        "count",
        lambda d: d(text="우유").count,
        ("screen.wait", {"selector": ROW, "until": "present", "timeout": 0}),
    ),
    (
        "wait_idle",
        lambda d: d.wait_idle(timeout=2.5),
        ("screen.wait", {"until": "idle", "timeout": 3}),
    ),
    (
        "wait_idle for the default time",
        lambda d: d.wait_idle(),
        ("screen.wait", {"until": "idle", "timeout": 10}),
    ),
    (
        "element nodes",
        lambda d: d(text="우유").nodes(all=True),
        ("screen.read", {"within": ROW, "all": True}),
    ),
]


class Owner:
    def __init__(self, **answers: dict[str, Any]):
        self.answers = answers
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, op: str, **args: Any) -> dict[str, Any]:
        self.sent.append((op, args))
        if op in self.answers:
            return self.answers[op]
        if op == "screen.read":
            return {"nodes": [NODE, OTHER]}
        if op == "screen.wait":
            return {"met": True, "nodes": [NODE, OTHER]}
        return {"outcome": "done"}


class Functions(unittest.TestCase):
    def test_each_function_sends_one_op(self):
        for name, function, op in FUNCTIONS:
            with self.subTest(function=name):
                owner = Owner()
                function(Device(owner))
                self.assertEqual(owner.sent, [op])

    def test_a_swipe_without_a_duration_takes_the_55_steps_of_uiautomator2(self):
        owner = Owner()
        Device(owner).swipe(1, 2, 3, 4)
        self.assertEqual(owner.sent[0][1]["ms"], 275)

    def test_a_read_returns_the_nodes(self):
        d = Device(Owner())
        self.assertEqual(d.nodes(), [NODE, OTHER])
        self.assertEqual(d(resourceId="list").nodes(), [NODE, OTHER])

    def test_a_wait_says_whether_its_condition_was_met(self):
        for met in (True, False):
            with self.subTest(met=met):
                d = Device(Owner(**{"screen.wait": {"met": met, "nodes": []}}))
                self.assertIs(d(text="우유").wait(timeout=1), met)
                self.assertIs(d(text="우유").wait_gone(timeout=1), met)
                self.assertIs(d(text="우유").exists(timeout=1), met)
                self.assertIs(bool(d(text="우유").exists), met)
                self.assertEqual(repr(d(text="우유").exists), str(met))

    def test_wait_idle_says_whether_the_screen_came_to_rest(self):
        for met in (True, False):
            with self.subTest(met=met):
                d = Device(Owner(**{"screen.wait": {"met": met, "version": 4}}))
                self.assertIs(d.wait_idle(timeout=1), met)

    def test_the_matches_give_their_number_and_the_text_of_the_first(self):
        d = Device(Owner())
        self.assertEqual(d(className="android.widget.TextView").count, 2)
        self.assertEqual(d(className="android.widget.TextView").get_text(), "우유")

    def test_the_text_of_no_match_fails(self):
        d = Device(Owner(**{"screen.wait": {"met": False, "nodes": []}}))
        with self.assertRaises(Failed) as failed:
            d(text="없는 줄").get_text()
        self.assertEqual(failed.exception.reason, "no_match")


class Outcomes(unittest.TestCase):
    def test_a_write_that_is_done_returns_nothing(self):
        self.assertIsNone(Device(Owner())(text="우유").click())

    def test_a_write_that_failed_raises_with_its_reason(self):
        answer = {"outcome": "failed", "reason": "ambiguous", "nodes": [NODE, OTHER]}
        d = Device(Owner(**{"input.tap": answer}))
        with self.assertRaises(Failed) as failed:
            d(className="android.widget.TextView").click()
        self.assertEqual(
            (failed.exception.op, failed.exception.reason, failed.exception.result),
            ("input.tap", "ambiguous", answer),
        )

    def test_a_write_whose_outcome_is_unknown_raises(self):
        d = Device(Owner(**{"app.start": {"outcome": "unknown"}}))
        with self.assertRaises(Failed) as failed:
            d.app_start("org.example.notes")
        self.assertEqual(failed.exception.reason, "unknown")


class Selectors(unittest.TestCase):
    def sent(self, act: Callable[[Device], Any]) -> dict[str, Any]:
        owner = Owner()
        act(Device(owner))
        [(_, args)] = owner.sent
        return args["selector"]

    def test_the_keys_of_uiautomator2_become_the_owners(self):
        self.assertEqual(
            self.sent(
                lambda d: d(
                    text="우유",
                    description="첫째 줄",
                    resourceId="org.example.notes:id/row",
                    className="android.widget.TextView",
                    packageName="org.example.notes",
                    instance=1,
                ).click()
            ),
            {
                "text": "우유",
                "desc": "첫째 줄",
                "res_id": "org.example.notes:id/row",
                "class": "android.widget.TextView",
                "package": "org.example.notes",
                "index": 1,
            },
        )

    def test_a_child_is_looked_for_within_its_parent(self):
        self.assertEqual(
            self.sent(
                lambda d: (
                    d(className="android.widget.ListView", instance=0)
                    .child(description="첫째 줄")
                    .child(text="지우기")
                    .click()
                )
            ),
            {
                "text": "지우기",
                "within": {
                    "desc": "첫째 줄",
                    "within": {"class": "android.widget.ListView", "index": 0},
                },
            },
        )

    def test_a_key_the_ops_do_not_match_by_is_refused_by_name(self):
        for keys in (
            {"textContains": "우"},
            {"text": "우유", "clickable": True},
            {"index": 0},
            {"desc": "첫째 줄"},
        ):
            with self.subTest(keys=keys):
                owner = Owner()
                d = Device(owner)
                with self.assertRaises(Unsupported) as refused:
                    d(**keys).click()
                self.assertIn(min(keys.keys() - {"text"}), str(refused.exception))
                with self.assertRaises(Unsupported):
                    d(text="우유").child(**keys)
                self.assertEqual(owner.sent, [])


if __name__ == "__main__":
    unittest.main()
