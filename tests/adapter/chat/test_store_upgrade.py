import sqlite3
import tempfile
import unittest
from pathlib import Path

from invented import SCHEMA, Sender, rights
from test_store import CLIENT, OLD_LAYOUT, OTHER, arrived, kept, targets

from puppetroid.adapter.chat.channel import Executed
from puppetroid.adapter.chat.model import (
    Access,
    Chat,
    ChatClients,
    Item,
    Missing,
    NotKept,
    State,
    StoredFile,
)
from puppetroid.adapter.chat.notification import Cursor, cursor
from puppetroid.adapter.chat.outbox import enqueue, item
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.store import Store

ROWS = """
INSERT INTO store VALUES (1, '00112233445566778899aabbccddeeff');
INSERT INTO account (id, account_id) VALUES (1, '1001');
INSERT INTO chats VALUES
    ('2002', 'Invented Chat', 0, 's1', 'invented-key-a', 1, 'invented-alias'),
    ('2003', 'Invented Group', 1, 's1', 'invented-key-b', 0, NULL),
    ('2004', 'Invented Other', 0, NULL, NULL, NULL, NULL),
    ('2005', 'Invented Denied', 0, 's1', 'invented-key-c', 1, NULL);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
VALUES
    ('2002', '3001', 'Invented A', 'key-a', 'invented one', 1),
    ('2002', '3002', 'Invented A', 'key-a', 'invented two', 2),
    ('2003', '3003', 'Invented B', 'key-b', 'invented three', 3),
    ('2003', '3004', 'Invented C', 'key-c', 'invented four', 4),
    ('2004', '3005', 'Invented D', NULL, 'invented five', 5),
    ('2005', '3006', 'Invented E', 'key-e', 'invented six', 6);
INSERT INTO files (seq, sha256, reason, mime, size) VALUES
    (1, 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', NULL,
        'image/jpeg', 10),
    (3, NULL, 'lost', 'image/', NULL);
INSERT INTO allowlist VALUES ('2002', 0), ('2004', 0);
INSERT INTO allowed_senders VALUES ('2003', 'key-b', 0);
INSERT INTO clients VALUES ('first'), ('second');
INSERT INTO chat_clients VALUES
    ('2002', 'first', 0), ('2003', 'first', 0), ('2004', 'second', 0);
INSERT INTO outbox
    (client, client_key, chat_id, text, state, reason, sending_at_ms, expires_at_ms)
VALUES
    ('first', 'key-1', '2002', 'invented sent', 'executed', NULL, 1, 9000),
    ('first', 'key-2', '2002', 'invented waiting', 'queued', NULL, NULL, 9000),
    ('second', 'key-1', '2004', 'invented lost', 'unknown', NULL, 2, 9000),
    ('first', 'key-3', '2003', 'invented refused', 'failed', 'refused', 3, 9000);
INSERT INTO cursor VALUES (1, 's1', 7);
"""

TABLES = (
    "chats",
    "messages",
    "files",
    "allowlist",
    "clients",
    "chat_clients",
    "outbox",
)


def counts(db):
    return {
        table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in TABLES
    }


class NinthVersion(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(OLD_LAYOUT + ROWS)
        self.before = counts(before)
        before.close()
        self.store = self.open()

    def open(self):
        store = Store(self.path, SCHEMA)
        self.addCleanup(store.close)
        return store

    def test_every_row_the_account_and_the_position_survive(self):
        self.assertEqual(counts(self.store.db), self.before)
        self.assertEqual(self.store.generation(), "00112233445566778899aabbccddeeff")
        self.assertEqual(self.store.account_id(), "1001")
        self.assertEqual(cursor(self.store), Cursor("s1", 7))

    def test_reopening_changes_nothing(self):
        self.store.close()
        self.store = self.open()
        self.assertEqual(counts(self.store.db), self.before)

    def test_access_aliases_and_the_clients_of_each_chat_survive(self):
        self.assertEqual(
            self.store.chats(),
            [
                Chat("2002", "Invented Chat", False, Access.ALLOWED, "invented-alias"),
                Chat("2003", "Invented Group", True, Access.DENIED),
                Chat("2004", "Invented Other", False, Access.ALLOWED),
                Chat("2005", "Invented Denied", False, Access.UNLISTED),
            ],
        )
        self.assertEqual(self.store.resolve("invented-alias"), "2002")
        self.assertEqual(self.store.declared(), rights(CLIENT, OTHER))
        self.assertEqual(
            self.store.assigned(),
            {
                "2002": ChatClients(CLIENT),
                "2003": ChatClients(CLIENT),
                "2004": ChatClients(OTHER),
            },
        )

    def test_no_client_sends_to_any_chat_before_the_service_declares_it(self):
        self.store.add_reader("2004", CLIENT)
        self.assertFalse(self.store.may_send(CLIENT, "2004"))
        self.store.declare(rights(any=[CLIENT]))
        self.assertTrue(self.store.may_send(CLIENT, "2004"))

    def test_reply_targets_survive_also_of_a_denied_chat(self):
        self.assertEqual(
            {
                client: [
                    (chat.chat_id, chat.can_reply)
                    for chat in self.store.allowed_chats(client)
                ]
                for client in (CLIENT, OTHER)
            },
            {CLIENT: [("2002", True)], OTHER: [("2004", False)]},
        )
        self.assertEqual(
            targets(self.store),
            [
                ("2002", "s1", "invented-key-a", 1),
                ("2003", "s1", "invented-key-b", 0),
                ("2005", "s1", "invented-key-c", 1),
            ],
        )

    def test_client_is_served_the_messages_and_files_of_its_chats(self):
        self.assertEqual(
            [
                (s.seq, s.message.message_id, s.files)
                for s in arrived(self.store, CLIENT)
            ],
            [
                (1, "3001", (StoredFile(1, kept("a")),)),
                (2, "3002", ()),
            ],
        )

    def test_outbox_items_keep_their_state_and_ids_go_on(self):
        self.assertEqual(
            [
                item(self.store, client, item_id, 1000)
                for client, item_id in (
                    (CLIENT, 1),
                    (CLIENT, 2),
                    (OTHER, 3),
                    (CLIENT, 4),
                )
            ],
            [
                Item(
                    1, "2002", Text("invented sent"), "key-1", State.EXECUTED, None, 0
                ),
                Item(
                    2, "2002", Text("invented waiting"), "key-2", State.QUEUED, None, 0
                ),
                Item(3, "2004", Text("invented lost"), "key-1", State.UNKNOWN, None, 0),
                Item(
                    4,
                    "2003",
                    Text("invented refused"),
                    "key-3",
                    State.FAILED,
                    "refused",
                    0,
                ),
            ],
        )
        queued = enqueue(
            self.store, CLIENT, "2002", Text("invented new"), "key-4", 1000, 1
        )
        assert isinstance(queued, Item)
        self.assertEqual(queued.id, 5)


NINETEENTH_TARGETS = """
DROP VIEW sendable;
DROP TABLE notification_shortcuts;
CREATE VIEW sendable AS SELECT chat_id FROM notification_targets;
"""

SENDERS_IN_PLACE_OF_DENIALS = f"""
{NINETEENTH_TARGETS}
DROP TABLE denials;
CREATE TABLE allowed_senders (
    chat_id TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
    sender_key TEXT NOT NULL,
    since_seq INTEGER NOT NULL,
    PRIMARY KEY (chat_id, sender_key)
) STRICT;
"""


class SixteenthVersion(unittest.TestCase):
    def test_each_client_sends_where_it_sent_before(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        Store(path, SCHEMA).close()
        before = sqlite3.connect(path)
        before.executescript(
            SENDERS_IN_PLACE_OF_DENIALS
            + """
DROP TABLE clients;
CREATE TABLE clients (
    name TEXT PRIMARY KEY,
    send INTEGER NOT NULL CHECK (send IN (0, 1)),
    interject INTEGER NOT NULL DEFAULT 0 CHECK (interject IN (0, send))
) STRICT;
INSERT INTO clients VALUES ('first', 1, 0), ('second', 1, 1), ('third', 0, 0);
PRAGMA user_version = 16;
"""
        )
        before.close()
        store = Store(path, SCHEMA)
        self.addCleanup(store.close)
        self.assertEqual(
            store.declared(), rights("first", any=["second"], none=["third"])
        )


class SeventeenthVersion(unittest.TestCase):
    def test_restricted_chat_is_denied_and_its_file_says_so(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        Store(path, SCHEMA).close()
        before = sqlite3.connect(path)
        before.executescript(
            SENDERS_IN_PLACE_OF_DENIALS
            + """
ALTER TABLE clients DROP COLUMN reads_from;
INSERT INTO chats VALUES
    ('2002', 'Invented Chat', 0, NULL), ('2003', 'Invented Group', 1, NULL);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2003', '3001', 'Invented A', 'key-a', 'invented one', 1);
INSERT INTO files (seq, reason) VALUES (1, 'sender_not_allowed');
INSERT INTO allowed_senders VALUES ('2003', 'key-a', 0), ('2003', 'key-b', 0);
PRAGMA user_version = 17;
"""
        )
        before.close()
        store = Store(path, SCHEMA)
        self.addCleanup(store.close)
        self.assertEqual(store.denied(), {"2003"})
        self.assertEqual(
            [stored.files[0].file for stored in store.messages("2003")],
            [NotKept(Missing.CHAT_NOT_ALLOWED)],
        )


NINETEENTH_OUTBOX = """
DROP TABLE outbox;
CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    client_key TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    text TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT,
    sending_at_ms INTEGER,
    expires_at_ms INTEGER,
    seq INTEGER NOT NULL DEFAULT 0,
    predecessor_id INTEGER REFERENCES outbox
) STRICT;
CREATE UNIQUE INDEX outbox_key
    ON outbox (client, client_key, coalesce(predecessor_id, 0));
"""


class NineteenthVersion(unittest.TestCase):
    def test_reply_that_waits_goes_on_with_its_pieces(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        Store(path, SCHEMA).close()
        before = sqlite3.connect(path)
        before.executescript(
            NINETEENTH_TARGETS
            + NINETEENTH_OUTBOX
            + """
INSERT INTO clients (name, send) VALUES ('first', 'listed');
INSERT INTO chats VALUES ('2002', 'Invented Chat', 0, NULL);
INSERT INTO allowlist VALUES ('2002', 0);
INSERT INTO chat_clients VALUES ('first', '2002', 0, 1);
INSERT INTO notification_targets VALUES ('2002', 's1', 'invented-key', 1);
INSERT INTO outbox VALUES
    (3, 'first', 'key-1', '2002', 'invented one', 'executed', NULL, 1, 9000, 4, NULL),
    (4, 'first', 'key-1', '2002', 'invented two', 'queued', NULL, NULL, 9000, 5, 3),
    (5, 'first', 'key-1', '2002', 'invented three', 'queued', NULL, NULL, NULL, 6, 4);
UPDATE sqlite_sequence SET seq = 7 WHERE name = 'outbox';
PRAGMA user_version = 19;
"""
        )
        before.close()
        store = Store(path, SCHEMA)
        self.addCleanup(store.close)
        self.assertEqual(
            [item(store, CLIENT, item_id, 1000) for item_id in (3, 4, 5)],
            [
                Item(3, "2002", Text("invented one"), "key-1", State.EXECUTED, None, 4),
                Item(
                    4, "2002", Text("invented two"), "key-1", State.QUEUED, None, 5, 3
                ),
                Item(
                    *(5, "2002", Text("invented three"), "key-1"),
                    *(State.QUEUED, None, 6, 4),
                ),
            ],
        )
        sent = []

        class Phone:
            async def send(self, store, chat_id, text, ref):
                sent.append((text, ref))
                return Executed()

        sender = Sender(store, Phone())
        while sender.send_next(lambda: 1000):
            pass
        self.assertEqual(
            sent, [("invented two", "outbox:4"), ("invented three", "outbox:5")]
        )
        queued = enqueue(store, CLIENT, "2002", Text("invented new"), "key-2", 1000, 1)
        assert isinstance(queued, Item)
        self.assertEqual(queued.id, 8)


if __name__ == "__main__":
    unittest.main()
