import contextlib
import errno
import fcntl
import gc
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import weakref
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from puppetroid.adapter.call_service import recordings
from puppetroid.adapter.call_service import store as store_module
from puppetroid.adapter.call_service.recordings import Recordings
from puppetroid.adapter.call_service.store import NAME, Store

CHUNK = 320
WAIT = 2
GUIDE = Path(__file__).parents[3] / "docs" / "guide" / "call-service.md"


def voice(size: int, start: int = 0) -> bytes:
    return bytes((start + i) % 251 + 1 for i in range(size))


def noise(size: int, seed: int) -> bytes:
    return hashlib.shake_256(seed.to_bytes(4)).digest(size)


def decoded(path: Path) -> bytes:
    ran = subprocess.run(
        [*recordings.DECODE, str(path)], capture_output=True, check=False
    )
    return ran.stdout


def encoded(path: Path, pcm: bytes) -> None:
    form = ("--channels=1", "--sample-rate=8000", "-o", str(path), "-")
    subprocess.run([*recordings.ENCODE, *form], input=pcm, check=True)


def channel(pcm: bytes, index: int) -> bytes:
    side = bytearray(len(pcm) // 2)
    side[0::2] = pcm[2 * index :: 4]
    side[1::2] = pcm[2 * index + 1 :: 4]
    return bytes(side)


def wrapped(script: str, *words: str) -> tuple[str, ...]:
    return ("sh", "-c", f'{script}; exec "$@"', *words, *recordings.ENCODE)


DIES = """
import os, signal, sys, time
from pathlib import Path
from puppetroid.adapter.call_service.recordings import Recordings
from puppetroid.adapter.call_service.store import Store
state = Path(sys.argv[1])
store = Recordings(Store(state / "state.db"), state / "recordings")
tape = store.start("c7", "first", "sent", 8000, 1000.0)
for at in range(250):
    tape.exchanged(bytes((at + i) % 251 + 1 for i in range(1600)), bytes(1600))
    time.sleep(0.004)
time.sleep(0.2)
os.kill(os.getpid(), signal.SIGKILL)
"""


DROPS = """
import os, signal, sys, time
from pathlib import Path
from unittest import mock
from puppetroid.adapter.call_service import recordings
from puppetroid.adapter.call_service.store import Store
state = Path(sys.argv[1])
late = ("sh", "-c", 'sleep 0.3; exec "$@"', "sh", *recordings.ENCODE)
with (
    mock.patch.object(recordings, "ENCODE", late),
    mock.patch.object(recordings, "QUEUE_S", 0.1),
):
    store = recordings.Recordings(Store(state / "state.db"), state / "recordings")
    tape = store.start("c7", "first", "sent", 8000, 1000.0)
    for at in range(50):
        tape.exchanged(bytes([at + 1]) * 320, bytes(320))
    time.sleep(0.6)
    tape.exchanged(bytes([99]) * 320, bytes(320))
    time.sleep(0.3)
os.kill(os.getpid(), signal.SIGKILL)
"""


HOLDS = """
import os, signal, sys, time
from pathlib import Path
from unittest import mock
from puppetroid.adapter.call_service import recordings
from puppetroid.adapter.call_service.store import Store
state = Path(sys.argv[1])
late = ("sh", "-c", 'sleep 1.5; exec "$@"', "sh", *recordings.ENCODE)
with mock.patch.object(recordings, "ENCODE", late):
    store = recordings.Recordings(Store(state / "state.db"), state / "recordings")
    tape = store.start("c7", "first", "sent", 8000, 1000.0)
    tape.exchanged(bytes(i % 251 + 1 for i in range(16000)), bytes(16000))
    time.sleep(0.5)
os.kill(os.getpid(), signal.SIGKILL)
"""


BREAKS_COMMITS = """
CREATE TABLE one (id INTEGER PRIMARY KEY);
CREATE TABLE two (one INTEGER REFERENCES one DEFERRABLE INITIALLY DEFERRED);
CREATE TRIGGER breaks AFTER INSERT ON recordings BEGIN INSERT INTO two VALUES (1); END;
"""
LATE = ("sh", "-c", 'sleep 0.3; exec "$@"', "sh", *recordings.ENCODE)
MORE = 600 * CHUNK


class Restart(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(store_module, "RETRY_S", 0.02))
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.state / "recordings").mkdir()
        self.service = contextlib.ExitStack()
        self.addCleanup(self.service.close)

    def store(self) -> Recordings:
        self.service.close()
        store = self.service.enter_context(contextlib.closing(Store(self.state / NAME)))
        return Recordings(store, self.state / "recordings")

    def hasty(self) -> Recordings:
        with mock.patch.object(store_module, "BUSY_S", 0.05):
            return self.store()

    def locker(self) -> sqlite3.Connection:
        writer = sqlite3.connect(self.state / NAME, autocommit=True)
        self.addCleanup(writer.close)
        return writer

    def until(self, done: Callable[[], object]) -> None:
        deadline = time.monotonic() + WAIT
        while not (result := done()) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(result)

    def file(self, id: int = 1) -> Path:
        return self.state / "recordings" / f"{id}.flac"

    def left_open(self, started: float = 1000.0) -> None:
        with contextlib.closing(sqlite3.connect(self.state / NAME)) as db:
            db.execute(
                "INSERT INTO recordings (call, client, sides, rate, started, state)"
                " VALUES ('c7', 'first', 'sent', 8000, ?, 'open')",
                (started,),
            )
            db.commit()

    def copied(self, step: str, there: Path) -> None:
        if step == "cp -a":
            files = self.state / "recordings"
            shutil.copytree(files, there / files.name, dirs_exist_ok=True)
            return
        with (
            contextlib.closing(sqlite3.connect(self.state / NAME)) as rows,
            contextlib.closing(sqlite3.connect(there / NAME)) as copy,
        ):
            rows.backup(copy)

    def test_a_copy_that_the_guide_makes_has_the_file_of_each_closed_row(self):
        _, _, section = GUIDE.read_text().partition("\n### Copying the store\n")
        steps = re.findall(r"(?m)^cp -a|\.backup(?= )", section.partition("\n#")[0])
        for swept in range(len(steps) + 1):
            with self.subTest(steps=steps, swept_before=swept):
                self.setUp()
                there = Path(self.enterContext(tempfile.TemporaryDirectory()))
                store = self.store()
                old, new = (
                    store.start("c7", "first", "sent", 8000, at) for at in (10.0, 90.0)
                )
                for tape in (old, new):
                    tape.exchanged(voice(640), bytes(640))
                store.end(old, 11.0, old.frames)
                store.note(1, 12.0)
                for at, step in enumerate([*steps, None]):
                    if at == swept:
                        self.assertEqual(store.sweep(50.0), 1)
                    if step is not None:
                        self.copied(step, there)
                    if at == 0:
                        store.end(new, 91.0, new.frames)
                with contextlib.closing(Store(there / NAME)) as opened:
                    copy = Recordings(opened, there / "recordings")
                    closed = [row for row in copy.all() if row.state == "closed"]
                    found = {row.id: copy.verify(row) for row in closed}
                self.assertEqual(found, {1: "ok", 2: "ok"} if swept > 1 else {2: "ok"})

    def test_a_service_that_died_leaves_a_file_that_the_next_start_closes(self):
        died = subprocess.run(
            [sys.executable, "-c", DIES, str(self.state)], check=False
        )
        self.assertEqual(died.returncode, -9)
        time.sleep(0.5)
        store = self.store()
        (row,) = store.all()
        self.assertEqual((row.state, row.sha, row.ended), ("open", None, None))
        self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        file = (self.state / "recordings" / "1.flac").read_bytes()
        pcm = decoded(self.state / "recordings" / "1.flac")
        written = (self.state / "recordings" / "1.flac").stat().st_mtime
        self.assertEqual(
            (row.state, row.reason, row.ended, row.noted),
            ("cut", "the service stopped while it recorded", written, None),
        )
        self.assertEqual(
            (row.sha, row.pcm, row.frames),
            (
                hashlib.sha256(file).hexdigest(),
                hashlib.sha256(pcm).hexdigest(),
                len(pcm) // 2,
            ),
        )
        fed = b"".join(
            bytes((at + i) % 251 + 1 for i in range(1600)) for at in range(250)
        )
        self.assertEqual(pcm, fed)
        self.assertEqual(store.verify(row), "ok")
        self.assertEqual([one.id for one in store.unnoted()], [1])

    def test_what_a_recording_dropped_is_known_after_the_service_died(self):
        died = subprocess.run(
            [sys.executable, "-c", DROPS, str(self.state)], check=False
        )
        self.assertEqual(died.returncode, -9)
        time.sleep(0.5)
        store = self.store()
        self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        kept = b"".join(bytes([at + 1]) * 320 for at in range(5))
        self.assertEqual(
            decoded(self.file()), kept + bytes(45 * 320) + bytes([99]) * 320
        )
        self.assertEqual(
            (row.state, row.frames, row.gaps, row.dropped),
            ("cut", 51 * 160, ((5 * 160, 45 * 160),), 45 * 160),
        )

    def test_a_start_fails_a_row_without_a_file_and_deletes_no_file(self):
        store = self.store()
        self.left_open(1000.0)
        self.left_open(1001.0)
        self.left_open(1002.0)
        header, empty, stray = (self.file(id) for id in (2, 3, 9))
        header.write_bytes(b"fLaC")
        empty.write_bytes(b"")
        stray.write_bytes(b"fLaC")
        with self.assertLogs(level="ERROR") as logged:
            self.assertEqual(store.recover(), 2)
        self.assertIn("recording 2 stays open", logged.output[0])
        self.assertEqual(
            [(row.state, row.reason, row.sha) for row in store.all()],
            [
                ("failed", recordings.STOPPED, None),
                ("open", None, None),
                ("failed", recordings.STOPPED, None),
            ],
        )
        self.assertTrue(header.exists() and empty.exists() and stray.exists())
        self.assertEqual(store.unnoted(), [])

    def test_a_file_without_a_row_is_deleted_at_the_retention_and_not_before(self):
        store = self.store()
        stray = self.file(9)
        encoded(stray, voice(320))
        os.utime(stray, (1600.0, 1600.0))
        store.recover()
        store.sweep(1500.0)
        self.assertEqual(decoded(stray), voice(320))
        store.sweep(1700.0)
        self.assertFalse(stray.exists())

    def test_a_recording_never_takes_the_file_of_another(self):
        store = self.store()
        for id in (1, 2, 5):
            encoded(self.file(id), voice(320, id))
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(640), bytes(640))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        self.assertEqual((row.id, row.state, store.verify(row)), (6, "closed", "ok"))
        self.assertEqual(
            [decoded(self.file(id)) for id in (1, 2, 5)],
            [voice(320, id) for id in (1, 2, 5)],
        )

    def test_a_file_that_an_encoder_from_before_still_writes_is_left_to_it(self):
        store = self.store()
        with self.file().open("wb") as stray:
            fcntl.flock(stray, fcntl.LOCK_EX)
            tape = store.start("c7", "first", "sent", 8000, 1000.0)
            tape.exchanged(voice(320), bytes(320))
            time.sleep(0.1)
            other = threading.Thread(target=store.unnoted, daemon=True)
            other.start()
            other.join(WAIT)
            self.assertFalse(other.is_alive())
            self.assertEqual(store.all(), [])
            stray.write(b"fLaC")
        row = store.end(tape, 1001.0, tape.frames)
        assert row is not None
        self.assertEqual((row.id, row.state, row.frames), (2, "closed", 160))
        self.assertEqual(self.file().read_bytes(), b"fLaC")

    def test_a_file_that_its_decoder_fails_on_is_kept(self):
        store = self.store()
        self.left_open()
        encoded(self.file(), voice(16000))
        whole = bytearray(self.file().read_bytes())
        at = 4
        while not whole[at] & 128:
            at += 4 + int.from_bytes(whole[at + 1 : at + 4])
        at += 4 + int.from_bytes(whole[at + 1 : at + 4])
        whole[at + 15] ^= 127
        self.file().write_bytes(whole)
        reads_all = (
            sys.executable,
            "-c",
            "import sys; sys.stdin.buffer.read(); sys.exit(1)",
        )
        for decoder in (recordings.DECODE, reads_all):
            with (
                self.subTest(decoder=decoder[0]),
                mock.patch.object(recordings, "DECODE", decoder),
                self.assertLogs(level="ERROR") as logged,
            ):
                self.assertEqual(store.recover(), 0)
                self.assertIn("the decoder: exit 1", logged.output[0])
                self.assertEqual(self.file().read_bytes(), whole)
                self.assertEqual([row.state for row in store.all()], ["open"])

    def test_a_file_that_is_damaged_in_its_middle_is_cut_there_and_kept(self):
        store = self.store()
        self.left_open()
        encoded(self.file(), noise(2560000, 3))
        whole = bytearray(self.file().read_bytes())
        whole[len(whole) // 2] ^= 127
        self.file().write_bytes(whole)
        self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        self.assertEqual((row.state, row.reason), ("cut", recordings.STOPPED))
        assert row.frames is not None
        self.assertTrue(0 < row.frames < 1280000)
        self.assertEqual(self.file().read_bytes(), whole)
        self.assertEqual(store.verify(row), "ok")

    def test_the_retention_deletes_a_recording_that_was_never_measured(self):
        store = self.store()
        self.left_open(1000.0)
        encoded(self.file(), voice(3200))
        os.utime(self.file(), (1600.0, 1600.0))
        missing = ("no-such-flac", *recordings.DECODE[1:])
        with (
            mock.patch.object(recordings, "DECODE", missing),
            self.assertLogs(level="ERROR"),
        ):
            for _ in range(2):
                self.assertEqual(store.recover(), 0)
                self.assertEqual(store.sweep(1500.0), 0)
            self.assertEqual([row.state for row in store.all()], ["open"])
            self.assertTrue(self.file().exists())
            self.assertEqual(store.sweep(1700.0), 1)
        self.assertEqual((store.all(), self.file().exists()), ([], False))

    def expired(self) -> Recordings:
        store = self.store()
        self.left_open(1000.0)
        for id in (1, 9):
            encoded(self.file(id), voice(320))
            os.utime(self.file(id), (1600.0, 1600.0))
            self.file(id).chmod(0)
        return store

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of any mode")
    def test_the_retention_deletes_a_file_that_cannot_be_read(self):
        store = self.expired()
        with self.assertLogs(level="ERROR"):
            self.assertEqual(store.recover(), 0)
        self.assertEqual(store.sweep(1500.0), 0)
        self.assertTrue(self.file(1).exists() and self.file(9).exists())
        self.assertEqual(store.sweep(1700.0), 1)
        self.assertEqual(store.all(), [])
        self.assertFalse(self.file(1).exists() or self.file(9).exists())

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of any mode")
    def test_the_retention_deletes_an_unreadable_file_of_another_user(self):
        store = self.expired()
        denied = PermissionError(errno.EPERM, os.strerror(errno.EPERM))
        with mock.patch.object(Path, "chmod", side_effect=denied):
            self.assertEqual(store.sweep(1700.0), 1)
        self.assertFalse(self.file(1).exists() or self.file(9).exists())

    def test_the_retention_keeps_a_file_until_its_lock_can_be_checked(self):
        store = self.expired()
        for code in (errno.ENOLCK, errno.EACCES, errno.EPERM):
            with (
                self.subTest(errno.errorcode[code]),
                mock.patch.object(
                    fcntl, "flock", side_effect=OSError(code, os.strerror(code))
                ),
                self.assertLogs(level="ERROR") as logged,
            ):
                self.assertEqual(store.sweep(1700.0), 0)
                self.assertEqual(len(logged.output), 2)
                self.assertEqual([row.state for row in store.all()], ["open"])
                self.assertTrue(self.file(1).exists() and self.file(9).exists())
        self.assertEqual(store.sweep(1700.0), 1)
        self.assertFalse(self.file(1).exists() or self.file(9).exists())

    def test_the_retention_leaves_an_unreadable_file_that_is_still_written(self):
        store = self.store()
        _, held = store.begin("c7", "first", "sent", 8000, 1000.0)
        os.utime(self.file(), (1600.0, 1600.0))
        self.file().chmod(0)
        self.assertEqual(store.sweep(1700.0), 0)
        self.assertEqual([row.state for row in store.all()], ["open"])
        self.assertTrue(self.file().exists())
        os.close(held)
        self.assertEqual(store.sweep(1700.0), 1)
        self.assertFalse(self.file().exists())

    def test_a_commit_that_fails_once_does_not_stop_the_next_recording(self):
        self.enterContext(mock.patch.object(recordings, "CLOSE_S", 0.2))
        store = self.store()
        with contextlib.closing(sqlite3.connect(self.state / NAME)) as db:
            db.executescript(BREAKS_COMMITS)
            tape = store.start("c7", "first", "sent", 8000, 1000.0)
            self.assertIsNone(store.end(tape, 1001.0, tape.frames))
            self.assertEqual(tape.error, "disk: FOREIGN KEY constraint failed")
            db.execute("DROP TRIGGER breaks")
        self.assertEqual(self.file().read_bytes(), b"")
        tape = store.start("c8", "first", "sent", 8000, 1002.0)
        tape.exchanged(voice(320), bytes(320))
        row = store.end(tape, 1003.0, tape.frames)
        assert row is not None
        self.assertEqual(
            (row.id, row.call, row.state, row.frames), (1, "c8", "closed", 160)
        )
        self.assertEqual(store.verify(row), "ok")

    def test_a_recording_that_did_not_end_in_time_is_closed_once_it_is_written(self):
        store = self.store()
        stuck, passes = threading.Event(), threading.Event()
        self.addCleanup(passes.set)

        def waits(path: Path) -> None:
            stuck.set()
            passes.wait(WAIT)

        self.enterContext(mock.patch.object(recordings, "CLOSE_S", 0.2))
        self.enterContext(mock.patch.object(recordings, "_sync", waits))
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        self.assertIsNone(store.end(tape, 1001.0, tape.frames))
        self.assertTrue(stuck.is_set())
        self.assertEqual(store.recover(), 0)
        passes.set()
        deadline = time.monotonic() + WAIT
        while not store.recover() and time.monotonic() < deadline:
            time.sleep(0.01)
        (row,) = store.all()
        self.assertEqual(
            (row.state, row.frames, row.told, row.ended, row.reason),
            ("closed", 160, 160, 1001.0, None),
        )
        self.assertEqual(store.verify(row), "ok")

    def test_a_lock_that_fails_leaves_one_recording_and_not_the_others(self):
        store = self.store()
        for id in (1, 2):
            self.left_open(1000.0 + id)
            encoded(self.file(id), voice(320))
        lock = fcntl.flock
        failed: list[int] = []

        def fails_once(fd: int, how: int) -> None:
            if not failed:
                failed.append(fd)
                raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))
            lock(fd, how)

        with (
            mock.patch.object(fcntl, "flock", fails_once),
            self.assertLogs(level="ERROR") as logged,
        ):
            self.assertEqual(store.recover(), 1)
        self.assertIn("recording 1 stays open", logged.output[0])
        self.assertEqual([row.state for row in store.all()], ["open", "cut"])
        self.assertEqual(store.recover(), 1)
        self.assertEqual([row.state for row in store.all()], ["cut", "cut"])

    def test_a_recording_that_closes_while_older_ones_are_measured_stays_closed(self):
        store = self.store()
        self.left_open()
        encoded(self.file(), voice(3200))
        tape = store.start("c7", "first", "sent", 8000, 1001.0)
        tape.exchanged(voice(3200), bytes(3200))
        deadline = time.monotonic() + WAIT
        while len(store.all()) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        slow = ("sh", "-c", 'sleep 0.5; exec "$@"', "sh", *recordings.DECODE)
        with mock.patch.object(recordings, "DECODE", slow):
            recovering = threading.Thread(target=store.recover)
            recovering.start()
            time.sleep(0.1)
            store.end(tape, 1002.0, tape.frames)
            recovering.join()
        self.assertEqual(
            [(row.state, row.reason) for row in store.all()],
            [("cut", recordings.STOPPED), ("closed", None)],
        )

    def test_a_file_that_lacks_what_the_owner_counted_is_cut_by_that_much(self):
        store = self.store()
        for told, state, missing in (
            (480, "cut", 160),
            (200, "cut", None),
            (None, "cut", None),
            (320, "closed", 0),
        ):
            with self.subTest(told=told):
                tape = store.start("c7", "first", "sent", 8000, 1000.0)
                tape.exchanged(voice(640), bytes(640))
                row = store.end(tape, 1002.0, told)
                assert row is not None
                self.assertEqual((row.state, row.missing), (state, missing))
                self.assertEqual(row.reason is None, state == "closed")
                self.assertEqual(store.verify(row), "ok")

    def replaced(self, tape: recordings.Tape, pcm: bytes) -> None:
        finish = tape.finish

        def then_replaced(timeout: float) -> bool:
            fed = finish(timeout)
            encoded(self.file(tape.id or 0), pcm)
            return fed

        self.enterContext(mock.patch.object(tape, "finish", then_replaced))

    def test_a_file_that_was_replaced_before_its_row_is_not_what_was_recorded(self):
        store = self.store()
        short = "the owner exchanged 320 samples, and the file holds 160"
        for pcm, missing, reason in (
            (voice(320), 160, short),
            (voice(640, 7), 0, recordings.CHANGED),
        ):
            with self.subTest(reason=reason):
                tape = store.start("c7", "first", "sent", 8000, 1000.0)
                tape.exchanged(voice(640), bytes(640))
                self.replaced(tape, pcm)
                row = store.end(tape, 1001.0, 320)
                assert row is not None
                self.assertEqual(
                    (row.state, row.frames, row.missing, row.reason),
                    ("cut", len(pcm) // 2, missing, reason),
                )
                self.assertEqual(store.verify(row), "ok")

    def test_a_file_that_was_replaced_is_cut_also_when_its_encoder_failed(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        self.assertTrue(tape.finish(WAIT))
        tape.error = "encoder: it stopped"
        self.replaced(tape, voice(320, 17))
        row = store.end(tape, 1001.0, 160)
        assert row is not None
        self.assertEqual(
            (row.state, row.frames, row.missing, row.reason),
            ("cut", 160, 0, "encoder: it stopped"),
        )

    def test_the_count_outlives_a_close_that_could_not_measure_the_file(self):
        store = self.store()
        for told, state, lacks in ((480, "cut", 320), (160, "closed", 0)):
            with self.subTest(told=told):
                tape = store.start("c7", "first", "sent", 8000, 1000.0)
                tape.exchanged(voice(320), bytes(320))
                denied = PermissionError(errno.EACCES, os.strerror(errno.EACCES))
                with mock.patch.object(store, "held", side_effect=denied):
                    self.assertIsNone(store.end(tape, 1001.0, told))
                self.assertIn("Permission denied", tape.error or "")
                row = store.all()[-1]
                self.assertEqual((row.state, row.missing), ("open", None))
                store = self.store()
                self.assertEqual(store.recover(), 1)
                row = store.all()[-1]
                self.assertEqual(
                    (row.state, row.told, row.missing, row.ended),
                    (state, told, lacks, 1001.0),
                )
                self.assertEqual(store.verify(row), "ok")

    def kept_whole(self, store: Recordings, said: bytes) -> None:
        self.until(lambda: store.recover() or store.all()[0].state != "open")
        (row,) = store.all()
        self.assertEqual(
            (row.state, row.told, row.missing, row.gaps, row.ended),
            ("closed", len(said) // 2, 0, (), 1001.0),
        )
        self.assertEqual(decoded(self.file()), said)
        self.assertEqual(store.verify(row), "ok")

    def test_audio_waits_for_a_row_that_the_database_refuses(self):
        store, writer = self.hasty(), self.locker()
        writer.execute("BEGIN IMMEDIATE")
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(3200), bytes(3200))
        time.sleep(0.5)
        self.assertEqual(list((self.state / "recordings").iterdir()), [])
        writer.execute("ROLLBACK")
        self.until(store.all)
        tape.exchanged(voice(3200, 3200), bytes(3200))
        store.end(tape, 1001.0, 3200)
        self.kept_whole(store, voice(6400))

    def test_audio_waits_for_a_row_that_is_refused_until_after_the_end(self):
        store, writer = self.hasty(), self.locker()
        writer.execute("BEGIN IMMEDIATE")
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(6400), bytes(6400))
        ending = threading.Thread(target=store.end, args=(tape, 1001.0, 3200))
        ending.start()
        time.sleep(0.5)
        writer.execute("ROLLBACK")
        ending.join()
        self.kept_whole(store, voice(6400))

    def test_audio_that_a_refused_row_has_no_room_for_is_a_gap(self):
        self.enterContext(mock.patch.object(recordings, "QUEUE_S", 0.1))
        store, writer = self.hasty(), self.locker()
        writer.execute("BEGIN IMMEDIATE")
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        for at in range(50):
            tape.exchanged(bytes([at + 1]) * 320, bytes(320))
        time.sleep(0.5)
        writer.execute("ROLLBACK")
        self.until(store.all)
        time.sleep(0.3)
        tape.exchanged(bytes([99]) * 320, bytes(320))
        row = store.end(tape, 1001.0, 51 * 160)
        assert row is not None
        self.assertEqual(
            (row.state, row.missing, row.gaps), ("closed", 0, ((5 * 160, 45 * 160),))
        )
        kept = b"".join(bytes([at + 1]) * 320 for at in range(5))
        self.assertEqual(
            decoded(self.file()), kept + bytes(45 * 320) + bytes([99]) * 320
        )

    def test_a_gap_that_the_database_refuses_costs_no_other_audio(self):
        self.enterContext(mock.patch.object(recordings, "ENCODE", LATE))
        self.enterContext(mock.patch.object(recordings, "QUEUE_S", 0.1))
        store, writer = self.hasty(), self.locker()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        self.until(store.all)
        writer.execute("BEGIN IMMEDIATE")
        said = noise(MORE, 1)
        for at in range(0, MORE, 320):
            tape.exchanged(said[at : at + 320], bytes(320))
        time.sleep(0.6)
        tape.exchanged(voice(320), bytes(320))
        self.assertIsNone(store.end(tape, 1001.0, (MORE + 320) // 2))
        pcm = decoded(self.file())
        writer.execute("ROLLBACK")
        self.until(store.recover)
        (row,) = store.all()
        self.assertEqual((row.state, row.missing), ("closed", 0))
        self.assertGreater(row.dropped, 0)
        kept = bytearray(said + voice(320))
        for start, frames in row.gaps:
            kept[2 * start : 2 * (start + frames)] = bytes(2 * frames)
        self.assertEqual(pcm, bytes(kept))
        self.assertEqual(pcm[-320:], voice(320))

    def test_a_gap_reaches_the_row_while_the_recording_goes_on(self):
        self.enterContext(mock.patch.object(recordings, "ENCODE", LATE))
        self.enterContext(mock.patch.object(recordings, "QUEUE_S", 0.1))
        store, writer = self.hasty(), self.locker()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        self.until(store.all)
        writer.execute("BEGIN IMMEDIATE")
        for _ in range(0, MORE, 320):
            tape.exchanged(voice(320), bytes(320))
        time.sleep(0.6)
        writer.execute("ROLLBACK")
        self.until(lambda: store.all()[0].gaps)
        (row,) = store.all()
        self.assertEqual((row.state, row.gaps), ("open", tuple(map(tuple, tape.gaps))))
        store.end(tape, 1001.0, MORE // 2)

    def test_audio_is_written_when_the_count_is_refused_right_behind_the_row(self):
        store, writer = self.hasty(), self.locker()
        begun, passes = threading.Event(), threading.Event()
        self.addCleanup(passes.set)
        begin = store.begin

        def stands(
            call: str, client: str, sides: recordings.Sides, rate: int, at: float
        ) -> tuple[int, int]:
            row = begin(call, client, sides, rate, at)
            begun.set()
            passes.wait(WAIT)
            return row

        self.enterContext(mock.patch.object(store, "begin", stands))
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(6400), bytes(6400))
        self.assertTrue(begun.wait(WAIT))
        writer.execute("BEGIN IMMEDIATE")
        ending = threading.Thread(target=store.end, args=(tape, 1001.0, 3200))
        ending.start()
        time.sleep(0.2)
        passes.set()
        ending.join()
        self.assertEqual(decoded(self.file()), voice(6400))
        writer.execute("ROLLBACK")
        self.kept_whole(store, voice(6400))

    def test_a_refused_count_does_not_hold_up_the_end_of_the_file(self):
        store, writer = self.store(), self.locker()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(6400), bytes(6400))
        self.until(store.all)
        writer.execute("BEGIN IMMEDIATE")
        ending = threading.Thread(target=store.end, args=(tape, 1001.0, 3200))
        ending.start()
        time.sleep(1)
        whole = decoded(self.file())
        writer.execute("ROLLBACK")
        ending.join()
        self.assertEqual(whole, voice(6400))
        self.kept_whole(store, voice(6400))

    def test_a_store_keeps_nothing_of_a_recording_that_is_done(self):
        store = self.store()

        def denied(id: int) -> None:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

        def left() -> weakref.ref[recordings.Tape]:
            tape = store.start("c7", "first", "sent", 8000, 1000.0)
            tape.exchanged(voice(320), bytes(320))
            with mock.patch.object(store, "held", side_effect=denied):
                self.assertIsNone(store.end(tape, 1001.0, 160))
            os.utime(self.file(tape.id or 0), (1001.0, 1001.0))
            return weakref.ref(tape)

        for name, done in (
            ("settled", store.recover),
            ("expired", lambda: store.sweep(2000.0)),
        ):
            with self.subTest(name):
                tape = left()
                gc.collect()
                self.assertIsNotNone(tape())
                self.assertEqual(done(), 1)
                gc.collect()
                self.assertIsNone(tape())

    def test_the_count_outlives_a_store_that_did_not_take_it(self):
        store = self.hasty()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        self.assertTrue(tape.finish(WAIT))
        writer = self.locker()
        writer.execute("BEGIN IMMEDIATE")
        self.assertIsNone(store.end(tape, 1001.0, 480))
        self.assertEqual(tape.error, "disk: database is locked")
        with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
            store.recover()
        writer.execute("ROLLBACK")
        self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        self.assertEqual((row.state, row.told, row.missing), ("cut", 480, 320))

    def test_the_count_is_stored_while_the_file_is_still_waited_for(self):
        store = self.store()
        written, passes = threading.Event(), threading.Event()
        self.addCleanup(passes.set)

        def waits(path: Path) -> None:
            written.set()
            passes.wait(2 * WAIT)

        self.enterContext(mock.patch.object(recordings, "SYNC_S", 0))
        self.enterContext(mock.patch.object(recordings, "_sync", waits))
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        self.assertTrue(written.wait(WAIT))
        ending = threading.Thread(target=store.end, args=(tape, 1001.0, 480))
        ending.start()
        self.until(lambda: store.all()[0].told is not None)
        (row,) = store.all()
        self.assertEqual((row.state, row.told, row.ended), ("open", 480, 1001.0))
        passes.set()
        ending.join()
        (row,) = store.all()
        self.assertEqual((row.state, row.frames, row.missing), ("cut", 160, 320))

    def test_a_recovery_leaves_the_row_of_a_recording_that_still_ends(self):
        store = self.store()
        written, passes = threading.Event(), threading.Event()

        def waits(path: Path) -> None:
            written.set()
            passes.wait(WAIT)

        self.enterContext(mock.patch.object(recordings, "_sync", waits))
        self.enterContext(mock.patch.object(recordings, "CLOSE_S", 0.05))
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        finish = tape.finish
        recovered: list[int] = []

        def overlapped(timeout: float) -> bool:
            self.assertTrue(written.wait(WAIT))
            fed = finish(timeout)
            passes.set()
            deadline = time.monotonic() + WAIT
            while time.monotonic() < deadline:
                with store.held(1) as file, contextlib.suppress(BlockingIOError):
                    assert file is not None
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                time.sleep(0.01)
            recovered.append(store.recover())
            return fed

        self.enterContext(mock.patch.object(tape, "finish", overlapped))
        store.end(tape, 1001.0, 480)
        self.assertEqual(recovered, [0])
        self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        self.assertEqual(
            (row.state, row.frames, row.told, row.missing), ("cut", 160, 480, 320)
        )

    def test_the_count_outlives_an_end_that_came_before_the_row(self):
        store = self.store()
        self.enterContext(mock.patch.object(recordings, "CLOSE_S", 0.05))
        writer = self.locker()
        writer.execute("BEGIN IMMEDIATE")
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(320), bytes(320))
        self.assertIsNone(store.end(tape, 1001.0, 160))
        writer.execute("ROLLBACK")
        deadline = time.monotonic() + WAIT
        while not store.recover() and time.monotonic() < deadline:
            time.sleep(0.01)
        (row,) = store.all()
        self.assertEqual(
            (row.state, row.told, row.missing, row.ended), ("failed", 160, 160, 1001.0)
        )

    def test_a_recovery_keeps_the_gaps_that_were_written_after_it_looked(self):
        store, writer = self.store(), self.locker()
        _, held = store.begin("c7", "first", "sent", 8000, 1000.0)
        encoded(self.file(), voice(320) + bytes(320))
        opened = os.open
        late = [held]

        def after_the_last_write(path: str | Path, flags: int, mode: int = 0) -> int:
            if late:
                writer.execute("UPDATE recordings SET gaps = '[[160, 160]]'")
                os.close(late.pop())
            return opened(path, flags, mode)

        with mock.patch.object(os, "open", after_the_last_write):
            self.assertEqual(store.recover(), 1)
        (row,) = store.all()
        self.assertEqual(
            (row.state, row.frames, row.gaps, row.dropped),
            ("cut", 320, ((160, 160),), 160),
        )

    def test_a_stretch_without_audio_is_a_closed_file_that_verifies(self):
        store = self.store()
        row = store.end(store.start("c7", "first", "both", 8000, 1000.0), 1000.0, 0)
        assert row is not None
        self.assertEqual((row.state, row.frames, row.gaps), ("closed", 0, ()))
        self.assertEqual(decoded(self.state / "recordings" / "1.flac"), b"")
        self.assertEqual(row.pcm, hashlib.sha256(b"").hexdigest())
        self.assertEqual(store.verify(row), "ok")

    def test_a_file_that_changed_no_longer_verifies(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(16000), bytes(16000))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        self.assertEqual(store.verify(row), "ok")
        path = self.state / "recordings" / "1.flac"
        whole = path.read_bytes()
        path.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
        self.assertEqual(store.verify(row), "file differs")
        path.unlink()
        self.assertEqual(store.verify(row), "missing")

    def test_a_start_without_the_decoder_keeps_a_file_that_it_cannot_measure(self):
        store = self.store()
        self.left_open()
        encoded(self.file(), voice(3200))
        for broken in (
            ("no-such-flac", *recordings.DECODE[1:]),
            ("sh", "-c", "kill -KILL $$"),
            ("sh", "-c", "exit 1"),
        ):
            with (
                self.subTest(decoder=broken),
                mock.patch.object(recordings, "DECODE", broken),
                self.assertLogs(level="ERROR") as logged,
            ):
                self.assertEqual(store.recover(), 0)
                self.assertIn("recording 1 stays open", logged.output[0])
                self.assertTrue(self.file().exists())
                self.assertEqual([row.state for row in store.all()], ["open"])
        store.recover()
        (row,) = store.all()
        self.assertEqual((row.state, row.frames), ("cut", 1600))
        self.assertEqual(store.verify(row), "ok")

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of any mode")
    def test_a_start_keeps_a_file_that_it_cannot_read(self):
        store = self.store()
        self.left_open()
        encoded(self.file(), voice(3200))
        self.file().chmod(0)
        with self.assertLogs(level="ERROR"):
            self.assertEqual(store.recover(), 0)
        self.assertTrue(self.file().exists())
        self.assertEqual([row.state for row in store.all()], ["open"])
        self.file().chmod(0o600)
        store.recover()
        self.assertEqual(
            [(row.state, row.frames) for row in store.all()], [("cut", 1600)]
        )

    def test_a_file_that_cannot_be_decoded_now_is_not_checked(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(3200), bytes(3200))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        missing = ("no-such-flac", *recordings.DECODE[1:])
        with mock.patch.object(recordings, "DECODE", missing):
            self.assertEqual(store.verify(row), "not checked")
        self.assertEqual(store.verify(row), "ok")

    def test_a_file_that_changed_differs_also_when_it_cannot_be_decoded(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(3200), bytes(3200))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        with self.file().open("ab") as file:
            file.write(b"x")
        missing = ("no-such-flac", *recordings.DECODE[1:])
        with mock.patch.object(recordings, "DECODE", missing):
            self.assertEqual(store.verify(row), "file differs")

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of any mode")
    def test_a_file_that_changed_differs_though_it_is_read_only_once(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.exchanged(voice(3200), bytes(3200))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        with self.file().open("ab") as file:
            file.write(b"x")
        opened = os.open

        def once(path: str | Path, flags: int, mode: int = 0o777) -> int:
            file = opened(path, flags, mode)
            if Path(path) == self.file():
                self.file().chmod(0)
            return file

        missing = ("no-such-flac", *recordings.DECODE[1:])
        with (
            mock.patch.object(os, "open", once),
            mock.patch.object(recordings, "DECODE", missing),
        ):
            self.assertEqual(store.verify(row), "file differs")

    def test_a_start_leaves_the_file_of_an_encoder_that_still_writes(self):
        died = subprocess.run(
            [sys.executable, "-c", HOLDS, str(self.state)], check=False
        )
        self.assertEqual(died.returncode, -9)
        store = self.store()
        store.recover()
        self.assertEqual([row.state for row in store.all()], ["open"])
        deadline = time.monotonic() + WAIT
        while store.all()[0].state == "open" and time.monotonic() < deadline:
            time.sleep(0.05)
            store.recover()
        (row,) = store.all()
        self.assertEqual((row.state, row.frames), ("cut", 8000))
        self.assertEqual(decoded(self.file()), voice(16000))
        self.assertEqual(store.verify(row), "ok")

    def test_a_recovery_leaves_a_recording_that_is_still_written(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        self.until(store.all)
        self.assertEqual(store.recover(), 0)
        tape.exchanged(voice(3200), bytes(3200))
        row = store.end(tape, 1002.0, tape.frames)
        assert row is not None
        self.assertEqual((row.state, row.frames), ("closed", 1600))
        self.assertEqual(store.verify(row), "ok")

    def test_a_file_that_is_not_deleted_does_not_stop_the_sweep(self):
        store = self.store()
        for at in (1000.0, 1001.0):
            tape = store.start("c7", "first", "sent", 8000, at)
            tape.exchanged(voice(320), bytes(320))
            row = store.end(tape, at, tape.frames)
            assert row is not None
            store.note(row.id, at)
        self.file(1).unlink()
        self.file(1).mkdir()
        with self.assertLogs(level="ERROR") as logged:
            self.assertEqual(store.sweep(2000.0), 1)
        self.assertIn("1.flac was not deleted", logged.output[0])
        self.assertEqual([row.id for row in store.all()], [1])
        self.assertFalse(self.file(2).exists())
        self.file(1).rmdir()
        self.assertEqual(store.sweep(2000.0), 1)
        self.assertEqual(store.all(), [])

    def test_a_long_drop_is_written_as_silence_piece_by_piece(self):
        late = wrapped("sleep 0.5", "sh")
        self.enterContext(mock.patch.object(recordings, "ENCODE", late))
        self.enterContext(mock.patch.object(recordings, "QUEUE_S", 0.0))
        store = self.store()
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        for _ in range(1000):
            tape.exchanged(b"", bytes(64000))
        row = store.end(tape, 1002.0, tape.frames)
        _, peak = tracemalloc.get_traced_memory()
        assert row is not None
        self.assertEqual(
            (row.state, row.frames, row.dropped), ("closed", 32000000, 32000000)
        )
        self.assertLess(peak, 16000000)

    def test_a_recording_that_a_start_closed_is_kept_from_its_last_write(self):
        store = self.store()
        self.left_open(started=1000.0)
        encoded(self.file(), voice(3200))
        os.utime(self.file(), (1600.0, 1600.0))
        store.recover()
        (row,) = store.all()
        self.assertEqual((row.state, row.ended), ("cut", 1600.0))
        store.sweep(1500.0)
        self.assertTrue(self.file().exists())
        store.sweep(1601.0)
        self.assertFalse(self.file().exists())


if __name__ == "__main__":
    unittest.main()
