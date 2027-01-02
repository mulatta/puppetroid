import asyncio
import itertools
import random
import unittest
from array import array
from collections.abc import Callable
from unittest import mock

from bench import NUMBER, RATE, RING, STRANGER, TOKENS, FakeLink
from between import Fate
from line_scene import FRAME, HELLO, OTHER, Program, Scene

from puppetroid import companion
from puppetroid.adapter.call_service.call import Client as Rights
from puppetroid.call_client import exchange
from puppetroid.call_client.line import (
    Ended,
    Line,
    Lost,
    NotHeld,
    NotPlaced,
    NotServed,
    Refused,
    Unsure,
)


class Whole(Scene):
    async def test_a_call_from_the_ring_to_the_end(self):
        program = await self.greeted()
        self.assertEqual((program.call.number, program.call.caller), (NUMBER, "listed"))
        self.assertEqual(self.played.count(b"\x01\x00"), RATE)
        audio = program.sounds[0]
        self.assertEqual((audio.rate, audio.resumed), (RATE, False))
        self.assertIn(audio.seconds_left, range(170, 181))
        self.assertEqual(audio.hold, (await self.service_says())["hold"])
        await self.goes_on(program, 0.5)
        await self.hangs_up(program)
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_tone_of_ten_seconds_is_said_before_the_end(self):
        await self.begin()
        program = await self.answering(hello=HELLO * 10)
        self.shows("c7", "ringing")
        await asyncio.wait_for(program.greeted.wait(), 15)
        await asyncio.sleep(0.5)
        await self.hangs_up(program)
        self.assertEqual(self.played.count(b"\x01\x00"), RATE * 10)

    async def test_what_waits_is_dropped_and_its_mark_comes_back(self):
        program = await self.greeted()
        audio = program.sounds[0]
        await audio.send(HELLO * 10)
        mark = await audio.mark()
        await asyncio.sleep(1)
        self.assertFalse(mark.done())
        self.assertTrue(await audio.clear())
        self.assertTrue(await asyncio.wait_for(mark, 1))
        self.assertLess(self.played.count(b"\x01\x00"), RATE * 3)

    async def test_a_send_that_waits_stops_at_a_clear(self):
        audio = (await self.greeted()).sounds[0]
        send, first, room = audio._ws.send_bytes, asyncio.Event(), asyncio.Event()

        async def waits(samples: bytes) -> None:
            await send(samples)
            first.set()
            await room.wait()

        with mock.patch.object(audio._ws, "send_bytes", waits):
            sending = self.keep(audio.send(FRAME * 200 + OTHER * 2))
            await first.wait()
            self.assertTrue(await audio.clear())
            room.set()
            self.assertTrue(await sending)
        await audio.send(HELLO)
        self.assertTrue(await asyncio.wait_for(await audio.mark(), 3))
        self.assertEqual(self.played.count(b"\x02\x00"), 0)
        self.assertEqual(self.played.count(b"\x01\x00"), 2 * RATE)

    async def test_a_mark_is_no_condition(self):
        audio = (await self.greeted()).sounds[0]
        await audio.send(HELLO)
        with self.assertRaises(TypeError):
            if await audio.mark():
                self.fail("the mark is taken for its result")

    async def test_a_mark_that_the_program_cancelled_breaks_nothing(self):
        program = await self.greeted()
        (await program.sounds[0].mark()).cancel()
        await self.goes_on(program, 2)
        self.assertEqual(len(program.sounds), 1)

    async def test_frames_come_in_the_order_of_the_phone(self):
        await self.begin(sound=False)
        self.keep(self.counts(await self.sounding()))
        line = await self.line()
        self.shows("c7", "ringing")
        async with (await anext(line.rings())).answer() as call:
            audio = await anext(call.audio)
            await asyncio.sleep(1)
            heard = array("H", b"".join([await anext(audio) for _ in range(40)]))
        self.assertEqual([*heard], [*range(heard[0], heard[0] + len(heard))])

    async def counts(self, link: FakeLink) -> None:
        for start in itertools.count(1, RATE // 50):
            await link.exchange(array("H", range(start, start + RATE // 50)).tobytes())
            await asyncio.sleep(0.02)

    async def test_half_a_sample_is_refused_here(self):
        program = await self.greeted()
        with self.assertRaises(ValueError):
            await program.sounds[0].send(b"\x01")

    async def test_the_other_party_hangs_up(self):
        program = await self.greeted()
        mark = await self.unheard(program)
        self.shows("c7", "ended", cause="remote", ms=900)
        await self.over(program, Ended("remote"))
        self.assertFalse(await mark)
        self.assertFalse(await program.sounds[0].send(HELLO))
        self.assertFalse(await program.sounds[0].clear())
        self.assertFalse(await (await program.sounds[0].mark()))

    async def unheard(self, program: Program) -> asyncio.Future[bool]:
        await program.sounds[0].send(HELLO * 10)
        return await program.sounds[0].mark()

    async def test_a_program_that_leaves_ends_its_call(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        async for ring in line.rings():
            async with ring.answer() as call:
                break
        await self.until(lambda: call.over is not None, 5)
        self.assertEqual(call.over, Ended("client"))
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_line_that_closes_ends_its_call_and_leaves_no_task(self):
        program = await self.greeted()
        await program.line.__aexit__(None)
        self.assertEqual(self.asked_for, ["answer", "end"])
        self.assertEqual(program.call.over, Ended("client"))
        await asyncio.sleep(0)
        left = [task for task in asyncio.all_tasks() if "call_client" in repr(task)]
        self.assertEqual(left, [])

    async def test_a_line_closes_in_time_when_the_service_is_out_of_reach(self):
        program = await self.greeted()
        self.front.clear.clear()
        began = self.now()
        await program.line.__aexit__(None)
        self.assertLess(self.now() - began, 7)
        self.assertEqual(program.call.over, Lost("closed"))

    async def test_a_close_that_is_cancelled_closes_every_connection(self):
        program = await self.greeted()
        for pause in (0, 0.01, 1):
            with self.subTest(pause):
                line = Line(self.front.url, TOKENS["first"])
                await line.__aenter__()
                await self.until(lambda line=line: line._exchange.known.listed >= 0)
                if pause == 1:
                    line, _ = program.line, self.front.clear.clear()
                closing = asyncio.create_task(line.__aexit__(None))
                await asyncio.sleep(pause)
                await self.drop(closing)
                self.assertTrue(line._exchange._http.closed)
                self.assertEqual(line._exchange._tasks, set())

    async def test_a_fault_of_the_line_reaches_the_program(self):
        await self.begin()
        await self.fault_in("planned", lambda: self.front.cut("audio"))

    async def test_a_fault_in_reading_an_event_reaches_the_program(self):
        await self.begin()
        await self.fault_in("seen", lambda: self.shows("c9", "active"))

    async def fault_in(self, part: str, happens: Callable[[], None]) -> None:
        line = Line(self.front.url, TOKENS["first"])
        with self.assertRaises(RuntimeError):
            async with line, line.dial(NUMBER) as call:
                await asyncio.sleep(0.5)
                with mock.patch.object(exchange, part, side_effect=KeyError):
                    happens()
                    await asyncio.wait_for(anext(call.audio), 5)

    async def test_a_program_that_reads_no_audio_keeps_the_newest_of_it(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        async for ring in line.rings():
            async with ring.answer() as call:
                audio = await anext(call.audio)
                await asyncio.sleep(60)
                self.assertGreater(audio.dropped, 400)
                self.assertEqual(len(audio._frames), 2500)
                self.assertIsNone(call.over)
            break


class Turned(Scene):
    async def test_a_call_that_rings_is_declined(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        self.assertEqual((ring.number, ring.caller), (NUMBER, "listed"))
        self.assertEqual(await ring.decline(), Ended("client"))
        self.assertEqual(self.asked_for, ["end"])

    async def test_a_decline_ends_no_call_that_another_client_answers(self):
        self.answer_after = 1
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        answering = self.keep(self.second.answer())
        await self.until(lambda: "answer" in self.asked_for)
        self.assertEqual(await ring.decline(), Lost("answered"))
        await answering
        self.assertEqual(self.asked_for, ["answer"])

    async def test_a_decline_without_a_reply_is_sent_again(self):
        self.front.give("decline", Fate(never_comes=True))
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        self.assertEqual(await ring.decline(), Ended("client"))
        self.assertEqual(self.front.count("decline"), 2)

    async def test_a_decline_goes_on_when_its_caller_is_cancelled(self):
        self.front.give("decline", Fate(never_comes=True))
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(ring.decline(), 0.1)
        await self.until(lambda: "end" in self.asked_for, 5)


class Offered(Scene):
    async def test_a_call_that_ended_before_it_was_taken_up_is_not_offered(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        await self.until(lambda: "c7" in line._exchange.known.calls)
        self.shows("c7", "ended", cause="remote", ms=None)
        await self.until(lambda: not line._exchange.known.on("c7"))
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(anext(line.rings()), 5)

    async def test_a_call_is_offered_once_and_again_when_it_rings_again(self):
        await self.begin()
        line = await self.line()
        rings = line.rings()
        self.shows("c7", "ringing")
        self.assertEqual((await anext(rings)).id, "c7")
        waiting = asyncio.ensure_future(anext(rings))
        self.front.cut("events")
        await asyncio.sleep(3)
        self.assertFalse(waiting.done())
        self.lose_the_owner()
        self.assertEqual((await asyncio.wait_for(waiting, 5)).id, "c7")

    async def test_the_rings_of_the_moment_are_shown_at_each_change(self):
        await self.begin()
        self.shows("c7", "ringing")
        line = await self.line()
        shown: list[list[str | None]] = []

        async def follows() -> None:
            async for rings in line.ringing():
                shown.append([ring.number for ring in rings])

        self.keep(follows())
        await self.until(lambda: shown[-1:] == [[NUMBER]])
        self.shows("c7", "ended", cause="remote", ms=None)
        await self.until(lambda: shown[-1:] == [[]])

    async def test_a_ring_that_came_while_the_program_was_busy_is_offered(self):
        await self.begin()
        line = await self.line()
        rings = line.rings()
        self.shows("c7", "ringing")
        await anext(rings)
        self.lose_the_owner()
        await self.said("the owner tells of calls", 2)
        await asyncio.sleep(1)
        self.assertEqual((await asyncio.wait_for(anext(rings), 1)).id, "c7")

    async def test_a_silent_stream_is_opened_again(self):
        await self.begin()
        program = await self.answering()
        self.front.strand()
        await asyncio.sleep(25)
        self.shows("c7", "ringing")
        await asyncio.wait_for(program.greeted.wait(), 5)

    async def test_a_stream_that_is_no_text_is_opened_again(self):
        await self.begin()
        self.front.give("events", Fate(forged=(200, b"data: \xff\n\n")))
        line = await self.line()
        rings = line.rings()
        await self.front.nth(2, "events")
        self.shows("c7", "ringing")
        self.assertEqual((await asyncio.wait_for(anext(rings), 5)).id, "c7")

    async def test_a_token_that_the_service_does_not_know(self):
        await self.begin()
        async with Line(self.front.url, "nobody") as stranger:
            with self.assertRaises(NotServed) as caught:
                await asyncio.wait_for(anext(stranger.rings()), 5)
            self.assertEqual(caught.exception.error, "unauthorized")
            with self.assertRaises(NotHeld) as failed:
                async with stranger.dial(NUMBER):
                    self.fail("a stranger holds a call")
            self.assertEqual(failed.exception.over, Refused(401, "unauthorized"))

    async def test_a_401_to_the_events_is_final_with_or_without_a_name(self):
        await self.begin()
        for said, error in ((b"", None), ({"error": "future"}, "future")):
            with self.subTest(error=error):
                asked = self.front.count("events")
                self.front.give("events", *[Fate(forged=(401, said))] * 3)
                async with Line(self.front.url, TOKENS["first"]) as line:
                    with self.assertRaises(NotServed) as caught:
                        await asyncio.wait_for(anext(line.rings()), 5)
                    await asyncio.sleep(2)
                refused = caught.exception
                self.assertEqual((refused.status, refused.error), (401, error))
                self.assertEqual(self.front.count("events"), asked + 1)
                self.front.next.clear()

    async def test_any_other_refusal_of_the_events_is_asked_again(self):
        program = await self.greeted()
        old = {"error": "not_found", "run": self.run - 1, "rev": 1, "call": None}
        for status, said in (
            (404, b""),
            (404, old),
            (408, b""),
            (418, b""),
            (429, b""),
        ):
            with self.subTest(status=status, said=said):
                self.front.give("events", Fate(forged=(status, said)))
                self.front.cut("events")
                why = f"status {status}"
                await self.until(lambda why=why: program.line.contact.why == why, 5)
                await self.until(lambda: program.line.contact.state == "connected", 5)
        await self.goes_on(program, 6)

    async def test_a_ring_beside_another_call_is_offered(self):
        await self.begin()
        self.shows("c7", "ringing")
        await self.said("call c7 rings")
        self.assertEqual((await self.second.answer())[0], 200)
        self.shows("c8", "ringing")
        await self.said("call c8 rings")
        line = await self.line()
        ring = await asyncio.wait_for(anext(line.rings()), 1)
        self.assertEqual(ring.id, "c8")


class Contacts(Scene):
    def lines(self) -> list[list[str]]:
        lines = [line.split(":", 2) for line in self.logs]
        return [line for line in lines if line[1].startswith("puppetroid.call_client")]

    def told(self) -> list[tuple[str, str]]:
        at = self.front.url.removeprefix("http://")
        return [(level, said.replace(at, "HOST")) for level, _, said in self.lines()]

    async def test_an_outage_is_one_line_and_its_end_another(self):
        await self.begin()
        self.front.fates = lambda kind: Fate(forged=(503, b"+15550100199"))
        line = await self.line()
        await asyncio.sleep(5.2)
        self.assertEqual(
            self.told(), [("WARNING", "no connection to HOST: status 503")]
        )
        lost = line.contact
        self.assertEqual((lost.state, lost.why), ("lost", "status 503"))
        self.assertEqual(lost.failures, 11)
        self.front.fates = lambda kind: Fate()
        await self.until(lambda: line.contact.state == "connected")
        since = lost.since.isoformat(timespec="seconds")
        after = f"connected to HOST, 11 tries failed since {since}"
        self.assertEqual(self.told()[1:], [("INFO", after)])

    async def test_a_line_says_when_it_lost_the_service_and_when_it_is_refused(self):
        await self.begin()
        line = await self.line()
        self.assertEqual(line.contact.state, "connecting")
        await self.until(lambda: line.contact.state == "connected")
        self.front.give("events", Fate(forged=(401, b"")))
        self.front.cut("events")
        await self.until(lambda: line.contact.state == "refused")
        connected, lost, refused = self.told()
        self.assertEqual(connected, ("INFO", "connected to HOST"))
        self.assertEqual(lost[0], "WARNING")
        self.assertEqual(refused, ("ERROR", "HOST refuses this client: status 401"))

    async def test_an_address_where_nothing_listens(self):
        line = Line(self.front.url, TOKENS["first"])
        self.front.server.close()
        await self.front.server.wait_closed()
        await self.enterAsyncContext(line)
        await asyncio.sleep(5)
        ((level, _, said),) = self.lines()
        self.assertEqual(level, "WARNING")
        self.assertIn("Connect call failed", said)
        self.assertEqual(line.contact.state, "lost")

    async def test_an_address_without_a_scheme_or_a_host_is_refused_at_once(self):
        await self.begin()
        for url in ("10.0.0.1:7443", "10.0.0.1", "http://", "ftp://10.0.0.1", ""):
            with self.subTest(url), self.assertRaises(ValueError):
                Line(url, TOKENS["first"])

    async def test_a_stream_that_was_read_to_its_length_is_no_outage(self):
        self.enterContext(mock.patch.object(exchange, "EVENTS_OF_A_STREAM", 3))
        await self.begin()
        await self.line()
        for id in ("c1", "c2", "c3"):
            self.shows(id, "ringing")
            self.shows(id, "ended", cause="remote", ms=None)
            await asyncio.sleep(1)
        self.assertGreater(self.front.count("events"), 1)
        self.assertEqual(self.told(), [("INFO", "connected to HOST")])

    async def test_audio_that_is_refused_is_one_line_for_each_call(self):
        self.front.fates = lambda kind: Fate(forged=(503, b"+15550100199"))
        self.front.give("events", Fate())
        self.front.give("answer", Fate())
        program = await self.rings()
        await self.over(program, Ended("unattended"))
        self.assertGreater(self.front.count("audio"), 5)
        self.assertEqual(
            self.told()[1:], [("WARNING", "no audio of c7 from HOST: status 503")]
        )

    async def test_audio_that_nobody_answers_is_a_line(self):
        self.front.give("audio", Fate(never_comes=True))
        await self.greeted()
        self.assertEqual(
            self.told()[1:], [("WARNING", "no audio of c7 from HOST: no reply")]
        )

    async def test_a_take_that_has_to_wait_is_no_line(self):
        self.answer_after, self.active_first = 3, True
        taker = await self.taking()
        await self.rings()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        self.assertGreater(self.front.count("take"), 1)
        self.assertEqual({level for level, _ in self.told()}, {"INFO"})


class Strangers(Scene):
    others = "serve"

    async def test_the_call_of_a_number_that_is_not_listed(self):
        await self.begin()
        program = await self.answering()
        self.phone.call("c7", "ringing", STRANGER)
        await asyncio.wait_for(program.had.wait(), 5)
        self.assertEqual(program.call.caller, "stranger")


class Broken(Scene):
    def paused(self) -> None:
        tries = [passed.at for passed in self.front.of("audio")]
        gaps = [b - a for a, b in itertools.pairwise(tries)]
        self.assertGreater(min(gaps), 0.499)

    async def test_a_websocket_that_breaks_is_opened_again(self):
        program = await self.greeted()
        await program.sounds[0].send(HELLO * 5)
        mark = await program.sounds[0].mark()
        broke = self.now()
        self.front.cut("audio")
        self.assertFalse(await asyncio.wait_for(mark, 5))
        await self.goes_on(program, 6)
        self.assertEqual([audio.resumed for audio in program.sounds], [False, True])
        self.assertGreater(self.front.of("audio")[1].at - broke, 0.499)
        await self.hangs_up(program)

    async def test_the_first_audio_that_a_program_gets_is_not_resumed(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        async with (await anext(line.rings())).answer() as call:
            for _ in range(2):
                await asyncio.sleep(1)
                self.front.cut("audio")
            await asyncio.sleep(1)
            self.assertFalse((await anext(call.audio)).resumed)
            for _ in range(2):
                self.front.cut("audio")
                await asyncio.sleep(1)
            self.assertTrue((await anext(call.audio)).resumed)

    async def test_a_handshake_that_breaks_is_sent_again_after_a_pause(self):
        program = await self.greeted()
        self.front.give("audio", *[Fate(never_comes=True)] * 3)
        self.front.cut("audio")
        await self.until(lambda: len(program.sounds) == 2, 5)
        self.assertEqual(self.front.count("audio"), 5)
        self.paused()

    async def test_a_websocket_that_breaks_while_the_answer_waits(self):
        self.answer_after, self.active_first = 6, True
        program = await self.rings()
        await asyncio.sleep(0.5)
        self.front.cut("audio")
        await asyncio.wait_for(program.greeted.wait(), 15)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_network_that_is_out_for_eight_seconds(self):
        program = await self.greeted()
        self.front.clear.clear()
        await asyncio.sleep(8)
        self.front.clear.set()
        await asyncio.sleep(3)
        await self.goes_on(program, 6)
        self.paused()
        await self.hangs_up(program)

    async def test_connections_that_die_without_a_sign(self):
        program = await self.greeted()
        self.front.strand()
        await asyncio.sleep(12)
        self.assertEqual(len(program.sounds), 2)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_connection_that_only_the_service_saw_breaking(self):
        program = await self.greeted()
        (audio,) = self.front.of("audio")
        audio.stranded = True
        audio.service.transport.abort()
        broke = self.now()
        await self.goes_on(program, 8)
        self.assertEqual(len(program.sounds), 2)
        self.assertLess(self.front.of("audio")[1].at - broke, 3.6)

    async def test_a_connection_that_stalls_for_a_second_is_kept(self):
        draw = random.Random(1)
        shakes = lambda: 1 if draw.random() < 0.05 else draw.uniform(0, 0.3)
        self.front.give("audio", Fate(chunk=shakes))
        await self.goes_on(await self.greeted(), 120)
        self.assertEqual(self.front.count("audio"), 1)

    async def test_a_slow_connection_is_kept_while_no_frame_comes(self):
        self.front.give("audio", Fate(before=0.3, after=0.3, chunk=lambda: 0.3))
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 5)
        await asyncio.sleep(30)
        self.assertEqual(self.front.count("audio"), 1)
        self.shows("c9", "active")
        await self.until(lambda: program.heard, 1)

    async def test_a_stall_of_a_second_is_borne_while_no_frame_comes(self):
        program = await self.greeted()
        self.shows("c7", "held", explained=True)
        await asyncio.sleep(0.8)
        self.front.clear.clear()
        await asyncio.sleep(1)
        self.front.clear.set()
        await asyncio.sleep(3)
        self.assertEqual(self.front.count("audio"), 1)
        self.shows("c7", "active")
        await self.goes_on(program, 1)

    async def test_a_link_that_is_silent_for_eight_seconds(self):
        program = await self.greeted()
        await self.drop(self.pumping)
        await asyncio.sleep(8)
        self.pumping = self.keep(self.pump(self.wire))
        await self.goes_on(program, 3)
        await self.hangs_up(program)

    async def test_a_link_that_drops_in_the_call(self):
        program = await self.greeted()
        await self.drop(self.pumping)
        self.wire.drop()
        await self.over(program, Ended("audio_link"))

    async def test_a_link_that_is_out_while_the_answer_is_slow(self):
        self.answer_after, self.active_first = 7, True
        program = await self.rings(sound=False)
        await asyncio.sleep(8)
        await self.sound()
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.goes_on(program, 6)
        self.paused()
        await self.hangs_up(program)

    async def test_a_link_that_comes_four_seconds_after_the_answer(self):
        program = await self.rings(sound=False)
        await asyncio.sleep(4)
        await self.sound()
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.goes_on(program, 6)
        await self.hangs_up(program)

    async def test_a_link_that_never_comes(self):
        program = await self.rings(sound=False)
        await self.over(program, Ended("unattended"))
        self.paused()

    async def test_a_phone_that_is_out_of_reach_for_good(self):
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 1))
        program = await self.greeted()
        self.phone.close()
        await asyncio.sleep(12)
        self.phone = await self.up()
        self.phone.call("c7", "ended", NUMBER, cause="link", ms=900)
        self.phone.calls()
        await self.over(program, Ended("link"))
        self.paused()

    async def test_a_phone_that_comes_back_in_time(self):
        program = await self.greeted()
        self.phone.close()
        await asyncio.sleep(8)
        self.phone = await self.up()
        self.keep(self.handset(self.phone))
        self.keep(self.beat(self.phone))
        self.listed(self.phone, "active", answered=True)
        await self.goes_on(program, 3)
        await self.hangs_up(program)

    async def test_an_end_while_no_websocket_is_open(self):
        program = await self.greeted()
        self.front.cut("audio")
        await asyncio.sleep(0.1)
        await self.hangs_up(program)
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_service_that_starts_again_ends_the_hold(self):
        program = await self.greeted()
        self.front.cut()
        await self.starts_again()
        await self.over(program, Lost("restarted"))

    async def test_a_call_that_still_rings_after_a_restart_is_offered_anew(self):
        self.outcome = "failed"
        program = await self.rings()
        await self.until(lambda: len(self.refusals) == 2)
        self.outcome = "executed"
        self.front.cut()
        await self.starts_again()
        await asyncio.wait_for(program.greeted.wait(), 15)


class Answers(Scene):
    async def test_the_call_is_active_before_a_slow_reply(self):
        self.answer_after, self.active_first = 7, True
        began = self.now()
        program = await self.greeted()
        self.assertLess(self.front.of("audio")[0].at - began, 1)
        await self.goes_on(program, 8)
        self.assertEqual(self.front.count("audio"), 1)
        await self.hangs_up(program)

    async def test_a_phone_that_refused_the_answer_is_asked_again(self):
        self.outcome = "failed"
        program = await self.rings()
        await self.until(lambda: len(self.refusals) == 3)
        self.outcome = "executed"
        await asyncio.wait_for(program.greeted.wait(), 15)
        keys = [passed.asked["client_key"] for passed in self.front.of("answer")]
        self.assertEqual(len(set(keys)), len(keys))
        self.assertEqual(len(program.calls), 1)
        self.assertGreater(self.answers[1] - self.refusals[0], 0.499)

    async def test_a_phone_that_is_busy_is_asked_again_every_few_seconds(self):
        self.outcome, self.answer_after = "failed", 5
        busy = {"error": "busy", "run": self.run, "rev": 0, "call": None}
        self.front.give("answer", Fate(forged_after=(409, busy)))
        await self.rings(sound=False)
        await self.until(lambda: len(self.answers) == 2)
        self.assertGreater(self.answers[1] - self.refusals[0], 1.99)

    async def test_an_answer_beside_an_end_is_sent_every_few_seconds(self):
        program = await self.answers_beside_an_end(times=20)
        await asyncio.sleep(6.2)
        self.assertLessEqual(self.front.count("answer"), 3)
        self.shows("c7", "ended", cause="remote", ms=None)
        await self.gets_nothing(program, Ended("remote"))
        self.assertEqual((self.front.count("end"), self.asked_for), (0, []))

    async def test_an_answer_is_sent_again_after_an_end_that_the_phone_refused(self):
        program = await self.answers_beside_an_end(times=1)
        await asyncio.wait_for(program.greeted.wait(), 6)
        self.assertEqual(self.asked_for, ["answer"])

    async def answers_beside_an_end(self, times: int) -> Program:
        await self.begin()
        self.shows("c7", "ringing")
        await self.said("call c7 rings")
        ending = {"error": "ending", "run": self.run, "rev": 1}
        refusal = Fate(forged=(409, ending | {"call": await self.service_says()}))
        self.front.give("answer", *[refusal] * times)
        return await self.answering()

    async def test_an_answer_without_a_reply_is_sent_again_with_its_key(self):
        self.front.give("answer", Fate(never_comes=True))
        program = await self.greeted()
        first, second = self.front.of("answer")
        self.assertEqual(first.asked, second.asked)
        await self.hangs_up(program)

    async def test_an_answer_that_is_lost_without_a_sign_is_sent_again(self):
        self.front.give("answer", Fate(late=asyncio.Event()))
        await self.begin()
        program = await self.answering()
        self.shows("c7", "ringing")
        await asyncio.wait_for(program.greeted.wait(), 5)
        first, second = self.front.of("answer")
        self.assertEqual(first.asked, second.asked)

    async def test_an_answer_that_the_phone_takes_long_for_is_not_sent_again(self):
        self.answer_after = 9
        program = await self.rings(sound=False)
        await asyncio.sleep(8)
        self.assertGreater(self.front.count("read"), 2)
        await self.sound()
        await asyncio.wait_for(program.greeted.wait(), 5)
        self.assertEqual(self.front.count("answer"), 1)

    async def test_an_end_that_is_lost_without_a_sign_is_sent_again(self):
        self.front.give("end", Fate(late=asyncio.Event()))
        program = await self.greeted()
        over = await asyncio.wait_for(program.call.end(), 65)
        self.assertEqual(over, Ended("client"))

    async def test_an_end_that_the_phone_takes_long_for_is_sent_once(self):
        self.end_after = 14
        program = await self.greeted()
        over = await asyncio.wait_for(program.call.end(), 20)
        self.assertEqual((over, self.front.count("end")), (Ended("client"), 1))

    async def test_an_end_that_the_service_has_is_not_sent_again(self):
        await self.ends_once()

    async def test_an_end_without_the_word_of_the_phone_is_not_sent_again(self):
        unknown = {"error": "unknown", "run": self.run, "rev": 0, "call": None}
        self.front.give("end", Fate(forged_after=(504, unknown)))
        await self.ends_once()

    async def ends_once(self) -> None:
        self.ends_there = False
        program = await self.greeted()
        ending = self.keep(program.call.end())
        await asyncio.sleep(10)
        self.assertEqual(self.front.count("end"), 1)
        self.shows("c7", "ended", cause="host", ms=900)
        self.assertEqual(await ending, Ended("client"))

    async def test_another_client_was_faster(self):
        self.answer_after = 1
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        self.assertEqual((await self.second.answer())[0], 200)
        program = Program(line)
        await program.talks(ring.answer())
        await self.gets_nothing(program, Lost("answered"))
        self.assertEqual(self.asked_for, ["answer"])


class Two(Scene):
    async def test_two_programs_of_one_token_answer_together(self):
        self.answer_after = 1
        await self.begin()
        one, two = await self.answering(), await self.answering()
        self.shows("c7", "ringing")
        await asyncio.sleep(20)
        winner, loser = (one, two) if one.calls else (two, one)
        self.assertEqual((winner.not_held, loser.calls), ([], []))
        self.assertEqual(loser.not_held, [Lost("answered")])
        self.assertEqual(self.front.count("audio"), 1)
        await self.goes_on(winner, 7)
        await self.hangs_up(winner)
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_two_clients_wait_after_the_phone_refused_either_of_them(self):
        self.outcome, self.answer_after = "failed", 0.3
        await self.begin()
        await self.answering()
        await self.answering(name="second")
        self.shows("c7", "ringing")
        await asyncio.sleep(20)
        asked = [
            op["ref"] for op in self.recorded.records("op") if op["op"] == "call.answer"
        ]
        turns = sum(one != next for one, next in itertools.pairwise(asked))
        self.assertGreater(turns, 3)
        refused_before: set[str] = set()
        for who, at, refused in zip(asked, self.answers, [0, *self.refusals]):
            if who in refused_before:
                self.assertGreater(at - refused, 0.499, who)
            refused_before.add(who)

    async def test_another_program_of_the_token_takes_the_call(self):
        holder = await self.greeted()
        taker = await self.taking("first")
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.over(holder, Lost("taken"))
        await self.goes_on(taker, 7)
        self.assertEqual(self.asked_for, ["answer"])


class Taken(Scene):
    async def test_a_line_takes_the_call_of_another_line(self):
        holder = await self.greeted()
        taker = await self.taking()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.over(holder, Lost("taken"))
        self.assertEqual(self.played.count(b"\x02\x00"), RATE)
        self.front.cut("take")
        await asyncio.sleep(7)
        self.assertEqual(self.front.count("take"), 1)
        self.assertEqual((await self.service_says(name="second"))["held_by"], "you")
        self.assertEqual(self.asked_for, ["answer"])
        self.assertEqual(await taker.call.end(), Ended("client"))
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_take_waits_until_the_phone_confirmed_the_answer(self):
        self.answer_after, self.active_first = 3, True
        taker = await self.taking()
        await self.rings()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        first, second = self.front.of("take")
        self.assertGreater(second.at - first.at, 2.5)

    async def test_a_take_beside_an_end_is_sent_every_few_seconds(self):
        self.ends_there = False
        holder = await self.greeted()
        ending = self.keep(holder.call.end())
        await (await self.front.nth(1, "end")).status
        front = await self.between()
        taker = await self.taking(front=front)
        await asyncio.sleep(6.2)
        self.assertLessEqual(front.count("take"), 3)
        self.shows("c7", "ended", cause="host", ms=900)
        await self.gets_nothing(taker, Ended("client"))
        self.assertEqual(await ending, Ended("client"))

    async def test_a_take_is_sent_again_after_an_end_that_the_phone_refused(self):
        await self.greeted()
        ending = {"error": "ending", "run": self.run, "rev": 1}
        front = await self.between()
        front.give(
            "take", Fate(forged=(409, ending | {"call": await self.service_says()}))
        )
        taker = await self.taking(front=front)
        await asyncio.wait_for(taker.greeted.wait(), 6)

    async def test_a_client_that_may_not_take_calls_leaves_the_call_alone(self):
        taker = await self.taking("third")
        holder = await self.greeted()
        await self.goes_on(holder, 6)
        self.assertEqual(taker.not_held, [Refused(409, "held_by_another")])
        self.assertEqual(self.front.count("take"), 1)
        await self.hangs_up(holder)

    async def test_a_take_without_a_reply_is_sent_again_and_takes_once(self):
        self.front.give("take", Fate(reply_is_lost=True))
        await self.greeted()
        taker = await self.taking()
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.goes_on_for(taker, "second")
        live = self.desk._calls["c7"]
        assert live.held is not None
        holds = [*(past.began for past in self.past()), live.held.hold.began]
        self.assertEqual(holds, ["answer", "take"])

    async def goes_on_for(self, program: Program, name: str) -> None:
        before = len(program.heard)
        await asyncio.sleep(6)
        shown = await self.service_says(name=name)
        self.assertEqual((shown["state"], shown["held_by"]), ("active", "you"))
        self.assertGreater(len(program.heard), before)


class Dials(Scene):
    async def test_a_program_places_a_call_and_talks_from_the_pickup(self):
        await self.begin()
        program = await self.dialing()
        await asyncio.sleep(2 * self.reopen_s)
        self.assertEqual((self.front.count("audio"), program.sounds), (1, []))
        self.shows("c9", "active")
        await asyncio.wait_for(program.greeted.wait(), 15)
        self.assertEqual(self.played.count(b"\x01\x00"), RATE)
        await self.goes_on(program, 6)
        await self.hangs_up(program)
        self.assertEqual(self.front.count("audio"), 1)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_call_that_nobody_picks_up_ends_with_the_time_limit(self):
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.done.wait(), RING + 15)
        self.assertEqual(program.call.over, Ended("time_limit"))
        self.assertEqual(program.sounds, [])
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_the_dialer_hangs_up_before_the_pickup(self):
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 2)
        await self.hangs_up(program)
        self.assertEqual(program.sounds, [])
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_reply_that_is_lost_brings_the_same_call_and_dials_once(self):
        self.front.give("dial", Fate(reply_is_lost=True))
        await self.begin()
        program = await self.dialing()
        await asyncio.sleep(2)
        self.assertEqual(program.call.id, "c9")
        self.assertEqual(self.asked_for, ["dial"])

    async def test_a_refusal_that_takes_longer_than_a_read_comes(self):
        self.front.fates = lambda kind: Fate(after=9 if kind == "dial" else 0)
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        await self.gets_nothing(await self.dialing(), Refused(409, "busy"))

    async def test_a_dial_that_is_lost_without_a_sign_is_sent_again(self):
        self.front.give("dial", Fate(late=asyncio.Event()))
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 15)
        self.assertEqual((self.front.count("dial"), self.asked_for), (2, ["dial"]))

    async def test_a_program_that_starts_again_gets_the_call_that_it_placed(self):
        await self.begin()
        self.assertEqual((await self.first.dial(NUMBER, "key-1"))[1]["state"], "placed")
        program = await self.dialing("key-1")
        await asyncio.sleep(2 * self.reopen_s)
        self.shows("c9", "active")
        await asyncio.wait_for(program.greeted.wait(), 15)
        await self.goes_on(program, 6)
        await self.hangs_up(program)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_another_line_takes_a_placed_call_once_it_was_picked_up(self):
        await self.begin()
        taker = await self.taking()
        program = await self.dialing()
        await asyncio.sleep(3)
        self.assertEqual(self.front.count("take"), 0)
        self.shows("c9", "active")
        await asyncio.wait_for(taker.greeted.wait(), 15)
        await self.over(program, Lost("taken"))
        self.assertEqual(self.front.count("take"), 1)
        self.assertEqual(self.played.count(b"\x02\x00"), RATE)

    async def test_a_dial_that_the_service_refuses_dials_nothing(self):
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        await self.gets_nothing(await self.dialing(), Refused(409, "busy"))
        self.shows("c7", "ended", cause="remote", ms=None)
        await asyncio.sleep(0.5)
        self.desk._clients["first"] = Rights("first")
        await self.gets_nothing(await self.dialing(), Refused(403, "dial_not_allowed"))
        self.assertEqual(self.asked_for, [])

    async def test_a_phone_that_does_not_dial(self):
        self.outcome = "failed"
        await self.begin()
        await self.gets_nothing(await self.dialing(), NotPlaced("rejected"))
        self.assertEqual(self.front.count("audio"), 0)

    async def test_a_dial_without_an_answer_is_left_to_the_program(self):
        self.rings_there = False
        await self.begin()
        await self.gets_nothing(await self.dialing(), Unsure())
        await asyncio.sleep(120)
        self.assertEqual((self.front.count("dial"), self.asked_for), (1, ["dial"]))

    async def test_a_key_that_dialed_another_number_is_refused(self):
        await self.begin()
        self.numbers.allow(STRANGER)
        program = await self.dialing("key-1")
        await asyncio.wait_for(program.had.wait(), 5)
        await self.hangs_up(program)
        line = await self.line()
        with self.assertRaises(NotHeld) as failed:
            async with line.dial(STRANGER, "key-1"):
                self.fail("one key dialed two numbers")
        self.assertEqual(failed.exception.over, Refused(409, "idempotency_conflict"))

    async def test_one_line_dials_with_a_key_once_at_a_time(self):
        await self.begin()
        line = await self.line()
        async with line.dial(NUMBER, "key-1"):
            with self.assertRaises(ValueError):
                async with line.dial(NUMBER, "key-1"):
                    self.fail("two dials have one key")

    async def test_a_call_that_the_phone_shows_late_is_the_one_of_the_dial(self):
        self.rings_there = False
        await self.begin()
        program = await self.dialing()
        await asyncio.sleep(5)
        self.shows("c9", "dialing")
        await asyncio.wait_for(program.had.wait(), 5)


if __name__ == "__main__":
    unittest.main()
