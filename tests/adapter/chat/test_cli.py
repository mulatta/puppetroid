import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from invented import APP, ingest, parse, posted, rights

from puppetroid.adapter import COMMAND_FD
from puppetroid.adapter.chat.cli import bodies, command, database, files, main, parser
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    Arrived,
    Client,
    Item,
    Kept,
    ParseFailure,
    Query,
    Read,
    Rights,
    Send,
    Stored,
)
from puppetroid.adapter.chat.notification import SCHEMA, Cursor, cursor, record
from puppetroid.adapter.chat.outbox import clock_ms, enqueue, item
from puppetroid.adapter.chat.payload import File, Text
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.notifications import Posted


def arrived(store, client, after=0, limit=100):
    found = store.find(Client(client), Query(Arrived(after), limit=limit))
    return list(found.messages)


class ChatsCase(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_chats(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(APP, ["--state-dir", str(self.state), "chats", *words])
        return code, out.getvalue(), err.getvalue()

    def rows(self):
        code, out, _ = self.run_chats("list")
        self.assertEqual(code, 0)
        return [line.split("\t") for line in out.splitlines()]

    def notify(self):
        store = Store(database(self.state), SCHEMA)
        ingest(store, posted(1, 3001, "2002"))
        ingest(store, posted(2, 3002, "2003", is_group=True))
        store.close()

    def declare(self, *listed, **others):
        store = Store(database(self.state), SCHEMA)
        store.declare(rights(*listed, **others))
        store.close()


class Chats(ChatsCase):
    def test_no_chat_is_known_at_first(self):
        self.assertEqual(self.rows(), [])

    def test_chat_that_posted_a_notification_is_listed_and_not_allowed(self):
        self.notify()
        self.assertEqual(
            self.rows(),
            [
                [
                    "2002",
                    "unlisted",
                    "direct",
                    "-",
                    "-",
                    "-",
                    "-",
                    "Invented Chat 2002",
                ],
                ["2003", "unlisted", "group", "-", "-", "-", "-", "Invented Chat 2003"],
            ],
        )

    def test_allow_and_deny_change_one_chat(self):
        self.notify()
        self.declare("first")
        self.assertEqual(
            self.run_chats("allow", "2003", "--send", "first"), (0, "", "")
        )
        self.assertEqual([row[1] for row in self.rows()], ["unlisted", "allowed"])
        self.assertEqual(self.run_chats("allow", "2003"), (0, "", ""))
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual([row[1] for row in self.rows()], ["unlisted", "denied"])

    def test_chat_can_be_allowed_before_its_first_notification(self):
        code, out, err = self.run_chats("allow", "2004")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("no message", err)
        self.assertEqual(
            self.rows(), [["2004", "allowed", "unknown", "-", "-", "-", "-", ""]]
        )

    def test_chat_id_that_is_no_number_is_refused(self):
        for chat_id in ("Invented Chat", "+", "82+10", "+821000000001,", ",5550100"):
            for word in ("allow", "deny"):
                with (
                    self.subTest(chat_id=chat_id, word=word),
                    self.assertRaises(SystemExit) as exit,
                ):
                    self.run_chats(word, chat_id)
                self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.rows(), [])

    def test_chat_id_may_be_a_phone_number_or_several(self):
        for chat_id in ("+821000000001,+821000000002", "+821000000001", "5550100"):
            with self.subTest(chat_id=chat_id):
                self.assertEqual(self.run_chats("allow", chat_id)[0], 0)
        self.assertEqual(
            [row[0] for row in self.rows()],
            ["5550100", "+821000000001", "+821000000001,+821000000002"],
        )


class Aliases(ChatsCase):
    def aliases(self):
        return {row[0]: row[3] for row in self.rows()}

    def test_alias_is_set_listed_and_cleared(self):
        self.notify()
        self.assertEqual(self.run_chats("alias", "2003", "invented-alias"), (0, "", ""))
        self.assertEqual(self.aliases(), {"2002": "-", "2003": "invented-alias"})
        self.assertEqual(self.run_chats("alias", "2003", "invented-alias"), (0, "", ""))
        self.assertEqual(self.run_chats("alias", "2003", "--clear"), (0, "", ""))
        self.assertEqual(self.run_chats("alias", "2003", "--clear"), (0, "", ""))
        self.assertEqual(self.aliases(), {"2002": "-", "2003": "-"})

    def test_allow_gives_an_alias_with_the_rest(self):
        self.notify()
        self.declare("first")
        words = ("allow", "2003", "--send", "first", "--alias", "invented-alias")
        for _ in range(2):
            self.assertEqual(self.run_chats(*words), (0, "", ""))
            self.assertEqual(
                self.rows()[1][1:6],
                ["allowed", "group", "invented-alias", "first", "-"],
            )

    def test_allow_with_an_alias_that_is_refused_changes_nothing(self):
        self.notify()
        self.declare("first")
        self.run_chats("alias", "2003", "invented-alias")
        before = self.rows()
        for chat_id, said in (("2002", "chats alias 2003 --clear"), ("2004", "alias")):
            with self.subTest(chat_id=chat_id):
                code, out, err = self.run_chats(
                    "allow", chat_id, "--send", "first", "--alias", "invented-alias"
                )
                self.assertEqual((code, out), (1, ""))
                self.assertIn(said, err)
                self.assertEqual(self.rows(), before)

    def test_alias_of_another_chat_is_refused_and_names_that_chat(self):
        self.notify()
        self.run_chats("alias", "2003", "invented-alias")
        code, out, err = self.run_chats("alias", "2002", "invented-alias")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("chats alias 2003 --clear", err)
        self.assertEqual(self.aliases(), {"2002": "-", "2003": "invented-alias"})

    def test_chat_that_posted_no_notification_takes_no_alias(self):
        for words in (("invented-alias",), ("--clear",)):
            with self.subTest(words=words):
                code, out, err = self.run_chats("alias", "2004", *words)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("no message", err)
        self.assertEqual(self.rows(), [])

    def test_alias_that_could_be_a_chat_id_is_refused(self):
        self.notify()
        for alias in ("2004", "Invented", "a" * 33, ""):
            with self.subTest(alias=alias), self.assertRaises(SystemExit) as exit:
                self.run_chats("alias", "2003", alias)
            self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.aliases(), {"2002": "-", "2003": "-"})

    def test_alias_is_either_set_or_cleared(self):
        self.notify()
        for words in ((), ("invented-alias", "--clear")):
            with self.subTest(words=words), self.assertRaises(SystemExit) as exit:
                self.run_chats("alias", "2003", *words)
            self.assertEqual(exit.exception.code, 2)


class Clients(ChatsCase):
    def setUp(self):
        super().setUp()
        self.notify()
        self.declare("first", "second")

    def clients(self, chat_id="2003"):
        (found,) = [row[1:2] + row[4:6] for row in self.rows() if row[0] == chat_id]
        return found

    def allow(self, *words, chat_id="2003"):
        code, out, err = self.run_chats("allow", chat_id, *words)
        self.assertEqual((code, out), (0, ""))
        return err

    def test_chat_has_no_client_at_first(self):
        self.assertEqual(self.clients(), ["unlisted", "-", "-"])

    def test_client_reads_the_chat_and_answers_in_it(self):
        for _ in range(2):
            self.assertEqual(self.allow("--send", "first"), "")
            self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_readers_are_added_to_the_client_that_answers(self):
        self.declare("first", "second", "third")
        self.allow("--send", "first")
        for _ in range(2):
            self.assertEqual(self.allow("--read", "third", "--read", "second"), "")
            self.assertEqual(self.clients(), ["allowed", "first", "second,third"])

    def test_chat_may_have_only_a_reader(self):
        self.assertEqual(self.allow("--read", "first"), "")
        self.assertEqual(self.clients(), ["allowed", "-", "first"])

    def test_client_that_answered_before_stays_a_reader_and_is_named(self):
        self.allow("--send", "first")
        err = self.allow("--send", "second")
        self.assertIn("first", err)
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_client_that_answered_before_and_sends_to_any_chat_is_told_so(self):
        self.declare("second", any=["first"])
        for words in (("--send", "second"), ("--read", "first")):
            with self.subTest(words=words):
                self.allow("--send", "first")
                err = self.allow(*words)
                self.assertIn("first", err)
                self.assertNotIn("not sent", err)
                self.assertIn("still sends", err)

    def test_client_that_answered_before_is_named_once_beside_its_reader_option(self):
        self.allow("--send", "first")
        err = self.allow("--send", "second", "--read", "first")
        self.assertEqual(err.count("not sent"), 1)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_client_named_as_a_reader_answers_no_longer_and_is_named(self):
        self.allow("--send", "first")
        err = self.allow("--read", "first")
        self.assertIn("first", err)
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "-", "first"])

    def test_one_client_is_named_to_answer_or_to_read(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_chats("allow", "2003", "--send", "first", "--read", "first")
        self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.clients(), ["unlisted", "-", "-"])

    def test_client_that_the_service_did_not_declare_is_refused(self):
        for option in ("--send", "--read"):
            with self.subTest(option=option):
                code, out, err = self.run_chats("allow", "2003", option, "frist")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("first, second", err)
                self.assertEqual(self.clients(), ["unlisted", "-", "-"])

    def test_client_that_the_host_lets_only_read_is_no_client_that_answers(self):
        self.declare("first", none=["second"])
        self.allow("--send", "first")
        code, out, err = self.run_chats("allow", "2003", "--send", "second")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--read second", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])
        self.assertEqual(self.allow("--read", "second"), "")
        self.assertEqual(self.clients(), ["allowed", "first", "second"])
        self.assertEqual(self.run_chats("list")[2], "")

    def test_list_names_a_client_that_answers_and_may_no_longer_send(self):
        self.allow("--send", "first")
        self.declare("second", none=["first"])
        code, _, err = self.run_chats("list")
        self.assertEqual(code, 0)
        self.assertIn("first", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_no_client_is_taken_before_the_service_declared_one(self):
        self.declare()
        code, out, err = self.run_chats("allow", "2003", "--send", "first")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("none", err)
        self.assertEqual(self.clients(), ["unlisted", "-", "-"])

    def test_allowed_chat_without_a_client_says_that_nobody_is_served(self):
        self.assertIn("chats allow 2003 --send", self.allow())

    def test_chat_takes_a_client_before_its_first_notification(self):
        self.assertIn("no message", self.allow("--send", "first", chat_id="2004"))
        self.assertEqual(self.clients("2004"), ["allowed", "first", "-"])

    def test_one_client_is_taken_off_the_chat(self):
        self.allow("--send", "first", "--read", "second")
        self.assertEqual(
            self.run_chats("deny", "2003", "--client", "second"), (0, "", "")
        )
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_client_that_answers_is_taken_off_the_chat_and_the_others_read_on(self):
        self.allow("--send", "first", "--read", "second")
        code, out, err = self.run_chats("deny", "2003", "--client", "first")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "-", "second"])

    def test_last_client_is_taken_off_the_chat_and_nobody_is_served(self):
        self.allow("--read", "first", "--read", "second")
        code, out, err = self.run_chats(
            "deny", "2003", "--client", "first", "--client", "second"
        )
        self.assertEqual((code, out), (0, ""))
        self.assertIn("nobody", err)
        self.assertEqual(self.clients(), ["allowed", "-", "-"])

    def test_client_that_reads_any_chat_is_listed_and_taken_off(self):
        store = Store(database(self.state), SCHEMA)
        store.declare(
            {
                "first": Rights(Send.LISTED),
                "second": Rights(Send.ANY, Read.ANY),
            }
        )
        store.close()
        self.assertEqual(self.clients(), ["unlisted", "-", "second"])
        self.assertEqual(self.allow("--send", "first"), "")
        self.assertEqual(self.clients(), ["allowed", "first", "second"])
        self.assertEqual(
            self.run_chats("deny", "2003", "--client", "second"), (0, "", "")
        )
        self.assertEqual(self.clients(), ["allowed", "first", "-"])
        self.assertEqual(self.clients("2002"), ["unlisted", "-", "second"])
        self.assertEqual(self.run_chats("deny", "2002"), (0, "", ""))
        self.assertEqual(self.clients("2002"), ["denied", "-", "-"])

    def test_chat_is_closed_to_one_client_before_its_first_message(self):
        reads_any = rights("first") | {"second": Rights(Send.ANY, Read.ANY)}
        for case, before, denied in (
            ("new chat", reads_any, False),
            ("denied to everybody", reads_any, True),
            ("before the right", rights("first", "second"), False),
        ):
            with self.subTest(case):
                state = Path(self.enterContext(tempfile.TemporaryDirectory()))
                self.state = state
                store = Store(database(state), SCHEMA)
                self.addCleanup(store.close)
                store.declare(before)
                if denied:
                    store.deny("2004")
                code, out, err = self.run_chats("deny", "2004", "--client", "second")
                self.assertEqual((code, out), (0, ""), err)
                store.declare(reads_any)
                self.allow("--send", "first", chat_id="2004")
                ingest(store, posted(1, 3001, "2004"))
                self.assertEqual(len(arrived(store, "first")), 1)
                self.assertEqual(arrived(store, "second"), [])

    def closed_to(self, chat_id="2003"):
        return [row[6] for row in self.rows() if row[0] == chat_id]

    def test_chat_that_is_closed_to_some_clients_names_them(self):
        self.assertEqual(self.closed_to(), ["-"])
        self.run_chats("deny", "2003", "--client", "second", "--client", "first")
        self.assertEqual(self.closed_to(), ["first,second"])
        self.allow("--read", "second")
        self.assertEqual(self.closed_to(), ["first"])
        self.run_chats("deny", "2003")
        self.assertEqual(self.closed_to(), ["first"])

    def test_chat_that_is_closed_before_its_first_message_is_listed(self):
        for chat_id, words, state, closed_to in (
            ("2004", ("--client", "second"), "unlisted", "second"),
            ("2005", (), "denied", "-"),
        ):
            with self.subTest(chat_id):
                code, out, err = self.run_chats("deny", chat_id, *words)
                self.assertEqual((code, out), (0, ""))
                self.assertIn("no message", err)
                self.assertEqual(self.clients(chat_id), [state, "-", "-"])
                self.assertEqual(self.closed_to(chat_id), [closed_to])

    def test_client_that_nobody_declared_is_named_and_none_is_taken_off(self):
        self.allow("--send", "first")
        code, out, err = self.run_chats(
            "deny", "2003", "--client", "first", "--client", "frist"
        )
        self.assertEqual((code, out), (1, ""))
        self.assertIn("frist", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_denied_chat_forgets_its_clients(self):
        self.allow("--send", "first", "--read", "second")
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual(self.clients(), ["denied", "-", "-"])
        self.allow("--send", "first")
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_closed_chat_that_opens_again_names_the_clients_it_kept(self):
        store = Store(database(self.state), SCHEMA)
        store.assign("2003", "first")
        store.add_reader("2003", "second")
        store.close()
        err = self.allow("--send", "first")
        self.assertIn("second", err)
        self.assertNotIn("first", err)
        self.assertEqual(self.allow("--send", "first"), "")

    def test_closed_chat_that_opens_for_a_reader_names_the_client_that_answers(self):
        store = Store(database(self.state), SCHEMA)
        store.assign("2003", "first")
        store.close()
        self.assertIn("first answers", self.allow("--read", "second"))
        self.assertEqual(self.clients(), ["allowed", "first", "second"])

    def test_allow_is_seen_whole_or_not_at_all(self):
        store = Store(database(self.state), SCHEMA)
        self.addCleanup(store.close)
        store.assign("2003", "first")
        seen = []
        for name in ("allow", "assign", "add_reader"):
            change = getattr(Store, name)

            def changed(*given, change=change):
                done = change(*given)
                seen.append((store.allowed("2003"), store.assigned()["2003"].answers))
                return done

            self.enterContext(mock.patch.object(Store, name, changed))
        self.allow("--send", "second", "--read", "first")
        self.assertEqual(seen, [(False, "first")] * 3)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_list_names_a_client_that_the_service_declares_no_longer(self):
        self.allow("--send", "first", "--read", "second")
        self.assertEqual(self.run_chats("list")[2], "")
        self.declare("first")
        code, _, err = self.run_chats("list")
        self.assertEqual(code, 0)
        self.assertIn("second", err)
        self.assertNotIn("first", err)
        self.assertEqual(self.clients(), ["allowed", "first", "second"])

    def test_client_name_that_is_no_name_is_refused(self):
        for word, option in (
            ("allow", "--send"),
            ("allow", "--read"),
            ("deny", "--client"),
        ):
            for client in ("2004", "First", "a" * 33, "", "@cli"):
                with (
                    self.subTest(word=word, option=option, client=client),
                    self.assertRaises(SystemExit) as exit,
                ):
                    self.run_chats(word, "2003", option, client)
                self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.clients(), ["unlisted", "-", "-"])


KEY_A = "a" * 64
KEY_B = "ab" + "c" * 62
KEY_C = "a" * 9 + "d" * 55


class Senders(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(database(self.state), SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(rights("first"))
        self.store.assign("2003", "first")
        self.seq = 0
        self.say(KEY_A)
        self.say(KEY_B)

    def say(self, sender_key, chat_id="2003", time_ms=None):
        self.seq += 1
        event = posted(self.seq, 3000 + self.seq, chat_id, sender_key=sender_key)
        if time_ms is not None:
            event["messages"][0]["time"] = time_ms
        ingest(self.store, event)

    def run_chats(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(APP, ["--state-dir", str(self.state), "chats", *words])
        return code, out.getvalue(), err.getvalue()

    def rows(self, *words):
        code, out, _ = self.run_chats(*words)
        self.assertEqual(code, 0)
        return [line.split("\t") for line in out.splitlines()]

    def test_senders_of_a_chat_are_listed_with_the_start_of_their_keys(self):
        self.say(KEY_A, time_ms=1_800_000_000_000)
        self.say(None)
        latest, first, second = self.rows("senders", "2003")
        self.assertEqual(latest[:2], ["-", "1"])
        self.assertEqual(first, ["a" * 8, "2", first[2], "Invented Sender"])
        self.assertEqual(second[:2], ["abcccccc", "1"])
        self.assertEqual(datetime.fromisoformat(first[2]).timestamp(), 1_800_000_000)
        self.assertEqual(self.rows("senders", "2004"), [])

    def test_start_of_a_key_is_as_long_as_it_takes_to_tell_two_senders_apart(self):
        self.say(KEY_C)
        self.assertEqual(
            [row[0] for row in self.rows("senders", "2003")],
            ["a" * 9 + "d", "abcccccc", "a" * 10],
        )


class Outbox(ChatsCase):
    def test_an_item_is_shown_with_its_chat_client_state_and_text(self):
        store = Store(database(self.state), SCHEMA)
        self.addCleanup(store.close)
        store.declare(rights("first", "second"))
        for chat_id, client in (("2002", "first"), ("2003", "second")):
            store.allow(chat_id)
            store.assign(chat_id, client)
        now = clock_ms()
        enqueue(store, "first", "2002", Text("invented answer"), "key-1", now, 60_000)
        queued = enqueue(
            store, "second", "2003", Text("invented\tother"), "key-2", now, 60_000
        )
        assert isinstance(queued, Item)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(
                APP, ["--state-dir", str(self.state), "outbox", "show", str(queued.id)]
            )
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(
            out.getvalue(),
            f"{queued.id}\t2003\tsecond\tqueued\tno_reply_target\tinvented\tother\n",
        )

    def test_a_file_is_shown_by_its_name_behind_an_empty_text(self):
        store = Store(database(self.state), SCHEMA)
        self.addCleanup(store.close)
        store.declare(rights("first"))
        store.allow("2002")
        store.assign("2002", "first")
        sent = File("invented.png", "a" * 64, "invented-body")
        queued = enqueue(store, "first", "2002", sent, "key-1", clock_ms(), 60_000)
        assert isinstance(queued, Item)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(
                APP, ["--state-dir", str(self.state), "outbox", "show", str(queued.id)]
            )
        self.assertEqual(
            (code, out.getvalue()),
            (0, f"{queued.id}\t2002\tfirst\tqueued\tno_share_target\t\tinvented.png\n"),
        )

    def test_an_item_that_is_not_kept_is_an_error(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(APP, ["--state-dir", str(self.state), "outbox", "show", "57"])
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertIn("57", err.getvalue())


class Reset(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(database(self.state), SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(rights("first"))
        self.store.allow("2002")
        self.store.allow("2004")
        self.store.assign("2002", "first")
        ingest(self.store, posted(1, 3001, "2002"))
        ingest(self.store, posted(2, 3002, "2003"))
        queued = enqueue(
            self.store, "first", "2002", Text("invented answer"), "key-1", 0, 1000
        )
        assert isinstance(queued, Item)
        self.item = queued

    def reset(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(APP, ["--state-dir", str(self.state), "account", "reset"])
        return code, out.getvalue(), err.getvalue()

    def test_reset_empties_the_store(self):
        self.assertEqual(self.reset()[0], 0)
        self.assertEqual(self.store.chats(), [])
        self.assertEqual(self.store.messages("2002"), [])
        self.assertEqual(arrived(self.store, "first"), [])
        self.assertIsNone(self.store.account_id())
        self.assertIsNone(item(self.store, "first", self.item.id, 0))

    def test_reset_removes_the_files(self):
        kept = Kept("a" * 64, "image/jpeg", 9)
        files(self.state).write(kept.sha256, (b"invented",))
        event = posted(3, 3003, "2002")
        parsed = parse(event)
        assert not isinstance(parsed, ParseFailure)
        record(
            self.store, Posted("invented-session", 3, event), parsed, {"3003": [kept]}
        )
        self.assertEqual(self.reset()[0], 0)
        self.assertEqual(list((self.state / "files").iterdir()), [])
        self.assertEqual(self.store.kept_hashes(), set())

    def test_reset_removes_the_bodies_of_the_files_that_waited(self):
        bodies(self.state).write("invented-body", (b"invented",))
        self.assertEqual(self.reset()[0], 0)
        self.assertEqual(bodies(self.state).names(), [])

    def test_reset_clears_another_account_and_takes_the_next_one(self):
        other = posted(3, 3003, "2005", account_id="1009")
        self.assertEqual(ingest(self.store, other), AccountMismatch())
        self.assertTrue(self.store.halted())
        self.reset()
        self.assertFalse(self.store.halted())
        self.assertIsInstance(ingest(self.store, other), Stored)
        self.assertEqual(self.store.account_id(), "1009")

    def test_reset_allows_no_chat_and_prints_the_ones_that_were_allowed(self):
        self.store.allow("2003")
        code, out, err = self.reset()
        self.assertEqual((code, out), (0, "2002\n2003\n2004\n"))
        self.assertIn("chats allow", err)
        self.assertEqual(self.store.allowlist(), set())
        self.assertEqual(self.store.assigned(), {})
        self.store.assign("2002", "first")
        ingest(self.store, posted(3, 3003, "2002"))
        self.assertEqual(arrived(self.store, "first"), [])

    def test_reset_gives_the_store_another_generation(self):
        before = self.store.generation()
        self.reset()
        self.assertNotEqual(self.store.generation(), before)

    def test_seq_and_item_ids_go_on_after_a_reset(self):
        self.reset()
        self.store.allow("2002")
        self.store.assign("2002", "first")
        stored = ingest(self.store, posted(3, 3003, "2002"))
        assert isinstance(stored, Stored)
        self.assertEqual([new.seq for new in stored.new], [4])
        again = enqueue(
            self.store, "first", "2002", Text("invented answer"), "key-1", 0, 1000
        )
        assert isinstance(again, Item)
        self.assertEqual(again.id, self.item.id + 1)

    def test_reset_keeps_the_place_in_the_owner_s_events(self):
        self.reset()
        self.assertEqual(cursor(self.store), Cursor("invented-session", 2))

    def test_reset_of_an_empty_store_changes_nothing_but_the_generation(self):
        self.reset()
        self.assertEqual(self.reset(), (0, "", ""))
        self.assertEqual(self.store.chats(), [])


FIRST = "first=sha256:" + "0" * 64
SECOND = "second=sha256:" + "1" * 64
SERVE = [
    "serve",
    "--listen",
    "10.0.0.1:7441",
    "--client",
    FIRST,
    "--send",
    "first=listed",
]


class Defaults(unittest.TestCase):
    def test_state_is_kept_under_var_lib(self):
        args = parser(APP).parse_args(["chats", "list"])
        self.assertEqual(args.state_dir, Path("/var/lib/puppetroid-invented"))

    def test_serve_needs_an_address_and_a_client(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        for words, said in (
            ((), "--listen"),
            (("--client", FIRST), "--listen"),
            (("--listen", "10.0.0.1:7441"), "--client"),
        ):
            err = io.StringIO()
            with (
                self.subTest(words=words),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as exit,
            ):
                main(APP, ["--state-dir", state, "serve", *words])
            self.assertEqual(exit.exception.code, 2)
            self.assertIn(said, err.getvalue())
        self.assertEqual(list(Path(state).iterdir()), [])

    def refused(self, *words):
        state = self.enterContext(tempfile.TemporaryDirectory())
        err = io.StringIO()
        with (
            contextlib.redirect_stderr(err),
            self.assertRaises(SystemExit) as exit,
        ):
            main(APP, ["--state-dir", state, *words])
        self.assertEqual(exit.exception.code, 2)
        self.assertEqual(list(Path(state).iterdir()), [])
        return err.getvalue()

    def test_serve_reads_each_client_s_name_token_hash_and_right_to_send(self):
        args = parser(APP).parse_args(
            [
                *SERVE,
                *("--client", SECOND, "--send", "second=any"),
                *("--client", "third=sha256:" + "2" * 64, "--send", "third=none"),
            ]
        )
        self.assertEqual(
            args.clients,
            [
                ("first", bytes(32)),
                ("second", bytes([0x11] * 32)),
                ("third", bytes([0x22] * 32)),
            ],
        )
        self.assertEqual(
            args.senders,
            [("first", Send.LISTED), ("second", Send.ANY), ("third", Send.NONE)],
        )

    def test_serve_refuses_a_right_to_send_that_it_does_not_know(self):
        for right in ("second", "second=", "second=all", "second=ANY", "=any"):
            with self.subTest(right=right):
                said = self.refused(*SERVE, "--client", SECOND, "--send", right)
                self.assertIn("--send", said)

    def test_serve_refuses_a_client_that_is_no_name_and_a_token_hash(self):
        for client in (
            "first",
            "sha256:" + "1" * 64,
            "=sha256:" + "1" * 64,
            "First=sha256:" + "1" * 64,
            "2004=sha256:" + "1" * 64,
            "second=" + "1" * 64,
            "second=sha256:abc",
        ):
            with (
                self.subTest(client=client),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as exit,
            ):
                parser(APP).parse_args([*SERVE[:3], "--client", client])
            self.assertEqual(exit.exception.code, 2)

    def test_serve_refuses_two_clients_with_one_name_or_one_token(self):
        for client in ("first=sha256:" + "1" * 64, "second=sha256:" + "0" * 64):
            with self.subTest(client=client):
                said = self.refused(
                    *SERVE, "--client", client, "--send", "second=listed"
                )
                self.assertIn("--client", said)

    def test_serve_reads_which_chats_a_client_reads(self):
        args = parser(APP).parse_args([*SERVE, "--read", "first=any"])
        self.assertEqual(args.readers, [("first", Read.ANY)])
        for words, said in (
            (("--read", "first=none"), "--read"),
            (("--read", "first"), "--read"),
            (("--read", "second=any"), "--read names second"),
            (
                ("--read", "first=any", "--read", "first=listed"),
                "--read names one client twice",
            ),
        ):
            with self.subTest(words=words):
                self.assertIn(said, self.refused(*SERVE, *words))

    def test_serve_wants_one_right_to_send_for_each_client(self):
        for words, said in (
            (("--client", SECOND), "no --send says where second sends"),
            (("--send", "second=any"), "--send names second"),
            (("--send", "first=any"), "--send names one client twice"),
        ):
            with self.subTest(words=words):
                self.assertIn(said, self.refused(*SERVE, *words))

    def test_reply_lives_ten_minutes_unless_serve_is_told_otherwise(self):
        serve = SERVE
        self.assertEqual(parser(APP).parse_args(serve).reply_lifetime, 600)
        told = parser(APP).parse_args([*serve, "--reply-lifetime", "90"])
        self.assertEqual(told.reply_lifetime, 90)
        for value in ("0", "-5", "1.5", "invented"):
            with (
                self.subTest(value=value),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                parser(APP).parse_args([*serve, "--reply-lifetime", value])

    def test_serve_counts_no_sends_unless_it_is_told_how_many_a_minute(self):
        serve = SERVE
        self.assertIsNone(parser(APP).parse_args(serve).sends_per_minute)
        told = parser(APP).parse_args([*serve, "--sends-per-minute", "45"])
        self.assertEqual(told.sends_per_minute, 45)
        for value in ("1", "60000", "0" * 9 + "1"):
            with self.subTest(value=value):
                told = parser(APP).parse_args([*serve, "--sends-per-minute", value])
                self.assertEqual(told.sends_per_minute, int(value))
        for value in ("0", "60001", "-5", "1.5", "invented", "9" * 19, "9" * 5000):
            err = io.StringIO()
            with (
                self.subTest(value=value),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as exit,
            ):
                parser(APP).parse_args([*serve, "--sends-per-minute", value])
            self.assertEqual(exit.exception.code, 2)
            self.assertIn("from 1 to 60000", err.getvalue())

    def test_file_has_20_mib_and_all_files_100_unless_serve_is_told_otherwise(self):
        serve = SERVE
        args = parser(APP).parse_args(serve)
        self.assertEqual(
            (args.max_file_bytes, args.max_total_bytes), (20 * 2**20, 100 * 2**20)
        )
        told = [*serve, "--max-file-bytes", "5", "--max-total-bytes", "9"]
        args = parser(APP).parse_args(told)
        self.assertEqual((args.max_file_bytes, args.max_total_bytes), (5, 9))
        for value in ("0", "-5", "1.5", "invented"):
            with (
                self.subTest(value=value),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                parser(APP).parse_args([*serve, "--max-file-bytes", value])

    def test_sent_file_has_100_mib_unless_serve_is_told_otherwise(self):
        args = parser(APP).parse_args(SERVE)
        self.assertEqual(args.max_sent_file_bytes, 100 * 2**20)
        args = parser(APP).parse_args([*SERVE, "--max-sent-file-bytes", "0"])
        self.assertEqual(args.max_sent_file_bytes, 0)

    def test_app_that_takes_files_is_told_each_node_that_shows_a_sent_one(self):
        self.assertEqual(parser(APP, files=True).parse_args(SERVE).sent_file_shown, [])
        nodes = [{"res_id": "invented.app:id/sent"}, {"text": "invented", "index": 0}]
        told = [
            word for node in nodes for word in ("--sent-file-shown", json.dumps(node))
        ]
        args = parser(APP, files=True).parse_args([*SERVE, *told])
        self.assertEqual(args.sent_file_shown, nodes)

    def test_node_of_a_sent_file_that_is_no_step_of_a_selector_is_refused(self):
        within = {"text": "invented", "within": {"desc": "invented"}}
        for value, why in (
            ("invented", "is not JSON"),
            ('"invented"', "is not a selector"),
            ("{}", "names no field"),
            ('{"id": "sent"}', "has no field 'id'"),
            ('{"text": ""}', "text is empty"),
            (json.dumps(within), "has no field 'within'"),
        ):
            with (
                self.subTest(value=value),
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit),
            ):
                root = parser(APP, files=True)
                root.parse_args([*SERVE, "--sent-file-shown", value])
            self.assertIn(why, err.getvalue())

    def test_app_that_never_takes_files_has_no_option_for_them(self):
        shown = ["--sent-file-shown", '{"text": "invented"}']
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as exit,
        ):
            parser(APP).parse_args([*SERVE, *shown])
        self.assertEqual(exit.exception.code, 2)

    def test_serve_refuses_a_file_limit_above_the_total(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        serve = ["--state-dir", state, *SERVE]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as exit:
            main(APP, [*serve, "--max-file-bytes", "10", "--max-total-bytes", "9"])
        self.assertEqual(exit.exception.code, 2)
        self.assertIn("--max-file-bytes", err.getvalue())

    def test_serve_reads_its_address(self):
        for listen, address in (
            ("10.0.0.1:7441", ("10.0.0.1", 7441)),
            ("[fd00::1]:7441", ("fd00::1", 7441)),
        ):
            with self.subTest(listen=listen):
                args = parser(APP).parse_args(
                    ["serve", "--listen", listen, "--client", FIRST]
                )
                self.assertEqual(args.listen, address)


class Reported(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def reported(self, *words):
        read, write = os.pipe()
        with (
            os.fdopen(read) as reader,
            mock.patch.dict(os.environ, {COMMAND_FD: str(write)}),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            main(APP, ["--state-dir", str(self.state), *words])
            os.close(write)
            return reader.read()

    def test_the_command_goes_to_the_named_fd_without_its_arguments(self):
        self.assertEqual(self.reported("chats", "allow", "5550100"), "chats allow")
        self.assertEqual(
            self.reported("chats", "deny", "5550100", "--client", "first"),
            "chats deny",
        )
        self.assertEqual(self.reported("chats", "list"), "chats list")
        self.assertEqual(self.reported("account", "reset"), "account reset")
        self.assertEqual(self.reported("outbox", "show", "57"), "outbox show")

    def test_a_command_is_only_names_of_subcommands(self):
        root = argparse.ArgumentParser()
        root.add_argument("chat_id")
        commands = root.add_subparsers(dest="command")
        actions = commands.add_parser("chats").add_subparsers(dest="action")
        actions.add_parser("list")
        actions.add_parser("allow").add_argument("action")
        self.assertEqual(
            command(root, root.parse_args(["5550100", "chats", "list"])), "chats list"
        )
        self.assertEqual(
            command(root, root.parse_args(["5550101", "chats", "allow", "5550102"])),
            "chats",
        )

    def test_the_real_parser_reports_each_command_by_its_names(self):
        root = parser(APP)
        self.assertEqual(
            command(root, root.parse_args(["chats", "alias", "5550100", "home"])),
            "chats alias",
        )
        self.assertEqual(
            command(root, root.parse_args(["chats", "deny", "5550100"])),
            "chats deny",
        )
        self.assertEqual(
            command(
                root, root.parse_args(["messages", "--chat", "5550100", "-q", "x"])
            ),
            "messages",
        )
        self.assertEqual(
            command(root, root.parse_args(["watch", "--sender", "abcdef12"])), "watch"
        )
        self.assertEqual(
            command(root, root.parse_args(["send", "--chat", "5550100", "invented"])),
            "send",
        )


if __name__ == "__main__":
    unittest.main()
