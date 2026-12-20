import sqlite3
from collections.abc import Collection, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from puppetroid.adapter.chat.model import (
    ALIAS,
    CHAT_NOT_ALLOWED,
    Access,
    AccountMismatch,
    AllowedChat,
    Chat,
    ChatSender,
    Cursor,
    Kept,
    Message,
    Missing,
    NotKept,
    Parsed,
    State,
    Stored,
    StoredMessage,
)

type File = Kept | NotKept

VERSION = 11

SCHEMA = f"""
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
    state TEXT NOT NULL CHECK (state IN ({", ".join(repr(s.value) for s in State)})),
    reason TEXT,
    sending_at_ms INTEGER,
    expires_at_ms INTEGER NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    UNIQUE (client, client_key)
) STRICT;
CREATE INDEX outbox_state ON outbox (state, id);
CREATE INDEX outbox_sending_at ON outbox (sending_at_ms);
CREATE INDEX outbox_seq ON outbox (client, seq);
CREATE TABLE notification_targets (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    session TEXT NOT NULL,
    key TEXT NOT NULL,
    action INTEGER NOT NULL
) STRICT;
CREATE VIEW sendable AS SELECT chat_id FROM notification_targets;
"""

TO_10 = """
ALTER TABLE outbox ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
CREATE INDEX outbox_seq ON outbox (client, seq);
"""

TO_11 = """
CREATE TABLE notification_targets (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    session TEXT NOT NULL,
    key TEXT NOT NULL,
    action INTEGER NOT NULL
) STRICT;
INSERT INTO notification_targets (chat_id, session, key, action)
    SELECT chat_id, reply_session, reply_key, reply_action FROM chats
    WHERE reply_session IS NOT NULL AND reply_key IS NOT NULL
        AND reply_action IS NOT NULL;
CREATE VIEW sendable AS SELECT chat_id FROM notification_targets;
ALTER TABLE chats DROP COLUMN reply_session;
ALTER TABLE chats DROP COLUMN reply_key;
ALTER TABLE chats DROP COLUMN reply_action;
"""

UPGRADES = {9: TO_10, 10: TO_11}


MESSAGES = """
SELECT m.seq, m.chat_id, m.message_id, m.sender, m.sender_key, m.text, m.time_ms,
    c.name, c.is_group, c.alias, (SELECT account_id FROM account) AS account_id,
    f.seq AS file_seq, f.sha256, f.reason, f.mime, f.size
FROM messages m JOIN chats c USING (chat_id) LEFT JOIN files f ON f.seq = m.seq
"""

KEPT = "SELECT DISTINCT sha256, size FROM files WHERE sha256 IS NOT NULL"

SERVED = """
(
    m.seq > (SELECT since_seq FROM allowlist WHERE chat_id = m.chat_id)
    OR m.seq > (
        SELECT since_seq FROM allowed_senders
        WHERE chat_id = m.chat_id AND sender_key = m.sender_key
    )
)
"""

SERVED_TO = f"""
(
    {SERVED}
    AND m.seq > (
        SELECT since_seq FROM chat_clients
        WHERE chat_id = m.chat_id AND client = :client
    )
)
"""

GRANTED = """
SELECT chat_id FROM (
    SELECT chat_id FROM allowlist UNION SELECT chat_id FROM allowed_senders
)
"""

LATEST = f"""
SELECT seq, time_ms FROM messages
WHERE seq = (
    SELECT max((
        SELECT m.seq FROM messages m
        WHERE m.chat_id = c.chat_id AND {SERVED_TO}
        ORDER BY m.seq DESC LIMIT 1
    ))
    FROM chat_clients c WHERE c.client = :client
)
"""

SERVED_FILES = f"FROM files f CROSS JOIN messages m USING (seq) WHERE {SERVED_TO}"

UNSERVED_QUEUED = f"""
SELECT o.id FROM outbox o
WHERE o.state = '{State.QUEUED.value}' AND NOT EXISTS (
    SELECT 1 FROM chat_clients c
    WHERE c.chat_id = o.chat_id AND c.client = o.client AND c.chat_id IN ({GRANTED})
)
ORDER BY o.id
"""

SERVES = f"""
SELECT 1 FROM chat_clients
WHERE chat_id = :chat AND client = :client AND chat_id IN ({GRANTED})
"""

CHATS = f"""
SELECT c.chat_id, c.name, c.is_group, c.alias,
    CASE
        WHEN a.chat_id IS NOT NULL THEN {Access.ALLOWED.value!r}
        WHEN EXISTS (SELECT 1 FROM allowed_senders WHERE chat_id = c.chat_id)
            THEN {Access.RESTRICTED.value!r}
        ELSE {Access.DENIED.value!r}
    END AS access
FROM chats c LEFT JOIN allowlist a USING (chat_id)
"""

ALLOWED_CHATS = f"""
SELECT c.chat_id, c.name, c.is_group, c.alias,
    c.chat_id IN (SELECT chat_id FROM sendable) AS can_reply, a.chat_id IS NULL AS restricted,
    (
        SELECT m.time_ms FROM messages m
        WHERE m.chat_id = c.chat_id AND {SERVED_TO}
        ORDER BY m.seq DESC LIMIT 1
    ) AS last_message_ms
FROM chats c LEFT JOIN allowlist a USING (chat_id)
WHERE c.chat_id IN ({GRANTED})
    AND c.chat_id IN (SELECT chat_id FROM chat_clients WHERE client = :client)
ORDER BY length(c.chat_id), c.chat_id
"""

SENDERS = """
SELECT m.sender_key, m.sender, n.messages, m.time_ms,
    s.chat_id IS NOT NULL
        OR EXISTS (SELECT 1 FROM allowlist WHERE chat_id = m.chat_id) AS allowed
FROM (
    SELECT max(seq) AS seq, count(*) AS messages FROM messages
    WHERE chat_id = ? GROUP BY sender_key
) n
JOIN messages m USING (seq)
LEFT JOIN allowed_senders s
    ON s.chat_id = m.chat_id AND s.sender_key = m.sender_key
ORDER BY m.seq DESC
"""


@dataclass(frozen=True, slots=True)
class FileCounts:
    kept: int
    bytes: int
    failed: Mapping[Missing, int]


class UnknownVersion(Exception):
    def __init__(self, path: Path, version: int) -> None:
        super().__init__(
            f"the store {path} has version {version}, and this adapter reads"
            f" version {VERSION}"
        )


class Store:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, autocommit=True)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("PRAGMA foreign_keys = ON")
        if self._version() != VERSION:
            with self.transaction() as db:
                found = self._version()
                if found == 0:
                    db.executescript(SCHEMA)
                elif found not in UPGRADES:
                    raise UnknownVersion(path, found)
                else:
                    for version in range(found, VERSION):
                        db.executescript(UPGRADES[version])
                db.execute(f"PRAGMA user_version = {VERSION}")

    def close(self) -> None:
        self.db.close()

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def generation(self) -> str:
        return self.db.execute("SELECT generation FROM store").fetchone()[0]

    def latest(self, client: str) -> tuple[int, int | None]:
        row = self.db.execute(LATEST, {"client": client}).fetchone()
        return (0, None) if row is None else (row["seq"], row["time_ms"])

    def record(
        self,
        session: str,
        seq: int,
        parsed: Parsed,
        files: Mapping[str, File] = MappingProxyType({}),
    ) -> Stored | AccountMismatch:
        with self.transaction() as db:
            if not _admit_account(db, parsed.messages):
                return AccountMismatch()
            new = _insert(db, parsed, files)
            db.execute(
                "INSERT INTO cursor (id, session, seq) VALUES (1, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET session = excluded.session, seq ="
                " CASE WHEN session = excluded.session"
                " THEN max(seq, excluded.seq) ELSE excluded.seq END",
                (session, seq),
            )
            return Stored(new, parsed.skipped)

    def cursor(self) -> Cursor | None:
        row = self.db.execute("SELECT session, seq FROM cursor").fetchone()
        return None if row is None else Cursor(row["session"], row["seq"])

    def messages(self, chat_id: str) -> list[StoredMessage]:
        rows = self.db.execute(
            f"{MESSAGES} WHERE m.chat_id = ?"
            " ORDER BY length(m.message_id), m.message_id",
            (chat_id,),
        )
        return [_stored(row) for row in rows]

    def allowed_after(self, client: str, seq: int, limit: int) -> list[StoredMessage]:
        rows = self.db.execute(
            f"{MESSAGES} WHERE m.seq > :seq AND {SERVED_TO}"
            " ORDER BY m.seq LIMIT :limit",
            {"client": client, "seq": seq, "limit": limit},
        )
        return [_stored(row) for row in rows]

    def known(self, chat_id: str, message_ids: Collection[str]) -> set[str]:
        rows = self.db.execute(
            "SELECT message_id FROM messages WHERE chat_id = ? AND message_id IN"
            f" ({', '.join('?' * len(message_ids))})",
            (chat_id, *message_ids),
        )
        return {row["message_id"] for row in rows}

    def kept(self, sha256: str) -> Kept | None:
        row = self.db.execute(
            "SELECT sha256, mime, size FROM files WHERE sha256 = ? LIMIT 1", (sha256,)
        ).fetchone()
        return None if row is None else Kept(row["sha256"], row["mime"], row["size"])

    def kept_hashes(self) -> set[str]:
        return {row["sha256"] for row in self.db.execute(KEPT)}

    def served_file(self, client: str, seq: int) -> Kept | None:
        row = self.db.execute(
            "SELECT f.sha256, f.mime, f.size FROM files f JOIN messages m USING (seq)"
            f" WHERE f.seq = :seq AND f.sha256 IS NOT NULL AND {SERVED_TO}",
            {"client": client, "seq": seq},
        ).fetchone()
        return None if row is None else Kept(row["sha256"], row["mime"], row["size"])

    def evict(self, max_total: int) -> list[str]:
        evicted = []
        with self.transaction() as db:
            while _kept_bytes(db) > max_total:
                oldest = db.execute(
                    "SELECT sha256 FROM files WHERE sha256 IS NOT NULL"
                    " GROUP BY sha256 ORDER BY max(seq) LIMIT 1"
                ).fetchone()["sha256"]
                db.execute(
                    "UPDATE files SET sha256 = NULL, reason = ? WHERE sha256 = ?",
                    (Missing.EVICTED.value, oldest),
                )
                evicted.append(oldest)
        return evicted

    def file_counts(self, client: str) -> FileCounts:
        kept = self.db.execute(
            "SELECT count(*), coalesce(sum(size), 0) FROM"
            f" (SELECT DISTINCT f.sha256, f.size {SERVED_FILES}"
            " AND f.sha256 IS NOT NULL)",
            {"client": client},
        ).fetchone()
        failed = self.db.execute(
            f"SELECT f.reason, count(*) AS count {SERVED_FILES}"
            " AND f.reason IS NOT NULL GROUP BY f.reason",
            {"client": client},
        )
        return FileCounts(
            kept[0], kept[1], {Missing(row["reason"]): row["count"] for row in failed}
        )

    def chats(self) -> list[Chat]:
        return [_chat(row) for row in self.db.execute(f"{CHATS} ORDER BY c.chat_id")]

    def chat(self, chat_id: str) -> Chat | None:
        row = self.db.execute(f"{CHATS} WHERE c.chat_id = ?", (chat_id,)).fetchone()
        return None if row is None else _chat(row)

    def allowed_chats(self, client: str) -> list[AllowedChat]:
        return [
            AllowedChat(
                row["chat_id"],
                row["name"],
                bool(row["is_group"]),
                bool(row["can_reply"]),
                bool(row["restricted"]),
                row["last_message_ms"],
                row["alias"],
            )
            for row in self.db.execute(ALLOWED_CHATS, {"client": client})
        ]

    def senders(self, chat_id: str) -> list[ChatSender]:
        return [
            ChatSender(
                row["sender_key"],
                row["sender"],
                row["messages"],
                row["time_ms"],
                bool(row["allowed"]),
            )
            for row in self.db.execute(SENDERS, (chat_id,))
        ]

    def allowed(self, chat_id: str) -> bool:
        found = self.db.execute(f"{GRANTED} WHERE chat_id = ?", (chat_id,))
        return found.fetchone() is not None

    def serves(self, client: str, chat_id: str) -> bool:
        found = self.db.execute(SERVES, {"client": client, "chat": chat_id})
        return found.fetchone() is not None

    def admits(self, chat_id: str, sender_key: str | None) -> bool:
        found = self.db.execute(
            "SELECT 1 FROM allowlist WHERE chat_id = :chat UNION ALL"
            " SELECT 1 FROM allowed_senders"
            " WHERE chat_id = :chat AND sender_key = :sender",
            {"chat": chat_id, "sender": sender_key},
        )
        return found.fetchone() is not None

    def resolve(self, chat: str) -> str:
        row = self.db.execute(
            "SELECT chat_id FROM chats WHERE alias = ?", (chat,)
        ).fetchone()
        return chat if row is None else row["chat_id"]

    def forget_target(self, session: str, key: str) -> None:
        self.db.execute(
            "DELETE FROM notification_targets WHERE session = ? AND key = ?",
            (session, key),
        )

    def set_alias(self, chat_id: str, alias: str | None) -> bool:
        if alias is not None and not ALIAS.fullmatch(alias):
            raise ValueError(alias)
        try:
            changed = self.db.execute(
                "UPDATE chats SET alias = ? WHERE chat_id = ?", (alias, chat_id)
            )
        except sqlite3.IntegrityError:
            return False
        return changed.rowcount == 1

    def allowlist(self) -> set[str]:
        return {row["chat_id"] for row in self.db.execute(GRANTED)}

    def allow(self, chat_id: str) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM allowed_senders WHERE chat_id = ?", (chat_id,))
            db.execute(
                "INSERT OR IGNORE INTO allowlist (chat_id, since_seq)"
                " SELECT ?, coalesce(max(seq), 0) FROM messages",
                (chat_id,),
            )

    def allow_senders(self, chat_id: str, sender_keys: Iterable[str]) -> None:
        with self.transaction() as db:
            opened = db.execute(
                "DELETE FROM allowlist WHERE chat_id = ? RETURNING 1", (chat_id,)
            ).fetchall()
            if opened:
                db.execute("DELETE FROM allowed_senders WHERE chat_id = ?", (chat_id,))
            db.executemany(
                "INSERT OR IGNORE INTO allowed_senders (chat_id, sender_key, since_seq)"
                " SELECT ?, ?, coalesce(max(seq), 0) FROM messages",
                [(chat_id, sender_key) for sender_key in sender_keys],
            )
            fail_unserved(db)

    def deny(self, chat_id: str) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM allowlist WHERE chat_id = ?", (chat_id,))
            db.execute("DELETE FROM allowed_senders WHERE chat_id = ?", (chat_id,))
            fail_unserved(db)

    def deny_senders(self, chat_id: str, sender_keys: Iterable[str]) -> None:
        with self.transaction() as db:
            db.executemany(
                "DELETE FROM allowed_senders WHERE chat_id = ? AND sender_key = ?",
                [(chat_id, sender_key) for sender_key in sender_keys],
            )
            fail_unserved(db)

    def declared(self) -> set[str]:
        return {row["name"] for row in self.db.execute("SELECT name FROM clients")}

    def declare(self, clients: Iterable[str]) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM clients")
            db.executemany(
                "INSERT INTO clients (name) VALUES (?)",
                [(client,) for client in clients],
            )

    def assigned(self) -> dict[str, str]:
        rows = self.db.execute("SELECT chat_id, client FROM chat_clients")
        return {row["chat_id"]: row["client"] for row in rows}

    def assign(self, chat_id: str, client: str) -> str | None:
        with self.transaction() as db:
            former = db.execute(
                "DELETE FROM chat_clients WHERE chat_id = ? AND client != ?"
                " RETURNING client",
                (chat_id, client),
            ).fetchone()
            db.execute(
                "INSERT OR IGNORE INTO chat_clients (chat_id, client, since_seq)"
                " SELECT ?, ?, coalesce(max(seq), 0) FROM messages",
                (chat_id, client),
            )
            fail_unserved(db)
            return None if former is None else former["client"]

    def unassign(self, chat_id: str) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM chat_clients WHERE chat_id = ?", (chat_id,))
            fail_unserved(db)

    def reset(self) -> None:
        with self.transaction() as db:
            for table in (
                "outbox",
                "messages",
                "chats",
                "allowlist",
                "chat_clients",
                "account",
            ):
                db.execute(f"DELETE FROM {table}")
            db.execute("UPDATE store SET generation = lower(hex(randomblob(16)))")

    def account_id(self) -> str | None:
        row = self.db.execute("SELECT account_id FROM account").fetchone()
        return None if row is None else row["account_id"]

    def halted(self) -> bool:
        row = self.db.execute("SELECT mismatch FROM account").fetchone()
        return row is not None and bool(row["mismatch"])


def fail_unserved(db: sqlite3.Connection) -> None:
    for row in db.execute(UNSERVED_QUEUED).fetchall():
        db.execute(
            "UPDATE outbox SET state = ?, reason = ?, seq = ? WHERE id = ?",
            (State.FAILED.value, CHAT_NOT_ALLOWED, next_seq(db), row["id"]),
        )


def next_seq(db: sqlite3.Connection) -> int:
    db.execute(
        "INSERT INTO sqlite_sequence (name, seq) SELECT 'messages', 0"
        " WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'messages')"
    )
    return db.execute(
        "UPDATE sqlite_sequence SET seq = seq + 1 WHERE name = 'messages' RETURNING seq"
    ).fetchone()[0]


def _stored(row: sqlite3.Row) -> StoredMessage:
    return StoredMessage(
        row["seq"],
        Message(
            chat_id=row["chat_id"],
            account_id=row["account_id"],
            message_id=row["message_id"],
            sender=row["sender"],
            sender_key=row["sender_key"],
            text=row["text"],
            time_ms=row["time_ms"],
            is_group=bool(row["is_group"]),
            chat_name=row["name"],
        ),
        _file(row),
        row["alias"],
    )


def _file(row: sqlite3.Row) -> File | None:
    if row["file_seq"] is None:
        return None
    if row["sha256"] is None:
        return NotKept(Missing(row["reason"]), row["mime"], row["size"])
    return Kept(row["sha256"], row["mime"], row["size"])


def _kept_bytes(db: sqlite3.Connection) -> int:
    return db.execute(f"SELECT coalesce(sum(size), 0) FROM ({KEPT})").fetchone()[0]


def _chat(row: sqlite3.Row) -> Chat:
    return Chat(
        row["chat_id"],
        row["name"],
        bool(row["is_group"]),
        Access(row["access"]),
        row["alias"],
    )


def _admit_account(db: sqlite3.Connection, messages: tuple[Message, ...]) -> bool:
    known = db.execute("SELECT account_id, mismatch FROM account").fetchone()
    if known is not None and known["mismatch"]:
        return False
    seen = messages[0].account_id if messages else None
    if seen is None:
        return True
    if known is None:
        db.execute("INSERT INTO account (id, account_id) VALUES (1, ?)", (seen,))
        return True
    if known["account_id"] == seen:
        return True
    db.execute("UPDATE account SET mismatch = 1")
    return False


def _insert(
    db: sqlite3.Connection, parsed: Parsed, files: Mapping[str, File]
) -> tuple[StoredMessage, ...]:
    if not parsed.messages:
        return ()
    chat = parsed.messages[0]
    alias = db.execute(
        "INSERT INTO chats (chat_id, name, is_group) VALUES (?, ?, ?)"
        " ON CONFLICT (chat_id) DO UPDATE SET"
        " name = excluded.name, is_group = excluded.is_group"
        " RETURNING alias",
        (chat.chat_id, chat.chat_name, chat.is_group),
    ).fetchone()["alias"]
    reply = parsed.reply
    if reply is None:
        db.execute(
            "DELETE FROM notification_targets WHERE chat_id = ?", (chat.chat_id,)
        )
    else:
        db.execute(
            "INSERT INTO notification_targets (chat_id, session, key, action)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (chat_id) DO UPDATE SET"
            " session = excluded.session, key = excluded.key,"
            " action = excluded.action",
            (chat.chat_id, reply.session, reply.key, reply.action),
        )
    new = []
    for message in parsed.messages:
        inserted = db.execute(
            "INSERT INTO messages"
            " (chat_id, message_id, sender, sender_key, text, time_ms)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (chat_id, message_id) DO NOTHING"
            " RETURNING seq",
            (
                message.chat_id,
                message.message_id,
                message.sender,
                message.sender_key,
                message.text,
                message.time_ms,
            ),
        ).fetchall()
        file = files.get(message.message_id)
        for row in inserted:
            if file is not None:
                _insert_file(db, row["seq"], file)
            new.append(StoredMessage(row["seq"], message, file, alias))
    return tuple(new)


def _insert_file(db: sqlite3.Connection, seq: int, file: File) -> None:
    sha256, reason = (
        (file.sha256, None) if isinstance(file, Kept) else (None, file.reason.value)
    )
    db.execute(
        "INSERT INTO files (seq, sha256, reason, mime, size) VALUES (?, ?, ?, ?, ?)",
        (seq, sha256, reason, file.mime, file.size),
    )
