import tempfile
import unittest
from pathlib import Path

from fakeowner import ingest, posted

from puppetroid.adapter.conversation.model import (
    AccountMismatch,
    Cursor,
    FailureReason,
    Outcome,
    ParseFailure,
    ReplyResult,
    ReplyTarget,
    Stored,
)
from puppetroid.adapter.conversation.outbox import Sender, enqueue
from puppetroid.adapter.conversation.store import Store


class Ingest(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.store = Store(path)
        self.addCleanup(self.store.close)

    def test_event_is_stored_before_it_can_be_acknowledged(self):
        self.assertIsNone(self.store.cursor())
        result = ingest(self.store, posted(7, 3001))
        assert isinstance(result, Stored)
        self.assertEqual([s.message.message_id for s in result.new], ["3001"])
        self.assertEqual(self.store.messages("2002"), list(result.new))
        self.assertEqual(self.store.cursor(), Cursor("invented-session", 7))

    def test_summary_is_acknowledged_and_stores_nothing(self):
        summary = {"session": "invented-session", "seq": 7}
        self.assertEqual(ingest(self.store, summary), Stored())
        self.assertEqual(self.store.cursor(), Cursor("invented-session", 7))
        self.assertEqual(self.store.chats(), [])

    def test_parse_failure_is_reported_and_acknowledged(self):
        result = ingest(self.store, posted(7, None))
        self.assertEqual(result, ParseFailure(FailureReason.NO_MESSAGE_ID))
        self.assertEqual(self.store.cursor(), Cursor("invented-session", 7))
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
        self.assertEqual(self.store.cursor(), Cursor("invented-session", 7))

    def test_stored_notification_can_be_answered(self):
        ingest(self.store, posted(7, 3001))
        self.store.allow("2002")
        self.store.assign("2002", "first")
        enqueue(self.store, "first", "2002", "invented answer", "key-1", 0, 1000)
        calls = []

        class Owner:
            def reply(_, target, text):
                calls.append((target, text))
                return ReplyResult(Outcome.EXECUTED)

        Sender(self.store, Owner()).send_next(0)
        target = ReplyTarget("invented-session", "invented-key-2002", 1)
        self.assertEqual(calls, [(target, "invented answer")])


if __name__ == "__main__":
    unittest.main()
