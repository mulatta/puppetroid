import asyncio
import itertools
import unittest
from unittest import mock

from bench import NUMBER, STRANGER, TOKENS
from between import Between, Fate, Passed
from line_scene import OTHER, Program, Scene

from puppetroid.adapter.call_service.call import Client as Rights
from puppetroid.call_client import exchange
from puppetroid.call_client.line import (
    Ended,
    Line,
    Lost,
    NotHeld,
    NotPlaced,
    Refused,
    Unsure,
)


def failure(name: str) -> dict[str, object]:
    return {"error": name, "run": None, "rev": None, "call": None}


UNKNOWN_TOKEN = (401, failure("unauthorized"))


class Ending(Scene):
    async def still_rings(self) -> None:
        shown = await self.service_says()
        self.assertEqual((shown["state"], shown["held_by"]), ("ringing", None))

    async def test_f1_an_end_that_comes_after_the_release_declines_nothing(self):
        self.outcome, self.answer_after = "failed", 3
        gate = asyncio.Event()
        self.front.give("end", Fate(late=gate))
        program = await self.rings()
        await asyncio.wait_for(program.had.wait(), 1)
        ending = self.keep(program.call.end())
        end = await self.front.nth(1, "end")
        await self.until(lambda: self.refusals)
        self.assertEqual(await ending, Lost("released"))
        gate.set()
        self.assertEqual(await end.status, 409)
        await self.still_rings()
        self.assertEqual(self.asked_for, ["answer"])

    async def test_an_end_after_the_release_was_seen_declines_nothing(self):
        self.outcome, self.answer_after = "failed", 1
        program = await self.rings()
        await self.until(lambda: self.refusals)
        await self.until(lambda: program.known.calls["c7"].free)
        over = await asyncio.wait_for(program.call.end(), 1)
        self.assertEqual(over, Lost("released"))
        await self.still_rings()
        self.assertEqual(self.asked_for, ["answer"])

    async def test_f7_an_end_sent_again_spares_the_call_that_another_program_took(self):
        gate = asyncio.Event()
        self.front.give("end", Fate(forged=(503, "busy")), Fate(late=gate))
        program = await self.greeted()
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(program.call.end(), 0.2)
        again = await self.front.nth(2, "end")
        other = await self.taking("first", front=await self.between())
        await asyncio.wait_for(other.greeted.wait(), 5)
        gate.set()
        self.assertEqual(await again.status, 409)
        await self.over(program, Lost("taken"))
        await self.goes_on(other, 6)

    async def test_f7_a_late_end_spares_the_call_that_was_taken_back(self):
        gate = asyncio.Event()
        self.front.give("end", Fate(late=gate))
        program = await self.greeted()
        ending = self.keep(program.call.end())
        late = await self.front.nth(1, "end")
        taker = await self.second.take()
        self.assertEqual(await ending, Lost("taken"))
        self.desk._clients["first"] = Rights("first", take=True)
        again = await self.taking("first", front=await self.between())
        await asyncio.wait_for(again.greeted.wait(), 5)
        gate.set()
        self.assertEqual(await late.status, 409)
        await self.goes_on(again, 6)
        await taker.close()

    async def test_f7_an_end_goes_on_when_its_whole_task_is_cancelled(self):
        self.front.give("end", Fate(forged=(503, "busy")))
        await self.begin()
        line = await self.line()

        async def dials_and_ends() -> None:
            async with line.dial(NUMBER) as call:
                await call.end()

        task = asyncio.create_task(dials_and_ends())
        await self.front.nth(1, "end")
        await asyncio.sleep(0.1)
        await self.drop(task)
        await self.until(lambda: "end" in self.asked_for, 5)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_an_end_cancelled_while_the_answer_is_under_way_goes_on(self):
        self.answer_after = 2
        program = await self.rings()
        await asyncio.wait_for(program.had.wait(), 1)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(program.call.end(), 0.2)
        await self.over(program, Ended("client"))
        self.assertEqual(self.asked_for, ["answer", "end"])

    async def test_a_call_that_the_service_forgot_is_gone(self):
        program = await self.greeted()
        self.desk._calls.clear()
        self.front.cut("audio")
        await self.over(program, Lost("gone"))

    async def test_an_end_that_a_gateway_refused_is_sent_again(self):
        refusals = (404, b""), (418, failure("teapot")), (429, b"")
        self.front.give("end", *[Fate(forged=refusal) for refusal in refusals])
        program = await self.greeted()
        self.assertEqual(await program.call.end(), Ended("client"))
        self.assertEqual(self.front.count("end"), 4)

    async def test_an_end_that_brings_a_401_is_not_repeated(self):
        await self.refuses_the_end(401, b"", None)

    async def test_an_end_that_is_an_invalid_request_is_not_repeated(self):
        await self.refuses_the_end(400, failure("invalid_request"), "invalid_request")

    async def refuses_the_end(self, status: int, said: object, error: str | None):
        self.front.give("end", Fate(forged=(status, said)))
        program = await self.greeted()
        over = await asyncio.wait_for(program.call.end(), 5)
        self.assertEqual(over, Refused(status, error))
        await asyncio.sleep(3)
        self.assertEqual(self.front.count("end"), 1)


class Answering(Scene):
    async def test_an_answer_is_given_up_again_when_the_call_shows_again(self):
        gate = asyncio.Event()
        self.front.give("answer", Fate(late=gate))
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        program = Program(line)
        self.keep(program.talks((await anext(line.rings())).answer()))
        late = await self.front.nth(1, "answer")
        self.numbers.deny(NUMBER)
        await self.second.show()
        await self.gets_nothing(program, Lost("withdrawn"))
        self.assertEqual(await (await self.front.nth(1, "end")).status, 404)
        await asyncio.sleep(3)
        self.assertEqual(self.front.count("end"), 1)
        self.numbers.allow(NUMBER)
        await self.second.show()
        self.assertEqual(await (await self.front.nth(2, "end")).status, 409)
        gate.set()
        self.assertEqual(await late.status, 409)
        self.assertEqual((line._exchange.errands, self.asked_for), ([], []))

    async def test_f8_an_answer_that_comes_after_it_was_given_up_holds_nothing(self):
        gate = asyncio.Event()
        self.front.give("answer", Fate(late=gate))
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        program = Program(line)
        task = asyncio.create_task(program.talks(ring.answer()))
        late = await self.front.nth(1, "answer")
        await self.drop(task)
        end = await self.front.nth(1, "end")
        self.assertEqual(await end.status, 409)
        gate.set()
        self.assertEqual(await late.status, 409)
        await asyncio.sleep(6)
        shown = await self.service_says()
        self.assertEqual((shown["state"], shown["held_by"]), ("ringing", None))
        self.assertEqual((program.calls, self.asked_for), ([], []))
        self.assertEqual(line._exchange.errands, [])

    async def test_an_error_that_is_new_ends_the_answer(self):
        self.front.give("answer", Fate(forged=(418, failure("teapot"))))
        program = await self.rings()
        await self.gets_nothing(program, Refused(418, "teapot"))
        self.assertEqual(self.front.count("answer"), 1)

    async def test_an_error_of_a_gateway_after_the_phone_answered(self):
        self.front.give("answer", Fate(forged_after=(502, "bad gateway")))
        program = await self.greeted()
        self.assertEqual(self.asked_for, ["answer"])
        await self.hangs_up(program)

    async def test_an_error_of_a_gateway_that_passed_nothing_on(self):
        self.front.give("answer", *[Fate(forged=(502, "bad gateway"))] * 3)
        program = await self.greeted()
        self.assertEqual(self.front.count("answer"), 4)
        await self.hangs_up(program)

    async def test_a_reply_that_is_no_call_is_no_reply(self):
        self.front.give("answer", Fate(forged=(200, "busy")))
        program = await self.greeted()
        self.assertEqual(self.front.count("answer"), 2)
        await self.hangs_up(program)

    async def test_audio_ends_for_a_program_that_left_at_once(self):
        await self.begin()
        line = await self.line()
        self.shows("c7", "ringing")
        ring = await anext(line.rings())
        async with ring.answer() as call:
            pass
        with self.assertRaises(StopAsyncIteration):
            await asyncio.wait_for(anext(call.audio), 5)


class Taking(Scene):
    takers = frozenset({"first", "second"})

    async def test_f2_a_take_is_not_undone_by_an_older_read(self):
        never, held_back = asyncio.Event(), asyncio.Event()
        front = await self.between()
        front.give("take", Fate(late=never))
        front.give("read", Fate(held_back=held_back))
        await self.greeted()
        program = await self.taking(front=front)
        await front.nth(1, "take")
        await (await self.second.take()).close()
        await (await self.first.take()).close()
        read = await front.nth(1, "read")
        self.assertEqual(await read.status, 200)
        await asyncio.wait_for(program.had.wait(), 2)
        held_back.set()
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.stays(program)

    async def stays(self, program: Program) -> None:
        await asyncio.sleep(6)
        shown = await self.service_says(name="second")
        self.assertEqual((shown["state"], shown["held_by"]), ("active", "you"))
        self.assertIsNone(program.call.over)

    async def test_f2_a_take_is_not_done_by_another_program_of_the_token(self):
        never, front = asyncio.Event(), await self.between()
        front.give("take", Fate(late=never))
        await self.greeted()
        program = await self.taking(front=front)
        await front.nth(1, "take")
        await (await self.second.take()).close()
        await self.until(lambda: program.known.calls["c7"].held_by == "you")
        await asyncio.sleep(1)
        self.assertEqual(program.calls, [])
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.stays(program)

    async def test_f2_a_call_that_a_line_lost_is_not_offered_to_take(self):
        program = await self.greeted()
        self.keep(program.takes())
        await self.second.take()
        await self.over(program, Lost("taken"))
        await asyncio.sleep(3)
        self.assertEqual(self.front.count("take"), 0)

    async def test_an_old_event_after_a_take_changes_nothing(self):
        front = await self.between()
        await self.greeted()
        line = await self.line("second", front)
        elsewhere = await anext(line.elsewhere())
        front.of("events")[0].fate.chunk = lambda: 1.5
        self.numbers.deny(NUMBER)
        await self.second.show()
        self.numbers.allow(NUMBER)
        await self.second.show()
        program = Program(line)
        self.keep(program.talks(elsewhere.take()))
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.stays(program)

    async def test_a_take_that_waits_ends_when_the_token_is_gone(self):
        self.answer_after, self.active_first = 30, True
        front = await self.between()
        await self.rings()
        line = await self.line("second", front)
        elsewhere = await anext(line.elsewhere())
        program = Program(line)
        self.keep(program.talks(elsewhere.take()))
        await front.nth(1, "take")
        await asyncio.sleep(1)
        front.fates = lambda kind: Fate(forged=UNKNOWN_TOKEN)
        front.cut("events")
        await asyncio.wait_for(program.done.wait(), 5)
        self.assertEqual(program.not_held, [Refused(401, "unauthorized")])

    async def test_a_refused_stream_leaves_a_take_that_is_under_way(self):
        front = await self.between()
        await self.greeted()
        line = await self.line("second", front)
        elsewhere = await anext(line.elsewhere())
        front.give("take", Fate(after=1.1))
        front.give("events", Fate(forged=UNKNOWN_TOKEN))
        program = Program(line)
        self.keep(program.talks(elsewhere.take()))
        await front.nth(1, "take")
        front.cut("events")
        await asyncio.wait_for(program.greeted.wait(), 5)
        await self.stays(program)


class Sounding(Scene):
    others = "serve"

    async def test_f5_audio_comes_back_while_the_number_moves_on_and_off_the_list(self):
        program = await self.greeted()
        self.front.fates = lambda kind: Fate(after=1 if kind == "read" else 0)
        self.keep(self.moves())
        await asyncio.sleep(1)
        broke = self.now()
        self.front.cut("audio")
        again = await self.front.nth(2, "audio")
        self.assertLess(again.at - broke, 1)
        await self.goes_on(program, 6)

    async def moves(self) -> None:
        while True:
            for change in (self.numbers.deny, self.numbers.allow):
                change(NUMBER)
                await self.second.show()
                await asyncio.sleep(0.4)

    async def test_audio_comes_back_while_the_stream_breaks_again_and_again(self):
        program = await self.greeted()
        self.front.fates = lambda kind: Fate(after=1 if kind == "read" else 0)
        breaking = self.keep(self.breaks())
        self.front.cut("audio")
        await self.goes_on(program, 6)
        self.assertEqual(self.front.count("audio"), 2)
        await self.drop(breaking)

    async def breaks(self) -> None:
        while True:
            self.front.cut("events")
            await asyncio.sleep(0.7)

    async def test_a_handshake_that_comes_late_does_not_cost_the_call(self):
        program = await self.greeted()
        self.front.give("audio", Fate(before=2.8))
        self.front.cut("audio")
        await self.until(lambda: len(program.sounds) == 2)
        await self.goes_on(program, 8)
        self.assertEqual(self.front.count("audio"), 4)

    async def test_a_hold_that_is_over_gets_no_websocket_again(self):
        slow = {"read": 1.9}
        self.front.give("events", Fate(chunk=lambda: 4))
        self.front.fates = lambda kind: Fate(after=slow.get(kind, 0))
        program = await self.greeted()
        self.assertEqual(self.front.count("audio"), 1)
        taker = await self.second.take()
        await self.over(program, Lost("taken"))
        self.assertEqual(self.front.count("audio"), 1)
        await taker.close()

    async def test_a_handshake_that_a_bare_401_refuses_is_final(self):
        await self.refuses_the_audio(401)

    async def test_a_handshake_that_a_bare_404_refuses_is_final(self):
        await self.refuses_the_audio(404)

    async def test_a_handshake_that_a_bare_426_refuses_is_final(self):
        await self.refuses_the_audio(426)

    async def test_a_handshake_that_a_404_of_a_new_name_refuses_is_final(self):
        await self.refuses_the_audio(404, "teapot")

    async def refuses_the_audio(self, status: int, error: str | None = None) -> None:
        said = b"" if error is None else failure(error)
        self.front.give("audio", *[Fate(forged=(status, said))] * 3)
        program = await self.rings()
        await self.over(program, Refused(status, error))
        await asyncio.sleep(2)
        self.assertEqual(self.front.count("audio"), 1)

    async def test_a_newer_websocket_of_the_hold_stops_an_end_too(self):
        self.front.give("end", Fate(after=0.7, forged=(503, "busy")))
        program = await self.greeted()
        ending = self.keep(program.call.end())
        await self.front.nth(1, "end")
        newer = await self.first.talk()
        self.assertEqual(await ending, Lost("replaced"))
        await asyncio.sleep(3)
        self.assertEqual((self.front.count("end"), self.asked_for), (1, ["answer"]))
        await newer.close()

    async def test_a_newer_websocket_of_the_hold_stops_this_one(self):
        program = await self.greeted()
        newer = await self.first.talk()
        await self.over(program, Lost("replaced"))
        await asyncio.sleep(3)
        self.assertEqual((self.front.count("audio"), self.asked_for), (1, ["answer"]))
        await newer.close()


class Dialing(Scene):
    takers = frozenset({"first"})

    async def test_f3_a_call_that_was_taken_stays_with_its_taker_after_100_calls(self):
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 5)
        self.shows("c9", "active")
        await asyncio.wait_for(program.greeted.wait(), 5)
        other = await self.taking("first", front=await self.between())
        await asyncio.wait_for(other.greeted.wait(), 5)
        await self.over(program, Lost("taken"))
        for n in range(101):
            self.shows(f"other-{n}", "ringing")
            self.shows(f"other-{n}", "ended", cause="remote", ms=None)
            await asyncio.sleep(0.05)
        again = Program(program.line)
        await again.talks(program.line.dial(NUMBER, "key-1"))
        await self.gets_nothing(again, Lost("taken"))
        await self.goes_on(other, 6)
        self.assertEqual(other.known.calls["c9"].held_by, "you")

    async def test_f3_a_key_dialed_again_after_leaving_brings_the_call_that_is_over(
        self,
    ):
        await self.begin()
        line = await self.line()
        async with line.dial(NUMBER, "key-1"):
            pass
        await self.until(lambda: "end" in self.asked_for)
        await asyncio.sleep(1)
        with self.assertRaises(NotHeld) as failed:
            async with line.dial(NUMBER, "key-1"):
                self.fail("a call that is over is held")
        self.assertEqual(failed.exception.over, Ended("client"))
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_key_whose_audio_another_program_has_is_left_to_it(self):
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 5)
        self.shows("c9", "active")
        await asyncio.wait_for(program.greeted.wait(), 5)
        newer = await self.first.talk("c9")
        await self.over(program, Lost("replaced"))
        again = Program(program.line)
        await again.talks(program.line.dial(NUMBER, "key-1"))
        await self.gets_nothing(again, Lost("replaced"))
        await asyncio.sleep(3)
        self.assertEqual((self.front.count("audio"), self.asked_for), (1, ["dial"]))
        await newer.close()

    async def test_a_key_that_dialed_another_number_enters_no_call(self):
        first, wrong = await self.dials_another_number(Fate())
        await self.gets_nothing(wrong, Refused(409, "idempotency_conflict"))
        await self.goes_on(first, 6)

    async def test_a_late_refusal_of_a_key_enters_no_call(self):
        first, wrong = await self.dials_another_number(Fate(after=1.5))
        await self.gets_nothing(wrong, Refused(409, "idempotency_conflict"))
        await self.goes_on(first, 6)

    async def test_a_dial_that_is_left_ends_no_call_of_another_number(self):
        first, wrong = await self.dials_another_number(Fate(reply_is_lost=True), 0.3)
        await asyncio.wait_for(wrong.done.wait(), 1)
        await self.goes_on(first, 20)
        self.assertEqual(wrong.line._exchange.errands, [])

    async def dials_another_number(
        self, fate: Fate, patience: float = 60
    ) -> tuple[Program, Program]:
        await self.begin()
        self.numbers.allow(STRANGER)
        first = await self.dialing("key-1")
        await asyncio.wait_for(first.had.wait(), 5)
        self.shows("c9", "active")
        await asyncio.wait_for(first.greeted.wait(), 5)
        front = await self.between()
        front.give("dial", fate)
        wrong = await self.program(hello=OTHER, front=front)
        await self.until(lambda: wrong.known.on("c9"))
        task = self.keep(wrong.talks(wrong.line.dial(STRANGER, "key-1")))
        self.addCleanup(self.touched_nothing, front)
        await asyncio.wait({task}, timeout=patience)
        task.cancel()
        return first, wrong

    def touched_nothing(self, front: Between) -> None:
        self.assertEqual(front.count("audio", "end"), 0)
        self.assertNotIn(b"\x02\x00", bytes(self.played))

    async def test_a_key_of_the_program_enters_its_call_with_the_reply(self):
        self.front.give("dial", Fate(after=9))
        await self.begin()
        program = await self.dialing("key-1")
        await self.until(lambda: "dial" in self.asked_for)
        self.shows("c9", "active")
        await asyncio.sleep(4)
        self.assertEqual((program.calls, self.front.count("audio")), ([], 0))
        await self.gets_nothing(program, Ended("unattended"))

    async def test_one_line_takes_a_key_for_one_number(self):
        self.front.give("dial", Fate(late=asyncio.Event()))
        await self.begin()
        line = await self.line()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2), line.dial(NUMBER, "key-1"):
                self.fail("a dial that never came is held")
        with self.assertRaises(ValueError):
            async with line.dial(STRANGER, "key-1"):
                self.fail("one key dialed two numbers")

    async def test_f4_a_dial_that_was_cancelled_and_asked_again_holds_its_call(self):
        self.front.give("events", Fate(before=2))
        self.front.give("dial", Fate(after=1))
        await self.begin()
        line = await self.line()
        first = Program(line)
        task = asyncio.create_task(first.talks(line.dial(NUMBER, "key-1")))
        await asyncio.sleep(0.5)
        await self.drop(task)
        second = Program(line)
        self.keep(second.talks(line.dial(NUMBER, "key-1")))
        await asyncio.wait_for(second.had.wait(), 2)
        self.shows("c9", "active")
        await asyncio.wait_for(second.greeted.wait(), 5)
        await self.goes_on(second, 6)
        self.assertEqual((first.calls, self.asked_for), ([], ["dial"]))

    async def test_f4_what_is_old_brings_no_call_back_that_ended(self):
        self.front.give("events", Fate(chunk=lambda: 3))
        self.front.give("dial", Fate(after=2.5))
        self.front.fates = lambda kind: Fate(after=1.9 if kind == "read_dial" else 0)
        await self.begin()
        program = await self.dialing()
        await asyncio.sleep(1)
        self.shows("c9", "ended", cause="remote", ms=900)
        await self.gets_nothing(program, Ended("remote"))

    async def picked_up_soon(self, program: Program, after: float) -> None:
        await self.until(lambda: "dial" in self.asked_for)
        await asyncio.sleep(after)
        self.shows("c9", "active")
        await asyncio.wait_for(program.greeted.wait(), 4)
        await self.goes_on(program, 6)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_f6_a_pickup_while_the_stream_is_down_and_the_replies_are_late(self):
        self.front.give("dial", Fate(after=9), Fate(after=8))
        await self.begin()
        program = await self.dialing(None)
        await self.follows(program)
        self.front.give("events", Fate(before=1))
        self.front.cut("events")
        await self.picked_up_soon(program, 0.3)

    async def test_f6_a_pickup_between_two_sendings_of_the_dial(self):
        self.front.give("dial", Fate(reply_is_lost=True), Fate(after=7))
        await self.begin()
        await self.picked_up_soon(await self.dialing(None), 0.2)

    async def test_f6_a_placed_dial_is_heard_while_reads_and_events_are_late(self):
        slow = {"read": 3, "read_dial": 3}
        self.front.give("events", Fate(chunk=lambda: 3))
        self.front.fates = lambda kind: Fate(after=slow.get(kind, 0))
        await self.begin()
        await self.picked_up_soon(await self.dialing(), 0.2)

    async def test_a_pickup_that_only_an_event_shows(self):
        never = {"read", "read_dial"}
        self.front.give("dial", Fate(after=9))
        self.front.fates = lambda kind: Fate(never_comes=kind in never)
        await self.begin()
        await self.picked_up_soon(await self.dialing(None), 0.2)

    async def test_a_pickup_that_only_a_read_shows(self):
        self.front.give("events", *[Fate(never_comes=True)] * 30)
        self.front.give("dial", Fate(after=9))
        await self.begin()
        await self.picked_up_soon(await self.dialing(None), 0.2)

    async def test_f9_a_dial_sent_again_after_the_right_was_taken_brings_its_call(self):
        self.front.give("dial", Fate(reply_is_lost=True))
        self.front.give("events", Fate(before=5))
        await self.begin()
        program = await self.dialing()
        await self.until(lambda: "dial" in self.asked_for)
        self.desk._clients["first"] = Rights("first")
        await asyncio.wait_for(program.had.wait(), 3)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_f9_a_dial_that_may_still_come_stays_unsure_and_is_ended(self):
        gate = asyncio.Event()
        self.front.give("dial", Fate(late=gate))
        await self.begin()
        line = await self.line()
        first = Program(line)
        self.keep(first.talks(line.dial(NUMBER, "key-1")))
        late = await self.front.nth(1, "dial")
        late.program.transport.abort()
        self.desk._clients["first"] = Rights("first")
        await self.gets_nothing(first, Unsure())
        again = Program(line)
        self.keep(again.talks(line.dial(NUMBER, "key-1")))
        await self.gets_nothing(again, Unsure())
        await asyncio.sleep(3)
        self.desk._clients["first"] = Rights("first", dial="listed")
        gate.set()
        await self.until(lambda: self.asked_for == ["dial", "end"], 5)

    async def test_f10_a_dial_that_never_left_is_refused_for_sure(self):
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        self.assertEqual(await self.dials_before_it_listens(), Refused(409, "busy"))

    async def test_f10_a_dial_that_never_left_and_no_phone(self):
        over = await self.dials_before_it_listens()
        self.assertEqual(over, Refused(503, "not_connected"))

    async def dials_before_it_listens(self) -> object:
        late = Between(lambda: int(self.url.rpartition(":")[2]))
        await late.listen()
        url = late.url
        late.server.close()
        await late.server.wait_closed()
        async with Line(url, TOKENS["first"]) as line:
            program = Program(line)
            task = self.keep(program.talks(line.dial(NUMBER)))
            await asyncio.sleep(1.2)
            self.assertFalse(task.done())
            port = int(url.rpartition(":")[2])
            late.server = await asyncio.start_server(late._enter, "127.0.0.1", port)
            self.addAsyncCleanup(late.close)
            await asyncio.wait_for(program.done.wait(), 5)
        self.assertEqual((late.count("dial"), self.asked_for), (1, []))
        return program.not_held[0]

    async def test_a_dial_that_is_refused_without_a_name_is_refused_for_sure(self):
        self.front.give("dial", Fate(forged=(418, b"")))
        await self.begin()
        await self.gets_nothing(await self.dialing(), Refused(418, None))

    async def test_a_refusal_of_the_run_before_is_no_result(self):
        self.front.give("dial", Fate(after=1))
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        program = await self.dialing()
        late = await self.front.nth(1, "dial")
        self.assertEqual(await late.status, 409)
        self.shows("c7", "ended", cause="remote", ms=None)
        self.front.cut("events")
        await self.starts_again()
        await self.until(lambda: program.known.run == self.run)
        await asyncio.wait_for(program.had.wait(), 5)
        self.assertEqual((self.front.count("dial"), self.asked_for), (2, ["dial"]))

    async def test_f10_a_refusal_after_a_lost_refusal_is_unsure(self):
        self.front.give("dial", Fate(reply_is_lost=True))
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        await self.gets_nothing(await self.dialing(), Unsure())
        self.assertEqual(self.asked_for, [])

    async def test_a_dial_whose_reply_is_unreadable_may_have_dialed(self):
        self.front.give("dial", Fate(forged=(200, "busy")))
        await self.begin()
        self.shows("c7", "ringing")
        await asyncio.sleep(0.5)
        await self.gets_nothing(await self.dialing(), Unsure())

    async def test_a_dial_that_names_no_call_is_no_reply(self):
        self.front.give("dial", Fate(forged=(200, {"run": 1, "state": "placed"})))
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 5)
        self.assertEqual(self.asked_for, ["dial"])

    async def test_a_dial_that_was_given_up_is_not_sent_again(self):
        self.front.give("dial", Fate(late=asyncio.Event()))
        self.front.give("read_dial", Fate(after=1.9))
        await self.begin()
        line = await self.line()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2), line.dial(NUMBER, "key-1"):
                self.fail("a dial that never came is held")
        self.front.cut("dial")
        await asyncio.sleep(30)
        self.assertEqual((self.front.count("dial"), self.asked_for), (1, []))

    async def test_a_dial_that_was_given_up_and_comes_late_is_ended(self):
        await self.comes_late(None)

    async def test_a_dial_with_a_key_of_the_program_that_comes_late_is_ended(self):
        await self.comes_late("x+y&z")

    async def comes_late(self, key: str | None) -> None:
        self.front.give("events", *[Fate(never_comes=True)] * 60)
        self.front.give("dial", Fate(before=4.5))
        await self.begin()
        line = await self.line()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2), line.dial(NUMBER, key):
                self.fail("a dial that never came is held")
        self.front.of("dial")[0].program.transport.abort()
        self.assertEqual(await (await self.front.nth(1, "read_dial")).status, 404)
        await self.until(lambda: "end" in self.asked_for, 10)
        self.assertEqual(self.asked_for, ["dial", "end"])
        reads = self.front.of("read_dial")
        self.assertLess(len(reads), 8)
        (sent, *_) = self.front.of("dial")
        for read in reads:
            self.assertEqual(read.asked["client_key"], sent.asked["client_key"])
        await self.until(lambda: not line._exchange.errands)

    async def gives_up(self, line: Line, key: str | None, fate: Fate) -> Passed:
        self.front.give("dial", fate)
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2), line.dial(NUMBER, key):
                self.fail("a dial that never came is held")
        return self.front.of("dial")[-1]

    async def test_a_dial_that_was_given_up_is_ended_as_soon_as_an_event_shows_it(self):
        await self.begin()
        dial = await self.gives_up(await self.line(), "key-1", Fate(before=17))
        dial.program.transport.abort()
        await self.until(lambda: "dial" in self.asked_for)
        await self.until(lambda: "end" in self.asked_for, 1)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_dial_that_was_given_up_is_ended_while_its_reply_is_late(self):
        await self.begin()
        await self.gives_up(await self.line(), "key-1", Fate(before=0.1, after=35))
        await self.until(lambda: "end" in self.asked_for, 3)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_dial_that_comes_after_the_last_look_is_ended(self):
        await self.comes_after_the_last_look(None)

    async def test_a_dial_with_a_key_that_comes_after_the_last_look_is_ended(self):
        await self.comes_after_the_last_look("key-1")

    async def comes_after_the_last_look(self, key: str | None) -> None:
        await self.begin()
        dial = await self.gives_up(await self.line(), key, Fate(before=300))
        dial.program.transport.abort()
        await asyncio.sleep(100)
        looks = self.front.count("read_dial")
        await self.until(lambda: "dial" in self.asked_for, 250)
        self.assertEqual(self.front.count("read_dial"), looks)
        await self.until(lambda: "end" in self.asked_for, 1)
        self.assertEqual(self.asked_for, ["dial", "end"])

    async def test_a_dial_asked_again_after_the_last_look_holds_the_late_call(self):
        gate = asyncio.Event()
        await self.begin()
        line = await self.line()
        dial = await self.gives_up(line, "key-1", Fate(late=gate))
        dial.program.transport.abort()
        await asyncio.sleep(100)
        self.front.give("dial", Fate(late=asyncio.Event()))
        again = Program(line)
        self.keep(again.talks(line.dial(NUMBER, "key-1")))
        await asyncio.sleep(1)
        gate.set()
        await asyncio.wait_for(again.had.wait(), 15)
        self.shows("c9", "active")
        await asyncio.wait_for(again.greeted.wait(), 5)
        await self.goes_on(again, 6)

    async def test_only_the_newest_dials_that_were_given_up_are_kept_in_mind(self):
        self.enterContext(mock.patch.object(exchange, "KEPT_DIALS", 2))
        gates = [asyncio.Event() for _ in range(3)]
        await self.begin()
        line = await self.line()
        for number, gate in enumerate(gates):
            dial = await self.gives_up(line, f"k{number}", Fate(late=gate))
            dial.program.transport.abort()
        await asyncio.sleep(100)
        self.assertEqual(len(line._exchange.errands), 2)
        gates[2].set()
        await self.until(lambda: "end" in self.asked_for, 2)

    async def test_a_dial_that_never_comes_is_looked_for_until_it_cannot_come(self):
        self.front.give("dial", Fate(never_comes=True))
        await self.begin()
        line = await self.line()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2), line.dial(NUMBER, "key-1"):
                self.fail("a dial that never came is held")
        await asyncio.sleep(55)
        looks = self.front.count("read_dial")
        await asyncio.sleep(6)
        self.assertEqual(self.front.count("read_dial"), looks + 1)
        await asyncio.sleep(100)
        self.assertEqual(self.front.count("read_dial"), looks + 1)
        tries = [read.at for read in self.front.of("read_dial")]
        gaps = [after - before for before, after in itertools.pairwise(tries)]
        self.assertLess(len(tries), 12)
        self.assertGreater(max(gaps), 10)

    async def test_a_dial_in_a_state_that_is_new_is_read_again(self):
        self.front.give("dial", Fate(forged=(200, {"run": 1, "state": "missing"})))
        failed = {"run": 1, "state": "failed", "reason": "busy"}
        self.front.give("read_dial", Fate(forged=(200, failed)))
        await self.begin()
        await self.gets_nothing(await self.dialing(), NotPlaced("busy"))

    async def test_a_dial_asked_again_while_its_call_is_being_ended_holds_nothing(self):
        gate = asyncio.Event()
        self.front.give("end", Fate(late=gate))
        await self.begin()
        line = await self.line()
        async with line.dial(NUMBER, "key-1"):
            pass
        await self.front.nth(1, "end")
        again = Program(line)
        self.keep(again.talks(line.dial(NUMBER, "key-1")))
        await asyncio.sleep(1)
        gate.set()
        await self.gets_nothing(again, Ended("client"))

    async def test_placed_a_refused_dial_touches_no_call_of_another_program(self):
        await self.begin()
        other = await self.dialing("key-2", front=await self.between())
        await asyncio.wait_for(other.had.wait(), 5)
        self.shows("c9", "active")
        await asyncio.wait_for(other.greeted.wait(), 5)
        await self.gets_nothing(await self.dialing("key-1"), Refused(409, "busy"))
        await self.goes_on(other, 6)
        self.assertEqual((self.front.count("audio"), self.asked_for), (0, ["dial"]))

    async def test_placed_two_dials_at_once_keep_their_keys(self):
        self.front.fates = lambda kind: Fate(after=3 if kind == "dial" else 0)
        await self.begin()
        one, two = await self.dialing("key-1"), await self.dialing("key-2")
        await asyncio.wait_for(asyncio.gather(one.had.wait(), two.done.wait()), 10)
        self.assertEqual(two.not_held, [Refused(409, "busy")])
        self.assertEqual(self.asked_for, ["dial"])

    async def test_a_dial_that_has_no_result_yet_is_read(self):
        sent = {"id": "d1", "number": NUMBER, "state": "sent", "call": None}
        reply = sent | {"hold": None, "run": 1, "reason": None}
        self.front.give("dial", Fate(forged_after=(200, reply)))
        self.front.give("events", Fate(before=10))
        await self.begin()
        program = await self.dialing()
        await asyncio.wait_for(program.had.wait(), 5)
        self.assertEqual(self.front.count("dial"), 1)


if __name__ == "__main__":
    unittest.main()
