import asyncio
import contextlib
import hashlib
import http.client
import json
import logging
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from types import MappingProxyType
from unittest import mock

from invented import (
    APP,
    ID,
    NOT_CONNECTED,
    REJECTED,
    RIGHTS,
    SESSION_ENDED,
    ingest,
    picture,
    posted,
    ready,
    rights,
    unready,
)

from puppetroid.adapter.chat import service
from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.channel import Link
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import (
    FailureReason,
    Kept,
    Missing,
    NotKept,
    Read,
    Rights,
    Send,
    State,
)
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.outbox import Sender, clock_ms, enqueue, item
from puppetroid.adapter.chat.payload import File, Text
from puppetroid.adapter.chat.service import Limits, Service, Wake
from puppetroid.adapter.chat.status import Board, Down, Status, Up
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.request import PIECE
from puppetroid.adapter.testing import SILENT, FakeOwner

WAIT = 5
SESSION = "invented-session"
STARTED_MS = 1
PRIVATE = ("invented text", "Invented", "1001", "1009", "2002", "3001", "3002")
PRIVATE += ("invented-media", "content://")
NOT_KEPT = "a file of a message was not kept: "


class ServiceCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = root / "db"
        self.files = Files(root / "files")
        self.bodies = Files(root / "outgoing")
        self.store = Store(self.database, SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(rights("first"))
        self.store.assign("2002", "first")
        self.owner = FakeOwner("invented", RIGHTS, root / "owner.sock")
        await self.owner.start()
        self.addAsyncCleanup(self.owner.stop)
        self.feed = Feed()
        self.wake = Wake()
        self.board = Board(Status(Down(STARTED_MS)))
        quiet = logging.NullHandler()
        logging.getLogger("puppetroid.adapter").addHandler(quiet)
        self.addCleanup(logging.getLogger("puppetroid.adapter").removeHandler, quiet)

    def service(
        self,
        adapter="invented",
        limits=None,
        retry_s=0.01,
        sends_per_minute=None,
        app=APP,
    ):
        link = Link(self.owner.path, adapter, retry_s)
        return Service(
            self.database,
            app,
            link,
            self.feed,
            self.wake,
            self.board,
            self.files,
            self.bodies,
            limits or Limits(),
            sends_per_minute,
        )

    def serve(self, *given, **named):
        task = asyncio.create_task(self.service(*given, **named).run())

        async def stop():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        self.addAsyncCleanup(stop)
        return task

    async def eventually(self, check):
        async with asyncio.timeout(WAIT):
            while not check():
                await asyncio.sleep(0.002)

    async def subscribed(self, times=1):
        await self.eventually(lambda: self.owner.subscriptions == times)

    def message_ids(self, chat_id="2002"):
        return [stored.message.message_id for stored in self.store.messages(chat_id)]

    def answer(self, text, client_key, chat_id="2002"):
        queued = enqueue(
            self.store, "first", chat_id, Text(text), client_key, clock_ms(), 60_000
        )
        self.wake.set()
        return queued

    def shown(self, queued):
        found = item(self.store, "first", queued.id, clock_ms())
        assert found is not None
        return found.state, found.reason

    async def live(self, seq=1, message_id=3001, chat_id="2002"):
        self.store.allow(chat_id)
        self.store.assign(chat_id, "first")
        self.owner.post(posted(seq, message_id, chat_id))
        await self.eventually(lambda: (SESSION, seq) in self.owner.acks)


class Start(ServiceCase):
    async def test_it_waits_for_the_phone_before_it_subscribes(self):
        self.serve()
        await self.subscribed()
        self.assertEqual(
            self.owner.ops,
            ["hello", "device.wait_ready", "health.report", "notifications.subscribe"],
        )

    async def test_it_tries_again_while_the_owner_refuses_it(self):
        self.serve(adapter="another")
        await self.eventually(lambda: self.owner.ops.count("hello") >= 3)
        self.assertEqual(set(self.owner.ops), {"hello"})
        self.owner.adapter = "another"
        await self.subscribed()

    async def test_it_tries_again_while_the_socket_is_missing(self):
        await self.owner.stop()
        self.serve()
        await asyncio.sleep(0.05)
        await self.owner.start()
        await self.subscribed()


class Receive(ServiceCase):
    async def test_event_is_stored_before_it_is_acknowledged(self):
        at_ack = []

        def on_ack(session, seq):
            other = Store(self.database, SCHEMA)
            at_ack.append((seq, [s.message.message_id for s in other.messages("2002")]))
            other.close()

        self.owner.on_ack = on_ack
        self.serve()
        self.owner.post(posted(1, 3001))
        self.owner.post(posted(2, 3002))
        await self.eventually(lambda: len(self.owner.acks) == 2)
        self.assertEqual(at_ack, [(1, ["3001"]), (2, ["3001", "3002"])])
        self.assertEqual(self.owner.acks, [(SESSION, 1), (SESSION, 2)])
        self.assertEqual(self.owner.unacknowledged, [])

    async def test_summary_without_a_tag_is_acknowledged(self):
        self.serve()
        self.owner.post(posted(1, 3001) | {"extras": {}})
        await self.eventually(lambda: self.owner.acks == [(SESSION, 1)])
        self.assertEqual(self.store.chats(), [])

    async def test_stored_message_reaches_the_feed(self):
        self.serve()
        self.owner.post(posted(1, 3001))
        await asyncio.to_thread(self.feed.wait_past, 0, WAIT)
        self.assertEqual([s.seq for s in self.store.messages("2002")], [1])
        self.assertTrue(self.feed.wait_past(0, 0))
        self.assertFalse(self.feed.wait_past(1, 0))

    async def test_removed_notification_can_still_be_answered(self):
        self.serve()
        await self.live()
        self.owner.tell(
            {
                "event": "removed",
                "session": SESSION,
                "key": "invented-key-2002",
                "reason": "app",
            }
        )
        await self.live(2, 3002, "2003")
        (chat,) = [c for c in self.store.allowed_chats("first") if c.chat_id == "2002"]
        self.assertTrue(chat.can_reply)
        first = self.answer("invented first", "key-1")
        second = self.answer("invented second", "key-2")
        await self.eventually(lambda: self.shown(second)[0] is State.EXECUTED)
        self.assertEqual(self.shown(first), (State.EXECUTED, None))
        self.assertEqual(
            [(reply["key"], reply["text"]) for reply in self.owner.replies],
            [
                ("invented-key-2002", "invented first"),
                ("invented-key-2002", "invented second"),
            ],
        )


class Pictures(ServiceCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.store.allow("2002")

    def post(
        self,
        seq,
        pictures,
        chat_id="2002",
        account_id="1001",
        mime="image/jpeg",
        senders=MappingProxyType({}),
    ):
        event = posted(seq, 0, chat_id, account_id=account_id)
        entry = event["messages"].pop()
        held = {}
        for message_id, data in pictures.items():
            media = f"invented-media-{seq}-{message_id}"
            if isinstance(data, bytes):
                held[media] = data
                data = ready(media, data, mime)
            sender_key = senders.get(message_id, entry["sender_key"])
            said = {"extras": {ID: message_id}, "sender_key": sender_key}
            event["messages"].append(entry | said | {"media": data})
        self.owner.hold(event, held)
        self.owner.post(event)
        return event

    async def acked(self, seq):
        await self.eventually(lambda: (SESSION, seq) in self.owner.acks)

    def stored(self, chat_id="2002"):
        return {
            stored.message.message_id: [file.file for file in stored.files]
            for stored in self.store.messages(chat_id)
        }

    def on_disk(self):
        if not self.files.directory.exists():
            return {}
        return {path.name: path.read_bytes() for path in self.files.directory.iterdir()}

    def kept(self, data, mime="image/jpeg"):
        return Kept(hashlib.sha256(data).hexdigest(), mime, len(data))

    async def test_picture_is_kept_before_its_event_is_acknowledged(self):
        large = picture(2 * PIECE + 1)
        at_ack = []

        def on_ack(session, seq):
            other = Store(self.database, SCHEMA)
            said = other.messages("2002")
            files = [[file.file for file in s.files] for s in said]
            at_ack.append((files, self.on_disk()))
            other.close()

        self.owner.on_ack = on_ack
        self.serve()
        self.post(1, {3001: large})
        await self.acked(1)
        kept = self.kept(large)
        self.assertEqual(at_ack, [([[kept]], {kept.sha256: large})])
        self.assertEqual(
            [offset for _, offset in self.owner.reads], [0, PIECE, 2 * PIECE]
        )
        self.assertEqual(self.owner.held, {})
        self.assertTrue(self.feed.wait_past(0, 0))

    async def test_message_without_media_has_no_file(self):
        self.serve()
        self.post(1, {3001: None})
        await self.acked(1)
        self.assertEqual((self.stored(), self.on_disk()), ({"3001": []}, {}))

    async def test_message_whose_picture_cannot_be_read_is_stored_and_says_why(self):
        self.serve()
        event = self.post(1, {3001: picture(), 3002: picture(fill=1), 3003: None})
        gone, wrong, _ = (entry["media"] for entry in event["messages"])
        del self.owner.held[SESSION, 1, gone["id"]]
        self.owner.held[SESSION, 1, wrong["id"]] = picture(fill=2)
        self.post(2, {3004: unready("unreadable"), 3005: unready("too_large")})
        await self.acked(2)
        self.assertEqual(
            self.stored(),
            {
                "3001": [NotKept(Missing.GONE, "image/jpeg", 64)],
                "3002": [NotKept(Missing.MISMATCH, "image/jpeg", 64)],
                "3003": [],
                "3004": [NotKept(Missing.UNREADABLE, "image/")],
                "3005": [NotKept(Missing.TOO_LARGE, "image/")],
            },
        )
        self.assertEqual(self.on_disk(), {})
        self.assertEqual(self.owner.acks, [(SESSION, 1), (SESSION, 2)])

    async def test_picture_that_comes_again_is_read_once(self):
        one, two = picture(), picture(fill=1)
        self.serve()
        self.post(1, {3001: one})
        self.post(2, {3001: one, 3002: two})
        self.post(3, {3001: one, 3002: two, 3003: one}, chat_id="2002")
        await self.acked(3)
        self.assertEqual(
            [media for media, _ in self.owner.reads],
            ["invented-media-1-3001", "invented-media-2-3002"],
        )
        kept = self.kept(one)
        self.assertEqual(
            self.stored(), {"3001": [kept], "3002": [self.kept(two)], "3003": [kept]}
        )
        self.assertEqual(set(self.on_disk()), {kept.sha256, self.kept(two).sha256})

    async def test_same_picture_twice_in_one_notification_is_read_once(self):
        self.serve()
        self.post(1, {3001: picture(), 3002: picture()})
        await self.acked(1)
        self.assertEqual(len(self.owner.reads), 1)
        self.assertEqual(self.stored()["3001"], self.stored()["3002"])

    async def test_picture_over_the_file_limit_is_not_read(self):
        self.serve(limits=Limits(max_file=100, max_total=1000))
        self.post(1, {3001: picture(101), 3002: picture(100)})
        await self.acked(1)
        self.assertEqual(
            self.stored(),
            {
                "3001": [NotKept(Missing.TOO_LARGE, "image/jpeg", 101)],
                "3002": [self.kept(picture(100))],
            },
        )
        self.assertEqual([offset for _, offset in self.owner.reads], [0])

    async def test_oldest_picture_goes_when_the_total_is_passed(self):
        old, middle, new = (picture(40, fill) for fill in range(3))
        self.serve(limits=Limits(max_file=100, max_total=100))
        self.post(1, {3001: old})
        self.post(2, {3002: middle})
        self.post(3, {3003: new})
        await self.acked(3)
        self.assertEqual(
            self.stored(),
            {
                "3001": [NotKept(Missing.EVICTED, "image/jpeg", 40)],
                "3002": [self.kept(middle)],
                "3003": [self.kept(new)],
            },
        )
        self.assertEqual(
            self.on_disk(),
            {self.kept(middle).sha256: middle, self.kept(new).sha256: new},
        )

    async def test_link_lost_during_a_read_keeps_the_event_for_the_next_link(self):
        large = picture(2 * PIECE)
        lost = []

        def lose_the_second_piece(media, offset):
            if offset and not lost:
                lost.append((self.stored(), self.on_disk(), list(self.owner.acks)))
                self.owner.hang_up()

        self.owner.on_read = lose_the_second_piece
        self.serve()
        self.post(1, {3001: large})
        await self.acked(1)
        self.assertEqual(lost, [({}, {}, [])])
        self.assertEqual(self.owner.subscriptions, 2)
        kept = self.kept(large)
        self.assertEqual(self.stored(), {"3001": [kept]})
        self.assertEqual(self.on_disk(), {kept.sha256: large})
        self.assertEqual([s.seq for s in self.store.messages("2002")], [1])

    async def test_event_after_a_lost_read_waits_for_the_next_link_too(self):
        self.serve()
        await self.live()
        data = picture()
        first = posted(2, 3002, media=ready("invented-media", data))
        second = posted(3, 3003)
        lost = {"event": "dropped", "session": SESSION, "seq": 2, "count": 1}
        self.owner.hold(first, {"invented-media": data})
        self.owner.unacknowledged += [lost, first, second]

        def cut(media, offset):
            self.owner.on_read = lambda media, offset: None
            self.owner.hang_up()

        self.owner.on_read = cut
        self.owner.tell(first)
        self.owner.tell(second)
        await self.eventually(lambda: (SESSION, 3) in self.owner.acks)
        await self.eventually(lambda: len(self.message_ids()) == 3)
        self.assertEqual(self.stored()["3002"], [self.kept(data)])
        acked = list(dict.fromkeys(seq for _, seq in self.owner.acks))
        self.assertEqual(acked, [1, 2, 3])

    async def test_read_without_an_answer_ends_and_the_message_is_stored(self):
        self.owner.answers_reads = False
        self.serve(limits=Limits(read_s=0.05))
        self.post(1, {3001: picture()})
        self.post(2, {3002: None})
        await self.acked(2)
        self.assertEqual(
            self.stored(),
            {"3001": [NotKept(Missing.TIMEOUT, "image/jpeg", 64)], "3002": []},
        )

    async def test_picture_of_a_chat_that_is_not_allowed_is_not_read(self):
        self.serve()
        self.post(1, {4001: picture()}, chat_id="2003")
        await self.acked(1)
        self.assertEqual(
            self.stored("2003"),
            {"4001": [NotKept(Missing.CHAT_NOT_ALLOWED, "image/jpeg", 64)]},
        )
        self.assertEqual((self.owner.reads, self.on_disk()), ([], {}))

    async def test_picture_of_a_chat_without_a_client_is_not_read(self):
        self.store.allow("2003")
        self.serve()
        self.post(1, {4001: picture()}, chat_id="2003")
        await self.acked(1)
        self.assertEqual(
            self.stored("2003"),
            {"4001": [NotKept(Missing.CHAT_NOT_ALLOWED, "image/jpeg", 64)]},
        )
        self.assertEqual((self.owner.reads, self.on_disk()), ([], {}))

    async def test_picture_of_a_chat_with_only_a_reader_is_read(self):
        self.store.allow("2003")
        self.store.add_reader("2003", "first")
        self.serve()
        picked = picture()
        self.post(1, {4001: picked}, chat_id="2003")
        await self.acked(1)
        self.assertEqual(list(self.on_disk().values()), [picked])

    async def test_first_picture_of_a_new_chat_is_read_for_who_reads_any(self):
        self.store.declare({"first": Rights(Send.NONE, Read.ANY)})
        self.serve()
        picked = picture()
        self.post(1, {4001: picked}, chat_id="2003")
        await self.acked(1)
        self.assertEqual(list(self.on_disk().values()), [picked])
        self.store.deny("2004")
        self.post(2, {5001: picture(fill=1)}, chat_id="2004")
        await self.acked(2)
        self.assertEqual(list(self.on_disk().values()), [picked])

    async def test_picture_of_another_account_is_not_read(self):
        self.serve()
        self.post(1, {3001: None})
        self.post(2, {3002: picture()}, account_id="1009")
        await self.eventually(lambda: self.store.halted())
        self.post(3, {3003: picture()})
        await asyncio.sleep(0.05)
        self.assertEqual((self.owner.reads, self.on_disk()), ([], {}))
        self.assertEqual(self.stored(), {"3001": []})

    async def test_type_is_read_from_the_bytes(self):
        png = picture(signature=b"\x89PNG\r\n\x1a\n")
        self.serve()
        self.post(1, {3001: png}, mime="image/")
        self.post(2, {3002: picture(fill=1)}, mime=None)
        self.post(3, {3003: picture(fill=2)}, mime="image/png")
        await self.acked(3)
        self.assertEqual(
            self.stored(),
            {
                "3001": [self.kept(png, "image/png")],
                "3002": [self.kept(picture(fill=1), "image/jpeg")],
                "3003": [self.kept(picture(fill=2), "image/jpeg")],
            },
        )

    async def test_file_that_is_no_picture_is_recorded_and_not_kept(self):
        video = picture(signature=b"\x00\x00\x00\x18ftypmp42")
        self.serve()
        self.post(1, {3001: video}, mime="video/mp4")
        self.post(2, {3002: video}, mime="image/")
        await self.acked(2)
        self.assertEqual(
            self.stored(),
            {
                "3001": [NotKept(Missing.UNSUPPORTED_TYPE, "video/mp4", 64)],
                "3002": [NotKept(Missing.UNSUPPORTED_TYPE, "image/", 64)],
            },
        )
        self.assertEqual(
            [media for media, _ in self.owner.reads], ["invented-media-2-3002"]
        )
        self.assertEqual(self.on_disk(), {})

    async def test_start_removes_what_no_message_has_and_applies_the_total(self):
        old, new = picture(40), picture(40, fill=1)
        first = self.serve(limits=Limits(max_file=100, max_total=100))
        self.post(1, {3001: old})
        self.post(2, {3002: new})
        await self.acked(2)
        first.cancel()
        await asyncio.wait([first])
        orphan = "c" * 64
        self.files.write(orphan, (picture(),))
        (self.files.directory / f"{orphan}.partial").write_bytes(b"invented")
        self.serve(limits=Limits(max_file=50, max_total=50))
        await self.eventually(lambda: set(self.on_disk()) == {self.kept(new).sha256})
        self.assertEqual(
            self.stored(),
            {
                "3001": [NotKept(Missing.EVICTED, "image/jpeg", 40)],
                "3002": [self.kept(new)],
            },
        )


class Reconnect(ServiceCase):
    async def test_event_from_the_time_without_a_socket_is_stored_once(self):
        self.serve()
        await self.live()
        self.owner.hang_up()
        self.owner.post(posted(2, 3002))
        await self.subscribed(2)
        self.owner.post(posted(3, 3003))
        await self.eventually(lambda: (SESSION, 3) in self.owner.acks)
        self.assertEqual(self.message_ids(), ["3001", "3002", "3003"])
        self.assertEqual([s.seq for s in self.store.messages("2002")], [1, 2, 3])

    async def test_event_that_the_owner_sends_again_is_not_stored_twice(self):
        first = posted(1, 3001)
        ingest(self.store, first)
        self.owner.unacknowledged = [first, posted(2, 3002)]
        self.serve()
        await self.eventually(lambda: (SESSION, 2) in self.owner.acks)
        self.owner.unacknowledged = [first, posted(2, 3002)]
        self.owner.hang_up()
        await self.subscribed(2)
        await self.eventually(lambda: self.owner.unacknowledged == [])
        self.assertEqual(self.message_ids(), ["3001", "3002"])
        first_seq, second_seq = [s.seq for s in self.store.messages("2002")]
        self.assertEqual(first_seq, 1)
        self.assertGreater(second_seq, first_seq)

    async def test_item_in_sending_is_unknown_after_the_socket_is_lost(self):
        self.serve()
        await self.live()
        self.owner.answers = [SILENT]
        lost = self.answer("invented first", "key-1")
        behind = self.answer("invented second", "key-2")
        await self.eventually(lambda: len(self.owner.replies) == 1)
        self.assertEqual(self.shown(lost)[0], State.SENDING)
        self.owner.hang_up()
        await self.eventually(lambda: self.shown(behind)[0] is State.EXECUTED)
        self.assertEqual(self.shown(lost)[0], State.UNKNOWN)
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies],
            ["invented first", "invented second"],
        )


class Sending(ServiceCase):
    async def test_reply_that_the_owner_did_not_send_is_tried_again(self):
        self.serve()
        await self.live()
        self.owner.answers = [NOT_CONNECTED, NOT_CONNECTED]
        queued = self.answer("invented answer", "key-1")
        await self.eventually(lambda: self.shown(queued)[0] is State.EXECUTED)
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies], ["invented answer"] * 3
        )

    async def test_reply_that_a_request_queued_leaves_at_once(self):
        with mock.patch.object(service, "IDLE_S", 10 * WAIT):
            self.serve()
            await self.live()
            await asyncio.sleep(0.05)
            queued = enqueue(
                *(self.store, "first", "2002", Text("invented answer"), "key-1"),
                *(clock_ms(), 60_000),
            )
            await asyncio.to_thread(self.wake.set)
            await self.eventually(lambda: self.shown(queued)[0] is State.EXECUTED)

    async def test_new_reply_does_not_shorten_the_wait_of_one_that_was_not_sent(self):
        self.serve(retry_s=10 * WAIT)
        await self.live()
        await self.live(2, 3002, "2003")
        self.owner.answers = [NOT_CONNECTED]
        waiting = self.answer("invented first", "key-1")
        held = (State.QUEUED, "not_connected")
        await self.eventually(lambda: self.shown(waiting) == held)
        behind = self.answer("invented second", "key-2", "2003")
        await asyncio.sleep(0.05)
        self.assertEqual(self.shown(behind), (State.QUEUED, None))
        self.assertEqual(len(self.owner.replies), 1)

    async def test_reply_to_an_ended_session_waits_for_the_next_notification(self):
        self.serve()
        await self.live()
        self.owner.answers = [SESSION_ENDED]
        first = self.answer("invented first", "key-1")
        waiting = self.answer("invented second", "key-2")
        held = (State.QUEUED, "no_reply_target")
        await self.eventually(
            lambda: (self.shown(first), self.shown(waiting)) == (held, held)
        )
        self.assertEqual(len(self.owner.replies), 1)
        self.owner.post(posted(1, 3002, session="invented-newer-session"))
        await self.eventually(lambda: self.shown(waiting)[0] is State.EXECUTED)
        self.assertEqual(self.shown(first), (State.EXECUTED, None))
        self.assertEqual(
            [(reply["session"], reply["text"]) for reply in self.owner.replies],
            [
                (SESSION, "invented first"),
                ("invented-newer-session", "invented first"),
                ("invented-newer-session", "invented second"),
            ],
        )

    async def test_rejected_reply_is_final(self):
        self.serve()
        await self.live()
        self.owner.answers = [REJECTED]
        failed = self.answer("invented answer", "key-1")
        await self.eventually(lambda: self.shown(failed)[0] is State.FAILED)
        await asyncio.sleep(0.05)
        self.assertEqual(self.shown(failed), (State.FAILED, "rejected"))
        self.assertEqual(len(self.owner.replies), 1)

    async def test_reply_that_the_owner_refuses_is_final(self):
        self.serve()
        await self.live()
        self.owner.refuse = {"notifications.reply": "invented refusal"}
        failed = self.answer("invented answer", "key-1")
        await self.eventually(lambda: self.shown(failed)[0] is State.FAILED)
        self.assertEqual(self.shown(failed), (State.FAILED, "refused"))

    async def test_text_too_long_for_one_request_fails(self):
        self.serve()
        await self.live()
        failed = self.answer("x" * 300_000, "key-1")
        await self.eventually(lambda: self.shown(failed)[0] is State.FAILED)
        self.assertEqual(self.shown(failed), (State.FAILED, "too_long"))
        self.assertEqual(self.owner.replies, [])


class Bodies(ServiceCase):
    async def test_body_of_a_file_that_ended_goes_also_without_the_owner(self):
        await self.owner.stop()
        self.store.allow("2002")
        self.bodies.write("body-1", (b"invented",))
        sent = File("a.png", "a" * 64, "body-1")
        enqueue(self.store, "first", "2002", sent, "key-1", clock_ms(), 60_000)
        self.serve()
        await asyncio.sleep(0.05)
        self.assertEqual(self.bodies.names(), ["body-1"])
        self.store.deny("2002")
        await self.eventually(lambda: self.bodies.names() == [])
        await self.owner.start()

    async def test_service_ends_with_the_error_that_ended_the_sweep(self):
        error = sqlite3.OperationalError("invented failure of the store")
        with (
            mock.patch.object(service, "remove_ended", side_effect=error),
            self.assertRaises(sqlite3.OperationalError) as raised,
        ):
            async with asyncio.timeout(WAIT):
                await self.service().run()
        self.assertIs(raised.exception, error)


class Stop(ServiceCase):
    async def test_service_ends_with_the_error_that_ended_the_sender(self):
        error = sqlite3.OperationalError("invented failure of the store")
        with (
            mock.patch.object(Sender, "send_next", side_effect=error),
            self.assertRaises(sqlite3.OperationalError) as raised,
        ):
            async with asyncio.timeout(WAIT):
                await self.service().run()
        self.assertIs(raised.exception, error)
        await self.eventually(lambda: self.owner.connections == 0)

    async def test_service_that_stops_waits_for_the_reply_on_its_way(self):
        serving = self.serve()
        await self.live()
        await self.live(2, 3002, "2003")
        answered = asyncio.Event()
        self.owner.answers = [answered]
        on_its_way = self.answer("invented answer", "key-1")
        behind = self.answer("invented second", "key-2", "2003")
        await self.eventually(lambda: len(self.owner.replies) == 1)
        serving.cancel()
        await asyncio.sleep(0.05)
        self.assertFalse(serving.done())
        self.assertEqual(self.shown(on_its_way)[0], State.SENDING)
        answered.set()
        with self.assertRaises(asyncio.CancelledError):
            await serving
        self.assertEqual(self.shown(on_its_way)[0], State.EXECUTED)
        self.assertEqual(self.shown(behind), (State.QUEUED, None))
        told = item(self.store, "first", on_its_way.id, clock_ms())
        assert told is not None
        self.assertEqual(self.feed.latest(), told.seq)


class Late(unittest.TestCase):
    def test_request_that_ends_after_the_service_wakes_nobody(self):
        wake = Wake()

        async def serve():
            wake.clear()

        asyncio.run(serve())
        wake.set()


class Health(ServiceCase):
    def paths(self):
        return [finding["path"] for finding in self.owner.health or []]

    def detail(self, path):
        return next(f["detail"] for f in self.owner.health or [] if f["path"] == path)

    async def test_report_of_an_earlier_run_is_cleared(self):
        self.owner.health = [{"path": "parse", "detail": "invented"}]
        self.serve()
        await self.subscribed()
        self.assertEqual(self.owner.health, [])

    async def test_parse_failures_are_reported_as_a_count(self):
        self.serve()
        self.owner.post(posted(1, None))
        await self.eventually(lambda: self.paths() == ["parse"])
        self.assertIn("1 notification", self.detail("parse"))
        self.assertIn("no_message_id", self.detail("parse"))
        self.owner.post(posted(2, None))
        await self.eventually(lambda: "2 notification" in self.detail("parse"))
        self.assertEqual(self.owner.acks, [(SESSION, 1), (SESSION, 2)])
        for private in PRIVATE:
            self.assertNotIn(private, self.detail("parse"))

    async def test_skipped_entries_are_reported_as_a_count(self):
        self.serve()
        event = posted(1, 3001)
        event["messages"] += [
            {"text": "invented text", "time": 2, "extras": {ID: 3002}},
            {"text": "invented text", "time": 3, "sender": "Invented Sender"},
        ]
        self.owner.post(event)
        await self.eventually(lambda: self.paths() == ["entries"])
        self.assertIn("2 entries", self.detail("entries"))
        self.assertIn("no_message_id: 1, no_sender: 1", self.detail("entries"))
        self.assertEqual(self.message_ids(), ["3001"])
        self.assertEqual(self.owner.acks, [(SESSION, 1)])
        for private in PRIVATE:
            self.assertNotIn(private, self.detail("entries"))

    async def test_nothing_is_reported_again_while_nothing_changes(self):
        self.serve()
        self.owner.post(posted(1, None))
        self.owner.post(posted(2, 3001))
        self.owner.post(posted(3, 3002))
        await self.eventually(lambda: (SESSION, 3) in self.owner.acks)
        self.assertEqual(self.owner.reports, 2)

    async def test_another_account_is_reported_and_not_acknowledged(self):
        self.serve()
        self.owner.post(posted(1, 3001))
        self.owner.post(posted(2, 3002, account_id="1009"))
        await self.eventually(lambda: self.paths() == ["account"])
        self.assertEqual(self.owner.acks, [(SESSION, 1)])
        self.assertEqual(self.message_ids(), ["3001"])
        for private in PRIVATE:
            self.assertNotIn(private, self.detail("account"))

    async def test_another_account_is_reported_again_after_a_restart(self):
        ingest(self.store, posted(1, 3001))
        ingest(self.store, posted(2, 3002, account_id="1009"))
        self.serve()
        await self.subscribed()
        self.assertEqual(self.paths(), ["account"])

    async def test_dropped_notifications_are_counted(self):
        self.serve()
        await self.subscribed()
        dropped = {"event": "dropped", "where": "owner", "session": SESSION}
        self.owner.tell(dropped | {"count": 3})
        await self.eventually(lambda: self.paths() == ["dropped"])
        self.assertIn("3 notification", self.detail("dropped"))
        self.owner.tell(dropped | {"where": "phone", "count": 2})
        await self.eventually(lambda: "5 notification" in self.detail("dropped"))

    async def test_counts_survive_a_lost_socket(self):
        self.serve()
        self.owner.post(posted(1, None))
        await self.eventually(lambda: self.paths() == ["parse"])
        self.owner.health = None
        self.owner.hang_up()
        await self.subscribed(2)
        self.assertEqual(self.paths(), ["parse"])


class Shared(ServiceCase):
    def owner_link(self):
        return self.board.read().owner

    async def test_link_is_down_until_the_owner_takes_the_adapter(self):
        self.serve(adapter="another")
        await self.eventually(lambda: self.owner.ops.count("hello") >= 2)
        self.assertEqual(self.owner_link(), Down(STARTED_MS))
        self.owner.adapter = "another"
        await self.subscribed()
        self.assertIsInstance(self.owner_link(), Up)

    async def test_link_is_up_from_hello_and_ready_once_the_phone_is(self):
        self.owner.ready.clear()
        before = clock_ms()
        self.serve()
        await self.eventually(lambda: "device.wait_ready" in self.owner.ops)
        waiting = self.owner_link()
        assert isinstance(waiting, Up)
        self.assertFalse(waiting.device_ready)
        self.assertTrue(before <= waiting.since_ms <= clock_ms())
        self.owner.ready.set()
        await self.subscribed()
        self.assertEqual(self.owner_link(), Up(waiting.since_ms, device_ready=True))

    async def test_link_is_down_while_the_owner_is_away_and_up_again_after(self):
        self.serve()
        await self.subscribed()
        await self.owner.stop()
        await self.eventually(lambda: isinstance(self.owner_link(), Down))
        self.assertGreater(self.owner_link().since_ms, STARTED_MS)
        await self.owner.start()
        await self.subscribed(2)
        self.assertEqual(self.owner_link(), Up(self.owner_link().since_ms, True))

    async def test_status_holds_the_time_of_the_last_event(self):
        self.serve()
        await self.subscribed()
        self.assertIsNone(self.board.read().last_event_ms)
        before = clock_ms()
        self.owner.post(posted(1, 3001))
        await self.eventually(lambda: (SESSION, 1) in self.owner.acks)
        last = self.board.read().last_event_ms
        assert last is not None
        self.assertTrue(before <= last <= clock_ms())
        self.owner.hang_up()
        await self.subscribed(2)
        self.assertEqual(self.board.read().last_event_ms, last)

    async def test_status_holds_the_counts_that_the_owner_is_told(self):
        self.serve()
        event = posted(2, 3001)
        event["messages"].append({"text": "invented text", "time": 2})
        self.owner.post(posted(1, None))
        self.owner.post(event)
        await self.subscribed()
        self.owner.tell({"event": "dropped", "session": SESSION, "count": 3})
        await self.eventually(lambda: self.board.read().dropped == 3)
        status = self.board.read()
        self.assertEqual(
            (dict(status.parse_failures), dict(status.skipped)),
            (
                {FailureReason.NO_MESSAGE_ID: 1},
                {FailureReason.NO_MESSAGE_ID: 1},
            ),
        )


class Healthz(ServiceCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        api = Api(
            self.database,
            APP,
            {},
            self.feed,
            self.wake.set,
            self.board,
            self.files,
            self.bodies,
        )
        self.server = Server(("127.0.0.1", 0), api)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()

    def healthz(self):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_address[1], timeout=WAIT
        )
        try:
            connection.request("GET", "/healthz")
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    async def answers(self, status):
        async with asyncio.timeout(WAIT):
            while (answer := await asyncio.to_thread(self.healthz))[0] != status:
                await asyncio.sleep(0.002)
        return answer

    async def test_healthz_follows_the_owner_away_and_back(self):
        self.assertEqual(
            await asyncio.to_thread(self.healthz), (503, {"error": "unavailable"})
        )
        self.serve()
        await self.subscribed()
        self.assertEqual(await self.answers(200), (200, {}))
        await self.owner.stop()
        self.assertEqual(await self.answers(503), (503, {"error": "unavailable"}))
        await self.owner.start()
        await self.subscribed(2)
        self.assertEqual(await asyncio.to_thread(self.healthz), (200, {}))

    async def test_healthz_turns_unavailable_when_another_account_posts(self):
        self.serve()
        self.owner.post(posted(1, 3001))
        await self.subscribed()
        self.assertEqual(await self.answers(200), (200, {}))
        self.owner.post(posted(2, 3002, account_id="1009"))
        self.assertEqual(await self.answers(503), (503, {"error": "unavailable"}))


class Logs(ServiceCase):
    async def test_logs_hold_no_text_and_no_id(self):
        with self.assertLogs("puppetroid.adapter", level="DEBUG") as logs:
            self.serve()
            await self.live()
            self.owner.post(posted(2, None))
            self.owner.answers = [REJECTED]
            failed = self.answer("invented text", "key-1")
            await self.eventually(lambda: self.shown(failed)[0] is State.FAILED)
            self.owner.post(posted(3, 3002, account_id="1009"))
            await self.eventually(lambda: len(self.owner.health or []) == 2)
            self.owner.hang_up()
            await self.subscribed(2)
        for line in logs.output:
            for private in PRIVATE:
                self.assertNotIn(private, line)

    async def test_logs_name_a_lost_picture_by_its_reason_alone(self):
        self.store.allow("2002")
        kept, gone = picture(), picture(fill=1)
        event = posted(1, 3001, media=ready("invented-media-1", gone))
        self.owner.post(event)
        event = posted(2, 3002, media=ready("invented-media-2", kept))
        self.owner.hold(event, {"invented-media-2": kept})
        with self.assertLogs("puppetroid.adapter.chat", level="DEBUG") as logs:
            self.serve()
            self.owner.post(event)
            await self.eventually(lambda: (SESSION, 2) in self.owner.acks)
        self.assertEqual(
            [line for line in logs.output if "not kept" in line],
            ["WARNING:puppetroid.adapter.chat.service:" + NOT_KEPT + "gone"],
        )
        hashes = [hashlib.sha256(data).hexdigest() for data in (kept, gone)]
        for line in logs.output:
            for private in (*PRIVATE, *hashes):
                self.assertNotIn(private, line)


if __name__ == "__main__":
    unittest.main()
