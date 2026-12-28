import asyncio
import os
import socket
import unittest
from collections.abc import Sequence
from contextvars import ContextVar
from types import CoroutineType, MappingProxyType
from typing import Any
from unittest import mock

from bench import NUMBER, TOKENS
from between import Fate
from fakewire import BRIEF, PIECE_S
from line_scene import Program, Scene
from pipecat.frames.frames import (
    EndWorkerFrame,
    Frame,
    InputAudioRawFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from puppetroid.adapter.call_service.call import Client as Rights
from puppetroid.adapter.frames import Audio
from puppetroid.call_client.line import Ended, Line, NotServed, Over, Unsure
from puppetroid_voice import phone
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Attendant, Stuck, Talk
from puppetroid_voice.pipeline import conversing
from puppetroid_voice.session import Closing, Idle, Prepared, Reason, Running, Session
from puppetroid_voice.trace import Stage
from puppetroid_voice.transport import HeardFrame, LineTransport, ResumedFrame

RATE = 16000
TICK = RATE // 50
OURS = ("puppetroid_voice", "pipecat")
IN_A_CALL = ContextVar("in a call", default=False)


class Echo(FrameProcessor):
    def __init__(self) -> None:
        super().__init__()
        self.resumed: list[ResumedFrame] = []
        self.lost: list[HeardFrame] = []
        self.speaks = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            if not self.speaks:
                self.speaks = True
                await self.push_frame(TTSStartedFrame(context_id="echo"))
            rate = frame.sample_rate
            sound = TTSAudioRawFrame(frame.audio, rate, 1, context_id="echo")
            await self.push_frame(sound)
            return
        if isinstance(frame, ResumedFrame):
            self.resumed.append(frame)
        if isinstance(frame, HeardFrame):
            self.lost.append(frame)
        await self.push_frame(frame, direction)


def left_over() -> list[asyncio.Task[Any]]:
    return [
        task
        for task in asyncio.all_tasks()
        if task.get_context().get(IN_A_CALL)
        or isinstance(coroutine := task.get_coro(), CoroutineType)
        and any(name in coroutine.cr_code.co_filename for name in OURS)
    ]


class Stubborn(Echo):
    opened: asyncio.Event

    async def cleanup(self) -> None:
        with socket.socket():
            await self.holds()
        await super().cleanup()

    async def holds(self) -> None:
        await asyncio.Event().wait()


class Deaf(Stubborn):
    async def holds(self) -> None:
        while not self.opened.is_set():
            try:
                await self.opened.wait()
            except asyncio.CancelledError:
                continue


class Attended(Scene):
    records = MappingProxyType({"first": "sent"})

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.said_by_caller = 0
        self.heard_by_caller: list[int] = []
        self.echoes: list[Echo] = []
        self.states: list[Session[Talk]] = []
        self.takes_states = True
        self.rows: list[dict[Stage, float]] = []

    def took_state(self, state: Session[Talk]) -> None:
        self.states.append(state)
        if not self.takes_states:
            raise OSError("nobody listens")

    def cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        IN_A_CALL.set(True)
        self.echoes.append(Echo())
        return [line.input(), self.echoes[-1], line.output()]

    async def sound(self, rate: int = RATE) -> None:
        await self.plug_helper()
        self.wire = self.link()
        self.wire.start(rate)
        self.pumping = self.keep(self.talks_on(rate))

    async def talks_on(self, rate: int) -> None:
        while True:
            self.said_by_caller += 1
            frame = self.said_by_caller.to_bytes(2, "little") * (rate // 50)
            self.wire._give(Audio(frame))
            for given in self.wire.sent:
                assert isinstance(given, Audio)
                self.heard_by_caller.append(int.from_bytes(given.samples[:2], "little"))
            self.wire.sent.clear()
            await asyncio.sleep(0.02)

    async def attends(self) -> Attendant:
        self.its_line = await self.line()
        self.attendant = Attendant(
            BRIEF, conversing(self.cast), self.took_state, self.rows.append
        )
        self.attending = self.keep(self.attendant.attend(self.its_line))
        await self.until(lambda: self.its_line._exchange.known.listed >= 0)
        self.descriptors = len(os.listdir("/proc/self/fd"))
        return self.attendant

    async def connected(self, call: str = "c7") -> None:
        await self.begin()
        await self.attends()
        await self.is_answered(call)

    async def is_answered(self, call: str) -> None:
        before = len(self.echoes)
        self.shows(call, "ringing")
        await self.until(lambda: len(self.echoes) > before)
        heard = len(self.heard_by_caller)
        await self.until(lambda: any(self.heard_by_caller[heard:]))

    def echoed(self) -> list[int]:
        return [one for one in self.heard_by_caller if one]

    def reasons(self) -> list[Reason]:
        return [state.reason for state in self.states if isinstance(state, Closing)]

    def kinds(self) -> list[type]:
        return [type(state) for state in self.states]

    async def closes(self, reason: Reason, seconds: float = 10) -> None:
        await self.until(self.reasons, seconds)
        self.assertEqual(self.reasons(), [reason])
        await asyncio.sleep(0.001)
        self.assertIsInstance(self.states[-1], Idle)

    async def leaves_nothing(self) -> None:
        self.assertEqual(left_over(), [self.attending])
        await asyncio.sleep(60)
        self.assertLessEqual(len(os.listdir("/proc/self/fd")), self.descriptors)


class Talks(Attended):
    async def test_a_call_of_a_minute_comes_back_as_its_echo(self):
        await self.connected()
        await asyncio.sleep(60)
        self.shows("c7", "ended", cause="remote", ms=60000)
        await self.closes(Reason.ENDED)
        echoed = self.echoed()
        self.assertGreater(len(echoed), 2950)
        self.assertEqual(echoed, list(range(echoed[0], echoed[0] + len(echoed))))
        begun = self.heard_by_caller.index(echoed[0])
        self.assertTrue(all(self.heard_by_caller[begun : begun + len(echoed)]))
        self.assertEqual(self.kinds(), [Prepared, Running, Closing, Idle])
        await self.leaves_nothing()

    async def test_a_second_call_is_left_ringing_and_answered_after_the_first(self):
        await self.connected()
        self.shows("c8", "ringing")
        await asyncio.sleep(5)
        self.assertEqual((await self.service_says("c8"))["state"], "ringing")
        self.assertEqual(self.asked_for, ["answer"])
        self.shows("c7", "ended", cause="remote", ms=900)
        await self.until(lambda: len(self.echoes) == 2)
        self.assertEqual(self.asked_for, ["answer", "answer"])
        self.assertEqual((await self.service_says("c8"))["held_by"], "you")
        await asyncio.sleep(1)
        self.assertTrue(aside.settle(5))
        self.assertEqual(len(self.rows), 2)

    async def test_a_conversation_that_ends_itself_hangs_up(self):
        await self.connected()
        begun = self.now()
        await self.echoes[0].push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        await self.closes(Reason.ASKED)
        self.assertEqual(self.asked_for, ["answer", "end"])
        (end,) = self.front.of("end")
        self.assertGreaterEqual(end.at - begun, 0.5)
        await self.leaves_nothing()

    async def test_a_program_that_is_told_to_stop_ends_its_call(self):
        await self.connected()
        self.attending.cancel()
        await asyncio.wait({self.attending}, timeout=5)
        self.assertTrue(self.attending.cancelled())
        await self.until(lambda: self.asked_for == ["answer", "end"], 5)
        self.assertEqual(self.kinds(), [Prepared, Running, Closing, Idle])
        self.assertEqual(self.reasons(), [Reason.ASKED])
        self.assertEqual(left_over(), [])

    async def test_the_session_has_the_hold_that_the_service_gave(self):
        await self.connected()
        running = self.states[-1]
        assert isinstance(running, Running)
        hold = (await self.service_says("c7"))["hold"]
        self.assertTrue(hold)
        self.assertEqual(running.hold.value, hold)

    async def test_the_caller_hangs_up_in_the_half_second_after_the_last_word(self):
        await self.connected()
        await self.echoes[0].push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        await asyncio.sleep(0.3)
        self.shows("c7", "ended", cause="remote", ms=900)
        await self.closes(Reason.ENDED)
        self.assertEqual(self.asked_for, ["answer"])

    async def test_who_fails_to_take_a_state_ends_no_call(self):
        self.takes_states = False
        await self.connected()
        await asyncio.sleep(1)
        self.assertGreater(len(self.echoed()), 40)
        self.assertEqual(self.kinds(), [Prepared, Running])
        self.assertEqual(self.asked_for, ["answer"])


class Cleans(Attended):
    async def rings_and_ends(self, *calls: str) -> list[float]:
        took, before = [], calls[0]
        await self.is_answered(before)
        for call in calls[1:]:
            self.shows(call, "ringing")
            await asyncio.sleep(1)
            begun, echoes = self.now(), len(self.echoes)
            self.shows(before, "ended", cause="remote", ms=900)
            await self.until(lambda echoes=echoes: len(self.echoes) > echoes)
            took.append(self.now() - begun)
            before = call
        self.shows(before, "ended", cause="remote", ms=900)
        await self.until(lambda: len(self.reasons()) == len(calls))
        await asyncio.sleep(0.01)
        return took

    async def test_a_vendor_that_never_closes_holds_the_next_call_up_for_seconds(self):
        with (
            mock.patch(f"{__name__}.Echo", Stubborn),
            self.assertLogs("puppetroid_voice.phone", "WARNING") as told,
        ):
            await self.begin()
            await self.attends()
            took = await self.rings_and_ends("c7", "c8", "c10")
            self.assertTrue(aside.settle(5))
        for seconds in took:
            self.assertLess(seconds, 5.1)
        self.assertEqual(self.reasons(), [Reason.ENDED] * 3)
        self.assertIn("Stubborn.cleanup", told.output[0])
        self.assertIn("c7", told.output[0])
        await self.leaves_nothing()

    async def test_a_vendor_that_takes_no_cancel_is_told_and_counted(self):
        Deaf.opened = asyncio.Event()
        self.addCleanup(Deaf.opened.set)
        with (
            mock.patch(f"{__name__}.Echo", Deaf),
            mock.patch.object(phone, "MOST_STUCK", 2),
            self.assertLogs("puppetroid_voice.phone", "ERROR") as told,
        ):
            await self.begin()
            await self.attends()
            (took,) = await self.rings_and_ends("c7", "c8")
            self.assertLess(took, 5.1)
            with self.assertRaises(Stuck):
                await asyncio.wait_for(self.attending, 5)
            self.assertTrue(aside.settle(5))
        self.assertIn("Deaf.holds", told.output[0])
        self.assertEqual(self.reasons(), [Reason.ENDED] * 2)

    async def test_work_that_a_vendor_forgot_ends_with_its_call(self):
        class Forgets(Echo):
            async def setup(self, setup: Any) -> None:
                await super().setup(setup)
                self.forgotten = asyncio.create_task(asyncio.Event().wait())

        with mock.patch(f"{__name__}.Echo", Forgets):
            await self.connected()
            self.shows("c7", "ended", cause="remote", ms=900)
            await self.closes(Reason.ENDED)
        await self.leaves_nothing()


class Loses(Attended):
    async def echoes_on(self, seconds: float = 6) -> None:
        before = len(self.echoed())
        await asyncio.sleep(seconds)
        self.assertGreater(len(self.echoed()), before + 40 * seconds)
        self.assertEqual(self.reasons(), [])
        self.assertNotIn("end", self.asked_for)

    async def test_the_audio_connection_is_cut_and_comes_back(self):
        await self.connected()
        await asyncio.sleep(2)
        self.front.cut("audio")
        await asyncio.sleep(2)
        await self.echoes_on()
        self.assertEqual(len(self.echoes), 1)
        (told,) = self.echoes[0].resumed
        self.assertGreater(told.resumed.deaf_s, 0.45)
        self.assertLess(told.resumed.deaf_s, 1)
        echoed = self.echoed()
        self.assertEqual(echoed, sorted(echoed))
        again = len(echoed) - len(set(echoed))
        self.assertLessEqual(again * 0.02, PIECE_S)
        missing = echoed[-1] - echoed[0] + 1 - len(set(echoed))
        self.assertLessEqual(missing * 0.02, told.resumed.deaf_s + 0.05)
        assert self.recordings is not None
        self.assertEqual(len(self.recordings.all()), 2)
        self.shows("c7", "ended", cause="remote", ms=9000)
        await self.closes(Reason.ENDED)
        await self.leaves_nothing()

    async def test_a_connection_that_dies_without_a_sign_comes_back(self):
        await self.connected()
        self.front.strand()
        await asyncio.sleep(12)
        await self.echoes_on()
        self.assertEqual(len(self.echoes[0].resumed), 1)

    async def test_a_link_that_is_silent_for_eight_seconds(self):
        await self.connected()
        await self.drop(self.pumping)
        await asyncio.sleep(8)
        self.pumping = self.keep(self.talks_on(RATE))
        await asyncio.sleep(1)
        await self.echoes_on()

    async def test_a_call_whose_rate_changes(self):
        await self.connected()
        await self.drop(self.pumping)
        assert self.wire.link is not None
        self.wire.link.rate = 8000
        self.pumping = self.keep(self.talks_on(8000))
        await asyncio.sleep(3)
        await self.echoes_on()
        self.assertEqual(len(self.echoes), 2)
        running = [one for one in self.states if isinstance(one, Running)]
        self.assertEqual([one.audio.rate for one in running], [16000, 8000])
        self.assertEqual(len(self.echoes[1].resumed), 1)
        (lost,) = self.echoes[1].lost
        self.assertEqual(lost.rate, 16000)
        (spoken,) = lost.spoken
        self.assertLessEqual(spoken.heard, spoken.sent)

    async def test_another_program_takes_the_call(self):
        await self.connected()
        async with Line(self.front.url, TOKENS["second"]) as line:
            taker = Program(line)
            self.keep(taker.takes())
            await asyncio.wait_for(taker.greeted.wait(), 15)
            await self.closes(Reason.LOST)
            await asyncio.sleep(7)
            self.assertIsNone(taker.call.over)
            self.assertEqual(self.asked_for, ["answer"])
            self.shows("c7", "ended", cause="remote", ms=9000)
            await taker.done.wait()
        await self.leaves_nothing()

    async def test_another_program_takes_the_call_during_the_last_half_second(self):
        await self.connected()
        async with Line(self.front.url, TOKENS["second"]) as line:
            taker = Program(line)
            await self.echoes[0].push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
            await asyncio.sleep(0.1)
            self.keep(taker.takes())
            await asyncio.wait_for(taker.greeted.wait(), 15)
            await self.closes(Reason.LOST)
            await asyncio.sleep(7)
            self.assertIsNone(taker.call.over)
            self.assertEqual((self.asked_for, self.front.of("end")), (["answer"], []))

    async def test_the_service_loses_the_owner_of_the_phone(self):
        await self.connected()
        begun = self.now()
        await self.loses_the_owner()
        await self.closes(Reason.ENDED)
        self.assertLess(self.now() - begun, 0.1)
        await self.said("the owner tells of calls", 2)
        await self.until(lambda: self.asked_for == ["answer", "end"])
        self.assertEqual(self.front.of("end"), [])
        await self.is_answered("c8")
        await self.is_held("c8")
        self.shows("c8", "ended", cause="remote", ms=900)
        await self.until(lambda: self.reasons() == [Reason.ENDED] * 2)
        await self.leaves_nothing()

    async def test_the_hold_goes_to_a_newer_websocket(self):
        await self.connected()
        newer = await self.first.talk()
        await self.closes(Reason.LOST)
        await asyncio.sleep(3)
        self.assertEqual(self.asked_for, ["answer"])
        await newer.close()
        await self.leaves_nothing()

    async def test_the_service_refuses_the_hold(self):
        await self.begin()
        await self.attends()
        self.front.give("audio", Fate(forged=(404, b"")))
        self.shows("c7", "ringing")
        await self.closes(Reason.FAILED, 30)
        self.assertEqual(self.echoes, [])
        await self.leaves_nothing()

    async def test_the_service_starts_again(self):
        await self.connected()
        self.front.cut()
        await self.starts_again()
        await self.closes(Reason.LOST, 30)
        await self.is_answered("c8")
        await self.is_held("c8")
        self.shows("c8", "ended", cause="remote", ms=900)
        await self.until(lambda: self.reasons() == [Reason.LOST, Reason.ENDED])
        await self.leaves_nothing()

    async def is_held(self, call: str) -> None:
        self.assertEqual((await self.service_says(call))["held_by"], "you")

    async def test_the_caller_hangs_up_in_the_middle_of_a_word(self):
        await self.connected()
        self.shows("c7", "ended", cause="remote", ms=900)
        begun = self.now()
        await self.closes(Reason.ENDED)
        self.assertLess(self.now() - begun, 0.1)
        await self.leaves_nothing()

    async def test_the_caller_hangs_up_while_the_vendors_connect(self):
        held = asyncio.Event()

        class Slow(Echo):
            async def setup(self, setup: Any) -> None:
                await super().setup(setup)
                held.set()
                await asyncio.Event().wait()

        with mock.patch(f"{__name__}.Echo", Slow):
            await self.begin()
            await self.attends()
            self.shows("c7", "ringing")
            await asyncio.wait_for(held.wait(), 5)
            self.shows("c7", "ended", cause="remote", ms=900)
            begun = self.now()
            await self.closes(Reason.ENDED)
        self.assertLess(self.now() - begun, 0.1)
        await self.leaves_nothing()


class Misses(Attended):
    async def next_call_is_answered(self) -> None:
        self.assertFalse(self.attending.done())
        await self.is_answered("c8")
        self.assertEqual(self.reasons(), [])

    async def test_the_caller_gives_up_while_the_program_answers(self):
        self.front.give("answer", Fate(before=0.5))
        await self.begin()
        await self.attends()
        self.shows("c7", "ringing")
        await self.front.nth(1, "answer")
        self.shows("c7", "ended", cause="remote", ms=None)
        await asyncio.sleep(2)
        self.assertEqual(self.states, [])
        await self.next_call_is_answered()

    async def test_another_client_was_faster(self):
        self.answer_after = 1
        await self.begin()
        await self.attends()
        self.front.give("answer", Fate(before=0.5))
        self.shows("c7", "ringing")
        await self.said("call c7 rings")
        self.assertEqual((await self.second.answer())[0], 200)
        await asyncio.sleep(2)
        self.shows("c7", "ended", cause="remote", ms=None)
        self.answer_after = 0
        await self.next_call_is_answered()

    async def test_another_client_declines_while_the_program_answers(self):
        self.end_after = 5
        await self.begin()
        await self.attends()
        self.front.give("answer", Fate(before=0.5))
        self.shows("c7", "ringing")
        await self.said("call c7 rings")
        declining = self.keep(self.second.decline())
        await asyncio.sleep(10)
        self.assertEqual((await declining)[1]["state"], "ended")
        self.assertGreater(self.front.count("answer"), 1)
        self.assertEqual((self.states, self.asked_for), ([], ["end"]))
        await self.next_call_is_answered()

    async def test_a_dial_that_nobody_knows_the_end_of(self):
        gate = asyncio.Event()
        self.front.give("dial", Fate(late=gate))
        await self.begin()
        attendant = await self.attends()
        dialing = self.keep(attendant.talk(self.its_line.dial(NUMBER, "k1")))
        late = await self.front.nth(1, "dial")
        late.program.transport.abort()
        self.desk._clients["first"] = Rights("first")
        self.assertEqual(await asyncio.wait_for(dialing, 90), Unsure())
        await self.next_call_is_answered()

    async def test_a_call_that_the_program_places(self):
        await self.begin()
        attendant = await self.attends()
        dialing = self.keep(attendant.talk(self.its_line.dial(NUMBER)))
        await self.until(lambda: self.states)
        await asyncio.sleep(3)
        self.assertEqual([type(state) for state in self.states], [Prepared])
        self.shows("c9", "active")
        await self.until(lambda: any(self.heard_by_caller))
        self.shows("c9", "ended", cause="remote", ms=900)
        over: Over = await asyncio.wait_for(dialing, 5)
        self.assertEqual(over, Ended("remote"))

    async def test_a_ring_beside_a_call_that_the_program_placed(self):
        await self.begin()
        attendant = await self.attends()
        dialing = self.keep(attendant.talk(self.its_line.dial(NUMBER)))
        await self.until(lambda: self.states)
        self.shows("c9", "active")
        await self.until(lambda: self.echoes)
        self.shows("c8", "ringing")
        await asyncio.sleep(5)
        self.assertEqual((await self.service_says("c8"))["state"], "ringing")
        self.assertEqual(self.asked_for, ["dial"])
        self.shows("c9", "ended", cause="remote", ms=900)
        await asyncio.wait_for(dialing, 5)
        await self.until(lambda: len(self.echoes) == 2)

    async def test_a_conversation_that_breaks_ends_its_call_and_no_other(self):
        await self.begin()
        await self.attends()
        with mock.patch(f"{__name__}.Echo", side_effect=ValueError("no vendor")):
            self.shows("c7", "ringing")
            await self.closes(Reason.FAILED)
        self.assertEqual(self.asked_for, ["answer", "end"])
        self.states.clear()
        await self.next_call_is_answered()

    async def test_a_token_that_the_service_does_not_know_ends_the_program(self):
        await self.begin()
        line = await self.enterAsyncContext(Line(self.front.url, TOKENS["first"] + "x"))
        attendant = Attendant(BRIEF, conversing(self.cast))
        with self.assertRaises(NotServed):
            await asyncio.wait_for(attendant.attend(line), 5)


if __name__ == "__main__":
    unittest.main()
