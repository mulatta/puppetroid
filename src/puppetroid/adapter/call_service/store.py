import logging
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Mapping
from concurrent.futures import Future
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, SimpleQueue
from typing import Any

NAME = "state.db"
VERSION = 4
RETRY_S = 1.0
BUSY_S = 5.0

log = logging.getLogger(__name__)

TABLES = """
CREATE TABLE service (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    run INTEGER NOT NULL
) STRICT;
INSERT INTO service (id, run) VALUES (1, 0);
CREATE TABLE numbers (
    number TEXT PRIMARY KEY,
    standing TEXT NOT NULL CHECK (standing IN ('listed', 'blocked'))
) STRICT;
CREATE TABLE dials (
    id TEXT PRIMARY KEY,
    client TEXT NOT NULL,
    client_key TEXT NOT NULL,
    number TEXT NOT NULL,
    country TEXT,
    state TEXT NOT NULL CHECK (state IN ('sent', 'placed', 'failed', 'unknown')),
    call TEXT,
    reason TEXT,
    at REAL NOT NULL,
    UNIQUE (client, client_key)
) STRICT;
CREATE TABLE holds (
    id INTEGER PRIMARY KEY,
    call TEXT NOT NULL,
    client TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('incoming', 'outgoing')),
    began TEXT NOT NULL CHECK (began IN ('answer', 'take', 'dial')),
    started REAL NOT NULL,
    ended REAL NOT NULL,
    why TEXT NOT NULL,
    samples_in INTEGER NOT NULL,
    samples_out INTEGER NOT NULL
) STRICT;
CREATE INDEX holds_started ON holds (started);
"""

RECORDINGS = """
CREATE TABLE recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call TEXT NOT NULL,
    client TEXT NOT NULL,
    sides TEXT NOT NULL CHECK (sides IN ('sent', 'both')),
    rate INTEGER NOT NULL,
    started REAL NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('open', 'closed', 'cut', 'failed')),
    ended REAL,
    frames INTEGER,
    gaps TEXT NOT NULL DEFAULT '[]',
    pcm TEXT,
    sha TEXT,
    size INTEGER,
    reason TEXT,
    noted REAL,
    told INTEGER
) STRICT;
"""

PREFIX = """
ALTER TABLE dials ADD COLUMN prefix TEXT;
UPDATE dials SET prefix = '0' WHERE country IS NOT NULL;
"""

HOME = """
ALTER TABLE service ADD COLUMN country TEXT;
ALTER TABLE service ADD COLUMN prefix TEXT;
"""

TO_1 = f"""
CREATE TABLE IF NOT EXISTS allowed (number TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS numbers (
    number TEXT PRIMARY KEY, standing TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dials (
    id TEXT PRIMARY KEY, client TEXT NOT NULL, client_key TEXT NOT NULL,
    number TEXT NOT NULL, state TEXT NOT NULL, call TEXT, reason TEXT,
    at REAL NOT NULL, UNIQUE (client, client_key)
);
ALTER TABLE numbers RENAME TO former_numbers;
ALTER TABLE dials RENAME TO former_dials;
{TABLES}
INSERT INTO numbers (number, standing) SELECT number, standing FROM former_numbers;
INSERT OR IGNORE INTO numbers (number, standing) SELECT number, 'listed' FROM allowed;
INSERT INTO dials (id, client, client_key, number, state, call, reason, at)
    SELECT id, client, client_key, number, state, call, reason, at FROM former_dials;
DROP TABLE allowed;
DROP TABLE former_numbers;
DROP TABLE former_dials;
"""

UPGRADES = {0: TO_1, 1: RECORDINGS, 2: PREFIX, 3: HOME}

type Tables = Mapping[str, tuple[str, ...]]
type Job[T] = Callable[[sqlite3.Connection], T]

BEFORE_VERSIONS: Tables = {
    "allowed": ("number",),
    "numbers": ("number", "standing"),
    "dials": ("id", "client", "client_key", "number", "state", "call", "reason", "at"),
}


class NotAStore(Exception):
    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} is no store of the call service")


class UnknownVersion(Exception):
    def __init__(self, path: Path, version: int) -> None:
        super().__init__(
            f"the store {path} has version {version}, and this service reads"
            f" version {VERSION}"
        )


@dataclass(eq=False)
class Kept:
    what: str
    job: Job[object]
    refused: bool = False


class Writer:
    def __init__(self, path: Path) -> None:
        self._db = _connected(path, check_same_thread=False)
        _set(self._db)
        self._given: SimpleQueue[Kept | tuple[Job[Any], Future[Any]] | None] = (
            SimpleQueue()
        )
        self._late: deque[Kept] = deque()
        self._closed = False
        self._giving = threading.Lock()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def do[T](self, job: Job[T]) -> T:
        done: Future[T] = Future()
        with self._giving:
            if self._closed:
                raise sqlite3.ProgrammingError("the store is closed")
            self._given.put((job, done))
        return done.result()

    def keep(self, what: str, job: Job[object]) -> None:
        with self._giving:
            if self._closed:
                log.error("the disk never took %s", what)
            else:
                self._given.put(Kept(what, job))

    def close(self) -> None:
        with self._giving:
            self._closed = True
            self._given.put(None)
        self._thread.join()
        self._db.close()

    def _work(self) -> None:
        while True:
            try:
                given = self._given.get(timeout=RETRY_S if self._late else None)
            except Empty:
                self._catch_up()
                continue
            match given:
                case Kept():
                    self._late.append(given)
                    self._catch_up()
                case (job, done):
                    try:
                        if (refusal := self._catch_up()) is not None:
                            raise refusal
                        done.set_result(self._run(job))
                    except Exception as e:  # noqa: BLE001
                        done.set_exception(e)
                case None:
                    self._catch_up()
                    for kept in self._late:
                        log.error("the disk never took %s", kept.what)
                    return

    def _run[T](self, job: Job[T]) -> T:
        with _transaction(self._db):
            return job(self._db)

    def _catch_up(self) -> sqlite3.Error | None:
        while self._late:
            kept = self._late[0]
            try:
                self._run(kept.job)
            except sqlite3.OperationalError as e:
                for late in self._late:
                    if not late.refused:
                        late.refused = True
                        log.error("the disk did not take %s yet: %s", late.what, e)
                return e
            except Exception:
                log.exception("%s was not written", kept.what)
            else:
                if kept.refused:
                    log.info("the disk took %s", kept.what)
            self._late.popleft()
        return None


class Store:
    def __init__(self, path: Path) -> None:
        self.db = _connected(path)
        try:
            _patiently(lambda: self._open(path))
            self._writer = Writer(path)
        except BaseException:
            self.db.close()
            raise

    def _open(self, path: Path) -> None:
        try:
            with _transaction(self.db, "DEFERRED"):
                version, tables = _version(self.db), _tables(self.db)
        except sqlite3.DatabaseError as e:
            if e.sqlite_errorcode == sqlite3.SQLITE_NOTADB:
                raise NotAStore(path) from None
            raise
        if (version or tables) and not _is_ours(version, tables):
            raise NotAStore(path)
        if version > VERSION:
            raise UnknownVersion(path, version)
        _set(self.db)
        if version < VERSION:
            self._upgrade(path)

    def _upgrade(self, path: Path) -> None:
        with self.transaction():
            version = _version(self.db)
            if version > VERSION:
                raise UnknownVersion(path, version)
            if version == VERSION:
                return
            is_new = not (version or _tables(self.db))
            if is_new:
                self.db.executescript(TABLES)
            for step in range(1 if is_new else version, VERSION):
                self.db.executescript(UPGRADES[step])
            self.db.execute(f"PRAGMA user_version = {VERSION}")
        if is_new:
            log.warning(
                "%s is a new store: no number is allowed or blocked, and no dial or"
                " recording is known",
                path,
            )

    def close(self) -> None:
        self._writer.close()
        self.db.close()

    def do[T](self, job: Job[T]) -> T:
        return self._writer.do(job)

    def keep(self, what: str, job: Job[object]) -> None:
        self._writer.keep(what, job)

    def transaction(self) -> AbstractContextManager[None]:
        return _transaction(self.db)

    def start(self, clock: Callable[[], float] = time.time) -> int:
        with self.transaction():
            self.db.execute("UPDATE dials SET state = 'unknown' WHERE state = 'sent'")
            self.db.execute("UPDATE service SET run = max(run + 1, ?)", (int(clock()),))
            (run,) = self.db.execute("SELECT run FROM service").fetchone()
        return run


def is_locked(error: sqlite3.Error) -> bool:
    return error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY


def _connected(path: Path, check_same_thread: bool = True) -> sqlite3.Connection:
    return sqlite3.connect(
        path, timeout=BUSY_S, autocommit=True, check_same_thread=check_same_thread
    )


def _patiently(work: Callable[[], None]) -> None:
    until = time.monotonic() + BUSY_S
    while True:
        try:
            return work()
        except sqlite3.OperationalError as e:
            if not is_locked(e) or time.monotonic() > until:
                raise
        time.sleep(0.01)


def _set(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = FULL")
    db.execute("PRAGMA foreign_keys = ON")


def _version(db: sqlite3.Connection) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def _tables(db: sqlite3.Connection) -> Tables:
    names = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT GLOB 'sqlite_*'"
    ).fetchall()
    columns = "SELECT name FROM pragma_table_info(?) ORDER BY cid"
    return {
        name: tuple(column for (column,) in db.execute(columns, (name,)))
        for (name,) in names
    }


def _is_ours(version: int, tables: Tables) -> bool:
    if version:
        needed = {"service", "numbers", "dials", "holds"}
        if version > 1:
            needed.add("recordings")
        return needed <= tables.keys()
    return all(BEFORE_VERSIONS.get(name) == found for name, found in tables.items())


@contextmanager
def _transaction(db: sqlite3.Connection, kind: str = "IMMEDIATE") -> Generator[None]:
    db.execute(f"BEGIN {kind}")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
