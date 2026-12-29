import asyncio
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path

from invented import APP, SCHEMA, ingest, posted, rights

from puppetroid.adapter import NotSent, Refused
from puppetroid.adapter.chat.channel import Open
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    FailureReason,
    Message,
    Parsed,
    ParseFailure,
    State,
    Stored,
)
from puppetroid.adapter.chat.notification import (
    Cursor,
    NotificationChannel,
    cursor,
    record,
)
from puppetroid.adapter.chat.outbox import Sender, enqueue, item
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.notifications import (
    Outcome,
    Posted,
    Ran,
    ReplyTarget,
    Subscribed,
)

EXECUTED = Outcome(Ran.EXECUTED)
SESSION_ENDED = Outcome(Ran.FAILED, "session_ended")
UNKNOWN_KEY = Outcome(Ran.FAILED, "unknown_key")


def message(message_id, text="invented text"):
    return Message(
        chat_id="2002",
        account_id="1001",
        message_id=message_id,
        sender="Invented Sender",
        sender_key=None,
        text=text,
        time_ms=1000,
        is_group=False,
        chat_name="Invented Chat",
    )


def at(session, seq):
    return Posted(session, seq, {})


class ChannelCase(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.store = self.open()

    def open(self):
        store = Store(self.path, SCHEMA)
        store.declare(rights("first"))
        self.addCleanup(store.close)
        return store

    def targets(self):
        rows = self.store.db.execute(
            "SELECT chat_id, session, key, action FROM notification_targets"
        )
        return [tuple(row) for row in rows]


class Ingest(ChannelCase):
    def test_event_is_stored_before_it_can_be_acknowledged(self):
        self.assertIsNone(cursor(self.store))
        result = ingest(self.store, posted(7, 3001))
        assert isinstance(result, Stored)
        self.assertEqual([s.message.message_id for s in result.new], ["3001"])
        self.assertEqual(self.store.messages("2002"), list(result.new))
        self.assertEqual(cursor(self.store), Cursor("invented-session", 7))

    def test_summary_is_acknowledged_and_stores_nothing(self):
        summary = {"session": "invented-session", "seq": 7}
        self.assertEqual(ingest(self.store, summary), Stored())
        self.assertEqual(cursor(self.store), Cursor("invented-session", 7))
        self.assertEqual(self.store.chats(), [])

    def test_parse_failure_is_reported_and_acknowledged(self):
        result = ingest(self.store, posted(7, None))
        self.assertEqual(result, ParseFailure(FailureReason.NO_MESSAGE_ID))
        self.assertEqual(cursor(self.store), Cursor("invented-session", 7))
        self.assertEqual(self.store.chats(), [])

    def test_skipped_entries_are_told_with_what_was_stored(self):
        event = posted(7, 3001)
        event["messages"].append({"text": "invented other", "time": 2})
        result = ingest(self.store, event)
        assert isinstance(result, Stored)
        self.assertEqual([s.message.message_id for s in result.new], ["3001"])
        self.assertEqual(result.skipped, (FailureReason.NO_MESSAGE_ID,))

    def test_nothing_is_acknowledged_after_another_account_id(self):
        ingest(self.store, posted(7, 3001))
        other = ingest(self.store, posted(8, 3002, account_id="1009"))
        failure = ingest(self.store, posted(9, None))
        self.assertEqual((other, failure), (AccountMismatch(), AccountMismatch()))
        self.assertEqual(cursor(self.store), Cursor("invented-session", 7))


class Targets(ChannelCase):
    def test_stored_notification_can_be_answered_through_its_reply_action(self):
        ingest(self.store, posted(7, 3001))
        self.assertEqual(
            self.targets(), [("2002", "invented-session", "invented-key-2002", 1)]
        )
        self.assertEqual([chat.can_reply for chat in self.allowed()], [True])

    def test_newer_notification_of_a_chat_replaces_its_target(self):
        ingest(self.store, posted(7, 3001))
        ingest(self.store, posted(1, 3002, session="invented-newer-session"))
        self.assertEqual(
            self.targets(),
            [("2002", "invented-newer-session", "invented-key-2002", 1)],
        )

    def test_notification_that_takes_no_reply_takes_the_target_away(self):
        ingest(self.store, posted(7, 3001))
        event = posted(8, 3002)
        event["actions"] = [{"index": 0, "inputs": []}]
        ingest(self.store, event)
        self.assertEqual(self.targets(), [])
        self.assertEqual([chat.can_reply for chat in self.allowed()], [False])

    def test_summary_keeps_the_target(self):
        ingest(self.store, posted(7, 3001))
        ingest(self.store, {"session": "invented-session", "seq": 8, "key": "x"})
        self.assertEqual(len(self.targets()), 1)

    def test_chat_keeps_the_newest_shortcut_that_a_notification_named(self):
        for seq, shortcut in enumerate(("invented-1", "invented-2", None, ""), 1):
            event = posted(seq, 3000 + seq) | {"shortcut_id": shortcut}
            ingest(self.store, event)
        rows = self.store.db.execute("SELECT * FROM notification_shortcuts")
        self.assertEqual([tuple(row) for row in rows], [("2002", "invented-2")])

    def test_reset_forgets_the_targets(self):
        ingest(self.store, posted(7, 3001))
        self.store.reset()
        self.assertEqual(self.targets(), [])

    def test_target_of_another_account_is_not_kept(self):
        ingest(self.store, posted(7, 3001))
        ingest(self.store, posted(8, 3002, session="other", account_id="1009"))
        self.assertEqual(
            self.targets(), [("2002", "invented-session", "invented-key-2002", 1)]
        )

    def allowed(self):
        self.store.allow("2002")
        self.store.assign("2002", "first")
        return self.store.allowed_chats("first")


class Acknowledgement(ChannelCase):
    def test_nothing_to_acknowledge_at_first(self):
        self.assertIsNone(cursor(self.store))

    def test_cursor_is_the_highest_seq_stored_in_the_session(self):
        record(self.store, at("s1", 5), Parsed((message("3001"),)))
        record(self.store, at("s1", 3), Parsed((message("3002"),)))
        self.assertEqual(cursor(self.store), Cursor("s1", 5))

    def test_event_with_nothing_to_store_moves_the_cursor(self):
        record(self.store, at("s1", 1), Parsed((message("3001"),)))
        record(self.store, at("s1", 2), Parsed())
        self.assertEqual(cursor(self.store), Cursor("s1", 2))

    def test_new_session_replaces_the_cursor(self):
        record(self.store, at("s1", 5), Parsed((message("3001"),)))
        record(self.store, at("s2", 1), Parsed((message("3002"),)))
        self.assertEqual(cursor(self.store), Cursor("s2", 1))

    def test_cursor_survives_a_restart(self):
        record(self.store, at("s1", 5), Parsed((message("3001"),)))
        self.store.close()
        self.store = self.open()
        self.assertEqual(cursor(self.store), Cursor("s1", 5))

    def test_cursor_does_not_move_when_storing_fails(self):
        record(self.store, at("s1", 1), Parsed((message("3001"),)))
        broken = replace(message("3003"), text=None)
        with self.assertRaises(sqlite3.IntegrityError):
            record(self.store, at("s1", 2), Parsed((message("3002"), broken)))
        self.assertEqual(cursor(self.store), Cursor("s1", 1))
        self.assertEqual(
            [s.message.message_id for s in self.store.messages("2002")], ["3001"]
        )


class FakeSource:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.on_reply = lambda: None

    async def events(self):
        yield Subscribed()
        await asyncio.Event().wait()

    async def ack(self, session, seq):
        pass

    async def report(self, findings):
        pass

    async def reply(self, target, text, ref):
        self.calls.append((target, text))
        answer = self.answers.pop(0) if self.answers else EXECUTED
        self.on_reply()
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def media(self, posted, media):
        raise AssertionError(media)

    def texts(self):
        return [text for _, text in self.calls]


class Send(ChannelCase):
    def setUp(self):
        super().setUp()
        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        self.addCleanup(loop.close)
        self.addCleanup(thread.join)
        self.addCleanup(loop.call_soon_threadsafe, loop.stop)
        self.loop = loop
        self.seq = 0

    def sender(self, *answers):
        self.source = FakeSource(*answers)
        channel = NotificationChannel(APP, self.source)
        received = channel.receive(self.store)
        opened = asyncio.run_coroutine_threadsafe(anext(received), self.loop).result()
        assert isinstance(opened, Open)
        self.addCleanup(
            lambda: asyncio.run_coroutine_threadsafe(
                received.aclose(), self.loop
            ).result()
        )
        self.lost = opened.lost
        return Sender(self.store, channel)

    def notify(self, chat_id, session="invented-session"):
        self.seq += 1
        ingest(self.store, posted(self.seq, 3000 + self.seq, chat_id, session=session))
        self.store.allow(chat_id)
        self.store.assign(chat_id, "first")

    def answer(self, chat_id, text, key):
        return enqueue(self.store, "first", chat_id, Text(text), key, 0, 60_000)

    def shown(self, queued):
        found = item(self.store, "first", queued.id, 0)
        assert found is not None
        return found.state, found.reason

    def test_reply_goes_to_the_newest_notification_of_its_chat(self):
        self.notify("2002")
        self.notify("2002", session="invented-newer-session")
        sender = self.sender()
        self.answer("2002", "invented answer", "key-1")
        sender.send_next(lambda: 0)
        target = ReplyTarget("invented-newer-session", "invented-key-2002", 1)
        self.assertEqual(self.source.calls, [(target, "invented answer")])

    def test_chats_of_an_ended_session_wait_for_a_newer_notification(self):
        self.notify("2002")
        self.notify("2003")
        sender = self.sender(SESSION_ENDED)
        first = self.answer("2002", "invented first", "key-1")
        same_chat = self.answer("2002", "invented second", "key-2")
        same_session = self.answer("2003", "invented other", "key-3")
        sender.send_next(lambda: 0)
        self.assertIsNone(sender.send_next(lambda: 0))
        self.assertEqual(self.source.texts(), ["invented first"])
        self.assertEqual(
            [self.shown(queued) for queued in (first, same_chat, same_session)],
            [(State.QUEUED, "no_reply_target")] * 3,
        )
        self.notify("2002", session="invented-newer-session")
        sender.send_next(lambda: 0)
        sender.send_next(lambda: 0)
        self.assertIsNone(sender.send_next(lambda: 0))
        self.assertEqual(
            self.source.texts(),
            ["invented first", "invented first", "invented second"],
        )
        self.assertEqual(
            [self.shown(queued) for queued in (first, same_chat)],
            [(State.EXECUTED, None)] * 2,
        )

    def test_newer_session_of_a_chat_keeps_its_reply_target(self):
        self.notify("2002")
        self.notify("2003", session="invented-newer-session")
        sender = self.sender(SESSION_ENDED)
        self.answer("2002", "invented first", "key-1")
        self.answer("2003", "invented other", "key-2")
        sender.send_next(lambda: 0)
        sender.send_next(lambda: 0)
        target = ReplyTarget("invented-newer-session", "invented-key-2003", 1)
        self.assertEqual(self.source.calls[1], (target, "invented other"))

    def test_reply_to_a_key_the_owner_does_not_know_waits_for_a_newer_notification(
        self,
    ):
        self.notify("2002")
        self.notify("2003")
        sender = self.sender(UNKNOWN_KEY)
        queued = self.answer("2002", "invented answer", "key-1")
        other = self.answer("2003", "invented other", "key-2")
        sender.send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_reply_target"))
        sender.send_next(lambda: 0)
        self.assertIsNone(sender.send_next(lambda: 0))
        self.assertEqual(self.shown(other), (State.EXECUTED, None))
        self.notify("2002")
        sender.send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))
        self.assertEqual(
            self.source.texts(),
            ["invented answer", "invented other", "invented answer"],
        )

    def test_notification_posted_while_its_key_was_unknown_stays_the_target(self):
        self.notify("2002")
        sender = self.sender(UNKNOWN_KEY)

        def newer():
            store = Store(self.path, SCHEMA)
            ingest(store, posted(9, 3009, "2002"))
            store.close()

        self.source.on_reply = newer
        queued = self.answer("2002", "invented answer", "key-1")
        sender.send_next(lambda: 0)
        self.source.on_reply = lambda: None
        self.assertEqual(len(self.targets()), 1)
        sender.send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))

    def test_reply_that_never_reached_the_owner_is_queued_again(self):
        self.notify("2002")
        sender = self.sender(NotSent("invented"))
        queued = self.answer("2002", "invented answer", "key-1")
        sender.send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.QUEUED, "not_connected"))
        self.assertTrue(self.lost.is_set())

    def test_reply_whose_answer_was_lost_is_unknown(self):
        self.notify("2002")
        sender = self.sender(ConnectionError("invented"))
        queued = self.answer("2002", "invented answer", "key-1")
        sender.send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.UNKNOWN, None))
        self.assertTrue(self.lost.is_set())

    def test_reply_the_owner_refuses_fails(self):
        for number, (answer, reason) in enumerate(
            ((Refused("invented"), "refused"), (ValueError("invented"), "too_long"))
        ):
            with self.subTest(reason=reason):
                self.notify("2002")
                sender = self.sender(answer)
                queued = self.answer("2002", "invented answer", f"key-{number}")
                sender.send_next(lambda: 0)
                self.assertEqual(self.shown(queued), (State.FAILED, reason))
                self.assertFalse(self.lost.is_set())


if __name__ == "__main__":
    unittest.main()
