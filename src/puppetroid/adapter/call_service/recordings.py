import contextlib
import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from puppetroid.adapter.frames import SAMPLE

KEEP_DAYS = 30
QUEUE_S = 5.0
SYNC_S = 1.0
CLOSE_S = 10.0
PIECE = 1 << 16
ENCODER = "flac"
RAW = ("--silent", "--force-raw-format", "--endian=little", "--sign=signed")
ENCODE = (ENCODER, *RAW, "-5", "--bps=16")
DECODE = (ENCODER, *RAW, "--stdout", "--decode")
STOPPED = "the service stopped while it recorded"

type Sides = Literal["sent", "both"]
type Record = Sides | Literal["off"]
type State = Literal["open", "closed", "cut", "failed"]
type Verdict = Literal["ok", "missing", "file differs", "pcm differs"]

ROW = (
    "SELECT id, call, client, sides, rate, started, state, ended, frames, pcm, sha,"
    " size, reason, noted, gaps FROM recordings"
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
    gaps: tuple[tuple[int, int], ...] = ()

    @property
    def dropped(self) -> int:
        return sum(frames for _, frames in self.gaps)


@dataclass(frozen=True, slots=True)
class Hashed:
    id: int
    call: str
    pcm: str
    sha: str


@dataclass(frozen=True, slots=True)
class Measured:
    frames: int
    pcm: str
    sha: str
    size: int


def width(sides: Sides) -> int:
    return SAMPLE * (2 if sides == "both" else 1)


def _paired(said: bytes, heard: bytes) -> bytes:
    both = bytearray(2 * len(said))
    for at in range(SAMPLE):
        both[at :: 2 * SAMPLE] = said[at::SAMPLE]
        both[SAMPLE + at :: 2 * SAMPLE] = heard[at::SAMPLE]
    return bytes(both)


def _hashed(path: Path) -> tuple[str, int]:
    sha, size = hashlib.sha256(), 0
    with open(path, "rb") as file:
        while piece := file.read(PIECE):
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


def measured(path: Path, sides: Sides) -> Measured | None:
    pcm, decoded = hashlib.sha256(), 0
    try:
        sha, size = _hashed(path)
        with subprocess.Popen(
            [*DECODE, str(path)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        ) as decoder:
            assert decoder.stdout is not None
            while piece := decoder.stdout.read(PIECE):
                pcm.update(piece)
                decoded += len(piece)
    except OSError:
        return None
    if decoded < width(sides):
        return None
    return Measured(decoded // width(sides), pcm.hexdigest(), sha, size)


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
        self.said = ""
        self._both = sides == "both"
        self._width = width(sides)
        self._limit = int(QUEUE_S * rate) * self._width
        self._unplayed = bytearray()
        self._queue: deque[bytes | int] = deque()
        self._waiting = 0
        self._ready = threading.Condition()
        self._over = False
        self._encoder: subprocess.Popen[bytes] | None = None
        self._feeding = threading.Thread(
            target=self._feed, args=(store, client, sides, rate, at), daemon=True
        )
        self._feeding.start()

    def sent(self, samples: bytes) -> None:
        self._unplayed += samples

    def cleared(self) -> None:
        self._unplayed.clear()

    def heard(self, samples: bytes) -> None:
        size = len(samples)
        said = bytes(self._unplayed[:size])
        del self._unplayed[:size]
        said += bytes(size - len(said))
        self._write(_paired(said, samples) if self._both else said)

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

    def _next(self) -> bytes | None:
        with self._ready:
            while not self._queue and not self._over and self.error is None:
                self._ready.wait()
            if self.error is not None or not self._queue:
                return None
            piece = self._queue.popleft()
            if isinstance(piece, int):
                return bytes(piece * self._width)
            self._waiting -= len(piece)
            return piece

    def _feed(
        self, store: "Recordings", client: str, sides: Sides, rate: int, at: float
    ) -> None:
        try:
            self.id = store.begin(self.call, client, sides, rate, at)
        except sqlite3.Error as e:
            self._fail(f"disk: {e}")
            return
        path = store.file(self.id)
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
            )
        except OSError as e:
            self._fail(f"encoder: {e.strerror}")
            return
        assert encoder.stdin is not None and encoder.stderr is not None
        self._encoder = encoder
        synced = time.monotonic()
        try:
            while (piece := self._next()) is not None:
                left = memoryview(piece)
                while left:
                    left = left[encoder.stdin.write(left) :]
                self.pcm.update(piece)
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

    def finish(self, timeout: float) -> bool:
        with self._ready:
            self._over = True
            self._ready.notify()
        self._feeding.join(timeout)
        if self._feeding.is_alive():
            self._fail("disk: it did not take the end of the recording in time")
            if self._encoder is not None:
                self._encoder.kill()
            self._feeding.join(timeout)
        return not self._feeding.is_alive()


class Recordings:
    def __init__(self, path: Path, files: Path) -> None:
        self._db = sqlite3.connect(path, autocommit=True, check_same_thread=False)
        self._lock = threading.Lock()
        self._files = files
        files.mkdir(mode=0o700, exist_ok=True)
        self._run(
            "CREATE TABLE IF NOT EXISTS recordings ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, call TEXT NOT NULL,"
            " client TEXT NOT NULL, sides TEXT NOT NULL, rate INTEGER NOT NULL,"
            " started REAL NOT NULL, state TEXT NOT NULL, ended REAL, frames INTEGER,"
            " gaps TEXT NOT NULL DEFAULT '[]', pcm TEXT, sha TEXT, size INTEGER,"
            " reason TEXT, noted REAL)"
        )

    def _run(self, sql: str, *values: object) -> list[Any]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def _rows(self, where: str = "", *values: object) -> list[Recording]:
        return [
            Recording(*row[:-1], gaps=tuple((at, frames) for at, frames in gaps))
            for row in self._run(f"{ROW} {where} ORDER BY id", *values)
            for gaps in [json.loads(row[-1])]
        ]

    def file(self, id: int) -> Path:
        return self._files / f"{id}.flac"

    def all(self, call: str | None = None) -> list[Recording]:
        if call is None:
            return self._rows()
        return self._rows("WHERE call = ?", call)

    def get(self, id: int) -> Recording | None:
        return next(iter(self._rows("WHERE id = ?", id)), None)

    def unnoted(self) -> list[Hashed]:
        return [
            Hashed(*row)
            for row in self._run(
                "SELECT id, call, pcm, sha FROM recordings"
                " WHERE noted IS NULL AND sha IS NOT NULL ORDER BY id"
            )
        ]

    def note(self, id: int, at: float) -> None:
        self._run("UPDATE recordings SET noted = ? WHERE id = ?", at, id)

    def begin(self, call: str, client: str, sides: Sides, rate: int, at: float) -> int:
        ((id,),) = self._run(
            "INSERT INTO recordings (call, client, sides, rate, started, state)"
            " VALUES (?, ?, ?, ?, ?, 'open') RETURNING id",
            call,
            client,
            sides,
            rate,
            at,
        )
        return id

    def _settle(
        self,
        id: int,
        state: State,
        ended: float | None,
        gaps: list[list[int]],
        kept: Measured | None,
        reason: str | None,
    ) -> None:
        frames, pcm, sha, size = (
            (None,) * 4
            if kept is None
            else (kept.frames, kept.pcm, kept.sha, kept.size)
        )
        self._run(
            "UPDATE recordings SET state = ?, ended = ?, frames = ?, gaps = ?,"
            " pcm = ?, sha = ?, size = ?, reason = ? WHERE id = ?",
            state,
            ended,
            frames,
            json.dumps(gaps),
            pcm,
            sha,
            size,
            reason,
            id,
        )

    def _salvage(
        self,
        id: int,
        sides: Sides,
        ended: float | None,
        gaps: list[list[int]],
        reason: str,
    ) -> None:
        kept = measured(self.file(id), sides)
        if kept is None:
            self.file(id).unlink(missing_ok=True)
            self._settle(id, "failed", ended, [], None, reason)
            return
        within = [[at, min(frames, kept.frames - at)] for at, frames in gaps]
        within = [gap for gap in within if gap[1] > 0]
        self._settle(id, "cut", ended, within, kept, reason)

    def start(self, call: str, client: str, sides: Sides, rate: int, at: float) -> Tape:
        return Tape(self, call, client, sides, rate, at)

    def end(self, tape: Tape, at: float) -> Recording | None:
        if not tape.finish(CLOSE_S) or tape.id is None:
            return None
        try:
            if tape.error is not None:
                raise OSError(tape.error)
            sha, size = _hashed(self.file(tape.id))
        except OSError as e:
            self._salvage(
                tape.id, tape.sides, at, tape.gaps, tape.error or f"disk: {e}"
            )
        else:
            kept = Measured(tape.frames, tape.pcm.hexdigest(), sha, size)
            self._settle(tape.id, "closed", at, tape.gaps, kept, None)
        return self.get(tape.id)

    def recover(self) -> int:
        unfinished = self._rows("WHERE state = 'open'")
        for recording in unfinished:
            self._salvage(recording.id, recording.sides, None, [], STOPPED)
        known = {self.file(recording.id) for recording in self._rows()}
        for stray in set(self._files.glob("*.flac")) - known:
            stray.unlink()
        return len(unfinished)

    def sweep(self, before: float) -> int:
        old = self._rows(
            "WHERE state != 'open' AND COALESCE(ended, started) < ?", before
        )
        for recording in old:
            self.file(recording.id).unlink(missing_ok=True)
            self._run("DELETE FROM recordings WHERE id = ?", recording.id)
        return len(old)

    def verify(self, recording: Recording) -> Verdict:
        try:
            file = _hashed(self.file(recording.id))
        except OSError:
            return "missing"
        if file != (recording.sha, recording.size):
            return "file differs"
        kept = measured(self.file(recording.id), recording.sides)
        if kept is None or (kept.pcm, kept.frames) != (recording.pcm, recording.frames):
            return "pcm differs"
        return "ok"

    def close(self) -> None:
        with self._lock:
            self._db.close()
