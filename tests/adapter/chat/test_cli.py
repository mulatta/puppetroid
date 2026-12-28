import argparse
import contextlib
import io
import itertools
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from invented import APP, ingest, parse, posted

from puppetroid.adapter import COMMAND_FD
from puppetroid.adapter.chat.cli import command, database, files, main, parser
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    Arrived,
    Client,
    Item,
    Kept,
    ParseFailure,
    Query,
    Stored,
)
from puppetroid.adapter.chat.notification import SCHEMA, Cursor, cursor, record
from puppetroid.adapter.chat.outbox import clock_ms, enqueue, item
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

    def declare(self, *clients, readers=(), interjecting=()):
        store = Store(database(self.state), SCHEMA)
        store.declare(clients, readers, interjecting)
        store.close()


class Chats(ChatsCase):
    def test_no_chat_is_known_at_first(self):
        self.assertEqual(self.rows(), [])

    def test_chat_that_posted_a_notification_is_listed_and_not_allowed(self):
        self.notify()
        self.assertEqual(
            self.rows(),
            [
                ["2002", "denied", "direct", "-", "-", "-", "Invented Chat 2002"],
                ["2003", "denied", "group", "-", "-", "-", "Invented Chat 2003"],
            ],
        )

    def test_allow_and_deny_change_one_chat(self):
        self.notify()
        self.declare("first")
        self.assertEqual(
            self.run_chats("allow", "2003", "--client", "first"), (0, "", "")
        )
        self.assertEqual([row[1] for row in self.rows()], ["denied", "allowed"])
        self.assertEqual(self.run_chats("allow", "2003"), (0, "", ""))
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual([row[1] for row in self.rows()], ["denied", "denied"])

    def test_chat_can_be_allowed_before_its_first_notification(self):
        code, out, err = self.run_chats("allow", "2004")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("no message", err)
        self.assertEqual(
            self.rows(), [["2004", "allowed", "unknown", "-", "-", "-", ""]]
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
        words = ("allow", "2003", "--client", "first", "--alias", "invented-alias")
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
                    "allow", chat_id, "--client", "first", "--alias", "invented-alias"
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
        self.assertEqual(self.clients(), ["denied", "-", "-"])

    def test_client_reads_the_chat_and_answers_in_it(self):
        for _ in range(2):
            self.assertEqual(self.allow("--client", "first"), "")
            self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_readers_are_added_to_the_client_that_answers(self):
        self.declare("first", "second", "third")
        self.allow("--client", "first")
        for _ in range(2):
            self.assertEqual(self.allow("--reader", "third", "--reader", "second"), "")
            self.assertEqual(self.clients(), ["allowed", "first", "second,third"])

    def test_chat_may_have_only_a_reader(self):
        self.assertEqual(self.allow("--reader", "first"), "")
        self.assertEqual(self.clients(), ["allowed", "-", "first"])

    def test_client_that_answered_before_stays_a_reader_and_is_named(self):
        self.allow("--client", "first")
        err = self.allow("--client", "second")
        self.assertIn("first", err)
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_client_that_answered_before_and_interjects_is_told_to_send_on(self):
        self.declare("first", "second", interjecting=["first"])
        for words in (("--client", "second"), ("--reader", "first")):
            with self.subTest(words=words):
                self.allow("--client", "first")
                err = self.allow(*words)
                self.assertIn("first", err)
                self.assertNotIn("not sent", err)
                self.assertIn("still sends", err)

    def test_client_that_answered_before_is_named_once_beside_its_reader_option(self):
        self.allow("--client", "first")
        err = self.allow("--client", "second", "--reader", "first")
        self.assertEqual(err.count("not sent"), 1)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_client_named_as_a_reader_answers_no_longer_and_is_named(self):
        self.allow("--client", "first")
        err = self.allow("--reader", "first")
        self.assertIn("first", err)
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "-", "first"])

    def test_one_client_is_named_to_answer_or_to_read(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_chats("allow", "2003", "--client", "first", "--reader", "first")
        self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.clients(), ["denied", "-", "-"])

    def test_client_that_the_service_did_not_declare_is_refused(self):
        for option in ("--client", "--reader"):
            with self.subTest(option=option):
                code, out, err = self.run_chats("allow", "2003", option, "frist")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("first, second", err)
                self.assertEqual(self.clients(), ["denied", "-", "-"])

    def test_client_that_the_host_lets_only_read_is_no_client_that_answers(self):
        self.declare("first", readers=["second"])
        self.allow("--client", "first")
        code, out, err = self.run_chats("allow", "2003", "--client", "second")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--reader second", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])
        self.assertEqual(self.allow("--reader", "second"), "")
        self.assertEqual(self.clients(), ["allowed", "first", "second"])
        self.assertEqual(self.run_chats("list")[2], "")

    def test_list_names_a_client_that_answers_and_may_no_longer_send(self):
        self.allow("--client", "first")
        self.declare("second", readers=["first"])
        code, _, err = self.run_chats("list")
        self.assertEqual(code, 0)
        self.assertIn("first", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_no_client_is_taken_before_the_service_declared_one(self):
        self.declare()
        code, out, err = self.run_chats("allow", "2003", "--client", "first")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("none", err)
        self.assertEqual(self.clients(), ["denied", "-", "-"])

    def test_allowed_chat_without_a_client_says_that_nobody_is_served(self):
        for words in ((), ("--everyone",)):
            with self.subTest(words=words):
                self.assertIn("chats allow 2003 --client", self.allow(*words))

    def test_restricted_chat_stays_restricted_for_a_new_client(self):
        store = Store(database(self.state), SCHEMA)
        store.allow_senders("2003", ["invented-sender"])
        store.close()
        self.assertIn("--everyone", self.allow("--reader", "first"))
        self.assertEqual(self.clients(), ["restricted", "-", "first"])

    def test_chat_takes_a_client_before_its_first_notification(self):
        self.assertIn("no message", self.allow("--client", "first", chat_id="2004"))
        self.assertEqual(self.clients("2004"), ["allowed", "first", "-"])

    def test_one_client_is_taken_off_the_chat(self):
        self.allow("--client", "first", "--reader", "second")
        self.assertEqual(
            self.run_chats("deny", "2003", "--client", "second"), (0, "", "")
        )
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_client_that_answers_is_taken_off_the_chat_and_the_others_read_on(self):
        self.allow("--client", "first", "--reader", "second")
        code, out, err = self.run_chats("deny", "2003", "--client", "first")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("not sent", err)
        self.assertEqual(self.clients(), ["allowed", "-", "second"])

    def test_last_client_is_taken_off_the_chat_and_nobody_is_served(self):
        self.allow("--reader", "first", "--reader", "second")
        code, out, err = self.run_chats(
            "deny", "2003", "--client", "first", "--client", "second"
        )
        self.assertEqual((code, out), (0, ""))
        self.assertIn("nobody", err)
        self.assertEqual(self.clients(), ["allowed", "-", "-"])

    def test_client_that_the_chat_does_not_have_is_named_and_none_is_taken_off(self):
        self.allow("--client", "first")
        code, out, err = self.run_chats(
            "deny", "2003", "--client", "first", "--client", "frist"
        )
        self.assertEqual((code, out), (1, ""))
        self.assertIn("frist", err)
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_denied_chat_forgets_its_clients(self):
        self.allow("--client", "first", "--reader", "second")
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual(self.clients(), ["denied", "-", "-"])
        self.allow("--client", "first")
        self.assertEqual(self.clients(), ["allowed", "first", "-"])

    def test_closed_chat_that_opens_again_names_the_clients_it_kept(self):
        store = Store(database(self.state), SCHEMA)
        store.assign("2003", "first")
        store.add_reader("2003", "second")
        store.close()
        err = self.allow("--client", "first")
        self.assertIn("second", err)
        self.assertNotIn("first", err)
        self.assertEqual(self.allow("--client", "first"), "")

    def test_closed_chat_that_opens_for_a_reader_names_the_client_that_answers(self):
        store = Store(database(self.state), SCHEMA)
        store.assign("2003", "first")
        store.close()
        self.assertIn("first answers", self.allow("--reader", "second"))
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
        self.allow("--client", "second", "--reader", "first")
        self.assertEqual(seen, [(False, "first")] * 3)
        self.assertEqual(self.clients(), ["allowed", "second", "first"])

    def test_list_names_a_client_that_the_service_declares_no_longer(self):
        self.allow("--client", "first", "--reader", "second")
        self.assertEqual(self.run_chats("list")[2], "")
        self.declare("first")
        code, _, err = self.run_chats("list")
        self.assertEqual(code, 0)
        self.assertIn("second", err)
        self.assertNotIn("first", err)
        self.assertEqual(self.clients(), ["allowed", "first", "second"])

    def test_client_name_that_is_no_name_is_refused(self):
        for word, option in (
            ("allow", "--client"),
            ("allow", "--reader"),
            ("deny", "--client"),
        ):
            for client in ("2004", "First", "a" * 33, "", "@cli"):
                with (
                    self.subTest(word=word, option=option, client=client),
                    self.assertRaises(SystemExit) as exit,
                ):
                    self.run_chats(word, "2003", option, client)
                self.assertEqual(exit.exception.code, 2)
        self.assertEqual(self.clients(), ["denied", "-", "-"])

    def test_a_client_and_a_sender_are_not_denied_at_once(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_chats("deny", "2003", "--client", "first", "--sender", "ab")
        self.assertEqual(exit.exception.code, 2)


class Transfer(ChatsCase):
    def setUp(self):
        super().setUp()
        self.notify()
        self.declare("first", "second")
        self.run_chats(
            *("allow", "2002", "--client", "first", "--reader", "second"),
            *("--alias", "invented-alias"),
        )
        self.run_chats("allow", "2003", "--sender", "inv", "--reader", "second")
        self.run_chats("allow", "2004", "--client", "second")

    def moved_to_an_empty_store(self):
        file = self.run_chats("export")[1]
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.declare("first", "second")
        return file

    def take(self, file):
        with mock.patch.object(sys, "stdin", io.StringIO(file)):
            return self.run_chats("import")

    def assert_refused(self, file, said):
        before = self.run_chats("export")
        code, out, err = self.take(file)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(said, err)
        self.assertEqual(self.run_chats("export"), before)

    def test_export_holds_what_the_operator_decided(self):
        code, out, err = self.run_chats("export")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            json.loads(out),
            {
                "chats": [
                    {
                        "chat_id": "2002",
                        "name": "Invented Chat 2002",
                        "kind": "direct",
                        "alias": "invented-alias",
                        "senders": "everyone",
                        "client": "first",
                        "readers": ["second"],
                    },
                    {
                        "chat_id": "2003",
                        "name": "Invented Chat 2003",
                        "kind": "group",
                        "alias": None,
                        "senders": ["invented-sender"],
                        "client": None,
                        "readers": ["second"],
                    },
                    {
                        "chat_id": "2004",
                        "name": None,
                        "kind": None,
                        "alias": None,
                        "senders": "everyone",
                        "client": "second",
                        "readers": [],
                    },
                ]
            },
        )

    def test_chat_without_a_decision_is_not_exported(self):
        self.run_chats("deny", "2003")
        self.run_chats("deny", "2002")
        exported = json.loads(self.run_chats("export")[1])["chats"]
        self.assertEqual(
            [(chat["chat_id"], chat["senders"]) for chat in exported],
            [("2002", []), ("2004", "everyone")],
        )

    def test_import_into_an_empty_store_restores_every_decision(self):
        listed = self.rows()
        file = self.moved_to_an_empty_store()
        self.assertEqual(self.rows(), [])
        code, out, _ = self.take(file)
        self.assertEqual((code, out), (0, "2002\n2003\n2004\n"))
        self.assertEqual(self.rows(), listed)
        self.assertEqual(self.run_chats("export"), (0, file, ""))

    def test_imported_chat_is_served_from_the_import_on(self):
        file = self.moved_to_an_empty_store()
        store = Store(database(self.state), SCHEMA)
        self.addCleanup(store.close)
        ingest(store, posted(1, 3001, "2002"))
        ingest(store, posted(9, 3009, "2003", is_group=True))
        self.take(file)
        self.assertEqual(arrived(store, "first"), [])
        self.assertEqual(arrived(store, "second"), [])
        ingest(store, posted(2, 3002, "2002"))
        ingest(store, posted(3, 3003, "2003", is_group=True, sender_key="other"))
        ingest(store, posted(4, 3004, "2003", is_group=True))
        ingest(store, posted(5, 3005, "2004"))
        self.assertEqual(
            [
                [stored.message.message_id for stored in arrived(store, client)]
                for client in ("first", "second")
            ],
            [["3002"], ["3002", "3004", "3005"]],
        )

    def test_import_of_what_the_store_holds_changes_nothing(self):
        file = self.run_chats("export")[1]
        self.assertEqual(self.take(file)[:2], (0, ""))
        self.assertEqual(self.run_chats("export")[1], file)

    def test_import_adds_beside_the_chats_that_the_store_decided_on(self):
        file = self.run_chats("export")[1]
        self.run_chats("deny", "2003")
        self.run_chats("allow", "2009", "--reader", "first")
        self.assertEqual(self.take(file)[:2], (0, "2003\n"))
        self.assertEqual(
            [row[0] for row in self.rows()], ["2002", "2003", "2004", "2009"]
        )

    def test_import_is_refused_whole_for_a_chat_with_other_rules(self):
        file = self.run_chats("export")[1]
        for words in (
            ("allow", "2002", "--reader", "first"),
            ("deny", "2002", "--client", "second"),
            ("allow", "2002", "--sender", "inv"),
            ("alias", "2002", "--clear"),
        ):
            with self.subTest(words=words):
                self.run_chats("deny", "2003")
                self.run_chats(*words)
                self.assert_refused(file, "2002")
                self.run_chats("deny", "2002")
                self.run_chats("alias", "2002", "--clear")
                self.assertEqual(self.take(file)[0], 0)

    def test_import_is_refused_for_an_alias_that_another_chat_has(self):
        file = self.run_chats("export")[1]
        self.run_chats("deny", "2002")
        self.run_chats("alias", "2002", "--clear")
        self.run_chats("alias", "2003", "invented-alias")
        self.run_chats("deny", "2003")
        chats = [chat for chat in json.loads(file)["chats"] if chat["alias"]]
        self.assert_refused(json.dumps({"chats": chats}), "2002")

    def test_import_is_refused_for_a_client_that_the_service_does_not_declare(self):
        file = self.moved_to_an_empty_store()
        self.declare("first")
        self.assert_refused(file, "no client second")

    def test_import_makes_no_client_answer_that_the_host_lets_only_read(self):
        file = self.moved_to_an_empty_store()
        self.declare("second", readers=["first"])
        self.assert_refused(file, "only read")

    def test_import_of_something_else_is_refused(self):
        whole = json.loads(self.run_chats("export")[1])
        known, group, unknown = whole["chats"]
        files = {
            "no JSON": "2002",
            "nothing": "",
            "no chats": json.dumps({}),
            "half a character": json.dumps({"chats": [known | {"name": "\ud800"}]}),
            "lists in lists": "[" * 200_000,
            "a chat twice": json.dumps({"chats": [known, known]}),
            "an alias twice": json.dumps(
                {"chats": [known, group | {"alias": known["alias"]}]}
            ),
        }
        for changed in (
            {"chat_id": "Invented"},
            {"chat_id": 2002},
            {"name": None},
            {"kind": "invented"},
            {"alias": "2002"},
            {"senders": None},
            {"senders": "inv"},
            {"senders": [""]},
            {"client": "First"},
            {"client": "second"},
            {"readers": "second"},
            {"readers": ["second", "second"]},
            {"invented": 1},
        ):
            files[f"with {changed}"] = json.dumps({"chats": [known | changed]})
        for missing in known:
            files[f"without {missing}"] = json.dumps(
                {"chats": [{k: v for k, v in known.items() if k != missing}]}
            )
        for changed in ({"alias": "invented"}, {"senders": ["inv"]}):
            files[f"unknown with {changed}"] = json.dumps(
                {"chats": [unknown | changed]}
            )
        for name, file in files.items():
            with self.subTest(name):
                self.assert_refused(file, "chats export")

    def test_import_through_the_cli_socket_is_refused(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        with mock.patch.dict(os.environ, {COMMAND_FD: str(write)}):
            code, _, err = self.run_chats("import")
        self.assertEqual(code, 1)
        self.assertIn("as root", err)


KEY_A = "a" * 64
KEY_B = "ab" + "c" * 62
KEY_C = "a" * 9 + "d" * 55


class Senders(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(database(self.state), SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(["first"])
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

    def states(self):
        return {key: state for key, state, *_ in self.rows("senders", "2003")}

    def served(self):
        return [stored.message.sender_key for stored in arrived(self.store, "first")]

    def test_senders_of_a_chat_are_listed_with_the_start_of_their_keys(self):
        self.say(KEY_A, time_ms=1_800_000_000_000)
        self.say(None)
        latest, first, second = self.rows("senders", "2003")
        self.assertEqual(latest[:3], ["-", "denied", "1"])
        self.assertEqual(first, ["a" * 8, "denied", "2", first[3], "Invented Sender"])
        self.assertEqual(second[:3], ["abcccccc", "denied", "1"])
        self.assertEqual(datetime.fromisoformat(first[3]).timestamp(), 1_800_000_000)
        self.assertEqual(self.rows("senders", "2004"), [])

    def test_start_of_a_key_is_as_long_as_it_takes_to_tell_two_senders_apart(self):
        self.say(KEY_C)
        self.assertEqual(
            [row[0] for row in self.rows("senders", "2003")],
            ["a" * 9 + "d", "abcccccc", "a" * 10],
        )

    def test_chat_is_restricted_to_the_senders_that_are_allowed(self):
        code, out, _ = self.run_chats("allow", "2003", "--sender", "ab")
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(self.states(), {"a" * 8: "denied", "abcccccc": "allowed"})
        self.assertEqual(self.rows("list")[0][:2], ["2003", "restricted"])
        self.say(KEY_A)
        self.say(KEY_B)
        self.assertEqual(self.served(), [KEY_B])

    def test_several_senders_are_allowed_at_once_by_a_start_or_a_whole_key(self):
        code, _, _ = self.run_chats(
            "allow", "2003", "--sender", KEY_A, "--sender", "abc"
        )
        self.assertEqual(code, 0)
        self.assertEqual(set(self.states().values()), {"allowed"})

    def test_sender_is_denied_and_the_others_stay(self):
        self.run_chats("allow", "2003", "--sender", KEY_A, "--sender", KEY_B)
        self.assertEqual(self.run_chats("deny", "2003", "--sender", "ab"), (0, "", ""))
        self.assertEqual(self.states(), {"a" * 8: "allowed", "abcccccc": "denied"})
        self.assertEqual(self.rows("list")[0][1], "restricted")

    def test_chat_whose_last_sender_is_denied_is_denied_and_says_so(self):
        self.run_chats("allow", "2003", "--sender", "ab")
        code, out, err = self.run_chats("deny", "2003", "--sender", "ab")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("no sender", err)
        self.assertEqual(self.rows("list")[0][1], "denied")

    def test_start_that_names_no_sender_or_several_changes_nothing(self):
        self.say(KEY_A, chat_id="2004")
        for chat_id, start in (("2003", "b"), ("2003", "a"), ("2004", "ab")):
            for word in ("allow", "deny"):
                with self.subTest(word=word, chat_id=chat_id, start=start):
                    code, out, err = self.run_chats(
                        word, chat_id, "--sender", KEY_A, "--sender", start
                    )
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn("chats senders", err)
        self.assertEqual([row[1] for row in self.rows("list")], ["denied", "denied"])

    def test_empty_start_of_a_key_is_refused(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_chats("allow", "2003", "--sender", "")
        self.assertEqual(exit.exception.code, 2)

    def test_open_chat_becomes_restricted_and_says_so(self):
        self.run_chats("allow", "2003")
        self.assertEqual(self.rows("list")[0][1], "allowed")
        self.assertEqual(set(self.states().values()), {"allowed"})
        code, out, err = self.run_chats("allow", "2003", "--sender", "ab")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("every sender", err)
        self.assertEqual(self.rows("list")[0][1], "restricted")

    def test_restricted_chat_is_opened_only_when_everyone_is_named(self):
        self.run_chats("allow", "2003", "--sender", "ab")
        code, out, err = self.run_chats("allow", "2003")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("--everyone", err)
        self.assertEqual(self.rows("list")[0][1], "restricted")
        self.assertEqual(self.run_chats("allow", "2003", "--everyone"), (0, "", ""))
        self.assertEqual(self.rows("list")[0][1], "allowed")
        self.say(KEY_A)
        self.assertEqual(self.served(), [KEY_A])

    def test_everyone_and_a_sender_cannot_both_be_named(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_chats("allow", "2003", "--everyone", "--sender", "ab")
        self.assertEqual(exit.exception.code, 2)

    def test_sender_of_an_open_chat_cannot_be_denied(self):
        self.run_chats("allow", "2003", "--everyone")
        code, out, err = self.run_chats("deny", "2003", "--sender", "ab")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("every sender", err)
        self.assertEqual(self.rows("list")[0][1], "allowed")

    def test_denied_chat_forgets_its_senders(self):
        self.run_chats("allow", "2003", "--sender", "ab")
        self.assertEqual(self.run_chats("deny", "2003"), (0, "", ""))
        self.assertEqual(self.rows("list")[0][1], "denied")
        self.assertEqual(set(self.states().values()), {"denied"})


class Outbox(ChatsCase):
    def test_an_item_is_shown_with_its_chat_client_state_and_text(self):
        store = Store(database(self.state), SCHEMA)
        self.addCleanup(store.close)
        store.declare(["first", "second"])
        for chat_id, client in (("2002", "first"), ("2003", "second")):
            store.allow(chat_id)
            store.assign(chat_id, client)
        now = clock_ms()
        enqueue(store, "first", "2002", "invented answer", "key-1", now, 60_000)
        queued = enqueue(
            store, "second", "2003", "invented\tother", "key-2", now, 60_000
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
        self.store.declare(["first"])
        self.store.allow("2002")
        self.store.allow("2004")
        self.store.assign("2002", "first")
        ingest(self.store, posted(1, 3001, "2002"))
        ingest(self.store, posted(2, 3002, "2003"))
        queued = enqueue(
            self.store, "first", "2002", "invented answer", "key-1", 0, 1000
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
        files(self.state).write(kept.sha256, b"invented")
        event = posted(3, 3003, "2002")
        parsed = parse(event)
        assert not isinstance(parsed, ParseFailure)
        record(
            self.store, Posted("invented-session", 3, event), parsed, {"3003": [kept]}
        )
        self.assertEqual(self.reset()[0], 0)
        self.assertEqual(list((self.state / "files").iterdir()), [])
        self.assertEqual(self.store.kept_hashes(), set())

    def test_reset_clears_another_account_and_takes_the_next_one(self):
        other = posted(3, 3003, "2005", account_id="1009")
        self.assertEqual(ingest(self.store, other), AccountMismatch())
        self.assertTrue(self.store.halted())
        self.reset()
        self.assertFalse(self.store.halted())
        self.assertIsInstance(ingest(self.store, other), Stored)
        self.assertEqual(self.store.account_id(), "1009")

    def test_reset_allows_no_chat_and_prints_the_ones_that_were_allowed(self):
        self.store.allow_senders("2003", ["invented-sender"])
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
            self.store, "first", "2002", "invented answer", "key-1", 0, 1000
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
SERVE = ["serve", "--listen", "10.0.0.1:7441", "--client", FIRST]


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

    def test_serve_reads_each_client_s_name_and_token_hash(self):
        second = "second=sha256:" + "1" * 64
        reader = "third=sha256:" + "2" * 64
        args = parser(APP).parse_args([*SERVE, "--client", second, "--reader", reader])
        self.assertEqual(
            args.clients, [("first", bytes(32)), ("second", bytes([0x11] * 32))]
        )
        self.assertEqual(args.readers, [("third", bytes([0x22] * 32))])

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
        state = self.enterContext(tempfile.TemporaryDirectory())
        for option, client in itertools.product(
            ("--client", "--reader"),
            ("first=sha256:" + "1" * 64, "second=sha256:" + "0" * 64),
        ):
            err = io.StringIO()
            with (
                self.subTest(option=option, client=client),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as exit,
            ):
                main(APP, ["--state-dir", state, *SERVE, option, client])
            self.assertEqual(exit.exception.code, 2)
            self.assertIn("--client", err.getvalue())
        self.assertEqual(list(Path(state).iterdir()), [])

    def test_serve_refuses_to_let_a_client_interject_that_may_not_send(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        reader = "second=sha256:" + "1" * 64
        for name in ("second", "third"):
            err = io.StringIO()
            with (
                self.subTest(name=name),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit) as exit,
            ):
                main(
                    APP,
                    [
                        *("--state-dir", state, *SERVE),
                        *("--reader", reader, "--interject", name),
                    ],
                )
            self.assertEqual(exit.exception.code, 2)
            self.assertIn(name, err.getvalue())
        self.assertEqual(list(Path(state).iterdir()), [])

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
            self.reported("chats", "deny", "5550100", "--sender", "abcdef12"),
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
