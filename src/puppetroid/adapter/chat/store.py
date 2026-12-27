import json
import logging
import re
import sqlite3
from collections.abc import (
    Callable,
    Collection,
    Generator,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from puppetroid.adapter.chat.model import (
    ALIAS,
    CHAT_NOT_ALLOWED,
    OPERATOR,
    PREDECESSOR_NOT_EXECUTED,
    Access,
    AccountMismatch,
    AllowedChat,
    Arrived,
    Chat,
    ChatClients,
    ChatSender,
    Client,
    File,
    Kept,
    Known,
    Message,
    Missing,
    Newest,
    NotKept,
    Operator,
    Page,
    Parsed,
    ParseFailure,
    Query,
    RuledChat,
    Rules,
    Scope,
    State,
    Stored,
    StoredFile,
    StoredMessage,
)

type Write = Callable[[sqlite3.Connection], None]

log = logging.getLogger(__name__)

VERSION = 16
TRIGRAM = 3
LIKE_ESCAPE = re.compile(r"[\\%_]")

FILES = """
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
"""

CLIENTS = """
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
"""

INTERJECT = """
ALTER TABLE clients ADD COLUMN interject INTEGER NOT NULL DEFAULT 0
    CHECK (interject IN (0, send));
"""

OUTBOX = f"""
CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    client_key TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    text TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ({", ".join(repr(s.value) for s in State)})),
    reason TEXT,
    sending_at_ms INTEGER,
    expires_at_ms INTEGER,
    seq INTEGER NOT NULL DEFAULT 0,
    predecessor_id INTEGER REFERENCES outbox,
    CHECK (predecessor_id IS NOT NULL OR expires_at_ms IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX outbox_key
    ON outbox (client, client_key, coalesce(predecessor_id, 0));
CREATE UNIQUE INDEX outbox_successor ON outbox (predecessor_id)
    WHERE predecessor_id IS NOT NULL;
CREATE INDEX outbox_state ON outbox (state, id);
CREATE INDEX outbox_sending_at ON outbox (sending_at_ms);
CREATE INDEX outbox_seq ON outbox (client, seq);
"""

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
CREATE TABLE store (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    generation TEXT NOT NULL
) STRICT;
INSERT INTO store (id, generation) VALUES (1, lower(hex(randomblob(16))));
{FILES}
CREATE TABLE allowed_senders (
    chat_id TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
    sender_key TEXT NOT NULL,
    since_seq INTEGER NOT NULL,
    PRIMARY KEY (chat_id, sender_key)
) STRICT;
{CLIENTS}
{INTERJECT}
{OUTBOX}
"""

LOOKUP = """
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
"""

TO_10 = """
ALTER TABLE outbox ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
CREATE INDEX outbox_seq ON outbox (client, seq);
"""

TO_11 = """
ALTER TABLE chats DROP COLUMN reply_session;
ALTER TABLE chats DROP COLUMN reply_key;
ALTER TABLE chats DROP COLUMN reply_action;
"""

TO_12 = f"""
{LOOKUP}
INSERT INTO messages_text (messages_text) VALUES ('rebuild');
"""

TO_13 = f"""
ALTER TABLE files RENAME TO files_by_seq;
DROP INDEX files_sha256;
{FILES}
INSERT INTO files (id, seq, sha256, reason, mime, size)
    SELECT seq, seq, sha256, reason, mime, size FROM files_by_seq;
DROP TABLE files_by_seq;
"""

TO_14 = f"""
CREATE TABLE former_clients AS SELECT name FROM clients;
CREATE TABLE former_chat_clients AS SELECT client, chat_id, since_seq FROM chat_clients;
DROP TABLE clients;
DROP TABLE chat_clients;
{CLIENTS}
INSERT INTO clients (name, send) SELECT name, 1 FROM former_clients;
INSERT INTO chat_clients (client, chat_id, since_seq, answers)
    SELECT client, chat_id, since_seq, 1 FROM former_chat_clients;
DROP TABLE former_clients;
DROP TABLE former_chat_clients;
"""

TO_15 = f"""
CREATE TABLE former_outbox AS SELECT * FROM outbox;
CREATE TABLE former_item_ids AS
    SELECT seq FROM sqlite_sequence WHERE name = 'outbox';
DROP TABLE outbox;
{OUTBOX}
INSERT INTO outbox
    (id, client, client_key, chat_id, text, state, reason, sending_at_ms,
        expires_at_ms, seq)
    SELECT id, client, client_key, chat_id, text, state, reason, sending_at_ms,
        expires_at_ms, seq
    FROM former_outbox;
DELETE FROM sqlite_sequence WHERE name = 'outbox';
INSERT INTO sqlite_sequence (name, seq) SELECT 'outbox', seq FROM former_item_ids;
DROP TABLE former_outbox;
DROP TABLE former_item_ids;
"""

UPGRADES = {
    9: TO_10,
    10: TO_11,
    11: TO_12,
    12: TO_13,
    13: TO_14,
    14: TO_15,
    15: INTERJECT,
}


FOUND = """
SELECT m.seq, m.chat_id, m.message_id, m.sender, m.sender_key, m.text, m.time_ms,
    c.name, c.is_group, c.alias, (SELECT account_id FROM account) AS account_id,
    (
        SELECT json_group_array(
            json_array(id, name, sha256, reason, mime, size) ORDER BY id
        )
        FROM files WHERE seq = m.seq
    ) AS files
FROM {source} CROSS JOIN chats c USING (chat_id)
"""

MESSAGES = FOUND.format(source="messages m")

BY_TEXT = "messages_text t CROSS JOIN messages m ON m.seq = t.rowid"

SOURCES: dict[tuple[type[Newest | Arrived], bool], str] = {
    (Newest, False): "messages m INDEXED BY messages_time",
    (Newest, True): "messages m INDEXED BY messages_chat_time",
    (Arrived, False): "messages m NOT INDEXED",
    (Arrived, True): "messages m INDEXED BY messages_chat_seq",
}

POSITION = "SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'messages'"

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

MAY_SEND = f"""
SELECT c.chat_id, c.client FROM chat_clients c JOIN clients d ON d.name = c.client
WHERE d.send AND (c.answers OR d.interject) AND c.chat_id IN ({GRANTED})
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
WITH unserved AS (
    SELECT o.id, o.predecessor_id FROM outbox o
    WHERE o.state = '{State.QUEUED.value}' AND o.client != '{OPERATOR}'
        AND (o.chat_id, o.client) NOT IN ({MAY_SEND})
)
SELECT id, predecessor_id IN (SELECT id FROM unserved) AS follows
FROM unserved
ORDER BY id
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
    c.chat_id IN (SELECT chat_id FROM sendable)
        AND (c.chat_id, :client) IN ({MAY_SEND}) AS can_reply,
    a.chat_id IS NULL AS restricted,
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
class Schema:
    tables: str
    waiting: str
    upgrades: Mapping[int, str] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class FileCounts:
    kept: int
    bytes: int
    failed: Mapping[Missing, int]


@dataclass(frozen=True, slots=True)
class Restored:
    new: tuple[str, ...] = ()
    refused: tuple[str, ...] = ()


class UnknownVersion(Exception):
    def __init__(self, path: Path, version: int) -> None:
        super().__init__(
            f"the store {path} has version {version}, and this adapter reads"
            f" version {VERSION}"
        )


class Store:
    def __init__(self, path: Path, schema: Schema) -> None:
        self.schema = schema
        self._writing = False
        self.db = sqlite3.connect(path, autocommit=True)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("PRAGMA foreign_keys = ON")
        if self._version() != VERSION:
            with self.transaction() as db:
                found = self._version()
                if found == 0:
                    db.executescript(SCHEMA + LOOKUP + schema.tables)
                elif found not in UPGRADES:
                    raise UnknownVersion(path, found)
                else:
                    for version in range(found, VERSION):
                        db.executescript(schema.upgrades.get(version, ""))
                        db.executescript(UPGRADES[version])
                db.execute(f"PRAGMA user_version = {VERSION}")

    def close(self) -> None:
        self.db.close()

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        if self._writing:
            yield self.db
            return
        self.db.execute("BEGIN IMMEDIATE")
        self._writing = True
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")
        finally:
            self._writing = False

    @contextmanager
    def snapshot(self) -> Generator[None]:
        self.db.execute("BEGIN")
        try:
            yield
        finally:
            self.db.execute("ROLLBACK")

    def generation(self) -> str:
        return self.db.execute("SELECT generation FROM store").fetchone()[0]

    def latest(self, client: str) -> tuple[int, int | None]:
        row = self.db.execute(LATEST, {"client": client}).fetchone()
        return (0, None) if row is None else (row["seq"], row["time_ms"])

    def record(
        self,
        parsed: Parsed | ParseFailure,
        files: Mapping[str, Sequence[File]] = MappingProxyType({}),
        write: Write = lambda db: None,
    ) -> Stored | AccountMismatch | ParseFailure:
        read = parsed if isinstance(parsed, Parsed) else Parsed()
        with self.transaction() as db:
            if not _admit_account(db, read.messages):
                return AccountMismatch()
            new = _insert(db, read, files)
            write(db)
        return Stored(new, read.skipped) if isinstance(parsed, Parsed) else parsed

    def messages(self, chat_id: str) -> list[StoredMessage]:
        rows = self.db.execute(
            f"{MESSAGES} WHERE m.chat_id = ?"
            " ORDER BY length(m.message_id), m.message_id",
            (chat_id,),
        )
        return [_stored(row) for row in rows]

    def find(self, scope: Scope, query: Query) -> Page:
        match query.order:
            case Arrived(after=after):
                messages, more = self._read(
                    scope, query, "m.seq", ["m.seq > :after"], {"after": after}
                )
                return Page(messages, more, messages[-1].seq if messages else after)
            case Newest(before=before):
                position = self.position(scope) if before is None else before.position
                where, given = ["m.seq <= :position"], {"position": position}
                if before is not None:
                    where.append("(m.time_ms, m.seq) < (:before_ms, :before_seq)")
                    given |= {"before_ms": before.time_ms, "before_seq": before.seq}
                messages, more = self._read(
                    scope, query, "m.time_ms DESC, m.seq DESC", where, given
                )
                log.info(
                    "lookup by %s: %s, %d message(s)",
                    _reader(scope),
                    "every chat" if query.chat is None else f"chat {query.chat}",
                    len(messages),
                )
                return Page(messages, more, position)

    def _read(
        self,
        scope: Scope,
        query: Query,
        order: str,
        where: list[str],
        given: dict[str, int],
    ) -> tuple[tuple[StoredMessage, ...], bool]:
        source, filters, values = _matching(scope, query)
        rows = self.db.execute(
            f"{FOUND.format(source=source)} WHERE {' AND '.join(where + filters)}"
            f" ORDER BY {order} LIMIT :limit",
            given | values | {"limit": query.limit + 1},
        ).fetchall()
        return (
            tuple(_stored(row) for row in rows[: query.limit]),
            len(rows) > query.limit,
        )

    def position(self, scope: Scope) -> int:
        match scope:
            case Operator():
                return self.db.execute(POSITION).fetchone()[0]
            case Client(name=name):
                with self.snapshot():
                    changed = self.db.execute(
                        "SELECT coalesce(max(seq), 0) FROM outbox WHERE client = ?",
                        (name,),
                    ).fetchone()[0]
                    return max(self.latest(name)[0], changed)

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

    def served_file(self, client: str, file_id: int) -> Kept | None:
        row = self.db.execute(
            "SELECT f.sha256, f.mime, f.size, f.name"
            " FROM files f JOIN messages m USING (seq)"
            f" WHERE f.id = :id AND f.sha256 IS NOT NULL AND {SERVED_TO}",
            {"client": client, "id": file_id},
        ).fetchone()
        return None if row is None else Kept(*row)

    def evict(self, max_total: int) -> list[str]:
        evicted = []
        with self.transaction() as db:
            while _kept_bytes(db) > max_total:
                oldest = db.execute(
                    "SELECT sha256 FROM files WHERE sha256 IS NOT NULL"
                    " GROUP BY sha256 ORDER BY max(id) LIMIT 1"
                ).fetchone()["sha256"]
                db.execute(
                    "UPDATE files SET sha256 = NULL, reason = ? WHERE sha256 = ?",
                    (Missing.EVICTED.value, oldest),
                )
                evicted.append(oldest)
        return evicted

    def file_counts(self, client: str) -> FileCounts:
        with self.snapshot():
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
            ).fetchall()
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

    def sender_keys(self, start: str, chat_id: str | None = None) -> list[str]:
        rows = self.db.execute(
            "SELECT DISTINCT sender_key FROM messages"
            " WHERE substr(sender_key, 1, length(:start)) = :start"
            " AND (:chat IS NULL OR chat_id = :chat) ORDER BY sender_key",
            {"start": start, "chat": chat_id},
        )
        return [row["sender_key"] for row in rows]

    def allowed(self, chat_id: str) -> bool:
        found = self.db.execute(f"{GRANTED} WHERE chat_id = ?", (chat_id,))
        return found.fetchone() is not None

    def serves(self, client: str, chat_id: str) -> bool:
        found = self.db.execute(SERVES, {"client": client, "chat": chat_id})
        return found.fetchone() is not None

    def may_send(self, client: str, chat_id: str) -> bool:
        found = self.db.execute(
            f"SELECT 1 WHERE (:chat, :client) IN ({MAY_SEND})",
            {"client": client, "chat": chat_id},
        )
        return found.fetchone() is not None

    def has_client(self, chat_id: str) -> bool:
        found = self.db.execute(
            "SELECT 1 FROM chat_clients WHERE chat_id = ? LIMIT 1", (chat_id,)
        )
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
            for table in ("allowlist", "allowed_senders", "chat_clients"):
                db.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
            fail_unserved(db)

    def deny_senders(self, chat_id: str, sender_keys: Iterable[str]) -> None:
        with self.transaction() as db:
            db.executemany(
                "DELETE FROM allowed_senders WHERE chat_id = ? AND sender_key = ?",
                [(chat_id, sender_key) for sender_key in sender_keys],
            )
            fail_unserved(db)

    def declared(self) -> dict[str, bool]:
        rows = self.db.execute("SELECT name, send FROM clients")
        return {row["name"]: bool(row["send"]) for row in rows}

    def declare(
        self,
        clients: Iterable[str],
        readers: Iterable[str] = (),
        interjecting: Collection[str] = (),
    ) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM clients")
            db.executemany(
                "INSERT INTO clients (name, send, interject) VALUES (?, ?, ?)",
                [(name, 1, name in interjecting) for name in clients]
                + [(name, 0, 0) for name in readers],
            )
            fail_unserved(db)

    def assigned(self) -> dict[str, ChatClients]:
        answering: dict[str, str] = {}
        reading: dict[str, set[str]] = {}
        for row in self.db.execute("SELECT chat_id, client, answers FROM chat_clients"):
            only_reads = reading.setdefault(row["chat_id"], set())
            if row["answers"]:
                answering[row["chat_id"]] = row["client"]
            else:
                only_reads.add(row["client"])
        return {
            chat_id: ChatClients(answering.get(chat_id), frozenset(readers))
            for chat_id, readers in reading.items()
        }

    def assign(self, chat_id: str, client: str) -> str | None:
        with self.transaction() as db:
            former = db.execute(
                "UPDATE chat_clients SET answers = 0"
                " WHERE chat_id = ? AND answers AND client != ? RETURNING client",
                (chat_id, client),
            ).fetchone()
            _read_from_now(db, chat_id, client)
            db.execute(
                "UPDATE chat_clients SET answers = 1 WHERE chat_id = ? AND client = ?",
                (chat_id, client),
            )
            fail_unserved(db)
            return None if former is None else former["client"]

    def add_reader(self, chat_id: str, client: str) -> bool:
        with self.transaction() as db:
            answered = db.execute(
                "UPDATE chat_clients SET answers = 0"
                " WHERE chat_id = ? AND client = ? AND answers",
                (chat_id, client),
            ).rowcount
            _read_from_now(db, chat_id, client)
            fail_unserved(db)
            return answered == 1

    def unassign(self, chat_id: str, client: str) -> bool:
        with self.transaction() as db:
            taken = db.execute(
                "DELETE FROM chat_clients WHERE chat_id = ? AND client = ?",
                (chat_id, client),
            ).rowcount
            fail_unserved(db)
            return taken == 1

    def ruled(self) -> list[RuledChat]:
        with self.snapshot():
            return self._ruled()

    def _ruled(self) -> list[RuledChat]:
        chats = {chat.chat_id: chat for chat in self.chats()}
        everyone = {row[0] for row in self.db.execute("SELECT chat_id FROM allowlist")}
        senders: dict[str, set[str]] = {}
        for row in self.db.execute("SELECT chat_id, sender_key FROM allowed_senders"):
            senders.setdefault(row["chat_id"], set()).add(row["sender_key"])
        assigned = self.assigned()
        named = {chat.chat_id for chat in chats.values() if chat.alias is not None}
        found = []
        for chat_id in everyone | senders.keys() | assigned.keys() | named:
            chat = chats.get(chat_id)
            rules = Rules(
                None if chat is None else chat.alias,
                "everyone"
                if chat_id in everyone
                else frozenset(senders.get(chat_id, ())),
                assigned.get(chat_id, ChatClients()),
            )
            known = None if chat is None else Known(chat.name, chat.is_group)
            found.append(RuledChat(chat_id, known, rules))
        return found

    def restore(self, chats: Iterable[RuledChat]) -> Restored:
        with self.transaction() as db:
            held = {chat.chat_id: chat.rules for chat in self._ruled()}
            aliases = {rules.alias for rules in held.values()} - {None}
            new = [chat for chat in chats if held.get(chat.chat_id) != chat.rules]
            refused = tuple(
                chat.chat_id
                for chat in new
                if chat.chat_id in held or chat.rules.alias in aliases
            )
            if refused:
                return Restored(refused=refused)
            for chat in new:
                _restore(db, chat)
        return Restored(tuple(chat.chat_id for chat in new))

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


def _matching(
    scope: Scope, query: Query
) -> tuple[str, list[str], dict[str, int | str]]:
    source = SOURCES[type(query.order), query.chat is not None]
    where: list[str] = []
    given: dict[str, int | str] = {}
    match scope:
        case Client(name=name):
            where.append(SERVED_TO)
            given["client"] = name
        case Operator():
            pass
    filters = {
        "chat": ("m.chat_id = :chat", query.chat),
        "sender": ("m.sender_key = :sender", query.sender),
        "since": ("m.time_ms >= :since", query.since_ms),
        "until": ("m.time_ms < :until", query.until_ms),
    }
    for name, (clause, value) in filters.items():
        if value is not None:
            where.append(clause)
            given[name] = value
    if query.text is None:
        return source, where, given
    if len(query.text) < TRIGRAM:
        where.append("m.text LIKE :text ESCAPE '\\'")
        given["text"] = "%" + LIKE_ESCAPE.sub(r"\\\g<0>", query.text) + "%"
        return source, where, given
    where.append("t.messages_text MATCH :text")
    given["text"] = '"' + query.text.replace('"', '""') + '"'
    return BY_TEXT, where, given


def _reader(scope: Scope) -> str:
    match scope:
        case Client(name=name):
            return f"client {name}"
        case Operator():
            return "cli"


def _read_from_now(db: sqlite3.Connection, chat_id: str, client: str) -> None:
    db.execute(
        "INSERT OR IGNORE INTO chat_clients (chat_id, client, since_seq)"
        " SELECT ?, ?, coalesce(max(seq), 0) FROM messages",
        (chat_id, client),
    )


def _restore(db: sqlite3.Connection, chat: RuledChat) -> None:
    if chat.known is not None:
        db.execute(
            "INSERT OR IGNORE INTO chats (chat_id, name, is_group) VALUES (?, ?, ?)",
            (chat.chat_id, chat.known.name, chat.known.is_group),
        )
        db.execute(
            "UPDATE chats SET alias = ? WHERE chat_id = ?",
            (chat.rules.alias, chat.chat_id),
        )
    now = db.execute("SELECT coalesce(max(seq), 0) FROM messages").fetchone()[0]
    if chat.rules.senders == "everyone":
        db.execute("INSERT INTO allowlist VALUES (?, ?)", (chat.chat_id, now))
    else:
        db.executemany(
            "INSERT INTO allowed_senders VALUES (?, ?, ?)",
            [(chat.chat_id, sender_key, now) for sender_key in chat.rules.senders],
        )
    clients = chat.rules.clients
    db.executemany(
        "INSERT INTO chat_clients (client, chat_id, since_seq, answers)"
        " VALUES (?, ?, ?, ?)",
        [
            (client, chat.chat_id, now, client == clients.answers)
            for client in clients.names()
        ],
    )


def fail_unserved(db: sqlite3.Connection) -> None:
    for row in db.execute(UNSERVED_QUEUED).fetchall():
        reason = PREDECESSOR_NOT_EXECUTED if row["follows"] else CHAT_NOT_ALLOWED
        db.execute(
            "UPDATE outbox SET state = ?, reason = ?, seq = ? WHERE id = ?",
            (State.FAILED.value, reason, next_seq(db), row["id"]),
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
        tuple(_file(*entry) for entry in json.loads(row["files"])),
        row["alias"],
    )


def _file(
    file_id: int,
    name: str | None,
    sha256: str | None,
    reason: str,
    mime: str,
    size: int,
) -> StoredFile:
    if sha256 is None:
        return StoredFile(file_id, NotKept(Missing(reason), mime, size, name))
    return StoredFile(file_id, Kept(sha256, mime, size, name))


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
    db: sqlite3.Connection, parsed: Parsed, files: Mapping[str, Sequence[File]]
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
        for row in inserted:
            stored = tuple(
                _insert_file(db, row["seq"], file)
                for file in files.get(message.message_id, ())
            )
            new.append(StoredMessage(row["seq"], message, stored, alias))
    return tuple(new)


def _insert_file(db: sqlite3.Connection, seq: int, file: File) -> StoredFile:
    sha256, reason = (
        (file.sha256, None) if isinstance(file, Kept) else (None, file.reason.value)
    )
    file_id = db.execute(
        "INSERT INTO files (seq, name, sha256, reason, mime, size)"
        " VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
        (seq, file.name, sha256, reason, file.mime, file.size),
    ).fetchone()["id"]
    return StoredFile(file_id, file)
