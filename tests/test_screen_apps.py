import unittest
from typing import Any

from fakescreen import INFO, PACKAGE, Screen, element, hierarchy

from puppetroid import phone
from puppetroid.adapter import access
from puppetroid.adapter.access import (
    Allowed,
    Apps,
    Refused,
    Role,
    Rules,
    State,
    Whole,
    decide,
)
from puppetroid.adapter.request import Until
from puppetroid.contract import OWNER
from puppetroid.phone import (
    Confined,
    Done,
    Failed,
    Failure,
    Key,
    OutsideGrant,
    Step,
    Waited,
)
from puppetroid.socket import RULES

SHOP = "org.example.shop"
OTHER = "org.example.settings"
CLAIM = f"notifications/{PACKAGE}"
LISTED = access.Adapter(
    "agent",
    claims=frozenset({CLAIM}),
    screen=Apps(frozenset({PACKAGE, SHOP}), frozenset({PACKAGE})),
)
SCREEN_OPS = {op for op, entry in OWNER["ops"].items() if "screen" in entry["peers"]}
CLOSED = {"screen.toast"}
AFTER = {"then": "read", "rest": 0, "seen": 7, "saw": 7}
ROW = {"text": "우유"}
LIST = {"class": "android.widget.ListView"}
OURS = ROW | {"package": SHOP}
FOREIGN = ROW | {"package": OTHER}
UNDER_FOREIGN = ROW | {"within": {"package": OTHER}}
SHARE = {
    "shortcut": "friend-7",
    "files": [{"file": "a.png", "name": "a.png", "mime": "image/png"}],
}
AT = {"capture": "0123456789abcdef", "x": 1, "y": 2}
LINK = {"url": "https://example.org/a"}
BY_POINTS = {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50}
ALLOWED: dict[str, list[dict[str, Any]]] = {
    "lease.open": [
        {},
        {"timeout": 5, "wait": 0, "unless_in_use": True},
        {"grant": None},
    ],
    "lease.close": [{}],
    "screen.done": [{}],
    "files.put": [{"file": "a.png", "data": "", "last": True}],
    "files.fetched": [{"file": "a.png", "timeout": 0}],
    "share.send": [{"package": PACKAGE} | SHARE],
    "app.start": [
        {"package": PACKAGE},
        {"package": SHOP} | AFTER,
        {"package": SHOP} | LINK,
    ],
    "screen.read": [{}, {"all": True}, {"within": ROW}, {"within": OURS}],
    "screen.wait": [
        {"selector": ROW, "until": "present", "timeout": 0},
        {"selector": OURS, "until": "absent", "timeout": 0},
        {"until": "idle", "timeout": 0},
    ],
    "screen.info": [{}],
    "screen.capture": [{}],
    "screen.scroll": [
        {"container": LIST, "target": ROW},
        {"container": LIST, "target": OURS, "direction": "vertical"} | AFTER,
    ],
    "input.tap": [
        {"selector": ROW},
        {"selector": OURS, "long": True} | AFTER,
        {"at": AT} | AFTER,
    ],
    "input.text": [{"selector": ROW, "text": "달걀"} | AFTER],
    "input.key": [{"key": "home"} | AFTER, {"key": "back"}, {"key": "enter"}],
    "input.swipe": [{"selector": ROW, "direction": "up"} | AFTER],
}
REFUSED: dict[str, list[dict[str, Any]]] = {
    "lease.open": [{"device": "phone"}, {"script": "d.press('home')"}],
    "lease.close": [{"why": "done"}],
    "screen.done": [{"why": "done"}],
    "files.put": [{"file": "a.png", "data": "", "path": "/sdcard/a.png"}],
    "files.fetched": [{"file": "a.png", "timeout": 0, "path": "/sdcard/a.png"}],
    "share.send": [SHARE, {"package": OTHER} | SHARE],
    "app.start": [
        {},
        LINK,
        {"package": OTHER},
        {"package": OTHER} | LINK,
        {"package": f"{PACKAGE}.beta"},
        {"package": PACKAGE.upper()},
        {"package": [PACKAGE]},
        {"package": PACKAGE, "activity": ".Settings"},
    ],
    "screen.read": [
        {"within": FOREIGN},
        {"within": UNDER_FOREIGN},
        {"all": True, "display": 1},
    ],
    "screen.wait": [
        {"selector": selector, "until": "absent", "timeout": 0}
        for selector in (FOREIGN, UNDER_FOREIGN)
    ],
    "screen.info": [{"display": 1}],
    "screen.capture": [{"display": 1}],
    "screen.toast": [{}],
    "screen.scroll": [
        {"container": FOREIGN, "target": ROW},
        {"container": LIST, "target": FOREIGN},
    ],
    "input.tap": [
        {"x": 1, "y": 2},
        {"selector": ROW, "x": 1, "y": 2},
        {"at": AT, "x": 1, "y": 2},
        {"selector": FOREIGN},
        {"selector": UNDER_FOREIGN},
    ],
    "input.text": [{"selector": FOREIGN, "text": "달걀"}],
    "input.key": [{}, {"key": "power"}, {"key": ["back"]}],
    "input.swipe": [
        BY_POINTS,
        {"selector": FOREIGN, "direction": "up"},
        {"selector": ROW, "direction": "up"} | BY_POINTS,
    ],
}
for op in SCREEN_OPS:
    for name, value in (("screen", "zzzzz"), ("element", 1)):
        if name in OWNER["ops"][op]["args"]:
            REFUSED[op].append(ALLOWED[op][0] | {name: value})


def beyond(op: str) -> Refused:
    return Refused(
        f"adapter 'agent' may use only {PACKAGE}, {SHOP}, and this {op} asks for more"
    )


class Gate(unittest.TestCase):
    def decide(self, op: str, args: dict[str, Any]) -> Allowed | Refused:
        return decide(RULES, LISTED, op, args, State({}.get))

    def test_every_screen_op_and_argument_of_the_contract_is_ruled_or_closed(self):
        self.assertEqual(set(ALLOWED) | CLOSED, SCREEN_OPS)
        self.assertEqual(set(REFUSED), SCREEN_OPS)
        self.assertEqual(set(access.LISTED), SCREEN_OPS - CLOSED)
        for op in SCREEN_OPS:
            listed = set(OWNER["ops"][op]["args"])
            named = set[str]().union(*ALLOWED.get(op, ()), *REFUSED[op])
            with self.subTest(op=op):
                self.assertLessEqual(listed, named)
                self.assertLessEqual(set(access.LISTED.get(op, ())), listed)

    def test_every_key_of_the_phone_is_ruled(self):
        self.assertEqual(access.KEYS, {key.name.lower() for key in Key})

    def test_an_op_without_a_rule_is_refused(self):
        rules = Rules({"screen.unruled": frozenset({Role.SCREEN})}, {})
        self.assertEqual(
            decide(rules, LISTED, "screen.unruled", {}, State({}.get)),
            beyond("screen.unruled"),
        )

    def test_an_adapter_without_an_app_to_capture_captures_nothing(self):
        for screen in (Whole(), Apps(frozenset({PACKAGE}))):
            who = access.Adapter("agent", screen=screen)
            with self.subTest(screen=screen):
                self.assertEqual(
                    decide(RULES, who, "screen.capture", {}, State({}.get)),
                    Refused(
                        "adapter 'agent' may capture no app, because the host "
                        "allows it none"
                    ),
                )

    def test_each_row_is_allowed_or_refused(self):
        for op, rows in ALLOWED.items():
            for args in rows:
                with self.subTest(op=op, args=args):
                    claim = CLAIM if op in RULES.claims else None
                    self.assertEqual(self.decide(op, args), Allowed(claim))
        for op, rows in REFUSED.items():
            for args in rows:
                with self.subTest(op=op, args=args):
                    self.assertEqual(self.decide(op, args), beyond(op))

    def test_a_malformed_selector_is_refused_with_what_is_wrong(self):
        self.assertEqual(
            self.decide("input.text", {}), Refused("selector is not a selector")
        )
        self.assertEqual(
            self.decide("screen.read", {"within": {}}), Refused("within names no field")
        )

    def test_a_lease_names_no_grant(self):
        self.assertEqual(
            self.decide("lease.open", {"grant": "send"}),
            Refused("grant is for an adapter with grants"),
        )


def button(text: str, top: int, package: str = PACKAGE, *inner: str) -> str:
    return element(
        "Button",
        *inner,
        text=text,
        package=package,
        clickable="true",
        bounds=f"[0,{top}][320,{top + 40}]",
    )


SECRET = "비밀"
MIXED = hierarchy(
    element(
        "FrameLayout",
        button("담기", 0),
        button("담기", 40, SHOP),
        button("담기", 80, OTHER, button("우유", 80)),
        button(SECRET, 120, OTHER),
    )
)
FOREIGN_SCREEN = hierarchy(
    element("FrameLayout", button("담기", 0), button(SECRET, 40, OTHER), package=OTHER)
)


class Fronted(Screen):
    def __init__(self, dump: str, *fronts: str | None):
        super().__init__(dump)
        self.fronts = list(fronts)

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        if method == "deviceInfo":
            self.calls.append((method, params))
            front = self.fronts.pop(0) if len(self.fronts) > 1 else self.fronts[0]
            return INFO | {"currentPackageName": front}
        return super().call(method, params, timeout)

    def asked(self) -> list[str]:
        return [method for method, _ in self.calls]


class Bounded(unittest.TestCase):
    def setUp(self):
        self.apps = {PACKAGE, SHOP}

    def confined(self, screen: Screen) -> Confined:
        return Confined(screen.call, lambda: frozenset(self.apps), True)

    def test_a_read_shows_the_nodes_of_listed_apps_and_their_parents(self):
        nodes = phone.read(self.confined(Fronted(MIXED, PACKAGE)), None, True)
        self.assertEqual(
            [(node.package, node.text, node.parent) for node in nodes],
            [
                (PACKAGE, "", None),
                (PACKAGE, "담기", 0),
                (SHOP, "담기", 0),
                (PACKAGE, "우유", 0),
            ],
        )

    def test_the_dump_says_itself_which_app_is_in_front(self):
        screen = Fronted(FOREIGN_SCREEN, PACKAGE)
        with self.assertRaises(OutsideGrant):
            phone.read(self.confined(screen), None, True)
        with self.assertRaises(OutsideGrant):
            phone.read(self.confined(Fronted(hierarchy(), PACKAGE)), None, True)

    def test_a_selector_without_a_package_means_the_app_in_front(self):
        for front, top in ((PACKAGE, 20), (SHOP, 60)):
            screen = Fronted(MIXED, front)
            with self.subTest(front=front):
                self.assertEqual(
                    phone.tap(self.confined(screen), (Step(text="담기"),), False),
                    Done(),
                )
                self.assertEqual(screen.calls[-1], ("click", [160, top, 100]))

    def test_a_selector_names_another_listed_app_inside_the_one_in_front(self):
        screen = Fronted(MIXED, PACKAGE)
        named = Step(text="담기", package=SHOP)
        self.assertEqual(phone.tap(self.confined(screen), (named,), False), Done())
        self.assertEqual(screen.calls[-1], ("click", [160, 60, 100]))

    def test_the_matches_that_an_ambiguous_tap_lists_are_those_the_server_counts(self):
        twice = hierarchy(
            element(
                "FrameLayout",
                button("담기", 0, SHOP),
                button("담기", 40),
                button("담기", 80, OTHER),
                button("담기", 120),
            )
        )
        screen = Fronted(twice, PACKAGE)
        failed = phone.tap(self.confined(screen), (Step(text="담기"),), False)
        assert isinstance(failed, Failed)
        self.assertEqual(failed.reason, Failure.AMBIGUOUS)
        self.assertEqual([node.bounds[1] for node in failed.nodes], [40, 120])
        second = (Step(text="담기", index=1),)
        self.assertEqual(phone.tap(self.confined(screen), second, False), Done())
        self.assertEqual(screen.calls[-1], ("click", [160, 140, 100]))

    def test_the_front_is_asked_right_before_each_act(self):
        screen = Fronted(MIXED, PACKAGE)
        call = self.confined(screen)
        selector = (Step(text="담기"),)
        for act in (
            lambda: phone.tap(call, selector, False),
            lambda: phone.set_text(call, selector, "달걀"),
            lambda: phone.press_key(call, Key.BACK),
        ):
            act()
            self.assertEqual(screen.asked()[-2], "deviceInfo")

    def test_an_app_that_comes_to_the_front_within_an_op_is_not_touched(self):
        for fronts in ((OTHER,), (PACKAGE, OTHER), (PACKAGE, PACKAGE, OTHER)):
            screen = Fronted(MIXED, *fronts)
            with self.subTest(fronts=fronts), self.assertRaises(OutsideGrant):
                phone.tap(self.confined(screen), (Step(text="담기"),), False)
            self.assertNotIn("click", screen.asked())

    def test_a_front_without_a_package_is_no_listed_app(self):
        with self.assertRaises(OutsideGrant):
            phone.press_key(self.confined(Fronted(MIXED, None)), Key.BACK)

    def test_the_list_counts_as_it_is_at_each_call(self):
        screen = Fronted(MIXED, PACKAGE)
        call = self.confined(screen)
        phone.press_key(call, Key.BACK)
        self.apps.remove(PACKAGE)
        for refused in (
            lambda: phone.press_key(call, Key.BACK),
            lambda: phone.read(call, None, True),
            lambda: call.admit(PACKAGE),
        ):
            with self.assertRaises(OutsideGrant):
                refused()
        self.assertEqual(screen.asked().count("pressKeyCode"), 1)

    def test_a_wait_does_not_say_whether_another_app_shows_a_text(self):
        secret = (Step(text=SECRET),)
        call = self.confined(Fronted(MIXED, PACKAGE))
        self.assertEqual(phone.wait(call, secret, Until.PRESENT, 0), Waited(False, []))
        for until in (Until.PRESENT, Until.ABSENT):
            behind = self.confined(Fronted(FOREIGN_SCREEN, OTHER))
            with self.subTest(until=until), self.assertRaises(OutsideGrant):
                phone.wait(behind, secret, until, 0)


if __name__ == "__main__":
    unittest.main()
