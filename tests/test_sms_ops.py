import asyncio
import base64
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import WAIT, Adapter, FakeCompanion, Phone, Users
from fakeserver import FakeServer
from recorded import Recorded

from puppetroid import companion
from puppetroid import socket as socket_module
from puppetroid.adapter import connect
from puppetroid.adapter.request import PIECE
from puppetroid.adapter.sms import Cursor, follow
from puppetroid.config import MediaLimits
from puppetroid.model import Desired
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
EVERYTHING = {"sms": 0, "mms": 0}
PICTURE = bytes(range(250)) * 1000
ROW = {
    "table": "sms",
    "id": 7,
    "thread_id": 2,
    "address": "5550100",
    "date": 1000,
    "type": "inbox",
    "body": "안녕",
    "media": [],
}
CONFIG = {
    "version": 1,
    "devices": {"phone": {"sms": True}},
    "adapters": {
        "texts": {
            "device": "phone",
            "user": "texts",
            "requires": {"sms": True},
            "claims": ["sms"],
        },
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG]},
            "claims": [f"notifications/{MSG}"],
        },
    },
}


class OwnerSocket(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(CONFIG))
        self.users = Users("texts", "messenger")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.companion = FakeCompanion()
        self.addAsyncCleanup(self.companion.close)
        self.recorded = Recorded()
        owner = Owner(
            config,
            root / "state",
            run=self.run_device,
            open_link=self.companion.open,
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
        )
        owner.load()
        self.owner = owner
        self.socket = root / "owner.sock"
        server = await listen(owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addCleanup(owner.on_devices, {})
        owner.on_devices({SERIAL: "device"})

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        return Outcome([])

    async def up(self) -> Phone:
        phone = await self.companion.phone()
        phone.hello()
        await phone.receive()
        return phone

    async def adapter(self, name: str = "texts") -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def asked(self, phone: Phone, type: str) -> dict[str, Any]:
        request = await phone.receive()
        assert request is not None
        self.assertEqual(request["type"], type)
        return request


class Read(OwnerSocket):
    async def test_rows_come_from_the_companion(self):
        texts = await self.adapter()
        phone = await self.up()
        reading = asyncio.create_task(
            texts.call("sms.read", after={"sms": 6, "mms": 3}, limit=10)
        )
        request = await self.asked(phone, "read")
        self.assertEqual(
            (request["after"], request["limit"]), ({"sms": 6, "mms": 3}, 10)
        )
        phone.send(type="rows", id=request["id"], rows=[ROW])
        self.assertEqual(await reading, {"rows": [ROW]})

    async def test_without_a_limit_the_companion_reads_up_to_1000(self):
        texts = await self.adapter()
        phone = await self.up()
        reading = asyncio.create_task(texts.call("sms.read", after=EVERYTHING))
        request = await self.asked(phone, "read")
        self.assertEqual(request["limit"], 1000)
        phone.send(type="rows", id=request["id"], rows=[])
        self.assertEqual(await reading, {"rows": []})

    async def test_a_read_that_the_companion_could_not_do_is_refused(self):
        texts = await self.adapter()
        phone = await self.up()
        reading = asyncio.create_task(texts.request("sms.read", after=EVERYTHING))
        request = await self.asked(phone, "read")
        phone.send(type="rows", id=request["id"], error="SecurityException")
        response = await reading
        self.assertFalse(response["ok"])
        self.assertIn("SecurityException", response["error"])

    async def test_a_read_without_an_answer_is_refused(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.1))
        texts = await self.adapter()
        phone = await self.up()
        self.assertEqual(
            await texts.request("sms.read", after=EVERYTHING),
            {"ok": False, "error": "the companion did not answer within 0.1 s"},
        )
        await self.asked(phone, "read")

    async def test_a_read_while_the_link_is_down_is_refused(self):
        texts = await self.adapter()
        response = await texts.request("sms.read", after=EVERYTHING)
        self.assertEqual(response["reason"], "not_connected")

    async def test_a_link_that_breaks_during_a_read_refuses_it(self):
        texts = await self.adapter()
        phone = await self.up()
        reading = asyncio.create_task(texts.request("sms.read", after=EVERYTHING))
        await self.asked(phone, "read")
        phone.close()
        self.assertEqual(
            await reading,
            {
                "ok": False,
                "error": "the companion link closed before the answer",
                "reason": "not_connected",
            },
        )

    async def test_a_follower_goes_on_after_a_link_that_closed_during_its_read(self):
        phone = await self.up()
        self.users.connect_as("texts")
        connection = await connect("texts", self.socket)
        self.addAsyncCleanup(connection.close)
        batches = follow(connection, Cursor(sms=6))
        following = asyncio.ensure_future(anext(batches))
        self.addCleanup(following.cancel)
        await self.asked(phone, "read")
        phone.close()
        phone = await self.up()
        phone.send(type="row", table="sms", id=7)
        request = await self.asked(phone, "read")
        self.assertEqual(request["after"], {"sms": 6, "mms": 0})
        phone.send(type="rows", id=request["id"], rows=[ROW])
        batch = await asyncio.wait_for(following, WAIT)
        self.assertEqual([row.body for row in batch.rows], ["안녕"])

    async def test_ids_and_limits_out_of_range_are_refused(self):
        texts = await self.adapter()
        await self.up()
        for args in (
            {},
            {"after": {"sms": 0}},
            {"after": {"sms": -1, "mms": 0}},
            {"after": {"sms": "0", "mms": 0}},
            {"after": EVERYTHING, "limit": 0},
            {"after": EVERYTHING, "limit": 1001},
        ):
            with self.subTest(args=args):
                self.assertFalse((await texts.request("sms.read", **args))["ok"])


class Media(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.texts = await self.adapter()

    async def ask(self, phone: Phone, offset: int = 0) -> tuple[Any, dict[str, Any]]:
        asking = asyncio.create_task(
            self.texts.request("sms.media", part=11, offset=offset)
        )
        request = await self.asked(phone, "part")
        self.assertEqual((request["part"], request["offset"]), (11, offset))
        return asking, request

    async def piece(self, phone: Phone, offset: int = 0) -> Any:
        asking, request = await self.ask(phone, offset)
        phone.stream(request["id"], PICTURE[offset : offset + PIECE])
        phone.send(type="part", id=request["id"], size=len(PICTURE))
        return await asking

    async def refused(self, phone: Phone, **answer: Any) -> dict[str, Any]:
        asking, request = await self.ask(phone)
        phone.send(type="part", id=request["id"], **answer)
        response = await asking
        self.assertFalse(response["ok"])
        return response

    async def test_a_part_comes_from_the_companion_a_piece_at_a_time(self):
        phone = await self.up()
        first = await self.piece(phone)
        second = await self.piece(phone, PIECE)
        self.assertEqual(
            [response["result"] for response in (first, second)],
            [
                {"data": base64.b64encode(PICTURE[:PIECE]).decode(), "last": False},
                {"data": base64.b64encode(PICTURE[PIECE:]).decode(), "last": True},
            ],
        )

    async def test_an_offset_at_the_end_is_the_last_piece_and_one_past_it_is_refused(
        self,
    ):
        phone = await self.up()
        end = await self.piece(phone, len(PICTURE))
        self.assertEqual(end["result"], {"data": "", "last": True})
        self.assertFalse((await self.piece(phone, len(PICTURE) + 1))["ok"])

    async def test_a_part_that_the_companion_cannot_read_says_why(self):
        phone = await self.up()
        for reason in ("gone", "too_large", "unreadable"):
            with self.subTest(reason=reason):
                response = await self.refused(phone, reason=reason)
                self.assertEqual(response["reason"], reason)

    async def test_a_part_that_is_unreadable_names_the_exception(self):
        phone = await self.up()
        response = await self.refused(
            phone, reason="unreadable", detail="SecurityException"
        )
        self.assertIn("SecurityException", response["error"])

    async def test_a_part_whose_piece_did_not_arrive_is_lost(self):
        phone = await self.up()
        response = await self.refused(phone, size=3)
        self.assertEqual(response["reason"], "lost")

    async def test_a_piece_of_a_part_keeps_no_room_from_a_notification(self):
        self.owner.companions["phone"].limit(MediaLimits(file=PIECE, total=PIECE))
        phone = await self.up()
        for _ in range(2):
            response = await self.piece(phone)
            self.assertTrue(response["ok"], response)

    async def test_a_link_that_closes_between_two_pieces_refuses_the_next(self):
        phone = await self.up()
        await self.piece(phone)
        phone.close()
        async with asyncio.timeout(WAIT):
            while isinstance(self.owner.companions["phone"].link, companion.Up):
                await asyncio.sleep(0.01)
        response = await self.texts.request("sms.media", part=11, offset=PIECE)
        self.assertEqual(response["reason"], "not_connected")
        phone = await self.up()
        rest = await self.piece(phone, PIECE)
        self.assertTrue(rest["result"]["last"])

    async def test_a_link_that_closes_before_the_answer_refuses_the_piece(self):
        phone = await self.up()
        asking, request = await self.ask(phone)
        phone.stream(request["id"], PICTURE[:PIECE])
        phone.close()
        self.assertEqual((await asking)["reason"], "not_connected")

    async def test_an_answer_the_owner_does_not_know_closes_the_link(self):
        for answer in ({"reason": "busy"}, {"size": -1}, {}):
            phone = await self.up()
            phone.send(type="part", id="p1", **answer)
            with self.subTest(answer=answer):
                self.assertTrue(await phone.closed())

    async def test_ids_and_offsets_out_of_range_are_refused(self):
        await self.up()
        for args in (
            {},
            {"part": 11},
            {"part": -1, "offset": 0},
            {"part": "11", "offset": 0},
            {"part": 11, "offset": -1},
        ):
            with self.subTest(args=args):
                self.assertFalse((await self.texts.request("sms.media", **args))["ok"])


class Subscribe(OwnerSocket):
    async def test_a_new_row_reaches_the_subscriber(self):
        texts = await self.adapter()
        await texts.call("sms.subscribe")
        phone = await self.up()
        phone.send(type="row", table="mms", id=4)
        self.assertEqual(await texts.event(), {"event": "row", "table": "mms", "id": 4})

    async def test_a_row_before_the_subscription_is_not_kept(self):
        texts = await self.adapter()
        phone = await self.up()
        phone.send(type="row", table="sms", id=7)
        await texts.call("sms.subscribe")
        phone.send(type="row", table="sms", id=8)
        self.assertEqual((await texts.event())["id"], 8)
        self.assertEqual(texts.pending(), 0)

    async def test_one_connection_subscribes_once(self):
        texts = await self.adapter()
        await texts.call("sms.subscribe")
        self.assertFalse((await texts.request("sms.subscribe"))["ok"])

    async def test_a_row_of_an_unknown_table_closes_the_link(self):
        phone = await self.up()
        phone.send(type="row", table="threads", id=1)
        self.assertTrue(await phone.closed())


class Send(OwnerSocket):
    async def send(self, texts: Adapter, phone: Phone, **answer: Any) -> Any:
        sending = asyncio.create_task(
            texts.call("sms.send", address="5550100", text="안녕하세요")
        )
        request = await self.asked(phone, "send")
        self.assertEqual(
            (request["address"], request["text"]), ("5550100", "안녕하세요")
        )
        phone.send(type="sent", id=request["id"], **answer)
        return await sending

    async def test_a_send_that_the_radio_accepted_is_executed(self):
        texts = await self.adapter()
        phone = await self.up()
        self.assertEqual(
            await self.send(texts, phone, outcome="executed"), {"outcome": "executed"}
        )

    async def test_a_send_that_failed_says_why(self):
        texts = await self.adapter()
        phone = await self.up()
        for reason in ("no_service", "radio_off", "generic_failure", "null_pdu"):
            with self.subTest(reason=reason):
                self.assertEqual(
                    await self.send(texts, phone, outcome="failed", reason=reason),
                    {"outcome": "failed", "reason": reason},
                )

    async def test_a_failure_keeps_the_companion_s_detail(self):
        texts = await self.adapter()
        phone = await self.up()
        result = await self.send(
            texts,
            phone,
            outcome="failed",
            reason="generic_failure",
            detail="IllegalArgumentException",
        )
        self.assertEqual(
            result,
            {
                "outcome": "failed",
                "reason": "generic_failure",
                "detail": "IllegalArgumentException",
            },
        )

    async def test_a_send_without_a_result_is_unknown(self):
        self.enterContext(mock.patch.object(companion, "SEND_TIMEOUT", 0.1))
        texts = await self.adapter()
        phone = await self.up()
        result = await texts.call("sms.send", address="5550100", text="hi")
        self.assertEqual(result, {"outcome": "unknown"})
        await self.asked(phone, "send")

    async def test_a_send_whose_end_android_does_not_know_is_unknown(self):
        texts = await self.adapter()
        phone = await self.up()
        self.assertEqual(
            await self.send(texts, phone, outcome="unknown"), {"outcome": "unknown"}
        )
        self.assertEqual(
            await self.send(texts, phone, outcome="executed"), {"outcome": "executed"}
        )

    async def test_a_link_that_breaks_during_a_send_makes_it_unknown(self):
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(
            texts.call("sms.send", address="5550100", text="hi")
        )
        await self.asked(phone, "send")
        phone.close()
        self.assertEqual(await sending, {"outcome": "unknown"})

    async def test_an_answer_of_another_kind_makes_a_send_unknown(self):
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(
            texts.call("sms.send", address="5550100", text="hi")
        )
        request = await self.asked(phone, "send")
        phone.send(type="rows", id=request["id"], rows=[])
        self.assertEqual(await sending, {"outcome": "unknown"})

    async def test_a_send_while_the_link_is_down_is_not_connected(self):
        texts = await self.adapter()
        self.assertEqual(
            await texts.call("sms.send", address="5550100", text="hi"),
            {"outcome": "failed", "reason": "not_connected"},
        )

    async def test_an_empty_address_or_text_is_refused(self):
        texts = await self.adapter()
        await self.up()
        for args in ({"address": "", "text": "hi"}, {"address": "5550100"}):
            with self.subTest(args=args):
                self.assertFalse((await texts.request("sms.send", **args))["ok"])

    async def test_an_outcome_after_the_link_came_back_ends_no_send(self):
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(
            texts.call("sms.send", address="5550100", text="hi")
        )
        lost = await self.asked(phone, "send")
        phone.close()
        self.assertEqual(await sending, {"outcome": "unknown"})
        phone = await self.up()
        phone.send(type="sent", id=lost["id"], outcome="executed")
        self.assertEqual(
            await self.send(
                texts, phone, outcome="failed", reason="no_service", detail="result 8"
            ),
            {"outcome": "failed", "reason": "no_service", "detail": "result 8"},
        )

    async def test_an_unknown_reason_closes_the_link(self):
        phone = await self.up()
        phone.send(type="sent", id="t1", outcome="failed", reason="busy")
        self.assertTrue(await phone.closed())


class Gate(OwnerSocket):
    async def test_an_adapter_that_does_not_require_sms_is_refused(self):
        messenger = await self.adapter("messenger")
        await self.up()
        for op, args in (
            ("sms.read", {"after": EVERYTHING}),
            ("sms.media", {"part": 11, "offset": 0}),
            ("sms.subscribe", {}),
            ("sms.send", {"address": "5550100", "text": "hi"}),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    await messenger.request(op, **args),
                    {"ok": False, "error": "adapter 'messenger' requires no sms"},
                )


if __name__ == "__main__":
    unittest.main()
