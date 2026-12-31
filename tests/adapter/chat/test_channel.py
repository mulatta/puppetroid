import asyncio
import contextlib
import hashlib
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path

from invented import picture, rights

from puppetroid.adapter.chat.channel import (
    Batch,
    Connected,
    Disconnected,
    Executed,
    Failed,
    Link,
    Lost,
    Open,
    Ready,
    Retry,
    Unknown,
)
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import (
    Kept,
    Message,
    Missing,
    NotKept,
    Offered,
    Parsed,
    State,
)
from puppetroid.adapter.chat.outbox import clock_ms, enqueue, item
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.service import Limits, Service, Wake
from puppetroid.adapter.chat.status import Board, Down, Status, Up
from puppetroid.adapter.chat.store import Schema, Store

WAIT = 5
CLIENT = "first"
SCHEMA = Schema(
    tables="""
CREATE TABLE routes (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    address TEXT NOT NULL
) STRICT;
CREATE TABLE places (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    place INTEGER NOT NULL
) STRICT;
CREATE VIEW sendable AS SELECT chat_id, 'text' AS payload FROM routes;
""",
    waiting="no_route",
)


def message(message_id, account_id="1001"):
    return Message(
        chat_id="2002",
        account_id=account_id,
        message_id=message_id,
        sender="Invented Sender",
        sender_key=None,
        text="invented text",
        time_ms=1000,
        is_group=False,
        chat_name="Invented Chat",
    )


def placed(place):
    def write(db):
        db.execute(
            "INSERT INTO places (id, place) VALUES (1, ?)"
            " ON CONFLICT (id) DO UPDATE SET place = excluded.place",
            (place,),
        )

    return write


def routed(place, address="invented-address"):
    def write(db):
        placed(place)(db)
        db.execute(
            "INSERT OR REPLACE INTO routes (chat_id, address) VALUES ('2002', ?)",
            (address,),
        )

    return write


async def nothing(offered):
    raise AssertionError(offered)


class FakeChannel:
    def __init__(self):
        self.news = asyncio.Queue()
        self.results = []
        self.sent = []
        self.reports = []
        self.committed_places = []

    async def receive(self, store):
        while True:
            yield await self.news.get()

    async def committed(self, store):
        self.committed_places.append(
            store.db.execute("SELECT place FROM places").fetchone()["place"]
        )

    async def report(self, findings):
        self.reports.append(findings)

    async def send(self, store, chat_id, text, ref):
        address = store.db.execute(
            "SELECT address FROM routes WHERE chat_id = ?", (chat_id,)
        ).fetchone()["address"]
        self.sent.append((address, text))
        return self.results.pop(0) if self.results else Executed()


@dataclass(frozen=True)
class FakeAdapter:
    channels: list = field(default_factory=list)
    name: str = "invented"
    title: str = "Invented"
    schema: Schema = SCHEMA

    def kind(self, text):
        return "text"

    def truncated(self, text):
        return False

    def channel(self, link):
        self.channels.append(FakeChannel())
        return self.channels[-1]


class ChannelCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = root / "db"
        self.store = Store(self.database, SCHEMA)
        self.store.declare(rights(CLIENT))
        self.addCleanup(self.store.close)
        self.board = Board(Status(Down(1)))
        self.wake = Wake()
        self.adapter = FakeAdapter()
        service = Service(
            self.database,
            self.adapter,
            Link(root / "owner.sock", "invented", retry_s=0.01),
            Feed(),
            self.wake,
            self.board,
            Files(root / "files"),
            Files(root / "outgoing"),
            Limits(),
        )
        task = asyncio.create_task(service.run())

        async def stop():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        self.addAsyncCleanup(stop)
        await self.eventually(lambda: self.adapter.channels)
        self.channel = self.adapter.channels[0]

    async def eventually(self, check):
        async with asyncio.timeout(WAIT):
            while not check():
                await asyncio.sleep(0.002)

    async def open(self):
        self.lost = asyncio.Event()
        for news in (Connected(), Ready(), Open(self.lost)):
            self.channel.news.put_nowait(news)
        await self.eventually(lambda: self.channel.reports)

    def place(self):
        row = self.store.db.execute("SELECT place FROM places").fetchone()
        return None if row is None else row["place"]

    def answer(self, text, key):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        queued = enqueue(
            self.store, CLIENT, "2002", Text(text), key, clock_ms(), 60_000
        )
        self.wake.set()
        return queued

    def shown(self, queued):
        found = item(self.store, CLIENT, queued.id, clock_ms())
        assert found is not None
        return found.state, found.reason


class Receive(ChannelCase):
    async def test_batch_is_stored_with_the_rows_of_its_channel(self):
        self.channel.news.put_nowait(
            Batch(Parsed((message("3001"),)), routed(7), nothing)
        )
        await self.eventually(lambda: self.channel.committed_places)
        self.assertEqual(self.channel.committed_places, [7])
        self.assertEqual(len(self.store.messages("2002")), 1)

    async def test_message_keeps_each_file_it_offers_in_order_with_its_name(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        data = picture()
        sha256 = hashlib.sha256(data).hexdigest()
        reads = []

        async def read(offered):
            reads.append(offered.id)
            return data

        offers = (
            Offered("invented-1", sha256, len(data), "image/", "one.jpg"),
            NotKept(Missing.UNREADABLE, "image/png", name="two.png"),
            Offered("invented-3", sha256, len(data), "image/", "three.jpg"),
            Offered("invented-4", "b" * 64, len(data), "video/mp4", "four.mp4"),
        )
        self.channel.news.put_nowait(
            Batch(
                Parsed(
                    (message("3001"), message("3002"), message("3003")),
                    files={"3002": offers, "3003": offers[:1]},
                ),
                routed(7),
                read,
            )
        )
        await self.eventually(lambda: self.channel.committed_places)
        first = Kept(sha256, "image/jpeg", len(data), "one.jpg")
        self.assertEqual(
            [
                [file.file for file in stored.files]
                for stored in self.store.messages("2002")
            ],
            [
                [],
                [
                    first,
                    offers[1],
                    Kept(sha256, "image/jpeg", len(data), "three.jpg"),
                    NotKept(
                        Missing.UNSUPPORTED_TYPE, "video/mp4", len(data), "four.mp4"
                    ),
                ],
                [first],
            ],
        )
        self.assertEqual(reads, ["invented-1"])

    async def test_file_the_channel_did_not_bring_is_listed_and_logs_nothing(self):
        named = NotKept(Missing.NOT_CARRIED, name="report.pdf")
        photos = (NotKept(Missing.NOT_CARRIED),) * 3
        said = (message("3001"), message("3002"))
        with self.assertNoLogs("puppetroid.adapter.chat", level="WARNING"):
            self.channel.news.put_nowait(
                Batch(
                    Parsed(said, files={"3001": (named,), "3002": photos}),
                    routed(7),
                    nothing,
                )
            )
            await self.eventually(lambda: self.channel.committed_places)
        one, three = self.store.messages("2002")
        self.assertEqual([file.file for file in one.files], [named])
        self.assertEqual([file.file for file in three.files], list(photos))
        self.assertEqual(len({file.id for file in (*one.files, *three.files)}), 4)

    async def test_batch_of_another_account_writes_no_rows_of_its_channel(self):
        self.channel.news.put_nowait(
            Batch(Parsed((message("3001"),)), routed(7), nothing)
        )
        self.channel.news.put_nowait(
            Batch(Parsed((message("3002", "1009"),)), routed(8), nothing)
        )
        await self.eventually(self.store.halted)
        self.assertEqual(self.place(), 7)
        self.assertEqual(len(self.store.messages("2002")), 1)

    async def test_lost_messages_are_counted(self):
        self.channel.news.put_nowait(
            Batch(Parsed((message("3001"),)), routed(1), nothing)
        )
        self.channel.news.put_nowait(Lost(2))
        await self.eventually(lambda: self.board.read().dropped == 2)

    async def test_link_state_follows_the_channel(self):
        await self.open()
        owner = self.board.read().owner
        assert isinstance(owner, Up)
        self.assertTrue(owner.device_ready)
        self.assertEqual(self.channel.reports, [[]])
        self.channel.news.put_nowait(Disconnected())
        await self.eventually(lambda: isinstance(self.board.read().owner, Down))


class Send(ChannelCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.channel.news.put_nowait(
            Batch(Parsed((message("3001"),)), routed(1), nothing)
        )
        await self.eventually(lambda: self.store.messages("2002"))

    async def test_reply_goes_through_the_channel(self):
        await self.open()
        sent = self.answer("invented answer", "key-1")
        await self.eventually(lambda: self.shown(sent)[0] is State.EXECUTED)
        self.assertEqual(self.channel.sent, [("invented-address", "invented answer")])

    async def test_reply_that_the_channel_could_not_try_is_tried_again(self):
        self.channel.results = [Retry("invented_wait")]
        await self.open()
        sent = self.answer("invented answer", "key-1")
        await self.eventually(lambda: self.shown(sent)[0] is State.EXECUTED)
        self.assertEqual(len(self.channel.sent), 2)

    async def test_outcome_of_the_channel_is_the_outcome_of_the_reply(self):
        self.channel.results = [Failed("invented_reason"), Unknown()]
        await self.open()
        failed = self.answer("invented first", "key-1")
        unknown = self.answer("invented second", "key-2")
        await self.eventually(lambda: self.shown(unknown)[0] is State.UNKNOWN)
        self.assertEqual(self.shown(failed), (State.FAILED, "invented_reason"))

    async def test_reply_to_a_chat_the_channel_cannot_reach_waits_with_its_word(self):
        self.store.db.execute("DELETE FROM routes")
        await self.open()
        waiting = self.answer("invented answer", "key-1")
        self.assertEqual(self.shown(waiting), (State.QUEUED, "no_route"))
        self.assertEqual(
            [chat.can_reply for chat in self.store.allowed_chats(CLIENT)], [False]
        )
        await asyncio.sleep(0.05)
        self.assertEqual(self.channel.sent, [])

    async def test_nothing_is_sent_before_the_channel_is_open(self):
        sent = self.answer("invented answer", "key-1")
        await asyncio.sleep(0.05)
        self.assertEqual(self.shown(sent), (State.QUEUED, None))
        await self.open()
        await self.eventually(lambda: self.shown(sent)[0] is State.EXECUTED)

    async def test_nothing_is_sent_between_a_lost_link_and_the_next(self):
        await self.open()
        self.lost.set()
        waiting = self.answer("invented answer", "key-1")
        await asyncio.sleep(0.05)
        self.assertEqual(self.shown(waiting), (State.QUEUED, None))
        self.assertEqual(self.channel.sent, [])
        self.channel.news.put_nowait(Disconnected())
        await self.open()
        await self.eventually(lambda: self.shown(waiting)[0] is State.EXECUTED)


if __name__ == "__main__":
    unittest.main()
