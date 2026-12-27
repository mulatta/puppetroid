import asyncio
import contextlib
import json
import math
import time
import unittest
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest import mock

from aiohttp import ClientWebSocketResponse, web
from bench import NUMBER, RATE, WAIT, Phone, Service, call, error

from puppetroid import audio, companion
from puppetroid.adapter import Connection, calls
from puppetroid.adapter.call_service import desk, talk
from puppetroid.adapter.call_service.call import Open
from puppetroid.adapter.frames import Frame
from puppetroid.socket import Wire

TONE = b"\x11\x22" * RATE
CHUNK = 320


class Opening(Service):
    reopen_s = 0.4

    async def refused(self, hold: str | None = None) -> tuple[int, object]:
        status, refused = await self.first.refused_talk(hold=hold)
        return status, refused["error"]

    async def test_a_request_that_is_no_upgrade(self):
        await self.held()
        self.assertEqual(
            await self.first.get("/v1/calls/c7/audio"),
            (426, error("upgrade_required")),
        )

    async def test_a_call_that_nobody_answered(self):
        await self.ringing()
        self.assertEqual(await self.refused(), (409, "not_held"))

    async def test_a_phone_without_an_audio_link(self):
        phone, events = await self.held()
        self.assertEqual(await self.refused(), (503, "no_audio_link"))
        await self.ends(phone, events, "unattended")

    async def test_an_owner_that_takes_no_connection(self):
        await self.held()
        self.socket.unlink()
        self.assertEqual(await self.refused(), (503, "not_connected"))

    async def test_a_call_that_ended(self):
        phone, events, _, _ = await self.conversing()
        hold = await self.first.hold()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")
        self.assertEqual(await self.refused(hold), (409, "ended"))


class Carry(Service):
    async def test_what_each_side_sent_arrives_whole_and_in_order(self):
        _, _, link, ws = await self.conversing()
        said = bytes(i % 251 + 1 for i in range(CHUNK * 20))
        for at in range(0, len(said), 1000):
            await ws.send_bytes(said[at : at + 1000])
        await ws.send_str('{"type": "mark", "name": "said"}')
        sent, reached, got = b"", b"", b""
        async with asyncio.timeout(WAIT):
            while len(reached.replace(b"\0", b"")) < len(said):
                chunk = bytes((len(sent) + i) % 253 + 1 for i in range(CHUNK))
                sent += chunk
                reached += await link.exchange(chunk)
                await asyncio.sleep(0.001)
            while (told := await self.told(ws)) != {"type": "mark", "name": "said"}:
                got += told
        self.assertEqual(got, sent)
        self.assertEqual(reached.replace(b"\0", b""), said)

    async def test_marks_come_back_in_order_as_their_audio_leaves(self):
        _, _, link, ws = await self.conversing()
        for name in ("one", "둘", "three"):
            await ws.send_bytes(b"\x11\x11" * CHUNK)
            await ws.send_json({"type": "mark", "name": name})
        await self.queued(link, b"\x11")
        told = []
        async with asyncio.timeout(WAIT):
            while len(told) < 3:
                await link.exchange(bytes(CHUNK))
                while isinstance(got := await self.told(ws), dict):
                    told.append(got["name"])
        self.assertEqual(told, ["one", "둘", "three"])

    async def queued(self, link, sample: bytes) -> None:
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\0\0") != sample * 2:
                await asyncio.sleep(0.001)

    async def test_clear_stops_a_long_tone_and_its_mark_comes_back(self):
        _, _, link, ws = await self.conversing()
        for _ in range(30):
            await ws.send_bytes(TONE)
        await ws.send_json({"type": "mark", "name": "tone"})
        async with asyncio.timeout(WAIT):
            while await link.exchange(bytes(CHUNK)) == bytes(CHUNK):
                await asyncio.sleep(0.001)
        await ws.send_json({"type": "clear"})
        async with asyncio.timeout(WAIT):
            while isinstance(told := await self.told(ws), bytes):
                pass
        self.assertEqual(told, {"type": "mark", "name": "tone"})
        self.assertEqual(await link.exchange(bytes(CHUNK)), bytes(CHUNK))
        await ws.send_bytes(b"\x33\x33")
        await self.queued(link, b"\x33")

    async def test_the_other_party_hangs_up(self):
        phone, _, link, ws = await self.conversing()
        await link.exchange(b"\x07\x07")
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual(await self.told(ws), b"\x07\x07")
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "remote"})
        self.assertEqual(await self.told(ws), (1000, "ended"))
        await self.quiet(phone)

    async def test_the_client_ends_the_call_over_the_websocket(self):
        phone, events, _, ws = await self.conversing()
        await ws.send_str('{"type": "end"}')
        await self.ends(phone, events, "client")
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "client"})

    async def test_the_audio_link_drops(self):
        phone, events, link, ws = await self.conversing()
        link.drop()
        await self.ends(phone, events, "audio_link")
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "audio_link"})


class Over(Service):
    async def test_a_call_that_ended_before_its_audio_brings_no_start(self):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        link = await self.sounding()
        _, events = await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.opened_to(1)
        self.lose_the_owner()
        await events.until("ended")
        await link.exchange(b"\x01\x00")
        await self.welcomed(ws)
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "owner"})
        self.assertEqual(await self.told(ws), (1000, "ended"))

    async def test_what_the_other_party_says_after_the_owner_is_lost_reaches_nobody(
        self,
    ):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.3))
        self.the_owner_learns_late_that_a_connection_ended()
        _, events, link, ws = await self.conversing()
        self.lose_the_owner()
        self.assertEqual((await events.until("ended"))["why"], "owner")
        hearing = asyncio.create_task(self.hears(ws))
        for _ in range(5):
            await link.exchange(TONE[:CHUNK])
            await asyncio.sleep(0.02)
        self.assertEqual(await hearing, (b"", (1000, "ended")))

    async def test_what_waited_for_a_slow_client_is_dropped_with_the_owner(self):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.3))
        self.the_owner_learns_late_that_a_connection_ended()
        _, events, link, ws = await self.conversing()
        send, reads = web.WebSocketResponse.send_bytes, asyncio.Event()
        self.addCleanup(reads.set)

        async def waits(self: web.WebSocketResponse, samples: bytes) -> None:
            await reads.wait()
            await send(self, samples)

        with mock.patch.object(web.WebSocketResponse, "send_bytes", waits):
            for _ in range(3):
                await link.exchange(TONE[:CHUNK])
            await asyncio.sleep(0.05)
            self.lose_the_owner()
            self.assertEqual((await events.until("ended"))["why"], "owner")
            reads.set()
            self.assertEqual(await self.hears(ws), (b"", (1000, "ended")))

    async def test_what_waited_when_the_call_ended_is_dropped_with_the_owner_too(self):
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        self.enterContext(mock.patch.object(talk, "OVER_S", 60))
        phone, events, link, ws = await self.conversing()
        send, reads = web.WebSocketResponse.send_bytes, asyncio.Event()
        sent: list[bytes] = []
        self.addCleanup(reads.set)

        async def waits(self: web.WebSocketResponse, samples: bytes) -> None:
            await reads.wait()
            sent.append(samples)
            await send(self, samples)

        with mock.patch.object(web.WebSocketResponse, "send_bytes", waits):
            for _ in range(talk.SLOW_S * RATE * 2 // CHUNK + 10):
                await link.exchange(TONE[:CHUNK])
            await asyncio.sleep(0.05)
            phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
            self.assertEqual((await events.until("ended"))["why"], "remote")
            await self.loses_the_owner()
            await asyncio.sleep(0.05)
            reads.set()
            self.assertEqual(await self.hears(ws), (b"", (1000, "ended")))
        self.assertEqual(sent, [])

    async def test_a_client_that_reads_slowly_is_told_the_end_once(self):
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.05))
        phone, _, _, ws = await self.conversing()
        send = web.WebSocketResponse.send_json

        async def send_slowly(self: web.WebSocketResponse, data: object) -> None:
            await send(self, data)
            await asyncio.sleep(0.3)

        with mock.patch.object(web.WebSocketResponse, "send_json", send_slowly):
            phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
            self.assertEqual(await self.told(ws), {"type": "ended", "why": "remote"})
            self.assertEqual(await self.told(ws), (1000, "ended"))


class SecondsLeft(Service):
    async def test_start_says_how_long_the_call_may_still_last(self):
        link = await self.sounding()
        asked = time.monotonic()
        await self.held()
        answered = time.monotonic()
        for wait in (0, 1.1):
            await asyncio.sleep(wait)
            opened = time.monotonic()
            ws = await self.first.talk()
            self.addAsyncCleanup(ws.close)
            left = await self.starts(link, ws)
            told = time.monotonic()
            self.assertGreaterEqual(left, math.floor(60 - (told - asked)))
            self.assertLessEqual(left, math.floor(60 - (opened - answered)))

    async def test_the_time_runs_from_active_while_the_phone_has_not_said_it_answered(
        self,
    ):
        answer, late = calls.answer, asyncio.Event()

        async def answer_late(
            connection: Connection, id: str, ref: str | None = None
        ) -> calls.Outcome:
            outcome = await answer(connection, id, ref)
            await late.wait()
            return outcome

        self.enterContext(mock.patch.object(calls, "answer", answer_late))
        link = await self.sounding()
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        phone.call("c7", "active", NUMBER)
        await asyncio.sleep(1.1)
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        self.assertEqual(await self.starts(link, ws), 58)
        self.assertFalse(answering.done())
        late.set()
        self.assertEqual((await answering)[0], 200)


class NoSecondsLeft(Service):
    longest_s = 0.1

    async def test_a_call_that_outlasts_its_time_has_no_negative_time_left(self):
        _, _, link, _ = await self.conversing()
        await asyncio.sleep(self.longest_s + 1.1)
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        self.assertEqual(await self.starts(link, ws), 0)


class HangingUp(Service):
    reopen_s = 0.1

    async def test_a_call_that_the_service_hangs_up_has_no_time_left(self):
        link = await self.sounding()
        phone, _ = await self.held()
        await self.asked(phone, "end", "c7")
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        self.assertEqual(await self.starts(link, ws), 0)


class Leave(Service):
    reopen_s = 0.4

    async def test_a_websocket_that_closes_ends_the_call_after_a_while(self):
        phone, events, _, ws = await self.conversing()
        await asyncio.sleep(self.reopen_s + 0.1)
        await self.quiet(phone)
        await ws.close()
        self.assertEqual(ws.close_code, 1000)
        await self.quiet(phone)
        await self.ends(phone, events, "unattended")

    async def test_one_that_opens_again_in_time_keeps_the_call(self):
        phone, _, link, ws = await self.conversing()
        await ws.send_bytes(TONE)
        await ws.close()
        again = await self.first.talk()
        await self.starts(link, again)
        await asyncio.sleep(self.reopen_s + 0.1)
        await self.quiet(phone)
        await again.send_bytes(b"\x33\x33")
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\0\0") != b"\x33\x33":
                await asyncio.sleep(0.001)

    async def test_a_newer_websocket_of_the_client_takes_the_place(self):
        phone, _, link, ws = await self.conversing()
        again = await self.first.talk()
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        await self.starts(link, again)
        await asyncio.sleep(self.reopen_s + 0.1)
        await self.quiet(phone)

    async def test_an_owner_that_stopped_reading_does_not_hold_up_the_next_one(self):
        self.enterContext(mock.patch.object(talk, "LEAVE_S", 0.2))
        _, _, link, ws = await self.conversing()
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        speaking = line.live.call.talk
        assert speaking is not None and isinstance(speaking.end, Wire)
        peer = speaking.end.writer.transport
        assert isinstance(peer, asyncio.Transport)
        peer.pause_reading()
        await ws.send_bytes(bytes(780000))
        await asyncio.sleep(0.1)
        again = asyncio.create_task(self.first.talk())
        self.addCleanup(again.cancel)
        self.assertEqual(await self.closing(ws), (4001, "replaced"))
        await link.exchange(bytes(CHUNK))
        self.addAsyncCleanup((await asyncio.wait_for(again, WAIT)).close)
        await self.starts(link, await again)

    async def test_a_client_that_vanished_is_noticed(self):
        self.enterContext(mock.patch.object(talk, "HEARTBEAT_S", 0.2))
        phone, events, _, _ = await self.conversing()
        await self.ends(phone, events, "unattended")

    async def refused(self, *said: str) -> tuple[Phone, ClientWebSocketResponse]:
        await self.sounding()
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        for message in said:
            await ws.send_str(message)
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        return phone, ws

    async def test_a_client_whose_answer_was_refused_ends_no_call(self):
        phone, _ = await self.refused('{"type": "end"}')
        await self.quiet(phone)
        self.assertEqual(await self.first.calls(), [call("ringing")])

    async def test_an_end_of_a_refused_client_leaves_the_next_one_its_rules(self):
        phone, _ = await self.refused('{"type": "end"}')
        answering = asyncio.create_task(self.second.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        await self.quiet(phone)
        await self.settle(phone, "end")

    async def test_a_client_that_left_before_it_was_refused_changes_nothing(self):
        await self.sounding()
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        ws = await self.first.talk()
        await ws.close()
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed")
        self.assertEqual((await answering)[0], 502)
        await asyncio.sleep(self.reopen_s + 0.1)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual((await events.until("ended"))["why"], "remote")

    @asynccontextmanager
    async def waits_while_its_answer_is_refused(self) -> AsyncGenerator[Phone]:
        await self.sounding()
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        request = await self.asked(phone, "answer", "c7")
        opening = Open(self.run, await self.first.hold())
        async with self.desk.attend("first", "c7", opening) as (_, seat, _, _):
            waiting = asyncio.ensure_future(
                self.desk.attend("first", "c7", opening).__aenter__()
            )
            await asyncio.wait_for(seat.shut.wait(), WAIT)
            phone.send(type="result", id=request["id"], outcome="failed")
            self.assertEqual((await answering)[0], 502)
            yield phone
        with self.assertRaises(desk.Declined) as declined:
            await waiting
        self.assertEqual(declined.exception.error, "not_held")

    async def test_a_websocket_that_waited_hears_no_call_of_another(self):
        async with self.waits_while_its_answer_is_refused() as phone:
            answering = asyncio.create_task(self.second.answer())
            await self.settle(phone, "answer")
            self.assertEqual((await answering)[0], 200)

    async def test_a_websocket_that_waited_for_a_call_that_nobody_holds_is_refused(
        self,
    ):
        async with self.waits_while_its_answer_is_refused():
            pass

    async def test_a_client_whose_answer_was_refused_ends_no_call_of_another(self):
        phone, ws = await self.refused()
        answering = asyncio.create_task(self.second.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        await ws.send_str('{"type": "end"}')
        await self.quiet(phone)
        self.assertEqual(await self.closing(ws), (4006, "released"))

    async def test_a_service_that_lost_the_owner_lets_the_call_go(self):
        self.enterContext(mock.patch.object(audio, "UNATTENDED", 0.2))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.2))
        self.enterContext(mock.patch.object(desk, "RETRY_S", 60))
        phone, _, _, ws = await self.conversing()
        owner = self.desk._owner
        assert owner is not None
        owner._writer.close()
        self.assertEqual(await self.told(ws), {"type": "ended", "why": "owner"})
        self.assertEqual(await self.told(ws), (1000, "ended"))
        await self.settle(phone, "end")


class Unseen(Service):
    reopen_s = 5

    def setUp(self):
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 0.4))
        self.enterContext(mock.patch.object(talk, "OVER_S", 0.1))

    async def test_a_short_break_of_the_phones_link_leaves_the_websocket_open(self):
        phone, events, link, ws = await self.conversing()
        phone.close()
        await ws.send_bytes(b"\x22\x22")
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x02\x00") != b"\x22\x22":
                await asyncio.sleep(0.005)
        self.assertEqual(await self.told(ws), b"\x02\x00")
        await asyncio.sleep(0.5)
        await self.quiet(phone)
        await ws.send_str('{"type": "end"}')
        await self.ends(phone, events, "client")

    async def test_a_client_learns_that_the_phones_link_stays_away(self):
        phone, events, _, ws = await self.conversing()
        phone.close()
        self.assertEqual(await self.closing(ws), (4003, "audio_lost"))
        phone = await self.up()
        phone.call("c7", "ended", NUMBER, cause="link", ms=900)
        phone.calls()
        self.assertEqual((await events.until("ended"))["why"], "link")


class Limits(Service):
    async def test_more_audio_than_the_service_holds_closes_the_websocket(self):
        phone, _, link, ws = await self.conversing()
        with mock.patch.object(talk, "MAX_UNSENT_S", 3):
            for _ in range(3):
                await ws.send_bytes(TONE)
            await ws.send_bytes(b"\x11\x11")
            self.assertEqual(await self.closing(ws), (4002, "too_much_audio"))
        await self.starts(link, await self.first.talk())
        await self.quiet(phone)

    async def test_audio_that_left_or_was_cleared_makes_room(self):
        self.enterContext(mock.patch.object(talk, "MAX_UNSENT_S", 1))
        _, _, link, ws = await self.conversing()
        await ws.send_bytes(TONE)
        await ws.send_json({"type": "mark", "name": "left"})
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\0\0") == b"\0\0":
                await asyncio.sleep(0.001)
            await link.exchange(bytes(len(TONE)))
            while await self.told(ws) != {"type": "mark", "name": "left"}:
                pass
        for name in ("cleared", "again"):
            await ws.send_bytes(TONE)
            await ws.send_json({"type": "mark", "name": name})
            await ws.send_json({"type": "clear"})
            self.assertEqual(await self.told(ws), {"type": "mark", "name": name})

    async def test_an_audio_connection_that_closes_late_is_waited_for(self):
        link = await self.sounding()
        await self.held()
        agent = await self.agent()
        earlier = await self.opened(agent)
        opening = asyncio.create_task(self.first.talk())
        await asyncio.sleep(0.15)
        self.assertFalse(opening.done())
        await earlier.close()
        await self.starts(link, await opening)

    async def test_a_client_that_does_not_read_loses_the_websocket(self):
        self.enterContext(mock.patch.object(talk, "SLOW_S", 0.2))
        phone, _, link, ws = await self.conversing()
        connection = ws._response.connection
        assert connection is not None and connection.transport is not None
        connection.transport.pause_reading()
        async with asyncio.timeout(WAIT * 5):
            while not any("too_slow" in line for line in self.logs):
                await link.exchange(bytes(8000))
                await asyncio.sleep(0.002)
        await self.starts(link, await self.first.talk())
        await self.quiet(phone)

    async def test_a_client_that_falls_ever_further_behind_loses_the_websocket(self):
        self.enterContext(mock.patch.object(talk, "SLOW_S", 0.2))
        _, _, link, ws = await self.conversing()
        send = web.WebSocketResponse.send_bytes

        async def send_slowly(self: web.WebSocketResponse, samples: bytes) -> None:
            await asyncio.sleep(0.15)
            await send(self, samples)

        with mock.patch.object(web.WebSocketResponse, "send_bytes", send_slowly):
            for _ in range(5):
                await link.exchange(bytes(CHUNK))
            self.assertEqual(await self.closing(ws), (4004, "too_slow"))

    async def test_a_wait_inside_the_service_is_not_the_wait_of_the_client(self):
        self.enterContext(mock.patch.object(talk, "SLOW_S", 0.2))
        _, _, link, ws = await self.conversing()
        read = calls.CallAudio.read
        send = web.WebSocketResponse.send_bytes
        stood: list[float] = []

        def stand_still() -> None:
            stood.append(0.3)
            time.sleep(0.3)

        async def stands_still_once(audio: calls.CallAudio) -> Frame | None:
            if not stood:
                stand_still()
            return await read(audio)

        async def send_soon(self: web.WebSocketResponse, samples: bytes) -> None:
            await asyncio.sleep(0.001)
            await send(self, samples)

        with (
            mock.patch.object(calls.CallAudio, "read", stands_still_once),
            mock.patch.object(web.WebSocketResponse, "send_bytes", send_soon),
        ):
            for seed in range(3):
                chunk = bytes([seed + 1]) * CHUNK
                await link.exchange(chunk)
                self.assertEqual(await self.told(ws), chunk)
        self.assertEqual(stood, [0.3])

    async def test_a_service_that_stood_still_while_it_wrote_keeps_the_client(self):
        self.enterContext(mock.patch.object(talk, "SLOW_S", 0.2))
        _, _, link, ws = await self.conversing()
        send = web.WebSocketResponse.send_bytes
        writing, release = asyncio.Event(), asyncio.Event()
        sent: list[bytes] = []

        def stand_still() -> None:
            time.sleep(0.3)

        async def yields(self: web.WebSocketResponse, samples: bytes) -> None:
            sent.append(samples)
            await send(self, samples)
            if len(sent) == 1:
                writing.set()
                await release.wait()
            else:
                await asyncio.sleep(0.001)

        chunks = [bytes([seed + 1]) * CHUNK for seed in range(3)]
        with mock.patch.object(web.WebSocketResponse, "send_bytes", yields):
            await link.exchange(chunks[0])
            await writing.wait()
            for chunk in chunks[1:]:
                await link.exchange(chunk)
            await asyncio.sleep(0.01)
            release.set()
            stand_still()
            self.assertEqual([await self.told(ws) for _ in chunks], chunks)

    async def test_the_service_holds_little_for_a_client_that_does_not_read(self):
        _, _, link, _ = await self.conversing()
        reads = asyncio.Event()
        self.addCleanup(reads.set)

        async def waits(self: web.WebSocketResponse, samples: bytes) -> None:
            await reads.wait()

        with mock.patch.object(web.WebSocketResponse, "send_bytes", waits):
            for _ in range(100):
                await link.exchange(bytes(32000))
            await self.logged("bytes of frames unread")

    async def test_a_burst_of_the_owner_waits_for_the_client_and_arrives_whole(self):
        _, _, link, ws = await self.conversing()
        send = web.WebSocketResponse.send_bytes
        reads = asyncio.Event()

        async def waits(self: web.WebSocketResponse, samples: bytes) -> None:
            await reads.wait()
            await send(self, samples)

        second = RATE * 2
        with mock.patch.object(web.WebSocketResponse, "send_bytes", waits):
            for seed in range(12):
                await link.exchange(bytes([seed + 1]) * second)
            await asyncio.sleep(0.05)
            reads.set()
            for seed in range(12):
                self.assertEqual(await self.told(ws), bytes([seed + 1]) * second)

    async def test_a_message_that_breaks_the_table_closes_the_websocket(self):
        _, _, link, ws = await self.conversing()
        for message in (
            b"\x01",
            "hello",
            "[]",
            '{"type": "start", "rate": 8000}',
            '{"type": "mark"}',
            '{"type": "mark", "name": 7}',
            json.dumps({"type": "mark", "name": "m" * 65}),
            '{"type": "mark", "name": "\\ud800"}',
            "[" * 100000,
        ):
            with self.subTest(message=message[:40]):
                if isinstance(message, bytes):
                    await ws.send_bytes(message)
                else:
                    await ws.send_str(message)
                code, _ = await self.closing(ws)
                self.assertEqual(code, 1008)
            ws = await self.first.talk()
            await self.starts(link, ws)

    async def test_a_message_over_the_limit_closes_the_websocket(self):
        _, _, link, ws = await self.conversing()
        with contextlib.suppress(ConnectionError):
            await ws.send_bytes(bytes(talk.MAX_MESSAGE + 2))
        await self.closing(ws)
        await self.starts(link, await self.first.talk())

    async def test_audio_before_start_closes_the_websocket(self):
        await self.sounding()
        await self.held()
        for message in ('{"type": "clear"}', '{"type": "mark", "name": "m"}'):
            ws = await self.first.talk()
            await ws.send_str(message)
            self.assertEqual((await self.closing(ws))[0], 1008)
        ws = await self.first.talk()
        await ws.send_bytes(b"\x01\x00")
        self.assertEqual((await self.closing(ws))[0], 1008)


class Privacy(Service):
    reopen_s = 0.4

    async def test_no_log_and_no_record_holds_audio_or_a_number(self):
        phone, events, link, ws = await self.conversing()
        said, heard = b"the agent speaks", b"the caller spoke"
        reached = b""
        async with asyncio.timeout(WAIT):
            await ws.send_bytes(said * 40)
            while said not in reached:
                reached += await link.exchange(heard)
                await asyncio.sleep(0.001)
        await ws.send_str(said.decode())
        await self.closing(ws)
        phone.call("c8", "ringing", "+15550100199")
        await self.said("no client is served")
        await self.ends(phone, events, "unattended")
        written = self.written() + self.stderr.getvalue().encode()
        written += "\n".join(self.logs).encode()
        self.assertIn(b"audio_in", written)
        self.assertIn(b"call c7 ended", written)
        for secret in (said, heard, b"5550100"):
            for form in (secret, secret.hex().encode(), repr(secret).encode()):
                self.assertNotIn(form, written)


del Service

if __name__ == "__main__":
    unittest.main()
