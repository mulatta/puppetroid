import contextlib
import fcntl
import hashlib
import json
import logging
import os
import signal
import sqlite3
import subprocess
import threading
import time
from collections import deque
from collections.abc import Generator
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal

from puppetroid.adapter.frames import SAMPLE

from .store import Store

KEEP_DAYS = 30
QUEUE_S = 5.0
SYNC_S = 1.0
CLOSE_S = 10.0
AGAIN_S = 0.2
PIECE = 1 << 16
ENCODER = "flac"
RAW = ("--silent", "--force-raw-format", "--endian=little", "--sign=signed")
ENCODE = (ENCODER, *RAW, "--force", "-5", "--bps=16")
DECODE = (ENCODER, *RAW, "--stdout", "--decode")
STOPPED = "the service stopped while it recorded"
UNTOLD = "the owner gave no final count of the audio that it exchanged"
CHANGED = "the file does not hold what was recorded"

type Sides = Literal["sent", "both"]
type Record = Sides | Literal["off"]
type State = Literal["open", "closed", "cut", "failed"]
type Verdict = Literal["ok", "missing", "file differs", "pcm differs", "not checked"]

log = logging.getLogger(__name__)

ROW = (
    "SELECT id, call, client, sides, rate, started, state, ended, frames, pcm, sha,"
    " size, reason, noted, told, gaps FROM recordings"
)


@dataclass(frozen=True, slots=True)
class Recording:
    id: int
    call: str
    client: str
    sides: Sides
    rate: int
    started: float
    state: State
    ended: float | None = None
    frames: int | None = None
    pcm: str | None = None
    sha: str | None = None
    size: int | None = None
    reason: str | None = None
    noted: float | None = None
    told: int | None = None
    gaps: tuple[tuple[int, int], ...] = ()

    @property
    def dropped(self) -> int:
        return sum(frames for _, frames in self.gaps)

    @property
    def missing(self) -> int | None:
        if self.state == "open" or self.told is None:
            return None
        frames = self.frames or 0
        return None if self.told < frames else self.told - frames

    @property
    def whole(self) -> bool:
        return self.state == "closed" and not self.dropped

    @property
    def condition(self) -> str:
        state = "closed" if self.state == "closed" else f"cut short ({self.reason})"
        dropped = seconds(self.dropped, self.rate)
        missing = self.missing
        lacks = "unknown" if missing is None else f"{seconds(missing, self.rate)} s"
        return f"{state}, {dropped} s dropped, {lacks} missing"


@dataclass(frozen=True, slots=True)
class End:
    at: float | None = None
    told: int | None = None
    reason: str | None = None
    pcm: str | None = None


@dataclass(frozen=True, slots=True)
class Measured:
    frames: int
    pcm: str
    sha: str
    size: int
    sound: bool


def seconds(samples: int, rate: int) -> str:
    return "<0.1" if 0 < 20 * samples < rate else f"{samples / rate:.1f}"


def width(sides: Sides) -> int:
    return SAMPLE * (2 if sides == "both" else 1)


def judged(row: Recording, kept: Measured | None) -> tuple[State, str | None]:
    frames = 0 if kept is None else kept.frames
    if row.told is None:
        why = STOPPED
    elif row.told != frames:
        why = f"the owner exchanged {row.told} samples, and the file holds {frames}"
    elif kept is None or not kept.sound or row.pcm not in (None, kept.pcm):
        why = CHANGED
    else:
        return "closed", None
    return "cut" if frames else "failed", row.reason or why


def _paired(said: bytes, heard: bytes) -> bytes:
    both = bytearray(2 * len(said))
    for at in range(SAMPLE):
        both[at :: 2 * SAMPLE] = said[at::SAMPLE]
        both[SAMPLE + at :: 2 * SAMPLE] = heard[at::SAMPLE]
    return bytes(both)


def _hashed(file: int) -> tuple[str, int]:
    sha, size = hashlib.sha256(), 0
    while piece := os.pread(file, PIECE, size):
        sha.update(piece)
        size += len(piece)
    return sha.hexdigest(), size


def _sync(path: Path) -> None:
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Unmeasured(Exception):
    pass


def _decoded(file: int, sides: Sides) -> tuple[int, str, bool]:
    pcm, decoded = hashlib.sha256(), 0
    try:
        os.lseek(file, 0, os.SEEK_SET)
        with subprocess.Popen(
            [*DECODE, "-"],
            stdin=file,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as decoder:
            assert decoder.stdout is not None
            while piece := decoder.stdout.read(PIECE):
                pcm.update(piece)
                decoded += len(piece)
    except OSError as e:
        raise Unmeasured(f"the decoder: {e.strerror}") from None
    if decoder.returncode < 0:
        raise Unmeasured(f"the decoder: signal {-decoder.returncode}")
    if decoder.returncode and not decoded:
        raise Unmeasured(f"the decoder: exit {decoder.returncode}")
    return decoded // width(sides), pcm.hexdigest(), decoder.returncode == 0


def measured(file: int, sides: Sides) -> Measured | None:
    try:
        sha, size = _hashed(file)
    except OSError as e:
        raise Unmeasured(e.strerror) from None
    if not size:
        return None
    frames, pcm, sound = _decoded(file, sides)
    return Measured(frames, pcm, sha, size, sound)


class Tape:
    def __init__(
        self,
        store: "Recordings",
        call: str,
        client: str,
        sides: Sides,
        rate: int,
        at: float,
    ) -> None:
        self.call = call
        self.sides: Sides = sides
        self.id: int | None = None
        self.error: str | None = None
        self.frames = 0
        self.gaps: list[list[int]] = []
        self.pcm = hashlib.sha256()
        self.hashed = 0
        self.said = ""
        self.end: End | None = None
        self.ended = False
        self.telling = False
        self._both = sides == "both"
        self._width = width(sides)
        self._limit = int(QUEUE_S * rate) * self._width
        self._queue: deque[bytes | int] = deque()
        self._waiting = 0
        self._ready = threading.Condition()
        self._over = False
        self._encoder: subprocess.Popen[bytes] | None = None
        self._held: int | None = None
        self._fed = False
        self._left = False
        self._refused: str | None = None
        self._feeding = threading.Thread(
            target=self._run, args=(store, client, sides, rate, at), daemon=True
        )
        self._feeding.start()

    def exchanged(self, given: bytes, heard: bytes) -> None:
        said = given.ljust(len(heard), b"\0")
        self._write(_paired(said, heard) if self._both else said)

    def _write(self, pcm: bytes) -> None:
        frames = len(pcm) // self._width
        with self._ready:
            if self.error is None:
                if self._waiting + len(pcm) > self._limit:
                    self._drop(frames)
                else:
                    self._queue.append(pcm)
                    self._waiting += len(pcm)
                self._ready.notify()
            self.frames += frames

    def _drop(self, frames: int) -> None:
        if self.gaps and sum(self.gaps[-1]) == self.frames:
            self.gaps[-1][1] += frames
        else:
            self.gaps.append([self.frames, frames])
        if self._queue and isinstance(last := self._queue[-1], int):
            self._queue[-1] = last + frames
        else:
            self._queue.append(frames)

    def _fail(self, reason: str) -> None:
        with self._ready:
            if self.error is None:
                self.error = reason
                self._queue.clear()
                self._waiting = 0
                self._ready.notify()

    def _next(self) -> bytes | int | None:
        with self._ready:
            while not self._queue and not self._over and self.error is None:
                self._ready.wait()
            if self.error is not None or not self._queue:
                return None
            piece = self._queue.popleft()
            if isinstance(piece, bytes):
                self._waiting -= len(piece)
                return piece
            frames = min(piece, PIECE // self._width)
            if piece > frames:
                self._queue.appendleft(piece - frames)
        return frames

    def lost(self) -> list[list[int]]:
        with self._ready:
            return [list(gap) for gap in self.gaps]

    def _run(
        self, store: "Recordings", client: str, sides: Sides, rate: int, at: float
    ) -> None:
        try:
            self._feed(store, client, sides, rate, at)
        finally:
            with self._ready:
                self._fed = True
                if self._left:
                    self.release()

    def _begin(
        self, store: "Recordings", client: str, sides: Sides, rate: int, at: float
    ) -> tuple[int, int] | None:
        while self.error is None:
            try:
                id, held = store.begin(self.call, client, sides, rate, at)
            except (sqlite3.Error, BlockingIOError) as e:
                self._refused = f"disk: {e}"
                time.sleep(AGAIN_S)
            except OSError as e:
                self._fail(f"disk: {e}")
            else:
                self.id, self._held, self._refused = id, held, None
                store.began(id, self)
                return id, held
        return None

    def _feed(
        self, store: "Recordings", client: str, sides: Sides, rate: int, at: float
    ) -> None:
        begun = self._begin(store, client, sides, rate, at)
        if begun is None:
            return
        id, held = begun
        path = store.file(id)
        channels = self._width // SAMPLE
        form = (f"--channels={channels}", f"--sample-rate={rate}")
        # systemd signals each process of a unit, and the encoder inherits this mask.
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
        try:
            encoder = subprocess.Popen(
                [*ENCODE, *form, "-o", str(path), "-"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                bufsize=0,
                umask=0o077,
                pass_fds=(held,),
            )
        except OSError as e:
            self._fail(f"encoder: {e.strerror}")
            return
        assert encoder.stdin is not None and encoder.stderr is not None
        self._encoder = encoder
        synced = time.monotonic()
        silent = known = 0
        try:
            while (piece := self._next()) is not None:
                if isinstance(piece, int):
                    silent += piece
                    if silent > known:
                        known = sum(frames for _, frames in self.lost())
                        store.tell(self)
                    piece = bytes(piece * self._width)
                left = memoryview(piece)
                while left:
                    left = left[encoder.stdin.write(left) :]
                self.pcm.update(piece)
                self.hashed += len(piece) // self._width
                if time.monotonic() - synced >= SYNC_S:
                    _sync(path)
                    synced = time.monotonic()
        except OSError:
            self._fail("encoder: it stopped")
        with contextlib.suppress(OSError):
            encoder.stdin.close()
        with encoder.stderr:
            said = encoder.stderr.read(PIECE)
            while encoder.stderr.read(PIECE):
                pass
        self.said = said.decode(errors="replace").strip()
        if encoder.wait() != 0:
            self._fail("encoder: it stopped")
        _sync(path)

    def stop(self) -> None:
        with self._ready:
            self._over = True
            self._ready.notify()

    def finish(self, timeout: float) -> bool:
        self.stop()
        self._feeding.join(timeout)
        if self._feeding.is_alive():
            late = "disk: it did not take the end of the recording in time"
            self._fail(self._refused or late)
            if self._encoder is not None:
                self._encoder.kill()
            self._feeding.join(timeout)
        with self._ready:
            self._left = not self._fed
            return self._fed

    def release(self) -> None:
        if self._held is not None:
            os.close(self._held)
            self._held = None


class Recordings:
    def __init__(self, store: Store, files: Path) -> None:
        self._store = store
        self._files = files
        self._tapes: dict[int, Tape] = {}

    def file(self, id: int) -> Path:
        return self._files / f"{id}.flac"

    def _holds(self, id: int) -> bool:
        try:
            return self.file(id).stat().st_size > 0
        except FileNotFoundError:
            return False

    def _strays(self) -> dict[int, Path]:
        return {
            int(path.stem): path
            for path in self._files.glob("*.flac")
            if path.stem.isdecimal()
        }

    @contextlib.contextmanager
    def held(self, id: int) -> Generator[int | None]:
        try:
            file = os.open(self.file(id), os.O_RDONLY)
        except FileNotFoundError:
            yield None
            return
        try:
            yield file
        finally:
            os.close(file)

    def _delete(self, file: Path) -> bool:
        try:
            file.unlink(missing_ok=True)
        except OSError as e:
            log.error("%s was not deleted: %s", file.name, e.strerror)
            return False
        return True

    def all(self, call: str | None = None) -> list[Recording]:
        if call is None:
            return _rows(self._store.db)
        return _rows(self._store.db, "WHERE call = ?", call)

    def get(self, id: int) -> Recording | None:
        return _row(self._store.db, id)

    def unnoted(self) -> list[Recording]:
        where = "WHERE noted IS NULL AND sha IS NOT NULL"
        return self._store.do(lambda db: _rows(db, where))

    def note(self, id: int, at: float) -> None:
        self._store.keep(
            f"that the owner has the hashes of recording {id}",
            lambda db: db.execute(
                "UPDATE recordings SET noted = ? WHERE id = ?", (at, id)
            ),
        )

    def begin(
        self, call: str, client: str, sides: Sides, rate: int, at: float
    ) -> tuple[int, int]:
        held: list[int] = []

        def make(db: sqlite3.Connection) -> int:
            id = _add(db, call, client, sides, rate, at)
            if self._holds(id):
                db.execute("DELETE FROM recordings WHERE id = ?", (id,))
                db.execute(
                    "UPDATE sqlite_sequence SET seq = ? WHERE name = 'recordings'",
                    (max(self._strays()),),
                )
                id = _add(db, call, client, sides, rate, at)
            held.append(os.open(self.file(id), os.O_WRONLY | os.O_CREAT, 0o600))
            fcntl.flock(held[0], fcntl.LOCK_EX | fcntl.LOCK_NB)
            return id

        try:
            return self._store.do(make), held[0]
        except BaseException:
            for file in held:
                os.close(file)
            raise

    def began(self, id: int, tape: Tape) -> None:
        self._tapes[id] = tape
        if tape.end or tape.gaps:
            self.tell(tape)

    def tell(self, tape: Tape) -> None:
        if tape.id is not None and not tape.telling:
            tape.telling = True
            self._store.keep(
                f"what is known of recording {tape.id}", partial(_tell, tape=tape)
            )

    def _settle(self, id: int, written: float | None = None) -> Recording | None:
        row = self._store.do(partial(_told, id=id, tape=self._tapes.get(id)))
        if row is None or row.state != "open":
            self._tapes.pop(id, None)
            return None
        with self.held(id) as file:
            kept = None if file is None else measured(file, row.sides)
        settled = _settled(row, kept, written)
        self._store.do(partial(_close, row=settled))
        self._tapes.pop(id, None)
        return settled

    def start(self, call: str, client: str, sides: Sides, rate: int, at: float) -> Tape:
        return Tape(self, call, client, sides, rate, at)

    def end(self, tape: Tape, at: float, told: int | None) -> Recording | None:
        untold = UNTOLD if told is None else None
        tape.end = End(at, told, untold)
        tape.stop()
        self.tell(tape)
        fed = False
        try:
            fed = tape.finish(CLOSE_S)
            pcm = tape.pcm.hexdigest() if tape.hashed == tape.frames else None
            tape.end = End(at, told, tape.error or untold, pcm)
            if tape.id is not None and fed:
                return self._settle(tape.id)
            self.tell(tape)
        except (Unmeasured, OSError, sqlite3.Error) as e:
            tape.error = tape.error or f"disk: {e}"
        finally:
            tape.ended = True
            if fed:
                tape.release()
        return None

    @contextlib.contextmanager
    def _locked(self, id: int) -> Generator[int | None]:
        with self.held(id) as file:
            if file is not None:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield file

    def _reclaim(self, id: int) -> bool:
        try:
            with self._locked(id) as file:
                tape = self._tapes.get(id)
                if tape is not None and not tape.ended:
                    return False
                written = None if file is None else os.fstat(file).st_mtime
                return self._settle(id, written) is not None
        except BlockingIOError:
            return False
        except (Unmeasured, OSError, sqlite3.Error) as e:
            log.error("recording %d stays open: %s", id, e)
            return False

    def recover(self) -> int:
        rows = self._store.do(lambda db: _rows(db, "WHERE state = 'open'"))
        return sum(self._reclaim(row.id) for row in rows)

    def _expired(self, id: int, before: float) -> bool:
        file, opened = self.file(id), False
        try:
            if file.stat().st_mtime >= before:
                return False
            if not os.access(file, os.R_OK):
                file.chmod(0o600)
            with self.held(id) as held:
                opened = True
                if held is not None:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
        except BlockingIOError:
            return False
        except OSError as e:
            if not opened and isinstance(e, FileNotFoundError | PermissionError):
                return True
            log.error("%s is kept, its lock was not checked: %s", file.name, e.strerror)
            return False

    def sweep(self, before: float) -> int:
        swept = 0
        for recording in self._store.do(
            lambda db: _rows(db, "WHERE COALESCE(ended, started) < ?", before)
        ):
            if recording.state == "open" and not self._expired(recording.id, before):
                continue
            if self._delete(self.file(recording.id)):
                swept += self._store.do(partial(_forget, id=recording.id))
                self._tapes.pop(recording.id, None)
        known = {row.id for row in self._store.do(_rows)}
        for id, stray in self._strays().items():
            if id not in known and self._expired(id, before):
                self._delete(stray)
        return swept

    def verify(self, recording: Recording) -> Verdict:
        try:
            with self.held(recording.id) as file:
                return "missing" if file is None else self.compared(recording, file)
        except OSError:
            return "not checked"

    def compared(self, recording: Recording, file: int) -> Verdict:
        try:
            if _hashed(file) != (recording.sha, recording.size):
                return "file differs"
            decoded = _decoded(file, recording.sides)
        except (Unmeasured, OSError):
            return "not checked"
        if decoded[:2] != (recording.frames, recording.pcm):
            return "pcm differs"
        return "ok"


def _rows(db: sqlite3.Connection, where: str = "", *values: object) -> list[Recording]:
    return [
        Recording(*row, gaps=tuple((at, frames) for at, frames in json.loads(gaps)))
        for *row, gaps in db.execute(f"{ROW} {where} ORDER BY id", values)
    ]


def _row(db: sqlite3.Connection, id: int) -> Recording | None:
    return next(iter(_rows(db, "WHERE id = ?", id)), None)


def _add(db: sqlite3.Connection, *row: object) -> int:
    (id,) = db.execute(
        "INSERT INTO recordings (call, client, sides, rate, started, state)"
        " VALUES (?, ?, ?, ?, ?, 'open') RETURNING id",
        row,
    ).fetchone()
    return id


def _tell(db: sqlite3.Connection, tape: Tape) -> None:
    tape.telling = False
    end, gaps = tape.end or End(), json.dumps(tape.lost())
    db.execute(
        "UPDATE recordings SET ended = ?, told = ?, reason = ?, pcm = ?, gaps = ?"
        " WHERE id = ? AND state = 'open'",
        (end.at, end.told, end.reason, end.pcm, gaps, tape.id),
    )


def _told(db: sqlite3.Connection, id: int, tape: Tape | None) -> Recording | None:
    if tape is not None:
        _tell(db, tape)
    return _row(db, id)


def _settled(row: Recording, kept: Measured | None, written: float | None) -> Recording:
    state, reason = judged(row, kept)
    ended = written if row.ended is None else row.ended
    if kept is None or state == "failed":
        return replace(row, state=state, ended=ended, pcm=None, reason=reason, gaps=())
    frames = kept.frames
    return replace(
        row,
        state=state,
        ended=ended,
        frames=frames,
        pcm=kept.pcm,
        sha=kept.sha,
        size=kept.size,
        reason=reason,
        gaps=tuple(
            (at, min(lost, frames - at)) for at, lost in row.gaps if at < frames
        ),
    )


def _close(db: sqlite3.Connection, row: Recording) -> None:
    db.execute(
        "UPDATE recordings SET state = ?, ended = ?, frames = ?, gaps = ?, pcm = ?,"
        " sha = ?, size = ?, reason = ? WHERE id = ?",
        (
            row.state,
            row.ended,
            row.frames,
            json.dumps(row.gaps),
            row.pcm,
            row.sha,
            row.size,
            row.reason,
            row.id,
        ),
    )


def _forget(db: sqlite3.Connection, id: int) -> int:
    return db.execute(
        "DELETE FROM recordings WHERE id = ? AND (sha IS NULL OR noted IS NOT NULL)",
        (id,),
    ).rowcount
