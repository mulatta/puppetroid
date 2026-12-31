import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from invented import SCHEMA, ingest, posted, rights

from puppetroid.adapter import Refused
from puppetroid.adapter.chat import outbox
from puppetroid.adapter.chat.channel import (
    Ends,
    Executed,
    Failed,
    Retry,
    Unknown,
    Waits,
)
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import State
from puppetroid.adapter.chat.outbox import FileSender, Sender, Turn
from puppetroid.adapter.chat.payload import File, Text
from puppetroid.adapter.chat.store import Store

CLIENT = "first"
LIFETIME_MS = 600_000


async def reach(moment):
    if (then := moment()) is not None:
        await then


class Phone:
    def __init__(self):
        self.before = None
        self.after = Executed()
        self.shared = []
        self.claims = []
        self.uploads = 0
        self.takes = 0
        self.at_upload = self.at_share = lambda: None

    async def send_file(self, store, chat_id, name, body, ref, claim):
        self.uploads += 1
        await reach(self.at_upload)
        await asyncio.sleep(self.takes)
        if isinstance(self.before, BaseException):
            raise self.before
        if self.before is not None:
            return self.before
        self.claims.append(claim())
        if not self.claims[-1]:
            return None
        self.shared.append((chat_id, name, body.read(), ref))
        await reach(self.at_share)
        await asyncio.sleep(self.takes)
        if isinstance(self.after, BaseException):
            raise self.after
        return self.after

    async def send(self, store, chat_id, text, ref):
        self.shared.append((chat_id, text))
        return Executed()


class FilesCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.bodies = Files(self.path.with_name("outgoing"))
        self.store = Store(self.path, SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(rights(CLIENT))
        for seq, chat_id in enumerate(("2002", "2003"), 1):
            ingest(self.store, posted(seq, 3000 + seq, chat_id))
            self.store.allow(chat_id)
            self.store.assign(chat_id, CLIENT)
        self.phone = Phone()
        self.turn = Turn()
        self.changes = []
        self.now_ms = 0

    def file(self, key="key-1", chat_id="2002", name="a.png"):
        data = f"invented {key}".encode()
        sha256 = self.bodies.write(f"body-{key}", (data,))
        return self.queue(File(name, sha256, f"body-{key}"), key, chat_id)

    def queue(self, payload, key, chat_id="2002"):
        return outbox.enqueue(
            *(self.store, CLIENT, chat_id, payload, key, self.now_ms, LIFETIME_MS)
        )

    def sender(self, sends_per_minute=None, retry_s=0):
        return FileSender(
            *(self.store, self.phone, self.bodies, self.changes.append),
            retry_s,
            self.turn,
            sends_per_minute,
        )

    async def send_text(self, sends_per_minute):
        sender = Sender(self.store, self.phone, sends_per_minute, turn=self.turn)
        return await sender.send_next(lambda: self.now_ms)

    async def send(self, sends_per_minute=None):
        return await self.sender(sends_per_minute).send_next(lambda: self.now_ms)

    def shown(self, queued):
        found = outbox.item(self.store, CLIENT, queued.id, self.now_ms)
        assert found is not None
        return found.state, found.reason


class Claimed(FilesCase):
    async def test_file_is_sending_on_disk_before_it_is_shared(self):
        queued = self.file()
        seen = []

        def look():
            with sqlite3.connect(self.path) as other:
                seen.append(other.execute("SELECT state FROM outbox").fetchone()[0])

        self.phone.at_upload = self.phone.at_share = look
        sent = await self.send()
        self.assertEqual(seen, ["queued", "sending"])
        self.assertEqual(sent.state, State.EXECUTED)
        self.assertEqual(
            self.phone.shared,
            [("2002", "a.png", b"invented key-1", f"outbox:{queued.id}")],
        )
        self.assertEqual([item.state for item in self.changes], [State.EXECUTED])

    async def test_what_goes_wrong_before_the_claim_leaves_the_file_queued(self):
        for number, (before, reason) in enumerate(
            (
                (Waits("lost"), "lost"),
                (Refused("no link", "not_connected"), "not_connected"),
                (Refused("no grant"), "refused"),
                (ConnectionResetError(), "not_connected"),
                (TimeoutError(), "not_connected"),
                (RuntimeError(), "error"),
            )
        ):
            with self.subTest(before=before):
                self.phone.before = before
                queued = self.file(f"key-{number}")
                sent = await self.send()
                self.assertEqual((sent.id, sent.state), (queued.id, State.QUEUED))
                self.assertEqual(self.shown(queued), (State.QUEUED, reason))
                self.phone.before = None
                self.assertEqual((await self.send()).state, State.EXECUTED)
        self.assertEqual(self.phone.shared[0][2], b"invented key-0")

    async def test_outcome_that_ends_the_file_before_the_claim_is_final(self):
        self.phone.before = Ends("invented")
        queued = self.file()
        text = self.queue(Text("invented"), "key-2")
        sent = await self.send()
        self.assertEqual((sent.id, sent.state), (queued.id, State.FAILED))
        self.assertEqual(self.changes, [sent])
        self.assertGreater(sent.seq, queued.seq)
        outbox.remove_ended(self.store, self.bodies)
        self.assertEqual(self.bodies.names(), [])
        self.phone.before = None
        self.assertIsNone(await self.send())
        self.assertEqual(self.file(), sent)
        self.assertEqual(self.phone.shared, [])
        self.assertEqual((await self.send_text(None)).id, text.id)

    async def test_file_that_ended_in_the_upload_keeps_its_reason(self):
        self.phone.before = Ends("invented")

        def deny():
            self.store.deny("2002")

        def expire():
            self.now_ms = LIFETIME_MS
            outbox.expire(self.store, self.now_ms)

        for number, (end, chat_id, reason) in enumerate(
            (
                (deny, "2002", "chat_not_allowed"),
                (expire, "2003", "expired"),
            )
        ):
            with self.subTest(end=end.__name__):
                self.phone.at_upload = end
                queued = self.file(f"key-{number}", chat_id)
                await self.send()
                self.assertEqual(self.shown(queued), (State.FAILED, reason))

    async def test_outcome_of_a_file_without_a_claim_is_unknown_after_one(self):
        for number, after in enumerate((Waits("lost"), Ends("invented"))):
            with self.subTest(after=after):
                self.phone.after = after
                queued = self.file(f"key-{number}")
                await self.send()
                self.assertEqual(self.shown(queued), (State.UNKNOWN, None))

    async def test_what_goes_wrong_after_the_claim_ends_the_file(self):
        for number, (after, shown) in enumerate(
            (
                (Failed("no_handler"), (State.FAILED, "no_handler")),
                (Unknown(), (State.UNKNOWN, None)),
                (None, (State.UNKNOWN, None)),
                (Refused("no link", "not_connected"), (State.UNKNOWN, None)),
                (ConnectionResetError(), (State.UNKNOWN, None)),
                (RuntimeError(), (State.UNKNOWN, None)),
            )
        ):
            with self.subTest(after=after):
                self.phone.after = after
                queued = self.file(f"key-{number}")
                await self.send()
                self.assertEqual(self.shown(queued), shown)
                self.assertIsNone(await self.send())
        self.assertEqual(len(self.phone.shared), 6)

    async def test_file_that_was_not_shared_goes_again_from_the_start(self):
        self.phone.after = Retry("locked")
        queued = self.file()
        await self.send()
        self.assertEqual(self.shown(queued), (State.QUEUED, "locked"))
        self.phone.after = Executed()
        await self.send()
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))
        self.assertEqual(self.phone.uploads, 2)

    async def test_the_same_reason_is_told_once(self):
        self.phone.before = Waits("lost")
        self.file()
        seqs = [(await self.send()).seq for _ in range(3)]
        self.assertEqual(len(set(seqs)), 1)

    async def test_file_that_ran_out_of_its_lifetime_in_the_upload_is_not_shared(self):
        def pass_time():
            self.now_ms = LIFETIME_MS

        self.phone.at_upload = pass_time
        queued = self.file()
        await self.send()
        self.assertEqual(self.phone.shared, [])
        self.assertEqual(self.shown(queued), (State.FAILED, "expired"))

    async def test_chat_denied_in_the_upload_gets_no_file(self):
        self.phone.at_upload = lambda: self.store.deny("2002")
        queued = self.file()
        await self.send()
        self.assertEqual((self.phone.claims, self.phone.shared), ([False], []))
        self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))

    async def test_text_that_took_the_last_send_of_a_minute_holds_the_file_back(self):
        async def send_text():
            self.queue(Text("invented"), "key-2", "2003")
            await Sender(self.store, self.phone, 1).send_next(lambda: self.now_ms)

        self.phone.at_upload = send_text
        queued = self.file()
        await self.send(1)
        self.assertEqual(self.phone.shared, [("2003", "invented")])
        self.assertEqual(self.shown(queued), (State.QUEUED, None))
        self.assertIsNone(await self.send(1))
        self.assertEqual(self.phone.uploads, 1)
        self.now_ms = 60_000
        await self.send(1)
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))

    async def test_file_waits_behind_the_text_before_it(self):
        self.queue(Text("invented"), "key-1")
        queued = self.file("key-2")
        self.assertIsNone(await self.send())
        await Sender(self.store, self.phone).send_next(lambda: 0)
        await self.send()
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))

    async def test_file_whose_chat_was_denied_after_a_share_of_nothing_fails(self):
        self.phone.after = Retry("locked")
        self.phone.at_share = lambda: self.store.deny("2002")
        queued = self.file()
        await self.send()
        self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))

    async def test_error_of_the_store_is_not_an_outcome(self):
        self.phone.after = sqlite3.OperationalError("invented failure")
        queued = self.file()
        with self.assertRaises(sqlite3.OperationalError):
            await self.send()
        self.assertEqual(self.shown(queued)[0], State.SENDING)


class Waiting(FilesCase):
    async def test_file_that_fails_waits_and_lets_files_of_other_chats_pass(self):
        sender = self.sender(retry_s=60)
        self.phone.before = Waits("lost")
        failed, behind = self.file(), self.file("key-2")
        other = self.file("key-3", "2003")
        await sender.send_next(lambda: 0)
        self.phone.before = None
        await sender.send_next(lambda: 0)
        self.assertEqual(self.shown(other), (State.EXECUTED, None))
        self.assertIsNone(await sender.send_next(lambda: 0))
        self.assertEqual(self.shown(failed), (State.QUEUED, "lost"))
        self.assertEqual(self.shown(behind), (State.QUEUED, None))

    async def test_file_that_waited_longest_goes_first_again(self):
        sender = self.sender()
        self.phone.before = Waits("lost")
        first, second = self.file(), self.file("key-2", "2003")
        tried = [(await sender.send_next(lambda: 0)).id for _ in range(4)]
        self.assertEqual(tried, [first.id, second.id] * 2)

    async def test_file_that_failed_goes_before_one_that_came_after_its_wait(self):
        sender = self.sender()
        self.phone.before = Waits("lost")
        first = self.file()
        await sender.send_next(lambda: 0)
        self.file("key-2", "2003")
        self.assertEqual((await sender.send_next(lambda: 0)).id, first.id)

    async def test_file_that_failed_keeps_its_wait_over_a_new_link(self):
        self.phone.before = Waits("lost")
        self.file()
        second = self.file("key-2", "2003")
        await self.sender(retry_s=60).send_next(lambda: 0)
        sent = await self.sender(retry_s=60).send_next(lambda: 0)
        self.assertEqual(sent.id, second.id)


class Limited(FilesCase):
    def setUp(self):
        super().setUp()
        ingest(self.store, posted(3, 3003, "2004"))
        self.store.allow("2004")
        self.store.assign("2004", CLIENT)

    async def test_file_keeps_its_wait_while_the_limit_is_used_up(self):
        sender = self.sender(1, retry_s=60)
        self.phone.before = Waits("lost")
        files = [self.file(), self.file("key-2", "2003")]
        tried = []
        for number in range(3):
            sent = await sender.send_next(lambda: self.now_ms)
            tried.append(None if sent is None else sent.id)
            self.queue(Text("invented"), f"text-{number}", "2004")
            self.assertIsNotNone(await self.send_text(1))
            self.assertIsNone(await sender.send_next(lambda: self.now_ms))
            self.now_ms += outbox.WINDOW_MS
        self.assertEqual(tried, [files[0].id, files[1].id, None])

    async def test_later_text_leaves_the_last_send_to_a_file_on_its_way(self):
        async def send_texts():
            passed.extend((await self.send_text(2), await self.send_text(2)))

        passed = []
        file = self.file()
        texts = [self.queue(Text("invented"), f"text-{n}", "2004") for n in range(2)]
        self.phone.at_upload = send_texts
        await self.sender(2).send_next(lambda: self.now_ms)
        self.assertEqual(self.shown(file), (State.EXECUTED, None))
        self.assertEqual(passed[0].id, texts[0].id)
        self.assertIsNone(passed[1])

    async def test_file_that_waits_for_the_limit_goes_before_a_later_text(self):
        earlier = self.queue(Text("invented"), "text-0", "2003")
        file = self.file()
        later = self.queue(Text("invented"), "text-1", "2004")
        sender = self.sender(1)
        self.assertEqual((await self.send_text(1)).id, earlier.id)
        self.assertIsNone(await sender.send_next(lambda: self.now_ms))
        self.now_ms = outbox.WINDOW_MS
        self.assertIsNone(await self.send_text(1))
        self.assertEqual((await sender.send_next(lambda: self.now_ms)).id, file.id)
        self.now_ms *= 2
        self.assertEqual((await self.send_text(1)).id, later.id)

    async def test_file_does_not_hold_back_an_earlier_text(self):
        earlier = self.queue(Text("invented"), "text-0", "2003")
        self.file()
        passed = []

        async def send_text():
            passed.append(await self.send_text(1))

        self.phone.at_upload = send_text
        await self.sender(1).send_next(lambda: self.now_ms)
        self.assertEqual(passed[0].id, earlier.id)

    async def test_file_that_has_its_send_holds_back_no_other(self):
        self.file()
        text = self.queue(Text("invented"), "text-0", "2004")
        passed = []

        async def send_text():
            passed.append(await self.send_text(2))

        self.phone.at_share = send_text
        await self.sender(2).send_next(lambda: self.now_ms)
        self.assertEqual(passed[0].id, text.id)

    async def assert_text_goes_after(self, end, reason):
        async def end_and_send():
            end()
            text = self.queue(Text("invented"), "text-0", "2004")
            passed.append(((await self.send_text(1)).id, text.id))

        file = self.file()
        passed = []
        self.phone.at_upload = end_and_send
        await self.sender(1).send_next(lambda: self.now_ms)
        self.assertEqual(self.shown(file), (State.FAILED, reason))
        self.assertEqual(*passed[0])

    async def test_file_denied_in_its_upload_holds_back_no_text(self):
        await self.assert_text_goes_after(
            lambda: self.store.deny("2002"), "chat_not_allowed"
        )

    async def test_file_that_expired_in_its_upload_holds_back_no_text(self):
        def pass_time():
            self.now_ms = LIFETIME_MS

        await self.assert_text_goes_after(pass_time, "expired")

    async def test_file_that_failed_lets_a_text_go(self):
        self.phone.before = Waits("lost")
        self.file()
        text = self.queue(Text("invented"), "text-0", "2004")
        await self.sender(1).send_next(lambda: self.now_ms)
        self.assertEqual((await self.send_text(1)).id, text.id)


class Stopped(FilesCase):
    async def stop_at(self, moment):
        reached = asyncio.Event()
        self.phone.takes = 0.02
        setattr(self.phone, moment, reached.set)
        sending = asyncio.create_task(self.send())
        await reached.wait()
        sending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await sending

    async def test_sender_that_stops_in_the_upload_leaves_the_file_queued(self):
        queued = self.file()
        await self.stop_at("at_upload")
        self.assertEqual(self.phone.shared, [])
        self.assertEqual(self.shown(queued), (State.QUEUED, None))

    async def test_sender_that_stops_after_the_claim_waits_for_the_outcome(self):
        queued = self.file()
        await self.stop_at("at_share")
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))
        self.assertEqual([item.state for item in self.changes], [State.EXECUTED])


if __name__ == "__main__":
    unittest.main()
