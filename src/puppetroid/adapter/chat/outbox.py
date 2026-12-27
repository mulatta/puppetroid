import sqlite3
import time
from collections.abc import Callable

from puppetroid.adapter.chat.channel import (
    Executed,
    Failed,
    Retry,
    SendResult,
    Sends,
    Unknown,
)
from puppetroid.adapter.chat.model import (
    EXPIRED,
    OPERATOR,
    TRANSITIONS,
    Item,
    NotServed,
    ReusedKey,
    State,
)
from puppetroid.adapter.chat.store import (
    ANSWERING,
    Store,
    fail_unserved,
    next_seq,
)

MAX_SENDS_PER_WINDOW = 60_000
WINDOW_MS = 60_000
LIFETIME_S = 600

PAST_ITS_LIFETIME = f"o.state = '{State.QUEUED.value}' AND o.expires_at_ms <= :now"

ITEM = f"""
SELECT o.id, o.client, o.chat_id, o.text, o.client_key, o.seq, o.state,
    CASE WHEN o.state = '{State.QUEUED.value}'
            AND o.chat_id NOT IN (SELECT chat_id FROM sendable)
        THEN :waiting ELSE o.reason END AS reason
FROM outbox o
"""

NEXT = f"""
SELECT o.id, o.chat_id, o.text
FROM outbox o
WHERE o.state = :queued
    AND o.chat_id IN (SELECT chat_id FROM sendable)
    AND (
        o.client = '{OPERATOR}'
        OR (o.chat_id, o.client) IN ({ANSWERING})
    )
    AND NOT EXISTS (
        SELECT 1 FROM outbox earlier
        WHERE earlier.chat_id = o.chat_id
            AND earlier.client = o.client
            AND earlier.id < o.id
            AND earlier.state IN (:queued, :sending)
    )
    AND NOT EXISTS (SELECT 1 FROM account WHERE mismatch)
    AND (
        :limit IS NULL
        OR (SELECT count(*) FROM outbox WHERE sending_at_ms > :window_start) < :limit
    )
ORDER BY o.id
LIMIT 1
"""

COUNTS = """
SELECT state, count(*) AS count, min(expires_at_ms) AS first_expiry_ms
FROM outbox
WHERE client = :client
GROUP BY state
"""


def clock_ms() -> int:
    return time.time_ns() // 1_000_000


class IllegalTransition(Exception):
    def __init__(self, source: State, target: State) -> None:
        super().__init__(f"{source.value} to {target.value}")


def enqueue(
    store: Store,
    client: str,
    chat: str,
    text: str,
    client_key: str,
    now_ms: int,
    lifetime_ms: int,
) -> Item | ReusedKey | NotServed:
    keyed = {
        "client": client,
        "client_key": client_key,
        "waiting": store.schema.waiting,
    }
    found = f"{ITEM} WHERE o.client = :client AND o.client_key = :client_key"
    with store.transaction() as db:
        chat_id = store.resolve(chat)
        if client != OPERATOR and not store.answers(client, chat_id):
            return NotServed()
        _expire(db, now_ms)
        row = db.execute(found, keyed).fetchone()
        if row is None:
            db.execute(
                "INSERT INTO outbox"
                " (client, client_key, chat_id, text, state, expires_at_ms, seq)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    client,
                    client_key,
                    chat_id,
                    text,
                    State.QUEUED.value,
                    now_ms + lifetime_ms,
                    next_seq(db),
                ),
            )
            row = db.execute(found, keyed).fetchone()
        elif (row["chat_id"], row["text"]) != (chat_id, text):
            return ReusedKey()
        return _item(row)


def item(store: Store, client: str, item_id: int, now_ms: int) -> Item | None:
    expire(store, now_ms)
    row = store.db.execute(
        f"{ITEM} WHERE o.id = :id AND o.client = :client",
        {"id": item_id, "client": client, "waiting": store.schema.waiting},
    ).fetchone()
    return None if row is None else _item(row)


def held(store: Store, item_id: int, now_ms: int) -> tuple[str, Item] | None:
    expire(store, now_ms)
    row = store.db.execute(
        f"{ITEM} WHERE o.id = :id",
        {"id": item_id, "waiting": store.schema.waiting},
    ).fetchone()
    return None if row is None else (row["client"], _item(row))


def changed_after(store: Store, client: str, seq: int, limit: int) -> list[Item]:
    rows = store.db.execute(
        f"{ITEM} WHERE o.client = :client AND o.seq > :seq ORDER BY o.seq LIMIT :limit",
        {
            "client": client,
            "seq": seq,
            "limit": limit,
            "waiting": store.schema.waiting,
        },
    )
    return [_item(row) for row in rows]


def expire(store: Store, now_ms: int) -> None:
    past = store.db.execute(
        f"SELECT 1 FROM outbox o WHERE {PAST_ITS_LIFETIME} LIMIT 1", {"now": now_ms}
    )
    if past.fetchone() is not None:
        with store.transaction() as db:
            _expire(db, now_ms)


def counts(
    store: Store, client: str, now_ms: int
) -> tuple[dict[State, int], int | None]:
    expire(store, now_ms)
    found = dict.fromkeys(State, 0)
    first_queued_expiry_ms = None
    for row in store.db.execute(COUNTS, {"client": client}):
        state = State(row["state"])
        found[state] = row["count"]
        if state is State.QUEUED:
            first_queued_expiry_ms = row["first_expiry_ms"]
    return found, first_queued_expiry_ms


class Sender:
    def __init__(
        self, store: Store, channel: Sends, sends_per_minute: int | None = None
    ) -> None:
        self._store = store
        self._channel = channel
        self._sends_per_minute = sends_per_minute
        with store.transaction() as db:
            interrupted = db.execute(
                "SELECT id FROM outbox WHERE state = ?", (State.SENDING.value,)
            ).fetchall()
            for row in interrupted:
                _move(db, row["id"], State.SENDING, State.UNKNOWN)

    def send_next(self, clock: Callable[[], int]) -> Item | None:
        with self._store.transaction() as db:
            now_ms = clock()
            _expire(db, now_ms)
            row = db.execute(
                NEXT,
                {
                    "queued": State.QUEUED.value,
                    "sending": State.SENDING.value,
                    "window_start": now_ms - WINDOW_MS,
                    "limit": self._sends_per_minute,
                },
            ).fetchone()
            if row is None:
                return None
            _move(db, row["id"], State.QUEUED, State.SENDING, sending_at_ms=now_ms)
        result = self._channel.send(
            self._store, row["chat_id"], row["text"], f"outbox:{row['id']}"
        )
        state, reason = _settled(result)
        with self._store.transaction() as db:
            _move(db, row["id"], State.SENDING, state, reason=reason)
            fail_unserved(db)
        sent = held(self._store, row["id"], now_ms)
        assert sent is not None
        return sent[1]


def _settled(result: SendResult) -> tuple[State, str | None]:
    match result:
        case Executed():
            return State.EXECUTED, None
        case Failed(reason=reason):
            return State.FAILED, reason
        case Unknown():
            return State.UNKNOWN, None
        case Retry(reason=reason):
            return State.QUEUED, reason


def _expire(db: sqlite3.Connection, now_ms: int) -> None:
    expired = db.execute(
        f"SELECT o.id FROM outbox o WHERE {PAST_ITS_LIFETIME} ORDER BY o.id",
        {"now": now_ms},
    ).fetchall()
    for row in expired:
        _move(db, row["id"], State.QUEUED, State.FAILED, reason=EXPIRED)


def _move(
    db: sqlite3.Connection,
    item_id: int,
    source: State,
    target: State,
    reason: str | None = None,
    sending_at_ms: int | None = None,
) -> None:
    if target not in TRANSITIONS[source]:
        raise IllegalTransition(source, target)
    moved = db.execute(
        "UPDATE outbox SET state = :target, reason = :reason, seq = :seq,"
        " sending_at_ms ="
        " CASE WHEN :target = :queued THEN NULL"
        " ELSE coalesce(:sending_at_ms, sending_at_ms) END"
        " WHERE id = :id AND state = :source",
        {
            "target": target.value,
            "reason": reason,
            "queued": State.QUEUED.value,
            "sending_at_ms": sending_at_ms,
            "seq": next_seq(db),
            "id": item_id,
            "source": source.value,
        },
    ).rowcount
    if moved != 1:
        raise IllegalTransition(source, target)


def _item(row: sqlite3.Row) -> Item:
    return Item(
        id=row["id"],
        chat_id=row["chat_id"],
        text=row["text"],
        client_key=row["client_key"],
        state=State(row["state"]),
        reason=row["reason"],
        seq=row["seq"],
    )
