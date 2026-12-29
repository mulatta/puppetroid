import itertools
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from invented import rights

from puppetroid.adapter.chat import outbox
from puppetroid.adapter.chat.channel import Executed, Failed, Retry, Unknown
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import (
    Message,
    NotServed,
    Parsed,
    ReusedKey,
    State,
)
from puppetroid.adapter.chat.notification import SCHEMA, record
from puppetroid.adapter.chat.outbox import Sender
from puppetroid.adapter.chat.payload import File, Text
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.notifications import Posted

EXECUTED = Executed()
NOT_CONNECTED = Retry("not_connected")
LIFETIME_MS = 600_000
EXPIRED = (State.FAILED, "expired")
NOT_ALLOWED = (State.FAILED, "chat_not_allowed")
AFTER_A_FAILURE = (State.FAILED, "predecessor_not_executed")


CLIENT = "first"
OTHER = "second"

LOSSES = {
    "deny": lambda store: store.deny("2002"),
    "move": lambda store: store.assign("2002", OTHER),
    "unassign": lambda store: store.unassign("2002", CLIENT),
    "read only": lambda store: store.add_reader("2002", CLIENT),
    "send taken by the host": lambda store: store.declare(rights(OTHER, none=[CLIENT])),
}


def enqueue(store, chat_id, payload, client_key, now_ms=0, client=CLIENT):
    if isinstance(payload, str):
        payload = Text(payload)
    return outbox.enqueue(
        store, client, chat_id, payload, client_key, now_ms, LIFETIME_MS
    )


def pieces(store, chat_id, texts, client_key, now_ms=0, client=CLIENT):
    return outbox.enqueue_pieces(
        store,
        client,
        chat_id,
        [Text(text) for text in texts],
        client_key,
        now_ms,
        LIFETIME_MS,
    )


def item(store, item_id, now_ms=0, client=CLIENT):
    return outbox.item(store, client, item_id, now_ms)


class Crash(BaseException):
    pass


class FakeChannel:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def send(self, store, chat_id, text, ref):
        self.calls.append((chat_id, text))
        answer = self.answers.pop(0) if self.answers else EXECUTED
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def texts(self):
        return [text for _, text in self.calls]


class OutboxCase(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.bodies = Files(self.path.with_name("outgoing"))
        self.store = self.open()
        self.store.declare(rights(CLIENT, OTHER))
        self.store.assign("2002", CLIENT)
        self.message_id = 3000

    def open(self):
        store = Store(self.path, SCHEMA)
        self.addCleanup(store.close)
        return store

    def start_again(self):
        self.store.close()
        self.store = self.open()
        outbox.recover(self.store, self.bodies)

    def notify(self, chat_id="2002", account_id="1001", reply=True):
        self.message_id += 1
        message = Message(
            chat_id=chat_id,
            account_id=account_id,
            message_id=str(self.message_id),
            sender="Invented Sender",
            sender_key=None,
            text="invented text",
            time_ms=1000,
            is_group=False,
            chat_name="Invented Chat",
        )
        actions = [{"index": 1, "inputs": ["invented_input"]}] if reply else []
        event = {"session": "s1", "key": f"invented-key-{chat_id}", "actions": actions}
        record(self.store, Posted("s1", self.message_id, event), Parsed((message,)))

    def live(self, *chat_ids):
        for chat_id in chat_ids:
            self.notify(chat_id)
            self.store.allow(chat_id)
            self.store.assign(chat_id, CLIENT)

    def state(self, queued):
        found = item(self.store, queued.id)
        assert found is not None
        return found.state

    def shown(self, queued, now_ms=0):
        found = item(self.store, queued.id, now_ms)
        assert found is not None
        return found.state, found.reason


class Queued(OutboxCase):
    def test_new_item_is_queued(self):
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(
            (queued.chat_id, queued.payload, queued.client_key, queued.state),
            ("2002", Text("invented answer"), "key-1", State.QUEUED),
        )
        self.assertEqual(item(self.store, queued.id), queued)

    def test_file_is_an_item_that_is_no_text(self):
        self.store.allow("2002")
        sent = File("invented.png", "a" * 64, "body-1")
        queued = enqueue(self.store, "2002", sent, "key-1")
        self.assertEqual((queued.payload, queued.payload.body), (sent, "body-1"))
        self.assertEqual(item(self.store, queued.id), queued)

    def test_row_holds_a_text_or_a_whole_file_and_never_both_or_neither(self):
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        for text, name, sha256, body in (
            (None, None, None, None),
            ("invented", "a.png", "a" * 64, "body-1"),
            (None, "a.png", None, "body-1"),
            (None, "a.png", "a" * 64, None),
            ("invented", None, None, "body-1"),
        ):
            with (
                self.subTest(text=text, name=name, sha256=sha256, body=body),
                self.assertRaises(sqlite3.IntegrityError),
            ):
                self.store.db.execute(
                    "UPDATE outbox SET text = ?, file_name = ?, file_sha256 = ?,"
                    " file_body = ? WHERE id = ?",
                    (text, name, sha256, body, queued.id),
                )

    def test_same_client_key_with_the_same_file_returns_the_existing_item(self):
        self.live("2002")
        first = enqueue(self.store, "2002", File("a.png", "a" * 64, "body-1"), "key-1")
        again = enqueue(self.store, "2002", File("a.png", "a" * 64, "body-2"), "key-1")
        self.assertEqual((again.id, again.payload.body), (first.id, "body-1"))
        for other in (
            File("b.png", "a" * 64, "body-3"),
            File("a.png", "b" * 64, "body-3"),
            "a.png",
        ):
            with self.subTest(other=other):
                self.assertEqual(
                    enqueue(self.store, "2002", other, "key-1"), ReusedKey()
                )

    def test_file_waits_for_a_chat_that_a_share_can_reach(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", File("a.png", "a" * 64, "body-1"), "key-1")
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_share_target"))

    def test_text_waits_behind_a_file_of_its_chat_whoever_queued_it(self):
        self.store.declare(rights(CLIENT, any=[OTHER]))
        self.live("2002", "2003")
        self.store.add_reader("2002", OTHER)
        enqueue(self.store, "2002", File("a.png", "a" * 64, "body-1"), "key-1")
        enqueue(self.store, "2002", "invented second", "key-2")
        enqueue(self.store, "2002", "invented third", "key-1", client=OTHER)
        enqueue(self.store, "2003", "invented elsewhere", "key-3")
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        while sender.send_next(lambda: 0):
            pass
        self.assertEqual(owner.texts(), ["invented elsewhere"])

    def test_unknown_item_id(self):
        self.assertIsNone(item(self.store, 404))

    def test_same_client_key_returns_the_existing_item(self):
        self.live("2002")
        first = enqueue(self.store, "2002", "invented answer", "key-1")
        again = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(again, first)
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 0)
        sender.send_next(lambda: 0)
        self.assertEqual(owner.texts(), ["invented answer"])
        after = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual((after.id, after.state), (first.id, State.EXECUTED))

    def test_same_client_key_with_other_content_is_refused(self):
        self.live("2002", "2003")
        first = enqueue(self.store, "2002", "invented answer", "key-1")
        for chat_id, text in (("2002", "another text"), ("2003", "invented answer")):
            with self.subTest(chat_id=chat_id, text=text):
                self.assertEqual(
                    enqueue(self.store, chat_id, text, "key-1"), ReusedKey()
                )
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.texts(), ["invented answer"])
        self.assertEqual(self.state(first), State.EXECUTED)


class Sending(OutboxCase):
    def test_sending_is_on_disk_before_the_owner_is_called(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        seen = []

        class Owner:
            def send(_, store, chat_id, text, ref):
                other = Store(self.path, SCHEMA)
                found = item(other, queued.id)
                other.close()
                assert found is not None
                seen.append(found.state)
                return EXECUTED

        Sender(self.store, Owner()).send_next(lambda: 0)
        self.assertEqual(seen, [State.SENDING])

    def test_channel_gets_the_chat_and_the_text(self):
        self.live("2002", "2003")
        enqueue(self.store, "2003", "invented answer", "key-1")
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.calls, [("2003", "invented answer")])


class Outcomes(OutboxCase):
    def test_item_takes_the_outcome_that_the_owner_answers(self):
        answers = (
            (EXECUTED, State.EXECUTED, None),
            (Failed("rejected"), State.FAILED, "rejected"),
            (Unknown(), State.UNKNOWN, None),
        )
        for number, (answer, state, reason) in enumerate(answers):
            with self.subTest(state=state):
                self.live("2002")
                queued = enqueue(self.store, "2002", "invented answer", f"key-{number}")
                sent = Sender(self.store, FakeChannel(answer)).send_next(lambda: 0)
                assert sent is not None
                self.assertEqual((sent.id, sent.state), (queued.id, state))
                self.assertEqual(sent.reason, reason)
                self.assertEqual(item(self.store, queued.id), sent)

    def test_settled_item_is_not_sent_again(self):
        answers = (
            (EXECUTED, State.EXECUTED),
            (Unknown(), State.UNKNOWN),
            (Failed("rejected"), State.FAILED),
            (Failed(None), State.FAILED),
        )
        for number, (answer, state) in enumerate(answers):
            with self.subTest(answer=answer):
                self.live("2002")
                queued = enqueue(self.store, "2002", "invented answer", f"key-{number}")
                owner = FakeChannel(answer)
                sender = Sender(self.store, owner)
                sender.send_next(lambda: 0)
                self.assertIsNone(sender.send_next(lambda: 0))
                self.assertEqual(len(owner.calls), 1)
                self.assertEqual(self.state(queued), state)


class NotConnected(OutboxCase):
    def test_reply_that_the_owner_did_not_send_is_queued_again(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeChannel(NOT_CONNECTED)
        sender = Sender(self.store, owner)
        waiting = sender.send_next(lambda: 0)
        assert waiting is not None
        self.assertEqual(
            (waiting.id, waiting.state, waiting.reason),
            (queued.id, State.QUEUED, "not_connected"),
        )
        sent = sender.send_next(lambda: 0)
        assert sent is not None
        self.assertEqual(
            (sent.id, sent.state, sent.reason), (queued.id, State.EXECUTED, None)
        )
        self.assertEqual(owner.texts(), ["invented answer", "invented answer"])

    def test_try_that_sent_nothing_does_not_count_toward_the_limit(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        sender = Sender(self.store, FakeChannel(*[NOT_CONNECTED] * 10))
        for _ in range(11):
            self.assertIsNotNone(sender.send_next(lambda: 0))
        self.assertEqual(self.state(queued), State.EXECUTED)

    def test_item_queued_again_keeps_its_place_in_its_chat(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2002", "invented second", "key-2")
        owner = FakeChannel(NOT_CONNECTED)
        sender = Sender(self.store, owner)
        for _ in range(3):
            sender.send_next(lambda: 0)
        self.assertEqual(
            owner.texts(), ["invented first", "invented first", "invented second"]
        )

    def test_item_queued_again_leaves_after_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        Sender(self.store, FakeChannel(NOT_CONNECTED)).send_next(lambda: 0)
        self.store.close()
        self.store = self.open()
        Sender(self.store, FakeChannel()).send_next(lambda: 0)
        self.assertEqual(self.state(queued), State.EXECUTED)


class Restart(OutboxCase):
    def crash_while_sending(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        with self.assertRaises(Crash):
            Sender(self.store, FakeChannel(Crash())).send_next(lambda: 0)
        self.assertEqual(self.state(queued), State.SENDING)
        self.start_again()
        return queued

    def test_item_found_in_sending_at_start_becomes_unknown(self):
        queued = self.crash_while_sending()
        self.assertEqual(self.state(queued), State.UNKNOWN)

    def test_unknown_item_is_never_sent_again(self):
        self.crash_while_sending()
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        self.assertIsNone(sender.send_next(lambda: 0))
        outbox.recover(self.store, self.bodies)
        self.assertIsNone(sender.send_next(lambda: 0))
        self.assertEqual(owner.calls, [])

    def test_item_behind_an_unknown_one_still_leaves(self):
        self.crash_while_sending()
        enqueue(self.store, "2002", "invented second", "key-2")
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.texts(), ["invented second"])

    def test_queued_item_leaves_after_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.start_again()
        Sender(self.store, FakeChannel()).send_next(lambda: 0)
        self.assertEqual(self.state(queued), State.EXECUTED)

    def test_settled_item_keeps_its_state_over_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        Sender(self.store, FakeChannel()).send_next(lambda: 0)
        self.start_again()
        self.assertEqual(self.state(queued), State.EXECUTED)


class Bodies(OutboxCase):
    def queue(self, chat_id, key, state="queued"):
        self.bodies.write(key, (b"invented",))
        queued = enqueue(self.store, chat_id, File("a.png", "a" * 64, key), key)
        self.store.db.execute(
            "UPDATE outbox SET state = ? WHERE id = ?", (state, queued.id)
        )
        return queued

    def test_start_keeps_the_bodies_of_the_files_that_wait_and_no_other(self):
        self.live("2002")
        self.queue("2002", "waits")
        sending = self.queue("2002", "sending", "sending")
        for state in ("executed", "failed", "unknown"):
            self.queue("2002", state, state)
        self.bodies.write("nameless", (b"invented",))
        (self.bodies.directory / "broken.partial").write_bytes(b"inv")
        outbox.recover(self.store, self.bodies)
        self.assertEqual(self.bodies.names(), ["waits"])
        self.assertEqual(self.state(sending), State.UNKNOWN)

    def test_body_goes_with_the_end_of_its_file_and_not_before_it_has_a_row(self):
        self.live("2002")
        for state in ("queued", "sending", "executed", "failed", "unknown"):
            self.queue("2002", state, state)
        self.bodies.write("before-its-row", (b"invented",))
        outbox.remove_ended(self.store, self.bodies)
        self.assertEqual(
            sorted(self.bodies.names()), ["before-its-row", "queued", "sending"]
        )


class Order(OutboxCase):
    def test_two_items_for_one_chat_leave_in_the_order_they_came(self):
        self.live("2002", "2003")
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2003", "invented other", "key-2")
        enqueue(self.store, "2002", "invented second", "key-3")
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        while sender.send_next(lambda: 0) is not None:
            pass
        self.assertEqual(
            owner.texts(), ["invented first", "invented other", "invented second"]
        )

    def test_item_waits_behind_the_one_before_it_in_its_chat(self):
        self.notify("2002", reply=False)
        self.store.allow("2002")
        self.live("2003")
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2002", "invented second", "key-2")
        enqueue(self.store, "2003", "invented other", "key-3")
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 0)
        self.assertIsNone(sender.send_next(lambda: 0))
        self.assertEqual(owner.texts(), ["invented other"])
        self.notify("2002")
        sender.send_next(lambda: 0)
        sender.send_next(lambda: 0)
        self.assertEqual(
            owner.texts(), ["invented other", "invented first", "invented second"]
        )


class Gates(OutboxCase):
    def test_text_waits_for_a_chat_without_a_notification(self):
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(
            (queued.state, queued.reason), (State.QUEUED, "no_reply_target")
        )
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: 0))
        self.assertEqual(owner.calls, [])
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_reply_target"))

    def test_text_waits_for_a_chat_whose_notification_takes_no_reply(self):
        self.notify("2002", reply=False)
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_reply_target"))

    def test_reply_to_a_chat_that_is_not_allowed_is_not_queued(self):
        self.notify("2002")
        refused = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(refused, NotServed())
        self.store.allow("2002")
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: 0))
        self.assertEqual(owner.calls, [])

    def test_nothing_leaves_after_another_account_id(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.notify("2002", account_id="1009")
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: 0))
        self.assertEqual((owner.calls, self.state(queued)), ([], State.QUEUED))


class Expiry(OutboxCase):
    def test_reader_sees_an_item_expire_without_a_sender(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1", now_ms=1000)
        last = 1000 + LIFETIME_MS - 1
        self.assertEqual(self.shown(queued, last), (State.QUEUED, None))
        self.assertEqual(self.shown(queued, last + 1), EXPIRED)

    def test_item_leaves_in_the_last_millisecond_of_its_lifetime(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1", now_ms=1000)
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: 1000 + LIFETIME_MS - 1)
        self.assertEqual(owner.texts(), ["invented answer"])
        self.assertEqual(self.shown(queued, 2 * LIFETIME_MS), (State.EXECUTED, None))

    def test_sender_that_wakes_late_sends_nothing(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1", now_ms=1000)
        for late in (1000 + LIFETIME_MS, 5 * LIFETIME_MS):
            owner = FakeChannel()
            sender = Sender(self.store, owner)
            self.assertIsNone(sender.send_next(lambda now_ms=late: now_ms))
            self.assertEqual(owner.calls, [])
            self.assertEqual(self.shown(queued, late), EXPIRED)

    def test_item_that_the_owner_did_not_send_keeps_its_first_deadline(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeChannel(NOT_CONNECTED, NOT_CONNECTED)
        sender = Sender(self.store, owner)
        sender.send_next(lambda: LIFETIME_MS - 2)
        sender.send_next(lambda: LIFETIME_MS - 1)
        self.assertEqual(
            self.shown(queued, LIFETIME_MS - 1), (State.QUEUED, "not_connected")
        )
        self.assertIsNone(sender.send_next(lambda: LIFETIME_MS))
        self.assertEqual(len(owner.calls), 2)
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)

    def test_item_without_a_reply_target_expires_too(self):
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(
            self.shown(queued, LIFETIME_MS - 1), (State.QUEUED, "no_reply_target")
        )
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)
        self.notify("2002")
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: LIFETIME_MS))
        self.assertEqual(owner.calls, [])

    def test_expired_item_does_not_hold_back_the_next_one_of_its_chat(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented first", "key-1", now_ms=0)
        enqueue(self.store, "2002", "invented second", "key-2", now_ms=5000)
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: LIFETIME_MS)
        self.assertEqual(owner.texts(), ["invented second"])

    def test_expired_item_stays_expired_over_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.close()
        self.store = self.open()
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: LIFETIME_MS))
        self.assertEqual(owner.calls, [])
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)

    def test_repeated_client_key_returns_the_expired_item(self):
        self.live("2002")
        first = enqueue(self.store, "2002", "invented answer", "key-1")
        again = enqueue(self.store, "2002", "invented answer", "key-1", LIFETIME_MS)
        self.assertEqual(again.id, first.id)
        self.assertEqual((again.state, again.reason), EXPIRED)
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: LIFETIME_MS))
        self.assertEqual(owner.calls, [])

    def test_sender_that_waited_for_the_store_past_the_lifetime_sends_nothing(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeChannel()
        now = [LIFETIME_MS - 1]
        ready, locked = threading.Event(), threading.Event()

        def send():
            store = Store(self.path, SCHEMA)
            sender = Sender(store, owner)
            ready.set()
            locked.wait()
            sender.send_next(lambda: now[0])
            store.close()

        sending = threading.Thread(target=send)
        sending.start()
        ready.wait()
        with self.store.transaction():
            locked.set()
            time.sleep(0.05)
            now[0] = LIFETIME_MS
        sending.join()
        self.assertEqual(owner.calls, [])
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)

    def test_item_told_as_expired_while_the_sender_claims_it_is_not_sent(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeChannel()
        told = []

        def read():
            store = Store(self.path, SCHEMA)
            told.append(item(store, queued.id, LIFETIME_MS))
            store.close()

        reading = threading.Thread(target=read)

        def clock():
            reading.start()
            reading.join(0.1)
            return LIFETIME_MS - 1

        Sender(self.store, owner).send_next(clock)
        reading.join()
        self.assertEqual(owner.texts(), ["invented answer"])
        self.assertIn(told[0].state, (State.SENDING, State.EXECUTED))

    def test_item_told_as_expired_is_not_sent_after_the_clock_steps_back(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: 0))
        self.assertEqual(owner.calls, [])

    def test_only_a_queued_item_expires(self):
        self.live("2002", "2003")
        on_its_way = enqueue(self.store, "2002", "invented first", "key-1")
        with self.assertRaises(Crash):
            Sender(self.store, FakeChannel(Crash())).send_next(lambda: 0)
        self.start_again()
        sent = enqueue(self.store, "2003", "invented second", "key-2")
        Sender(self.store, FakeChannel()).send_next(lambda: 0)
        late = 5 * LIFETIME_MS
        self.assertEqual(self.shown(on_its_way, late), (State.UNKNOWN, None))
        self.assertEqual(self.shown(sent, late), (State.EXECUTED, None))


class Clients(OutboxCase):
    def sent(self, now_ms=0):
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        while sender.send_next(lambda: now_ms) is not None:
            pass
        return owner.texts()

    def test_one_client_key_of_two_clients_names_two_items(self):
        self.live("2002", "2003")
        self.store.assign("2003", OTHER)
        mine = enqueue(self.store, "2002", "invented first", "key-1")
        other = enqueue(self.store, "2003", "invented second", "key-1", client=OTHER)
        self.assertNotEqual(mine.id, other.id)
        self.assertEqual((mine.chat_id, other.chat_id), ("2002", "2003"))
        self.assertEqual(enqueue(self.store, "2002", "invented first", "key-1"), mine)
        self.assertEqual(self.sent(), ["invented first", "invented second"])

    def test_item_is_found_by_the_client_that_queued_it(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(item(self.store, queued.id), queued)
        self.assertIsNone(item(self.store, queued.id, client=OTHER))

    def test_reply_of_the_former_client_of_a_chat_is_not_sent(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.assign("2002", OTHER)
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))
        self.assertEqual(self.sent(LIFETIME_MS), [])
        self.assertEqual(
            self.shown(queued, LIFETIME_MS), (State.FAILED, "chat_not_allowed")
        )

    def test_reply_of_the_former_client_does_not_hold_back_the_new_one(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented former", "key-1")
        self.store.assign("2002", OTHER)
        enqueue(self.store, "2002", "invented new", "key-1", client=OTHER)
        self.assertEqual(self.sent(), ["invented new"])

    def test_reply_stays_failed_when_its_chat_comes_back(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.assign("2002", OTHER)
        self.store.assign("2002", CLIENT)
        self.assertEqual(self.sent(), [])

    def test_client_that_only_reads_queues_nothing(self):
        self.live("2002")
        self.store.add_reader("2002", OTHER)
        refused = enqueue(self.store, "2002", "invented", "key-1", client=OTHER)
        self.assertEqual(refused, NotServed())
        self.store.assign("2002", OTHER)
        self.assertEqual(enqueue(self.store, "2002", "invented", "key-1"), NotServed())
        self.assertEqual(self.sent(), [])

    def test_reply_of_a_client_that_the_store_does_not_let_send_never_leaves(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.db.execute(
            "UPDATE clients SET send = 'none' WHERE name = ?", (CLIENT,)
        )
        self.assertEqual(self.sent(), [])
        self.store.db.execute("DELETE FROM clients WHERE name = ?", (CLIENT,))
        self.assertEqual(self.sent(), [])

    def test_reply_for_a_chat_that_gave_its_client_up_is_not_sent(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.unassign("2002", CLIENT)
        self.assertEqual(self.sent(), [])

    def test_counts_hold_the_items_of_the_client_that_asks(self):
        self.live("2002", "2003")
        self.store.assign("2003", OTHER)
        enqueue(self.store, "2002", "invented first", "key-1", now_ms=1000)
        enqueue(self.store, "2002", "invented second", "key-2", now_ms=2000)
        enqueue(self.store, "2003", "invented other", "key-1", 500, client=OTHER)
        self.assertEqual(
            outbox.counts(self.store, CLIENT, 3000),
            (dict.fromkeys(State, 0) | {State.QUEUED: 2}, 1000 + LIFETIME_MS),
        )
        self.assertEqual(
            outbox.counts(self.store, OTHER, 3000),
            (dict.fromkeys(State, 0) | {State.QUEUED: 1}, 500 + LIFETIME_MS),
        )
        self.assertEqual(
            outbox.counts(self.store, "third", 3000), (dict.fromkeys(State, 0), None)
        )


class Limit(OutboxCase):
    def test_at_most_ten_leave_in_a_minute(self):
        chats = [str(2000 + number) for number in range(11)]
        self.live(*chats)
        for chat_id in chats:
            enqueue(self.store, chat_id, "invented answer", f"key-{chat_id}")
        owner = FakeChannel()
        sender = Sender(self.store, owner, 10)
        clock = itertools.count().__next__
        for _ in range(10):
            self.assertIsNotNone(sender.send_next(clock))
        self.assertIsNone(sender.send_next(lambda: 59_999))
        self.assertEqual(len(owner.calls), 10)
        self.assertIsNotNone(sender.send_next(lambda: 60_000))
        self.assertIsNone(sender.send_next(lambda: 60_000))
        self.assertEqual(len(owner.calls), 11)

    def test_limit_counts_sends_from_before_a_restart(self):
        self.live("2002")
        for number in range(11):
            enqueue(self.store, "2002", "invented answer", f"key-{number}")
        first = Sender(self.store, FakeChannel(), 10)
        for _ in range(10):
            first.send_next(lambda: 0)
        self.store.close()
        self.store = self.open()
        owner = FakeChannel()
        self.assertIsNone(Sender(self.store, owner, 10).send_next(lambda: 1))
        self.assertEqual(owner.calls, [])

    def test_sender_that_is_told_no_count_holds_nothing_back(self):
        self.live("2002")
        for number in range(25):
            enqueue(self.store, "2002", "invented answer", f"key-{number}")
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        for _ in range(25):
            self.assertIsNotNone(sender.send_next(lambda: 0))
        self.assertEqual(len(owner.calls), 25)

    def test_as_many_leave_in_a_minute_as_the_sender_is_told(self):
        self.live("2002")
        for count in (1, 30, 500):
            with self.subTest(count=count):
                self.assertEqual(self.left_in_a_minute(count), count)

    def left_in_a_minute(self, count):
        start = count * LIFETIME_MS
        for number in range(count + 1):
            enqueue(self.store, "2002", "invented answer", f"{count}-{number}", start)
        owner = FakeChannel()
        sender = Sender(self.store, owner, count)
        while sender.send_next(lambda: start) is not None:
            pass
        self.assertIsNone(sender.send_next(lambda: start + 59_999))
        left = len(owner.calls)
        self.assertIsNotNone(sender.send_next(lambda: start + 60_000))
        return left

    def test_count_of_a_restarted_service_applies_to_what_waits(self):
        self.live("2002")
        for number in range(4):
            enqueue(self.store, "2002", "invented answer", f"key-{number}")
        owner = FakeChannel()
        first = Sender(self.store, owner, 1)
        self.assertIsNotNone(first.send_next(lambda: 0))
        self.assertIsNone(first.send_next(lambda: 1))
        raised = Sender(self.store, owner, 3)
        self.assertIsNotNone(raised.send_next(lambda: 2))
        self.assertIsNotNone(raised.send_next(lambda: 3))
        self.assertIsNone(raised.send_next(lambda: 4))
        self.assertIsNone(Sender(self.store, owner, 2).send_next(lambda: 5))
        self.assertEqual(len(owner.calls), 3)


class Unserved(OutboxCase):
    def test_queued_reply_fails_when_its_chat_is_no_longer_its_clients(self):
        for name, lose in LOSSES.items():
            with self.subTest(name):
                self.store.declare(rights(CLIENT, OTHER))
                self.live("2002")
                self.store.allow("2003")
                self.store.assign("2003", OTHER)
                queued = enqueue(self.store, "2002", "invented answer", f"key-{name}")
                other = enqueue(
                    self.store, "2003", "invented other", f"other-{name}", client=OTHER
                )
                lose(self.store)
                self.assertEqual(self.shown(queued), NOT_ALLOWED)
                kept = item(self.store, other.id, client=OTHER)
                assert kept is not None
                self.assertEqual(kept.state, State.QUEUED)

    def test_reply_beside_the_answers_fails_when_one_of_its_rights_goes(self):
        changes = {
            "deny": lambda: self.store.deny("2002"),
            "unassign": lambda: self.store.unassign("2002", OTHER),
            "any chat taken by the host": lambda: self.store.declare(
                rights(CLIENT, OTHER)
            ),
            "send taken by the host": lambda: self.store.declare(
                rights(CLIENT, none=[OTHER])
            ),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.store.declare(rights(CLIENT, any=[OTHER]))
                self.live("2002")
                self.store.add_reader("2002", OTHER)
                queued = enqueue(
                    self.store, "2002", "invented aside", f"key-{name}", client=OTHER
                )
                change()
                failed = item(self.store, queued.id, client=OTHER)
                assert failed is not None
                self.assertEqual(
                    (failed.state, failed.reason), (State.FAILED, "chat_not_allowed")
                )

    def test_reply_of_the_client_that_answers_outlives_the_right_of_another(self):
        self.live("2002")
        self.store.declare(rights(CLIENT, any=[OTHER]))
        self.store.add_reader("2002", OTHER)
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.declare(rights(CLIENT, OTHER))
        self.assertEqual(self.shown(queued), (State.QUEUED, None))

    def test_reply_to_any_chat_waits_on_when_another_client_answers(self):
        self.live("2002")
        self.store.declare(rights(OTHER, any=[CLIENT]))
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.assign("2002", OTHER)
        self.assertEqual(self.shown(queued), (State.QUEUED, None))
        owner = FakeChannel()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.texts(), ["invented answer"])

    def test_reply_in_flight_when_its_chat_moves_keeps_its_outcome(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")

        class Owner:
            def send(_, store, chat_id, text, ref):
                store.assign("2002", OTHER)
                return EXECUTED

        Sender(self.store, Owner()).send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))

    def test_reply_that_comes_back_unsent_to_a_moved_chat_fails(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")

        class Owner:
            def send(_, store, chat_id, text, ref):
                store.assign("2002", OTHER)
                return NOT_CONNECTED

        Sender(self.store, Owner()).send_next(lambda: 0)
        self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))


FIRST, SECOND, THIRD = "invented first", "invented second", "invented third"


class Pieces(OutboxCase):
    def setUp(self):
        super().setUp()
        self.live("2002")

    def shown_all(self, queued, now_ms=0):
        return [self.shown(piece, now_ms) for piece in queued]

    def sent(self, sender, now_ms=0):
        while sender.send_next(lambda: now_ms) is not None:
            pass

    def test_each_piece_points_at_the_one_before_it(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        self.assertEqual(
            [piece.payload for piece in queued],
            [Text(FIRST), Text(SECOND), Text(THIRD)],
        )
        self.assertEqual(
            [piece.predecessor_id for piece in queued],
            [None, queued[0].id, queued[1].id],
        )
        self.assertEqual(
            [(piece.chat_id, piece.client_key, piece.state) for piece in queued],
            [("2002", "key-1", State.QUEUED)] * 3,
        )
        self.assertEqual([item(self.store, piece.id) for piece in queued], [*queued])

    def test_one_text_is_a_list_of_one(self):
        queued = enqueue(self.store, "2002", FIRST, "key-1")
        self.assertIsNone(queued.predecessor_id)
        self.assertEqual(pieces(self.store, "2002", [FIRST], "key-1"), (queued,))

    def test_pieces_leave_in_their_order(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        owner = FakeChannel()
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.texts(), [FIRST, SECOND, THIRD])
        self.assertEqual(self.shown_all(queued), [(State.EXECUTED, None)] * 3)

    def test_piece_waits_until_the_one_before_it_was_executed(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        owner = FakeChannel(NOT_CONNECTED)
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 0)
        self.assertEqual(
            self.shown_all(queued),
            [(State.QUEUED, "not_connected"), (State.QUEUED, None)],
        )
        self.sent(sender)
        self.assertEqual(owner.texts(), [FIRST, FIRST, SECOND])

    def test_pieces_after_one_that_the_phone_refused_fail(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        later = enqueue(self.store, "2002", "invented later", "key-2")
        owner = FakeChannel(Failed("rejected"))
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.texts(), [FIRST, "invented later"])
        self.assertEqual(
            self.shown_all(queued),
            [(State.FAILED, "rejected"), AFTER_A_FAILURE, AFTER_A_FAILURE],
        )
        self.assertEqual(self.state(later), State.EXECUTED)

    def test_pieces_before_a_refused_one_stay_executed(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        owner = FakeChannel(EXECUTED, Failed("rejected"))
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.texts(), [FIRST, SECOND])
        self.assertEqual(
            self.shown_all(queued),
            [(State.EXECUTED, None), (State.FAILED, "rejected"), AFTER_A_FAILURE],
        )

    def test_pieces_after_one_whose_outcome_is_unknown_fail(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        owner = FakeChannel(Unknown())
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.texts(), [FIRST])
        self.assertEqual(
            self.shown_all(queued),
            [(State.UNKNOWN, None), AFTER_A_FAILURE, AFTER_A_FAILURE],
        )

    def test_pieces_after_an_expired_one_fail(self):
        self.store.allow("2003")
        self.store.assign("2003", CLIENT)
        queued = pieces(self.store, "2003", [FIRST, SECOND, THIRD], "key-1")
        self.assertEqual(
            self.shown_all(queued, LIFETIME_MS - 1),
            [(State.QUEUED, "no_reply_target")] * 3,
        )
        self.assertEqual(
            self.shown_all(queued, LIFETIME_MS),
            [EXPIRED, AFTER_A_FAILURE, AFTER_A_FAILURE],
        )
        self.notify("2003")
        owner = FakeChannel()
        self.sent(Sender(self.store, owner), LIFETIME_MS)
        self.assertEqual(owner.calls, [])

    def test_a_failed_piece_tells_its_client_of_each_piece_after_it(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        told = max(piece.seq for piece in queued)
        self.sent(Sender(self.store, FakeChannel(Failed("rejected"))))
        changed = outbox.changed_after(self.store, CLIENT, told, 10)
        self.assertEqual(
            [(piece.id, piece.state, piece.reason) for piece in changed],
            [
                (queued[0].id, State.FAILED, "rejected"),
                (queued[1].id, *AFTER_A_FAILURE),
                (queued[2].id, *AFTER_A_FAILURE),
            ],
        )

    def test_piece_counts_its_lifetime_from_the_send_of_the_one_before_it(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        for now_ms in (LIFETIME_MS - 1, 2 * LIFETIME_MS - 2, 3 * LIFETIME_MS - 3):
            sender.send_next(lambda now_ms=now_ms: now_ms)
        self.assertEqual(owner.texts(), [FIRST, SECOND, THIRD])
        self.assertEqual(
            self.shown_all(queued, 4 * LIFETIME_MS), [(State.EXECUTED, None)] * 3
        )

    def test_piece_expires_a_lifetime_after_the_send_of_the_one_before_it(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        owner = FakeChannel(EXECUTED, NOT_CONNECTED)
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 1000)
        sender.send_next(lambda: 2000)
        self.assertEqual(
            self.shown_all(queued, 1000 + LIFETIME_MS - 1),
            [
                (State.EXECUTED, None),
                (State.QUEUED, "not_connected"),
                (State.QUEUED, None),
            ],
        )
        self.assertEqual(
            self.shown_all(queued, 1000 + LIFETIME_MS),
            [(State.EXECUTED, None), EXPIRED, AFTER_A_FAILURE],
        )
        self.assertIsNone(sender.send_next(lambda: 1000 + LIFETIME_MS))
        self.assertEqual(owner.texts(), [FIRST, SECOND])

    def test_pieces_of_two_clients_in_one_chat_do_not_mix(self):
        self.store.declare(rights(CLIENT, any=[OTHER]))
        self.store.add_reader("2002", OTHER)
        pieces(self.store, "2002", ["aa1", "aa2", "aa3"], "key-1")
        owner = FakeChannel(EXECUTED, NOT_CONNECTED)
        sender = Sender(self.store, owner)
        for _ in range(2):
            sender.send_next(lambda: 0)
        pieces(self.store, "2002", ["bb1", "bb2", "bb3"], "key-1", client=OTHER)
        pieces(self.store, "2002", ["cc1", "cc2"], "key-2")
        self.store.close()
        self.store = self.open()
        self.sent(Sender(self.store, owner))
        self.assertEqual(
            owner.texts(),
            ["aa1", "aa2", "aa2", "aa3", "bb1", "bb2", "bb3", "cc1", "cc2"],
        )

    def test_piece_does_not_expire_while_the_one_before_it_is_on_its_way(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        seen = []

        class Owner:
            def send(_, store, chat_id, text, ref):
                other = Store(self.path, SCHEMA)
                seen.append(item(other, queued[1].id, 2 * LIFETIME_MS - 2))
                other.close()
                return EXECUTED

        sender = Sender(self.store, Owner())
        sender.send_next(lambda: LIFETIME_MS - 1)
        self.assertEqual((seen[0].state, seen[0].reason), (State.QUEUED, None))
        sender.send_next(lambda: 2 * LIFETIME_MS - 2)
        self.assertEqual(len(seen), 2)
        self.assertEqual(self.state(queued[1]), State.EXECUTED)

    def test_piece_takes_the_lifetime_that_the_sender_is_told(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        owner = FakeChannel(EXECUTED, NOT_CONNECTED)
        sender = Sender(self.store, owner, lifetime_ms=1000)
        sender.send_next(lambda: 5000)
        sender.send_next(lambda: 5500)
        self.assertEqual(self.shown(queued[1], 5999), (State.QUEUED, "not_connected"))
        self.assertEqual(self.shown(queued[1], 6000), EXPIRED)

    def test_list_with_a_text_that_the_store_refuses_stores_nothing(self):
        with self.assertRaises(sqlite3.IntegrityError):
            pieces(self.store, "2002", [FIRST, None, THIRD], "key-1")
        self.assertEqual(
            outbox.counts(self.store, CLIENT, 0), (dict.fromkeys(State, 0), None)
        )
        owner = FakeChannel()
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.calls, [])
        queued = pieces(self.store, "2002", [SECOND], "key-1")
        self.assertEqual([piece.payload for piece in queued], [Text(SECOND)])

    def test_same_key_with_the_same_list_returns_the_same_items(self):
        first = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        self.assertEqual(
            pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1"), first
        )
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 0)
        again = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        self.assertEqual(
            [(piece.id, piece.state) for piece in again],
            [
                (first[0].id, State.EXECUTED),
                (first[1].id, State.QUEUED),
                (first[2].id, State.QUEUED),
            ],
        )
        self.sent(sender)
        self.assertEqual(owner.texts(), [FIRST, SECOND, THIRD])

    def test_same_key_with_another_list_is_refused(self):
        self.live("2003")
        pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        others = (
            ("2002", [FIRST]),
            ("2002", [FIRST, SECOND, THIRD]),
            ("2002", [FIRST, THIRD]),
            ("2002", [SECOND, FIRST]),
            ("2003", [FIRST, SECOND]),
        )
        for chat_id, texts in others:
            with self.subTest(chat_id=chat_id, texts=texts):
                self.assertEqual(
                    pieces(self.store, chat_id, texts, "key-1"), ReusedKey()
                )
        owner = FakeChannel()
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.texts(), [FIRST, SECOND])

    def test_second_piece_leaves_after_a_restart_between_the_two(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        Sender(self.store, FakeChannel()).send_next(lambda: 1000)
        self.store.close()
        self.store = self.open()
        owner = FakeChannel()
        sender = Sender(self.store, owner)
        self.assertEqual(
            self.shown_all(queued, 1000 + LIFETIME_MS - 1),
            [(State.EXECUTED, None), (State.QUEUED, None)],
        )
        sender.send_next(lambda: 1000 + LIFETIME_MS - 1)
        self.assertEqual(owner.texts(), [SECOND])
        self.assertEqual(self.state(queued[1]), State.EXECUTED)

    def test_pieces_after_one_that_a_restart_interrupted_fail(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")
        with self.assertRaises(Crash):
            Sender(self.store, FakeChannel(Crash())).send_next(lambda: 0)
        self.start_again()
        owner = FakeChannel()
        self.sent(Sender(self.store, owner))
        self.assertEqual(owner.calls, [])
        self.assertEqual(
            self.shown_all(queued),
            [(State.UNKNOWN, None), AFTER_A_FAILURE, AFTER_A_FAILURE],
        )

    def test_each_piece_counts_toward_the_sends_of_a_minute(self):
        pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        owner = FakeChannel()
        sender = Sender(self.store, owner, 1)
        self.assertIsNotNone(sender.send_next(lambda: 0))
        self.assertIsNone(sender.send_next(lambda: 59_999))
        self.assertIsNotNone(sender.send_next(lambda: 60_000))
        self.assertEqual(owner.texts(), [FIRST, SECOND])

    def test_reply_of_more_pieces_than_leave_in_one_lifetime_leaves_whole(self):
        texts = [f"invented {count}" for count in range(12)]
        queued = pieces(self.store, "2002", texts, "key-1")
        owner = FakeChannel()
        sender = Sender(self.store, owner, 1, lifetime_ms=90_000)
        for minute in range(12):
            sender.send_next(lambda minute=minute: minute * 60_000)
        self.assertEqual(owner.texts(), texts)
        self.assertEqual(
            self.shown_all(queued, 12 * 60_000), [(State.EXECUTED, None)] * 12
        )

    def test_pieces_that_wait_fail_when_their_chat_moves(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND, THIRD], "key-1")

        class Owner:
            def send(_, store, chat_id, text, ref):
                store.assign("2002", OTHER)
                return EXECUTED

        Sender(self.store, Owner()).send_next(lambda: 0)
        self.assertEqual(
            self.shown_all(queued),
            [(State.EXECUTED, None), NOT_ALLOWED, AFTER_A_FAILURE],
        )

    def test_pieces_behind_one_that_lost_its_chat_fail_for_that_piece(self):
        for name, lose in LOSSES.items():
            with self.subTest(name):
                self.store.declare(rights(CLIENT, OTHER))
                self.live("2002")
                begun = pieces(self.store, "2002", [FIRST, SECOND, THIRD], f"a-{name}")
                Sender(self.store, FakeChannel()).send_next(lambda: 0)
                waiting = pieces(
                    self.store, "2002", [FIRST, SECOND, THIRD], f"b-{name}"
                )
                told = max(piece.seq for piece in waiting)
                lose(self.store)
                self.assertEqual(
                    self.shown_all(begun),
                    [(State.EXECUTED, None), NOT_ALLOWED, AFTER_A_FAILURE],
                )
                self.assertEqual(
                    self.shown_all(waiting),
                    [NOT_ALLOWED, AFTER_A_FAILURE, AFTER_A_FAILURE],
                )
                changed = outbox.changed_after(self.store, CLIENT, told, 10)
                self.assertEqual(
                    [piece.id for piece in changed],
                    [piece.id for piece in (*begun[1:], *waiting)],
                )

    def test_reset_empties_an_outbox_that_holds_pieces(self):
        queued = pieces(self.store, "2002", [FIRST, SECOND], "key-1")
        self.store.reset()
        self.assertIsNone(item(self.store, queued[1].id))


if __name__ == "__main__":
    unittest.main()
