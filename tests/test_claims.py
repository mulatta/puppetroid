import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, FakeCompanion, Phone, Users, key
from fakeserver import FakeServer
from recorded import Recorded

from puppetroid import companion
from puppetroid import socket as socket_module
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
OTHER = "com.example.other"
CLAIM = f"notifications/{MSG}"
NUMBER = "+15550100123"
READS = {"notifications": [MSG, OTHER], "sms": True, "calls": True}
CLAIMANT = {"device": "phone", "user": "agent", "requires": READS}
READER = {"device": "phone", "user": "reader", "requires": READS}
EVERYTHING = [CLAIM, "sms", "calls"]
CONFIG = {
    "version": 1,
    "devices": {"phone": READS},
    "adapters": {
        "agent": CLAIMANT | {"claims": EVERYTHING},
        "reader": READER,
    },
}
EXECUTED = {"outcome": "executed"}
UNPOSTED = {"outcome": "failed", "reason": "unknown_key"}


def refused(adapter: str, claim: str) -> str:
    return f"adapter {adapter!r} holds no claim {claim}"


class Claims(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(json.dumps(CONFIG))
        self.users = Users("agent", "reader")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.companion = FakeCompanion()
        self.addAsyncCleanup(self.companion.close)
        self.recorded = Recorded()
        self.owner = Owner(
            self.config,
            root / "state",
            run=lambda name, desired, hold: Outcome([]),
            open_link=self.companion.open,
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

    async def up(
        self, session: str = "s1", keys: dict[str, str] | None = None
    ) -> Phone:
        phone = await self.companion.phone()
        self.addCleanup(phone.close)
        phone.hello(session, keys=keys)
        await phone.receive()
        return phone

    async def adapter(self, name: str) -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def subscribed(self, name: str) -> Adapter:
        adapter = await self.adapter(name)
        await adapter.call("notifications.subscribe")
        return adapter

    async def posted(self, phone: Phone, *readers: Adapter) -> str:
        seq = phone.post(MSG)
        for reader in readers:
            self.assertEqual((await reader.event())["seq"], seq)
        return key(MSG, seq)

    async def reply(self, adapter: Adapter, at: str, session: str = "s1") -> Any:
        return await adapter.request(
            "notifications.reply", session=session, key=at, action=0, text="곧 갈게"
        )

    async def executed(self, phone: Phone, asked: Any, type: str) -> None:
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(sent["type"], type)
        phone.send(type="result", id=sent["id"], outcome="executed")
        self.assertEqual(await asked, {"ok": True, "result": EXECUTED})

    def records(self, op: str) -> list[dict[str, Any]]:
        return [r for r in self.recorded.records("op") if r.get("op") == op]


class Notifications(Claims):
    async def test_a_reader_without_the_claim_is_refused_and_the_claimant_replies(
        self,
    ):
        phone = await self.up()
        agent, reader = await self.subscribed("agent"), await self.subscribed("reader")
        at = await self.posted(phone, agent, reader)
        self.assertEqual(
            await self.reply(reader, at),
            {"ok": False, "error": refused("reader", CLAIM)},
        )
        self.assertEqual(
            await reader.request("notifications.act", session="s1", key=at, action=0),
            {"ok": False, "error": refused("reader", CLAIM)},
        )
        replying = asyncio.create_task(self.reply(agent, at))
        await self.executed(phone, replying, "reply")
        acting = asyncio.create_task(
            agent.request("notifications.act", session="s1", key=at, action=0)
        )
        await self.executed(phone, acting, "act")

    async def test_the_claim_follows_the_package_of_the_key_and_not_the_reader(self):
        self.config.write_text(
            json.dumps(
                CONFIG
                | {
                    "adapters": {
                        "agent": CLAIMANT | {"claims": [f"notifications/{OTHER}"]},
                        "reader": READER,
                    }
                }
            )
        )
        self.assertTrue(self.owner.load())
        phone = await self.up()
        agent = await self.subscribed("agent")
        at = await self.posted(phone, agent)
        self.assertEqual(
            await self.reply(agent, at), {"ok": False, "error": refused("agent", CLAIM)}
        )

    async def removed(self, phone: Phone, reader: Adapter) -> str:
        at = await self.posted(phone, reader)
        phone.remove(MSG, phone.seq)
        self.assertEqual((await reader.event())["event"], "removed")
        return at

    async def test_a_key_that_the_companion_did_not_post_is_unknown(self):
        await self.up()
        agent = await self.adapter("agent")
        self.assertEqual(
            await self.reply(agent, key(MSG, 9)), {"ok": True, "result": UNPOSTED}
        )

    async def test_a_removed_notification_takes_replies_of_the_claimant_alone(self):
        phone = await self.up()
        agent = await self.subscribed("agent")
        at = await self.removed(phone, agent)
        for _ in range(2):
            replying = asyncio.create_task(self.reply(agent, at))
            await self.executed(phone, replying, "reply")
        self.assertEqual(
            await self.reply(await self.adapter("reader"), at),
            {"ok": False, "error": refused("reader", CLAIM)},
        )

    async def test_a_removed_notification_takes_no_action_without_a_text(self):
        phone = await self.up()
        agent = await self.subscribed("agent")
        at = await self.removed(phone, agent)
        self.assertEqual(
            await agent.request("notifications.act", session="s1", key=at, action=0),
            {"ok": True, "result": UNPOSTED},
        )

    async def test_a_reply_that_an_app_no_longer_takes_is_unknown_once_removed(self):
        phone = await self.up()
        agent = await self.subscribed("agent")
        shown = await self.posted(phone, agent)
        gone = await self.removed(phone, agent)
        detail = "action canceled"
        for at, result in (
            (shown, {"outcome": "failed", "reason": "rejected", "detail": detail}),
            (gone, UNPOSTED),
        ):
            with self.subTest(at=at):
                replying = asyncio.create_task(self.reply(agent, at))
                sent = await phone.receive()
                assert sent is not None
                phone.send(
                    type="result", id=sent["id"], outcome="failed", reason=detail
                )
                self.assertEqual(await replying, {"ok": True, "result": result})

    async def test_the_owner_keeps_as_many_keys_as_the_companion(self):
        phone = await self.up()
        agent = await self.subscribed("agent")
        first = await self.removed(phone, agent)
        second = await self.removed(phone, agent)
        for _ in range(499):
            await self.posted(phone, agent)
        self.assertEqual(
            await self.reply(agent, first), {"ok": True, "result": UNPOSTED}
        )
        replying = asyncio.create_task(self.reply(agent, second))
        while (sent := await phone.receive()) and sent["type"] == "ack":
            pass
        assert sent is not None
        self.assertEqual((sent["type"], sent["key"]), ("reply", second))
        phone.send(type="result", id=sent["id"], outcome="executed")
        self.assertEqual(await replying, {"ok": True, "result": EXECUTED})

    async def test_a_stale_session_and_a_link_that_is_down_answer_as_before(self):
        agent, reader = await self.adapter("agent"), await self.adapter("reader")
        down = {"outcome": "failed", "reason": "not_connected"}
        ended = {"outcome": "failed", "reason": "session_ended"}
        for adapter in (agent, reader):
            with self.subTest(adapter=adapter):
                self.assertEqual(
                    await self.reply(adapter, key(MSG, 1)), {"ok": True, "result": down}
                )
        phone = await self.up()
        await self.posted(phone)
        for adapter in (agent, reader):
            with self.subTest(adapter=adapter):
                self.assertEqual(
                    await self.reply(adapter, key(MSG, 1), session="s0"),
                    {"ok": True, "result": ended},
                )

    async def test_a_new_session_forgets_the_keys_and_the_same_session_keeps_them(
        self,
    ):
        phone = await self.up()
        agent = await self.subscribed("agent")
        at = await self.posted(phone, agent)
        await agent.call("notifications.ack", session="s1", seq=1)
        phone.close()
        phone = await self.up("s1", {at: MSG})
        replying = asyncio.create_task(self.reply(agent, at))
        await self.executed(phone, replying, "reply")
        phone.close()
        await self.up("s2")
        self.assertEqual(
            await self.reply(agent, at, session="s2"),
            {"ok": True, "result": UNPOSTED},
        )

    async def test_a_new_owner_acts_on_the_keys_that_the_companion_states(self):
        at = key(MSG, 1)
        phone = await self.up(keys={at: MSG, key(OTHER, 2): OTHER})
        agent, reader = await self.adapter("agent"), await self.adapter("reader")
        replying = asyncio.create_task(self.reply(agent, at))
        await self.executed(phone, replying, "reply")
        for adapter, stated, claim in (
            ("agent", key(OTHER, 2), f"notifications/{OTHER}"),
            ("reader", at, CLAIM),
        ):
            with self.subTest(adapter=adapter):
                self.assertEqual(
                    await self.reply(agent if adapter == "agent" else reader, stated),
                    {"ok": False, "error": refused(adapter, claim)},
                )

    async def test_a_key_removed_while_the_link_was_down_is_unknown(self):
        phone = await self.up()
        agent = await self.subscribed("agent")
        at = await self.posted(phone, agent)
        phone.close()
        await self.up()
        self.assertEqual(await self.reply(agent, at), {"ok": True, "result": UNPOSTED})

    async def test_no_reply_is_judged_before_the_companion_stated_every_key(self):
        agent = await self.adapter("agent")
        at = key(MSG, 1)
        phone = await self.companion.phone()
        self.addCleanup(phone.close)
        phone.send(type="hello", token=phone.token, session="s1", version=11, dropped=0)
        phone.state_keys({key(MSG, 2): MSG}, last=False)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(phone.reader.readline(), 0.1)
        self.assertEqual(
            await self.reply(agent, at),
            {"ok": True, "result": {"outcome": "failed", "reason": "not_connected"}},
        )
        phone.state_keys({at: MSG})
        await phone.receive()
        for stated in (at, key(MSG, 2)):
            replying = asyncio.create_task(self.reply(agent, stated))
            await self.executed(phone, replying, "reply")

    async def test_the_record_names_the_claim_when_the_owner_could_name_it(self):
        phone = await self.up()
        agent, reader = await self.subscribed("agent"), await self.subscribed("reader")
        at = await self.posted(phone, agent, reader)
        await self.reply(reader, at)
        replying = asyncio.create_task(self.reply(agent, at))
        await self.executed(phone, replying, "reply")
        await self.reply(agent, key(MSG, 9))
        await self.reply(agent, at, session="s0")
        await self.owner.settle()
        self.assertEqual(
            [
                (r["peer"], r["result"], r.get("claim"))
                for r in self.records("notifications.reply")
            ],
            [
                ("adapter:reader", f"error: {refused('reader', CLAIM)}", CLAIM),
                ("adapter:agent", "executed", CLAIM),
                ("adapter:agent", "failed: unknown_key", None),
                ("adapter:agent", "failed: session_ended", None),
            ],
        )


class Channels(Claims):
    async def test_sms_send_and_the_call_ops_refuse_a_reader_without_the_claim(self):
        phone = await self.up()
        agent = await self.adapter("agent")
        await agent.call("call.subscribe")
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual((await agent.event())["event"], "ringing")
        reader = await self.adapter("reader")
        for op, args, claim in (
            ("sms.send", {"address": NUMBER, "text": "곧 갈게"}, "sms"),
            ("call.answer", {"call": "c7"}, "calls"),
            ("call.end", {"call": "c7"}, "calls"),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    await reader.request(op, **args),
                    {"ok": False, "error": refused("reader", claim)},
                )
        answering = asyncio.create_task(agent.request("call.answer", call="c7"))
        await self.executed(phone, answering, "answer")

    async def test_the_ops_that_read_still_answer_a_reader_without_the_claim(self):
        phone = await self.up()
        phone.picture(MSG, "m1", b"\xff\xd8\xff" + bytes(16))
        reader = await self.subscribed("reader")
        self.assertEqual((await reader.event())["seq"], 1)
        await reader.call(
            "notifications.media", session="s1", seq=1, media="m1", offset=0
        )
        await reader.call("notifications.ack", session="s1", seq=1)
        await reader.call("sms.subscribe")
        await reader.call("call.subscribe")
        reading = asyncio.create_task(
            reader.call("sms.read", after={"sms": 0, "mms": 0})
        )
        asked = await phone.receive()
        while asked is not None and asked["type"] != "read":
            asked = await phone.receive()
        assert asked is not None
        phone.send(type="rows", id=asked["id"], rows=[])
        self.assertEqual(await reading, {"rows": []})


class Reload(Claims):
    async def test_a_claim_that_moves_applies_to_the_next_request_of_each(self):
        phone = await self.up()
        agent, reader = await self.adapter("agent"), await self.adapter("reader")
        self.config.write_text(
            json.dumps(
                CONFIG
                | {
                    "adapters": {
                        "agent": CLAIMANT,
                        "reader": READER | {"claims": EVERYTHING},
                    }
                }
            )
        )
        self.assertTrue(self.owner.load())
        args = {"address": NUMBER, "text": "곧 갈게"}
        self.assertEqual(
            await agent.request("sms.send", **args),
            {"ok": False, "error": refused("agent", "sms")},
        )
        sending = asyncio.create_task(reader.request("sms.send", **args))
        sent = await phone.receive()
        assert sent is not None
        self.assertEqual(sent["type"], "send")
        phone.send(type="sent", id=sent["id"], outcome="executed")
        self.assertEqual(await sending, {"ok": True, "result": EXECUTED})


if __name__ == "__main__":
    unittest.main()
