import unittest
from typing import Any

from puppetroid.adapter.access import (
    Allowed,
    Apps,
    Client,
    Power,
    Refused,
    State,
    Whole,
    decide,
)
from puppetroid.contract import OWNER, RULES

SHOP = "com.example.shop"
MAP = "com.example.map"
BANK = "com.example.bank"
READS = {
    "screen.read",
    "screen.wait",
    "screen.info",
    "screen.toast",
    "screen.done",
    "script.open",
}
TOUCHES = {
    "app.start",
    "screen.scroll",
    "input.tap",
    "input.text",
    "input.key",
    "input.swipe",
}
RIGHTS: dict[str, set[str]] = {
    "apps": READS | TOUCHES,
    "read only": READS,
    "capture": READS | TOUCHES | {"screen.capture"},
    "take": {"device.take", "device.give_back"},
    "shell": {"device.shell"},
    "configure": {"device.observe", "device.plan", "device.reconcile"},
    "audit": {"audit.verify", "audit.find", "audit.content", "access.list"},
    "services": {"service.run"},
    "nothing": set(),
}


def client(screen: Whole | Apps | None = None, *powers: Power, **given: Any) -> Client:
    return Client("first", "phone", screen, powers=frozenset(powers), **given)


WHO = {
    "apps": client(Whole()),
    "read only": client(Whole(), read_only=True),
    "capture": client(Whole("all")),
    **{power.value: client(None, power) for power in Power},
    "nothing": client(),
}
LIST = client(Apps(frozenset({SHOP, MAP}), frozenset({MAP})))


def asked(who: Client, op: str, **args: Any) -> Allowed | Refused:
    return decide(RULES, who, op, args, State({}.get))


class Rights(unittest.TestCase):
    def test_each_right_opens_its_ops_and_no_other(self):
        self.assertEqual(set(WHO), set(RIGHTS))
        for right, who in WHO.items():
            for op in OWNER["ops"]:
                with self.subTest(right=right, op=op):
                    decision = asked(who, op)
                    if op in RIGHTS[right]:
                        self.assertEqual(decision, Allowed())
                    elif op == "hello":
                        self.assertEqual(decision, Refused("hello was already said"))
                    else:
                        error = f"client 'first' has no right to {op}"
                        self.assertEqual(decision, Refused(error))

    def test_another_phone_is_refused_whatever_the_op(self):
        for right, ops in RIGHTS.items():
            for op in ops:
                with self.subTest(op=op):
                    self.assertEqual(
                        asked(WHO[right], op, device="phone"),
                        Allowed(),
                    )
                    self.assertEqual(
                        asked(WHO[right], op, device="tablet"),
                        Refused("client 'first' works on phone only"),
                    )

    def test_a_list_of_apps_holds_a_client_as_it_holds_an_adapter(self):
        beyond = "client 'first' may use only com.example.map, com.example.shop, and"
        for op, allowed, refused in (
            ("app.start", {"package": SHOP}, {"package": BANK}),
            ("app.start", {"package": SHOP, "url": "shop://a"}, {"url": "shop://a"}),
            (
                "input.tap",
                {"selector": {"text": "a", "package": SHOP}},
                {"selector": {"text": "a", "package": BANK}},
            ),
            ("input.tap", {"selector": {"text": "a"}}, {"x": 1, "y": 2}),
            (
                "screen.read",
                {"within": {"text": "a"}},
                {"within": {"text": "a", "package": BANK}},
            ),
            ("screen.info", {}, {"device": "phone"}),
            ("screen.capture", {}, {"package": MAP}),
        ):
            with self.subTest(op=op, refused=refused):
                self.assertEqual(asked(LIST, op, **allowed), Allowed())
                self.assertEqual(
                    asked(LIST, op, **refused),
                    Refused(f"{beyond} this {op} asks for more"),
                )
        self.assertIsInstance(asked(LIST, "screen.toast"), Refused)


if __name__ == "__main__":
    unittest.main()
