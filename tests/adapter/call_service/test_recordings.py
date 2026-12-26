import asyncio
import hashlib
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest import mock

from aiohttp import ClientWebSocketResponse
from bench import NUMBER, WAIT, Events, FakeLink, Phone, Service
from test_dials import Dialing

from puppetroid.adapter.call_service import recordings
from puppetroid.adapter.call_service.recordings import Record, Recording, Recordings

CHUNK = 320
DAY = 86400


def voice(size: int, start: int = 0) -> bytes:
    return bytes((start + i) % 251 + 1 for i in range(size))


def noise(size: int, seed: int) -> bytes:
    return hashlib.shake_256(seed.to_bytes(4)).digest(size)


def decoded(path: Path) -> bytes:
    ran = subprocess.run(
        [*recordings.DECODE, str(path)], capture_output=True, check=False
    )
    return ran.stdout


def channel(pcm: bytes, index: int) -> bytes:
    side = bytearray(len(pcm) // 2)
    side[0::2] = pcm[2 * index :: 4]
    side[1::2] = pcm[2 * index + 1 :: 4]
    return bytes(side)


class Recorded(Service):
    records: Mapping[str, Record] | None = MappingProxyType({"first": "sent"})

    def file(self, id: int = 1) -> Path:
        return self.state / "recordings" / f"{id}.flac"

    def rows(self) -> list[Recording]:
        assert self.recordings is not None
        return self.recordings.all()

    def noted(self) -> list[dict[str, Any]]:
        return [
            {"ref": record["ref"], "claim": record["claim"]} | record["args"]
            for record in self.recorded.records("op")
            if record["op"] == "call.recording"
        ]

    async def settled(self, count: int = 1) -> list[Recording]:
        async with asyncio.timeout(WAIT):
            while True:
                rows = self.rows()
                if len(rows) >= count and all(
                    row.state == "failed" or row.noted for row in rows
                ):
                    return rows
                await asyncio.sleep(0.01)

    async def passes(
        self, link: FakeLink, ws: ClientWebSocketResponse, chunks: int, seed: int = 0
    ) -> tuple[bytes, bytes]:
        heard, reached = b"", b""
        for at in range(chunks):
            chunk = voice(CHUNK, seed + at)
            heard += chunk
            reached += await link.exchange(chunk)
            self.assertEqual(await self.told(ws), chunk)
        return heard, reached

    async def hangs_up(self, phone: Phone, events: Events, call: str = "c7") -> None:
        phone.call(call, "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")

    def checked(self, row: Recording, pcm: bytes) -> None:
        file = self.file(row.id).read_bytes()
        self.assertEqual(file[:4], b"fLaC")
        self.assertEqual(
            (row.sha, row.size), (hashlib.sha256(file).hexdigest(), len(file))
        )
        self.assertEqual(row.pcm, hashlib.sha256(pcm).hexdigest())
        self.assertEqual(row.frames, len(pcm) // recordings.width(row.sides))


class Sent(Recorded):
    async def test_what_the_client_sent_is_a_file_whose_hashes_the_audit_holds(self):
        phone, events, link, ws = await self.conversing()
        said = voice(CHUNK * 10)
        await ws.send_bytes(said)
        _, reached = await self.passes(link, ws, 5)
        while said not in reached:
            reached += (await self.passes(link, ws, 1))[1]
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(
            (row.call, row.client, row.sides, row.rate, row.state, row.gaps),
            ("c7", "first", "sent", 8000, "closed", ()),
        )
        self.assertEqual((row.started, row.ended), (self.today, self.today))
        self.assertEqual(len(pcm), 2 + len(reached))
        self.assertEqual(pcm.replace(b"\0", b""), said)
        early = reached.index(said) - (pcm.index(said) - 2)
        self.assertIn(early, range(2 * CHUNK + 1))
        self.assertEqual(
            self.noted(),
            [
                {
                    "ref": "recording:1",
                    "claim": "calls",
                    "call": "c7",
                    "event": "closed",
                    "pcm": f"sha256:{row.pcm}",
                    "file": f"sha256:{row.sha}",
                }
            ],
        )
        self.assertEqual(self.file().stat().st_mode & 0o777, 0o600)
        self.assertTrue(
            any(f"{row.pcm}, file sha256:{row.sha}" in line for line in self.logs),
            self.logs,
        )

    async def test_a_time_in_which_the_client_sent_nothing_has_its_length(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 50)
        said = voice(CHUNK * 4)
        await ws.send_bytes(said)
        reached = b""
        while said not in reached:
            reached += (await self.passes(link, ws, 1))[1]
        late = len(reached) // CHUNK
        await self.passes(link, ws, 30)
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(len(pcm), 2 + CHUNK * (50 + late + 30))
        self.assertEqual(pcm[2:].replace(b"\0", b""), said)
        self.assertGreaterEqual(pcm.index(said), 2 + CHUNK * 50)

    async def test_what_the_client_cleared_before_it_left_is_not_recorded(self):
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK * 100))
        _, reached = await self.passes(link, ws, 1)
        while not reached.strip(b"\0"):
            reached += (await self.passes(link, ws, 1))[1]
        await ws.send_json({"type": "clear"})
        while reached[-CHUNK:].strip(b"\0"):
            reached += (await self.passes(link, ws, 1))[1]
        await self.passes(link, ws, 3)
        await self.hangs_up(phone, events)
        await self.settled()
        left = decoded(self.file())[2:].replace(b"\0", b"")
        heard = reached.replace(b"\0", b"")
        self.assertLess(len(left), CHUNK * 100)
        self.assertIn(len(left) - len(heard), range(2 * CHUNK + 1))
        self.assertEqual(left[: len(heard)], heard)

    async def test_no_log_line_and_no_record_holds_the_number_or_audio(self):
        phone, events, link, ws = await self.conversing()
        said = voice(CHUNK)
        await ws.send_bytes(said)
        await self.passes(link, ws, 5)
        await self.hangs_up(phone, events)
        await self.settled()
        written = "\n".join(self.logs) + "\n".join(self.recorded.lines)
        self.assertNotIn(NUMBER, written)
        self.assertNotIn(NUMBER.removeprefix("+"), written)
        database = (self.state / "state.db").read_bytes()
        recording = database[database.index(b"CREATE TABLE recordings") :]
        self.assertNotIn(NUMBER.encode(), recording.split(b"CREATE TABLE")[1])

    async def test_an_audio_that_opens_again_is_a_second_recording(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 3)
        again = await self.first.talk()
        self.addAsyncCleanup(again.close)
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        await self.starts(link, again)
        await self.passes(link, again, 6)
        await self.hangs_up(phone, events)
        rows = await self.settled(2)
        self.assertEqual(
            [(row.call, row.client, row.state, row.frames) for row in rows],
            [("c7", "first", "closed", 1 + 160 * 3), ("c7", "first", "closed", 961)],
        )
        self.assertEqual(
            [note["ref"] for note in self.noted()], ["recording:1", "recording:2"]
        )


class Both(Recorded):
    records = MappingProxyType({"first": "both"})

    async def test_both_sides_are_two_channels_of_one_file(self):
        phone, events, link, ws = await self.conversing()
        said = voice(CHUNK * 6, 100)
        await ws.send_bytes(said)
        heard, reached = await self.passes(link, ws, 12)
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(row.sides, "both")
        self.assertEqual(channel(pcm, 1), b"\x01\x00" + heard)
        mine = channel(pcm, 0)
        self.assertEqual(mine.replace(b"\0", b""), said)
        early = reached.index(said) - (mine.index(said) - 2)
        self.assertIn(early, range(2 * CHUNK + 1))


class Off(Recorded):
    records = MappingProxyType({"first": "off"})

    async def test_a_client_that_is_not_recorded_leaves_no_file_and_no_row(self):
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK))
        await self.passes(link, ws, 5)
        await self.hangs_up(phone, events)
        self.assertEqual(await self.closing(ws), (1000, "ended"))
        await self.desk.rest()
        self.assertEqual(self.rows(), [])
        self.assertEqual(list((self.state / "recordings").iterdir()), [])
        self.assertEqual(self.noted(), [])


class Taken(Recorded):
    takers = frozenset({"second"})
    records = MappingProxyType({"first": "sent", "second": "both"})

    async def test_a_take_ends_one_recording_and_starts_one_of_the_new_holder(self):
        phone, events, link, old = await self.conversing()
        await old.send_bytes(voice(CHUNK, 7))
        await self.passes(link, old, 4)
        new = await self.second.take()
        self.addAsyncCleanup(new.close)
        self.assertEqual(await self.closing(old), (4005, "taken"))
        await self.starts(link, new)
        await new.send_bytes(voice(CHUNK, 9))
        heard, _ = await self.passes(link, new, 8, 50)
        await self.hangs_up(phone, events)
        rows = await self.settled(2)
        self.assertEqual(
            [(row.call, row.client, row.sides, row.state) for row in rows],
            [("c7", "first", "sent", "closed"), ("c7", "second", "both", "closed")],
        )
        first, second = decoded(self.file(1)), decoded(self.file(2))
        self.checked(rows[0], first)
        self.checked(rows[1], second)
        self.assertEqual(first[2:].replace(b"\0", b""), voice(CHUNK, 7))
        self.assertEqual(channel(second, 0).replace(b"\0", b""), voice(CHUNK, 9))
        self.assertEqual(channel(second, 1), b"\x01\x00" + heard)
        self.assertEqual(
            [(note["ref"], note["call"]) for note in self.noted()],
            [("recording:1", "c7"), ("recording:2", "c7")],
        )


class Dialed(Dialing, Recorded):
    loop_factory = None

    async def test_a_dialed_call_is_recorded_from_the_pickup(self):
        link = await self.sounding()
        phone, events, asked, _ = await self.dialing()
        ws = await self.joined(self.first)
        await asyncio.sleep(0.1)
        self.assertEqual(self.rows(), [])
        self.shows(phone, asked, "active")
        await events.until("active")
        await self.starts(link, ws)
        await ws.send_bytes(voice(CHUNK, 3))
        await self.passes(link, ws, 4)
        self.shows(phone, asked, "ended", cause="remote", ms=9)
        await events.until("ended")
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual((row.call, row.client, row.frames), ("c9", "first", 641))
        self.assertEqual(pcm[2:].replace(b"\0", b""), voice(CHUNK, 3))


def wrapped(script: str, *words: str) -> tuple[str, ...]:
    return ("sh", "-c", f'{script}; exec "$@"', *words, *recordings.ENCODE)


class Faults(Recorded):
    async def test_a_disk_that_takes_no_more_cuts_the_recording_and_not_the_call(self):
        limited = wrapped("ulimit -f 64", "sh")
        self.enterContext(mock.patch.object(recordings, "ENCODE", limited))
        phone, events, link, ws = await self.conversing()
        said = b"".join(noise(1600, at) for at in range(100))
        reached = b""
        for at in range(100):
            await ws.send_bytes(noise(1600, at))
            reached += await link.exchange(bytes(1600))
            await self.told(ws)
            await asyncio.sleep(0.01)
        while len(reached.replace(b"\0", b"")) < len(said) - 3200:
            reached += await link.exchange(bytes(1600))
            await self.told(ws)
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        self.assertEqual((row.state, row.reason), ("cut", "encoder: it stopped"))
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertLess(self.file().stat().st_size, 70000)
        self.assertIn(pcm.strip(b"\0"), said)
        self.assertEqual([note["file"] for note in self.noted()], [f"sha256:{row.sha}"])
        self.assertTrue(any("cut short" in line for line in self.logs), self.logs)

    async def test_a_store_that_takes_no_row_leaves_the_call_alone(self):
        def full(*args: object) -> int:
            raise sqlite3.OperationalError("database or disk is full")

        self.enterContext(mock.patch.object(Recordings, "begin", full))
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK * 3))
        _, reached = await self.passes(link, ws, 20)
        self.assertIn(voice(CHUNK * 3), reached)
        await self.hangs_up(phone, events)
        self.assertEqual(await self.closing(ws), (1000, "ended"))
        await self.desk.rest()
        self.assertEqual(self.rows(), [])
        self.assertTrue(
            any("database or disk is full" in line for line in self.logs), self.logs
        )

    async def test_a_slow_disk_drops_audio_from_the_file_and_not_from_the_call(self):
        pid = self.state / "encoder.pid"
        told = wrapped('echo $$ > "$0"', str(pid))
        self.enterContext(mock.patch.object(recordings, "ENCODE", told))
        self.enterContext(mock.patch.object(recordings, "QUEUE_S", 1.0))
        phone, events, link, ws = await self.conversing()
        async with asyncio.timeout(WAIT):
            while not pid.exists() or not pid.read_text().strip():
                await asyncio.sleep(0.01)
        encoder = int(pid.read_text())
        os.kill(encoder, signal.SIGSTOP)
        self.addCleanup(subprocess.run, ["kill", "-CONT", str(encoder)], stderr=-3)
        said, reached = b"", b""
        for at in range(100):
            chunk = noise(1600, at)
            said += chunk
            await ws.send_bytes(chunk)
            async with asyncio.timeout(1):
                reached += await link.exchange(bytes(1600))
                self.assertEqual(await self.told(ws), bytes(1600))
        os.kill(encoder, signal.SIGCONT)
        async with asyncio.timeout(WAIT):
            while len(reached.replace(b"\0", b"")) < len(said) - 3200:
                reached += await link.exchange(bytes(1600))
                await self.told(ws)
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(row.state, "closed")
        self.assertEqual(len(pcm), 2 + len(reached))
        self.assertGreater(row.dropped, 8000)
        kept, at = b"", 0
        for start, frames in row.gaps:
            self.assertEqual(pcm[2 * start : 2 * (start + frames)], bytes(2 * frames))
            kept += pcm[at : 2 * start]
            at = 2 * (start + frames)
        kept += pcm[at:]
        self.assertEqual(len(kept), len(pcm) - 2 * row.dropped)
        self.assertGreater(len(kept.strip(b"\0")), 16000)
        self.assertIn(kept.strip(b"\0"), said)
        self.assertNotIn(said[-1600:], pcm)

    async def test_an_encoder_that_dies_cuts_the_recording_and_not_the_call(self):
        dying = ("timeout", "--signal=KILL", "0.5", *recordings.ENCODE)
        self.enterContext(mock.patch.object(recordings, "ENCODE", dying))
        phone, events, link, ws = await self.conversing()
        said = b"".join(noise(1600, at) for at in range(80))
        for at in range(80):
            await ws.send_bytes(noise(1600, at))
            await link.exchange(bytes(1600))
            await self.told(ws)
            await asyncio.sleep(0.01)
        _, reached = await self.passes(link, ws, 5)
        self.assertTrue(reached.strip(b"\0"))
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        self.assertEqual((row.state, row.reason), ("cut", "encoder: it stopped"))
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertLess(len(pcm), len(said))
        self.assertIn(pcm.strip(b"\0"), said)
        self.assertEqual([note["file"] for note in self.noted()], [f"sha256:{row.sha}"])

    async def test_a_missing_encoder_fails_the_recording_and_not_the_call(self):
        missing = ("no-such-flac", *recordings.ENCODE[1:])
        self.enterContext(mock.patch.object(recordings, "ENCODE", missing))
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK * 3))
        _, reached = await self.passes(link, ws, 20)
        self.assertIn(voice(CHUNK * 3), reached)
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        self.assertEqual(
            (row.state, row.reason),
            ("failed", "encoder: No such file or directory"),
        )
        self.assertFalse(self.file().exists())

    async def test_the_owner_that_was_away_gets_the_hashes_when_it_is_back(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        owner = self.desk._owner
        self.desk._owner = None
        await self.hangs_up(phone, events)
        async with asyncio.timeout(WAIT):
            while not self.rows() or self.rows()[0].state != "closed":
                await asyncio.sleep(0.01)
        await self.desk.rest()
        self.assertEqual(self.noted(), [])
        self.desk._owner = owner
        self.lose_the_owner()
        (row,) = await self.settled()
        self.assertEqual([note["pcm"] for note in self.noted()], [f"sha256:{row.pcm}"])


class Kept(Recorded):
    keep_s = 30 * DAY

    async def test_a_recording_is_deleted_once_it_is_older_than_the_retention(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        await self.hangs_up(phone, events)
        await self.settled()
        self.today += 30 * DAY - 1
        await self.desk.tend()
        self.assertEqual((len(self.rows()), self.file().exists()), (1, True))
        self.today += 2
        await self.desk.tend()
        self.assertEqual((self.rows(), self.file().exists()), ([], False))
        self.assertTrue(any("deleted 1 recordings" in line for line in self.logs))

    async def test_the_sweep_leaves_a_recording_that_is_still_written(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        self.today += 31 * DAY
        await self.desk.tend()
        (row,) = self.rows()
        self.assertEqual(row.state, "open")
        await self.passes(link, ws, 5)
        self.today -= 31 * DAY
        await self.hangs_up(phone, events)
        (row,) = await self.settled()
        self.checked(row, decoded(self.file()))
        self.assertEqual((row.state, row.frames), ("closed", 1 + 160 * 10))


DIES = """
import os, signal, sys, time
from pathlib import Path
from puppetroid.adapter.call_service.recordings import Recordings
state = Path(sys.argv[1])
store = Recordings(state / "state.db", state / "recordings")
tape = store.start("c7", "first", "sent", 8000, 1000.0)
for at in range(250):
    tape.sent(bytes((at + i) % 251 + 1 for i in range(1600)))
    tape.heard(bytes(1600))
    time.sleep(0.004)
time.sleep(0.2)
os.kill(os.getpid(), signal.SIGKILL)
"""


class Restart(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def store(self) -> Recordings:
        store = Recordings(self.state / "state.db", self.state / "recordings")
        self.addCleanup(store.close)
        return store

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
        self.assertEqual(
            (row.state, row.reason, row.ended, row.noted),
            ("cut", "the service stopped while it recorded", None, None),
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

    def test_a_start_fails_a_row_without_a_file_and_deletes_a_file_without_a_row(self):
        store = self.store()
        store.begin("c7", "first", "sent", 8000, 1000.0)
        store.begin("c7", "first", "sent", 8000, 1001.0)
        empty, stray = (
            self.state / "recordings" / name for name in ("2.flac", "9.flac")
        )
        empty.write_bytes(b"fLaC")
        stray.write_bytes(b"fLaC")
        self.assertEqual(store.recover(), 2)
        self.assertEqual(
            [(row.state, row.reason, row.sha) for row in store.all()],
            [("failed", recordings.STOPPED, None)] * 2,
        )
        self.assertFalse(empty.exists() or stray.exists())
        self.assertEqual(store.unnoted(), [])

    def test_a_stretch_without_audio_is_a_closed_file_that_verifies(self):
        store = self.store()
        row = store.end(store.start("c7", "first", "both", 8000, 1000.0), 1000.0)
        assert row is not None
        self.assertEqual((row.state, row.frames, row.gaps), ("closed", 0, ()))
        self.assertEqual(decoded(self.state / "recordings" / "1.flac"), b"")
        self.assertEqual(row.pcm, hashlib.sha256(b"").hexdigest())
        self.assertEqual(store.verify(row), "ok")

    def test_a_file_that_changed_no_longer_verifies(self):
        store = self.store()
        tape = store.start("c7", "first", "sent", 8000, 1000.0)
        tape.heard(voice(16000))
        row = store.end(tape, 1002.0)
        assert row is not None
        self.assertEqual(store.verify(row), "ok")
        path = self.state / "recordings" / "1.flac"
        whole = path.read_bytes()
        path.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
        self.assertEqual(store.verify(row), "file differs")
        path.unlink()
        self.assertEqual(store.verify(row), "missing")
