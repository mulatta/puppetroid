import json
import unittest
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
from puppetroid.adapter import access
from puppetroid.adapter.access import (
    Allowed,
    Grant,
    Grants,
    Macro,
    Refused,
    Role,
    Rules,
    State,
    Whole,
    decide,
)
from puppetroid.contract import OWNER
from puppetroid.phone import Failed, Failure
from puppetroid.socket import RULES

OTHER = "org.example.settings"
SEND, FIELD, LIST = (f"{PACKAGE}:id/{name}" for name in ("send", "field", "list"))
GRANT = Grant(PACKAGE, frozenset({SEND}), frozenset({FIELD}))
WATCH = Grant(PACKAGE)
CLAIM = f"notifications/{PACKAGE}"
MACROS = access.Adapter(
    "macros",
    claims=frozenset({CLAIM}),
    screen=Grants({"send": GRANT, "watch": WATCH}),
)
SHARE = {
    "shortcut": "friend-7",
    "files": [{"file": "a.png", "name": "a.png", "mime": "image/png"}],
}
SCREEN_OPS = {op for op, entry in OWNER["ops"].items() if "screen" in entry["peers"]}
CLOSED = {"screen.capture"}
APART = {"lease.open", "lease.close", "screen.done", "files.put", "files.fetched"}
AFTER = {"then": "read", "rest": 0}
IN_LIST = {"within": {"res_id": LIST, "index": 1}}
FOREIGN = {"text": "우유", "package": OTHER}
ALLOWED: dict[str, list[dict[str, Any]]] = {
    "share.send": [{"package": PACKAGE} | SHARE],
    "app.start": [{"package": PACKAGE}, {"package": PACKAGE, "url": None} | AFTER],
    "screen.read": [
        {},
        {"all": True},
        {"within": {"res_id": LIST}},
        {"within": {"res_id": "android:id/content", "package": PACKAGE}},
    ],
    "screen.wait": [
        {"selector": {"text": "우유"}, "until": "present", "timeout": 0},
        {"until": "idle", "timeout": 0},
    ],
    "screen.info": [{}],
    "screen.toast": [{}],
    "screen.scroll": [
        {"container": {"res_id": LIST}, "target": {"text": "우유"}},
        {
            "container": {"class": "android.widget.ListView", "package": PACKAGE},
            "target": {"text": "우유"},
            "direction": "vertical",
        }
        | AFTER,
    ],
    "input.tap": [
        {"selector": {"res_id": SEND}},
        {"selector": {"res_id": SEND, "text": "보내기", "index": 1} | IN_LIST},
        {"selector": {"res_id": SEND, "package": PACKAGE}, "long": False} | AFTER,
    ],
    "input.text": [
        {"selector": {"res_id": FIELD}, "text": "달걀"},
        {"selector": {"res_id": FIELD} | IN_LIST, "text": ""} | AFTER,
    ],
    "input.key": [{"key": "home"}, {"key": "back"} | AFTER],
    "input.swipe": [
        {"selector": {"res_id": LIST}, "direction": "up"} | AFTER,
        {"selector": {"text": "우유"}, "direction": "left"},
    ],
}
BY_POINTS = {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50}
REFUSED: dict[str, list[dict[str, Any]]] = {
    "share.send": [SHARE, {"package": OTHER} | SHARE, {"package": [PACKAGE]} | SHARE],
    "app.start": [
        {},
        {"package": OTHER},
        {"package": f"{PACKAGE}.beta"},
        {"package": [PACKAGE]},
        {"url": "https://example.org/a"},
        {"package": PACKAGE, "url": "puppetroid-test://open"},
        {"package": PACKAGE, "seen": 0, "saw": 0},
    ],
    "screen.read": [
        {"within": FOREIGN},
        {"within": {"text": "우유", "within": FOREIGN}},
        {"all": True, "display": 1},
    ],
    "screen.wait": [
        {"selector": FOREIGN, "until": "present", "timeout": 0},
        {
            "selector": {"text": "우유", "within": {"package": OTHER}},
            "until": "absent",
            "timeout": 0,
        },
    ],
    "screen.info": [{"display": 1}],
    "screen.capture": [{}],
    "screen.toast": [{"since": 0}],
    "screen.scroll": [
        {"container": FOREIGN, "target": {"text": "우유"}},
        {"container": {"res_id": LIST}, "target": FOREIGN},
        {
            "container": {"res_id": LIST},
            "target": {"text": "우유"},
            "seen": 0,
            "saw": 0,
        },
    ],
    "input.tap": [
        *(
            {"selector": selector}
            for selector in (
                {"text": "보내기"},
                {"text": "보내기", "within": {"res_id": SEND}},
                {"index": 0, "within": {"res_id": SEND}},
                {
                    "class": "android.widget.Button",
                    "within": {"text": "보내기", "within": {"res_id": SEND}},
                },
                {"res_id": LIST, "within": {"res_id": SEND}},
                {"res_id": f"{PACKAGE}:id/delete"},
                {"res_id": FIELD},
                {"res_id": "send"},
                {"res_id": f"{OTHER}:id/send"},
                {"res_id": "android:id/button1"},
                {"res_id": f"{PACKAGE}:id/.*"},
                {"res_id": ".*:id/send"},
                {"res_id": f"{SEND}|{LIST}"},
                {"res_id": SEND.upper()},
                {"res_id": f"{SEND} "},
                {"res_id": f"{SEND}\n"},
                {"res_id": f"{SEND}_all"},
                {"res_id": SEND, "package": OTHER},
                {"res_id": SEND, "within": {"package": OTHER}},
            )
        ),
        {"x": 1, "y": 2},
        {"selector": {"res_id": SEND}, "x": 1, "y": 2},
        {"selector": {"res_id": SEND}, "x": 0},
        {"selector": {"res_id": SEND}, "long": True},
        {"selector": {"res_id": SEND}, "long": 1},
        {"selector": {"res_id": SEND}, "seen": 0, "saw": 0},
        {"at": {"capture": "0123456789abcdef", "x": 1, "y": 2}},
    ],
    "input.text": [
        {"selector": {"res_id": SEND}, "text": "달걀"},
        {"selector": {"class": "android.widget.EditText"}, "text": "달걀"},
        {"selector": {"text": "우유", "within": {"res_id": FIELD}}, "text": "달걀"},
        {"selector": {"res_id": FIELD}, "text": "달걀", "seen": 0, "saw": 0},
    ],
    "input.key": [
        {},
        {"key": "enter"},
        {"key": "power"},
        {"key": ["back"]},
        {"key": "back", "seen": 0, "saw": 0},
    ],
    "input.swipe": [
        BY_POINTS,
        {"selector": FOREIGN, "direction": "up"},
        {"selector": {"res_id": LIST}, "direction": "up", "from": {"x": 1, "y": 2}},
        {"selector": {"res_id": LIST}, "direction": "up", "to": {"x": 1, "y": 2}},
        {"selector": {"res_id": LIST}, "direction": "up", "ms": 50},
        {"selector": {"res_id": LIST}, "direction": "up", "seen": 0, "saw": 0},
    ],
}
for op in SCREEN_OPS:
    for name, value in (("screen", "zzzzz"), ("element", 1)):
        if name in OWNER["ops"][op]["args"]:
            REFUSED[op].append(ALLOWED[op][0] | {name: value})
MALFORMED: list[tuple[str, dict[str, Any], str]] = [
    ("input.tap", {"selector": {"res_id": [SEND]}}, "res_id is not a str"),
    ("input.tap", {"selector": {"res_id": ""}}, "res_id is empty"),
    ("input.tap", {"selector": SEND}, "selector is not a selector"),
    (
        "input.tap",
        {"selector": {"res_id": SEND, "res_id_matches": ".*"}},
        "selector has no field 'res_id_matches'",
    ),
    (
        "input.tap",
        {"selector": {"res_id": SEND, "sibling": {"text": "우유"}}},
        "selector has no field 'sibling'",
    ),
    ("screen.read", {"within": {}}, "within names no field"),
    ("input.tap", {}, "selector is not a selector"),
    ("input.text", {"text": "달걀"}, "selector is not a selector"),
    ("input.swipe", {"direction": "up"}, "selector is not a selector"),
    ("screen.scroll", {"target": {"text": "우유"}}, "container is not a selector"),
    ("screen.scroll", {"container": {"res_id": LIST}}, "target is not a selector"),
]
UNGRANTED = "adapter 'macros' has no grant for {}"
NO_LEASE = Refused("this op needs lease.open first")


SENDING = Macro("send", GRANT)


def state(macro: Macro | None = SENDING) -> State:
    return State({}.get, macro)


class Decide(unittest.TestCase):
    def test_every_screen_op_of_the_contract_has_rows_and_so_has_each_argument(self):
        self.assertEqual({*APART, *CLOSED, *ALLOWED}, SCREEN_OPS)
        self.assertEqual(set(REFUSED), {*CLOSED, *ALLOWED})
        for op, refused in REFUSED.items():
            named = set[str]().union(*ALLOWED.get(op, ()), *refused)
            with self.subTest(op=op):
                self.assertLessEqual(set(OWNER["ops"][op]["args"]), named)

    def test_every_screen_op_of_the_contract_has_a_rule(self):
        self.assertEqual(access.GRANTED.keys() & CLOSED, set())
        for op in SCREEN_OPS - APART - CLOSED:
            with self.subTest(op=op):
                self.assertIn(op, access.GRANTED)
                self.assertLessEqual(
                    access.GRANTED[op].keys(), OWNER["ops"][op]["args"].keys()
                )

    def test_an_op_without_a_rule_is_refused(self):
        rules = Rules({"screen.unruled": frozenset({Role.SCREEN})}, {})
        self.assertEqual(
            decide(rules, MACROS, "screen.unruled", {}, state()),
            Refused(UNGRANTED.format("screen.unruled")),
        )

    def test_each_row_is_allowed_or_refused(self):
        for table, answer in (
            (ALLOWED, lambda op: Allowed(RULES.claims.get(op) and CLAIM)),
            (REFUSED, lambda op: Refused(UNGRANTED.format(op))),
        ):
            for op, rows in table.items():
                for args in rows:
                    with self.subTest(op=op, args=args):
                        self.assertEqual(
                            decide(RULES, MACROS, op, args, state()), answer(op)
                        )

    def test_a_grant_shares_to_its_app_only_with_the_claim_of_the_app(self):
        unclaimed = access.Adapter("macros", screen=MACROS.screen)
        self.assertEqual(
            decide(RULES, unclaimed, "share.send", ALLOWED["share.send"][0], state()),
            Refused(f"adapter 'macros' holds no claim {CLAIM}", CLAIM),
        )

    def test_a_malformed_selector_is_refused_with_what_is_wrong(self):
        for op, args, error in MALFORMED:
            with self.subTest(op=op, args=args):
                self.assertEqual(
                    decide(RULES, MACROS, op, args, state()), Refused(error)
                )

    def test_a_macro_has_only_its_own_ids(self):
        for op in ("input.tap", "input.text"):
            for args in ALLOWED[op]:
                with self.subTest(op=op, args=args):
                    self.assertEqual(
                        decide(RULES, MACROS, op, args, state(Macro("watch", WATCH))),
                        Refused(UNGRANTED.format(op)),
                    )

    def test_a_lease_names_one_grant_of_the_adapter(self):
        for args, decision in (
            ({"grant": "send"}, Allowed()),
            ({"grant": "send", "timeout": 5, "wait": 0}, Allowed()),
            ({}, Refused("adapter 'macros' has to name a grant")),
            ({"grant": None}, Refused("adapter 'macros' has to name a grant")),
            ({"grant": "fetch"}, Refused("adapter 'macros' has no grant 'fetch'")),
            ({"grant": ["send"]}, Refused("adapter 'macros' has no grant ['send']")),
            ({"grant": ""}, Refused("adapter 'macros' has no grant ''")),
        ):
            with self.subTest(args=args):
                self.assertEqual(
                    decide(RULES, MACROS, "lease.open", args, state(None)), decision
                )

    def test_the_audit_is_not_told_the_name_of_a_grant_that_there_is_not(self):
        refused = decide(RULES, MACROS, "lease.open", {"grant": "fetch"}, state(None))
        assert isinstance(refused, Refused)
        self.assertEqual(refused.kept, "adapter 'macros' has no grant of this name")

    def test_who_has_the_whole_screen_names_no_grant(self):
        driver = access.Adapter("driver", screen=Whole())
        for who in (driver, access.Cli()):
            with self.subTest(who=who):
                self.assertEqual(
                    decide(RULES, who, "lease.open", {"grant": "send"}, state(None)),
                    Refused("grant is for an adapter with grants"),
                )
                self.assertEqual(
                    decide(RULES, who, "lease.open", {"grant": None}, state(None)),
                    Allowed(),
                )

    def test_outside_a_lease_with_a_grant_every_op_is_refused(self):
        for op, rows in ALLOWED.items():
            for args in rows:
                with self.subTest(op=op, args=args):
                    self.assertEqual(
                        decide(RULES, MACROS, op, args, state(None)), NO_LEASE
                    )

    def test_a_file_goes_to_the_phone_outside_a_lease_and_done_says_nothing(self):
        for op in ("files.put", "files.fetched", "screen.done"):
            with self.subTest(op=op):
                self.assertEqual(decide(RULES, MACROS, op, {}, state(None)), Allowed())

    def test_a_grant_that_is_no_longer_the_one_of_the_config_opens_nothing(self):
        for macro in (Macro("send", WATCH), Macro("gone", GRANT)):
            changed = Refused(
                f"the grant {macro.name!r} changed after lease.open, "
                "so open a new lease"
            )
            for op, rows in ALLOWED.items():
                with self.subTest(op=op, macro=macro.name):
                    self.assertEqual(
                        decide(RULES, MACROS, op, rows[0], state(macro)), changed
                    )
            self.assertEqual(
                decide(RULES, MACROS, "lease.close", {}, state(macro)), Allowed()
            )


BUTTON = element(
    "Button",
    text="보내기",
    resource_id=SEND,
    clickable="true",
    bounds="[0,100][320,140]",
)
ENTRY = element("EditText", resource_id=FIELD, bounds="[0,200][320,240]")
ROWS = element(
    "ListView",
    element("TextView", text="우유", bounds="[0,300][320,340]"),
    resource_id=LIST,
    bounds="[0,300][320,500]",
)
APP_SHOWN = hierarchy(element("FrameLayout", BUTTON, ENTRY, ROWS))


def foreign(kind: str, *children: str, **attributes: str) -> str:
    return element(kind, *children, package=OTHER, **attributes)


SECRET = "비밀 설정"
SETTINGS = hierarchy(
    foreign(
        "FrameLayout",
        foreign("Button", text=SECRET, resource_id=SEND, bounds="[0,0][320,40]"),
        foreign("ListView", foreign("TextView", text="우유"), resource_id=LIST),
        foreign("EditText", text=SECRET, resource_id=FIELD),
    )
)
WIDGET = hierarchy(
    foreign(
        "FrameLayout",
        foreign("Button", text=SECRET, resource_id=SEND, bounds="[0,0][320,40]"),
        element(
            "LinearLayout",
            foreign("LinearLayout", BUTTON, text=SECRET),
            text="위젯",
        ),
    )
)
WRITTEN = {
    "click": True,
    "setText": True,
    "pressKeyCode": True,
    "swipe": True,
    "scrollTo": True,
}
OUTSIDE = {"outcome": "failed", "reason": "outside_grant"}


def declared(**grants: Any) -> str:
    adapters: dict[str, Any] = {
        "test": {"device": "phone", "user": "test", "requires": {"screen": True}},
        "macros": {"device": "phone", "user": "macros", "grants": grants},
    }
    return json.dumps(
        {"version": 1, "devices": {"phone": {}}, "adapters": adapters},
    )


SEND_GRANT = {"app": PACKAGE, "tap": ["send"], "text": ["field"]}


class Granted(OnePhone):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["macros"] = self.users.stranger
        self.config.write_text(declared(send=SEND_GRANT, watch={"app": PACKAGE}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers = WRITTEN | {"waitForWindowUpdate": False}
        self.show(APP_SHOWN, PACKAGE)

    def show(self, screen: str, front: str) -> None:
        self.phone.answers |= {
            DUMP: screen,
            "deviceInfo": INFO | {"currentPackageName": front},
            "getLastToast": TOAST,
        }

    async def macro(self, grant: str = "send") -> Adapter:
        self.users.connect_as("macros")
        adapter = await Adapter.connect(self.socket, "macros")
        self.addAsyncCleanup(adapter.close)
        await adapter.call("lease.open", grant=grant)
        return adapter

    def asked(self, *methods: str) -> list[list[Any]]:
        return [params for method, params in self.phone.calls if method in methods]

    def written(self) -> list[str]:
        writes = (*WRITTEN, "am start")
        return [method for method, _ in self.phone.calls if method in writes]


class Lease(Granted):
    async def test_the_lease_answers_the_app_and_its_record_names_the_grant(self):
        self.users.connect_as("macros")
        adapter = await Adapter.connect(self.socket, "macros")
        self.addAsyncCleanup(adapter.close)
        self.assertEqual(
            await adapter.call("lease.open", grant="send", timeout=5),
            {"timeout": 5, "app": PACKAGE},
        )
        [opened] = self.recorded.records("lease")
        self.assertEqual((opened["event"], opened["grant"]), ("opened", "send"))
        [record] = [r for r in self.recorded.records("op") if r["op"] == "lease.open"]
        self.assertEqual(record["args"]["grant"], "send")

    async def test_a_lease_of_the_whole_screen_answers_and_records_no_grant(self):
        adapter = await self.leased()
        await adapter.call("input.tap", x=1, y=2)
        [opened] = self.recorded.records("lease")
        self.assertNotIn("grant", opened)
        self.assertEqual(self.written(), ["click"])

    async def test_a_reload_that_changes_the_grant_stops_the_lease_and_it_closes(self):
        adapter = await self.macro()
        self.config.write_text(declared(send=SEND_GRANT | {"tap": ["delete"]}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        for selector in ({"res_id": SEND}, {"res_id": f"{PACKAGE}:id/delete"}):
            error = await self.error(adapter, "input.tap", selector=selector)
            self.assertIn("changed after lease.open", error)
        self.assertEqual(self.phone.calls, [])
        await adapter.call("lease.close")
        await adapter.call("lease.open", grant="send", wait=5)

    async def test_the_whole_screen_after_a_reload_is_not_for_an_open_lease(self):
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        whole = json.loads(declared())
        whole["adapters"]["macros"]["requires"] = {"screen": True}
        self.config.write_text(json.dumps(whole))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.assertEqual((await adapter.call("screen.read"))["nodes"], [])

        await adapter.call("lease.close")
        read = await adapter.call("screen.read")
        self.assertIn(SECRET, [node["text"] for node in read["nodes"]])

    async def test_a_lease_that_timed_out_says_so(self):
        adapter = await self.macro()
        self.owner.end_lease(self.owner.turns["phone"].leases()[0], "timed out")
        self.assertEqual(await self.error(adapter, "screen.read"), "timed out")


class Requests(Granted):
    async def test_a_refused_op_reaches_no_phone_and_leaves_one_record(self):
        adapter = await self.macro()
        for op, rows in REFUSED.items():
            for args in rows:
                with self.subTest(op=op, args=args):
                    before = len(self.recorded.records("op"))
                    error = await self.error(adapter, op, **args)
                    self.assertEqual(error, UNGRANTED.format(op))
                    [record] = self.recorded.records("op")[before:]
                    self.assertEqual(
                        (record["op"], record["result"]), (op, f"error: {error}")
                    )
        self.assertEqual(self.phone.log, [])

    async def test_an_allowed_op_runs_in_the_app_in_front(self):
        adapter = await self.macro()
        for op in ALLOWED.keys() - {"share.send"}:
            for args in ALLOWED[op]:
                if "index" in str(args):
                    continue
                with self.subTest(op=op, args=args):
                    result = await adapter.call(op, **args)
                    self.assertEqual(result.get("outcome", "done"), "done", result)

    async def test_a_tap_and_a_text_ask_for_the_node_in_the_app_only(self):
        adapter = await self.macro()
        inside = {"res_id": SEND, "within": {"text": "위젯"}}
        self.show(WIDGET, OTHER)
        self.assertEqual(
            await adapter.call("input.tap", selector=inside), {"outcome": "done"}
        )
        [[asked]] = self.asked(INFOS)
        steps = [asked, *asked["childOrSiblingSelector"]]
        self.assertEqual([step["packageName"] for step in steps], [PACKAGE] * 2)
        self.assertTrue(all(step["mask"] & 0x080000 for step in steps))
        self.assertEqual(self.asked("click"), [[160, 120, 100]])

    async def test_a_node_of_another_app_with_the_same_id_is_no_match(self):
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        for op, args in (
            ("input.tap", {"selector": {"res_id": SEND}}),
            ("input.text", {"selector": {"res_id": FIELD}, "text": "달걀"}),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    await adapter.call(op, **args),
                    {"outcome": "failed", "reason": "no_match"},
                )
        self.assertEqual(self.written(), [])


class Front(Granted):
    ACTS = (
        ("input.key", {"key": "back"}),
        ("input.swipe", {"selector": {"res_id": LIST}, "direction": "up"}),
        ("screen.scroll", {"container": {"res_id": LIST}, "target": {"text": "우유"}}),
        ("screen.info", {}),
        ("screen.toast", {}),
    )

    async def test_what_needs_the_app_in_front_does_not_run_behind_another(self):
        adapter = await self.macro()
        for screen in (SETTINGS, WIDGET, APP_SHOWN):
            self.show(screen, OTHER)
            for op, args in self.ACTS:
                with self.subTest(op=op):
                    result = await adapter.call(op, **args)
                    self.assertIsInstance(result.pop("version"), int)
                    self.assertEqual(result, OUTSIDE)
                    self.assertEqual(
                        self.recorded.records("op")[-1]["result"],
                        "failed: outside_grant",
                    )
        self.assertEqual(self.written(), [])
        self.assertEqual(self.asked("getLastToast"), [])
        self.assertEqual(self.phone.log.count("start"), 1)

    async def test_it_runs_with_the_app_in_front(self):
        adapter = await self.macro()
        for op, args in self.ACTS:
            with self.subTest(op=op):
                result = await adapter.call(op, **args)
                self.assertEqual(result.get("outcome", "done"), "done", result)
        self.assertEqual(self.written(), ["pressKeyCode", "swipe", "scrollTo"])

    async def test_the_app_is_looked_for_right_before_each_act(self):
        adapter = await self.macro()
        for op, args in self.ACTS[:3]:
            self.phone.calls.clear()
            await adapter.call(op, **args)
            with self.subTest(op=op):
                methods = [method for method, _ in self.phone.calls]
                self.assertEqual(methods[-2], "deviceInfo", methods)
                self.assertIn(methods[-1], WRITTEN)

    async def test_home_is_allowed_behind_any_app(self):
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        self.assertEqual(
            await adapter.call("input.key", key="home"), {"outcome": "done"}
        )
        self.assertEqual(self.written(), ["pressKeyCode"])

    async def test_an_unanswered_look_at_the_front_is_an_error_and_no_write(self):
        adapter = await self.macro()
        self.phone.fails = {"deviceInfo"}
        self.assertIn("timed out", await self.error(adapter, "input.key", key="back"))
        self.assertEqual(self.written(), [])


class Shown(Granted):
    async def texts(self, adapter: Adapter, op: str, **args: Any) -> list[str]:
        result = await adapter.call(op, **args)
        screen = result.get("screen", result)
        self.assertIn(screen.get("package", PACKAGE), ("", PACKAGE))
        return [node["text"] for node in screen["nodes"]]

    async def test_a_read_shows_no_node_of_another_app(self):
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        for args in ({}, {"all": True}, {"within": {"res_id": LIST}}):
            with self.subTest(args=args):
                self.assertEqual(await self.texts(adapter, "screen.read", **args), [])
        waited = await adapter.call(
            "screen.wait", selector={"text": SECRET}, until="present", timeout=0
        )
        self.assertEqual((waited["met"], waited["nodes"]), (False, []))
        waited = await adapter.call(
            "screen.wait", selector={"text": SECRET}, until="absent", timeout=0
        )
        self.assertTrue(waited["met"])

    async def test_a_screen_with_two_apps_shows_the_nodes_of_one(self):
        adapter = await self.macro()
        self.show(WIDGET, OTHER)
        read = await adapter.call("screen.read", all=True)
        self.assertEqual(
            [(node["text"], node["parent"]) for node in read["nodes"]],
            [("위젯", None), ("보내기", 0)],
        )
        self.assertEqual(read["package"], PACKAGE)
        for selector in (
            {"res_id": SEND, "within": {"text": SECRET}},
            {"res_id": SEND, "index": 1},
        ):
            with self.subTest(selector=selector):
                waited = await adapter.call(
                    "screen.wait", selector=selector, until="present", timeout=0
                )
                self.assertFalse(waited["met"])

    async def test_the_screen_after_a_write_shows_no_node_of_another_app(self):
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        for op, args in (
            ("app.start", {"package": PACKAGE}),
            ("input.key", {"key": "home"}),
            ("input.key", {"key": "back"}),
            ("input.tap", {"selector": {"res_id": SEND}}),
            ("input.text", {"selector": {"res_id": FIELD}, "text": "달걀"}),
            *Front.ACTS[1:3],
        ):
            with self.subTest(op=op):
                self.assertEqual(await self.texts(adapter, op, **args, **AFTER), [])

    async def test_the_candidates_of_a_refused_tap_are_of_the_app(self):
        adapter = await self.macro()
        twice = element("FrameLayout", BUTTON, BUTTON)
        secret = foreign("Button", text=SECRET, resource_id=SEND)
        self.show(hierarchy(foreign("FrameLayout", secret, twice)), OTHER)
        self.assertEqual(
            await self.texts(adapter, "input.tap", selector={"res_id": SEND}),
            ["보내기", "보내기"],
        )
        off = BUTTON.replace('enabled="true"', 'enabled="false"')
        self.show(hierarchy(foreign("FrameLayout", secret, off)), OTHER)
        self.assertEqual(
            await self.texts(adapter, "input.tap", selector={"res_id": SEND}),
            ["보내기"],
        )
        self.assertEqual(self.written(), [])

    async def test_a_popup_that_the_owner_closed_is_not_told(self):
        config = json.loads(declared(send=SEND_GRANT))
        rule = {"when": {"text": "우유"}, "tap": {"text": SECRET, "index": 0}}
        config["devices"]["phone"]["popups"] = {OTHER: {"notice": rule}}
        self.config.write_text(json.dumps(config))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        adapter = await self.macro()
        self.show(SETTINGS, OTHER)
        with mock.patch.object(phone, "CLOSE_TIMEOUT", 0):
            self.assertEqual(
                await adapter.call("input.tap", selector={"res_id": SEND}),
                {"outcome": "failed", "reason": "no_match"},
            )
        self.assertEqual(self.written(), ["click"])
        [popup] = self.recorded.records("popup")
        self.assertEqual((popup["popup"], popup["result"]), ("notice", "done"))

    async def test_what_the_phone_says_of_an_error_stays_with_the_owner(self):
        adapter = await self.macro()
        self.phone.launches = Failed(Failure.ERROR, detail=f"Activity: {OTHER}")
        self.assertEqual(
            await adapter.call("app.start", package=PACKAGE),
            {"outcome": "failed", "reason": "error"},
        )
        self.phone.errors = {INFOS: SECRET, EXIST: SECRET, DUMP: SECRET, IDLE: SECRET}
        for op, args in (
            ("input.tap", {"selector": {"res_id": SEND}}),
            ("input.text", {"selector": {"res_id": FIELD}, "text": "달걀"}),
            ("screen.read", {}),
            (
                "screen.wait",
                {"selector": {"text": "우"}, "until": "absent", "timeout": 0},
            ),
        ):
            with self.subTest(op=op):
                self.assertNotIn(SECRET, await self.error(adapter, op, **args))
        self.phone.errors = {"setText": SECRET, "deviceInfo": SECRET}
        self.assertEqual(
            await adapter.call(
                "input.text", selector={"res_id": FIELD}, text="달걀", **AFTER
            )
            | {"screen": None},
            {"outcome": "failed", "reason": "error", "screen": None},
        )
        self.assertNotIn(SECRET, await self.error(adapter, "screen.info"))

    async def test_a_node_that_goes_before_the_text_is_no_match(self):
        adapter = await self.macro()
        self.phone.errors = {"setText": f"UiObjectNotFoundException: {SECRET}"}
        self.assertEqual(
            await adapter.call("input.text", selector={"res_id": FIELD}, text="달걀"),
            {"outcome": "failed", "reason": "no_match"},
        )


if __name__ == "__main__":
    unittest.main()
