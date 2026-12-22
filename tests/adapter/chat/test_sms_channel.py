import asyncio
import hashlib
import http.client
import json
import os
import socket
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fakeowner import SILENT, FakeOwner
from test_store import ELEVENTH_CORE, layout

from puppetroid.adapter import sms
from puppetroid.adapter.chat.cli import database
from puppetroid.adapter.chat.sms import NATIONAL, SCHEMA, chat_of, cursor
from puppetroid.adapter.chat.store import Store

WAIT = 10
TOKEN = "invented-token"
TOKEN_HASH = "sha256:" + hashlib.sha256(TOKEN.encode()).hexdigest()
FIRST = "+821000000001"
SECOND = "+821000000002"
NEVER_WROTE = "+821000000009"
GROUP = f"{FIRST},{SECOND}"
PICTURE = {"part": 11, "mime": "image/jpeg", "name": "invented.jpg"}
REPORT = {"part": 12, "mime": "application/pdf", "name": "보고서.pdf"}
UNTYPED = {"part": 13, "mime": None, "name": None}


def row(table, id, address, type="inbox", body="invented text", media=()):
    return {
        "table": table,
        "id": id,
        "thread_id": 3,
        "address": address,
        "date": 1_800_000_000_000 + id,
        "type": type,
        "body": body,
        "media": list(media),
    }


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


ELEVENTH_LAYOUT = (
    ELEVENTH_CORE
    + """
CREATE TABLE sms_cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sms INTEGER NOT NULL,
    mms INTEGER NOT NULL
) STRICT;
CREATE VIEW sendable AS SELECT chat_id FROM chat_clients
    WHERE chat_id GLOB '[0-9+]*' AND substr(chat_id, 2) GLOB '[0-9]*'
        AND substr(chat_id, 2) NOT GLOB '*[^0-9]*';
INSERT INTO sms_cursor VALUES (1, 7, 3);
"""
)


class EleventhLayout(unittest.TestCase):
    def test_store_moves_to_this_version_with_the_layout_of_a_new_one(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        before = sqlite3.connect(root / "old")
        before.executescript(ELEVENTH_LAYOUT)
        before.close()
        for name in ("old", "new"):
            Store(root / name, SCHEMA).close()
        self.assertEqual(layout(root / "new"), layout(root / "old"))
        self.assertEqual(layout(root / "old")[0], (13,))
        old = Store(root / "old", SCHEMA)
        self.addCleanup(old.close)
        self.assertEqual(cursor(old), sms.Cursor(7, 3))


class Normalised(unittest.TestCase):
    def test_a_national_number_takes_the_configured_prefix(self):
        for address in ("010-0000-0001", "01000000001", "(010) 0000 0001"):
            with self.subTest(address=address):
                self.assertEqual(chat_of(address, "+82"), FIRST)

    def test_a_number_in_e164_stays_as_it_is(self):
        for address in (FIRST, "+82 10-0000-0001"):
            with self.subTest(address=address):
                self.assertEqual(chat_of(address, "+44"), FIRST)

    def test_a_number_without_a_national_zero_keeps_its_digits(self):
        self.assertEqual(chat_of("555-0100", "+82"), "5550100")
        self.assertEqual(chat_of("00182100000001", "+82"), "00182100000001")

    def test_without_a_prefix_a_national_number_keeps_its_digits(self):
        self.assertEqual(chat_of("010-0000-0001", None), "01000000001")

    def test_an_address_that_is_no_number_stays_as_written(self):
        self.assertEqual(chat_of("Invented Bank", "+82"), "Invented Bank")


class SmsCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.owner = FakeOwner(self.state / "owner.sock", adapter="sms")
        await self.owner.start()
        self.addAsyncCleanup(self.owner.stop)
        self.port = free_port()
        self.seen = 0

    def allow(self, *chat_ids):
        store = Store(database(self.state), SCHEMA)
        store.declare(["first"])
        for chat_id in chat_ids:
            store.allow(chat_id)
            store.assign(chat_id, "first")
        store.close()

    async def start(self):
        adapter = await asyncio.create_subprocess_exec(
            sys.executable,
            *("-m", "puppetroid.adapter.chat.sms"),
            *("--state-dir", str(self.state), "serve"),
            *("--listen", f"127.0.0.1:{self.port}"),
            *("--client", f"first={TOKEN_HASH}", "--socket", str(self.owner.path)),
            env=os.environ | {NATIONAL: "+82"},
            stderr=asyncio.subprocess.DEVNULL,
        )

        async def stop():
            if adapter.returncode is None:
                adapter.terminate()
            await adapter.wait()

        self.addAsyncCleanup(stop)
        return stop

    def request(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request(
                method,
                path,
                body=None if body is None else json.dumps(body),
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            return json.loads(connection.getresponse().read())
        finally:
            connection.close()

    async def call(self, method, path, body=None):
        async with asyncio.timeout(WAIT):
            while True:
                try:
                    return await asyncio.to_thread(self.request, method, path, body)
                except ConnectionRefusedError:
                    await asyncio.sleep(0.02)

    async def events(self, count, kind="message"):
        found = []
        async with asyncio.timeout(WAIT):
            while len(found) < count:
                try:
                    reader, writer = await asyncio.open_connection(
                        "127.0.0.1", self.port
                    )
                except OSError:
                    await asyncio.sleep(0.02)
                    continue
                try:
                    writer.write(
                        f"GET /v1/events?after={self.seen} HTTP/1.1\r\nHost: x\r\n"
                        f"Authorization: Bearer {TOKEN}\r\n\r\n".encode()
                    )
                    while await reader.readline() not in (b"\r\n", b""):
                        pass
                    named = "message"
                    while len(found) < count and (line := await reader.readline()):
                        if line.startswith(b"event: "):
                            named = line.removeprefix(b"event: ").strip().decode()
                        elif line.startswith(b"data: "):
                            data = json.loads(line.removeprefix(b"data: "))
                            self.seen = data["seq"]
                            if named == kind:
                                found.append(data)
                finally:
                    writer.close()
        return found

    async def send(self, chat_id, text="invented answer", key="key-1"):
        body = {"chat_id": chat_id, "text": text, "client_key": key}
        return await self.call("POST", "/v1/outbox", body)

    async def settled(self, item):
        async with asyncio.timeout(WAIT):
            while True:
                found = await self.call("GET", f"/v1/outbox/{item['id']}")
                if found["state"] != "queued" and found["state"] != "sending":
                    return found["state"], found["reason"]
                await asyncio.sleep(0.02)


class Backfill(SmsCase):
    async def test_the_rows_the_phone_kept_reach_the_stream_by_number(self):
        self.owner.rows += [
            row("sms", 1, "010-0000-0001", body="invented first"),
            row("sms", 2, FIRST, type="sent", body="invented reply"),
            row("mms", 1, "01000000001", body=None, media=[PICTURE, REPORT, UNTYPED]),
        ]
        self.allow(FIRST)
        await self.start()
        said = await self.events(3)
        self.assertEqual(
            [
                (e["chat_id"], e["message_id"], e["sender"], e["sender_key"], e["text"])
                for e in said
            ],
            [
                (FIRST, "sms:1", FIRST, FIRST, "invented first"),
                (FIRST, "sms:2", "me", None, "invented reply"),
                (FIRST, "mms:1", FIRST, FIRST, ""),
            ],
        )
        self.assertEqual(
            [(e["chat_kind"], e["time_ms"]) for e in said],
            [("direct", 1_800_000_000_001), ("direct", 1_800_000_000_002)]
            + [("direct", 1_800_000_000_001)],
        )
        self.assertEqual(
            said[2]["files"],
            [
                {
                    "state": "failed",
                    "id": file_id,
                    "name": name,
                    "mime": mime,
                    "size": None,
                    "reason": "unreadable",
                }
                for file_id, name, mime in (
                    (1, "invented.jpg", "image/jpeg"),
                    (2, "보고서.pdf", "application/pdf"),
                    (3, None, None),
                )
            ],
        )

    async def test_a_store_larger_than_one_read_is_read_whole(self):
        self.owner.rows += [row("sms", id, "010-0000-0001") for id in range(1, 2501)]
        self.allow(FIRST)
        await self.start()
        said = await self.events(2500)
        self.assertEqual(said[-1]["message_id"], "sms:2500")
        self.assertEqual(len({e["message_id"] for e in said}), 2500)

    async def test_a_row_without_an_address_is_passed_over(self):
        self.owner.rows += [row("mms", 1, None), row("sms", 1, "010-0000-0001")]
        self.allow(FIRST)
        await self.start()
        self.assertEqual([e["message_id"] for e in await self.events(1)], ["sms:1"])
        health = await self.call("GET", "/v1/health")
        self.assertEqual(health["reported"]["parse_failures"], {"no_chat_id": 1})


class Arrival(SmsCase):
    async def test_a_new_row_reaches_the_stream_within_two_seconds(self):
        self.owner.rows.append(row("sms", 1, "010-0000-0001"))
        self.allow(FIRST)
        await self.start()
        await self.events(1)
        started = time.monotonic()
        self.owner.add_row(row("sms", 2, "010-0000-0001", body="invented new"))
        [said] = await self.events(1)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual((said["message_id"], said["text"]), ("sms:2", "invented new"))

    async def test_a_read_that_meets_a_closed_link_goes_on_with_the_next_link(self):
        self.owner.rows.append(row("sms", 1, "010-0000-0001"))
        self.allow(FIRST)
        await self.start()
        await self.events(1)
        self.owner.sms_reads.clear()
        self.owner.unlinked = True
        self.owner.add_row(row("sms", 2, "010-0000-0001"))
        async with asyncio.timeout(WAIT):
            while not self.owner.sms_reads:
                await asyncio.sleep(0.01)
        self.owner.link()
        self.assertEqual([e["message_id"] for e in await self.events(1)], ["sms:2"])
        self.assertEqual(self.owner.ops.count("hello"), 1)

    async def test_a_restart_resumes_after_the_last_stored_row(self):
        self.owner.rows += [row("sms", 1, "010-0000-0001"), row("mms", 1, FIRST)]
        self.allow(FIRST)
        stop = await self.start()
        await self.events(2)
        self.owner.add_row(row("sms", 2, SECOND))
        self.owner.add_row(row("sms", 3, "010-0000-0001"))
        await self.events(1)
        await stop()
        self.owner.rows.append(row("mms", 2, "010-0000-0001"))
        self.owner.sms_reads.clear()
        await self.start()
        self.assertEqual([e["message_id"] for e in await self.events(1)], ["mms:2"])
        self.assertEqual(self.owner.sms_reads[0], {"sms": 3, "mms": 1})
        self.seen = 0
        said = await self.events(4)
        self.assertEqual(
            [e["message_id"] for e in said], ["sms:1", "mms:1", "sms:3", "mms:2"]
        )


class Send(SmsCase):
    async def outcome(self, answer):
        self.owner.rows.append(row("sms", 1, "010-0000-0001"))
        self.owner.send_answers.append(answer)
        self.allow(FIRST)
        await self.start()
        await self.events(1)
        item = await self.send(FIRST)
        state = await self.settled(item)
        sent = {
            "address": FIRST,
            "text": "invented answer",
            "ref": f"outbox:{item['id']}",
        }
        self.assertEqual(self.owner.sends[-1], sent)
        return state, len(self.owner.sends)

    async def test_a_send_the_radio_accepted_is_executed(self):
        self.assertEqual(
            await self.outcome({"outcome": "executed"}), (("executed", None), 1)
        )

    async def test_a_send_that_failed_keeps_the_reason(self):
        answer = {"outcome": "failed", "reason": "no_service", "detail": "result 4"}
        self.assertEqual(await self.outcome(answer), (("failed", "no_service"), 1))

    async def test_a_send_without_a_result_is_unknown(self):
        self.assertEqual(
            await self.outcome({"outcome": "unknown"}), (("unknown", None), 1)
        )

    async def test_a_send_while_the_phone_is_away_waits_and_goes_again(self):
        self.owner.send_answers.append({"outcome": "failed", "reason": "not_connected"})
        self.assertEqual(
            await self.outcome({"outcome": "executed"}), (("executed", None), 2)
        )

    async def test_a_number_that_never_wrote_can_be_allowed_and_sent_to(self):
        self.allow(NEVER_WROTE)
        await self.start()
        item = await self.send(NEVER_WROTE)
        self.assertEqual(await self.settled(item), ("executed", None))
        self.assertEqual(
            [(sent["address"], sent["ref"]) for sent in self.owner.sends],
            [(NEVER_WROTE, f"outbox:{item['id']}")],
        )

    async def test_a_chat_of_several_numbers_is_read_only(self):
        self.allow(GROUP, FIRST)
        await self.start()
        group = await self.send(GROUP, key="key-1")
        direct = await self.send(FIRST, key="key-2")
        self.assertEqual(await self.settled(direct), ("executed", None))
        found = await self.call("GET", f"/v1/outbox/{group['id']}")
        self.assertEqual((found["state"], found["reason"]), ("queued", "read_only"))
        self.assertEqual([sent["address"] for sent in self.owner.sends], [FIRST])

    async def run_cli(self, *words, national="+82"):
        ran = await asyncio.create_subprocess_exec(
            sys.executable,
            *("-m", "puppetroid.adapter.chat.sms"),
            *("--state-dir", str(self.state), *words),
            env=os.environ | {NATIONAL: national},
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await ran.communicate()
        return ran.returncode, out.decode(), err.decode()

    async def shown(self, item_id):
        async with asyncio.timeout(WAIT):
            while True:
                _, out, _ = await self.run_cli("outbox", "show", item_id)
                shown = out.rstrip("\n").split("\t")
                if shown[3] not in ("queued", "sending"):
                    return shown
                await asyncio.sleep(0.02)

    async def test_the_operator_sends_to_a_number_that_has_no_client(self):
        self.allow(FIRST)
        await self.start()
        await self.call("GET", "/v1/health")
        code, out, err = await self.run_cli(
            "send", "--chat", NEVER_WROTE, "invented from the operator"
        )
        self.assertEqual((code, err), (0, ""))
        item_id, state = out.rstrip("\n").split("\t")
        self.assertEqual(state, "queued")
        self.assertEqual(
            await self.shown(item_id),
            [
                item_id,
                NEVER_WROTE,
                "@cli",
                "executed",
                "-",
                "invented from the operator",
            ],
        )
        self.assertEqual(
            self.owner.sends,
            [
                {
                    "address": NEVER_WROTE,
                    "text": "invented from the operator",
                    "ref": f"outbox:{item_id}",
                }
            ],
        )

    async def test_the_operator_sends_from_a_store_of_the_version_before(self):
        before = sqlite3.connect(database(self.state))
        before.executescript(ELEVENTH_LAYOUT)
        before.close()
        self.allow(FIRST)
        await self.start()
        await self.call("GET", "/v1/health")
        _, out, _ = await self.run_cli("send", "--chat", NEVER_WROTE, "invented text")
        item_id = out.split("\t")[0]
        self.assertEqual((await self.shown(item_id))[3], "executed")

    async def test_the_operators_send_to_several_numbers_waits_as_read_only(self):
        self.allow(FIRST)
        await self.start()
        code, out, err = await self.run_cli("send", "--chat", GROUP, "invented text")
        self.assertEqual((code, out.rstrip("\n").split("\t")[1]), (0, "queued"))
        self.assertIn("read_only", err)

    async def test_a_send_whose_owner_link_breaks_is_unknown(self):
        self.owner.rows.append(row("sms", 1, "010-0000-0001"))
        self.owner.send_answers.append(SILENT)
        self.allow(FIRST)
        await self.start()
        item = await self.send(FIRST)
        async with asyncio.timeout(WAIT):
            while not self.owner.sends:
                await asyncio.sleep(0.02)
        self.owner.hang_up()
        self.assertEqual(await self.settled(item), ("unknown", None))
        self.assertEqual(len(self.owner.sends), 1)


if __name__ == "__main__":
    unittest.main()
