import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, FakeCompanion, Phone, Users, key
from fakeserver import FakeServer
from recorded import Recorded

from puppetroid import companion
from puppetroid import socket as socket_module
from puppetroid.adapter import access
from puppetroid.adapter.access import Channel, Grant, Grants, State, Whole, decide
from puppetroid.contract import OWNER
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import RULES, listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
OTHER = "com.example.other"
CLAIM = f"notifications/{MSG}"
KEY = key(MSG, 1)
AT = {"session": "s1", "key": KEY, "package": MSG}
READS = {"notifications": [MSG, OTHER], "sms": True, "calls": True}


def adapter(user: str, *claims: str, **requires: Any) -> dict[str, Any]:
    return {
        "device": "phone",
        "user": user,
        "requires": requires,
        "claims": list(claims),
    }


STAYING = {
    "plain": adapter("plain"),
    "messenger": adapter("messenger", CLAIM, notifications=[MSG]),
    "other": adapter("other", f"notifications/{OTHER}", notifications=[MSG, OTHER]),
    "texts": adapter("texts", "sms", sms=True),
    "agent": adapter("agent", "calls", calls=True),
    "reader": adapter("reader", **READS),
    "driver": adapter("driver", screen=True) | {"capture": [MSG]},
    "macros": adapter("macros")
    | {"grants": {"fetch": {"app": MSG, "tap": ["progress"], "text": ["message"]}}},
    "unlinked": adapter("unlinked", **READS) | {"device": "tablet"},
}
BEFORE: dict[str, Any] = {
    "version": 1,
    "devices": {"phone": READS | {"screen": True}, "tablet": {}},
    "adapters": STAYING
    | {name: adapter(name) for name in ("leaver", "moved", "promoted")},
    "operators": ["alice"],
}
AFTER: dict[str, Any] = BEFORE | {
    "adapters": STAYING | {"successor": adapter("moved")},
    "operators": ["alice", "promoted"],
}

GROUPS = {
    "hello": ("hello",),
    "adapter": ("device.wait_ready", "health.report"),
    "notifications": (
        "notifications.subscribe",
        "notifications.ack",
        "notifications.media",
    ),
    "act on notifications": ("notifications.reply", "notifications.act"),
    "sms": ("sms.read", "sms.media", "sms.subscribe"),
    "act on sms": ("sms.send",),
    "calls": ("call.subscribe",),
    "act on calls": (
        "call.answer",
        "call.dial",
        "call.end",
        "call.audio",
        "call.recording",
    ),
    "open": ("lease.open",),
    "close": ("lease.close",),
    "screen": (
        "app.start",
        "screen.read",
        "screen.wait",
        "screen.info",
        "screen.toast",
        "screen.scroll",
        "input.tap",
        "input.text",
        "input.key",
        "input.swipe",
    ),
    "without a lease": ("files.put", "files.fetched", "screen.done"),
    "capture": ("screen.capture",),
    "share": ("share.send",),
    "cli": (
        "device.observe",
        "device.plan",
        "device.reconcile",
        "device.shell",
        "audit.verify",
        "audit.find",
        "audit.content",
        "access.list",
    ),
    "client": ("script.open", "service.run", "device.take", "device.give_back"),
}


class Answer(NamedTuple):
    error: str | None = None
    claim: str | None = None


type Row = dict[str, Answer]

OK = Answer()
NO_HELLO = Answer("this op needs hello first")
NOT_REGISTERED = Answer("hello is for the user of a registered adapter")


def every(answer: Answer) -> Row:
    return dict.fromkeys(GROUPS, answer)


def gone(name: str) -> Answer:
    return Answer(f"adapter {name!r} is no longer registered to this user")


def lacks(name: str, role: str) -> Answer:
    return Answer(f"adapter {name!r} requires no {role}")


def unclaimed(name: str, claim: str) -> Answer:
    return Answer(f"adapter {name!r} holds no claim {claim}", claim)


def held(claim: str) -> Answer:
    return Answer(None, claim)


def on_screen(answer: Answer) -> Row:
    return dict.fromkeys(("open", "close", "screen"), answer)


def registered(name: str) -> Row:
    return {
        "hello": Answer("hello was already said"),
        "adapter": OK,
        "notifications": lacks(name, "notifications"),
        "act on notifications": lacks(name, "notifications"),
        "sms": lacks(name, "sms"),
        "act on sms": lacks(name, "sms"),
        "calls": lacks(name, "calls"),
        "act on calls": lacks(name, "calls"),
        **on_screen(lacks(name, "screen")),
        "without a lease": lacks(name, "screen"),
        "capture": lacks(name, "screen"),
        "share": lacks(name, "screen"),
        "cli": Answer("{op} is for the CLI only"),
        "client": Answer("{op} is for a client only"),
    }


TABLE: dict[str, Row] = {
    "cli": every(NO_HELLO) | {"hello": NOT_REGISTERED, "cli": OK} | on_screen(OK),
    "cli that said hello before": every(gone("promoted")) | {"cli": OK} | on_screen(OK),
    "before hello": every(NO_HELLO) | {"hello": OK},
    "gone before hello": every(NO_HELLO) | {"hello": NOT_REGISTERED},
    "gone after hello": every(gone("leaver")),
    "user of another adapter": every(gone("moved")),
    "plain": registered("plain"),
    "messenger": registered("messenger")
    | {"notifications": OK, "act on notifications": held(CLAIM)},
    "other": registered("other")
    | {"notifications": OK, "act on notifications": unclaimed("other", CLAIM)},
    "texts": registered("texts") | {"sms": OK, "act on sms": held("sms")},
    "agent": registered("agent") | {"calls": OK, "act on calls": held("calls")},
    "reader": registered("reader")
    | {
        "notifications": OK,
        "act on notifications": unclaimed("reader", CLAIM),
        "sms": OK,
        "act on sms": unclaimed("reader", "sms"),
        "calls": OK,
        "act on calls": unclaimed("reader", "calls"),
    },
    "driver": registered("driver")
    | on_screen(OK)
    | {"without a lease": OK, "capture": OK, "share": unclaimed("driver", CLAIM)},
    "macros": registered("macros")
    | {
        "open": Answer("adapter 'macros' has to name a grant"),
        "close": OK,
        "without a lease": OK,
        **dict.fromkeys(
            ("screen", "capture", "share"), Answer("this op needs lease.open first")
        ),
    },
    "unlinked": registered("unlinked"),
}
for row in TABLE.values():
    row["client"] = Answer("{op} is for a client only")
NO_SESSION, NO_KEY = Answer("session is not a str"), Answer("key is not a str")
NAMED: list[tuple[str, dict[str, Any], Answer]] = [
    ("messenger", AT, held(CLAIM)),
    ("messenger", AT | {"key": key(MSG, 9)}, OK),
    ("messenger", AT | {"session": "s0"}, OK),
    ("messenger", {}, NO_SESSION),
    ("messenger", AT | {"key": 1}, NO_KEY),
    ("reader", AT, unclaimed("reader", CLAIM)),
    ("other", AT | {"package": OTHER}, unclaimed("other", CLAIM)),
    ("reader", AT | {"key": key(MSG, 9)}, OK),
    ("reader", AT | {"session": "s0"}, OK),
    ("reader", {}, NO_SESSION),
    ("reader", {"session": "s1"}, NO_KEY),
    ("plain", {}, lacks("plain", "notifications")),
]


WHO: dict[str, access.Who] = {
    "cli": access.Cli(),
    "cli that said hello before": access.Cli("promoted"),
    "before hello": access.Unnamed(),
    "gone before hello": access.Unregistered(),
    "gone after hello": access.Unregistered("leaver"),
    "user of another adapter": access.Unregistered("moved"),
    "plain": access.Adapter("plain"),
    "messenger": access.Adapter(
        "messenger", frozenset({Channel.NOTIFICATIONS}), frozenset({CLAIM})
    ),
    "other": access.Adapter(
        "other",
        frozenset({Channel.NOTIFICATIONS}),
        frozenset({f"notifications/{OTHER}"}),
    ),
    "texts": access.Adapter("texts", frozenset({Channel.SMS}), frozenset({"sms"})),
    "agent": access.Adapter("agent", frozenset({Channel.CALLS}), frozenset({"calls"})),
    "reader": access.Adapter("reader", frozenset(Channel)),
    "driver": access.Adapter("driver", screen=Whole(frozenset({MSG}))),
    "macros": access.Adapter("macros", screen=Grants({"fetch": Grant(MSG)})),
    "unlinked": access.Adapter("unlinked"),
}
UP = State({"s1": {KEY: MSG}}.get)
DOWN = State({}.get)


def expected(answer: Answer, op: str) -> Answer:
    if answer.error is None:
        return answer
    return answer._replace(error=answer.error.replace("{op}", op))


async def ran(connection: Any, args: dict[str, Any]) -> dict[str, Any]:
    return {}


class Table(unittest.TestCase):
    def test_the_table_covers_every_op_of_the_contract_once(self):
        ops = [op for group in GROUPS.values() for op in group]
        self.assertEqual(sorted(ops), sorted(OWNER["ops"]))


class Decide(unittest.TestCase):
    def check(
        self, peer: str, op: str, args: dict[str, Any], state: State, answer: Answer
    ) -> None:
        with self.subTest(peer=peer, op=op, args=args):
            self.assertEqual(
                decide(RULES, WHO[peer], op, args, state),
                access.Allowed(answer.claim)
                if answer.error is None
                else access.Refused(answer.error, answer.claim),
            )

    def test_each_peer_gets_the_answer_of_the_table_for_each_op(self):
        self.assertEqual(set(TABLE), set(WHO))
        for peer, row in TABLE.items():
            for group, answer in row.items():
                for op in GROUPS[group]:
                    self.check(peer, op, AT, UP, expected(answer, op))

    def test_a_claim_is_named_only_for_a_key_posted_in_the_session(self):
        for op in GROUPS["act on notifications"]:
            for peer, args, answer in NAMED:
                self.check(peer, op, args, UP, answer)
            for peer in ("messenger", "reader"):
                self.check(peer, op, AT, DOWN, OK)

    def test_a_share_needs_the_claim_of_the_package_that_it_names(self):
        sharer = access.Adapter("sharer", claims=frozenset({CLAIM}), screen=Whole())
        for args, answer in (
            ({"package": MSG}, access.Allowed(CLAIM)),
            (
                {"package": OTHER} | {"session": "s1", "key": KEY},
                access.Refused(*unclaimed("sharer", f"notifications/{OTHER}")),
            ),
            ({}, access.Refused("package is not a str")),
        ):
            with self.subTest(args):
                self.assertEqual(decide(RULES, sharer, "share.send", args, UP), answer)

    def test_an_op_without_a_rule_is_refused_to_every_peer(self):
        for peer, who in WHO.items():
            with self.subTest(peer=peer):
                decision = decide(RULES, who, "test.unlisted", {}, UP)
                self.assertIsInstance(decision, access.Refused)


class Gate(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(BEFORE))
        self.users = Users(*BEFORE["adapters"], "alice")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL, "serial-tablet": "TESTSERIAL02"})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.link = FakeCompanion()
        self.addAsyncCleanup(self.link.close)
        self.recorded = Recorded()
        self.owner = Owner(
            config,
            root / "state",
            run=lambda name, desired, hold: Outcome([]),
            open_link=self.link.open,
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(self.owner.on_devices, {})
        self.owner.on_devices({SERIAL: "device"})
        self.peers = {
            "cli": await self.connect("alice"),
            "cli that said hello before": await self.connect("promoted", "promoted"),
            "before hello": await self.connect("plain"),
            "gone before hello": await self.connect("leaver"),
            "gone after hello": await self.connect("leaver", "leaver"),
            "user of another adapter": await self.connect("moved", "moved"),
        }
        for name in STAYING:
            self.peers[name] = await self.connect(name, name)
        config.write_text(json.dumps(AFTER))
        self.assertTrue(self.owner.load())
        self.enterContext(
            mock.patch.dict(socket_module.OPS, dict.fromkeys(OWNER["ops"], ran))
        )

    async def connect(self, user: str, name: str | None = None) -> Adapter:
        self.users.connect_as(user)
        connection = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(connection.close)
        if name is None:
            refused = await connection.request("device.wait_ready")
            self.assertEqual(refused["error"], NO_HELLO.error)
        return connection

    async def up(self) -> Phone:
        phone = await self.link.phone()
        self.addCleanup(phone.close)
        phone.hello(keys={KEY: MSG})
        await phone.receive()
        return phone

    async def check(
        self, peer: str, op: str, args: dict[str, Any], answer: Answer
    ) -> None:
        response = await self.peers[peer].request(op, **args)
        record = [r for r in self.recorded.records() if "op" in r][-1]
        if answer.error is None:
            self.assertEqual(response, {"ok": True, "result": {}})
            self.assertEqual(record["result"], "ok")
        else:
            self.assertEqual(response, {"ok": False, "error": answer.error})
            self.assertEqual(record["result"], f"error: {answer.error}")
        self.assertEqual((record["op"], record.get("claim")), (op, answer.claim))

    async def test_each_peer_gets_the_answer_of_the_table_for_each_op(self):
        await self.up()
        self.assertEqual(set(TABLE), set(self.peers))
        for peer, row in TABLE.items():
            for group, answer in row.items():
                for op in GROUPS[group]:
                    with self.subTest(peer=peer, op=op):
                        await self.check(peer, op, AT, expected(answer, op))

    async def test_a_claim_is_named_only_for_a_key_posted_in_the_session(self):
        await self.up()
        for op in GROUPS["act on notifications"]:
            for peer, args, answer in NAMED:
                with self.subTest(op=op, peer=peer, args=args):
                    await self.check(peer, op, args, answer)

    async def test_no_claim_is_named_while_the_link_is_down(self):
        for op in GROUPS["act on notifications"]:
            for peer in ("messenger", "reader"):
                with self.subTest(op=op, peer=peer):
                    await self.check(peer, op, AT, OK)

    async def test_a_claim_is_checked_before_the_audit_and_named_in_its_refusal(self):
        self.enterContext(
            mock.patch.object(self.owner.audit, "unavailable", return_value="full")
        )
        full = Answer("audit unavailable: full")
        await self.check("plain", "sms.send", {}, lacks("plain", "sms"))
        await self.check("reader", "sms.send", {}, unclaimed("reader", "sms"))
        await self.check("texts", "sms.send", {}, full._replace(claim="sms"))
        await self.check("driver", "input.key", {}, full)


if __name__ == "__main__":
    unittest.main()
