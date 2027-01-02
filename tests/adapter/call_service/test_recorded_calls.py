import asyncio
import contextlib
import errno
import hashlib
import os
import signal
import sqlite3
import subprocess
import threading
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest import mock

import bench
from aiohttp import ClientWebSocketResponse, web
from bench import NUMBER, RATE, WAIT, Events, FakeLink, Phone, Service, error
from test_dials import Dialing
from test_recordings import CHUNK, channel, decoded, encoded, noise, voice, wrapped

from puppetroid import audio
from puppetroid import socket as owner_socket
from puppetroid.adapter import calls
from puppetroid.adapter import frames as wire
from puppetroid.adapter.call_service import desk, recordings, talk
from puppetroid.adapter.call_service.call import View
from puppetroid.adapter.call_service.recordings import Record, Recording, Recordings
from puppetroid.adapter.frames import Audio, Carried, Frame, Given, Start

DAY = 86400


class Recorded(Service):
    records: Mapping[str, Record] | None = MappingProxyType({"first": "sent"})

    def file(self, id: int = 1) -> Path:
        return self.state / "recordings" / f"{id}.flac"

    def rows(self) -> list[Recording]:
        assert self.recordings is not None
        return self.recordings.all()

    def opened_with(self) -> list[dict[str, Any]]:
        return [
            record["args"]
            for record in self.recorded.records("op")
            if record["op"] == "call.audio"
        ]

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

    async def other_party_ends(
        self, phone: Phone, events: Events, call: str = "c7"
    ) -> None:
        phone.call(call, "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")

    async def waits_at_the_owner(self) -> None:
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        speaking = line.live.call.talk
        assert speaking is not None and speaking.unsent is not None
        async with asyncio.timeout(WAIT):
            while not speaking.unsent.waiting:
                await asyncio.sleep(0.005)

    def failed_write(self) -> asyncio.Event:
        play = calls.CallAudio.play
        broke = asyncio.Event()

        async def plays(audio: calls.CallAudio, samples: bytes) -> None:
            try:
                await play(audio, samples)
            except ConnectionError:
                broke.set()
                raise

        self.enterContext(mock.patch.object(calls.CallAudio, "play", plays))
        return broke

    async def speaks_until(
        self, broke: asyncio.Event, ws: ClientWebSocketResponse
    ) -> None:
        async with asyncio.timeout(WAIT):
            while not broke.is_set():
                await ws.send_bytes(voice(CHUNK))
                await asyncio.sleep(0.005)

    def handlers(self) -> list[asyncio.Task[Any] | None]:
        run = talk.Talk.run
        running: list[asyncio.Task[Any] | None] = []

        async def known(talk: talk.Talk, held: View) -> talk.Close | None:
            running.append(asyncio.current_task())
            return await run(talk, held)

        self.enterContext(mock.patch.object(talk.Talk, "run", known))
        return running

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
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(
            (row.call, row.client, row.sides, row.rate, row.state, row.gaps),
            ("c7", "first", "sent", 8000, "closed", ()),
        )
        self.assertEqual((row.started, row.ended), (self.today, self.today))
        self.assertIn(said, reached)
        self.assertEqual(pcm[2:], reached)
        self.assertEqual(self.opened_with(), [{"call": "c7", "given": True}])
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
                    "state": "closed",
                    "dropped": 0,
                    "missing": 0,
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
        await self.other_party_ends(phone, events)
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
        reached += (await self.passes(link, ws, 3))[1]
        await self.other_party_ends(phone, events)
        await self.settled()
        self.assertLess(len(reached.replace(b"\0", b"")), CHUNK * 100)
        self.assertEqual(decoded(self.file())[2:], reached)

    async def test_what_the_client_cleared_while_a_chunk_was_on_its_way_is_not_recorded(
        self,
    ):
        read = calls.CallAudio.read
        held, arrived, passed = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def waits(audio: calls.CallAudio) -> Frame | None:
            frame = await read(audio)
            if held.is_set() and isinstance(frame, Audio):
                arrived.set()
                await passed.wait()
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", waits))
        phone, events, link, ws = await self.conversing()
        held.set()
        reached = await link.exchange(bytes(CHUNK))
        await asyncio.wait_for(arrived.wait(), WAIT)
        await ws.send_bytes(voice(CHUNK))
        await self.waits_at_the_owner()
        passed.set()
        self.assertEqual(await self.told(ws), bytes(CHUNK))
        await ws.send_json({"type": "clear"})
        await ws.send_json({"type": "mark", "name": "cleared"})
        self.assertEqual(await self.told(ws), {"type": "mark", "name": "cleared"})
        reached += (await self.passes(link, ws, 1))[1]
        await self.other_party_ends(phone, events)
        await self.settled()
        self.assertEqual(reached, bytes(CHUNK * 2))
        self.assertEqual(decoded(self.file())[2:], reached)

    async def test_a_client_that_reads_slowly_does_not_move_what_it_sent(self):
        phone, events, link, ws = await self.conversing()
        read = asyncio.Event()
        passed = web.WebSocketResponse.send_bytes

        async def waits(socket: web.WebSocketResponse, samples: bytes) -> None:
            await read.wait()
            await passed(socket, samples)

        with mock.patch.object(web.WebSocketResponse, "send_bytes", waits):
            reached = b"".join([await link.exchange(bytes(CHUNK)) for _ in range(6)])
            await ws.send_bytes(voice(CHUNK * 5))
            await self.waits_at_the_owner()
            read.set()
            await ws.send_json({"type": "clear"})
            await ws.send_json({"type": "mark", "name": "cleared"})
            while await self.told(ws) != {"type": "mark", "name": "cleared"}:
                pass
        reached += (await self.passes(link, ws, 3))[1]
        await self.other_party_ends(phone, events)
        await self.settled()
        self.assertEqual(reached, bytes(CHUNK * 9))
        self.assertEqual(decoded(self.file())[2:], reached)

    async def test_a_websocket_that_is_cancelled_twice_closes_its_recording(self):
        running = self.handlers()
        _, _, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        (handler,) = running
        assert handler is not None
        handler.cancel()
        await asyncio.sleep(0)
        handler.cancel()
        await asyncio.wait_for(self.desk.rest(), WAIT)
        (row,) = self.rows()
        self.assertEqual((row.state, row.frames), ("closed", 1 + 160 * 5))

    async def test_no_log_line_and_no_record_holds_the_number_or_audio(self):
        phone, events, link, ws = await self.conversing()
        said = voice(CHUNK)
        await ws.send_bytes(said)
        await self.passes(link, ws, 5)
        await self.other_party_ends(phone, events)
        await self.settled()
        written = "\n".join(self.logs) + "\n".join(self.recorded.lines)
        self.assertNotIn(NUMBER, written)
        self.assertNotIn(NUMBER.removeprefix("+"), written)
        rows = self.store.db.execute("SELECT * FROM recordings").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertNotIn(NUMBER.removeprefix("+"), str(rows))

    async def test_an_audio_that_opens_again_is_a_second_recording(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 3)
        again = await self.first.talk()
        self.addAsyncCleanup(again.close)
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        await self.starts(link, again)
        await self.passes(link, again, 6)
        await self.other_party_ends(phone, events)
        rows = await self.settled(2)
        self.assertEqual(
            [(row.call, row.client, row.state, row.frames) for row in rows],
            [("c7", "first", "closed", 1 + 160 * 3), ("c7", "first", "closed", 961)],
        )
        self.assertEqual(
            [note["ref"] for note in self.noted()], ["recording:1", "recording:2"]
        )


class Tail(Recorded):
    takers = frozenset({"second"})

    async def unread(
        self,
    ) -> tuple[Phone, Events, FakeLink, ClientWebSocketResponse, bytes, asyncio.Event]:
        read = calls.CallAudio.read
        given, held, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.addCleanup(release.set)

        async def holds_one(audio: calls.CallAudio) -> Frame | None:
            frame = await read(audio)
            if isinstance(frame, Given):
                given.set()
            elif isinstance(frame, Audio) and given.is_set() and not held.is_set():
                held.set()
                await release.wait()
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", holds_one))
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK))
        played = b""
        async with asyncio.timeout(WAIT):
            while not played.endswith(voice(CHUNK)):
                played += await link.exchange(bytes(CHUNK))
                await asyncio.sleep(0.001)
        await asyncio.wait_for(held.wait(), WAIT)
        return phone, events, link, ws, played, release

    async def test_what_the_phone_got_just_before_a_take_is_in_the_file(self):
        _, _, _, ws, played, release = await self.unread()
        taking = asyncio.create_task(self.second.take())
        await self.opened_to(0)
        release.set()
        self.addAsyncCleanup((await taking).close)
        self.assertEqual(await self.closing(ws), (4005, "taken"))
        (row,) = await self.settled()
        self.assertEqual(decoded(self.file())[2:], played)
        self.assertEqual((row.state, row.missing), ("closed", 0))
        self.assertEqual(row.told, 1 + len(played) // 2)

    async def test_what_the_phone_got_is_in_the_file_of_a_client_that_speaks_on(self):
        broke = self.failed_write()
        phone, _, link, ws, played, release = await self.unread()
        played += await link.exchange(bytes(CHUNK))
        link.drop()
        await self.speaks_until(broke, ws)
        release.set()
        await self.hangs_up(phone)
        (row,) = await self.settled()
        self.assertEqual(decoded(self.file())[2:], played)
        self.assertEqual(
            (row.state, row.told, row.missing), ("closed", 1 + len(played) // 2, 0)
        )

    async def cut(self, name: str) -> None:
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.2))
        self.enterContext(mock.patch.object(bench, "WAIT", 8))
        phone, events, link, ws, played, _ = await self.unread()
        match name:
            case "take":
                self.addAsyncCleanup((await self.second.take()).close)
            case "end":
                await self.other_party_ends(phone, events)
            case "drop":
                link.drop()
                await self.settle(phone, "end")
                phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        await self.closing(ws)
        (row,) = await self.settled()
        self.assertEqual(
            (row.state, row.told, row.missing, row.reason),
            ("cut", None, None, recordings.UNTOLD),
        )
        self.assertEqual(row.frames, 1 + (len(played) - CHUNK) // 2)

    async def test_a_tail_that_was_not_read_before_a_take_is_cut_and_not_closed(self):
        await self.cut("take")

    async def test_a_tail_that_was_not_read_before_the_end_is_cut_and_not_closed(self):
        await self.cut("end")

    async def test_a_tail_that_was_not_read_before_a_drop_is_cut_and_not_closed(self):
        await self.cut("drop")

    async def test_a_client_that_stopped_reading_has_all_that_the_phone_got(self):
        self.enterContext(mock.patch.object(bench, "WAIT", 8))
        _, _, link, ws = await self.conversing()
        never = asyncio.Event()
        self.addCleanup(never.set)

        async def blocked(self: web.WebSocketResponse, samples: bytes) -> None:
            await never.wait()

        self.enterContext(
            mock.patch.object(web.WebSocketResponse, "send_bytes", blocked)
        )
        second = RATE * 2
        said = voice(second * 7)
        await ws.send_bytes(said)
        played = b""
        async with asyncio.timeout(WAIT):
            while len(played.replace(b"\0", b"")) < len(said):
                played += await link.exchange(bytes(second))
                await asyncio.sleep(0.01)
        self.assertEqual(await self.closing(ws), (4004, "too_slow"))
        (row,) = await self.settled()
        self.assertEqual(decoded(self.file())[2:], played)
        self.assertEqual((row.state, row.missing, row.gaps), ("closed", 0, ()))


class Count(Recorded):
    def owner_sends(self, *sent: Frame) -> None:
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        speaking = line.live.call.talk
        assert speaking is not None and speaking.end is not None
        for frame in sent:
            speaking.end.send(frame)

    async def untold(self, frames: int) -> None:
        (row,) = await self.settled()
        self.assertEqual(
            (row.state, row.frames, row.told, row.missing, row.reason),
            ("cut", frames, None, None, recordings.UNTOLD),
        )

    async def test_a_count_with_audio_behind_it_is_not_the_count(self):
        phone, events, link, ws = await self.conversing()
        self.owner_sends(Carried(161))
        await self.passes(link, ws, 1)
        with mock.patch.object(audio.Talk, "sum"):
            await self.other_party_ends(phone, events)
        await self.untold(161)

    async def test_a_count_with_audio_behind_it_that_was_not_read_is_not_the_count(
        self,
    ):
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.1))
        read = calls.CallAudio.read
        never, arrived = asyncio.Event(), asyncio.Event()
        counted: list[Frame] = []

        async def stands(audio: calls.CallAudio) -> Frame | None:
            frame = await read(audio)
            if counted:
                arrived.set()
                await never.wait()
            if isinstance(frame, Carried):
                counted.append(frame)
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", stands))
        _, _, link, ws = await self.conversing()
        self.owner_sends(Carried(1))
        await link.exchange(voice(CHUNK))
        await asyncio.wait_for(arrived.wait(), WAIT)
        await ws.close()
        await self.untold(1)

    async def two_counts(self, first: int) -> None:
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 3)
        self.owner_sends(Carried(first))
        await self.other_party_ends(phone, events)
        await self.untold(481)

    async def test_two_counts_that_differ_are_no_count(self):
        await self.two_counts(641)

    async def test_two_counts_that_agree_are_no_count(self):
        await self.two_counts(481)

    async def test_a_count_of_two_stretches_is_the_count_of_neither(self):
        phone, events, link, ws = await self.conversing()
        self.owner_sends(Start(RATE))
        await self.told(ws)
        await self.passes(link, ws, 2)
        await self.other_party_ends(phone, events)
        rows = await self.settled(2)
        self.assertEqual(
            [(row.state, row.frames, row.told, row.missing) for row in rows],
            [("cut", 1, None, None), ("cut", 320, None, None)],
        )

    async def breaks_after_the_count(self) -> Recording:
        broke = self.failed_write()
        read = calls.CallAudio.read
        counted: list[Frame] = []

        async def stands(audio: calls.CallAudio) -> Frame | None:
            if counted:
                await broke.wait()
            frame = await read(audio)
            if isinstance(frame, Carried):
                counted.append(frame)
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", stands))
        phone, _, link, ws = await self.conversing()
        await self.passes(link, ws, 3)
        link.drop()
        await self.speaks_until(broke, ws)
        await self.hangs_up(phone)
        (row,) = await self.settled()
        return row

    async def test_a_connection_that_breaks_after_the_count_ended_with_it(self):
        row = await self.breaks_after_the_count()
        self.assertEqual((row.state, row.told, row.missing), ("closed", 481, 0))

    async def test_a_frame_cut_off_behind_the_count_says_that_it_is_not_the_count(
        self,
    ):
        close = owner_socket.Wire.close

        def cuts(end: owner_socket.Wire) -> None:
            end.writer.write(wire.encode(Audio(bytes(2)))[:4])
            close(end)

        self.enterContext(mock.patch.object(owner_socket.Wire, "close", cuts))
        row = await self.breaks_after_the_count()
        self.assertEqual(
            (row.state, row.frames, row.told, row.missing, row.reason),
            ("cut", 481, None, None, recordings.UNTOLD),
        )


class Before(Recorded):
    async def test_an_owner_of_the_version_before_gets_no_service_that_records(self):
        self.enterContext(mock.patch.object(owner_socket, "PROTOCOL", 1))
        phone = await self.up()
        self.serve()
        await self.said("protocol 2 is not known, the owner speaks 1")
        phone.call("c7", "ringing", NUMBER)
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [])
        self.assertEqual(self.rows(), [])


class Both(Recorded):
    records = MappingProxyType({"first": "both"})

    async def test_both_sides_are_two_channels_of_one_file(self):
        phone, events, link, ws = await self.conversing()
        said = voice(CHUNK * 6, 100)
        await ws.send_bytes(said)
        heard, reached = await self.passes(link, ws, 12)
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(row.sides, "both")
        self.assertEqual(channel(pcm, 1), b"\x01\x00" + heard)
        self.assertIn(said, reached)
        self.assertEqual(channel(pcm, 0)[2:], reached)


class Off(Recorded):
    records = MappingProxyType({"first": "off"})

    async def test_a_client_that_is_not_recorded_leaves_no_file_and_no_row(self):
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK))
        await self.passes(link, ws, 5)
        await self.other_party_ends(phone, events)
        self.assertEqual(await self.closing(ws), (1000, "ended"))
        await self.desk.rest()
        self.assertEqual(self.rows(), [])
        self.assertEqual(list((self.state / "recordings").iterdir()), [])
        self.assertEqual(self.noted(), [])
        self.assertEqual(self.opened_with(), [{"call": "c7"}])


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
        await self.other_party_ends(phone, events)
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

    async def test_a_recording_lies_in_the_hold_of_its_client(self):
        phone, events, link, first = await self.conversing()
        ws = first
        for take in (self.first.take, self.second.take):
            await self.passes(link, ws, 3)
            self.today += 10
            new = await take()
            self.addAsyncCleanup(new.close)
            self.assertEqual(await self.closing(ws), (4005, "taken"))
            ws = new
            self.today += 1
            await self.starts(link, ws)
        await self.passes(link, ws, 3)
        self.today += 10
        await self.other_party_ends(phone, events)
        rows, holds = await self.settled(3), self.past()
        self.assertEqual(
            [(row.call, row.client, row.state, row.frames) for row in rows],
            [("c7", client, "closed", 481) for client in ("first", "first", "second")],
        )
        self.assertEqual(
            [(hold.call, hold.client) for hold in holds],
            [(row.call, row.client) for row in rows],
        )
        for row, hold in zip(rows, holds, strict=True):
            self.assertTrue(hold.started <= row.started < hold.ended, (row, hold))

    async def test_a_call_that_is_ending_is_recorded_until_its_hold_is_over(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 2)
        ending = asyncio.create_task(self.first.end())
        await self.settle(phone, "end")
        self.assertEqual((await ending)[0], 200)
        self.assertEqual(await self.second.refused_take(), (409, error("ending")))
        await self.passes(link, ws, 3)
        self.assertEqual([row.state for row in self.rows()], ["open"])
        await self.other_party_ends(phone, events)
        (row,), (hold,) = await self.settled(), self.past()
        self.assertEqual((row.client, row.state, row.frames), ("first", "closed", 801))
        self.assertEqual((hold.client, hold.samples_in), ("first", 801))


class Over(Recorded):
    async def ends_the_hold(
        self, end: Callable[[Phone], None], why: str, told: int | None
    ) -> None:
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.2))
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(CHUNK))
        await self.waits_at_the_owner()
        _, reached = await self.passes(link, ws, 1)
        self.assertEqual(reached, voice(CHUNK))
        end(phone)
        self.assertEqual((await events.until("ended"))["why"], why)
        await ws.send_bytes(voice(CHUNK, 27))
        hearing, played = asyncio.create_task(self.hears(ws)), b""
        while not hearing.done():
            played += await link.exchange(voice(CHUNK, 50))
        self.assertEqual(await hearing, (b"", (1000, "ended")))
        self.assertEqual(played.strip(b"\0"), b"")
        await self.desk.rest()
        (row,), (hold,) = self.rows(), self.past()
        self.assertEqual(decoded(self.file())[2:], reached)
        state = "cut" if told is None else "closed"
        self.assertEqual((row.state, row.frames, row.told), (state, 161, told))
        self.assertEqual((hold.why, hold.samples_in, hold.samples_out), (why, 161, 160))

    async def test_nothing_passes_once_the_owner_is_lost(self):
        await self.ends_the_hold(lambda _: self.lose_the_owner(), "owner", None)

    async def test_nothing_passes_once_the_other_party_hung_up(self):
        await self.ends_the_hold(
            lambda phone: phone.call("c7", "ended", NUMBER, cause="remote", ms=9),
            "remote",
            161,
        )


class Lost(Recorded):
    records = MappingProxyType({"first": "both"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.3))
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.3))
        self.the_owner_learns_late_that_a_connection_ended()

    async def talked(self) -> tuple[Events, FakeLink, ClientWebSocketResponse, bytes]:
        _, events, link, ws = await self.conversing()
        heard, _ = await self.passes(link, ws, 2)
        return events, link, ws, heard

    async def says_more(self, link: FakeLink) -> None:
        for at in range(5):
            await link.exchange(voice(CHUNK, 50 + at))
            await asyncio.sleep(0.02)

    async def kept(self, heard: bytes) -> None:
        await self.desk.rest()
        (row,), (hold,) = self.rows(), self.past()
        self.assertEqual(channel(decoded(self.file()), 1), b"\x01\x00" + heard)
        self.assertEqual((row.frames, hold.samples_in), (321, 321))
        self.assertEqual((hold.why, row.state, row.told), ("owner", "cut", None))
        await self.said("call c7 audio:")
        (line,) = [line for line in self.logs if "call c7 audio:" in line]
        self.assertTrue(
            line.endswith("0 samples arrived after the end with owner"), line
        )

    async def reaches_nobody(self, lose: Callable[[], Awaitable[None]]) -> None:
        events, link, ws, heard = await self.talked()
        await lose()
        self.assertEqual((await events.until("ended"))["why"], "owner")
        hearing = asyncio.create_task(self.hears(ws))
        await self.says_more(link)
        self.assertEqual(await hearing, (b"", (1000, "ended")))
        await self.kept(heard)

    async def lost(self) -> None:
        self.lose_the_owner()

    async def test_what_the_other_party_says_after_the_owner_is_lost_reaches_nobody(
        self,
    ):
        await self.reaches_nobody(self.lost)

    async def test_what_the_other_party_says_after_the_service_stopped_reaches_nobody(
        self,
    ):
        await self.reaches_nobody(self.stop)

    async def test_the_file_of_a_websocket_that_had_closed_ends_with_the_owner_too(
        self,
    ):
        events, link, ws, heard = await self.talked()
        await ws.close()
        await asyncio.sleep(0.05)
        self.lose_the_owner()
        self.assertEqual((await events.until("ended"))["why"], "owner")
        await self.says_more(link)
        await self.kept(heard)


class Forsaken(Recorded):
    records = MappingProxyType({"first": "both"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        read, self.waits, self.goes = (
            calls.CallAudio.read,
            asyncio.Event(),
            asyncio.Event(),
        )
        self.addCleanup(self.goes.set)

        async def reads(audio: calls.CallAudio) -> Frame | None:
            if self.waits.is_set():
                await self.goes.wait()
            return await read(audio)

        self.enterContext(mock.patch.object(calls.CallAudio, "read", reads))

    async def unread(
        self,
    ) -> tuple[Phone, Events, ClientWebSocketResponse, bytes]:
        phone, events, link, ws = await self.conversing()
        self.waits.set()
        heard, _ = await self.passes(link, ws, 1)
        for at in range(5):
            await link.exchange(voice(CHUNK, 50 + at))
        return phone, events, ws, heard

    async def until(self, true: Callable[[], bool]) -> None:
        async with asyncio.timeout(WAIT):
            while not true():
                await asyncio.sleep(0.005)

    async def kept(self, heard: bytes) -> None:
        self.goes.set()
        await asyncio.wait_for(self.desk.rest(), WAIT)
        (row,) = self.rows()
        self.assertEqual(channel(decoded(self.file()), 1), b"\x01\x00" + heard)
        self.assertEqual((row.state, row.frames, row.told), ("cut", 161, None))

    async def test_a_call_that_left_the_list_of_ended_calls_ends_with_the_owner_too(
        self,
    ):
        self.enterContext(mock.patch.object(desk, "KEPT", 1))
        self.enterContext(mock.patch.object(talk, "OVER_S", 60))
        phone, events, ws, heard = await self.unread()
        await self.other_party_ends(phone, events)
        phone.call("c8", "ringing", NUMBER)
        phone.call("c8", "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended", "c8")
        self.assertEqual((await self.first.show())[0], 404)
        await self.loses_the_owner()
        self.goes.set()
        self.assertEqual(await self.hears(ws), (b"", (1000, "ended")))
        await self.kept(heard)

    async def test_a_reader_that_outlived_its_websocket_ends_with_the_owner_too(self):
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 60))
        running = self.handlers()
        _, _, ws, heard = await self.unread()
        live = self.desk._calls["c7"]
        await ws.close()
        await self.until(lambda: live.sound.closed is not None)
        (handler,) = running
        assert handler is not None
        handler.cancel()
        await self.until(lambda: live.seat is None)
        await self.loses_the_owner()
        await self.kept(heard)


class Short(Recorded):
    takers = frozenset({"second"})
    records = MappingProxyType({"first": "both", "second": "both"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.3))
        read, self.waits, self.goes = (
            calls.CallAudio.read,
            asyncio.Event(),
            asyncio.Event(),
        )
        self.addCleanup(self.goes.set)

        async def reads(audio: calls.CallAudio) -> Frame | None:
            frame = await read(audio)
            if isinstance(frame, Start):
                self.waits.set()
                await self.goes.wait()
            return frame

        self.enterContext(mock.patch.object(calls.CallAudio, "read", reads))

    async def first_sound(self, link: FakeLink) -> bytes:
        said = b""
        for at in range(5):
            said += voice(CHUNK, at)
            await link.exchange(voice(CHUNK, at))
        await asyncio.wait_for(self.waits.wait(), WAIT)
        return said

    async def test_a_call_that_ends_as_its_first_sound_comes_is_recorded_and_heard(
        self,
    ):
        link = await self.sounding()
        phone, events = await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        said = await self.first_sound(link)
        await self.other_party_ends(phone, events)
        self.goes.set()
        await self.welcomed(ws)
        start = {"type": "start", "rate": RATE, "seconds_left": 0}
        self.assertEqual(await self.told(ws), start)
        self.assertEqual(await self.hears(ws), (said, (1000, "ended")))
        await self.desk.rest()
        (row,) = self.rows()
        self.assertEqual(channel(decoded(self.file()), 1), said)
        self.assertEqual((row.client, row.state), ("first", "closed"))
        self.assertEqual((row.frames, row.told), (800, 800))

    async def test_a_call_that_is_lost_as_its_first_sound_comes_is_not_recorded(self):
        link = await self.sounding()
        _, events = await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.first_sound(link)
        self.lose_the_owner()
        self.assertEqual((await events.until("ended"))["why"], "owner")
        self.goes.set()
        await self.welcomed(ws)
        self.assertEqual(await self.hears(ws), (b"", (1000, "ended")))
        await self.desk.rest()
        self.assertEqual((self.rows(), self.file().exists()), ([], False))

    async def test_a_first_sound_that_meets_a_take_is_in_no_recording(self):
        link = await self.sounding()
        phone, events = await self.held()
        old = await self.first.talk()
        self.addAsyncCleanup(old.close)
        await self.first_sound(link)
        new = await self.second.take()
        self.addAsyncCleanup(new.close)
        await self.welcomed(old)
        self.assertEqual(await self.told(old), (4005, "taken"))
        self.goes.set()
        await self.starts(link, new)
        heard, _ = await self.passes(link, new, 2, 50)
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        self.assertEqual((row.client, row.state), ("second", "closed"))
        self.assertEqual(channel(decoded(self.file()), 1), b"\x01\x00" + heard)

    async def test_a_first_sound_that_meets_a_refused_answer_is_in_no_recording(self):
        link = await self.sounding()
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        phone.call("c7", "active", NUMBER)
        await self.first_sound(link)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        await self.welcomed(ws)
        self.assertEqual(await self.told(ws), (4006, "released"))
        self.goes.set()
        await self.desk.rest()
        self.assertEqual((self.rows(), self.file().exists()), ([], False))


class Untold(Recorded):
    records = MappingProxyType({"first": "both"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        send, self.tells = web.WebSocketResponse.send_json, asyncio.Event()
        self.addCleanup(self.tells.set)

        async def waits(ws: web.WebSocketResponse, data: Any) -> None:
            if data["type"] == "held":
                await self.tells.wait()
            await send(ws, data)

        self.enterContext(mock.patch.object(web.WebSocketResponse, "send_json", waits))

    async def first_sound(
        self,
    ) -> tuple[Phone, Events, ClientWebSocketResponse, bytes]:
        link = await self.sounding()
        phone, events = await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.opened_to(1)
        said = b""
        for at in range(5):
            said += voice(CHUNK, at)
            await link.exchange(voice(CHUNK, at))
        await asyncio.sleep(0.05)
        return phone, events, ws, said

    async def test_a_start_that_was_not_told_before_the_owner_was_lost_is_no_recording(
        self,
    ):
        _, _, ws, _ = await self.first_sound()
        await self.loses_the_owner()
        self.tells.set()
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "owner"})
        await self.desk.rest()
        self.assertEqual((self.rows(), self.file().exists()), ([], False))

    async def test_a_start_that_was_not_told_before_the_websocket_left_is_no_recording(
        self,
    ):
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.3))
        _, _, ws, _ = await self.first_sound()
        await ws.close()
        self.tells.set()
        await self.opened_to(0)
        await asyncio.wait_for(self.desk.rest(), WAIT)
        self.assertEqual((self.rows(), self.file().exists()), ([], False))

    async def test_a_start_that_is_told_late_begins_its_recording_then(self):
        phone, events, ws, said = await self.first_sound()
        self.tells.set()
        await self.welcomed(ws)
        start = {"type": "start", "rate": RATE, "seconds_left": mock.ANY}
        self.assertEqual(await self.told(ws), start)
        await self.other_party_ends(phone, events)
        self.assertEqual(await self.hears(ws), (said, (1000, "ended")))
        (row,) = await self.settled()
        self.assertEqual(channel(decoded(self.file()), 1), said)
        self.assertEqual((row.state, row.frames, row.told), ("closed", 800, 800))


class Told(Recorded):
    records = MappingProxyType({"first": "both"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.waits, self.goes = asyncio.Event(), asyncio.Event()
        self.addCleanup(self.goes.set)

    async def stands(self) -> None:
        self.waits.set()
        await self.goes.wait()

    def the_service_stands_behind_the_send(self) -> None:
        send = web.WebSocketResponse.send_json

        async def sends(ws: web.WebSocketResponse, data: Any) -> None:
            await send(ws, data)
            if data["type"] == "start":
                await self.stands()

        self.enterContext(mock.patch.object(web.WebSocketResponse, "send_json", sends))

    def the_reader_stands_behind_the_send(self) -> None:
        room = talk.Talk._room

        async def rooms(told: talk.Talk) -> None:
            await room(told)
            if told.starts and not self.waits.is_set():
                await self.stands()

        self.enterContext(mock.patch.object(talk.Talk, "_room", rooms))

    def the_client_has_gone(self) -> None:
        send = web.WebSocketResponse.send_json

        async def sends(ws: web.WebSocketResponse, data: Any) -> None:
            if data["type"] == "start":
                self.waits.set()
                raise ConnectionResetError
            await send(ws, data)

        self.enterContext(mock.patch.object(web.WebSocketResponse, "send_json", sends))

    async def first_sound(self) -> ClientWebSocketResponse:
        link = await self.sounding()
        await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.opened_to(1)
        await link.exchange(voice(CHUNK))
        await self.welcomed(ws)
        await asyncio.wait_for(self.waits.wait(), WAIT)
        return ws

    async def kept(self, state: str) -> None:
        await asyncio.wait_for(self.desk.rest(), WAIT)
        self.assertEqual(
            [(row.call, row.client, row.rate, row.state) for row in self.rows()],
            [("c7", "first", RATE, state)],
        )

    async def lost_behind_the_start(self, state: str) -> None:
        ws = await self.first_sound()
        start = {"type": "start", "rate": RATE, "seconds_left": mock.ANY}
        self.assertEqual(await self.told(ws), start)
        await self.loses_the_owner()
        self.goes.set()
        self.assertEqual(await self.hears(ws), (b"", (1000, "ended")))
        await self.kept(state)

    async def test_a_start_that_was_told_has_its_recording_when_the_owner_is_lost_then(
        self,
    ):
        self.the_service_stands_behind_the_send()
        await self.lost_behind_the_start("cut")

    async def test_a_start_that_was_told_has_its_recording_when_its_reader_runs_late(
        self,
    ):
        self.the_reader_stands_behind_the_send()
        await self.lost_behind_the_start("failed")

    async def test_a_start_that_was_given_to_a_client_that_had_gone_leaves_its_recording(
        self,
    ):
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.3))
        self.the_client_has_gone()
        await self.first_sound()
        await self.kept("closed")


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
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        self.assertEqual((row.state, row.reason), ("cut", "encoder: it stopped"))
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertLess(self.file().stat().st_size, 70000)
        self.assertIn(pcm.strip(b"\0"), said)
        self.assertEqual([note["file"] for note in self.noted()], [f"sha256:{row.sha}"])
        self.assertTrue(any("cut short" in line for line in self.logs), self.logs)

    async def test_a_store_that_takes_no_row_leaves_the_call_alone(self):
        self.enterContext(mock.patch.object(recordings, "CLOSE_S", 0.2))
        link = await self.sounding()
        phone, events = await self.held()
        self.fill_the_disk()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        await ws.send_bytes(voice(CHUNK * 3))
        _, reached = await self.passes(link, ws, 20)
        self.assertIn(voice(CHUNK * 3), reached)
        await self.other_party_ends(phone, events)
        self.assertEqual(await self.closing(ws), (1000, "ended"))
        await self.desk.rest()
        self.assertEqual(self.rows(), [])
        self.assertTrue(
            any(
                "a recording of call c7 is lost: disk: database or disk is full" in line
                for line in self.logs
            ),
            self.logs,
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
        await self.other_party_ends(phone, events)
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
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        self.assertEqual((row.state, row.reason), ("cut", "encoder: it stopped"))
        pcm = decoded(self.file())
        self.checked(row, pcm)
        self.assertEqual(row.told, 1 + 80 * 800 + 5 * 160)
        self.assertEqual(row.missing, 1 + 80 * 800 + 5 * 160 - len(pcm) // 2)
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
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        self.assertEqual(
            (row.state, row.reason),
            ("failed", "encoder: No such file or directory"),
        )
        self.assertEqual((row.told, row.missing), (1 + 160 * 20, 1 + 160 * 20))
        self.assertEqual(self.file().read_bytes(), b"")

    async def test_the_owner_that_was_away_gets_the_hashes_when_it_is_back(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        owner = self.desk._owner
        self.desk._owner = None
        await self.other_party_ends(phone, events)
        async with asyncio.timeout(WAIT):
            while not self.rows() or self.rows()[0].state != "closed":
                await asyncio.sleep(0.01)
        await self.desk.rest()
        self.assertEqual(self.noted(), [])
        self.desk._owner = owner
        self.lose_the_owner()
        (row,) = await self.settled()
        self.assertEqual([note["pcm"] for note in self.noted()], [f"sha256:{row.pcm}"])

    async def test_a_recorder_that_gets_no_thread_leaves_the_call_alone(self):
        start = threading.Thread.start

        def no_more(thread: threading.Thread) -> None:
            work = getattr(thread, "_target", None)
            if type(getattr(work, "__self__", None)) is recordings.Tape:
                raise RuntimeError("can't start new thread")
            start(thread)

        self.enterContext(mock.patch.object(threading.Thread, "start", no_more))
        phone, events, link, ws = await self.conversing()
        await ws.send_bytes(voice(320 * 3))
        _, reached = await self.passes(link, ws, 20)
        self.assertIn(voice(320 * 3), reached)
        await self.other_party_ends(phone, events)
        self.assertEqual(await self.closing(ws), (1000, "ended"))
        await self.desk.rest()
        self.assertEqual(self.rows(), [])
        self.assertTrue(
            any("can't start new thread" in line for line in self.logs), self.logs
        )


class Kept(Recorded):
    keep_s = 30 * DAY

    async def test_a_recording_is_deleted_once_it_is_older_than_the_retention(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        await self.other_party_ends(phone, events)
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
        await self.other_party_ends(phone, events)
        (row,) = await self.settled()
        self.checked(row, decoded(self.file()))
        self.assertEqual((row.state, row.frames), ("closed", 1 + 160 * 10))

    async def test_the_service_closes_later_what_a_start_had_to_leave(self):
        await self.conversing()
        async with asyncio.timeout(WAIT):
            while not self.rows():
                await asyncio.sleep(0.005)
        with contextlib.closing(sqlite3.connect(self.state / "state.db")) as db:
            db.execute(
                "INSERT INTO recordings (id, call, client, sides, rate, started, state)"
                " VALUES (9, 'c5', 'first', 'sent', 8000, ?, 'open')",
                (self.today,),
            )
            db.commit()
        encoded(self.file(9), voice(3200))
        await self.desk.tend()
        states = {row.id: row.state for row in self.rows()}
        self.assertEqual(states, {1: "open", 9: "cut"})
        self.assertEqual([note["ref"] for note in self.noted()], ["recording:9"])

    async def test_a_round_that_fails_does_not_end_the_rounds(self):
        self.enterContext(mock.patch.object(desk, "SWEEP_S", 0.05))
        recover = Recordings.recover
        rounds: list[int] = []

        def fails_once(store: Recordings) -> int:
            rounds.append(len(rounds))
            if len(rounds) == 1:
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            return recover(store)

        self.enterContext(mock.patch.object(Recordings, "recover", fails_once))
        with contextlib.closing(sqlite3.connect(self.state / "state.db")) as db:
            db.execute(
                "INSERT INTO recordings (call, client, sides, rate, started, state)"
                " VALUES ('c5', 'first', 'sent', 8000, ?, 'open')",
                (self.today,),
            )
            db.commit()
        encoded(self.file(), voice(3200))
        await self.started()
        async with asyncio.timeout(WAIT):
            while self.rows()[0].state == "open":
                await asyncio.sleep(0.01)
        self.assertEqual([row.state for row in self.rows()], ["cut"])
        self.assertTrue(
            any("the recordings were not tended" in line for line in self.logs),
            self.logs,
        )

    async def test_the_sweep_keeps_the_hashes_that_the_owner_did_not_take_yet(self):
        phone, events, link, ws = await self.conversing()
        await self.passes(link, ws, 5)
        owner = self.desk._owner
        self.desk._owner = None
        await self.other_party_ends(phone, events)
        async with asyncio.timeout(WAIT):
            while not self.rows() or self.rows()[0].state != "closed":
                await asyncio.sleep(0.01)
        await self.desk.rest()
        self.today += 31 * DAY
        await self.desk.tend()
        (row,) = self.rows()
        self.assertFalse(self.file().exists())
        self.assertEqual(self.noted(), [])
        self.desk._owner = owner
        await self.desk.tend()
        self.assertEqual([note["file"] for note in self.noted()], [f"sha256:{row.sha}"])
        await self.desk.tend()
        self.assertEqual(self.rows(), [])
