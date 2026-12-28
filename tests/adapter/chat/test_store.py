import itertools
import sqlite3
import tempfile
import unittest
from pathlib import Path

from invented import rights

from puppetroid.adapter.chat.channel import Executed
from puppetroid.adapter.chat.model import (
    Access,
    AccountMismatch,
    Arrived,
    Chat,
    ChatClients,
    ChatSender,
    Client,
    Item,
    Kept,
    Message,
    Missing,
    NotKept,
    Operator,
    Parsed,
    Query,
    State,
    Stored,
    StoredFile,
)
from puppetroid.adapter.chat.notification import SCHEMA, Cursor, cursor
from puppetroid.adapter.chat.outbox import Sender, enqueue, item
from puppetroid.adapter.chat.store import VERSION, FileCounts, Store, UnknownVersion

CLIENT = "first"
OTHER = "second"

OLD_LAYOUT = """
CREATE TABLE account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_id TEXT NOT NULL,
    mismatch INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE chats (
    chat_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_group INTEGER NOT NULL,
    reply_session TEXT,
    reply_key TEXT,
    reply_action INTEGER
, alias TEXT) STRICT;
CREATE TABLE allowlist (
    chat_id TEXT PRIMARY KEY
, since_seq INTEGER NOT NULL DEFAULT 0) STRICT;
CREATE TABLE messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL REFERENCES chats,
    message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    sender_key TEXT,
    text TEXT NOT NULL,
    time_ms INTEGER NOT NULL,
    UNIQUE (chat_id, message_id)
) STRICT;
CREATE TABLE cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session TEXT NOT NULL,
    seq INTEGER NOT NULL
) STRICT;
CREATE TABLE store (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        generation TEXT NOT NULL
    ) STRICT;
CREATE INDEX messages_chat_seq ON messages (chat_id, seq);
CREATE TABLE files (
        seq INTEGER PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
        sha256 TEXT,
        reason TEXT,
        mime TEXT,
        size INTEGER,
        CHECK ((sha256 IS NULL) != (reason IS NULL)),
        CHECK (sha256 IS NULL OR (mime IS NOT NULL AND size IS NOT NULL))
    ) STRICT;
CREATE INDEX files_sha256 ON files (sha256);
CREATE TABLE allowed_senders (
        chat_id TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
        sender_key TEXT NOT NULL,
        since_seq INTEGER NOT NULL,
        PRIMARY KEY (chat_id, sender_key)
    ) STRICT;
CREATE UNIQUE INDEX chats_alias ON chats (alias);
CREATE TABLE clients (
        name TEXT PRIMARY KEY
    ) STRICT;
CREATE TABLE chat_clients (
        chat_id TEXT PRIMARY KEY,
        client TEXT NOT NULL,
        since_seq INTEGER NOT NULL
    ) STRICT;
CREATE TABLE "outbox" (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client TEXT NOT NULL,
        client_key TEXT NOT NULL,
        chat_id TEXT NOT NULL,
        text TEXT NOT NULL,
        state TEXT NOT NULL
            CHECK (state IN ('queued', 'sending', 'executed', 'failed', 'unknown')),
        reason TEXT,
        sending_at_ms INTEGER,
        expires_at_ms INTEGER NOT NULL,
        UNIQUE (client, client_key)
    ) STRICT;
CREATE INDEX outbox_state ON outbox (state, id);
CREATE INDEX outbox_sending_at ON outbox (sending_at_ms);
PRAGMA user_version = 9;
"""

OLD_ROWS = """
INSERT INTO store VALUES (1, '00112233445566778899aabbccddeeff');
INSERT INTO account (id, account_id) VALUES (1, '1001');
INSERT INTO chats VALUES
    ('2002', 'Invented Chat', 0, 's1', 'invented-key', 1, 'invented-alias'),
    ('2003', 'Invented Group', 1, NULL, NULL, NULL, NULL);
INSERT INTO allowlist VALUES ('2002', 0);
INSERT INTO allowed_senders VALUES ('2003', 'key-a', 0);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented text', 1000),
        ('2003', '3002', 'Invented A', 'key-a', 'invented a', 2000),
        ('2003', '3003', 'Invented B', 'key-b', 'invented b', 3000);
INSERT INTO files VALUES
    (1, 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', NULL, 'image/jpeg', 10),
    (2, NULL, 'lost', NULL, NULL);
INSERT INTO cursor VALUES (1, 's1', 7);
INSERT INTO clients VALUES ('first');
INSERT INTO chat_clients VALUES ('2002', 'first', 0), ('2003', 'first', 0);
INSERT INTO outbox (
    client, client_key, chat_id, text, state, sending_at_ms, expires_at_ms
)
    VALUES ('first', 'key-1', '2002', 'invented sent', 'executed', 500, 9000),
        ('first', 'key-2', '2002', 'invented waiting', 'queued', NULL, 99000);
"""


TENTH_LAYOUT = """
CREATE TABLE account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_id TEXT NOT NULL,
    mismatch INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE chats (
    chat_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_group INTEGER NOT NULL,
    reply_session TEXT,
    reply_key TEXT,
    reply_action INTEGER,
    alias TEXT
) STRICT;
CREATE UNIQUE INDEX chats_alias ON chats (alias);
CREATE TABLE allowlist (
    chat_id TEXT PRIMARY KEY,
    since_seq INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL REFERENCES chats,
    message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    sender_key TEXT,
    text TEXT NOT NULL,
    time_ms INTEGER NOT NULL,
    UNIQUE (chat_id, message_id)
) STRICT;
CREATE INDEX messages_chat_seq ON messages (chat_id, seq);
CREATE TABLE cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session TEXT NOT NULL,
    seq INTEGER NOT NULL
) STRICT;
CREATE TABLE store (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    generation TEXT NOT NULL
) STRICT;
INSERT INTO store (id, generation) VALUES (1, lower(hex(randomblob(16))));
CREATE TABLE files (
    seq INTEGER PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
    sha256 TEXT,
    reason TEXT,
    mime TEXT,
    size INTEGER,
    CHECK ((sha256 IS NULL) != (reason IS NULL)),
    CHECK (sha256 IS NULL OR (mime IS NOT NULL AND size IS NOT NULL))
) STRICT;
CREATE INDEX files_sha256 ON files (sha256);
CREATE TABLE allowed_senders (
    chat_id TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
    sender_key TEXT NOT NULL,
    since_seq INTEGER NOT NULL,
    PRIMARY KEY (chat_id, sender_key)
) STRICT;
CREATE TABLE clients (
    name TEXT PRIMARY KEY
) STRICT;
CREATE TABLE chat_clients (
    chat_id TEXT PRIMARY KEY,
    client TEXT NOT NULL,
    since_seq INTEGER NOT NULL
) STRICT;
CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    client_key TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    text TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'sending', 'executed', 'failed', 'unknown')),
    reason TEXT,
    sending_at_ms INTEGER,
    expires_at_ms INTEGER NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    UNIQUE (client, client_key)
) STRICT;
CREATE INDEX outbox_state ON outbox (state, id);
CREATE INDEX outbox_sending_at ON outbox (sending_at_ms);
CREATE INDEX outbox_seq ON outbox (client, seq);
PRAGMA user_version = 10;
"""

TENTH_ROWS = """
INSERT INTO account (id, account_id) VALUES (1, '1001');
INSERT INTO chats VALUES
    ('2002', 'Invented Chat', 0, 's1', 'invented-key', 1, 'invented-alias'),
    ('2003', 'Invented Group', 1, NULL, NULL, NULL, NULL),
    ('2004', 'Invented Other', 0, 's2', 'invented-other-key', 0, NULL);
INSERT INTO allowlist VALUES ('2002', 0), ('2004', 0);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented text', 1000),
        ('2003', '3002', 'Invented A', 'key-a', 'invented a', 2000),
        ('2004', '3003', 'Invented B', 'key-b', 'invented b', 3000);
INSERT INTO cursor VALUES (1, 's2', 9);
INSERT INTO clients VALUES ('first');
INSERT INTO chat_clients VALUES ('2002', 'first', 0), ('2003', 'first', 0),
    ('2004', 'first', 0);
INSERT INTO outbox (
    client, client_key, chat_id, text, state, sending_at_ms, expires_at_ms, seq
)
    VALUES ('first', 'key-1', '2002', 'invented waiting', 'queued', NULL, 99000, 4);
"""


ELEVENTH_CORE = """
CREATE TABLE account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_id TEXT NOT NULL,
    mismatch INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE chats (
    chat_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_group INTEGER NOT NULL,
    alias TEXT
) STRICT;
CREATE UNIQUE INDEX chats_alias ON chats (alias);
CREATE TABLE allowlist (
    chat_id TEXT PRIMARY KEY,
    since_seq INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL REFERENCES chats,
    message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    sender_key TEXT,
    text TEXT NOT NULL,
    time_ms INTEGER NOT NULL,
    UNIQUE (chat_id, message_id)
) STRICT;
CREATE INDEX messages_chat_seq ON messages (chat_id, seq);
CREATE TABLE store (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    generation TEXT NOT NULL
) STRICT;
INSERT INTO store (id, generation) VALUES (1, lower(hex(randomblob(16))));
CREATE TABLE files (
    seq INTEGER PRIMARY KEY REFERENCES messages ON DELETE CASCADE,
    sha256 TEXT,
    reason TEXT,
    mime TEXT,
    size INTEGER,
    CHECK ((sha256 IS NULL) != (reason IS NULL)),
    CHECK (sha256 IS NULL OR (mime IS NOT NULL AND size IS NOT NULL))
) STRICT;
CREATE INDEX files_sha256 ON files (sha256);
CREATE TABLE allowed_senders (
    chat_id TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
    sender_key TEXT NOT NULL,
    since_seq INTEGER NOT NULL,
    PRIMARY KEY (chat_id, sender_key)
) STRICT;
CREATE TABLE clients (
    name TEXT PRIMARY KEY
) STRICT;
CREATE TABLE chat_clients (
    chat_id TEXT PRIMARY KEY,
    client TEXT NOT NULL,
    since_seq INTEGER NOT NULL
) STRICT;
CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    client_key TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    text TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'sending', 'executed', 'failed', 'unknown')),
    reason TEXT,
    sending_at_ms INTEGER,
    expires_at_ms INTEGER NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    UNIQUE (client, client_key)
) STRICT;
CREATE INDEX outbox_state ON outbox (state, id);
CREATE INDEX outbox_sending_at ON outbox (sending_at_ms);
CREATE INDEX outbox_seq ON outbox (client, seq);
PRAGMA user_version = 11;
"""

ELEVENTH_LAYOUT = (
    ELEVENTH_CORE
    + """
CREATE TABLE cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session TEXT NOT NULL,
    seq INTEGER NOT NULL
) STRICT;
CREATE TABLE notification_targets (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    session TEXT NOT NULL,
    key TEXT NOT NULL,
    action INTEGER NOT NULL
) STRICT;
CREATE VIEW sendable AS SELECT chat_id FROM notification_targets;
"""
)

ELEVENTH_ROWS = """
INSERT INTO chats VALUES ('2002', 'Invented Chat', 0, NULL);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented text', 1000);
INSERT INTO notification_targets VALUES ('2002', 's1', 'invented-key', 1);
"""


TWELFTH_LAYOUT = (
    ELEVENTH_LAYOUT
    + """
CREATE INDEX messages_time ON messages (time_ms, seq);
CREATE INDEX messages_chat_time ON messages (chat_id, time_ms, seq);
CREATE VIRTUAL TABLE messages_text USING fts5(
    text, content = 'messages', content_rowid = 'seq', tokenize = 'trigram'
);
CREATE TRIGGER messages_text_insert AFTER INSERT ON messages BEGIN
    INSERT INTO messages_text (rowid, text) VALUES (new.seq, new.text);
END;
CREATE TRIGGER messages_text_delete AFTER DELETE ON messages BEGIN
    INSERT INTO messages_text (messages_text, rowid, text)
        VALUES ('delete', old.seq, old.text);
END;
PRAGMA user_version = 12;
"""
)

TWELFTH_ROWS = f"""
INSERT INTO chats VALUES ('2002', 'Invented Chat', 0, NULL),
    ('2003', 'Invented Other', 0, NULL);
INSERT INTO allowlist VALUES ('2002', 0), ('2003', 0);
INSERT INTO chat_clients VALUES ('2002', 'first', 0), ('2003', 'second', 0);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented text', 1000),
        ('2002', '3002', 'Invented Sender', NULL, 'invented ready', 2000),
        ('2002', '3003', 'Invented Sender', NULL, 'invented failed', 3000),
        ('2002', '3004', 'Invented Sender', NULL, 'invented evicted', 4000),
        ('2003', '3005', 'Invented Sender', NULL, 'invented other', 5000),
        ('2002', '3006', 'Invented Sender', NULL, 'invented last', 6000);
INSERT INTO files VALUES
    (2, '{"a" * 64}', NULL, 'image/jpeg', 10),
    (3, NULL, 'too_large', 'image/', 99),
    (4, NULL, 'evicted', 'image/jpeg', 40),
    (5, '{"b" * 64}', NULL, 'image/png', 20);
"""

THIRTEENTH_LAYOUT = (
    TWELFTH_LAYOUT
    + """
DROP TABLE files;
CREATE TABLE files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seq INTEGER NOT NULL REFERENCES messages ON DELETE CASCADE,
    name TEXT,
    sha256 TEXT,
    reason TEXT,
    mime TEXT,
    size INTEGER,
    CHECK ((sha256 IS NULL) != (reason IS NULL)),
    CHECK (sha256 IS NULL OR (mime IS NOT NULL AND size IS NOT NULL))
) STRICT;
CREATE INDEX files_seq ON files (seq);
CREATE INDEX files_sha256 ON files (sha256);
PRAGMA user_version = 13;
"""
)

THIRTEENTH_ROWS = """
INSERT INTO chats VALUES ('2002', 'Invented Chat', 0, 'invented-alias'),
    ('2003', 'Invented Other', 0, NULL);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented before', 1000),
        ('2002', '3002', 'Invented Sender', NULL, 'invented after', 2000),
        ('2003', '3003', 'Invented Sender', NULL, 'invented other', 3000);
INSERT INTO allowlist VALUES ('2002', 0), ('2003', 0);
INSERT INTO clients VALUES ('first');
INSERT INTO chat_clients VALUES ('2002', 'first', 1), ('2003', 'gone', 0),
    ('2009', 'first', 2);
INSERT INTO notification_targets VALUES ('2002', 's1', 'invented-key', 1);
INSERT INTO outbox (client, client_key, chat_id, text, state, expires_at_ms, seq)
    VALUES ('first', 'key-1', '2002', 'invented waiting', 'queued', 600000, 4);
"""


FOURTEENTH_LAYOUT = (
    THIRTEENTH_LAYOUT
    + """
DROP TABLE clients;
DROP TABLE chat_clients;
CREATE TABLE clients (
    name TEXT PRIMARY KEY,
    send INTEGER NOT NULL CHECK (send IN (0, 1))
) STRICT;
CREATE TABLE chat_clients (
    client TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    since_seq INTEGER NOT NULL,
    answers INTEGER NOT NULL DEFAULT 0 CHECK (answers IN (0, 1)),
    PRIMARY KEY (client, chat_id)
) STRICT;
CREATE UNIQUE INDEX chat_clients_answers ON chat_clients (chat_id) WHERE answers;
PRAGMA user_version = 14;
"""
)

FOURTEENTH_ROWS = """
INSERT INTO chats VALUES ('2002', 'Invented Chat', 0, NULL);
INSERT INTO messages (chat_id, message_id, sender, sender_key, text, time_ms)
    VALUES ('2002', '3001', 'Invented Sender', NULL, 'invented text', 1000);
INSERT INTO allowlist VALUES ('2002', 0);
INSERT INTO clients VALUES ('first', 1);
INSERT INTO chat_clients VALUES ('first', '2002', 0, 1);
INSERT INTO notification_targets VALUES ('2002', 's1', 'invented-key', 1);
INSERT INTO outbox
    (client, client_key, chat_id, text, state, reason, sending_at_ms,
        expires_at_ms, seq)
VALUES
    ('first', 'key-1', '2002', 'invented sent', 'executed', NULL, 1000, 600000, 2),
    ('first', 'key-2', '2002', 'invented refused', 'failed', 'rejected', 2000,
        600000, 3),
    ('first', 'key-3', '2002', 'invented waiting', 'queued', NULL, NULL, 601000, 4);
"""


def arrived(store, client, after=0, limit=100):
    found = store.find(Client(client), Query(Arrived(after), limit=limit))
    return list(found.messages)


def message(message_id, chat_id="2002", account_id="1001", **more):
    fields = {
        "chat_id": chat_id,
        "account_id": account_id,
        "message_id": message_id,
        "sender": "Invented Sender",
        "sender_key": None,
        "text": "invented text",
        "time_ms": 1000,
        "is_group": False,
        "chat_name": "Invented Chat",
        **more,
    }
    return Message(**fields)


def event(*messages):
    return Parsed(messages=messages)


def layout(path):
    db = sqlite3.connect(path)
    try:
        tables = [
            name
            for (name,) in db.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type IN ('table', 'view') ORDER BY name"
            )
        ]
        written = db.execute(
            "SELECT name, sql FROM sqlite_master"
            " WHERE type IN ('trigger', 'view') ORDER BY name"
        ).fetchall()
        return (
            db.execute("PRAGMA user_version").fetchone(),
            written,
            {
                table: (
                    db.execute(f"PRAGMA table_xinfo({table})").fetchall(),
                    db.execute(f"PRAGMA foreign_key_list({table})").fetchall(),
                    sorted(
                        (
                            index[1:],
                            db.execute(f"PRAGMA index_xinfo({index[1]})").fetchall(),
                        )
                        for index in db.execute(f"PRAGMA index_list({table})")
                    ),
                    db.execute(
                        "SELECT sql LIKE '%STRICT' FROM sqlite_master WHERE name = ?",
                        (table,),
                    ).fetchone(),
                )
                for table in tables
            },
        )
    finally:
        db.close()


def targets(store):
    rows = store.db.execute(
        "SELECT chat_id, session, key, action FROM notification_targets"
        " ORDER BY chat_id"
    )
    return [tuple(row) for row in rows]


class StoreCase(unittest.TestCase):
    chats = ("2002", "2003", "2004")

    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.store = self.open()
        self.store.declare(rights(CLIENT, OTHER))
        for chat_id in self.chats:
            self.store.assign(chat_id, CLIENT)

    def open(self):
        store = Store(self.path, SCHEMA)
        self.addCleanup(store.close)
        return store

    def ids(self, chat_id="2002"):
        return [stored.message.message_id for stored in self.store.messages(chat_id)]


class OldLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(OLD_LAYOUT + OLD_ROWS)
        before.close()
        self.store = self.open()

    def test_new_store_has_the_layout_of_the_old_one(self):
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))

    def test_old_store_serves_what_it_held(self):
        self.assertEqual(self.store.generation(), "00112233445566778899aabbccddeeff")
        self.assertEqual(self.store.account_id(), "1001")
        self.assertEqual(cursor(self.store), Cursor("s1", 7))
        self.assertEqual(self.store.declared(), rights(CLIENT))
        self.assertEqual(
            self.store.assigned(),
            {"2002": ChatClients(CLIENT), "2003": ChatClients(CLIENT)},
        )
        self.assertEqual(
            self.store.chats(),
            [
                Chat("2002", "Invented Chat", False, Access.ALLOWED, "invented-alias"),
                Chat("2003", "Invented Group", True, Access.RESTRICTED),
            ],
        )
        served = arrived(self.store, CLIENT)
        self.assertEqual(
            [(s.seq, s.message.message_id, s.files, s.chat_alias) for s in served],
            [
                (1, "3001", (StoredFile(1, kept("a")),), "invented-alias"),
                (2, "3002", (StoredFile(2, NotKept(Missing.LOST)),), None),
            ],
        )
        self.assertEqual(self.store.served_file(CLIENT, 1), kept("a"))
        self.assertEqual(
            [item(self.store, CLIENT, item_id, 1000) for item_id in (1, 2)],
            [
                Item(1, "2002", "invented sent", "key-1", State.EXECUTED, None, 0),
                Item(2, "2002", "invented waiting", "key-2", State.QUEUED, None, 0),
            ],
        )

    def test_old_store_moves_to_this_version_and_keeps_its_rows(self):
        self.store.close()
        self.store = self.open()
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        self.assertEqual(self.ids(), ["3001"])
        self.assertEqual(self.ids("2003"), ["3002", "3003"])

    def test_old_store_sends_the_waiting_reply_and_takes_more(self):
        calls = []

        class Channel:
            def send(_, store, chat_id, text, ref):
                calls.append((chat_id, text))
                return Executed()

        sent = Sender(self.store, Channel()).send_next(lambda: 1000)
        assert sent is not None
        self.assertEqual((sent.id, sent.state), (2, State.EXECUTED))
        self.assertEqual(calls, [("2002", "invented waiting")])
        self.assertEqual(targets(self.store), [("2002", "s1", "invented-key", 1)])
        queued = enqueue(self.store, CLIENT, "2002", "invented new", "key-3", 0, 1)
        assert isinstance(queued, Item)
        self.assertEqual((queued.id, queued.seq), (3, 6))
        stored = self.store.record(event(message("3004")))
        assert isinstance(stored, Stored)
        self.assertEqual([s.seq for s in stored.new], [7])

    def test_store_of_another_version_is_refused(self):
        other = self.path.with_name("other")
        db = sqlite3.connect(other)
        db.execute("PRAGMA user_version = 8")
        db.close()
        with self.assertRaises(UnknownVersion):
            Store(other, SCHEMA)


class TenthLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(TENTH_LAYOUT + TENTH_ROWS)
        before.close()
        self.store = self.open()

    def test_reply_targets_move_to_their_own_table(self):
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        self.assertEqual(
            targets(self.store),
            [
                ("2002", "s1", "invented-key", 1),
                ("2004", "s2", "invented-other-key", 0),
            ],
        )
        columns = [row[1] for row in self.store.db.execute("PRAGMA table_info(chats)")]
        self.assertEqual(columns, ["chat_id", "name", "is_group", "alias"])

    def test_chats_with_a_target_can_still_be_answered(self):
        self.assertEqual(
            [
                (chat.chat_id, chat.can_reply)
                for chat in self.store.allowed_chats(CLIENT)
            ],
            [("2002", True), ("2004", True)],
        )
        self.assertEqual(
            [s.message.message_id for s in arrived(self.store, CLIENT, 0, 10)],
            ["3001", "3003"],
        )

    def test_new_store_has_the_layout_of_the_upgraded_one(self):
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))


class EleventhLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(ELEVENTH_LAYOUT + ELEVENTH_ROWS)
        before.close()
        self.store = self.open()

    def test_store_moves_to_this_version_and_keeps_its_rows(self):
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        self.assertEqual(self.ids(), ["3001"])
        self.assertEqual(targets(self.store), [("2002", "s1", "invented-key", 1)])

    def test_new_store_has_the_layout_of_the_upgraded_one(self):
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))

    def found(self, text):
        page = self.store.find(Operator(), Query(text=text))
        return [stored.message.message_id for stored in page.messages]

    def test_text_of_a_message_from_before_the_upgrade_is_found(self):
        self.assertEqual(self.found("vented te"), ["3001"])

    def test_upgraded_store_takes_and_forgets_messages(self):
        self.store.record(event(message("3002", text="invented later")))
        self.assertEqual(self.ids(), ["3001", "3002"])
        self.assertEqual(self.found("later"), ["3002"])
        self.store.reset()
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.found("later"), [])
        self.store.record(event(message("3003", text="invented again")))
        self.assertEqual(self.found("again"), ["3003"])


class TwelfthLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(TWELFTH_LAYOUT + TWELFTH_ROWS)
        before.close()
        self.store = self.open()

    def test_new_store_has_the_layout_of_the_upgraded_one(self):
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))

    def test_each_file_stays_with_its_message_under_the_id_it_had(self):
        self.assertEqual(
            [(s.message.message_id, s.files) for s in arrived(self.store, CLIENT)],
            [
                ("3001", ()),
                ("3002", (StoredFile(2, kept("a")),)),
                ("3003", (StoredFile(3, NotKept(Missing.TOO_LARGE, "image/", 99)),)),
                (
                    "3004",
                    (StoredFile(4, NotKept(Missing.EVICTED, "image/jpeg", 40)),),
                ),
                ("3006", ()),
            ],
        )
        self.assertEqual(
            [self.store.served_file(CLIENT, file_id) for file_id in range(1, 7)],
            [None, kept("a"), None, None, None, None],
        )
        self.assertEqual(
            self.store.served_file(OTHER, 5), kept("b", 20, mime="image/png")
        )
        self.assertEqual(self.store.kept_hashes(), {"a" * 64, "b" * 64})

    def test_new_file_takes_no_id_that_an_old_file_had(self):
        recorded = self.store.record(
            event(message("3007")), {"3007": [kept("c"), kept("d")]}
        )
        assert isinstance(recorded, Stored)
        self.assertEqual(
            recorded.new[0].files, (StoredFile(6, kept("c")), StoredFile(7, kept("d")))
        )
        self.assertEqual(self.store.served_file(CLIENT, 2), kept("a"))


class Generation(StoreCase):
    def test_store_has_a_generation_that_it_keeps(self):
        generation = self.store.generation()
        self.assertRegex(generation, "^[0-9a-f]{32}$")
        self.store.record(event(message("3001")))
        self.store.close()
        self.store = self.open()
        self.assertEqual(self.store.generation(), generation)

    def test_another_store_has_another_generation(self):
        other = Store(self.path.with_name("other"), SCHEMA)
        self.addCleanup(other.close)
        self.assertNotEqual(other.generation(), self.store.generation())


class Messages(StoreCase):
    def test_stored_message_comes_back_as_it_was_parsed(self):
        one = message("3001", sender_key="invented-key", is_group=True)
        recorded = self.store.record(event(one))
        assert isinstance(recorded, Stored)
        self.assertEqual([stored.message for stored in recorded.new], [one])
        self.assertEqual(self.store.messages("2002"), list(recorded.new))

    def test_repeated_message_is_stored_once(self):
        self.store.record(event(message("3001")))
        again = self.store.record(event(message("3001"), message("3002")))
        assert isinstance(again, Stored)
        self.assertEqual([s.message.message_id for s in again.new], ["3002"])
        self.assertEqual(self.ids(), ["3001", "3002"])

    def test_same_message_id_in_another_chat_is_another_message(self):
        self.store.record(event(message("3001")))
        self.store.record(event(message("3001", chat_id="2003")))
        self.assertEqual((self.ids("2002"), self.ids("2003")), (["3001"], ["3001"]))

    def test_seq_only_increases(self):
        self.store.record(event(message("3001"), message("3002")))
        self.store.record(event(message("3001")))
        self.store.record(event(message("4001", chat_id="2003")))
        seqs = [s.seq for chat in ("2002", "2003") for s in self.store.messages(chat)]
        self.assertEqual(seqs, sorted(set(seqs)))
        self.assertEqual(len(seqs), 3)

    def test_chat_is_ordered_by_message_id_not_by_arrival(self):
        self.store.record(event(message("10")))
        self.store.record(event(message("9")))
        stored = self.store.messages("2002")
        self.assertEqual([s.message.message_id for s in stored], ["9", "10"])
        self.assertGreater(stored[0].seq, stored[1].seq)

    def test_messages_survive_a_restart(self):
        self.store.record(event(message("3001")))
        self.store.close()
        self.store = self.open()
        self.assertEqual(self.ids(), ["3001"])


class Chats(StoreCase):
    def test_chat_has_a_name_and_a_kind(self):
        self.store.record(event(message("3001")))
        self.store.record(
            event(message("4001", "2003", is_group=True, chat_name="Invented Group")),
        )
        self.assertEqual(
            self.store.chats(),
            [
                Chat("2002", "Invented Chat", False, Access.DENIED),
                Chat("2003", "Invented Group", True, Access.DENIED),
            ],
        )

    def test_chat_takes_its_newest_name(self):
        self.store.record(event(message("3001")))
        self.store.record(event(message("3002", chat_name="Invented Rename")))
        self.assertEqual(
            [chat.name for chat in self.store.chats()], ["Invented Rename"]
        )

    def test_allowlist_starts_empty_and_takes_allow_and_deny(self):
        self.store.record(event(message("3001")))
        self.assertEqual(self.store.chats()[0].access, Access.DENIED)
        self.store.allow("2002")
        self.store.allow("2002")
        self.assertEqual(self.store.chats()[0].access, Access.ALLOWED)
        self.store.deny("2002")
        self.assertEqual(self.store.chats()[0].access, Access.DENIED)

    def test_chat_can_be_allowed_before_its_first_message(self):
        self.store.allow("2002")
        self.assertEqual(self.store.chats(), [])
        self.store.record(event(message("3001")))
        self.assertEqual(self.store.chats()[0].access, Access.ALLOWED)


class Served(StoreCase):
    def served(self, after=0):
        return [
            stored.message.message_id for stored in arrived(self.store, CLIENT, after)
        ]

    def test_message_from_before_its_chat_was_allowed_is_never_served(self):
        self.store.record(event(message("3001")))
        self.store.allow("2002")
        self.assertEqual(self.served(), [])
        self.store.record(event(message("3002")))
        self.assertEqual(self.served(), ["3002"])

    def test_chat_allowed_before_its_first_message_serves_it(self):
        self.store.allow("2002")
        self.store.record(event(message("3001")))
        self.assertEqual(self.served(), ["3001"])

    def test_messages_of_other_chats_do_not_open_an_older_one(self):
        self.store.allow("2003")
        self.store.record(event(message("3001")))
        self.store.record(event(message("4001", chat_id="2003")))
        self.store.allow("2002")
        self.store.record(event(message("4002", chat_id="2003")))
        self.store.record(event(message("3002")))
        self.assertEqual(self.served(), ["4001", "4002", "3002"])

    def test_allowing_an_allowed_chat_again_hides_nothing(self):
        self.store.allow("2002")
        self.store.record(event(message("3001")))
        self.store.allow("2002")
        self.assertEqual(self.served(), ["3001"])

    def test_message_from_the_time_a_chat_was_denied_is_never_served(self):
        self.store.allow("2002")
        self.store.record(event(message("3001")))
        self.store.deny("2002")
        self.store.record(event(message("3002")))
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.store.record(event(message("3003")))
        self.assertEqual(self.served(), ["3003"])


def before_the_second_read(store, change):
    reads = itertools.count(1)

    def trace(statement):
        if statement.lstrip().startswith("SELECT") and next(reads) == 2:
            change()

    store.db.set_trace_callback(trace)


def kept(digit, size=10, mime="image/jpeg", name=None):
    return Kept(digit * 64, mime, size, name)


class ThirteenthLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(THIRTEENTH_LAYOUT + THIRTEENTH_ROWS)
        before.close()
        self.store = self.open()

    def test_new_store_has_the_layout_of_the_upgraded_one(self):
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))

    def test_client_of_a_chat_reads_it_from_the_same_message_on_and_answers(self):
        self.assertEqual(
            self.store.assigned(),
            {
                "2002": ChatClients(CLIENT),
                "2003": ChatClients("gone"),
                "2009": ChatClients(CLIENT),
            },
        )
        self.assertEqual(
            [s.message.message_id for s in arrived(self.store, CLIENT)], ["3002"]
        )
        self.assertEqual(
            [
                (chat.chat_id, chat.can_reply)
                for chat in self.store.allowed_chats(CLIENT)
            ],
            [("2002", True)],
        )

    def test_reply_that_waits_over_the_upgrade_still_leaves(self):
        calls = []

        class Channel:
            def send(_, store, chat_id, text, ref):
                calls.append(text)
                return Executed()

        Sender(self.store, Channel()).send_next(lambda: 1000)
        self.assertEqual(calls, ["invented waiting"])


class FourteenthLayout(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(FOURTEENTH_LAYOUT + FOURTEENTH_ROWS)
        before.close()
        self.store = self.open()

    def test_new_store_has_the_layout_of_the_upgraded_one(self):
        self.assertEqual(
            self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION
        )
        new = self.path.with_name("new")
        Store(new, SCHEMA).close()
        self.assertEqual(layout(new), layout(self.path))

    def test_each_item_is_a_reply_of_one_piece_and_keeps_what_it_held(self):
        self.assertEqual(
            [item(self.store, CLIENT, item_id, 1000) for item_id in (1, 2, 3)],
            [
                Item(1, "2002", "invented sent", "key-1", State.EXECUTED, None, 2),
                Item(
                    2, "2002", "invented refused", "key-2", State.FAILED, "rejected", 3
                ),
                Item(3, "2002", "invented waiting", "key-3", State.QUEUED, None, 4),
            ],
        )
        self.assertEqual(
            enqueue(self.store, CLIENT, "2002", "invented waiting", "key-3", 0, 1),
            Item(3, "2002", "invented waiting", "key-3", State.QUEUED, None, 4),
        )

    def test_reply_that_waits_keeps_its_deadline(self):
        waiting = item(self.store, CLIENT, 3, 600_999)
        assert waiting is not None
        self.assertEqual(waiting.state, State.QUEUED)
        expired = item(self.store, CLIENT, 3, 601_000)
        assert expired is not None
        self.assertEqual((expired.state, expired.reason), (State.FAILED, "expired"))

    def test_send_from_before_the_upgrade_counts_toward_the_limit(self):
        calls = []

        class Channel:
            def send(_, store, chat_id, text, ref):
                calls.append(text)
                return Executed()

        sender = Sender(self.store, Channel(), 1)
        self.assertIsNone(sender.send_next(lambda: 61_999))
        self.assertIsNotNone(sender.send_next(lambda: 62_000))
        self.assertEqual(calls, ["invented waiting"])

    def test_item_ids_go_on(self):
        queued = enqueue(self.store, CLIENT, "2002", "invented new", "key-4", 0, 1)
        assert isinstance(queued, Item)
        self.assertEqual(queued.id, 4)

    def test_store_of_the_next_version_is_refused(self):
        self.store.db.execute(f"PRAGMA user_version = {VERSION + 1}")
        with self.assertRaises(UnknownVersion):
            self.open()


class FourteenthLayoutAfterAReset(StoreCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        before = sqlite3.connect(self.path)
        before.executescript(
            FOURTEENTH_LAYOUT + FOURTEENTH_ROWS + "DELETE FROM outbox;"
        )
        before.close()
        self.store = self.open()

    def test_item_ids_go_on_after_the_items_that_had_them(self):
        queued = enqueue(self.store, CLIENT, "2002", "invented new", "key-4", 0, 1)
        assert isinstance(queued, Item)
        self.assertEqual(queued.id, 4)


class FilesCase(StoreCase):
    def record(self, seq, files, chat_id="2002"):
        messages = [message(message_id, chat_id) for message_id in files]
        recorded = self.store.record(event(*messages), files)
        assert isinstance(recorded, Stored)
        return recorded.new

    def files(self, chat_id="2002"):
        return [
            [file.file for file in stored.files]
            for stored in self.store.messages(chat_id)
        ]


class Files(FilesCase):
    def test_message_comes_back_with_the_files_it_was_stored_with(self):
        gone = NotKept(Missing.TOO_LARGE, "image/", 99, "invented.png")
        same = [kept("b", name="one.jpg"), gone, kept("b", name='a\n/"\0.jpg')]
        new = self.record(1, {"3001": [kept("a")], "3002": [], "3003": same})
        self.assertEqual(self.files(), [[kept("a")], [], same])
        self.assertEqual(self.store.messages("2002"), list(new))

    def test_each_file_has_an_id_of_its_own_that_no_later_file_takes(self):
        self.record(1, {"3001": [], "3002": [kept("a"), kept("a")]})
        self.record(2, {"3003": [kept("b")]})
        ids = [[f.id for f in s.files] for s in self.store.messages("2002")]
        self.assertEqual(ids, [[], [1, 2], [3]])
        self.store.reset()
        new = self.record(3, {"3004": [kept("c")]})
        self.assertEqual([file.id for file in new[0].files], [4])

    def test_oldest_file_of_one_message_goes_first(self):
        self.record(1, {"3001": [kept("b", 40), kept("a", 40, name="two.jpg")]})
        self.assertEqual(self.store.evict(40), ["b" * 64])
        self.assertEqual(
            self.files(),
            [
                [
                    NotKept(Missing.EVICTED, "image/jpeg", 40),
                    kept("a", 40, name="two.jpg"),
                ]
            ],
        )

    def test_repeated_message_keeps_its_first_file(self):
        self.record(1, {"3001": [NotKept(Missing.GONE)]})
        self.record(2, {"3001": [kept("a")], "3002": [kept("b")]})
        self.assertEqual(self.files(), [[NotKept(Missing.GONE)], [kept("b")]])

    def test_store_tells_which_messages_of_a_chat_it_holds(self):
        self.record(1, {"3001": []})
        self.record(2, {"3002": []}, chat_id="2003")
        self.assertEqual(self.store.known("2002", ["3001", "3002"]), {"3001"})
        self.assertEqual(self.store.known("2002", []), set())

    def test_file_that_a_message_has_is_found_by_its_hash(self):
        self.record(1, {"3001": [kept("a")], "3002": [NotKept(Missing.LOST)]})
        self.assertEqual(self.store.kept("a" * 64), kept("a"))
        self.assertIsNone(self.store.kept("b" * 64))
        self.assertEqual(self.store.kept_hashes(), {"a" * 64})

    def test_oldest_files_go_first_over_the_total_and_their_messages_say_so(self):
        self.record(1, {"3001": [kept("a", 40)]})
        self.record(2, {"3002": [kept("b", 40)]})
        self.assertEqual(self.store.evict(100), [])
        self.record(3, {"3003": [kept("c", 40)]})
        self.assertEqual(self.store.evict(100), ["a" * 64])
        evicted = NotKept(Missing.EVICTED, "image/jpeg", 40)
        self.assertEqual(self.files(), [[evicted], [kept("b", 40)], [kept("c", 40)]])
        self.assertEqual(self.store.evict(100), [])
        self.assertEqual(self.store.evict(0), ["b" * 64, "c" * 64])

    def test_picture_of_two_messages_counts_once_and_is_as_old_as_the_newer(self):
        self.record(1, {"3001": [kept("a", 60)]})
        self.record(2, {"3002": [kept("b", 30)]})
        self.record(3, {"3003": [kept("a", 60)]})
        self.assertEqual(self.store.evict(90), [])
        self.record(4, {"3004": [kept("c", 30)]})
        self.assertEqual(self.store.evict(90), ["b" * 64])
        self.assertEqual(self.store.evict(30), ["a" * 64])
        evicted = NotKept(Missing.EVICTED, "image/jpeg", 60)
        self.assertEqual(self.files()[::2], [[evicted], [evicted]])

    def test_counts_hold_the_files_kept_and_the_reasons_of_the_others(self):
        self.store.allow("2002")
        self.store.allow("2003")
        self.assertEqual(self.store.file_counts(CLIENT), FileCounts(0, 0, {}))
        self.record(1, {"3001": [kept("a", 60)], "3002": [kept("a", 60)]})
        self.record(2, {"3003": [kept("b", 30)], "3004": [NotKept(Missing.LOST)]})
        self.record(3, {"3005": [NotKept(Missing.LOST)], "3006": []}, chat_id="2003")
        self.assertEqual(
            self.store.file_counts(CLIENT), FileCounts(2, 90, {Missing.LOST: 2})
        )

    def test_counts_hold_the_files_that_the_client_is_served(self):
        self.store.allow("2002")
        self.store.allow("2003")
        self.record(1, {"3001": [kept("a", 60)]})
        self.store.unassign("2003", CLIENT)
        self.store.assign("2003", OTHER)
        self.record(
            2, {"4001": [kept("a", 60)], "4002": [kept("b", 30)]}, chat_id="2003"
        )
        self.record(3, {"4003": [NotKept(Missing.LOST)]}, chat_id="2003")
        self.record(4, {"5001": [kept("c", 10)]}, chat_id="2005")
        self.assertEqual(self.store.file_counts(CLIENT), FileCounts(1, 60, {}))
        self.assertEqual(
            self.store.file_counts(OTHER), FileCounts(2, 90, {Missing.LOST: 1})
        )
        self.store.deny("2002")
        self.assertEqual(self.store.file_counts(CLIENT), FileCounts(0, 0, {}))

    def test_file_evicted_during_the_count_is_counted_once(self):
        self.store.allow("2002")
        self.record(1, {"3001": [kept("a", 60)]})
        other = self.open()
        before_the_second_read(self.store, lambda: other.evict(0))
        self.assertEqual(self.store.file_counts(CLIENT), FileCounts(1, 60, {}))

    def test_files_survive_a_restart(self):
        self.record(1, {"3001": [kept("a")]})
        self.store.close()
        self.store = self.open()
        self.assertEqual(self.files(), [[kept("a")]])

    def test_reset_forgets_every_file(self):
        self.record(1, {"3001": [kept("a")], "3002": [NotKept(Missing.LOST)]})
        self.store.reset()
        self.assertEqual(self.store.kept_hashes(), set())

    def test_reset_of_an_adapter_from_before_the_files_still_works(self):
        self.record(1, {"3001": [kept("a")], "3002": [NotKept(Missing.LOST)]})
        with self.store.transaction() as db:
            for table in ("outbox", "messages", "chats", "allowlist", "account"):
                db.execute(f"DELETE FROM {table}")
        self.assertEqual(self.store.kept_hashes(), set())


class ServedFiles(FilesCase):
    def file_id(self, seq, files, chat_id="2002"):
        return self.record(seq, files, chat_id)[0].files[0].id

    def test_file_of_an_allowed_chat_is_served_by_its_id(self):
        self.store.allow("2002")
        file_id = self.file_id(1, {"3001": [kept("a")]})
        self.assertEqual(self.store.served_file(CLIENT, file_id), kept("a"))

    def test_message_without_a_kept_file_serves_none(self):
        self.store.allow("2002")
        self.record(1, {"3001": [], "3002": [NotKept(Missing.LOST)]})
        self.assertEqual(
            [self.store.served_file(CLIENT, file_id) for file_id in (1, 2)],
            [None, None],
        )

    def test_file_of_a_chat_that_is_not_allowed_is_not_served(self):
        file_id = self.file_id(1, {"3001": [kept("a")]})
        self.assertIsNone(self.store.served_file(CLIENT, file_id))

    def test_file_from_before_its_chat_was_allowed_is_not_served(self):
        file_id = self.file_id(1, {"3001": [kept("a")]})
        self.store.allow("2002")
        self.assertIsNone(self.store.served_file(CLIENT, file_id))

    def test_picture_of_two_chats_is_served_for_the_allowed_one_only(self):
        self.store.allow("2002")
        allowed = self.file_id(1, {"3001": [kept("a")]})
        denied = self.file_id(2, {"4001": [kept("a")]}, chat_id="2003")
        self.assertEqual(self.store.served_file(CLIENT, allowed), kept("a"))
        self.assertIsNone(self.store.served_file(CLIENT, denied))

    def test_evicted_file_is_not_served(self):
        self.store.allow("2002")
        file_id = self.file_id(1, {"3001": [kept("a")]})
        self.store.evict(0)
        self.assertIsNone(self.store.served_file(CLIENT, file_id))


class SendersCase(StoreCase):
    def say(self, seq, message_id, sender_key, chat_id="2002", **more):
        said = message(message_id, chat_id, sender_key=sender_key, **more)
        recorded = self.store.record(event(said))
        assert isinstance(recorded, Stored)
        return recorded.new[0].seq

    def served(self):
        return [stored.message.message_id for stored in arrived(self.store, CLIENT)]

    def access(self, chat_id="2002"):
        chat = self.store.chat(chat_id)
        assert chat is not None
        return chat.access


class Restricted(SendersCase):
    def test_restricted_chat_serves_its_allowed_senders_only(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.say(2, "3002", "key-a")
        self.say(3, "3003", "key-b")
        self.say(4, "3004", None)
        self.assertEqual(self.served(), ["3002"])

    def test_restricted_chat_is_covered_and_says_that_it_is_restricted(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.assertTrue(self.store.allowed("2002"))
        self.assertEqual(self.store.allowlist(), {"2002"})
        self.assertEqual(self.access(), Access.RESTRICTED)

    def test_nothing_from_before_a_sender_was_allowed_is_served(self):
        self.say(1, "3001", "key-a")
        self.say(2, "3002", "key-b")
        self.store.allow_senders("2002", ["key-a"])
        self.say(3, "3003", "key-b")
        self.store.allow_senders("2002", ["key-b"])
        self.say(4, "3004", "key-b")
        self.say(5, "3005", "key-a")
        self.assertEqual(self.served(), ["3004", "3005"])

    def test_allowing_an_allowed_sender_again_hides_nothing(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.say(2, "3002", "key-a")
        self.store.allow_senders("2002", ["key-a", "key-b"])
        self.assertEqual(self.served(), ["3002"])

    def test_message_from_the_time_a_sender_was_denied_is_never_served(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a", "key-b"])
        self.say(2, "3002", "key-a")
        self.store.deny_senders("2002", ["key-a"])
        self.say(3, "3003", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.say(4, "3004", "key-a")
        self.say(5, "3005", "key-b")
        self.assertEqual(self.served(), ["3004", "3005"])

    def test_sender_is_allowed_in_one_chat_only(self):
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.store.allow_senders("2002", ["key-a"])
        self.say(3, "4002", "key-a", chat_id="2003")
        self.say(4, "3002", "key-a")
        self.assertEqual(self.served(), ["3002"])
        self.assertFalse(self.store.allowed("2003"))

    def test_chat_whose_last_sender_is_denied_is_not_allowed(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.deny_senders("2002", ["key-a"])
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), [])
        self.assertFalse(self.store.allowed("2002"))
        self.assertEqual(self.access(), Access.DENIED)

    def test_open_chat_that_is_restricted_serves_nothing_from_before(self):
        self.store.allow("2002")
        self.say(1, "3001", "key-a")
        self.say(2, "3002", "key-b")
        self.assertEqual(self.served(), ["3001", "3002"])
        self.store.allow_senders("2002", ["key-a"])
        self.say(3, "3003", "key-b")
        self.say(4, "3004", "key-a")
        self.assertEqual(self.served(), ["3004"])

    def test_restricted_chat_that_is_opened_serves_everyone_from_then_on(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.say(2, "3002", "key-a")
        self.say(3, "3003", "key-b")
        self.store.allow("2002")
        self.say(4, "3004", "key-b")
        self.say(5, "3005", None)
        self.assertEqual(self.served(), ["3004", "3005"])
        self.assertEqual(self.access(), Access.ALLOWED)

    def test_opened_chat_forgets_its_senders(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.allow("2002")
        self.store.allow_senders("2002", ["key-b"])
        self.say(2, "3002", "key-a")
        self.say(3, "3003", "key-b")
        self.assertEqual(self.served(), ["3003"])

    def test_denied_chat_forgets_its_senders(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.deny("2002")
        self.assertFalse(self.store.allowed("2002"))
        self.store.allow_senders("2002", ["key-b"])
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), [])

    def test_chat_that_an_older_adapter_opened_starts_from_no_sender(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.db.execute("INSERT INTO allowlist VALUES ('2002', 1)")
        self.say(2, "3002", "key-b")
        self.assertEqual(self.served(), ["3002"])
        self.assertEqual(self.access(), Access.ALLOWED)
        self.store.allow_senders("2002", ["key-b"])
        self.say(3, "3003", "key-a")
        self.say(4, "3004", "key-b")
        self.assertEqual(self.served(), ["3004"])

    def test_store_tells_whether_a_message_would_be_served(self):
        self.say(1, "3001", "key-a")
        self.assertFalse(self.store.admits("2002", "key-a"))
        self.store.allow_senders("2002", ["key-a"])
        self.assertTrue(self.store.admits("2002", "key-a"))
        self.assertFalse(self.store.admits("2002", "key-b"))
        self.assertFalse(self.store.admits("2002", None))
        self.assertFalse(self.store.admits("2003", "key-a"))
        self.store.allow("2002")
        self.assertTrue(self.store.admits("2002", "key-b"))
        self.assertTrue(self.store.admits("2002", None))

    def test_file_of_a_sender_who_is_not_allowed_is_not_served(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        files = {"3002": [kept("a")], "3003": [kept("a")], "3004": [kept("a")]}
        senders = {"3002": "key-a", "3003": "key-b", "3004": None}
        said = [message(name, sender_key=key) for name, key in senders.items()]
        recorded = self.store.record(event(*said), files)
        assert isinstance(recorded, Stored)
        self.assertEqual(
            [self.store.served_file(CLIENT, s.files[0].id) for s in recorded.new],
            [kept("a"), None, None],
        )

    def test_list_of_allowed_chats_tells_a_restricted_one_by_its_senders(self):
        self.store.allow("2003")
        self.say(1, "3001", "key-a", time_ms=1000)
        self.say(2, "4001", "key-a", chat_id="2003", time_ms=2000)
        self.store.allow_senders("2002", ["key-a"])
        self.assertEqual(
            [
                (chat.chat_id, chat.restricted, chat.last_message_ms)
                for chat in self.store.allowed_chats(CLIENT)
            ],
            [("2002", True, None), ("2003", False, 2000)],
        )
        self.say(3, "3002", "key-a", time_ms=3000)
        self.say(4, "3003", "key-b", time_ms=4000)
        self.assertEqual(self.store.allowed_chats(CLIENT)[0].last_message_ms, 3000)

    def test_reset_forgets_the_senders(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.reset()
        self.assertEqual(self.store.allowlist(), set())
        self.store.assign("2002", CLIENT)
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), [])

    def test_reset_of_an_adapter_from_before_the_senders_forgets_them(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        with self.store.transaction() as db:
            for table in ("outbox", "messages", "chats", "allowlist", "account"):
                db.execute(f"DELETE FROM {table}")
        self.assertEqual(self.store.allowlist(), set())

    def test_restriction_survives_a_restart(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.close()
        self.store = self.open()
        self.say(2, "3002", "key-b")
        self.say(3, "3003", "key-a")
        self.assertEqual(self.served(), ["3003"])


class Senders(SendersCase):
    def test_chat_lists_who_wrote_in_it_with_the_latest_first(self):
        self.say(1, "3001", "key-a", sender="Invented A", time_ms=1000)
        self.say(2, "3002", "key-b", sender="Invented B", time_ms=2000)
        self.say(3, "3003", "key-a", sender="Invented Rename", time_ms=3000)
        self.say(4, "4001", "key-c", chat_id="2003", time_ms=4000)
        self.say(5, "3004", "key-b", sender="Invented B", time_ms=2500)
        self.assertEqual(
            self.store.senders("2002"),
            [
                ChatSender("key-b", "Invented B", 2, 2500, allowed=False),
                ChatSender("key-a", "Invented Rename", 2, 3000, allowed=False),
            ],
        )
        self.assertEqual(self.store.senders("2004"), [])

    def test_list_says_which_senders_a_restricted_chat_allows(self):
        self.say(1, "3001", "key-a")
        self.say(2, "3002", "key-b")
        self.store.allow_senders("2002", ["key-b"])
        allowed = {s.sender_key: s.allowed for s in self.store.senders("2002")}
        self.assertEqual(allowed, {"key-a": False, "key-b": True})

    def test_open_chat_allows_every_sender_also_one_without_a_key(self):
        self.say(1, "3001", "key-a")
        self.say(2, "3002", None, sender="Invented Keyless")
        self.say(3, "3003", None, sender="Invented Keyless")
        keyless = ChatSender(None, "Invented Keyless", 2, 1000, allowed=False)
        self.assertEqual(self.store.senders("2002")[0], keyless)
        self.store.allow("2002")
        self.assertEqual(
            [sender.allowed for sender in self.store.senders("2002")], [True, True]
        )
        self.store.allow_senders("2002", ["key-a"])
        self.assertEqual(
            [sender.allowed for sender in self.store.senders("2002")], [False, True]
        )


class Aliases(SendersCase):
    def alias(self, chat_id="2002"):
        chat = self.store.chat(chat_id)
        assert chat is not None
        return chat.alias

    def test_chat_has_no_alias_at_first(self):
        self.say(1, "3001", "key-a")
        self.assertIsNone(self.alias())
        self.assertEqual(self.store.resolve("2002"), "2002")

    def test_alias_stands_for_its_chat(self):
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.assertTrue(self.store.set_alias("2003", "invented-alias"))
        self.assertEqual((self.alias(), self.alias("2003")), (None, "invented-alias"))
        self.assertEqual(self.store.resolve("invented-alias"), "2003")

    def test_name_that_no_chat_has_stands_for_itself(self):
        self.say(1, "3001", "key-a")
        self.assertEqual(self.store.resolve("invented-alias"), "invented-alias")

    def test_alias_belongs_to_one_chat(self):
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.assertTrue(self.store.set_alias("2002", "invented-alias"))
        self.assertFalse(self.store.set_alias("2003", "invented-alias"))
        self.assertEqual((self.alias(), self.alias("2003")), ("invented-alias", None))

    def test_chat_has_one_alias_and_takes_the_same_one_again(self):
        self.say(1, "3001", "key-a")
        self.assertTrue(self.store.set_alias("2002", "invented-alias"))
        self.assertTrue(self.store.set_alias("2002", "invented-alias"))
        self.assertTrue(self.store.set_alias("2002", "another-alias"))
        self.assertEqual(self.alias(), "another-alias")
        self.assertEqual(self.store.resolve("invented-alias"), "invented-alias")

    def test_cleared_alias_is_free_for_another_chat(self):
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.store.set_alias("2002", "invented-alias")
        self.assertTrue(self.store.set_alias("2002", None))
        self.assertIsNone(self.alias())
        self.assertTrue(self.store.set_alias("2003", "invented-alias"))

    def test_chat_that_posted_nothing_takes_no_alias(self):
        self.assertFalse(self.store.set_alias("2002", "invented-alias"))
        self.say(1, "3001", "key-a")
        self.assertIsNone(self.alias())

    def test_alias_is_never_a_chat_id(self):
        self.say(1, "3001", "key-a")
        for alias in ("2003", "2a", "-a", "A", "a_b", "a b", "", "a" * 33, "ä"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                self.store.set_alias("2002", alias)
        for alias in ("a", "a2", "a-b", "a" * 32):
            with self.subTest(alias=alias):
                self.assertTrue(self.store.set_alias("2002", alias))

    def test_message_carries_the_alias_that_its_chat_has_now(self):
        self.store.allow("2002")
        self.say(1, "3001", "key-a")
        self.assertEqual(
            [stored.chat_alias for stored in arrived(self.store, CLIENT)],
            [None],
        )
        self.store.set_alias("2002", "invented-alias")
        recorded = self.store.record(event(message("3002")))
        assert isinstance(recorded, Stored)
        self.assertEqual(recorded.new[0].chat_alias, "invented-alias")
        self.assertEqual(
            [stored.chat_alias for stored in arrived(self.store, CLIENT)],
            ["invented-alias"] * 2,
        )

    def test_alias_outlives_a_rename_a_denial_and_a_restart(self):
        self.say(1, "3001", "key-a")
        self.store.set_alias("2002", "invented-alias")
        self.say(2, "3002", "key-a", chat_name="Invented Rename")
        self.store.allow("2002")
        self.store.deny("2002")
        self.store.close()
        self.store = self.open()
        self.assertEqual(self.alias(), "invented-alias")

    def test_list_of_allowed_chats_carries_each_alias(self):
        self.store.allow("2002")
        self.store.allow("2003")
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.store.set_alias("2003", "invented-alias")
        self.assertEqual(
            [(chat.chat_id, chat.alias) for chat in self.store.allowed_chats(CLIENT)],
            [("2002", None), ("2003", "invented-alias")],
        )

    def test_reset_forgets_the_aliases(self):
        self.say(1, "3001", "key-a")
        self.store.set_alias("2002", "invented-alias")
        self.store.reset()
        self.say(2, "3002", "key-a")
        self.assertIsNone(self.alias())
        self.assertEqual(self.store.resolve("invented-alias"), "invented-alias")


class Clients(SendersCase):
    chats = ()

    def test_chat_has_no_client_at_first(self):
        self.store.allow("2002")
        self.assertEqual(self.store.assigned(), {})
        self.assertFalse(self.store.has_client("2002"))

    def test_chat_takes_a_client_that_answers(self):
        self.assertIsNone(self.store.assign("2002", "first"))
        self.assertEqual(self.store.assigned(), {"2002": ChatClients("first")})
        self.assertTrue(self.store.has_client("2002"))

    def test_chat_takes_readers_without_one_that_answers(self):
        self.assertFalse(self.store.add_reader("2002", "first"))
        self.assertFalse(self.store.add_reader("2002", "second"))
        self.assertFalse(self.store.add_reader("2002", "second"))
        self.assertEqual(
            self.store.assigned(),
            {"2002": ChatClients(None, frozenset({"first", "second"}))},
        )
        self.assertTrue(self.store.has_client("2002"))

    def test_client_that_answered_before_stays_a_reader_and_is_told(self):
        self.store.assign("2002", "first")
        self.assertEqual(self.store.assign("2002", "second"), "first")
        self.assertEqual(
            self.store.assigned(),
            {"2002": ChatClients("second", frozenset({"first"}))},
        )

    def test_client_that_goes_on_answering_tells_no_former_one(self):
        self.store.assign("2002", "first")
        self.store.add_reader("2002", "second")
        self.assertIsNone(self.store.assign("2002", "first"))
        self.assertEqual(
            self.store.assigned(),
            {"2002": ChatClients("first", frozenset({"second"}))},
        )

    def test_client_that_answers_becomes_a_reader_only(self):
        self.store.assign("2002", "first")
        self.store.assign("2003", "first")
        self.assertTrue(self.store.add_reader("2002", "first"))
        self.assertEqual(
            self.store.assigned(),
            {
                "2002": ChatClients(None, frozenset({"first"})),
                "2003": ChatClients("first"),
            },
        )

    def test_store_holds_no_second_client_that_answers_a_chat(self):
        self.store.assign("2002", "first")
        self.store.add_reader("2002", "second")
        for change in (
            "UPDATE chat_clients SET answers = 1 WHERE client = 'second'",
            "INSERT INTO chat_clients VALUES ('third', '2002', 0, 1)",
            "INSERT INTO chat_clients VALUES ('first', '2002', 0, 0)",
            "UPDATE chat_clients SET answers = 2",
        ):
            with self.subTest(change), self.assertRaises(sqlite3.IntegrityError):
                self.store.db.execute(change)

    def test_client_has_several_chats(self):
        self.store.assign("2002", "first")
        self.store.assign("2003", "first")
        self.assertEqual(
            self.store.assigned(),
            {"2002": ChatClients("first"), "2003": ChatClients("first")},
        )

    def test_one_client_is_taken_off_one_chat(self):
        for chat_id in ("2002", "2003"):
            self.store.assign(chat_id, "first")
            self.store.add_reader(chat_id, "second")
        self.assertTrue(self.store.unassign("2002", "first"))
        self.assertTrue(self.store.unassign("2003", "second"))
        self.assertFalse(self.store.unassign("2003", "second"))
        self.assertEqual(
            self.store.assigned(),
            {
                "2002": ChatClients(None, frozenset({"second"})),
                "2003": ChatClients("first"),
            },
        )

    def test_clients_of_a_chat_outlive_a_restart_and_not_a_denial(self):
        for chat_id in ("2002", "2003"):
            self.store.allow(chat_id)
            self.store.assign(chat_id, "first")
            self.store.add_reader(chat_id, "second")
        self.store.close()
        self.store = self.open()
        self.store.deny("2002")
        self.store.allow("2002")
        self.assertEqual(
            self.store.assigned(),
            {"2003": ChatClients("first", frozenset({"second"}))},
        )

    def test_reset_forgets_the_clients_of_the_chats(self):
        self.say(1, "3001", "key-a")
        self.store.assign("2002", "first")
        self.store.add_reader("2002", "second")
        self.store.reset()
        self.assertEqual(self.store.assigned(), {})

    def test_no_client_is_declared_at_first(self):
        new = Store(self.path.with_name("new"), SCHEMA)
        self.addCleanup(new.close)
        self.assertEqual(new.declared(), {})

    def test_declared_clients_are_those_of_the_last_declaration(self):
        self.store.declare(rights("first", "second"))
        self.store.declare(rights("second", none=["third"]))
        self.assertEqual(self.store.declared(), rights("second", none=["third"]))

    def test_declaration_survives_a_restart_and_a_reset(self):
        self.store.declare(rights("first", none=["second"]))
        self.store.reset()
        self.store.close()
        self.store = self.open()
        self.assertEqual(self.store.declared(), rights("first", none=["second"]))


class ServedToClients(SendersCase):
    chats = ()

    def served(self, client=CLIENT):
        stored = arrived(self.store, client)
        return [s.message.message_id for s in stored]

    def test_latest_message_is_the_last_one_that_the_client_is_served(self):
        self.assertEqual(self.store.latest(CLIENT), (0, None))
        self.store.allow("2002")
        self.store.allow("2003")
        self.store.assign("2003", OTHER)
        self.say(1, "3001", "key-a", time_ms=1000)
        self.store.assign("2002", CLIENT)
        self.assertEqual(self.store.latest(CLIENT), (0, None))
        first = self.say(2, "3002", "key-a", time_ms=2000)
        second = self.say(3, "4001", "key-a", chat_id="2003", time_ms=3000)
        self.say(4, "5001", "key-a", chat_id="2004", time_ms=4000)
        self.assertEqual(self.store.latest(CLIENT), (first, 2000))
        self.assertEqual(self.store.latest(OTHER), (second, 3000))
        self.store.allow_senders("2003", ["key-a"])
        self.say(5, "4002", "key-b", chat_id="2003", time_ms=5000)
        self.assertEqual(self.store.latest(OTHER), (0, None))
        third = self.say(6, "4003", "key-a", chat_id="2003", time_ms=6000)
        self.assertEqual(self.store.latest(OTHER), (third, 6000))

    def test_position_passes_no_item_that_changed_while_it_was_read(self):
        self.store.assign("2002", CLIENT)
        self.store.allow("2002")
        self.say(1, "3001", "key-a")
        other = self.open()
        changed = []

        def change():
            changed.append(enqueue(other, CLIENT, "2002", "an answer", "key-1", 0, 1))
            other.record(event(message("3002")))

        before_the_second_read(self.store, change)
        position = self.store.position(Client(CLIENT))
        self.assertLess(position, changed[0].seq)

    def test_chat_without_a_client_is_served_to_nobody(self):
        self.store.allow("2002")
        self.say(1, "3001", "key-a")
        self.assertEqual(self.served(), [])
        self.assertFalse(self.store.serves(CLIENT, "2002"))
        self.assertEqual(self.store.allowed_chats(CLIENT), [])

    def test_client_is_served_its_chats_and_no_chat_of_another_client(self):
        for chat_id, client in (("2002", CLIENT), ("2003", OTHER), ("2004", CLIENT)):
            self.store.allow(chat_id)
            self.store.assign(chat_id, client)
        self.say(1, "3001", "key-a")
        self.say(2, "4001", "key-a", chat_id="2003")
        self.say(3, "5001", "key-a", chat_id="2004")
        self.assertEqual(self.served(), ["3001", "5001"])
        self.assertEqual(self.served(OTHER), ["4001"])
        self.assertEqual(
            [chat.chat_id for chat in self.store.allowed_chats(CLIENT)],
            ["2002", "2004"],
        )
        self.assertEqual(
            [chat.chat_id for chat in self.store.allowed_chats(OTHER)], ["2003"]
        )

    def test_store_tells_whether_a_client_is_served_a_chat(self):
        self.store.assign("2002", CLIENT)
        self.assertFalse(self.store.serves(CLIENT, "2002"))
        self.store.allow("2002")
        self.assertTrue(self.store.serves(CLIENT, "2002"))
        self.assertFalse(self.store.serves(OTHER, "2002"))
        self.assertFalse(self.store.serves(CLIENT, "2003"))

    def test_nothing_from_before_a_chat_got_its_client_is_served(self):
        self.store.allow("2002")
        self.say(1, "3001", "key-a", time_ms=1000)
        self.store.assign("2002", CLIENT)
        self.assertEqual(self.served(), [])
        self.assertIsNone(self.store.allowed_chats(CLIENT)[0].last_message_ms)
        self.say(2, "3002", "key-a", time_ms=2000)
        self.assertEqual(self.served(), ["3002"])
        self.assertEqual(self.store.allowed_chats(CLIENT)[0].last_message_ms, 2000)

    def test_giving_a_chat_to_its_client_again_hides_nothing(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.assign("2002", CLIENT)
        self.assertEqual(self.served(), ["3001"])

    def test_moved_chat_serves_its_new_client_from_the_move_on(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.assign("2002", OTHER)
        self.store.unassign("2002", CLIENT)
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), [])
        self.assertEqual(self.served(OTHER), ["3002"])
        self.assertFalse(self.store.serves(CLIENT, "2002"))
        self.assertTrue(self.store.serves(OTHER, "2002"))

    def test_chat_that_moves_back_serves_nothing_from_before(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.unassign("2002", CLIENT)
        self.store.assign("2002", OTHER)
        self.say(2, "3002", "key-a")
        self.store.assign("2002", CLIENT)
        self.store.unassign("2002", OTHER)
        self.say(3, "3003", "key-a")
        self.assertEqual(self.served(), ["3003"])
        self.assertEqual(self.served(OTHER), [])

    def test_two_readers_are_served_the_same_message(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.store.add_reader("2002", OTHER)
        said = self.say(1, "3001", "key-a", time_ms=1000)
        for client in (CLIENT, OTHER):
            with self.subTest(client=client):
                self.assertEqual(self.served(client), ["3001"])
                self.assertEqual(self.store.latest(client), (said, 1000))
                self.assertTrue(self.store.serves(client, "2002"))
        self.assertTrue(self.store.may_send(CLIENT, "2002"))
        self.assertFalse(self.store.may_send(OTHER, "2002"))

    def test_each_reader_is_served_from_the_message_at_which_it_came(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.add_reader("2002", OTHER)
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), ["3001", "3002"])
        self.assertEqual(self.served(OTHER), ["3002"])

    def test_change_of_who_answers_opens_and_hides_no_message(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.add_reader("2002", OTHER)
        self.say(2, "3002", "key-a")
        for change in (
            lambda: self.store.assign("2002", OTHER),
            lambda: self.store.assign("2002", CLIENT),
            lambda: self.store.add_reader("2002", OTHER),
            lambda: self.store.add_reader("2002", CLIENT),
        ):
            change()
            self.assertEqual(self.served(), ["3001", "3002"])
            self.assertEqual(self.served(OTHER), ["3002"])

    def test_only_the_client_that_answers_and_may_send_can_reply(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.store.add_reader("2002", OTHER)
        self.say(1, "3001", "key-a")
        self.store.db.execute(
            "INSERT INTO notification_targets VALUES ('2002', 's1', 'invented-key', 1)"
        )

        def can_reply():
            return [
                chat.can_reply
                for client in (CLIENT, OTHER)
                for chat in self.store.allowed_chats(client)
            ]

        self.assertEqual(can_reply(), [True, False])
        self.store.declare(rights(OTHER, none=[CLIENT]))
        self.assertEqual(can_reply(), [False, False])
        self.assertFalse(self.store.may_send(CLIENT, "2002"))
        self.assertEqual(self.served(), ["3001"])
        self.store.declare(rights(OTHER))
        self.assertFalse(self.store.may_send(CLIENT, "2002"))
        self.store.declare(rights(CLIENT, OTHER))
        self.assertEqual(can_reply(), [True, False])

    def test_client_that_sends_to_any_chat_can_reply_in_each_allowed_one_that_it_reads(
        self,
    ):
        self.store.declare(rights(CLIENT, any=[OTHER]))
        for number, chat_id in enumerate(("2002", "2003", "2004", "2005"), 1):
            self.store.allow(chat_id)
            self.store.assign(chat_id, CLIENT)
            self.say(number, f"300{number}", "key-a", chat_id=chat_id)
            self.store.db.execute(
                "INSERT INTO notification_targets VALUES (?, 's1', ?, 1)",
                (chat_id, f"invented-key-{chat_id}"),
            )
        for chat_id in ("2002", "2004", "2005"):
            self.store.add_reader(chat_id, OTHER)
        self.store.deny("2004")
        self.store.allow_senders("2005", ["key-b"])

        def may_send(client):
            return [
                chat_id
                for chat_id in ("2002", "2003", "2004", "2005")
                if self.store.may_send(client, chat_id)
            ]

        self.assertEqual(may_send(OTHER), ["2002", "2005"])
        self.assertEqual(may_send(CLIENT), ["2002", "2003", "2005"])
        self.assertEqual(
            [
                (chat.chat_id, chat.can_reply)
                for chat in self.store.allowed_chats(OTHER)
            ],
            [("2002", True), ("2005", True)],
        )
        self.assertEqual(
            self.store.assigned()["2002"], ChatClients(CLIENT, frozenset({OTHER}))
        )
        self.assertEqual(self.served(OTHER), [])

    def test_right_to_send_to_any_chat_is_the_one_of_the_last_declaration(self):
        self.store.allow("2002")
        self.store.add_reader("2002", CLIENT)
        for declared, allowed in (
            (rights(CLIENT), False),
            (rights(any=[CLIENT]), True),
            (rights(CLIENT, any=[OTHER]), False),
            (rights(any=[CLIENT]), True),
            (rights(OTHER, none=[CLIENT]), False),
        ):
            with self.subTest(declared=declared):
                self.store.declare(declared)
                self.assertEqual(self.store.may_send(CLIENT, "2002"), allowed)

    def test_chat_that_gave_its_client_up_starts_anew_with_it(self):
        self.store.allow("2002")
        self.store.assign("2002", CLIENT)
        self.say(1, "3001", "key-a")
        self.store.unassign("2002", CLIENT)
        self.say(2, "3002", "key-a")
        self.assertEqual(self.served(), [])
        self.store.assign("2002", CLIENT)
        self.say(3, "3003", "key-a")
        self.assertEqual(self.served(), ["3003"])

    def test_restricted_chat_serves_its_senders_to_its_client_only(self):
        self.say(1, "3001", "key-a")
        self.store.allow_senders("2002", ["key-a"])
        self.store.assign("2002", OTHER)
        self.say(2, "3002", "key-a")
        self.say(3, "3003", "key-b")
        self.assertEqual(self.served(), [])
        self.assertEqual(self.served(OTHER), ["3002"])

    def test_file_is_served_to_the_client_of_its_chat_only(self):
        self.store.allow("2002")
        before = message("3001")
        after = message("3002")
        files = {"3001": [kept("a")], "3002": [kept("a")]}
        first = self.store.record(event(before), files)
        self.store.assign("2002", OTHER)
        second = self.store.record(event(after), files)
        assert isinstance(first, Stored) and isinstance(second, Stored)
        early, late = first.new[0].files[0].id, second.new[0].files[0].id
        self.assertIsNone(self.store.served_file(CLIENT, late))
        self.assertIsNone(self.store.served_file(OTHER, early))
        self.assertEqual(self.store.served_file(OTHER, late), kept("a"))


class Account(StoreCase):
    def test_first_account_id_is_kept(self):
        self.assertIsNone(self.store.account_id())
        self.store.record(event(message("3001")))
        self.assertEqual(self.store.account_id(), "1001")
        self.assertFalse(self.store.halted())

    def test_another_account_id_stops_storing(self):
        self.store.record(event(message("3001")))
        other = self.store.record(event(message("3002", account_id="1009")))
        self.assertEqual(other, AccountMismatch())
        self.assertTrue(self.store.halted())
        self.assertEqual(self.store.account_id(), "1001")
        back = self.store.record(event(message("3003")))
        self.assertEqual(back, AccountMismatch())
        self.assertEqual(self.ids(), ["3001"])

    def test_stop_survives_a_restart(self):
        self.store.record(event(message("3001")))
        self.store.record(event(message("3002", account_id="1009")))
        self.store.close()
        self.store = self.open()
        self.assertTrue(self.store.halted())

    def test_tag_without_an_account_id_is_stored_under_the_known_account(self):
        self.store.record(event(message("3001")))
        self.store.record(event(message("3002", account_id=None)))
        self.assertEqual(self.ids(), ["3001", "3002"])
        self.assertFalse(self.store.halted())


if __name__ == "__main__":
    unittest.main()
