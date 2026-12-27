import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from socket import socket as Socket
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, FakeCompanion, Phone, Users, key
from fakeserver import FakeServer

from puppetroid import companion, contract
from puppetroid import socket as socket_module
from puppetroid.adapter.access import Role
from puppetroid.model import COMPANION, Desired, Finding, Reason
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
SMS = "com.example.sms"
KEY = key(MSG, 1)
UNREAD = "com.example.weather"
CONFIG = {
    "version": 1,
    "devices": {"phone": {"notifications": [MSG, SMS]}},
    "adapters": {
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG]},
            "claims": [f"notifications/{MSG}"],
        },
        "sms": {"device": "phone", "user": "sms", "requires": {"notifications": [SMS]}},
    },
}


class OwnerSocket(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(json.dumps(CONFIG))
        self.state = root / "state"
        self.users = Users("messenger", "sms")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.credentials = credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.findings: list[Finding] = []
        self.companion = FakeCompanion()
        self.addAsyncCleanup(self.companion.close)
        self.owner = Owner(
            self.config,
            self.state,
            run=self.run_device,
            open_link=self.companion.open,
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(self.owner.on_devices, {})
        self.owner.on_devices({SERIAL: "device"})

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        return Outcome(list(self.findings))

    async def up(self, session: str = "s1", dropped: int = 0) -> Phone:
        phone = await self.companion.phone()
        phone.hello(session, dropped=dropped)
        phone.limits = await phone.receive()
        return phone

    async def adapter(self, name: str = "messenger") -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def subscribed(self, name: str = "messenger") -> Adapter:
        adapter = await self.adapter(name)
        await adapter.call("notifications.subscribe")
        return adapter

    async def posted(
        self, messenger: Adapter | None = None, session: str = "s1"
    ) -> tuple[Adapter, Phone]:
        messenger = messenger or await self.subscribed()
        phone = await self.up(session)
        phone.post(MSG)
        await messenger.event()
        return messenger, phone


class Start(OwnerSocket):
    async def started(self, **phone: object) -> companion.Start:
        self.owner.on_devices({})
        config = {"version": 1, "devices": {"phone": phone}, "adapters": {}}
        self.config.write_text(json.dumps(config))
        self.owner.load()
        self.companion.starts.clear()
        self.owner.on_devices({SERIAL: "device"})
        await self.up()
        return self.companion.starts[-1]

    async def test_a_phone_without_the_listener_starts_the_service(self):
        await self.up()
        for phone in ({"sms": True}, {"calls": True}):
            with self.subTest(phone):
                self.assertEqual(await self.started(**phone), companion.SERVICE)

    async def test_a_phone_with_the_listener_gets_the_broadcast(self):
        await self.up()
        for phone in (
            {"notifications": [MSG]},
            {"notifications": [MSG], "sms": True, "calls": True},
            {"sms": True, "lockOnUnplug": True},
        ):
            with self.subTest(phone):
                self.assertEqual(await self.started(**phone), companion.BROADCAST)


class Link(OwnerSocket):
    async def test_a_wrong_token_closes_the_link(self):
        phone = await self.companion.phone()
        phone.hello(token="wrong")
        self.assertTrue(await phone.closed())

    async def test_a_peer_without_the_token_feeds_no_adapter(self):
        messenger = await self.subscribed()
        phone = await self.companion.phone()
        phone.hello(token="guessed")
        phone.post(MSG, "posed")
        self.assertTrue(await phone.closed())
        real = await self.up()
        real.post(MSG, "real")
        self.assertEqual((await messenger.event())["text"], "real")
        self.assertEqual(messenger.pending(), 0)

    async def test_each_connection_gets_a_new_token(self):
        first = await self.companion.phone()
        first.hello(token="wrong")
        second = await self.companion.phone()
        self.assertNotEqual(first.token, second.token)

    async def test_a_companion_without_the_heartbeat_is_refused(self):
        phone = await self.companion.phone()
        phone.hello(version=4)
        self.assertTrue(await phone.closed())
        self.assertIn("unsupported version 4", self.log.getvalue())

    async def test_a_companion_that_states_no_keys_is_refused(self):
        phone = await self.companion.phone()
        phone.hello(version=6)
        self.assertTrue(await phone.closed())
        self.assertIn("unsupported version 6", self.log.getvalue())
        phone = await self.companion.phone()
        phone.send(type="hello", token=phone.token, session="s1", version=11, dropped=0)
        phone.post(MSG)
        self.assertTrue(await phone.closed())
        self.assertIn("'posted' came before the keys", self.log.getvalue())

    async def test_an_unknown_message_closes_the_link(self):
        phone = await self.up()
        phone.send(type="edited", key="k")
        self.assertTrue(await phone.closed())

    async def test_a_line_above_the_limit_closes_the_link(self):
        phone = await self.up()
        phone.send_raw(b"{" + b" " * companion.MAX_LINE + b"}\n")
        self.assertTrue(await phone.closed())

    async def test_a_line_at_the_limit_arrives(self):
        messenger = await self.subscribed()
        phone = await self.up()
        bare = len(
            json.dumps(
                {"type": "posted", "seq": 1, "package": MSG, "key": "k", "text": ""}
            ).encode()
        )
        text = "x" * (companion.MAX_LINE - bare)
        phone.send(type="posted", seq=1, package=MSG, key="k", text=text)
        self.assertEqual((await messenger.event())["text"], text)


class Replaced(unittest.IsolatedAsyncioTestCase):
    async def test_an_old_link_that_ends_late_leaves_the_new_one_up(self):
        peer = FakeCompanion()
        self.addAsyncCleanup(peer.close)
        opening, cleaned = asyncio.Event(), asyncio.Event()

        async def slow(device: str, token: str, start: companion.Start) -> Socket:
            opening.set()
            try:
                return await asyncio.Future()
            finally:
                await cleaned.wait()

        linked = companion.Companion("phone", lambda line: None)
        old = asyncio.create_task(linked.run(slow))
        await opening.wait()
        old.cancel()
        new = asyncio.create_task(linked.run(peer.open))
        self.addCleanup(new.cancel)
        phone = await peer.phone()
        phone.hello()
        await phone.receive()
        cleaned.set()
        await asyncio.wait([old])
        sending = asyncio.create_task(linked.send_sms("5550100", "안녕"))
        request = await phone.receive()
        assert request is not None
        phone.send(type="sent", id=request["id"], outcome="executed")
        self.assertEqual(await sending, {"outcome": "executed"})


class Heartbeat(OwnerSocket):
    async def asyncSetUp(self):
        self.enterContext(mock.patch.object(companion, "PERIOD", 0.05))
        self.enterContext(mock.patch.object(companion, "SILENCE", 0.3))
        await super().asyncSetUp()

    async def up(self) -> Phone:
        phone = await super().up()
        phone.calls()
        return phone

    async def test_the_owner_pings_once_it_has_read_the_calls_and_not_before(self):
        phone = await super().up()
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(phone.ping(), 0.2)
        phone.calls()
        self.assertEqual(await phone.ping(), {"type": "ping"})

    async def test_a_companion_that_answers_each_ping_keeps_the_link(self):
        messenger = await self.subscribed()
        phone = await self.up()
        for _ in range(20):
            self.assertEqual(await phone.ping(), {"type": "ping"})
            phone.send(type="pong")
        phone.post(MSG, "still linked")
        self.assertEqual((await messenger.event())["text"], "still linked")

    async def test_a_companion_that_sends_other_lines_keeps_the_link(self):
        messenger = await self.subscribed()
        phone = await self.up()
        for n in range(20):
            await phone.ping()
            phone.post(UNREAD, f"line {n}")
        phone.post(MSG, "still linked")
        self.assertEqual((await messenger.event())["text"], "still linked")

    async def test_a_silent_companion_loses_the_link(self):
        phone = await self.up()
        self.assertTrue(await phone.closed())
        self.assertIn(
            "phone: companion link closed: no line from the companion in 0.3 s",
            self.log.getvalue(),
        )

    async def test_a_companion_that_stops_answering_loses_the_link(self):
        phone = await self.up()
        for _ in range(3):
            await phone.ping()
            phone.send(type="pong")
        self.assertTrue(await phone.closed())


class Subscribe(OwnerSocket):
    async def test_an_adapter_receives_its_packages_only(self):
        messenger = await self.subscribed()
        phone = await self.up()
        phone.post(UNREAD)
        phone.post(SMS)
        seq = phone.post(MSG, "안녕하세요")
        event = await messenger.event()
        self.assertEqual(
            {k: event[k] for k in ("event", "session", "seq", "package", "text")},
            {
                "event": "posted",
                "session": "s1",
                "seq": seq,
                "package": MSG,
                "text": "안녕하세요",
            },
        )
        self.assertEqual(
            event["actions"], [{"index": 0, "title": "Reply", "inputs": ["reply"]}]
        )

    async def test_ack_reaches_the_companion_only_after_the_adapter_acked(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.post(MSG)
        event = await messenger.event()
        reply = asyncio.create_task(
            messenger.call(
                "notifications.reply",
                session="s1",
                key=event["key"],
                action=0,
                text="답장",
            )
        )
        first = await phone.receive()
        assert first is not None
        self.assertEqual(first["type"], "reply")
        phone.send(type="result", id=first["id"], outcome="executed")
        await reply
        await messenger.call("notifications.ack", session="s1", seq=seq)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seq})

    async def test_an_adapter_that_restarts_receives_what_it_did_not_ack(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seqs = [phone.post(MSG) for _ in range(3)]
        for seq in seqs:
            self.assertEqual((await messenger.event())["seq"], seq)
        await messenger.call("notifications.ack", session="s1", seq=seqs[0])
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seqs[0]})
        await messenger.close()
        again = await self.subscribed()
        self.assertEqual([(await again.event())["seq"] for _ in seqs[1:]], seqs[1:])

    async def test_two_adapters_ack_independently(self):
        messenger = await self.subscribed()
        sms = await self.subscribed("sms")
        phone = await self.up()
        first = phone.post(MSG)
        second = phone.post(SMS)
        self.assertEqual((await messenger.event())["seq"], first)
        self.assertEqual((await sms.event())["seq"], second)
        await sms.call("notifications.ack", session="s1", seq=second)
        reply = asyncio.create_task(
            messenger.call(
                "notifications.reply", session="s1", key=KEY, action=0, text="t"
            )
        )
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(sent["type"], "reply")
        phone.send(type="result", id=sent["id"], outcome="failed", reason="no key")
        self.assertEqual(
            await reply, {"outcome": "failed", "reason": "rejected", "detail": "no key"}
        )
        await messenger.call("notifications.ack", session="s1", seq=first)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": second})

    async def test_a_reconnected_companion_resends_without_duplicates(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.post(MSG)
        self.assertEqual((await messenger.event())["seq"], seq)
        phone.close()
        phone = await self.up()
        phone.post(MSG, seq=seq)
        later = phone.post(MSG, seq=seq + 1)
        self.assertEqual((await messenger.event())["seq"], later)


class Removed(OwnerSocket):
    async def test_a_removed_notification_reaches_its_readers(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.post(MSG)
        phone.remove(MSG, seq, "user")
        self.assertEqual((await messenger.event())["seq"], seq)
        self.assertEqual(
            await messenger.event(),
            {
                "event": "removed",
                "session": "s1",
                "key": key(MSG, seq),
                "reason": "user",
            },
        )

    async def test_a_removed_of_a_package_that_an_adapter_does_not_read_passes_it_by(
        self,
    ):
        messenger = await self.subscribed()
        sms = await self.subscribed("sms")
        phone = await self.up()
        phone.remove(UNREAD, 1)
        phone.remove(SMS, 2)
        seq = phone.post(MSG)
        self.assertEqual((await messenger.event())["seq"], seq)
        self.assertEqual((await sms.event())["key"], key(SMS, 2))
        self.assertEqual((messenger.pending(), sms.pending()), (0, 0))

    async def test_a_removed_is_not_kept_for_a_later_subscription(self):
        messenger = await self.adapter()
        sms = await self.subscribed("sms")
        phone = await self.up()
        seq = phone.post(MSG)
        phone.remove(MSG, seq)
        later = phone.post(MSG)
        phone.post(SMS)
        await sms.event()
        await messenger.call("notifications.subscribe")
        self.assertEqual(
            [(await messenger.event())["seq"] for _ in range(2)], [seq, later]
        )
        self.assertEqual(messenger.pending(), 0)

    async def test_a_removed_notification_still_waits_for_its_ack(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seq = phone.post(MSG)
        phone.remove(MSG, seq)
        await messenger.event()
        await messenger.event()
        await messenger.call("notifications.ack", session="s1", seq=seq)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seq})

    async def test_a_removed_with_an_unknown_reason_closes_the_link(self):
        phone = await self.up()
        phone.remove(MSG, 1, "swiped")
        self.assertTrue(await phone.closed())


class Reply(OwnerSocket):
    async def reply(self, messenger: Adapter) -> asyncio.Task:
        return asyncio.create_task(
            messenger.call(
                "notifications.reply", session="s1", key=KEY, action=0, text="답장"
            )
        )

    async def test_an_executed_reply_carries_the_text(self):
        messenger, phone = await self.posted()
        reply = await self.reply(messenger)
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(
            {k: sent[k] for k in ("type", "key", "action", "text")},
            {"type": "reply", "key": KEY, "action": 0, "text": "답장"},
        )
        phone.send(type="result", id=sent["id"], outcome="executed")
        self.assertEqual(await reply, {"outcome": "executed"})

    async def test_a_link_that_breaks_after_reply_gives_unknown(self):
        messenger, phone = await self.posted()
        reply = await self.reply(messenger)
        self.assertIsNotNone(await phone.receive())
        phone.close()
        self.assertEqual(await reply, {"outcome": "unknown"})

    async def test_a_reply_without_a_result_gives_unknown(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.1))
        messenger, phone = await self.posted()
        reply = await self.reply(messenger)
        self.assertIsNotNone(await phone.receive())
        self.assertEqual(await reply, {"outcome": "unknown"})

    async def test_an_action_that_is_not_an_index_is_an_error(self):
        messenger, _ = await self.posted()
        response = await messenger.request(
            "notifications.reply", session="s1", key=KEY, action="Reply", text="t"
        )
        self.assertFalse(response["ok"])

    async def test_a_reply_while_the_link_is_down_may_be_sent_again(self):
        messenger = await self.subscribed()
        self.assertEqual(
            await (await self.reply(messenger)),
            {"outcome": "failed", "reason": "not_connected"},
        )
        _, phone = await self.posted(messenger)
        again = await self.reply(messenger)
        sent = await phone.receive()
        assert sent is not None
        phone.send(type="result", id=sent["id"], outcome="executed")
        self.assertEqual(await again, {"outcome": "executed"})

    async def test_a_failure_from_the_companion_keeps_its_reason(self):
        messenger, phone = await self.posted()
        reply = await self.reply(messenger)
        sent = await phone.receive()
        assert sent is not None
        phone.send(type="result", id=sent["id"], outcome="failed", reason="unknown key")
        self.assertEqual(
            await reply,
            {"outcome": "failed", "reason": "rejected", "detail": "unknown key"},
        )

    async def test_a_reply_to_an_old_session_fails_without_sending(self):
        messenger, phone = await self.posted(session="s2")
        self.assertEqual(
            await (await self.reply(messenger)),
            {"outcome": "failed", "reason": "session_ended"},
        )
        current = asyncio.create_task(
            messenger.call(
                "notifications.reply", session="s2", key=KEY, action=0, text="t2"
            )
        )
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(sent["text"], "t2")
        current.cancel()


class Act(OwnerSocket):
    async def act(self, messenger: Adapter, session: str = "s1") -> asyncio.Task:
        return asyncio.create_task(
            messenger.call("notifications.act", session=session, key=KEY, action=1)
        )

    async def test_an_action_runs_without_a_text(self):
        messenger, phone = await self.posted()
        act = await self.act(messenger)
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(
            sent, {"type": "act", "id": sent["id"], "key": KEY, "action": 1}
        )
        phone.send(type="result", id=sent["id"], outcome="executed")
        self.assertEqual(await act, {"outcome": "executed"})

    async def test_an_action_moves_the_count_of_writes(self):
        messenger, phone = await self.posted()
        turn = self.owner.turns["phone"]
        seen = turn.version
        act = await self.act(messenger)
        sent = await phone.receive()
        assert sent is not None
        phone.send(type="result", id=sent["id"], outcome="executed")
        await act
        self.assertNotEqual(turn.version, seen)

    async def test_an_action_with_an_input_is_refused(self):
        messenger, phone = await self.posted()
        act = await self.act(messenger)
        sent = await phone.receive()
        assert sent is not None
        phone.send(
            type="result", id=sent["id"], outcome="failed", reason="action takes a text"
        )
        self.assertEqual(
            await act,
            {
                "outcome": "failed",
                "reason": "rejected",
                "detail": "action takes a text",
            },
        )

    async def test_a_link_that_breaks_after_act_gives_unknown(self):
        messenger, phone = await self.posted()
        act = await self.act(messenger)
        self.assertIsNotNone(await phone.receive())
        phone.close()
        self.assertEqual(await act, {"outcome": "unknown"})

    async def test_an_act_on_an_old_session_fails_without_sending(self):
        messenger = await self.subscribed()
        self.assertEqual(
            await (await self.act(messenger)),
            {"outcome": "failed", "reason": "not_connected"},
        )
        _, phone = await self.posted(messenger, "s2")
        self.assertEqual(
            await (await self.act(messenger)),
            {"outcome": "failed", "reason": "session_ended"},
        )
        current = await self.act(messenger, "s2")
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(sent["type"], "act")
        current.cancel()

    async def test_an_action_that_is_not_an_index_is_an_error(self):
        messenger, _ = await self.posted()
        response = await messenger.request(
            "notifications.act", session="s1", key=KEY, action="Read"
        )
        self.assertFalse(response["ok"])


class Dropped(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(companion, "LIMIT", 3))

    def overflow(self, phone: Phone) -> list[int]:
        return [phone.post(MSG) for _ in range(companion.LIMIT + 1)]

    async def test_an_overflow_drops_the_oldest_and_acks_it(self):
        messenger = await self.subscribed()
        phone = await self.up()
        seqs = self.overflow(phone)
        self.assertEqual([(await messenger.event())["seq"] for _ in seqs], seqs)
        self.assertEqual(
            await messenger.event(),
            {"event": "dropped", "where": "owner", "session": "s1", "count": 1},
        )
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seqs[0]})

    async def test_an_adapter_that_subscribes_later_learns_of_the_drop_first(self):
        messenger = await self.adapter()
        phone = await self.up()
        seqs = self.overflow(phone)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seqs[0]})
        await messenger.call("notifications.subscribe")
        self.assertEqual(
            await messenger.event(),
            {"event": "dropped", "where": "owner", "session": "s1", "count": 1},
        )
        self.assertEqual([(await messenger.event())["seq"] for _ in seqs[1:]], seqs[1:])

    async def test_only_the_readers_of_a_dropped_notification_are_told(self):
        sms = await self.subscribed("sms")
        phone = await self.up()
        self.overflow(phone)
        last = phone.post(SMS)
        self.assertEqual((await sms.event())["seq"], last)

    async def test_the_phone_reports_its_increase_per_session(self):
        messenger = await self.subscribed()
        phone = await self.up(dropped=2)
        self.assertEqual(
            await messenger.event(),
            {"event": "dropped", "where": "phone", "session": "s1", "count": 2},
        )
        phone.close()
        phone = await self.up(dropped=5)
        self.assertEqual(
            await messenger.event(),
            {"event": "dropped", "where": "phone", "session": "s1", "count": 3},
        )
        phone.close()
        phone = await self.up("s2", dropped=1)
        self.assertEqual(
            await messenger.event(),
            {"event": "dropped", "where": "phone", "session": "s2", "count": 1},
        )
        phone.close()
        phone = await self.up("s2", dropped=1)
        seq = phone.post(MSG)
        self.assertEqual((await messenger.event())["seq"], seq)

    async def test_status_counts_what_was_dropped(self):
        await self.owner.settle()
        phone = await self.up(dropped=2)
        seqs = self.overflow(phone)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seqs[0]})
        status = json.loads((self.state / "phone" / "status.json").read_text())
        self.assertEqual(status["dropped"], {"owner": 1, "phone": 2})


async def free(connection: socket_module.Connection, args: dict) -> dict:
    return {}


class Peers(OwnerSocket):
    async def test_a_peer_that_is_no_adapters_user_is_refused_before_hello(self):
        self.users.peer = self.users.stranger
        stranger = await Adapter.connect(self.socket)
        self.addAsyncCleanup(stranger.close)
        with self.assertRaises(ConnectionError):
            await asyncio.wait_for(
                stranger.request("hello", adapter="sms", protocol=1), 1
            )

    async def test_hello_under_another_adapters_name_is_refused(self):
        self.users.connect_as("sms")
        adapter = await Adapter.connect(self.socket)
        self.addAsyncCleanup(adapter.close)
        response = await adapter.request("hello", adapter="messenger", protocol=1)
        self.assertFalse(response["ok"])
        response = await adapter.request("notifications.subscribe")
        self.assertIn("hello", response["error"])
        await adapter.call("hello", adapter="sms", protocol=1)
        await adapter.call("notifications.subscribe")

    async def test_root_and_the_owner_are_no_adapter(self):
        for uid in (0, os.getuid()):
            with self.subTest(uid=uid):
                self.users.peer = uid
                cli = await Adapter.connect(self.socket)
                self.addAsyncCleanup(cli.close)
                response = await cli.request("hello", adapter="sms", protocol=1)
                self.assertFalse(response["ok"])

    async def test_only_the_cli_gets_an_op_without_hello(self):
        self.enterContext(mock.patch.dict(socket_module.OPS, {"test.free": free}))
        self.enterContext(
            mock.patch.dict(
                contract.PEERS, {"test.free": frozenset({Role.ADAPTER, Role.CLI})}
            )
        )
        adapter = await Adapter.connect(self.socket)
        self.addAsyncCleanup(adapter.close)
        response = await adapter.request("test.free")
        self.assertIn("hello", response["error"])
        await adapter.call("hello", adapter="messenger", protocol=1)
        self.assertEqual(await adapter.call("test.free"), {})
        self.users.peer = os.getuid()
        cli = await Adapter.connect(self.socket)
        self.addAsyncCleanup(cli.close)
        self.assertEqual(await cli.call("test.free"), {})

    def registered_to(self, user: str) -> None:
        moved = json.loads(json.dumps(CONFIG))
        moved["adapters"]["messenger"]["user"] = user
        self.config.write_text(json.dumps(moved))

    async def test_an_adapter_registered_to_another_user_loses_its_connection(self):
        messenger = await self.adapter()
        self.users.uids["other"] = self.users.stranger
        self.registered_to("other")
        self.assertTrue(self.owner.load())
        response = await messenger.request("notifications.subscribe")
        self.assertIn("registered", response["error"])

    async def test_an_adapter_registered_to_another_user_loses_its_stream(self):
        phone = await self.up()
        messenger = await self.subscribed()
        self.users.uids["other"] = self.users.stranger
        self.registered_to("other")
        self.assertTrue(self.owner.load())
        phone.post(MSG, "for the new user")
        await asyncio.sleep(0.2)
        self.assertEqual(messenger.pending(), 0)
        self.users.connect_as("other")
        moved = await Adapter.connect(self.socket, "messenger")
        self.addAsyncCleanup(moved.close)
        await moved.call("notifications.subscribe")
        self.assertEqual((await moved.event())["text"], "for the new user")

    async def test_the_former_user_of_an_adapter_is_refused_before_hello(self):
        self.users.uids["other"] = self.users.stranger
        self.registered_to("other")
        self.assertTrue(self.owner.load())
        late = await Adapter.connect(self.socket)
        self.addAsyncCleanup(late.close)
        with self.assertRaises(ConnectionError):
            await late.request("hello", adapter="messenger", protocol=1)

    async def test_a_user_that_the_host_does_not_have_keeps_the_last_config(self):
        self.registered_to("ghost")
        self.assertFalse(self.owner.load())
        self.assertIn("'ghost'", self.owner.config_error or "")
        await self.adapter()


class Adapters(OwnerSocket):
    async def test_hello_names_a_registered_adapter(self):
        self.users.connect_as("sms")
        adapter = await Adapter.connect(self.socket)
        self.addAsyncCleanup(adapter.close)
        response = await adapter.request("hello", adapter="stranger", protocol=1)
        self.assertFalse(response["ok"])
        self.assertEqual(
            await adapter.call("hello", adapter="sms", protocol=1),
            {"device": "phone", "protocol": 1},
        )

    async def test_hello_names_a_protocol_that_the_owner_speaks(self):
        self.users.connect_as("sms")
        adapter = await Adapter.connect(self.socket)
        self.addAsyncCleanup(adapter.close)
        for args in ({}, {"protocol": 2}, {"protocol": "1"}, {"protocol": True}):
            with self.subTest(args=args):
                response = await adapter.request("hello", adapter="sms", **args)
                self.assertFalse(response["ok"])
        response = await adapter.request("notifications.subscribe")
        self.assertIn("hello", response["error"])
        await adapter.call("hello", adapter="sms", protocol=1)

    async def test_notification_ops_need_hello(self):
        adapter = await Adapter.connect(self.socket)
        self.addAsyncCleanup(adapter.close)
        response = await adapter.request("notifications.subscribe")
        self.assertFalse(response["ok"])

    async def test_an_unknown_op_is_an_error(self):
        adapter = await self.adapter()
        self.assertFalse((await adapter.request("screen.dance"))["ok"])

    async def test_text_that_is_not_unicode_is_an_error(self):
        await self.up()
        reader, writer = await asyncio.open_unix_connection(self.socket)
        self.addCleanup(writer.close)
        reply = {"session": "s1", "key": "k", "action": 0, "text": "\ud800"}
        for id, (op, args) in enumerate(
            (
                ("hello", {"adapter": "messenger", "protocol": 1}),
                ("notifications.reply", reply),
                ("screen.dance", {}),
            )
        ):
            writer.write(json.dumps({"id": id, "op": op, "args": args}).encode())
            writer.write(b"\n")
        responses = [
            json.loads(await asyncio.wait_for(reader.readline(), 1)) for _ in range(3)
        ]
        self.assertEqual(
            {response["id"]: response["ok"] for response in responses},
            {0: True, 1: False, 2: False},
        )

    async def test_wait_ready_returns_once_its_requires_have_no_finding(self):
        self.findings = [Finding(f"apps.{COMPANION}", Reason.NOT_INSTALLABLE)]
        await self.owner.settle()
        self.owner.request("phone", "interval")
        await self.owner.settle()
        messenger = await self.adapter()
        waiting = asyncio.create_task(messenger.call("device.wait_ready"))
        await asyncio.sleep(0.05)
        self.assertFalse(waiting.done())
        self.findings = [Finding("settings.global.other", Reason.DIFFERS)]
        self.owner.request("phone", "interval")
        self.assertEqual(await waiting, {})

    async def test_health_report_lands_in_status(self):
        await self.owner.settle()
        messenger = await self.adapter()
        await messenger.call(
            "health.report", findings=[{"path": "login", "detail": "expired"}]
        )
        status = json.loads((self.state / "phone" / "status.json").read_text())
        self.assertIn(
            {
                "path": "adapters.messenger.login",
                "reason": "UNHEALTHY",
                "current": None,
                "desired": None,
                "detail": "expired",
            },
            status["findings"],
        )


if __name__ == "__main__":
    unittest.main()
