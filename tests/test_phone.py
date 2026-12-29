import os
import shlex
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakescreen import (
    DUMP,
    EXIST,
    FIELD,
    IDLE,
    INFOS,
    NOTES,
    PACKAGE,
    TITLE,
    Screen,
    element,
    hierarchy,
)

from puppetroid import adb, phone
from puppetroid.adb import PhoneGone
from puppetroid.phone import (
    Axis,
    Done,
    Failed,
    Failure,
    Key,
    Point,
    Scrolled,
    Step,
    Unknown,
    Until,
    Waited,
    find,
    parse_screen,
    server_selector,
)
from puppetroid.reconcile import CommandFailed
from puppetroid.uiautomator import Unanswered

DELETE = Step(text="지우기")
FRAME = "android.widget.FrameLayout"
SECOND_ROW = Step(desc="둘째 줄")
ROW = Step(res_id=f"{PACKAGE}:id/row")


def texts(nodes: list[phone.Node]) -> list[str]:
    return [node.text for node in nodes]


class ParseScreen(unittest.TestCase):
    def test_nodes_come_in_document_order_under_their_parents(self):
        screen = parse_screen(NOTES)
        self.assertEqual(
            texts(screen),
            ["", "장보기", "", "우유", "지우기", "", "두부", "지우기", ""],
        )
        self.assertEqual(
            [node.parent for node in screen], [None, 0, 0, 2, 2, 0, 5, 5, 0]
        )

    def test_a_node_has_what_the_phone_reports(self):
        button = parse_screen(NOTES)[4]
        self.assertEqual(button.class_name, "android.widget.Button")
        self.assertEqual(button.package, PACKAGE)
        self.assertEqual(button.bounds, (240, 56, 320, 104))
        self.assertTrue(button.clickable and button.enabled)
        self.assertFalse(button.long_clickable or button.checked or button.selected)
        row = parse_screen(NOTES)[2]
        self.assertEqual(row.res_id, f"{PACKAGE}:id/row")
        self.assertEqual(row.desc, "첫째 줄")
        self.assertFalse(button.checkable)
        box = element("CheckBox", text="매일", checkable="true", checked="true")
        [checked] = parse_screen(hierarchy(box))
        self.assertTrue(checked.checkable and checked.checked)

    def test_an_error_names_no_text_of_a_dump_with_half_a_character(self):
        dump = hierarchy(element("TextView", text="비밀 \ud83d"))
        with self.assertRaises(CommandFailed) as raised:
            parse_screen(dump)
        self.assertNotIn("비밀", str(raised.exception))

    def test_a_dump_that_is_no_hierarchy_fails(self):
        for dump in (None, "", "<hierarchy>", hierarchy('<node bounds="[0,0]"/>')):
            with self.subTest(dump=dump), self.assertRaises(CommandFailed):
                parse_screen(dump)


class Find(unittest.TestCase):
    def setUp(self):
        self.screen = parse_screen(NOTES)

    def test_every_given_attribute_must_equal(self):
        self.assertEqual(texts(find(self.screen, (Step(text="두부"),))), ["두부"])
        both = Step(text="지우기", class_name="android.widget.Button")
        self.assertEqual(len(find(self.screen, (both,))), 2)
        neither = Step(text="지우기", class_name="android.widget.TextView")
        self.assertEqual(find(self.screen, (neither,)), [])
        self.assertEqual(find(self.screen, (Step(text="지우"),)), [])
        self.assertEqual(len(find(self.screen, (Step(package=PACKAGE),))), 9)

    def test_within_keeps_the_nodes_under_a_match(self):
        found = find(self.screen, (SECOND_ROW, DELETE))
        self.assertEqual([node.bounds for node in found], [(240, 104, 320, 152)])
        self.assertEqual(find(self.screen, (SECOND_ROW, SECOND_ROW)), [])
        self.assertEqual(
            texts(find(self.screen, (SECOND_ROW, Step()))), ["두부", "지우기"]
        )
        self.assertEqual(len(find(self.screen, (ROW, DELETE))), 2)

    def test_index_takes_one_match_in_document_order(self):
        second = find(self.screen, (Step(text="지우기", index=1),))
        self.assertEqual([node.bounds for node in second], [(240, 104, 320, 152)])
        self.assertEqual(find(self.screen, (Step(text="지우기", index=2),)), [])
        in_first_row = find(self.screen, (Step(res_id=ROW.res_id, index=0), Step()))
        self.assertEqual(texts(in_first_row), ["우유", "지우기"])


class ServerSelector(unittest.TestCase):
    def test_each_attribute_has_the_server_field_and_its_mask_bit(self):
        step = Step(
            text="우유",
            desc="첫째 줄",
            res_id="org.example.notes:id/row",
            class_name="android.widget.TextView",
            package=PACKAGE,
        )
        self.assertEqual(
            server_selector((step,)),
            {
                "mask": 0x01 | 0x40 | 0x200000 | 0x10 | 0x080000 | 0x01000000,
                "text": "우유",
                "description": "첫째 줄",
                "resourceId": "org.example.notes:id/row",
                "className": "android.widget.TextView",
                "packageName": PACKAGE,
                "instance": 0,
                "childOrSibling": [],
                "childOrSiblingSelector": [],
            },
        )

    def test_index_is_the_instance_of_its_own_step(self):
        selector = (Step(res_id="a", index=1), Step(desc="b"), Step(text="c", index=2))
        self.assertEqual(
            server_selector(selector),
            {
                "mask": 0x200000 | 0x01000000,
                "resourceId": "a",
                "instance": 1,
                "childOrSibling": ["child", "child"],
                "childOrSiblingSelector": [
                    {
                        "mask": 0x40,
                        "description": "b",
                        "childOrSibling": [],
                        "childOrSiblingSelector": [],
                    },
                    {
                        "mask": 0x01 | 0x01000000,
                        "text": "c",
                        "instance": 2,
                        "childOrSibling": [],
                        "childOrSiblingSelector": [],
                    },
                ],
            },
        )


def dumps(screen: Screen) -> int:
    return [method for method, _ in screen.calls].count(DUMP)


CLOSED = element("Button", text="예약", enabled="false", bounds="[0,0][100,40]")


class Tap(unittest.TestCase):
    def test_a_selector_is_resolved_on_the_phone_and_tapped_at_its_centre(self):
        screen = Screen(NOTES)
        self.assertEqual(phone.tap(screen.call, (SECOND_ROW, DELETE), False), Done())
        self.assertEqual(screen.calls[0], (IDLE, [phone.SETTLE_MS]))
        self.assertEqual(screen.writes(), [("click", [280, 128, 100])])
        self.assertEqual(dumps(screen), 0)

    def test_a_disabled_node_is_refused_and_named(self):
        screen = Screen(hierarchy(element("FrameLayout", CLOSED)))
        for long in (False, True):
            outcome = phone.tap(screen.call, (Step(text="예약"),), long)
            assert isinstance(outcome, Failed)
            self.assertEqual(outcome.reason, Failure.DISABLED)
            self.assertEqual(
                [(node.text, node.bounds) for node in outcome.nodes],
                [("예약", (0, 0, 100, 40))],
            )
        self.assertEqual(screen.writes(), [])

    def test_a_match_the_server_cannot_describe_is_resolved_from_the_screen(self):
        screen = Screen(NOTES)
        screen.answers[INFOS] = [None]
        self.assertEqual(phone.tap(screen.call, (SECOND_ROW, DELETE), False), Done())
        self.assertEqual(screen.writes(), [("click", [280, 128, 100])])

    def test_a_node_in_a_window_that_still_moves_is_tapped_where_it_comes_to_rest(
        self,
    ):
        moving = element("Button", text="보내기", bounds="[38,169][282,206]")
        resting = element("Button", text="보내기", bounds="[0,127][320,175]")
        screen = Screen(hierarchy(moving), hierarchy(resting))
        self.assertEqual(phone.tap(screen.call, (Step(text="보내기"),), False), Done())
        self.assertEqual(screen.writes(), [("click", [160, 151, 100])])

    def test_two_matches_without_an_index_tap_nothing(self):
        screen = Screen(NOTES)
        outcome = phone.tap(screen.call, (DELETE,), False)
        assert isinstance(outcome, Failed)
        self.assertEqual(outcome.reason, Failure.AMBIGUOUS)
        self.assertEqual(
            [(node.bounds, node.parent) for node in outcome.nodes],
            [((240, 56, 320, 104), None), ((240, 104, 320, 152), None)],
        )
        self.assertEqual(screen.writes(), [])

    def test_no_match_taps_nothing(self):
        screen = Screen(NOTES)
        outcome = phone.tap(screen.call, (Step(text="없는 것"),), False)
        self.assertEqual(outcome, Failed(Failure.NO_MATCH))
        self.assertEqual(screen.writes(), [])

    def test_an_index_picks_among_several(self):
        screen = Screen(NOTES)
        phone.tap(screen.call, (Step(text="지우기", index=0),), False)
        self.assertEqual(screen.writes(), [("click", [280, 80, 100])])

    def test_a_point_is_tapped_without_reading_the_screen(self):
        screen = Screen(NOTES)
        self.assertEqual(phone.tap(screen.call, Point(5, 7), True), Done())
        self.assertEqual(screen.calls, [("click", [5, 7, 1000])])

    def test_a_tap_that_the_phone_does_not_take_failed(self):
        screen = Screen(NOTES)
        screen.answers["click"] = False
        self.assertEqual(
            phone.tap(screen.call, Point(5, 7), False), Failed(Failure.REJECTED)
        )

    def test_an_error_answer_failed_with_its_text(self):
        screen = Screen(NOTES)
        screen.errors["click"] = "SecurityException"
        outcome = phone.tap(screen.call, Point(5, 7), False)
        assert isinstance(outcome, Failed)
        self.assertEqual(outcome.reason, Failure.ERROR)
        self.assertIn("SecurityException", outcome.detail or "")

    def test_a_tap_that_gets_no_answer_is_unknown(self):
        screen = Screen(NOTES)
        screen.unanswered = {"click"}
        self.assertEqual(phone.tap(screen.call, (SECOND_ROW, DELETE), False), Unknown())

    def test_a_read_that_gets_no_answer_is_no_unknown_tap(self):
        for method in (IDLE, INFOS):
            screen = Screen(NOTES)
            screen.unanswered = {method}
            with self.subTest(method=method), self.assertRaises(Unanswered):
                phone.tap(screen.call, (SECOND_ROW, DELETE), False)
            self.assertEqual(screen.writes(), [])


class SetText(unittest.TestCase):
    field = (Step(class_name="android.widget.EditText"),)

    def test_the_server_sets_the_text_of_the_resolved_node(self):
        screen = Screen(NOTES)
        self.assertEqual(phone.set_text(screen.call, self.field, "달걀 한 판"), Done())
        self.assertEqual(
            screen.writes(), [("setText", [server_selector(self.field), "달걀 한 판"])]
        )

    def test_an_ambiguous_selector_types_nothing(self):
        screen = Screen(NOTES)
        outcome = phone.set_text(screen.call, (ROW,), "달걀")
        assert isinstance(outcome, Failed)
        self.assertEqual(outcome.reason, Failure.AMBIGUOUS)
        self.assertEqual(len(outcome.nodes), 2)
        self.assertEqual(screen.writes(), [])

    def test_a_disabled_field_types_nothing(self):
        locked = element("EditText", enabled="false", bounds="[0,0][100,40]")
        screen = Screen(hierarchy(locked))
        outcome = phone.set_text(screen.call, self.field, "달걀")
        assert isinstance(outcome, Failed)
        self.assertEqual(outcome.reason, Failure.DISABLED)
        self.assertEqual([node.enabled for node in outcome.nodes], [False])
        self.assertEqual(screen.writes(), [])

    def test_a_node_that_left_before_the_server_looked_is_no_match(self):
        screen = Screen(NOTES)
        screen.errors["setText"] = "{'data': 'UiObjectNotFoundException'}"
        self.assertEqual(
            phone.set_text(screen.call, self.field, "달걀"), Failed(Failure.NO_MATCH)
        )

    def test_a_field_that_takes_no_text_failed(self):
        screen = Screen(NOTES)
        screen.answers["setText"] = False
        self.assertEqual(
            phone.set_text(screen.call, self.field, "달걀"), Failed(Failure.REJECTED)
        )

    def test_no_answer_is_unknown(self):
        screen = Screen(NOTES)
        screen.unanswered = {"setText"}
        self.assertEqual(phone.set_text(screen.call, self.field, "달걀"), Unknown())


class Others(unittest.TestCase):
    def test_each_key_is_pressed_by_its_code(self):
        for key, code in ((Key.BACK, 4), (Key.HOME, 3), (Key.ENTER, 66)):
            screen = Screen(NOTES)
            self.assertEqual(phone.press_key(screen.call, key), Done())
            self.assertEqual(screen.calls, [("pressKeyCode", [code])])

    def test_a_swipe_takes_one_step_for_each_five_milliseconds(self):
        for ms, steps in ((300, 60), (0, 1), (7, 1), (8, 2)):
            screen = Screen(NOTES)
            outcome = phone.swipe(screen.call, Point(160, 400), Point(160, 100), ms)
            self.assertEqual(outcome, Done())
            self.assertEqual(screen.calls, [("swipe", [160, 400, 160, 100, steps])])

    def test_a_scroll_gets_the_wait_of_the_servers_longest_search(self):
        waits: dict[str, float] = {}
        screen = Screen(NOTES)
        screen.answers["scrollTo"] = True

        def call(method: str, params: list[Any], timeout: float) -> Any:
            waits[method] = timeout
            return screen.call(method, params, timeout)

        container = (Step(class_name="android.widget.FrameLayout"),)
        target = (Step(text="두부"),)
        self.assertEqual(
            phone.scroll(call, container, target, Axis.VERTICAL), Scrolled(True)
        )
        self.assertGreater(waits.pop("scrollTo"), (30 + 30) * 1.24)
        self.assertEqual(set(waits.values()), {60})

    def test_a_swipe_that_gets_no_answer_is_unknown(self):
        screen = Screen(NOTES)
        screen.unanswered = {"swipe"}
        self.assertEqual(
            phone.swipe(screen.call, Point(1, 2), Point(3, 4), 50), Unknown()
        )


class Read(unittest.TestCase):
    def test_the_short_form_has_the_nodes_with_a_text_a_description_or_an_id(self):
        nodes = phone.read(Screen(NOTES).call, None, False)
        self.assertEqual(len(nodes), 8)
        self.assertNotIn("android.widget.FrameLayout", [n.class_name for n in nodes])

    def test_all_has_every_node(self):
        self.assertEqual(len(phone.read(Screen(NOTES).call, None, True)), 9)

    def test_within_has_the_nodes_under_each_match(self):
        nodes = phone.read(Screen(NOTES).call, (ROW,), False)
        self.assertEqual(texts(nodes), ["우유", "지우기", "두부", "지우기"])
        self.assertEqual(
            phone.read(Screen(NOTES).call, (Step(text="없는 것"),), True), []
        )

    def test_a_parent_is_the_place_of_the_nearest_node_above_it_in_the_list(self):
        def parents(within: tuple[Step, ...] | None, every: bool) -> list[int | None]:
            return [n.parent for n in phone.read(Screen(NOTES).call, within, every)]

        self.assertEqual(parents(None, True), [None, 0, 0, 2, 2, 0, 5, 5, 0])
        self.assertEqual(parents(None, False), [None, None, 1, 1, None, 4, 4, None])
        self.assertEqual(parents((ROW,), True), [None, None, None, None])
        self.assertEqual(
            parents((Step(class_name=FRAME),), True),
            [None, None, 1, 1, None, 4, 4, None],
        )


class Wait(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(phone, "POLL", 0.01))
        self.empty = hierarchy(element("FrameLayout", FIELD))
        self.title = (Step(text="장보기"),)

    def test_present_returns_the_matches_at_once(self):
        screen = Screen(NOTES)
        waited = phone.wait(screen.call, self.title, Until.PRESENT, 5)
        self.assertTrue(waited.met)
        self.assertEqual(
            [(n.text, n.bounds, n.parent) for n in waited.nodes or []],
            [("장보기", (0, 24, 320, 56), None)],
        )
        self.assertEqual(dumps(screen), 1)

    def test_present_asks_the_phone_again_until_a_node_matches(self):
        screen = Screen(
            self.empty, self.empty, hierarchy(element("FrameLayout", TITLE))
        )
        waited = phone.wait(screen.call, self.title, Until.PRESENT, 5)
        self.assertTrue(waited.met)
        self.assertEqual(texts(waited.nodes or []), ["장보기"])
        self.assertEqual(dumps(screen), 1)
        self.assertEqual(screen.calls[:3], [(EXIST, [server_selector(self.title)])] * 3)

    def test_present_asks_the_phone_once_a_poll(self):
        screen = Screen(self.empty)
        with mock.patch.object(phone, "POLL", 0.05):
            phone.wait(screen.call, self.title, Until.PRESENT, 0.2)
        self.assertLessEqual(len(screen.calls), 5)

    def test_present_gives_up_at_the_timeout_without_a_read(self):
        screen = Screen(self.empty)
        self.assertEqual(
            phone.wait(screen.call, self.title, Until.PRESENT, 0), Waited(False, [])
        )
        self.assertEqual(screen.calls, [(EXIST, [server_selector(self.title)])])
        self.assertEqual(
            phone.wait(screen.call, self.title, Until.PRESENT, 0.05),
            Waited(False, []),
        )
        self.assertEqual(dumps(screen), 0)

    def test_present_is_met_only_by_nodes_that_the_read_after_it_shows(self):
        screen = Screen(self.empty)
        screen.answers[EXIST] = True
        self.assertEqual(
            phone.wait(screen.call, self.title, Until.PRESENT, 5), Waited(False, [])
        )

    def test_absent_returns_when_no_node_matches(self):
        screen = Screen(NOTES, NOTES, self.empty)
        self.assertEqual(
            phone.wait(screen.call, self.title, Until.ABSENT, 5), Waited(True, None)
        )
        self.assertEqual(dumps(screen), 0)
        self.assertEqual(
            phone.wait(Screen(NOTES).call, self.title, Until.ABSENT, 0),
            Waited(False, None),
        )


class Drawing:
    def __init__(self, every: float, until: float):
        began = time.monotonic()
        self.changes = [began + every * n for n in range(1, round(until / every) + 1)]
        self.calls: list[tuple[str, list[Any]]] = []

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        self.calls.append((method, params))
        now = time.monotonic()
        window = params[1] / 1000
        coming = [at for at in self.changes if now < at <= now + window]
        time.sleep((coming[0] if coming else now + window) - now)
        return bool(coming)


class Rest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(phone, "QUIET_MS", 50))

    def timed(self, screen: Drawing, timeout: float) -> tuple[bool, float]:
        began = time.monotonic()
        rested = phone.rest(screen.call, timeout)
        return rested, time.monotonic() - began

    def test_a_screen_comes_to_rest_a_quiet_time_after_its_last_change(self):
        screen = Drawing(every=0.02, until=0.2)
        rested, took = self.timed(screen, 5)
        self.assertTrue(rested)
        self.assertGreaterEqual(took, 0.25)
        self.assertLess(took, 1)
        self.assertGreater(len(screen.calls), 1)
        self.assertEqual(
            screen.calls, [("waitForWindowUpdate", [None, 50])] * len(screen.calls)
        )

    def test_a_screen_at_rest_takes_one_quiet_time(self):
        screen = Drawing(every=1, until=0)
        self.assertTrue(self.timed(screen, 5)[0])
        self.assertEqual(len(screen.calls), 1)

    def test_a_screen_that_keeps_changing_is_not_at_rest_by_the_timeout(self):
        rested, took = self.timed(Drawing(every=0.02, until=10), 0.3)
        self.assertFalse(rested)
        self.assertLess(took, 0.35)

    def test_a_timeout_shorter_than_the_quiet_time_asks_the_server_nothing(self):
        screen = Drawing(every=1, until=0)
        self.assertFalse(phone.rest(screen.call, 0))
        self.assertEqual(screen.calls, [])


FAKE_ADB = """\
import os
import shlex
import sys
import time
log = os.environ["FAKE_ADB_LOG"]
args = sys.argv[3:]
if args[0] == "get-state":
    if os.path.exists(log) and "org.example.unplugs/" in open(log).read():
        sys.exit("error: device not found")
    print("device")
    sys.exit(0)
command = shlex.split(args[1])
with open(log, "a") as f:
    f.write(args[1] + "\\n")
if command[0] == "cmd":
    if command[-1] == "org.example.nothing":
        print("No activity found")
    else:
        print("priority=0 preferredOrder=0 match=0x108000 isDefault=false")
        print(command[-1] + "/.Main")
    sys.exit(0)
package = command[-1].split("/")[0]
if package == "org.example.slow":
    time.sleep(30)
if package == "org.example.unplugs":
    sys.exit("error: closed")
if package == "org.example.denied":
    sys.exit("java.lang.SecurityException: Permission Denial")
print("Starting: Intent { cmp=" + command[-1] + " }")
if package == "org.example.broken":
    print("Error: Activity class {" + command[-1] + "} does not exist.")
else:
    print("Status: ok")
    print("LaunchState: COLD")
    print("Complete")
"""


class AdbShell(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        adb = root / "adb"
        adb.write_text(f"#!{sys.executable}\n{FAKE_ADB}")
        adb.chmod(adb.stat().st_mode | stat.S_IXUSR)
        self.log = root / "log"
        environment = {
            "PATH": f"{root}{os.pathsep}{os.environ.get('PATH', '')}",
            "FAKE_ADB_LOG": str(self.log),
        }
        self.enterContext(mock.patch.dict(os.environ, environment))
        self.credentials = credentials(self, {"serial-phone": "TESTSERIAL01"})

    def commands(self) -> list[list[str]]:
        return [shlex.split(line) for line in self.log.read_text().splitlines()]


class StartApp(AdbShell):
    def test_the_launcher_activity_is_resolved_and_started_in_a_cleared_task(self):
        self.assertEqual(phone.start_app("phone", PACKAGE), Done())
        launcher = ["-c", "android.intent.category.LAUNCHER"]
        self.assertEqual(
            self.commands(),
            [
                [
                    "cmd",
                    "package",
                    "resolve-activity",
                    "--brief",
                    "--user",
                    "0",
                    *launcher,
                    PACKAGE,
                ],
                [
                    "am",
                    "start",
                    "-W",
                    "--user",
                    "0",
                    "-a",
                    "android.intent.action.MAIN",
                    *launcher,
                    "--activity-clear-task",
                    "-n",
                    f"{PACKAGE}/.Main",
                ],
            ],
        )

    def test_a_package_without_a_launcher_activity_starts_nothing(self):
        self.assertEqual(
            phone.start_app("phone", "org.example.nothing"),
            Failed(Failure.NO_LAUNCHER),
        )
        self.assertEqual(len(self.commands()), 1)

    def test_a_start_that_android_refuses_failed_with_its_text(self):
        for package, text in (
            ("org.example.broken", "does not exist"),
            ("org.example.denied", "Permission Denial"),
        ):
            with self.subTest(package=package):
                outcome = phone.start_app("phone", package)
                assert isinstance(outcome, Failed)
                self.assertEqual(outcome.reason, Failure.ERROR)
                self.assertIn(text, outcome.detail or "")

    def test_a_start_that_does_not_end_is_unknown(self):
        self.enterContext(mock.patch.object(adb, "TIMEOUT", 1.5))
        self.enterContext(mock.patch.object(adb, "GRACE", 0.1))
        self.assertEqual(phone.start_app("phone", "org.example.slow"), Unknown())

    def test_a_phone_that_leaves_during_the_start_is_unknown(self):
        self.assertEqual(phone.start_app("phone", "org.example.unplugs"), Unknown())

    def test_a_phone_that_is_gone_gets_no_command(self):
        (self.credentials / "serial-phone").unlink()
        with self.assertRaises(PhoneGone):
            phone.start_app("phone", PACKAGE)
        self.assertFalse(self.log.exists())


LINK = "puppetroid-test://open/place?id=7&name=it's $(id);`x` | y"
VIEW = [
    "-a",
    "android.intent.action.VIEW",
    "-c",
    "android.intent.category.BROWSABLE",
    "-d",
    LINK,
]


class OpenUrl(AdbShell):
    def test_a_link_is_resolved_and_viewed_as_one_argument(self):
        self.assertEqual(phone.open_url("phone", LINK, None), Done())
        resolve = ["cmd", "package", "resolve-activity", "--brief", "--user", "0"]
        start = ["am", "start", "-W", "--user", "0"]
        self.assertEqual(self.commands(), [[*resolve, *VIEW], [*start, *VIEW]])

    def test_a_link_with_a_package_opens_in_that_package(self):
        self.assertEqual(phone.open_url("phone", LINK, PACKAGE), Done())
        for command in self.commands():
            self.assertEqual(command[-2:], ["-p", PACKAGE])

    def test_a_link_that_nothing_handles_starts_nothing(self):
        self.assertEqual(
            phone.open_url("phone", LINK, "org.example.nothing"),
            Failed(Failure.NO_HANDLER),
        )
        self.assertEqual(len(self.commands()), 1)
