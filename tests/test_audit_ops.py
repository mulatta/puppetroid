import asyncio
import json
from typing import Any
from unittest import mock

from test_phone_ops import Ops
from test_sms_ops import MSG, OwnerSocket

from puppetroid.adapter import sms
from puppetroid.adapter.request import MAX_REF
from puppetroid.reconcile import CommandFailed

NUMBER = "+15550100123"
TEXT = "meet me at the north gate"


def what(records: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(r.get("op"), r["result"]) for r in records]


class LeaseOps(Ops):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.before = len(self.recorded.lines)

    def records(self, kind: str) -> list[dict[str, Any]]:
        fresh = self.recorded.records()[self.before :]
        return [r for r in fresh if r["kind"] == kind]

    async def raw(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        reader, writer = await asyncio.open_unix_connection(self.socket)
        self.addCleanup(writer.close)
        return reader, writer

    async def ask(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        line: bytes,
    ) -> dict[str, Any]:
        writer.write(line + b"\n")
        return json.loads(await asyncio.wait_for(reader.readline(), 5))

    async def test_each_request_granted_or_refused_leaves_one_op_record(self):
        adapter = await self.adapter()
        await self.error(adapter, "input.key", key="back")
        await adapter.call("lease.open")
        await adapter.call("input.key", key="back")
        await adapter.call("screen.read")
        await adapter.call("lease.close")
        await self.error(adapter, "no.such.op", text=TEXT)
        await self.owner.settle()
        ops = self.records("op")
        self.assertEqual(
            what(ops),
            [
                ("hello", "ok"),
                ("input.key", "error: this op needs lease.open first"),
                ("lease.open", "ok"),
                ("input.key", "done"),
                ("screen.read", "ok"),
                ("lease.close", "ok"),
                (None, "error: unknown op"),
            ],
        )
        self.assertEqual(
            {(r["peer"], r["device"]) for r in ops}, {("adapter:test", "phone")}
        )
        self.assertGreater(ops[4]["count"], 0)
        self.assertTrue(all(isinstance(r["ms"], int) for r in ops))
        self.assertEqual(ops[3]["args"], {"key": "back"})

    async def test_a_malformed_line_is_recorded_as_a_refused_request(self):
        reader, writer = await self.raw()
        response = await self.ask(reader, writer, b"[1, 2]")
        self.assertFalse(response["ok"])
        self.assertEqual(what(self.records("op")), [(None, "error: not a JSON object")])

    async def test_a_refusal_answers_with_the_value_and_records_it_without(self):
        reader, writer = await self.raw()
        hello = {"op": "hello", "args": {"adapter": "test", "protocol": 2}}
        for request, told, kept in (
            (
                {"op": "hello", "protocol": NUMBER},
                f"protocol {NUMBER!r} is not known, the owner speaks 2",
                "the protocol is not known, the owner speaks 2",
            ),
            (
                {"op": "hello", "args": {"adapter": "test", "protocol": 15550100123}},
                "protocol 15550100123 is not known, the owner speaks 2",
                "the protocol is not known, the owner speaks 2",
            ),
            (
                {"op": "hello", "args": {"adapter": NUMBER, "protocol": 2}},
                f"no adapter {NUMBER!r} is registered",
                "no adapter of this name is registered",
            ),
            (
                {"op": NUMBER},
                f"unknown op {NUMBER!r}",
                "unknown op",
            ),
            (hello, None, None),
            (
                {"op": "screen.read", "args": {"within": {NUMBER: "x"}}},
                f"within has no field {NUMBER!r}",
                "within names a field that no selector has",
            ),
        ):
            with self.subTest(request=request):
                response = await self.ask(reader, writer, json.dumps(request).encode())
                self.assertEqual(response.get("error"), told)
                result = self.records("op")[-1]["result"]
                self.assertEqual(result, "ok" if kept is None else f"error: {kept}")

    async def test_a_plain_value_of_another_kind_is_recorded_as_a_hash(self):
        adapter = await self.adapter()
        await adapter.call("lease.open")
        for op, args in (
            ("input.key", {"key": NUMBER}),
            ("input.tap", {"x": NUMBER, "y": 5}),
            ("screen.read", {"all": NUMBER}),
        ):
            with self.subTest(op=op):
                await self.error(adapter, op, **args)
                kept = self.records("op")[-1]["args"]
                hashed = self.recorded.audit.hash(NUMBER)
                self.assertEqual(
                    kept, {n: hashed if v == NUMBER else v for n, v in args.items()}
                )

    async def test_a_failed_command_is_recorded_without_the_private_argument(self):
        adapter = await self.leased()
        url = f"https://example.org/{NUMBER}"
        for start, args, kept in (
            ("view", {"url": url}, "the command failed"),
            ("launch", {"package": "org.example.app"}, "no activity"),
        ):
            told = f"no activity for {url}" if "url" in args else "no activity"
            with (
                self.subTest(args=args),
                mock.patch.object(self.owner, start, side_effect=CommandFailed(told)),
            ):
                self.assertEqual(await self.error(adapter, "app.start", **args), told)
                self.assertEqual(self.records("op")[-1]["result"], f"error: {kept}")

    async def test_a_ref_is_recorded_as_given(self):
        reader, writer = await self.raw()
        hello = {"adapter": "test", "protocol": 2}
        request = {"id": 1, "op": "hello", "args": hello, "ref": "outbox:57"}
        response = await self.ask(reader, writer, json.dumps(request).encode())
        self.assertTrue(response["ok"], response)
        [record] = self.records("op")
        self.assertEqual(record["ref"], "outbox:57")

    async def test_a_ref_that_is_too_long_or_no_string_is_refused_and_recorded(self):
        reader, writer = await self.raw()
        for n, ref in enumerate(("x" * (MAX_REF + 1), 57, "")):
            request = {"id": n, "op": "device.wait_ready", "ref": ref}
            response = await self.ask(reader, writer, json.dumps(request).encode())
            self.assertFalse(response["ok"])
            self.assertIn("ref", response["error"])
        refs = [r.get("ref") for r in self.records("op")]
        self.assertEqual(refs, [None, None, None])
        long = {"id": 9, "op": "device.wait_ready", "ref": "x" * MAX_REF}
        writer.write(json.dumps(long).encode() + b"\n")
        await self.until(lambda: len(self.records("op")) == 4)
        self.assertEqual(self.records("op")[3]["ref"], "x" * MAX_REF)

    async def test_a_waiting_lease_whose_connection_closes_is_recorded(self):
        holder = await self.leased()
        waiter = await self.adapter()
        self.start(waiter, "lease.open")
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        await waiter.close()
        await self.until(lambda: len(self.records("op")) == 4)
        self.assertEqual(what(self.records("op")[3:]), [("lease.open", "cancelled")])
        await holder.call("lease.close")

    async def test_typed_text_reaches_neither_sink(self):
        written = self.recorded.to_real_sinks(self)
        adapter = await self.leased()
        await adapter.call(
            "input.text", selector={"desc": NUMBER, "index": 0}, text=TEXT
        )
        await adapter.call(
            "screen.wait", selector={"text": TEXT}, until="absent", timeout=0
        )
        await adapter.call("lease.close")
        await self.owner.settle()
        data = written()
        self.assertIn(b'"op":"input.text"', data)
        self.assertNotIn(NUMBER.encode(), data)
        self.assertNotIn(TEXT.encode(), data)


class Companion(OwnerSocket):
    async def test_a_sent_number_and_text_reach_neither_sink(self):
        written = self.recorded.to_real_sinks(self)
        texts = await self.adapter()
        messenger = await self.adapter("messenger")
        await messenger.call("notifications.subscribe")
        phone = await self.up()
        held = f"0|sms|{NUMBER}"
        phone.send(type="posted", seq=1, package=MSG, key=held)
        await messenger.event()
        sending = asyncio.create_task(texts.call("sms.send", address=NUMBER, text=TEXT))
        request = await self.asked(phone, "send")
        phone.send(type="sent", id=request["id"], outcome="executed")
        self.assertEqual(await sending, {"outcome": "executed"})
        replying = asyncio.create_task(
            messenger.call(
                "notifications.reply",
                session="s1",
                key=held,
                action=0,
                text=TEXT,
            )
        )
        request = await self.asked(phone, "reply")
        phone.send(type="result", id=request["id"], outcome="executed")
        await replying
        data = written()
        self.assertIn(b'"op":"sms.send"', data)
        self.assertIn(b'"op":"notifications.reply"', data)
        self.assertNotIn(NUMBER.encode(), data)
        self.assertNotIn(TEXT.encode(), data)
        sends = [r for r in self.recorded.records("op") if r.get("op") == "sms.send"]
        self.assertEqual(sends[0]["result"], "executed")
        self.assertEqual(sends[0]["args"]["text_len"], len(TEXT))

    async def test_the_library_sends_the_ref_of_an_sms_to_the_record(self):
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(
            sms.send(texts.connection, NUMBER, TEXT, ref="outbox:57")
        )
        request = await self.asked(phone, "send")
        phone.send(type="sent", id=request["id"], outcome="executed")
        await sending
        [record] = [r for r in self.recorded.records("op") if r.get("op") == "sms.send"]
        self.assertEqual(record["ref"], "outbox:57")

    async def test_a_refused_sms_op_is_recorded_with_its_error(self):
        messenger = await self.adapter("messenger")
        response = await messenger.request("sms.send", address=NUMBER, text=TEXT)
        self.assertFalse(response["ok"])
        [record] = [r for r in self.recorded.records("op") if r.get("op") == "sms.send"]
        self.assertEqual(record["peer"], "adapter:messenger")
        self.assertEqual(record["result"], f"error: {response['error']}")
