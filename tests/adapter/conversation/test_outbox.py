import tempfile
import unittest
from pathlib import Path

from puppetroid.adapter.conversation import outbox
from puppetroid.adapter.conversation.model import (
    Message,
    Outcome,
    OwnerLost,
    Parsed,
    ReplyResult,
    ReplyTarget,
    ReusedKey,
    State,
)
from puppetroid.adapter.conversation.outbox import Sender
from puppetroid.adapter.conversation.store import Store

EXECUTED = ReplyResult(Outcome.EXECUTED)
NOT_CONNECTED = ReplyResult(Outcome.FAILED, "not_connected")
LIFETIME_MS = 600_000
EXPIRED = (State.FAILED, "expired")


CLIENT = "first"
OTHER = "second"


def enqueue(store, chat_id, text, client_key, now_ms=0, client=CLIENT):
    return outbox.enqueue(store, client, chat_id, text, client_key, now_ms, LIFETIME_MS)


def item(store, item_id, now_ms=0, client=CLIENT):
    return outbox.item(store, client, item_id, now_ms)


class Crash(BaseException):
    pass


class FakeOwner:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def reply(self, target, text):
        self.calls.append((target, text))
        answer = self.answers.pop(0) if self.answers else EXECUTED
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def texts(self):
        return [text for _, text in self.calls]


def target(chat_id):
    return ReplyTarget("invented-session", f"invented-key-{chat_id}", 1)


class OutboxCase(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.store = self.open()
        self.store.assign("2002", CLIENT)
        self.message_id = 3000

    def open(self):
        store = Store(self.path)
        self.addCleanup(store.close)
        return store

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
        reply_target = target(chat_id) if reply else None
        self.store.record("s1", self.message_id, Parsed((message,), reply_target))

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
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(
            (queued.chat_id, queued.text, queued.client_key, queued.state),
            ("2002", "invented answer", "key-1", State.QUEUED),
        )
        self.assertEqual(item(self.store, queued.id), queued)

    def test_unknown_item_id(self):
        self.assertIsNone(item(self.store, 404))

    def test_same_client_key_returns_the_existing_item(self):
        self.live("2002")
        first = enqueue(self.store, "2002", "invented answer", "key-1")
        again = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(again, first)
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        sender.send_next(0)
        sender.send_next(0)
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
        owner = FakeOwner()
        Sender(self.store, owner).send_next(0)
        self.assertEqual(owner.texts(), ["invented answer"])
        self.assertEqual(self.state(first), State.EXECUTED)


class Sending(OutboxCase):
    def test_sending_is_on_disk_before_the_owner_is_called(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        seen = []

        class Owner:
            def reply(_, target, text):
                other = Store(self.path)
                found = item(other, queued.id)
                other.close()
                assert found is not None
                seen.append(found.state)
                return EXECUTED

        Sender(self.store, Owner()).send_next(0)
        self.assertEqual(seen, [State.SENDING])

    def test_owner_gets_the_reply_target_of_the_chat_and_the_text(self):
        self.live("2002", "2003")
        enqueue(self.store, "2003", "invented answer", "key-1")
        owner = FakeOwner()
        Sender(self.store, owner).send_next(0)
        self.assertEqual(owner.calls, [(target("2003"), "invented answer")])

    def test_reply_goes_to_the_newest_notification_of_the_chat(self):
        self.live("2002")
        newest = ReplyTarget("s2", "invented-newer-key", 1)
        message = self.store.messages("2002")[0].message
        self.store.record("s2", 1, Parsed((message,), newest))
        enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner()
        Sender(self.store, owner).send_next(0)
        self.assertEqual(owner.calls, [(newest, "invented answer")])


class Outcomes(OutboxCase):
    def test_item_takes_the_outcome_that_the_owner_answers(self):
        answers = {
            State.EXECUTED: EXECUTED,
            State.FAILED: ReplyResult(Outcome.FAILED, "rejected"),
            State.UNKNOWN: ReplyResult(Outcome.UNKNOWN),
        }
        for number, (state, answer) in enumerate(answers.items()):
            with self.subTest(state=state):
                self.live("2002")
                queued = enqueue(self.store, "2002", "invented answer", f"key-{number}")
                sent = Sender(self.store, FakeOwner(answer)).send_next(0)
                assert sent is not None
                self.assertEqual((sent.id, sent.state), (queued.id, state))
                self.assertEqual(sent.reason, answer.reason)
                self.assertEqual(item(self.store, queued.id), sent)

    def test_item_is_unknown_when_the_owner_is_lost_during_the_wait(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner(OwnerLost())
        sender = Sender(self.store, owner)
        sender.send_next(0)
        self.assertEqual(self.state(queued), State.UNKNOWN)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual(len(owner.calls), 1)

    def test_settled_item_is_not_sent_again(self):
        answers = (
            EXECUTED,
            ReplyResult(Outcome.UNKNOWN),
            ReplyResult(Outcome.FAILED, "rejected"),
            ReplyResult(Outcome.FAILED),
        )
        for number, answer in enumerate(answers):
            with self.subTest(outcome=answer.outcome, reason=answer.reason):
                self.live("2002")
                queued = enqueue(self.store, "2002", "invented answer", f"key-{number}")
                owner = FakeOwner(answer)
                sender = Sender(self.store, owner)
                sender.send_next(0)
                self.assertIsNone(sender.send_next(0))
                self.assertEqual(len(owner.calls), 1)
                self.assertEqual(self.state(queued), State(answer.outcome.value))


class NotConnected(OutboxCase):
    def test_reply_that_the_owner_did_not_send_is_queued_again(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner(NOT_CONNECTED)
        sender = Sender(self.store, owner)
        waiting = sender.send_next(0)
        assert waiting is not None
        self.assertEqual(
            (waiting.id, waiting.state, waiting.reason),
            (queued.id, State.QUEUED, "not_connected"),
        )
        sent = sender.send_next(0)
        assert sent is not None
        self.assertEqual(
            (sent.id, sent.state, sent.reason), (queued.id, State.EXECUTED, None)
        )
        self.assertEqual(owner.texts(), ["invented answer", "invented answer"])

    def test_try_that_sent_nothing_does_not_count_toward_the_limit(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        sender = Sender(self.store, FakeOwner(*[NOT_CONNECTED] * 10))
        for _ in range(11):
            self.assertIsNotNone(sender.send_next(0))
        self.assertEqual(self.state(queued), State.EXECUTED)

    def test_item_queued_again_keeps_its_place_in_its_chat(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2002", "invented second", "key-2")
        owner = FakeOwner(NOT_CONNECTED)
        sender = Sender(self.store, owner)
        for _ in range(3):
            sender.send_next(0)
        self.assertEqual(
            owner.texts(), ["invented first", "invented first", "invented second"]
        )

    def test_item_queued_again_leaves_after_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        Sender(self.store, FakeOwner(NOT_CONNECTED)).send_next(0)
        self.store.close()
        self.store = self.open()
        Sender(self.store, FakeOwner()).send_next(0)
        self.assertEqual(self.state(queued), State.EXECUTED)


class SessionEnded(OutboxCase):
    def test_chats_of_an_ended_session_wait_for_a_newer_notification(self):
        self.live("2002", "2003")
        first = enqueue(self.store, "2002", "invented first", "key-1")
        same_chat = enqueue(self.store, "2002", "invented second", "key-2")
        same_session = enqueue(self.store, "2003", "invented other", "key-3")
        owner = FakeOwner(ReplyResult(Outcome.FAILED, "session_ended"))
        sender = Sender(self.store, owner)
        sender.send_next(0)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual(owner.texts(), ["invented first"])
        self.assertEqual(
            [self.shown(queued) for queued in (first, same_chat, same_session)],
            [(State.QUEUED, "no_reply_target")] * 3,
        )
        self.notify("2002")
        sender.send_next(0)
        sender.send_next(0)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual(
            owner.texts(), ["invented first", "invented first", "invented second"]
        )
        self.assertEqual(
            [self.shown(queued) for queued in (first, same_chat)],
            [(State.EXECUTED, None)] * 2,
        )

    def test_newer_session_of_a_chat_keeps_its_reply_target(self):
        self.live("2002", "2003")
        newer = ReplyTarget("invented-newer-session", "invented-newer-key", 1)
        message = self.store.messages("2003")[0].message
        self.store.record("invented-newer-session", 1, Parsed((message,), newer))
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2003", "invented other", "key-2")
        owner = FakeOwner(ReplyResult(Outcome.FAILED, "session_ended"))
        sender = Sender(self.store, owner)
        sender.send_next(0)
        sender.send_next(0)
        self.assertEqual(owner.calls[1], (newer, "invented other"))


class Restart(OutboxCase):
    def crash_while_sending(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        with self.assertRaises(Crash):
            Sender(self.store, FakeOwner(Crash())).send_next(0)
        self.assertEqual(self.state(queued), State.SENDING)
        self.store.close()
        self.store = self.open()
        return queued

    def test_item_found_in_sending_at_start_becomes_unknown(self):
        queued = self.crash_while_sending()
        Sender(self.store, FakeOwner())
        self.assertEqual(self.state(queued), State.UNKNOWN)

    def test_unknown_item_is_never_sent_again(self):
        self.crash_while_sending()
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        self.assertIsNone(sender.send_next(0))
        Sender(self.store, owner)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual(owner.calls, [])

    def test_item_behind_an_unknown_one_still_leaves(self):
        self.crash_while_sending()
        enqueue(self.store, "2002", "invented second", "key-2")
        owner = FakeOwner()
        Sender(self.store, owner).send_next(0)
        self.assertEqual(owner.texts(), ["invented second"])

    def test_queued_item_leaves_after_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.close()
        self.store = self.open()
        Sender(self.store, FakeOwner()).send_next(0)
        self.assertEqual(self.state(queued), State.EXECUTED)

    def test_settled_item_keeps_its_state_over_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        Sender(self.store, FakeOwner()).send_next(0)
        Sender(self.store, FakeOwner())
        self.assertEqual(self.state(queued), State.EXECUTED)


class Order(OutboxCase):
    def test_two_items_for_one_chat_leave_in_the_order_they_came(self):
        self.live("2002", "2003")
        enqueue(self.store, "2002", "invented first", "key-1")
        enqueue(self.store, "2003", "invented other", "key-2")
        enqueue(self.store, "2002", "invented second", "key-3")
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        while sender.send_next(0) is not None:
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
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        sender.send_next(0)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual(owner.texts(), ["invented other"])
        self.notify("2002")
        sender.send_next(0)
        sender.send_next(0)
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
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(0))
        self.assertEqual(owner.calls, [])
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_reply_target"))

    def test_text_waits_for_a_chat_whose_notification_takes_no_reply(self):
        self.notify("2002", reply=False)
        self.store.allow("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_reply_target"))

    def test_nothing_leaves_for_a_chat_that_is_not_allowed(self):
        self.notify("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        self.assertIsNone(sender.send_next(0))
        self.assertEqual((owner.calls, self.state(queued)), ([], State.QUEUED))
        self.store.allow("2002")
        sender.send_next(0)
        self.assertEqual(self.state(queued), State.EXECUTED)

    def test_text_leaves_for_a_chat_that_serves_chosen_senders_only(self):
        self.notify("2002")
        self.store.allow_senders("2002", ["invented-sender-key"])
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner()
        Sender(self.store, owner).send_next(0)
        self.assertEqual(
            (owner.calls, self.state(queued)),
            ([(target("2002"), "invented answer")], State.EXECUTED),
        )

    def test_nothing_leaves_once_no_sender_of_a_chat_is_allowed(self):
        self.notify("2002")
        self.store.allow_senders("2002", ["invented-sender-key"])
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.deny_senders("2002", ["invented-sender-key"])
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(0))
        self.assertEqual((owner.calls, self.state(queued)), ([], State.FAILED))

    def test_nothing_leaves_after_another_account_id(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.notify("2002", account_id="1009")
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(0))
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
        owner = FakeOwner()
        Sender(self.store, owner).send_next(1000 + LIFETIME_MS - 1)
        self.assertEqual(owner.texts(), ["invented answer"])
        self.assertEqual(self.shown(queued, 2 * LIFETIME_MS), (State.EXECUTED, None))

    def test_sender_that_wakes_late_sends_nothing(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1", now_ms=1000)
        for late in (1000 + LIFETIME_MS, 5 * LIFETIME_MS):
            owner = FakeOwner()
            self.assertIsNone(Sender(self.store, owner).send_next(late))
            self.assertEqual(owner.calls, [])
            self.assertEqual(self.shown(queued, late), EXPIRED)

    def test_item_that_the_owner_did_not_send_keeps_its_first_deadline(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        owner = FakeOwner(NOT_CONNECTED, NOT_CONNECTED)
        sender = Sender(self.store, owner)
        sender.send_next(LIFETIME_MS - 2)
        sender.send_next(LIFETIME_MS - 1)
        self.assertEqual(
            self.shown(queued, LIFETIME_MS - 1), (State.QUEUED, "not_connected")
        )
        self.assertIsNone(sender.send_next(LIFETIME_MS))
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
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(LIFETIME_MS))
        self.assertEqual(owner.calls, [])

    def test_expired_item_does_not_hold_back_the_next_one_of_its_chat(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented first", "key-1", now_ms=0)
        enqueue(self.store, "2002", "invented second", "key-2", now_ms=5000)
        owner = FakeOwner()
        Sender(self.store, owner).send_next(LIFETIME_MS)
        self.assertEqual(owner.texts(), ["invented second"])

    def test_expired_item_stays_expired_over_a_restart(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.close()
        self.store = self.open()
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(LIFETIME_MS))
        self.assertEqual(owner.calls, [])
        self.assertEqual(self.shown(queued, LIFETIME_MS), EXPIRED)

    def test_repeated_client_key_returns_the_expired_item(self):
        self.live("2002")
        first = enqueue(self.store, "2002", "invented answer", "key-1")
        again = enqueue(self.store, "2002", "invented answer", "key-1", LIFETIME_MS)
        self.assertEqual(again.id, first.id)
        self.assertEqual((again.state, again.reason), EXPIRED)
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(LIFETIME_MS))
        self.assertEqual(owner.calls, [])

    def test_only_a_queued_item_expires(self):
        self.live("2002", "2003")
        on_its_way = enqueue(self.store, "2002", "invented first", "key-1")
        with self.assertRaises(Crash):
            Sender(self.store, FakeOwner(Crash())).send_next(0)
        sent = enqueue(self.store, "2003", "invented second", "key-2")
        Sender(self.store, FakeOwner()).send_next(0)
        late = 5 * LIFETIME_MS
        self.assertEqual(self.shown(on_its_way, late), (State.UNKNOWN, None))
        self.assertEqual(self.shown(sent, late), (State.EXECUTED, None))


class Clients(OutboxCase):
    def sent(self, now_ms=0):
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        while sender.send_next(now_ms) is not None:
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

    def test_reply_for_a_chat_that_gave_its_client_up_is_not_sent(self):
        self.live("2002")
        enqueue(self.store, "2002", "invented answer", "key-1")
        self.store.unassign("2002")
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
        owner = FakeOwner()
        sender = Sender(self.store, owner)
        for now_ms in range(10):
            self.assertIsNotNone(sender.send_next(now_ms))
        self.assertIsNone(sender.send_next(59_999))
        self.assertEqual(len(owner.calls), 10)
        self.assertIsNotNone(sender.send_next(60_000))
        self.assertIsNone(sender.send_next(60_000))
        self.assertEqual(len(owner.calls), 11)

    def test_limit_counts_sends_from_before_a_restart(self):
        self.live("2002")
        for number in range(11):
            enqueue(self.store, "2002", "invented answer", f"key-{number}")
        first = Sender(self.store, FakeOwner())
        for _ in range(10):
            first.send_next(0)
        self.store.close()
        self.store = self.open()
        owner = FakeOwner()
        self.assertIsNone(Sender(self.store, owner).send_next(1))
        self.assertEqual(owner.calls, [])


class Unserved(OutboxCase):
    def test_queued_reply_fails_when_its_chat_is_no_longer_its_clients(self):
        changes = {
            "deny": lambda: self.store.deny("2002"),
            "move": lambda: self.store.assign("2002", OTHER),
            "unassign": lambda: self.store.unassign("2002"),
            "deny the last sender": lambda: self.store.deny_senders("2002", ["key-a"]),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.live("2002", "2003")
                self.store.allow_senders("2002", ["key-a"])
                queued = enqueue(self.store, "2002", "invented answer", f"key-{name}")
                other = enqueue(self.store, "2003", "invented other", f"other-{name}")
                change()
                self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))
                self.assertEqual(self.shown(other)[0], State.QUEUED)

    def test_reply_in_flight_when_its_chat_moves_keeps_its_outcome(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        store = self.store

        class Owner:
            def reply(_, target, text):
                store.assign("2002", OTHER)
                return EXECUTED

        Sender(self.store, Owner()).send_next(0)
        self.assertEqual(self.shown(queued), (State.EXECUTED, None))

    def test_reply_that_comes_back_unsent_to_a_moved_chat_fails(self):
        self.live("2002")
        queued = enqueue(self.store, "2002", "invented answer", "key-1")
        store = self.store

        class Owner:
            def reply(_, target, text):
                store.assign("2002", OTHER)
                return NOT_CONNECTED

        Sender(self.store, Owner()).send_next(0)
        self.assertEqual(self.shown(queued), (State.FAILED, "chat_not_allowed"))


if __name__ == "__main__":
    unittest.main()
