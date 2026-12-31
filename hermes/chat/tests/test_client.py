import asyncio
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from client import (
    Client,
    Cursor,
    Ended,
    File,
    Lost,
    NoFile,
    Outbound,
    Position,
    Refused,
    Replies,
    Reply,
    SentFile,
    Shelf,
    Unreachable,
    follow,
    lines_of,
    made_ms,
)
from support import (
    ALLOWED,
    CLIENT,
    DENIED,
    INVENTED,
    JPEG,
    NOW_MS,
    PHOTO,
    SHARING,
    TOKEN,
    TOKEN_HASH,
    AdapterCase,
    LossyProxy,
    message_event,
)

from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.channel import Ends as EndsUnsent
from puppetroid.adapter.chat.channel import Executed, Failed, Unknown
from puppetroid.adapter.chat.model import Missing, NotKept
from puppetroid.adapter.chat.outbox import clock_ms, expire
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.clients import read_token_hash

WAIT = 5
MINUTE_MS = 60_000
MARKER = "invented notice of a possible duplicate:\n\n"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ClientCase(AdapterCase):
    def now_ms(self):
        return NOW_MS

    def client(self, url=None, token=TOKEN, timeout_s=WAIT):
        return Client(url or self.url, token, timeout_s)


class Lines(unittest.IsolatedAsyncioTestCase):
    async def read(self, *chunks):
        async def arriving():
            for chunk in chunks:
                yield chunk

        return [line async for line in lines_of(arriving())]

    async def test_lines_end_as_the_event_stream_says_wherever_a_chunk_ends(self):
        lines = ["data: 가\u2028나", "", "id: 1\x85\x0b", ""]
        for ends in ("\n" * 4, "\r" * 4, ["\r\n"] * 4, ["\r\n", "\n", "\r", "\r"]):
            sent = "".join(map(str.__add__, lines, ends)).encode()
            cuts = [[sent[:at], sent[at:]] for at in range(len(sent) + 1)]
            for chunks in [*cuts, [sent[at : at + 1] for at in range(len(sent))]]:
                with self.subTest(chunks=chunks):
                    self.assertEqual(await self.read(*chunks), lines)

    async def test_line_is_read_before_the_next_chunk_arrives(self):
        async def arriving():
            yield b"id: 1\r"
            self.fail("the line was held back")

        self.assertEqual(await anext(lines_of(arriving())), "id: 1")


class Follow(ClientCase):
    def setUp(self):
        super().setUp()
        self.cursor = Cursor(self.home / "seq")
        self.accepted = []
        self.arrived = asyncio.Condition()

    async def accept(self, message, store):
        async with self.arrived:
            self.accepted.append(message)
            self.arrived.notify_all()

    def follow(self, client=None, accept=None):
        task = asyncio.create_task(
            follow(
                client or self.client(),
                self.cursor,
                accept or self.accept,
                retry_s=0.01,
                now_ms=self.now_ms,
            )
        )
        self.addAsyncCleanup(self.stop, task)
        return task

    async def stop(self, task):
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def seqs(self, count):
        async with asyncio.timeout(WAIT), self.arrived:
            await self.arrived.wait_for(lambda: len(self.accepted) >= count)
        return [message.seq for message in self.accepted]

    async def stored(self, seq):
        async with asyncio.timeout(WAIT):
            while self.cursor.read() != Position(seq, self.store.generation()):
                await asyncio.sleep(0.01)

    async def serve_events(self, events, generation=""):
        unread = [events]

        async def serve(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            events = unread.pop() if unread else ""
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                + f"Store-Generation: {generation}\r\n".encode()
                + b"Connection: close\r\n\r\n"
                + events.encode()
            )
            await writer.drain()
            self.addCleanup(writer.close)

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        self.addCleanup(server.close)
        return f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"

    async def test_message_of_an_allowed_chat_arrives_with_its_fields(self):
        seq = self.post(text="invented question", is_group=True)
        self.follow()
        await self.seqs(1)
        message = self.accepted[0]
        self.assertEqual(
            (message.seq, message.chat_id, message.chat_kind, message.text),
            (seq, ALLOWED, "group", "invented question"),
        )
        self.assertEqual(
            (message.chat_name, message.sender, message.sender_key),
            (f"Invented Chat {ALLOWED}", "Invented Sender", "invented-sender"),
        )
        self.assertEqual((message.message_id, message.time_ms), ("3001", NOW_MS))
        self.assertEqual((message.message_kind, message.truncated), ("text", False))

    async def test_message_tells_its_kind_and_whether_it_was_cut(self):
        self.post(text=PHOTO)
        self.post(text="가" * 500)
        self.follow()
        await self.seqs(2)
        self.assertEqual(
            [(m.message_kind, m.truncated) for m in self.accepted],
            [("photo", False), ("text", True)],
        )

    async def test_message_tells_its_file(self):
        kept = self.keep(JPEG)
        self.post(file=NotKept(Missing.TOO_LARGE, "image/", 99))
        self.post()
        self.follow()
        await self.seqs(3)
        self.assertEqual(
            [message.files for message in self.accepted],
            [
                (File(kept, None, "image/jpeg", len(JPEG)),),
                (NoFile(None, "too_large", "image/"),),
                (),
            ],
        )

    async def test_message_tells_the_alias_that_its_chat_has(self):
        self.post()
        self.follow()
        await self.seqs(1)
        self.store.set_alias(ALLOWED, "invented-alias")
        seq = self.post()
        await self.seqs(2)
        self.assertEqual(
            [(message.chat_id, message.chat_alias) for message in self.accepted],
            [(ALLOWED, None), (ALLOWED, "invented-alias")],
        )
        await self.stored(seq)

    async def test_event_of_an_older_adapter_has_no_alias(self):
        url = await self.serve_events(
            f"id: 1\ndata: {json.dumps(message_event(1))}\n\n"
        )
        self.follow(self.client(url))
        await self.seqs(1)
        self.assertIsNone(self.accepted[0].chat_alias)

    async def test_message_without_files_is_refused_as_a_broken_answer(self):
        broken = message_event(2)
        del broken["files"]
        broken["file"] = {
            "state": "ready",
            "id": 2,
            "mime": "image/jpeg",
            "size": 1024,
        }
        events = "".join(
            f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n"
            for event in (message_event(1), broken)
        )
        url = await self.serve_events(events, "invented-generation")
        self.cursor.write(Position(0, "invented-generation"))
        with self.assertLogs("client", "WARNING") as logs:
            self.follow(self.client(url))
            async with asyncio.timeout(WAIT):
                while not logs.output:
                    await asyncio.sleep(0.01)
        self.assertIn("KeyError", logs.output[0])
        self.assertEqual([message.seq for message in self.accepted], [1])
        self.assertEqual(self.cursor.read(), Position(1, "invented-generation"))

    async def test_message_lists_its_files_in_their_order(self):
        ready = {"state": "ready", "id": 41, "mime": "image/jpeg", "size": 1024}
        failed = {
            "state": "failed",
            "id": 43,
            "name": "invented report.pdf",
            "mime": None,
            "size": None,
            "reason": "not_carried",
        }
        lists = [
            [ready | {"name": None}, ready | {"id": 42, "name": "invented.jpg"}],
            [ready | {"name": None}, failed],
            [{"state": "invented_state", "id": 44, "name": "invented.zip"}],
            [],
        ]
        events = [
            f"id: {seq}\ndata: {json.dumps(message_event(seq, files=files))}\n\n"
            for seq, files in enumerate(lists, 1)
        ]
        self.follow(self.client(await self.serve_events("".join(events))))
        await self.seqs(len(lists))
        picture = File(41, None, "image/jpeg", 1024)
        self.assertEqual(
            [message.files for message in self.accepted],
            [
                (picture, File(42, "invented.jpg", "image/jpeg", 1024)),
                (picture, NoFile("invented report.pdf", "not_carried", None)),
                (NoFile("invented.zip", None, None),),
                (),
            ],
        )

    async def test_item_event_is_passed_over_and_its_seq_is_stored(self):
        item = {
            "seq": 2,
            "id": 5,
            "chat_id": ALLOWED,
            "client_key": "invented-key",
            "state": "executed",
            "reason": None,
        }
        events = (
            f"event: message\nid: 1\ndata: {json.dumps(message_event(1))}\n\n"
            f"event: item\nid: 2\ndata: {json.dumps(item)}\n\n"
            f"event: message\nid: 3\ndata: {json.dumps(message_event(3))}\n\n"
            f"event: item\nid: 4\ndata: {json.dumps(item | {'seq': 4})}\n\n"
        )
        url = await self.serve_events(events, "invented-generation")
        self.cursor.write(Position(0, "invented-generation"))
        self.follow(self.client(url))
        self.assertEqual(await self.seqs(2), [1, 3])
        async with asyncio.timeout(WAIT):
            while self.cursor.read() != Position(4, "invented-generation"):
                await asyncio.sleep(0.01)

    async def test_stream_continues_after_the_stored_seq_across_gaps(self):
        first = self.post()
        self.post(DENIED)
        third = self.post()
        self.assertEqual(third - first, 2)
        task = self.follow()
        self.assertEqual(await self.seqs(2), [first, third])
        await self.stored(third)
        await self.stop(task)

        self.post(DENIED)
        fifth = self.post()
        self.follow()
        self.assertEqual(await self.seqs(3), [first, third, fifth])
        await self.stored(fifth)

    async def test_line_separator_in_a_text_does_not_stop_the_stream(self):
        first = self.post(text="invented question")
        task = self.follow()
        await self.seqs(1)
        await self.stored(first)
        await self.stop(task)

        texts = [f"one{mark}two" for mark in "\u2028\u2029\x85\x0b\x0c\x1c\x1d\x1e\r\n"]
        for text in [*texts, "invented question"]:
            self.post(text=text)
        self.follow()
        await self.seqs(2 + len(texts))
        self.assertEqual(
            [message.text for message in self.accepted[1:]],
            [*texts, "invented question"],
        )

    async def test_message_older_than_ten_minutes_is_skipped(self):
        self.post(age_ms=10 * MINUTE_MS + 1)
        recent = self.post(age_ms=10 * MINUTE_MS)
        self.follow()
        self.assertEqual(await self.seqs(1), [recent])
        last = self.post()
        self.assertEqual(await self.seqs(2), [recent, last])

    async def test_skipped_message_is_not_read_again(self):
        old = self.post(age_ms=11 * MINUTE_MS)
        task = self.follow()
        await self.stored(old)
        await self.stop(task)
        self.assertEqual(self.accepted, [])

    async def test_seq_is_stored_only_after_the_message_was_accepted(self):
        seq = self.post()
        calls = []

        async def refuse_once(message, store):
            calls.append(self.cursor.read().seq)
            if len(calls) == 1:
                raise RuntimeError("invented failure")
            await self.accept(message, store)

        with self.assertLogs("client", "WARNING") as logs:
            self.follow(accept=refuse_once)
            self.assertEqual(await self.seqs(1), [seq])
        self.assertEqual(calls, [0, 0])
        await self.stored(seq)
        self.assertNotIn("invented failure", "\n".join(logs.output))

    async def test_cancelled_follow_ends_only_after_its_seq_is_stored(self):
        seq = self.post()
        writing, release = threading.Event(), threading.Event()

        class Slow(Cursor):
            def write(self, position):
                writing.set()
                release.wait(WAIT)
                super().write(position)

        self.cursor = Slow(self.home / "seq")
        task = self.follow()
        await asyncio.to_thread(writing.wait, WAIT)
        task.cancel()
        done, _ = await asyncio.wait([task], timeout=0.2)
        self.assertEqual(done, set())
        release.set()
        await asyncio.wait([task], timeout=WAIT)
        self.assertTrue(task.cancelled())
        self.assertEqual(self.cursor.read(), Position(seq, self.store.generation()))

    async def test_follow_waits_for_an_adapter_that_is_down(self):
        port = free_port()
        with self.assertLogs("client", "WARNING") as logs:
            self.follow(self.client(f"http://127.0.0.1:{port}"))
            await asyncio.sleep(0.1)
            api = Api(
                self.database,
                INVENTED,
                {CLIENT: read_token_hash(TOKEN_HASH)},
                self.feed,
                threading.Event().set,
                Board(Status(Down(NOW_MS))),
                self.files,
                self.bodies,
            )
            server = Server(("127.0.0.1", port), api)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            threading.Thread(
                target=server.serve_forever, args=(0.01,), daemon=True
            ).start()
            seq = self.post(text="invented secret")
            self.assertEqual(await self.seqs(1), [seq])
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("invented secret", logs.output[0])
        self.assertNotIn(ALLOWED, logs.output[0])

    async def test_follow_keeps_asking_with_a_wrong_token(self):
        self.post()
        with self.assertLogs("client", "WARNING") as logs:
            self.follow(self.client(token="another-token"))
            await asyncio.sleep(0.1)
        self.assertEqual(self.accepted, [])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("unauthorized", logs.output[0])

    async def test_follow_ends_when_the_stream_loses_a_cancellation(self):
        reading = asyncio.Event()

        class Losing(Client):
            async def stream(self, position, handle):
                reading.set()
                try:
                    await asyncio.sleep(WAIT)
                except asyncio.CancelledError:
                    raise Unreachable("invented") from None

        with self.assertLogs("client", "WARNING"):
            task = self.follow(Losing(self.url, TOKEN))
            await reading.wait()
            task.cancel()
            done, _ = await asyncio.wait([task], timeout=1)
        self.assertTrue(done)
        self.assertTrue(task.cancelled())

    async def test_unreadable_seq_file_starts_from_the_beginning(self):
        first = self.post()
        for content in ("not a number", "", "7", "7 ", "seven generation"):
            with self.subTest(content=content):
                self.accepted.clear()
                (self.home / "seq").write_text(content)
                task = self.follow()
                self.assertEqual(await self.seqs(1), [first])
                await self.stored(first)
                await self.stop(task)

    async def test_seq_of_another_store_is_not_used(self):
        first = self.post()
        second = self.post()
        self.cursor.write(Position(second, "generation-of-another-store"))
        with self.assertLogs("client", "WARNING") as logs:
            self.follow()
            self.assertEqual(await self.seqs(2), [first, second])
        await self.stored(second)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("generation-of-another-store", logs.output[0])
        self.assertNotIn(self.store.generation(), logs.output[0])

    async def test_store_that_was_replaced_is_read_from_its_first_message(self):
        self.post()
        last = self.post()
        task = self.follow()
        await self.stored(last)
        await self.stop(task)
        self.accepted.clear()

        self.replace_store()
        first = self.post(text="invented after the reset")
        self.assertLess(first, last)
        with self.assertLogs("client", "WARNING"):
            self.follow()
            self.assertEqual(await self.seqs(1), [first])
        self.assertEqual(self.accepted[0].text, "invented after the reset")
        await self.stored(first)

    async def test_old_message_of_a_new_store_is_still_skipped(self):
        self.cursor.write(Position(9, "generation-of-another-store"))
        self.post(age_ms=11 * MINUTE_MS)
        recent = self.post()
        with self.assertLogs("client", "WARNING"):
            self.follow()
            self.assertEqual(await self.seqs(1), [recent])


class Deliver(ClientCase):
    async def asyncSetUp(self):
        self.proxy = LossyProxy(self.server.server_address[1])
        self.proxied = await self.proxy.start()
        self.addAsyncCleanup(self.proxy.close)

    def outbound(self, url=None, timeout_s=WAIT, cut=lambda text: [text]):
        return Outbound(self.client(url, timeout_s=timeout_s), (MARKER,), cut)

    def links(self):
        return [
            tuple(row)
            for row in self.store.db.execute(
                "SELECT id, predecessor_id, client_key FROM outbox ORDER BY id"
            )
        ]

    async def test_answer_is_stored_once(self):
        before = clock_ms()
        reply = await self.outbound().deliver(ALLOWED, "invented answer")
        self.assertEqual((reply.chat_id, reply.items), (ALLOWED, (1,)))
        self.assertEqual(reply.ends, ("invented answer",))
        self.assertTrue(before <= made_ms(reply.key) <= clock_ms())
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])

    async def test_lost_response_followed_by_a_repeated_send_gives_one_item(self):
        self.proxy.lose = 1
        reply = await self.outbound(self.proxied).deliver(ALLOWED, "invented answer")
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])
        self.assertEqual(reply.items, (1,))

    async def test_long_answer_is_stored_in_one_request_as_linked_pieces(self):
        outbound = self.outbound(self.proxied, cut=str.split)
        reply = await outbound.deliver(ALLOWED, "first secon third")
        self.assertEqual(self.proxy.requests, 1)
        self.assertEqual(
            self.outbox(), [(ALLOWED, "first"), (ALLOWED, "secon"), (ALLOWED, "third")]
        )
        key = reply.key
        self.assertEqual(self.links(), [(1, None, key), (2, 1, key), (3, 2, key)])
        self.assertEqual(reply.items, (1, 2, 3))
        self.assertEqual(reply.ends, ("first", "secon", "third"))

    async def test_long_answer_whose_response_was_lost_is_stored_once(self):
        self.proxy.lose = 1
        await self.outbound(self.proxied, cut=str.split).deliver(ALLOWED, "first secon")
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(self.outbox(), [(ALLOWED, "first"), (ALLOWED, "secon")])

    async def test_two_equal_pieces_of_an_answer_are_two_items(self):
        await self.outbound(cut=str.split).deliver(ALLOWED, "again again")
        self.assertEqual(self.outbox(), [(ALLOWED, "again")] * 2)

    async def test_answer_with_a_piece_that_is_refused_is_stored_in_no_part(self):
        outbound = self.outbound(cut=lambda text: ["first", "", "third"])
        with self.assertRaises(Refused) as refused:
            await outbound.deliver(ALLOWED, "first third")
        self.assertEqual(refused.exception.error, "invalid_request")
        self.assertEqual(self.outbox(), [])

    async def test_answer_to_an_alias_is_stored_once_for_its_chat(self):
        self.post()
        self.store.set_alias(ALLOWED, "invented-alias")
        self.proxy.lose = 1
        outbound = self.outbound(self.proxied)
        reply = await outbound.deliver("invented-alias", "invented answer")
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])
        self.assertEqual((reply.chat_id, reply.items), (ALLOWED, (1,)))

    async def test_two_answers_with_the_same_text_are_two_items(self):
        outbound = self.outbound()
        await outbound.deliver(ALLOWED, "invented answer")
        await outbound.deliver(ALLOWED, "invented answer")
        self.assertEqual(len(self.outbox()), 2)

    async def test_unreachable_adapter_is_asked_twice(self):
        self.proxy.lose = 2
        with self.assertRaises(Unreachable):
            await self.outbound(self.proxied).deliver(ALLOWED, "invented answer")
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(len(self.outbox()), 1)

    async def test_adapter_that_is_down_is_unreachable(self):
        outbound = self.outbound(f"http://127.0.0.1:{free_port()}")
        with self.assertRaises(Unreachable):
            await outbound.deliver(ALLOWED, "invented answer")

    async def test_adapter_that_does_not_answer_in_time_is_unreachable(self):
        async def hold(reader, writer):
            await reader.read()
            writer.close()

        silent = await asyncio.start_server(hold, "127.0.0.1", 0)
        self.addAsyncCleanup(silent.wait_closed)
        self.addCleanup(silent.close)
        port = silent.sockets[0].getsockname()[1]
        outbound = self.outbound(f"http://127.0.0.1:{port}", timeout_s=0.05)
        with self.assertRaises(Unreachable):
            await outbound.deliver(ALLOWED, "invented answer")

    async def test_chat_that_is_not_allowed_is_refused_and_not_repeated(self):
        with self.assertRaises(Refused) as refused:
            await self.outbound(self.proxied).deliver(DENIED, "invented answer")
        self.assertEqual(refused.exception.error, "chat_not_allowed")
        self.assertEqual(self.proxy.requests, 1)
        self.assertEqual(self.outbox(), [])


class SentAgain(ClientCase):
    async def asyncSetUp(self):
        self.proxy = LossyProxy(self.server.server_address[1])
        self.outbound = Outbound(self.client(await self.proxy.start()), (MARKER,))
        self.addAsyncCleanup(self.proxy.close)

    async def unanswered(self, text="invented answer", lose=2):
        self.proxy.lose = lose
        with self.assertRaises(Unreachable):
            await self.outbound.deliver(ALLOWED, text)

    async def test_marked_copy_of_an_unanswered_text_is_the_same_item(self):
        await self.unanswered()
        for _ in range(2):
            await self.unanswered(MARKER + "invented answer")
        reply = await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        self.assertEqual(reply.items, (1,))
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])

    async def test_marked_copy_arrives_unmarked_when_the_first_never_did(self):
        reachable, self.outbound.client.url = (
            self.outbound.client.url,
            (f"http://127.0.0.1:{free_port()}"),
        )
        await self.unanswered(lose=0)
        self.assertEqual(self.outbox(), [])
        self.outbound.client.url = reachable
        await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])

    async def test_marked_copy_of_a_long_text_adds_no_item(self):
        self.outbound = Outbound(self.outbound.client, (MARKER,), str.split)
        pieces = [(ALLOWED, "first"), (ALLOWED, "secon"), (ALLOWED, "third")]
        await self.unanswered("first secon third")
        self.assertEqual(self.outbox(), pieces)
        reply = await self.outbound.deliver(ALLOWED, MARKER + "first secon third")
        self.assertEqual(self.outbox(), pieces)
        self.assertEqual(reply.items, (1, 2, 3))

    async def test_marked_text_that_no_send_left_unanswered_is_sent_as_it_is(self):
        await self.outbound.deliver(ALLOWED, "invented answer")
        await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        self.assertEqual(
            self.outbox(),
            [(ALLOWED, "invented answer"), (ALLOWED, MARKER + "invented answer")],
        )

    async def test_unmarked_text_is_a_new_item_also_after_an_unanswered_one(self):
        await self.unanswered()
        await self.outbound.deliver(ALLOWED, "invented answer")
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")] * 2)

    async def test_unanswered_text_of_another_chat_is_not_the_same_item(self):
        self.allow(DENIED)
        await self.unanswered()
        await self.outbound.deliver(DENIED, MARKER + "invented answer")
        self.assertEqual(
            self.outbox(),
            [(ALLOWED, "invented answer"), (DENIED, MARKER + "invented answer")],
        )

    async def test_answered_copy_is_forgotten(self):
        await self.unanswered()
        await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        self.assertEqual(
            self.outbox(),
            [(ALLOWED, "invented answer"), (ALLOWED, MARKER + "invented answer")],
        )


class OtherStore(ClientCase):
    async def asyncSetUp(self):
        self.proxy = LossyProxy(self.server.server_address[1])
        self.outbound = Outbound(self.client(await self.proxy.start()), (MARKER,))
        self.addAsyncCleanup(self.proxy.close)

    async def refused(self, text, store=""):
        with self.assertRaises(Refused) as refused:
            await self.outbound.deliver(ALLOWED, text, store)
        return refused.exception.status, refused.exception.error

    async def test_reply_for_a_store_that_was_replaced_is_refused_and_not_kept(self):
        store = self.store.generation()
        self.replace_store()
        for text in ("invented answer", MARKER + "invented answer"):
            self.assertEqual(await self.refused(text, store), (412, "store_replaced"))
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(self.outbox(), [])

    async def test_repeat_that_finds_a_new_store_leaves_the_outcome_open(self):
        client = self.outbound.client
        reply = client.reply

        async def lose_response_and_store(*request):
            client.reply = reply
            await reply(*request)
            self.replace_store()
            raise Unreachable("invented")

        client.reply = lose_response_and_store
        with self.assertRaises(Unreachable):
            await self.outbound.deliver(ALLOWED, "invented reminder")
        self.assertEqual(
            await self.refused(MARKER + "invented reminder"), (412, "store_replaced")
        )
        self.assertEqual(self.outbox(), [])

    async def test_text_that_answers_nothing_is_for_the_store_that_is_there(self):
        self.replace_store()
        await self.outbound.deliver(ALLOWED, "invented reminder")
        self.assertEqual(self.outbox(), [(ALLOWED, "invented reminder")])

    async def test_copy_of_a_text_of_an_earlier_run_does_not_reach_a_new_store(self):
        self.outbound = Outbound(
            self.outbound.client, (MARKER,), earlier_store=self.store.generation()
        )
        await self.outbound.deliver(ALLOWED, MARKER + "invented answer")
        self.assertEqual(self.outbox(), [(ALLOWED, MARKER + "invented answer")])
        self.replace_store()
        for _ in range(2):
            self.assertEqual(
                await self.refused(MARKER + "invented answer"), (412, "store_replaced")
            )
        self.assertEqual(self.outbox(), [])

    async def test_copy_of_an_unanswered_reply_does_not_reach_a_new_store(self):
        self.proxy.lose = 2
        with self.assertRaises(Unreachable):
            await self.outbound.deliver(ALLOWED, "invented answer")
        self.assertEqual(self.outbox(), [(ALLOWED, "invented answer")])
        self.replace_store()
        for _ in range(3):
            self.assertEqual(
                await self.refused(MARKER + "invented answer"), (412, "store_replaced")
            )
        self.assertEqual(self.outbox(), [])


class Shelved(unittest.TestCase):
    def test_newest_values_outlive_the_plugin_that_put_them(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(Shelf(folder / "invented", 2).read(), {})
        for key in ("first", "second", "first", "third"):
            Shelf(folder / "invented", 2).put(key, {"said": key})
        self.assertEqual((folder / "invented").stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            Shelf(folder / "invented", 2).read(),
            {"first": {"said": "first"}, "third": {"said": "third"}},
        )

    def test_damaged_file_counts_as_empty_until_the_next_value(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "invented"
        for damaged in ("", "{", "[]", "null", '"a"'):
            with self.subTest(damaged=damaged):
                path.write_text(damaged)
                self.assertEqual(Shelf(path, 2).read(), {})
                Shelf(path, 2).put("first", 1)
                self.assertEqual(Shelf(path, 2).read(), {"first": 1})


class Ends(ClientCase):
    def setUp(self):
        super().setUp()
        self.post()
        self.outbound = Outbound(self.client(), (MARKER,), str.split, str.upper)
        self.folder = self.home / "replies"
        self.replies = Replies(self.folder, self.client())

    async def reply(self, *results, text="first secon third", chat_id=ALLOWED):
        reply = await self.outbound.deliver(chat_id, text)
        self.replies.note(reply)
        self.leave(*results)
        return reply

    async def lost(self, chat_id=ALLOWED):
        return await asyncio.to_thread(
            self.replies.lost, chat_id, self.store.generation()
        )

    def kept(self):
        return sorted(path.name for path in self.folder.iterdir())

    async def test_reply_that_left_whole_is_forgotten(self):
        await self.reply(Executed(), Executed(), Executed())
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])

    async def test_reply_whose_first_piece_failed_did_not_arrive(self):
        reply = await self.reply(Failed("invented_reason"))
        self.assertEqual(
            await self.lost(), [Lost(reply, 0, "failed", "invented_reason")]
        )
        self.assertEqual(reply.ends, ("FIRST", "SECON", "THIRD"))

    async def test_reply_whose_second_piece_failed_arrived_up_to_the_first(self):
        reply = await self.reply(Executed(), Failed("invented_reason"), Executed())
        self.assertEqual(
            await self.lost(), [Lost(reply, 1, "failed", "invented_reason")]
        )

    async def test_reply_whose_last_piece_failed_arrived_up_to_the_one_before(self):
        reply = await self.reply(Executed(), Executed(), Failed("invented_reason"))
        self.assertEqual(
            await self.lost(), [Lost(reply, 2, "failed", "invented_reason")]
        )

    async def test_reply_with_a_piece_of_unknown_outcome_is_not_known(self):
        for results, arrived in (
            ((Unknown(),), 0),
            ((Executed(), Unknown()), 1),
            ((Executed(), Executed(), Unknown()), 2),
        ):
            with self.subTest(arrived=arrived):
                reply = await self.reply(*results)
                self.assertEqual(
                    await self.lost(), [Lost(reply, arrived, "unknown", None)]
                )
                self.replies.forget(one.reply for one in await self.lost())

    async def test_reply_that_waited_too_long_tells_the_reason_of_the_service(self):
        reply = await self.reply(Executed())
        expire(self.store, clock_ms() + 3_600_000)
        self.assertEqual(await self.lost(), [Lost(reply, 1, "failed", "expired")])

    async def test_reply_whose_pieces_wait_is_kept_and_found_when_one_failed(self):
        reply = await self.reply(Executed())
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [reply.key])
        with self.store.transaction() as db:
            db.execute("UPDATE outbox SET state = 'sending' WHERE id = 2")
        self.assertEqual(await self.lost(), [])
        with self.store.transaction() as db:
            db.execute("UPDATE outbox SET state = 'queued' WHERE id = 2")
        self.leave(Failed("invented_reason"))
        self.assertEqual(
            await self.lost(), [Lost(reply, 1, "failed", "invented_reason")]
        )

    async def test_reply_is_found_until_it_was_told_and_never_after(self):
        await self.reply(Failed("invented_reason"))
        found = await self.lost()
        self.assertEqual(await self.lost(), found)
        self.replies.forget(one.reply for one in found)
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])

    async def test_replies_of_a_chat_are_found_in_their_order(self):
        self.allow(DENIED)
        self.post(DENIED)
        first = await self.reply(Failed("invented_reason"), text="first")
        await self.reply(Failed("invented_reason"), text="else", chat_id=DENIED)
        whole = await self.reply(Executed(), text="whole")
        last = await self.reply(Executed(), Unknown(), text="last reply")
        self.assertEqual(
            await self.lost(),
            [
                Lost(first, 0, "failed", "invented_reason"),
                Lost(last, 1, "unknown", None),
            ],
        )
        self.assertNotIn(whole.key, self.kept())

    async def test_reply_outlives_the_plugin_that_noted_it(self):
        reply = await self.reply(Failed("invented_reason"))
        self.replies = Replies(self.folder, self.client())
        self.assertEqual(
            await self.lost(), [Lost(reply, 0, "failed", "invented_reason")]
        )

    async def test_reply_of_a_store_that_was_replaced_is_forgotten(self):
        await self.reply(Failed("invented_reason"))
        self.replace_store()
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])

    async def test_item_of_a_new_store_is_not_taken_for_the_one_of_the_old(self):
        await self.reply(Failed("invented_reason"), text="first")
        self.replace_store()
        self.post()
        await self.outbound.deliver(ALLOWED, "other")
        self.leave(Failed("invented_reason"))
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])

    async def test_adapter_that_is_down_tells_nothing_and_loses_no_reply(self):
        reply = await self.reply(Failed("invented_reason"))
        down = Replies(self.folder, self.client(f"http://127.0.0.1:{free_port()}"))
        with self.assertLogs("client", "WARNING"):
            lost = await asyncio.to_thread(down.lost, ALLOWED, self.store.generation())
        self.assertEqual(lost, [])
        self.assertEqual(self.kept(), [reply.key])

    async def test_chat_keeps_its_last_ten_replies(self):
        replies = [await self.reply(text=f"reply-{place}") for place in range(12)]
        self.assertEqual(self.kept(), sorted(reply.key for reply in replies[2:]))

    async def test_reply_of_more_than_a_week_ago_is_dropped_at_the_start(self):
        reply = await self.reply(Failed("invented_reason"))
        week_ms = 7 * 24 * 60 * 60 * 1000
        old = Reply(f"{clock_ms() - week_ms - 1:013}-old", ALLOWED, (1,), ("END",))
        self.replies.note(old)
        (self.folder / f"{reply.key}.partial").write_text("{")
        self.replies = Replies(self.folder, self.client())
        self.assertEqual(self.kept(), [reply.key])

    async def test_file_that_is_no_reply_is_passed_over(self):
        reply = await self.reply(Failed("invented_reason"))
        (self.folder / f"{clock_ms():013}-broken").write_text("{")
        self.assertEqual(
            await self.lost(), [Lost(reply, 0, "failed", "invented_reason")]
        )


class SendFile(ClientCase):
    app = SHARING
    max_sent = 1000

    async def asyncSetUp(self):
        self.post()
        self.proxy = LossyProxy(self.server.server_address[1])
        self.proxied = await self.proxy.start()
        self.addAsyncCleanup(self.proxy.close)
        self.folder = self.home / "replies"
        self.replies = Replies(self.folder, self.client())

    async def send(self, *results, name="report.pdf", data=JPEG, url=None, store=""):
        path = self.home / "made"
        path.write_bytes(data)
        outbound = Outbound(self.client(url))
        sent = await outbound.deliver_file(ALLOWED, path, name, store)
        self.replies.note(sent)
        self.leave_files(*results)
        return sent

    async def lost(self):
        return await asyncio.to_thread(
            self.replies.lost, ALLOWED, self.store.generation()
        )

    def kept(self):
        return [path.name for path in self.folder.iterdir()]

    async def test_file_is_queued_with_its_name_and_its_bytes(self):
        for item, name in enumerate(("report.pdf", "사진 1&2=a+b.png"), 1):
            with self.subTest(name=name):
                sent = await self.send(name=name)
                self.assertEqual(
                    (sent.chat_id, sent.store, sent.name, sent.item),
                    (ALLOWED, self.store.generation(), name, item),
                )
                self.assertEqual(self.queued_files()[-1], (ALLOWED, name, JPEG))

    async def test_lost_response_adds_no_second_item(self):
        self.proxy.lose = 1
        sent = await self.send(url=self.proxied)
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(sent.item, 1)
        self.assertEqual(self.queued_files(), [(ALLOWED, "report.pdf", JPEG)])

    async def test_file_without_an_answer_may_have_arrived(self):
        self.proxy.lose = 2
        sent = await self.send(url=self.proxied)
        self.assertEqual(sent.item, Ended("unknown"))
        self.assertEqual(self.proxy.requests, 2)
        self.assertEqual(len(self.queued_files()), 1)
        self.assertEqual(await self.lost(), [Lost(sent, 0, "unknown", None)])

    async def test_refused_file_tells_the_reason_of_the_service_until_it_was_told(self):
        for reason, name, data in (
            ("too_large", "report.pdf", bytes(3 * 1024 * 1024)),
            ("unsupported_type", "invented.apk", JPEG),
            ("invalid_request", "report.pdf", b""),
        ):
            with self.subTest(reason=reason):
                sent = await self.send(name=name, data=data)
                self.assertEqual(sent.item, Ended("failed", reason))
                self.replies = Replies(self.folder, self.client())
                lost = [Lost(sent, 0, "failed", reason)]
                self.assertEqual(await self.lost(), lost)
                self.assertEqual(await self.lost(), lost)
                self.replies.forget([sent])
                self.assertEqual(await self.lost(), [])
        self.assertEqual(self.queued_files(), [])

    async def test_file_that_cannot_be_read_did_not_arrive(self):
        missing = self.home / "missing.pdf"
        outbound = Outbound(self.client())
        sent = await outbound.deliver_file(ALLOWED, missing, missing.name)
        self.assertEqual(sent.item, Ended("failed", "unreadable"))

    async def test_file_tells_what_became_of_its_item(self):
        for result, state, reason in (
            (Failed("invented_reason"), "failed", "invented_reason"),
            (EndsUnsent("screen_in_use"), "failed", "screen_in_use"),
            (Unknown(), "unknown", None),
        ):
            with self.subTest(result=result):
                sent = await self.send(result)
                self.assertEqual(await self.lost(), [Lost(sent, 0, state, reason)])
                self.replies.forget([sent])

    async def test_file_that_arrived_is_forgotten_and_one_that_waits_is_kept(self):
        sent = await self.send()
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [sent.key])
        self.leave_files(Executed())
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])

    async def test_file_of_a_store_that_was_replaced_is_not_sent_and_not_told(self):
        await self.send(name="invented.apk")
        store = self.store.generation()
        self.replace_store()
        sent = await self.send(store=store)
        self.assertEqual(sent.item, Ended("failed", "store_replaced"))
        self.assertEqual(self.queued_files(), [])
        self.assertEqual(await self.lost(), [])
        self.assertEqual(self.kept(), [])


class SendFileToAnAppWithoutFiles(ClientCase):
    async def test_file_is_refused_with_the_reason_also_when_it_is_large(self):
        path = self.home / "made"
        path.write_bytes(bytes(3 * 1024 * 1024))
        sent = await Outbound(self.client()).deliver_file(ALLOWED, path, "a.png")
        self.assertIsInstance(sent, SentFile)
        self.assertEqual(sent.item, Ended("failed", "no_files"))


class Fetch(ClientCase):
    async def test_file_is_fetched_by_its_id(self):
        self.post()
        kept = self.keep(JPEG)
        self.assertEqual(await self.client().file(kept), JPEG)

    async def test_file_of_a_chat_that_is_not_allowed_is_refused(self):
        kept = self.keep(JPEG, chat_id=DENIED)
        with self.assertRaises(Refused) as refused:
            await self.client().file(kept)
        self.assertEqual(
            (refused.exception.status, refused.exception.error), (404, "not_found")
        )

    async def test_adapter_that_is_down_is_unreachable(self):
        with self.assertRaises(Unreachable):
            await self.client(f"http://127.0.0.1:{free_port()}").file(1)


class ChatInfo(ClientCase):
    async def test_known_chat_has_a_name_and_a_kind(self):
        self.post(is_group=True)
        chat = await self.client().chat(ALLOWED)
        self.assertEqual(
            (chat.name, chat.chat_kind), (f"Invented Chat {ALLOWED}", "group")
        )

    async def test_chat_is_found_by_its_alias(self):
        self.post()
        self.store.set_alias(ALLOWED, "invented-alias")
        chat = await self.client().chat("invented-alias")
        self.assertEqual(
            (chat.chat_id, chat.name, chat.chat_kind),
            (ALLOWED, f"Invented Chat {ALLOWED}", "direct"),
        )

    async def test_chat_that_is_not_allowed_is_not_found(self):
        self.post(DENIED)
        self.assertIsNone(await self.client().chat(DENIED))
