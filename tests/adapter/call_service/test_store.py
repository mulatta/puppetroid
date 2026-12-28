import contextlib
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from dataclasses import astuple
from pathlib import Path
from queue import Queue
from unittest import mock

from puppetroid.adapter.call_service import store
from puppetroid.adapter.call_service.dials import Dial, Dials
from puppetroid.adapter.call_service.holds import Holds, Past
from puppetroid.adapter.call_service.numbers import Numbers, Standing
from puppetroid.adapter.call_service.store import Job, NotAStore, Store, UnknownVersion

VERSION = store.VERSION
PATIENCE_S = 30
NUMBER = "+821000000001"
SHORT = "15880000"
ALLOWED = "CREATE TABLE allowed (number TEXT PRIMARY KEY)"
NUMBERS = "CREATE TABLE numbers (number TEXT PRIMARY KEY, standing TEXT NOT NULL)"
DIALS = (
    "CREATE TABLE dials ("
    "id TEXT PRIMARY KEY, client TEXT NOT NULL, client_key TEXT NOT NULL,"
    " number TEXT NOT NULL, state TEXT NOT NULL, call TEXT, reason TEXT,"
    " at REAL NOT NULL, UNIQUE (client, client_key))"
)
PLACED = ("d1", "first", "k1", NUMBER, "placed", "c9", None, 5.0)
SENT = ("d2", "first", "k2", SHORT, "sent", None, None, 6.0)
FAILED = ("d3", "first", "k3", SHORT, "failed", None, "busy", 7.0)
UNKNOWN = ("d4", "first", "k4", SHORT, "unknown", None, None, 8.0)


def past(call: str, client: str, started: float, why: str = "remote") -> Past:
    return Past(call, client, "incoming", "answer", started, started + 60, why, 8, 4)


class Kept(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.db"

    def before(self, *statements: str, **rows: list[tuple[object, ...]]) -> None:
        with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as old:
            for statement in statements:
                old.execute(statement)
            for table, given in rows.items():
                marks = ", ".join("?" * len(given[0]))
                old.executemany(f"INSERT INTO {table} VALUES ({marks})", given)

    def opened(self) -> Store:
        opened = Store(self.path)
        self.addCleanup(opened.close)
        return opened

    def read(self, query: str) -> list[tuple[object, ...]]:
        disk = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        with contextlib.closing(disk):
            return disk.execute(query).fetchall()

    def version(self, version: int) -> None:
        with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as old:
            old.executescript(store.TABLES)
            for step in range(1, version):
                old.executescript(store.UPGRADES[step])
            old.execute(f"PRAGMA user_version = {version}")

    def schema(self) -> list[tuple[object, ...]]:
        return self.read("SELECT type, name, sql FROM sqlite_master ORDER BY name")


class Opening(Kept):
    def test_a_store_that_is_missing_is_made(self):
        self.assertEqual(Numbers(self.opened()).numbers(Standing.LISTED), [])
        self.assertEqual(self.read("SELECT COUNT(*) FROM dials"), [(0,)])

    def test_a_make_that_was_cut_short_is_made_again(self):
        self.path.touch()
        self.assertEqual(self.opened().start(lambda: 0.0), 1)

    def test_a_store_that_is_made_says_what_it_lacks_and_one_that_is_there_does_not(
        self,
    ):
        says = f"{self.path} is a new store: no number is allowed or blocked, and no"
        for made in (lambda: None, self.path.touch):
            with self.subTest(made=made):
                self.path.unlink(missing_ok=True)
                made()
                with self.assertLogs(level="INFO") as logs:
                    Store(self.path).close()
                (line,) = logs.output
                self.assertIn(says + " dial or recording is known", line)
                with self.assertNoLogs(level="INFO"):
                    Store(self.path).close()
        self.path.unlink()
        self.before(NUMBERS, DIALS)
        with self.assertNoLogs(level="INFO"):
            Store(self.path).close()

    def test_a_copy_without_its_write_ahead_log_says_that_it_is_new(self):
        Numbers(self.opened()).allow(NUMBER)
        copy = self.path.with_name("copy.db")
        shutil.copy(self.path, copy)
        with self.assertLogs(level="WARNING") as logs:
            opened = Store(copy)
        self.addCleanup(opened.close)
        self.assertIn(f"{copy} is a new store", logs.output[0])
        self.assertEqual(Numbers(opened).numbers(Standing.LISTED), [])

    def opened_beside_another(self) -> None:
        tables, settings = store._tables, store._set
        done_or_refused = threading.Event()
        failed: list[Exception] = []

        def make() -> None:
            try:
                Store(self.path).close()
            except Exception as e:  # noqa: BLE001
                failed.append(e)
            finally:
                done_or_refused.set()

        def meanwhile(db: sqlite3.Connection) -> store.Tables:
            if other.ident is None:
                other.start()
                self.assertTrue(done_or_refused.wait(PATIENCE_S))
            return tables(db)

        def refused(db: sqlite3.Connection) -> None:
            if threading.current_thread() is other:
                db.execute("PRAGMA busy_timeout = 10")
            try:
                settings(db)
            except sqlite3.OperationalError:
                done_or_refused.set()
                raise

        other = threading.Thread(target=make)
        with mock.patch.multiple(store, _tables=meanwhile, _set=refused):
            self.opened()
            other.join()
        self.assertEqual(failed, [])

    def test_a_store_that_another_makes_or_changes_meanwhile_is_ours(self):
        for statements in ((), (NUMBERS, DIALS)):
            with self.subTest(statements=statements):
                self.path.unlink(missing_ok=True)
                self.before(*statements)
                self.opened_beside_another()

    def test_a_store_that_a_later_service_changes_meanwhile_is_left_to_it(self):
        settings = store._set

        def changed_meanwhile(db: sqlite3.Connection) -> None:
            settings(db)
            self.before(f"PRAGMA user_version = {VERSION + 1}")

        self.version(VERSION - 1)
        with (
            mock.patch.object(store, "_set", changed_meanwhile),
            self.assertRaises(UnknownVersion),
        ):
            Store(self.path)
        self.assertEqual(self.read("PRAGMA user_version"), [(VERSION + 1,)])

    def test_a_store_that_another_writes_at_the_moment_is_opened_after_it(self):
        self.before(NUMBERS, DIALS)
        taken = threading.Event()

        def write() -> None:
            with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as db:
                db.execute("BEGIN IMMEDIATE")
                taken.set()
                time.sleep(0.3)
                db.execute("COMMIT")

        writing = threading.Thread(target=write)
        writing.start()
        taken.wait()
        self.opened()
        writing.join()

    def test_a_store_that_is_there_is_kept(self):
        Numbers(self.opened()).allow(NUMBER)
        self.assertEqual(Numbers(self.opened()).numbers(Standing.LISTED), [NUMBER])

    def refused(self) -> None:
        was = self.path.read_bytes()
        with self.assertRaises(NotAStore):
            Store(self.path)
        self.assertEqual(self.path.read_bytes(), was)

    def test_the_file_of_another_program_is_refused_and_left_as_it_was(self):
        for statements in (
            ("CREATE TABLE notes (words TEXT)",),
            (NUMBERS, "CREATE TABLE notes (words TEXT)"),
            ("CREATE TABLE numbers (n INTEGER)",),
            ("CREATE TABLE notes (words TEXT)", f"PRAGMA user_version = {VERSION}"),
            ("CREATE TABLE service (run INTEGER)", f"PRAGMA user_version = {VERSION}"),
        ):
            with self.subTest(statements=statements):
                self.path.unlink(missing_ok=True)
                self.before(*statements)
                self.refused()

    def test_a_store_that_lacks_the_table_of_its_version_is_refused(self):
        for version in range(2, VERSION + 1):
            with self.subTest(version=version):
                self.path.unlink(missing_ok=True)
                self.version(version)
                self.before("DROP TABLE recordings")
                self.refused()

    def test_a_file_that_is_no_database_is_refused_and_left_as_it_was(self):
        self.path.write_text("the numbers are in the other file\n" * 40)
        self.refused()

    def test_a_store_of_a_later_version_is_not_opened(self):
        self.opened()
        self.before(f"PRAGMA user_version = {VERSION + 1}")
        with self.assertRaises(UnknownVersion):
            Store(self.path)

    def test_a_commit_is_on_the_disk_and_a_reader_waits_for_no_writer(self):
        db = self.opened().db
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
        self.assertEqual(db.execute("PRAGMA synchronous").fetchone(), (2,))
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))


class Runs(Kept):
    def starts(self, now: float) -> int:
        with contextlib.closing(Store(self.path)) as opened:
            run = opened.start(lambda: now)
            self.assertEqual(self.read("SELECT run FROM service"), [(run,)])
        return run

    def test_a_start_takes_the_time_as_its_run(self):
        self.assertEqual(self.starts(1000.9), 1000)
        self.assertEqual(self.starts(2000.0), 2000)

    def test_each_start_has_a_larger_run_whatever_the_clock_says(self):
        for now, run in ((1000.0, 1000), (1000.0, 1001), (3.0, 1002), (-5.0, 1003)):
            self.assertEqual(self.starts(now), run)

    def test_a_start_with_a_new_or_an_older_store_has_a_larger_run_too(self):
        self.starts(1000.0)
        kept = self.path.read_bytes()
        self.assertEqual(self.starts(2000.0), 2000)
        self.path.write_bytes(kept)
        self.assertEqual(self.starts(3000.0), 3000)
        self.path.unlink()
        self.assertEqual(self.starts(4000.0), 4000)

    def test_two_that_start_at_once_have_two_runs(self):
        first, second = self.opened(), self.opened()
        self.assertEqual({one.start(lambda: 7.0) for one in (first, second)}, {7, 8})

    def test_a_dial_that_was_sent_in_the_run_before_has_no_result(self):
        opened = self.opened()
        dials = Dials(opened)
        dials.add(Dial("d2", "first", "k2", SHORT, "+82", "sent"), 6.0)
        dials.add(Dial("d3", "first", "k3", SHORT, "+82", "failed"), 6.0)
        opened.start()
        found = [dials.keyed("first", key) for key in ("k2", "k3")]
        self.assertEqual([dial and dial.state for dial in found], ["unknown", "failed"])


class Writing(Kept):
    def insert(self, id: str, state: str = "sent") -> Job[object]:
        row = (id, id, state)
        return lambda db: db.execute(
            "INSERT INTO dials VALUES (?, 'first', ?, '+1', '+1', ?, NULL, NULL, 1.0, '0')",
            row,
        )

    def written(self) -> list[tuple[object, ...]]:
        return self.read("SELECT id FROM dials ORDER BY rowid")

    def test_the_writes_keep_their_order_whoever_waits_for_them(self):
        opened = self.opened()
        with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as other:
            other.execute("BEGIN IMMEDIATE")
            opened.keep("a", self.insert("a"))
            waits = threading.Thread(target=opened.do, args=(self.insert("b"),))
            waits.start()
            time.sleep(0.05)
            opened.keep("c", self.insert("c"))
            self.assertTrue(waits.is_alive())
            self.assertEqual(self.written(), [])
            other.execute("COMMIT")
        waits.join()
        opened.do(lambda _: None)
        self.assertEqual(self.written(), [("a",), ("b",), ("c",)])

    def test_a_write_waits_for_the_ones_before_it(self):
        opened = self.opened()
        refusing = mock.Mock(side_effect=sqlite3.OperationalError("the disk is full"))
        with self.assertLogs(level="ERROR"):
            opened.keep("a", refusing)
            with self.assertRaises(sqlite3.OperationalError):
                opened.do(self.insert("b"))
        self.assertEqual(self.written(), [])
        refusing.side_effect = self.insert("a")
        opened.do(self.insert("c"))
        self.assertEqual(self.written(), [("a",), ("c",)])

    def test_the_writes_that_the_disk_refused_keep_their_order(self):
        opened = self.opened()
        refusing = mock.Mock(side_effect=sqlite3.OperationalError("the disk is full"))
        written: list[str] = []

        def job(id: str) -> Job[object]:
            def write(db: sqlite3.Connection) -> None:
                refusing(db)
                written.append(id)

            return write

        with self.assertLogs(level="ERROR"):
            for id in ("a", "b", "c"):
                opened.keep(id, job(id))
            with self.assertRaises(sqlite3.OperationalError):
                opened.do(lambda _: None)
        refusing.side_effect = None
        opened.do(lambda _: None)
        self.assertEqual(written, ["a", "b", "c"])

    def test_a_write_beside_a_store_that_closes_is_refused(self):
        opened, told = self.opened(), Queue[str]()

        def late() -> None:
            try:
                opened.do(self.insert("b"))
            except sqlite3.ProgrammingError as e:
                told.put(str(e))

        with contextlib.closing(sqlite3.connect(self.path, autocommit=True)) as other:
            other.execute("BEGIN IMMEDIATE")
            opened.keep("a", self.insert("a"))
            closing = threading.Thread(target=opened._writer.close, daemon=True)
            closing.start()
            time.sleep(0.1)
            threading.Thread(target=late, daemon=True).start()
            time.sleep(0.1)
            with self.assertLogs(level="ERROR") as logs:
                opened.keep("c", self.insert("c"))
            other.execute("COMMIT")
            self.assertEqual(told.get(timeout=5), "the store is closed")
            closing.join(5)
        self.assertIn("the disk never took c", logs.output[0])
        self.assertEqual(self.written(), [("a",)])

    def test_a_write_with_a_mistake_holds_no_other_up(self):
        opened = self.opened()
        with self.assertLogs(level="ERROR") as logs:
            opened.keep("a dial without a state", self.insert("a", "none"))
            opened.do(self.insert("b"))
        self.assertIn("a dial without a state was not written", logs.output[0])
        with self.assertRaises(sqlite3.IntegrityError):
            opened.do(self.insert("c", "none"))

        self.assertEqual(self.written(), [("b",)])

    def test_a_job_that_fails_leaves_nothing_of_it(self):
        opened = self.opened()

        def half(db: sqlite3.Connection) -> None:
            self.insert("a")(db)
            self.insert("b", "none")(db)

        with self.assertRaises(sqlite3.IntegrityError):
            opened.do(half)
        self.assertEqual(self.written(), [])

    def test_a_store_that_is_closed_refuses_a_write(self):
        opened = self.opened()
        opened.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            opened.do(self.insert("a"))

    def test_a_commit_that_fails_leaves_no_transaction_open(self):
        opened = self.opened()
        opened.db.executescript(
            "CREATE TABLE one (id INTEGER PRIMARY KEY); CREATE TABLE two"
            " (one INTEGER REFERENCES one DEFERRABLE INITIALLY DEFERRED);"
        )
        with self.assertRaises(sqlite3.IntegrityError), opened.transaction():
            opened.db.execute("INSERT INTO two VALUES (1)")
        self.assertFalse(opened.db.in_transaction)
        self.assertGreater(opened.start(), 0)


class Migration(Kept):
    def states(self, dials: Dials) -> list[str | None]:
        found = [dials.keyed("first", key) for key in ("k1", "k2", "k3", "k4")]
        return [dial and dial.state for dial in found]

    def test_a_store_of_the_service_before_keeps_its_numbers_and_dials(self):
        self.before(
            NUMBERS,
            DIALS,
            numbers=[(NUMBER, "listed"), (SHORT, "blocked")],
            dials=[PLACED, SENT, FAILED, UNKNOWN],
        )
        opened = self.opened()
        numbers, dials = Numbers(opened), Dials(opened)
        self.assertEqual(numbers.numbers(Standing.LISTED), [NUMBER])
        self.assertEqual(numbers.numbers(Standing.BLOCKED), [SHORT])
        self.assertEqual(
            dials.keyed("first", "k1"),
            Dial("d1", "first", "k1", NUMBER, None, "placed", "c9"),
        )
        self.assertEqual(dials.since(4.0), 3)
        self.assertEqual(self.states(dials), ["placed", "sent", "failed", "unknown"])
        self.assertEqual(opened.start(lambda: 0.0), 1)
        self.assertEqual(self.states(dials), ["placed", "unknown", "failed", "unknown"])

    def test_a_store_without_a_dial_or_with_the_first_list_is_read_too(self):
        for statements, rows in (
            ((NUMBERS,), {"numbers": [(NUMBER, "listed"), (SHORT, "listed")]}),
            ((ALLOWED,), {"allowed": [(NUMBER,), (SHORT,)]}),
        ):
            with self.subTest(statements=statements):
                self.path.unlink(missing_ok=True)
                self.before(*statements, **rows)
                with contextlib.closing(Store(self.path)) as opened:
                    listed = Numbers(opened).numbers(Standing.LISTED)
                    self.assertEqual(listed, [NUMBER, SHORT])

    def test_a_migrated_store_is_as_a_new_one(self):
        self.opened().close()
        new = self.schema()
        self.assertIn("recordings", [name for _, name, _ in new])
        for version in range(VERSION):
            with self.subTest(version=version):
                self.path.unlink()
                if version:
                    self.version(version)
                else:
                    self.before(NUMBERS, DIALS)
                Store(self.path).close()
                self.assertEqual(self.schema(), new)
                self.assertEqual(self.read("PRAGMA user_version"), [(VERSION,)])

    def test_a_store_from_before_the_recordings_keeps_what_it_has(self):
        self.version(1)
        self.before(
            "UPDATE service SET run = 7",
            numbers=[(NUMBER, "listed")],
            dials=[("d1", "first", "k1", NUMBER, "+82", "placed", "c9", None, 5.0)],
            holds=[(1, *astuple(past("c1", "first", 100.0)))],
        )
        opened = self.opened()
        self.assertEqual(Numbers(opened).numbers(Standing.LISTED), [NUMBER])
        self.assertEqual(
            Dials(opened).keyed("first", "k1"),
            Dial("d1", "first", "k1", NUMBER, "+82", "placed", "c9", prefix="0"),
        )
        self.assertEqual(Holds(opened).find(), [past("c1", "first", 100.0)])
        self.assertEqual(opened.start(lambda: 0.0), 8)

    def test_a_recording_has_one_of_the_known_sides_and_states(self):
        opened = self.opened()
        for sides, state, taken in (
            ("sent", "open", True),
            ("both", "failed", True),
            ("off", "open", False),
            ("sent", "gone", False),
        ):
            with self.subTest(sides=sides, state=state):
                row = ("c1", "first", sides, 8000, 1.0, state)
                with contextlib.ExitStack() as refused:
                    if not taken:
                        refused.enter_context(self.assertRaises(sqlite3.IntegrityError))
                    opened.db.execute(
                        "INSERT INTO recordings"
                        " (call, client, sides, rate, started, state)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        row,
                    )

    def test_a_migration_that_fails_leaves_the_store_as_it_was(self):
        self.before(NUMBERS, DIALS, numbers=[(NUMBER, "listed")], dials=[PLACED])
        was = self.schema()
        broken = {0: store.UPGRADES[0] + "INSERT INTO nowhere VALUES (1);"}
        with (
            mock.patch.object(store, "UPGRADES", broken),
            self.assertRaises(sqlite3.OperationalError),
        ):
            Store(self.path)
        self.assertEqual(self.schema(), was)
        self.assertEqual(Numbers(self.opened()).numbers(Standing.LISTED), [NUMBER])


class OverHolds(Kept):
    def test_the_holds_of_a_client_and_of_a_period_are_found_in_their_order(self):
        opened = self.opened()
        holds = Holds(opened)
        early, late = past("c1", "first", 100.0), past("c2", "first", 200.0, "taken")
        other = past("c2", "second", 210.0)
        for one in (late, other, early):
            holds.add(one)
        opened.do(lambda _: None)
        self.assertEqual(holds.find(), [early, late, other])
        self.assertEqual(holds.find(client="first"), [early, late])
        self.assertEqual(holds.find(since=200.0), [late, other])
        self.assertEqual(holds.find(until=200.0), [early])
        self.assertEqual(holds.find("second", 0.0, 210.0), [])

    def test_a_row_names_no_number(self):
        opened = self.opened()
        Holds(opened).add(past("c1", "first", 100.0))
        opened.close()
        (row,) = self.read("SELECT * FROM holds")
        self.assertEqual(
            row[1:],
            ("c1", "first", "incoming", "answer", 100.0, 160.0, "remote", 8, 4),
        )


del Kept

if __name__ == "__main__":
    unittest.main()
