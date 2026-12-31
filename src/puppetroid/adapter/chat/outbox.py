import asyncio
import logging
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from puppetroid.adapter import Refused
from puppetroid.adapter.chat.channel import (
    Ends,
    Executed,
    Failed,
    FileChannel,
    Retry,
    SendResult,
    Sends,
    Unclaimed,
    Unknown,
    Waits,
)
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import (
    EXPIRED,
    OPERATOR,
    PREDECESSOR_NOT_EXECUTED,
    TRANSITIONS,
    Item,
    NotServed,
    OtherStore,
    ReusedKey,
    State,
)
from puppetroid.adapter.chat.payload import File, Payload, Text
from puppetroid.adapter.chat.store import (
    MAY_SEND,
    Store,
    fail_unserved,
    next_seq,
)

log = logging.getLogger(__name__)

MAX_SENDS_PER_WINDOW = 60_000
WINDOW_MS = 60_000
LIFETIME_S = 600

PAST_ITS_LIFETIME = f"o.state = '{State.QUEUED.value}' AND o.expires_at_ms <= :now"

NO_SHARE_TARGET = "no_share_target"
NOT_CONNECTED = "not_connected"
REFUSED = "refused"
ERROR = "error"
KIND = "iif(o.text IS NULL, 'file', 'text')"
PAYLOAD = "o.text, o.file_name, o.file_sha256, o.file_body"

ITEM = f"""
SELECT o.id, o.client, o.chat_id, {PAYLOAD}, o.client_key, o.seq, o.state,
    o.predecessor_id,
    CASE WHEN o.state = '{State.QUEUED.value}'
            AND (o.chat_id, {KIND}) NOT IN (SELECT chat_id, payload FROM sendable)
        THEN iif(o.text IS NULL, '{NO_SHARE_TARGET}', :waiting)
        ELSE o.reason END AS reason
FROM outbox o
"""

LEAVING = f"""
SELECT o.id, o.chat_id, {PAYLOAD}
FROM outbox o
WHERE o.state = :queued
    AND {KIND} = :kind
    AND (:id IS NULL OR o.id = :id)
    AND (o.chat_id, {KIND}) IN (SELECT chat_id, payload FROM sendable)
    AND (
        o.client = '{OPERATOR}'
        OR (o.chat_id, o.client) IN ({MAY_SEND})
    )
    AND NOT EXISTS (
        SELECT 1 FROM outbox earlier
        WHERE earlier.chat_id = o.chat_id
            AND earlier.id < o.id
            AND earlier.state IN (:queued, :sending)
    )
    AND NOT EXISTS (SELECT 1 FROM account WHERE mismatch)
    AND (
        :limit IS NULL
        OR (SELECT count(*) FROM outbox WHERE sending_at_ms > :window_start)
            < :limit - (
                SELECT count(*) FROM outbox ahead
                WHERE ahead.id = :file_ahead
                    AND ahead.id < o.id
                    AND ahead.state = :queued
            )
    )
ORDER BY o.id
"""

REST = f"""
WITH RECURSIVE rest (id) AS (
    SELECT id FROM outbox WHERE predecessor_id = :id
    UNION ALL
    SELECT o.id FROM outbox o JOIN rest ON o.predecessor_id = rest.id
)
SELECT o.id FROM outbox o JOIN rest USING (id)
WHERE o.state = '{State.QUEUED.value}'
ORDER BY o.id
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
    payload: Payload,
    client_key: str,
    now_ms: int,
    lifetime_ms: int,
) -> Item | ReusedKey | NotServed | OtherStore:
    queued = enqueue_pieces(
        store, client, chat, [payload], client_key, now_ms, lifetime_ms
    )
    return queued[0] if isinstance(queued, tuple) else queued


def enqueue_pieces(
    store: Store,
    client: str,
    chat: str,
    payloads: Sequence[Payload],
    client_key: str,
    now_ms: int,
    lifetime_ms: int,
    generation: str | None = None,
) -> tuple[Item, ...] | ReusedKey | NotServed | OtherStore:
    keyed = {
        "client": client,
        "client_key": client_key,
        "waiting": store.schema.waiting,
    }
    found = (
        f"{ITEM} WHERE o.client = :client AND o.client_key = :client_key ORDER BY o.id"
    )
    with store.transaction() as db:
        if generation is not None and generation != store.generation():
            return OtherStore()
        chat_id = store.resolve(chat)
        _expire(db, now_ms)
        rows = db.execute(found, keyed).fetchall()
        if rows and [(row["chat_id"], _payload(row)) for row in rows] == [
            (chat_id, payload) for payload in payloads
        ]:
            return tuple(_item(row) for row in rows)
        if client != OPERATOR and not store.may_send(client, chat_id):
            return NotServed()
        if rows:
            return ReusedKey()
        predecessor_id = None
        for payload in payloads:
            predecessor_id = db.execute(
                "INSERT INTO outbox"
                " (client, client_key, chat_id, text, file_name, file_sha256,"
                " file_body, state, expires_at_ms, seq, predecessor_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    client,
                    client_key,
                    chat_id,
                    *_columns(payload),
                    State.QUEUED.value,
                    now_ms + lifetime_ms if predecessor_id is None else None,
                    next_seq(db),
                    predecessor_id,
                ),
            ).lastrowid
        return tuple(_item(row) for row in db.execute(found, keyed).fetchall())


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


def recover(store: Store, bodies: Files) -> None:
    with store.transaction() as db:
        interrupted = db.execute(
            "SELECT id FROM outbox WHERE state = ?", (State.SENDING.value,)
        ).fetchall()
        for row in interrupted:
            _move(db, row["id"], State.SENDING, State.UNKNOWN)
    waiting = store.db.execute(
        "SELECT file_body FROM outbox WHERE state = ? AND file_body IS NOT NULL",
        (State.QUEUED.value,),
    )
    bodies.keep_only({row["file_body"] for row in waiting})


def remove_ended(store: Store, bodies: Files) -> None:
    for body in bodies.names():
        row = store.db.execute(
            "SELECT state FROM outbox WHERE file_body = ?", (body,)
        ).fetchone()
        if row is not None and not TRANSITIONS[State(row["state"])]:
            bodies.remove((body,))


@dataclass(slots=True)
class Turn:
    file: int | None = None
    ready_at: dict[int, float] = field(default_factory=dict)


class Sender:
    def __init__(
        self,
        store: Store,
        channel: Sends,
        sends_per_minute: int | None = None,
        lifetime_ms: int = LIFETIME_S * 1000,
        turn: Turn | None = None,
        changed: Callable[[Item], None] = lambda item: None,
    ) -> None:
        self._store = store
        self._channel = channel
        self._sends_per_minute = sends_per_minute
        self._lifetime_ms = lifetime_ms
        self._turn = turn or Turn()
        self._changed = changed

    async def send_next(self, clock: Callable[[], int]) -> Item | None:
        with self._store.transaction() as db:
            now_ms = clock()
            row = _claim(
                db,
                "text",
                now_ms,
                self._sends_per_minute,
                file_ahead=self._turn.file,
            )
        if row is None:
            return None
        sending = asyncio.create_task(self._send(row, now_ms))
        try:
            return await asyncio.shield(sending)
        except asyncio.CancelledError:
            await asyncio.wait([sending])
            sending.result()
            raise

    async def _send(self, row: sqlite3.Row, now_ms: int) -> Item:
        result = await self._channel.send(
            self._store, row["chat_id"], row["text"], f"outbox:{row['id']}"
        )
        with self._store.transaction() as db:
            if _settle(db, row["id"], result) is State.EXECUTED:
                db.execute(
                    "UPDATE outbox SET expires_at_ms = ? WHERE predecessor_id = ?",
                    (now_ms + self._lifetime_ms, row["id"]),
                )
            fail_unserved(db)
        sent = _found(self._store, row["id"], now_ms)
        self._changed(sent)
        return sent


@dataclass(slots=True)
class _FileClaim:
    store: Store
    item_id: int
    clock: Callable[[], int]
    sends_per_minute: int | None
    made: bool = False

    def __call__(self) -> bool:
        with self.store.transaction() as db:
            claimed = _claim(
                db, "file", self.clock(), self.sends_per_minute, self.item_id
            )
        self.made = self.made or claimed is not None
        return claimed is not None


class FileSender:
    def __init__(
        self,
        store: Store,
        channel: FileChannel,
        bodies: Files,
        changed: Callable[[Item], None],
        retry_s: float,
        turn: Turn,
        sends_per_minute: int | None = None,
    ) -> None:
        self._store = store
        self._channel = channel
        self._bodies = bodies
        self._changed = changed
        self._retry_s = retry_s
        self._turn = turn
        self._sends_per_minute = sends_per_minute

    async def send_next(self, clock: Callable[[], int]) -> Item | None:
        now_ms = clock()
        expire(self._store, now_ms)
        row = self._next(now_ms)
        if row is None:
            return None
        claim = _FileClaim(self._store, row["id"], clock, self._sends_per_minute)
        carrying = asyncio.create_task(self._carry(row, claim))
        try:
            await asyncio.wait([carrying])
        except asyncio.CancelledError:
            if not claim.made:
                carrying.cancel()
            await asyncio.wait([carrying])
            raise
        finally:
            self._turn.file = None
            self._turn.ready_at[row["id"]] = time.monotonic() + self._retry_s
            if carrying.done() and not carrying.cancelled():
                self._end(row["id"], claim, _outcome(carrying, claim.made))
        return _found(self._store, row["id"], clock())

    def _next(self, now_ms: int) -> sqlite3.Row | None:
        waiting = {row["id"] for row in _leaving(self._store.db, "file", now_ms, None)}
        now = time.monotonic()
        ready_at = {id: self._turn.ready_at.get(id, now) for id in waiting}
        self._turn.ready_at = ready_at
        self._turn.file = min(
            (id for id, at in ready_at.items() if at <= now),
            key=lambda id: (ready_at[id], id),
            default=None,
        )
        if self._turn.file is None:
            return None
        return _leaving(
            self._store.db, "file", now_ms, self._sends_per_minute, self._turn.file
        ).fetchone()

    async def _carry(
        self, row: sqlite3.Row, claim: _FileClaim
    ) -> SendResult | Unclaimed | None:
        with self._bodies.open(row["file_body"]) as body:
            return await self._channel.send_file(
                self._store,
                row["chat_id"],
                row["file_name"],
                body,
                f"outbox:{row['id']}",
                claim,
            )

    def _end(
        self, item_id: int, claim: _FileClaim, result: SendResult | Unclaimed | None
    ) -> None:
        with self._store.transaction() as db:
            if claim.made:
                _settle(db, item_id, _claimed(result))
                fail_unserved(db)
            elif isinstance(result, Waits):
                _put_off(db, item_id, result.reason)
            elif isinstance(result, Ends) and _is_queued(db, item_id):
                _move(db, item_id, State.QUEUED, State.FAILED, reason=result.reason)
        self._changed(_found(self._store, item_id, claim.clock()))


def _found(store: Store, item_id: int, now_ms: int) -> Item:
    found = held(store, item_id, now_ms)
    assert found is not None
    return found[1]


def _outcome(
    carrying: asyncio.Task[SendResult | Unclaimed | None], claimed: bool
) -> SendResult | Unclaimed | None:
    error = carrying.exception()
    if error is None:
        return carrying.result()
    if not isinstance(error, Exception) or isinstance(error, sqlite3.Error):
        raise error
    log.warning("a file did not reach its chat: %s", type(error).__name__)
    return Unknown() if claimed else Waits(_why(error))


def _claimed(result: SendResult | Unclaimed | None) -> SendResult:
    match result:
        case None | Waits() | Ends():
            return Unknown()
    return result


def _why(error: Exception) -> str:
    match error:
        case Refused(reason=reason):
            return reason or REFUSED
        case OSError():
            return NOT_CONNECTED
    return ERROR


def _leaving(
    db: sqlite3.Connection,
    kind: str,
    now_ms: int,
    sends_per_minute: int | None,
    item_id: int | None = None,
    file_ahead: int | None = None,
) -> sqlite3.Cursor:
    return db.execute(
        LEAVING,
        {
            "kind": kind,
            "id": item_id,
            "queued": State.QUEUED.value,
            "sending": State.SENDING.value,
            "window_start": now_ms - WINDOW_MS,
            "limit": sends_per_minute,
            "file_ahead": file_ahead,
        },
    )


def _claim(
    db: sqlite3.Connection,
    kind: str,
    now_ms: int,
    sends_per_minute: int | None,
    item_id: int | None = None,
    file_ahead: int | None = None,
) -> sqlite3.Row | None:
    _expire(db, now_ms)
    row = _leaving(db, kind, now_ms, sends_per_minute, item_id, file_ahead).fetchone()
    if row is not None:
        _move(db, row["id"], State.QUEUED, State.SENDING, sending_at_ms=now_ms)
    return row


def _settle(db: sqlite3.Connection, item_id: int, result: SendResult) -> State:
    state, reason = _settled(result)
    _move(db, item_id, State.SENDING, state, reason=reason)
    return state


def _is_queued(db: sqlite3.Connection, item_id: int) -> bool:
    row = db.execute("SELECT state FROM outbox WHERE id = ?", (item_id,)).fetchone()
    return row["state"] == State.QUEUED.value


def _put_off(db: sqlite3.Connection, item_id: int, reason: str) -> None:
    db.execute(
        "UPDATE outbox SET reason = ?, seq = ?"
        " WHERE id = ? AND state = ? AND reason IS NOT ?",
        (reason, next_seq(db), item_id, State.QUEUED.value, reason),
    )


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
    _change(db, item_id, source, target, reason, sending_at_ms)
    if target in (State.FAILED, State.UNKNOWN):
        for row in db.execute(REST, {"id": item_id}).fetchall():
            _change(db, row["id"], State.QUEUED, State.FAILED, PREDECESSOR_NOT_EXECUTED)


def _change(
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


def _payload(row: sqlite3.Row) -> Payload:
    if row["text"] is None:
        return File(row["file_name"], row["file_sha256"], row["file_body"])
    return Text(row["text"])


def _columns(
    payload: Payload,
) -> tuple[str | None, str | None, str | None, str | None]:
    match payload:
        case Text(text=text):
            return text, None, None, None
        case File(name=name, sha256=sha256, body=body):
            return None, name, sha256, body


def _item(row: sqlite3.Row) -> Item:
    return Item(
        id=row["id"],
        chat_id=row["chat_id"],
        payload=_payload(row),
        client_key=row["client_key"],
        state=State(row["state"]),
        reason=row["reason"],
        seq=row["seq"],
        predecessor_id=row["predecessor_id"],
    )
