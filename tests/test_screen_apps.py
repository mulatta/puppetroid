import unittest
from typing import Any

from fakescreen import PACKAGE

from puppetroid.adapter import access
from puppetroid.adapter.access import Allowed, Apps, Refused, Role, Rules, State, decide
from puppetroid.contract import OWNER
from puppetroid.phone import Key
from puppetroid.socket import RULES

SHOP = "org.example.shop"
OTHER = "org.example.settings"
CLAIM = f"notifications/{PACKAGE}"
LISTED = access.Adapter(
    "agent", claims=frozenset({CLAIM}), screen=Apps(frozenset({PACKAGE, SHOP}))
)
SCREEN_OPS = {op for op, entry in OWNER["ops"].items() if "screen" in entry["peers"]}
CLOSED = {"screen.toast"}
AFTER = {"then": "read", "rest": 0, "seen": 7}
ROW = {"text": "우유"}
LIST = {"class": "android.widget.ListView"}
OURS = ROW | {"package": SHOP}
FOREIGN = ROW | {"package": OTHER}
UNDER_FOREIGN = ROW | {"within": {"package": OTHER}}
SHARE = {
    "shortcut": "friend-7",
    "files": [{"file": "a.png", "name": "a.png", "mime": "image/png"}],
}
LINK = {"url": "https://example.org/a"}
BY_POINTS = {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50}
ALLOWED: dict[str, list[dict[str, Any]]] = {
    "lease.open": [{}, {"timeout": 5, "wait": 0}, {"grant": None}],
    "lease.close": [{}],
    "files.put": [{"file": "a.png", "data": "", "last": True}],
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
    "screen.scroll": [
        {"container": LIST, "target": ROW},
        {"container": LIST, "target": OURS, "direction": "vertical"} | AFTER,
    ],
    "input.tap": [{"selector": ROW}, {"selector": OURS, "long": True} | AFTER],
    "input.text": [{"selector": ROW, "text": "달걀"} | AFTER],
    "input.key": [{"key": "home"} | AFTER, {"key": "back"}, {"key": "enter"}],
    "input.swipe": [{"selector": ROW, "direction": "up"} | AFTER],
}
REFUSED: dict[str, list[dict[str, Any]]] = {
    "lease.open": [{"device": "phone"}, {"script": "d.press('home')"}],
    "lease.close": [{"why": "done"}],
    "files.put": [{"file": "a.png", "data": "", "path": "/sdcard/a.png"}],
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
    "screen.toast": [{}],
    "screen.scroll": [
        {"container": FOREIGN, "target": ROW},
        {"container": LIST, "target": FOREIGN},
    ],
    "input.tap": [
        {"x": 1, "y": 2},
        {"selector": ROW, "x": 1, "y": 2},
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
        rules = Rules({"screen.capture": frozenset({Role.SCREEN})}, {})
        self.assertEqual(
            decide(rules, LISTED, "screen.capture", {}, State({}.get)),
            beyond("screen.capture"),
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
            self.decide("input.tap", {}), Refused("selector is not a selector")
        )
        self.assertEqual(
            self.decide("screen.read", {"within": {}}), Refused("within names no field")
        )

    def test_a_lease_names_no_grant(self):
        self.assertEqual(
            self.decide("lease.open", {"grant": "send"}),
            Refused("grant is for an adapter with grants"),
        )


if __name__ == "__main__":
    unittest.main()
