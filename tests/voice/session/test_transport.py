import asyncio
import unittest
from array import array
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Sequence,
)
from itertools import pairwise
from math import sin
from unittest import mock
from weakref import ref

from audio_helper.clock import Clock
from fakewire import BRIEF, PIECE_S, RATE, SAMPLES, Phone, counted, piece
from pipecat.audio.dtmf.types import KeypadEntry
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    EndWorkerFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    OutputAudioRawFrame,
    OutputDTMFFrame,
    OutputDTMFUrgentFrame,
    StartFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService
from pipecat.utils.errors import ErrorCategory

from puppetroid.call_client.audio import Audio
from puppetroid_voice import transport
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Spoken, Talk, Why
from puppetroid_voice.pipeline import conversing
from puppetroid_voice.speech import WrongSpeech
from puppetroid_voice.trace import Stage, Trace
from puppetroid_voice.transport import (
    HeardFrame,
    LineTransport,
    ResumedFrame,
    UnsaidFrame,
)
from puppetroid_voice.vigil import Patience

LOUD = (12000).to_bytes(2, "little")
VOICE = 24000


class Bot(FrameProcessor):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[float, Frame]] = []
        self.started = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        self.seen.append((asyncio.get_running_loop().time(), frame))
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self.started.set()

    def of[F: Frame](self, kind: type[F]) -> list[F]:
        return [frame for _, frame in self.seen if isinstance(frame, kind)]

    def when(self, kind: type[Frame]) -> float:
        return next(at for at, frame in self.seen if isinstance(frame, kind))

    async def says(
        self,
        context: str,
        *numbers: int,
        rate: int = RATE,
        kept: bool = False,
        stops: bool = True,
    ) -> None:
        await self.begins(context, kept)
        await self.gives(
            b"".join(piece(one, rate) for one in numbers), context, rate, kept
        )
        if stops:
            await self.ends(context, kept)

    async def begins(self, context: str, kept: bool = False) -> None:
        await self._gives(TTSStartedFrame(context_id=context), kept)

    async def ends(self, context: str, kept: bool = False) -> None:
        await self._gives(TTSStoppedFrame(context_id=context), kept)

    async def gives(
        self, pcm: bytes, context: str, rate: int = RATE, kept: bool = False
    ) -> None:
        await self._gives(TTSAudioRawFrame(pcm, rate, 1, context_id=context), kept)

    async def _gives(self, frame: Frame, kept: bool) -> None:
        frame.interruptible = not kept
        await self.push_frame(frame)


class Conversation(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock
    patience = Patience()

    async def begins(self, rate: int = RATE, plays: bool = True) -> None:
        self.phone = Phone(rate)
        self.rows: list[dict[Stage, float]] = []
        self.others: asyncio.Queue[Audio | None] = asyncio.Queue()
        self.talk = Talk(self.phone.audio, self._others(), Trace(self.rows.append))
        self.bot = Bot()
        self.talking = asyncio.create_task(
            conversing(self._cast, self.patience)(BRIEF, self.talk)
        )
        self.addAsyncCleanup(self._stop, self.talking)
        if plays:
            self.plays()
        await asyncio.wait_for(self.bot.started.wait(), 5)

    def plays(self) -> None:
        playing = asyncio.create_task(self.phone.plays())
        self.addAsyncCleanup(self._stop, playing)

    async def _stop(self, task: asyncio.Task[None]) -> None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def _cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        return [line.input(), self.bot, line.output()]

    async def _others(self) -> AsyncIterator[Audio]:
        while (audio := await self.others.get()) is not None:
            yield audio

    def now(self) -> float:
        return asyncio.get_running_loop().time()

    def heard(self, name: str) -> int:
        context = self.talk.contexts.of(name)
        assert context is not None
        return context.heard


class Carries(Conversation):
    async def test_both_ways_carry_the_samples_of_the_call_as_they_are(self):
        for rate in (16000, 8000):
            with self.subTest(rate=rate):
                await self.begins(rate)
                self.phone.audio.put(b"\1\2" * (rate // 50))
                await self.bot.says("a", 1, 2, 3, rate=rate)
                await asyncio.sleep(1)
                (heard,) = self.bot.of(InputAudioRawFrame)
                self.assertEqual(heard.audio, b"\1\2" * (rate // 50))
                self.assertEqual(heard.sample_rate, rate)
                self.assertEqual(self.phone.socket.sounds, [1, 2, 3])
                self.assertEqual(self.heard("a"), 3 * rate // 25)

    async def test_the_bot_stops_speaking_when_its_last_sound_has_left(self):
        await self.begins(plays=False)
        await self.bot.says("a", 1, 2)
        await asyncio.sleep(30)
        self.assertEqual(len(self.bot.of(BotStartedSpeakingFrame)), 1)
        self.assertEqual(self.bot.of(BotStoppedSpeakingFrame), [])
        self.phone.takes(2)
        await asyncio.sleep(0.001)
        self.assertEqual(len(self.bot.of(BotStoppedSpeakingFrame)), 1)

    async def test_a_phone_that_takes_no_sound_for_a_while_gets_the_rest(self):
        await self.begins(plays=False)
        await self.bot.says("a", *range(1, 51))
        await asyncio.sleep(100)
        self.assertLess(len(self.phone.socket.sounds), 50)
        self.plays()
        await asyncio.sleep(5)
        self.assertEqual(self.phone.socket.sounds, list(range(1, 51)))

    async def test_a_break_is_told_and_the_sound_goes_on(self):
        await self.begins(plays=False)
        await self.bot.says("a", *range(1, 11))
        await asyncio.sleep(0.01)
        self.phone.takes(3)
        await asyncio.sleep(0.01)
        self.phone.audio.break_off()
        await asyncio.sleep(0.5)
        self.phone = Phone(resumed=True)
        self.others.put_nowait(self.phone.audio)
        self.plays()
        await asyncio.sleep(2)
        self.assertEqual(self.phone.socket.sounds, list(range(4, 11)))
        (told,) = self.bot.of(ResumedFrame)
        self.assertAlmostEqual(told.resumed.deaf_s, 0.52, places=2)


class Keeps(Conversation):
    async def test_a_sentence_that_begins_before_the_last_one_has_left_is_whole(self):
        await self.begins(plays=False)
        await self.bot.says("a", 1)
        await asyncio.sleep(0.01)
        await self.bot.begins("b")
        await self.bot.gives(counted(100, 320), "b")
        await asyncio.sleep(0.01)
        self.phone.takes(1)
        await asyncio.sleep(0.01)
        await self.bot.gives(counted(420, 320), "b")
        await self.bot.ends("b")
        await asyncio.sleep(0.01)
        self.assertEqual(self.phone.socket.pcm, piece(1) + counted(100, 640))

    async def test_sound_in_frames_of_any_size_goes_out_whole_and_with_no_gap(self):
        await self.begins()
        sizes = (1, 7, 333, 640, 1707, 160, 641, 5000, 2, 319)
        first = 1
        for context in ("a", "b", "c"):
            await self.bot.begins(context)
            for size in sizes:
                await self.bot.gives(counted(first, size), context)
                await asyncio.sleep(0.013)
                first += size
            await self.bot.ends(context)
        await asyncio.sleep(3)
        self.assertEqual(self.phone.socket.pcm, counted(1, first - 1))
        self.assertEqual(sum(map(self.heard, "abc")), first - 1)

    async def test_a_pause_in_a_sentence_changes_none_of_its_sound(self):
        wave = array("h", (round(9000 * sin(at / 9)) for at in range(4800))).tobytes()
        said = []
        for first, pause in ((len(wave), 0), (1919, 0.041), (1919, 5)):
            await self.begins()
            await self.bot.begins("a")
            await self.bot.gives(wave[:first], "a", VOICE)
            for at in range(first, len(wave), 1920):
                await asyncio.sleep(pause)
                await self.bot.gives(wave[at : at + 1920], "a", VOICE)
            await self.bot.ends("a")
            await asyncio.sleep(1)
            said.append(self.phone.socket.pcm)
            self.assertEqual(len(self.bot.of(BotStoppedSpeakingFrame)), 1)
        self.assertEqual(said, said[:1] * 3)

    async def test_the_next_sentence_does_not_wait_for_the_last_mark(self):
        await self.begins(plays=False)
        await self.bot.says("a", 1)
        await self.bot.says("b", 2)
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote, [1, "mark", 2, "mark"])

    async def test_two_sentences_in_a_row_are_one_speech_of_the_bot(self):
        await self.begins(plays=False)
        await self.bot.says("a", 1)
        await self.bot.says("b", 2)
        await asyncio.sleep(1)
        self.phone.takes(1)
        await asyncio.sleep(1)
        self.assertEqual(self.bot.of(BotStoppedSpeakingFrame), [])
        self.phone.takes(1)
        await asyncio.sleep(0.001)
        self.assertEqual(len(self.bot.of(BotStartedSpeakingFrame)), 1)
        self.assertEqual(len(self.bot.of(BotStoppedSpeakingFrame)), 1)

    async def test_what_was_heard_is_told_in_samples_of_the_voice(self):
        await self.begins()
        await self.bot.begins("a")
        await self.bot.gives(counted(1, 1), "a")
        await asyncio.sleep(0.1)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        (told,) = self.bot.of(HeardFrame)
        self.assertEqual(told.spoken, (Spoken("a", sent=1, heard=1),))

    async def test_an_interruption_tells_of_each_sentence_that_it_ends(self):
        await self.begins(plays=False)
        await self.bot.says("a", 1)
        await self.bot.says("b", 2)
        await self.bot.says("c", 3)
        await asyncio.sleep(0.01)
        self.phone.takes(1)
        await asyncio.sleep(0.01)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        (told,) = self.bot.of(HeardFrame)
        self.assertEqual(
            told.spoken, (Spoken("b", SAMPLES, 0), Spoken("c", SAMPLES, 0))
        )

    async def test_an_interruption_before_the_first_sound_leaves_none_of_it(self):
        await self.begins()
        await self.bot.begins("old")
        await self.bot.gives(LOUD * 24, "old", VOICE)
        await asyncio.sleep(0.001)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        before = len(self.phone.socket.pcm)
        await self.bot.begins("new")
        await self.bot.gives(bytes(2 * 4800), "new", VOICE)
        await self.bot.ends("new")
        await asyncio.sleep(1)
        after = self.phone.socket.pcm[before:]
        self.assertGreaterEqual(len(after), 2 * 3200)
        self.assertFalse(any(after))

    async def test_a_voice_of_another_rate_loses_no_tail(self):
        await self.begins()
        for rate in (24000, 48000):
            await self.bot.begins(str(rate))
            await self.bot.gives(
                bytes(rate // 5) + LOUD * (rate // 1000), str(rate), rate
            )
            await self.bot.ends(str(rate))
        await asyncio.sleep(3)
        said = memoryview(self.phone.socket.pcm).cast("h")
        loud_at = [at for at, sample in enumerate(said) if abs(sample) > 6000]
        ends = [
            one for one, two in pairwise([*loud_at, len(said) + 999]) if two > one + 500
        ]
        self.assertEqual(len(ends), 2)

    async def test_an_answer_past_the_room_for_it_loses_its_end_and_not_its_middle(
        self,
    ):
        with mock.patch.object(transport, "AHEAD_S", 2):
            await self.begins()
            await self.bot.says("a", *range(1, 101), stops=False)
            await asyncio.sleep(1)
            await self.bot.gives(piece(101), "a")
            await self.bot.ends("a")
            await self.bot.says("b", 102)
            await asyncio.sleep(3)
        said = self.phone.socket.sounds
        self.assertEqual(said, [*range(1, len(said)), 102])
        self.assertGreaterEqual(len(said), 50)
        (told,) = self.bot.of(UnsaidFrame)
        self.assertEqual(told.context_id, "a")

    async def test_the_trace_knows_the_sound_of_a_voice_with_a_frame_of_its_own(self):
        class Clearer(TTSAudioRawFrame):
            pass

        await self.begins()
        await self.bot.begins("a")
        await self.bot.push_frame(Clearer(piece(1), RATE, 1, context_id="a"))
        await asyncio.sleep(0.1)
        self.assertTrue(aside.settle(5))
        (row,) = self.rows
        self.assertIn(Stage.SPEAK, row)

    async def test_nobody_but_the_session_watches_the_frames_of_a_call(self):
        await self.begins()
        self.assertIsNone(self.bot.pipeline_worker.turn_tracking_observer)


class Agent(FrameProcessor):
    def __init__(self) -> None:
        super().__init__()
        self.stops = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            await self.stops.wait()
        await self.push_frame(frame, direction)


class Stalls(Conversation):
    def _cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        self.voice = Agent()
        return [line.input(), self.bot, self.voice, line.output()]

    async def test_an_agent_that_is_slow_to_stop_does_not_hold_the_clear_up(self):
        await self.begins()
        await self.bot.says("old", *range(1, 51))
        await asyncio.sleep(0.5)
        begun = self.now()
        await self.bot.broadcast_interruption()
        await asyncio.sleep(1)
        wrote = self.phone.socket.wrote
        self.assertEqual(wrote[-1], "clear")
        self.assertLess(self.phone.socket.at[-1] - begun, 0.01)
        self.voice.stops.set()
        await self.bot.says("new", 100)
        await asyncio.sleep(1)
        self.assertEqual(wrote[wrote.index("clear") + 1 :], [100, "mark"])
        self.assertEqual(wrote.count("clear"), 1)
        self.assertEqual(len(self.bot.of(HeardFrame)), 1)

    async def test_what_a_voice_says_until_the_interruption_reaches_it_is_old(self):
        await self.begins()
        await self.bot.says("old", 1, 2, stops=False)
        await asyncio.sleep(0.01)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        for late in (
            TTSAudioRawFrame(piece(3), RATE, 1, context_id="old"),
            TTSStoppedFrame(context_id="old"),
            TTSStartedFrame(context_id="older"),
            TTSAudioRawFrame(piece(4), RATE, 1, context_id="older"),
        ):
            await self.voice.push_frame(late)
            await asyncio.sleep(0.5)
        self.voice.stops.set()
        await self.bot.says("new", 100)
        await asyncio.sleep(1)
        wrote = self.phone.socket.wrote
        self.assertEqual(wrote[wrote.index("clear") + 1 :], [100, "mark"])

    async def test_old_sound_that_an_interruption_overtakes_is_not_said(self):
        await self.begins()
        self.voice.stops.set()
        await self.bot.says("old", 1, 2, 3)
        await self.bot.broadcast_interruption()
        await self.bot.says("new", 9)
        await asyncio.sleep(1)
        self.assertEqual(self.phone.socket.sounds, [9])


def loud(pcm: bytes) -> int:
    return sum(abs(sample) > 6000 for sample in memoryview(pcm).cast("h"))


class Refuses(Conversation):
    async def refuses(self, what: str, *frames: Frame) -> None:
        with (
            self.subTest(what=what, last=type(frames[-1]).__name__),
            self.assertLogs("puppetroid_voice.pipeline", "WARNING") as told,
        ):
            await self.begins()
            for frame in frames:
                await self.bot.push_frame(frame)
            with self.assertRaisesRegex(WrongSpeech, what):
                await asyncio.wait_for(self.talking, 1)
            self.assertIs(self.talk.over.result(), Why.FAILED)
            self.assertTrue(aside.settle(5))
            self.assertRegex(told.output[0], f"Bot#.*WrongSpeech, .*{what}")

    async def test_sound_that_is_no_speech_of_a_context(self):
        for frame in (
            OutputAudioRawFrame(piece(1), RATE, 1),
            OutputDTMFFrame(KeypadEntry.ONE),
            OutputDTMFUrgentFrame(KeypadEntry.ONE),
        ):
            await self.refuses("no speech of a context", frame)

    async def test_speech_that_does_not_keep_to_its_context(self):
        def sounds(rate: int = RATE, kept: bool = False) -> Frame:
            frame = TTSAudioRawFrame(piece(1, rate), rate, 1, context_id="a")
            frame.interruptible = not kept
            return frame

        def begins() -> Frame:
            return TTSStartedFrame(context_id="a")

        await self.refuses("no name", TTSStartedFrame())
        await self.refuses("not begun", sounds())
        await self.refuses("changed its rate", begins(), sounds(), sounds(VOICE))
        await self.refuses("cut in part", begins(), sounds(), sounds(kept=True))
        await self.refuses("began twice", begins(), InterruptionFrame(), begins())


class Reader(TTSService):
    def __init__(self) -> None:
        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=None, language=None),
        )

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None]:
        for number in map(int, text.replace(".", "").split()):
            yield TTSAudioRawFrame(piece(number), RATE, 1, context_id=context_id)


class Services(Conversation):
    def _cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        return [line.input(), self.bot, Reader(), line.output()]

    async def answers(self, text: str) -> None:
        await self.bot.push_frame(LLMFullResponseStartFrame())
        await self.bot.push_frame(LLMTextFrame(text))
        await self.bot.push_frame(LLMFullResponseEndFrame())

    async def test_a_service_of_pipecat_keeps_to_the_contexts(self):
        await self.begins()
        notice = TTSSpeakFrame(" ".join(map(str, range(1, 26))))
        notice.interruptible = False
        await self.bot.push_frame(notice)
        await self.answers("31 32. 33.")
        await asyncio.sleep(0.5)
        await self.bot.broadcast_interruption()
        await self.answers("41. 42 43.")
        await asyncio.sleep(3)
        self.assertEqual(self.phone.socket.sounds, [*range(1, 26), 41, 42, 43])
        self.assertFalse(self.talking.done())


class Ended(Conversation):
    async def cut_off(self) -> None:
        await self.begins(plays=False)
        await self.bot.says("old", 11, stops=False)
        await asyncio.sleep(0.01)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)

    async def says_after_the_clear(self, *numbers: int) -> None:
        await asyncio.sleep(0.01)
        wrote = self.phone.socket.wrote
        after = [what for what in wrote[wrote.index("clear") :] if what != "mark"]
        self.assertEqual(after, ["clear", *numbers])

    async def test_late_sound_of_a_cut_answer_is_not_said_among_the_new_one(self):
        await self.cut_off()
        await self.bot.gives(piece(33), "old")
        await self.bot.says("new", 22, stops=False)
        await self.bot.gives(piece(44), "old")
        await self.bot.gives(piece(55), "new")
        await self.bot.ends("old")
        await self.bot.gives(piece(66), "new")
        await self.says_after_the_clear(22, 55, 66)

    async def test_late_sound_of_an_answer_that_was_heard_is_not_said(self):
        await self.begins()
        await self.bot.says("old", 11)
        await asyncio.sleep(1)
        await self.bot.gives(piece(22), "old")
        await self.bot.says("new", 33)
        await asyncio.sleep(1)
        self.assertEqual(self.phone.socket.sounds, [11, 33])

    async def test_a_second_interruption_leaves_a_cut_answer_cut(self):
        await self.begins(plays=False)
        await self.bot.says("old", 11)
        await asyncio.sleep(0.01)
        for _ in range(2):
            await self.bot.broadcast_interruption()
            await asyncio.sleep(0.01)
        await self.bot.says("new", 22, stops=False)
        await self.bot.gives(piece(33), "old")
        await self.bot.gives(piece(44), "new")
        await self.says_after_the_clear(22, 44)

    async def test_an_answer_that_was_only_announced_is_cut_as_well(self):
        await self.begins(plays=False)
        await self.bot.says("one", 11)
        await self.bot.begins("two")
        await asyncio.sleep(0.01)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        await self.bot.says("new", 22)
        await self.bot.gives(piece(33), "two")
        await self.says_after_the_clear(22)

    async def test_what_comes_late_of_a_cut_answer_leaves_the_new_one_whole(self):
        await self.cut_off()
        self.plays()
        wave = array("h", (round(9000 * sin(at / 9)) for at in range(2400))).tobytes()
        said = []
        for late in (False, True):
            before = len(self.phone.socket.pcm)
            await self.bot.begins(f"new {late}")
            await self.bot.gives(wave[:2222], f"new {late}", VOICE)
            if late:
                await self.bot.gives(wave, "old", VOICE)
                await self.bot.ends("old")
            await self.bot.gives(wave[2222:], f"new {late}", VOICE)
            await self.bot.ends(f"new {late}")
            await asyncio.sleep(1)
            said.append(self.phone.socket.pcm[before:])
        self.assertEqual(said[0], said[1])


class Rests(Conversation):
    async def says_to_the_last(self, ends: Callable[[], Awaitable[None]]) -> None:
        await self.begins()
        await self.bot.begins("a")
        await self.bot.gives(bytes(2 * 672) + LOUD * 48, "a", VOICE)
        await ends()
        said = self.phone.socket.pcm
        self.assertEqual(len(said), 2 * 538)
        self.assertGreater(loud(said), 20)

    async def test_a_voice_that_says_that_it_stops(self):
        async def ends() -> None:
            await self.bot.ends("a")
            await asyncio.sleep(1)

        await self.says_to_the_last(ends)

    async def test_a_conversation_that_ends_itself(self):
        async def ends() -> None:
            await self.bot.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
            await asyncio.wait_for(self.talking, 5)

        await self.says_to_the_last(ends)
        self.assertIs(self.talk.over.result(), Why.SAID)

    async def test_a_voice_that_none_may_drop_and_is_interrupted(self):
        await self.begins()
        await self.bot.begins("a", kept=True)
        await self.bot.gives(bytes(2 * 672) + LOUD * 48, "a", VOICE, kept=True)
        await asyncio.sleep(0.01)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        await self.bot.ends("a", kept=True)
        await asyncio.sleep(1)
        self.assertGreater(loud(self.phone.socket.pcm), 20)


class Interrupts(Conversation):
    async def test_one_clear_goes_out_and_nothing_of_the_old_answer_after_it(self):
        await self.begins()
        await self.bot.says("a", *range(1, 51))
        await asyncio.sleep(0.5)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(3)
        wrote = self.phone.socket.wrote
        self.assertEqual(wrote.count("clear"), 1)
        self.assertEqual(wrote[-1], "clear")
        await self.bot.says("b", 100)
        await asyncio.sleep(1)
        self.assertEqual(wrote[wrote.index("clear") + 1 :], [100, "mark"])

    async def test_each_interruption_says_what_was_heard(self):
        await self.begins()
        await self.bot.says("a", *range(1, 51))
        await asyncio.sleep(0.5)
        left = self.phone.left
        await self.bot.broadcast_interruption()
        await asyncio.sleep(1)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(1)
        first, second = self.bot.of(HeardFrame)
        sent = len(self.phone.socket.sounds) * SAMPLES
        self.assertGreater(left, 10)
        self.assertEqual(first.spoken, (Spoken("a", sent, left * SAMPLES),))
        self.assertEqual(second.spoken, ())

    async def test_the_new_answer_does_not_wait_for_the_old_one(self):
        await self.begins()
        await self.bot.says("a", *range(1, 51))
        await asyncio.sleep(0.5)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.001)
        begun = self.now()
        await self.bot.says("b", 100)
        await asyncio.sleep(1)
        at = self.phone.socket.at[self.phone.socket.wrote.index(100)]
        self.assertAlmostEqual(at, begun)

    async def test_speech_that_no_interruption_may_drop_is_played_whole(self):
        await self.begins()
        await self.bot.says("a", *range(1, 26), kept=True)
        await asyncio.sleep(0.5)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(2)
        self.assertEqual(self.phone.socket.sounds, list(range(1, 26)))
        self.assertNotIn("clear", self.phone.socket.wrote)
        self.assertEqual(len(self.bot.of(BotStoppedSpeakingFrame)), 1)

    async def test_what_none_may_drop_is_said_again_after_the_clear(self):
        for order in ("notice", "a"), ("a", "notice"):
            with self.subTest(order=order):
                await self.begins(plays=False)
                numbers = {"notice": 11, "a": 22}
                for name in order:
                    await self.bot.says(name, numbers[name], kept=name == "notice")
                await asyncio.sleep(0.01)
                await self.bot.broadcast_interruption()
                await asyncio.sleep(0.01)
                sent = [what for name in order for what in (numbers[name], "mark")]
                self.assertEqual(self.phone.socket.wrote, [*sent, "clear", 11, "mark"])
                (told,) = self.bot.of(HeardFrame)
                self.assertEqual(told.spoken, (Spoken("a", SAMPLES, 0),))

    async def test_old_sound_that_comes_behind_the_interruption_is_not_said(self):
        await self.begins()
        await self.bot.says("old", 1, 2, 3)
        await self.bot.broadcast_interruption()
        await self.bot.says("new", 9)
        await asyncio.sleep(1)
        self.assertEqual(self.phone.socket.sounds, [9])


class Holds(Conversation):
    async def test_a_phone_that_takes_no_clear_makes_no_queue_without_end(self):
        await self.begins(plays=False)
        await self.bot.says("old", 1)
        await asyncio.sleep(0.01)
        self.phone.socket.flows.clear()
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        given = []
        await self.bot.begins("new")
        for number in range(610):
            pcm = number.to_bytes(2, "little") * RATE
            frame = TTSAudioRawFrame(pcm, RATE, 1, context_id="new")
            given.append(ref(frame))
            await self.bot.push_frame(frame)
        del frame
        await asyncio.sleep(0.1)
        (told,) = self.bot.of(UnsaidFrame)
        self.assertEqual(told.context_id, "new")
        self.assertLess(len([one for one in given if one() is not None]), 3)
        self.assertEqual(self.phone.socket.wrote, [1, "mark", "clear"])
        self.phone.socket.flows.set()
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote[3:5], [0, "mark"])

    async def test_the_answer_after_one_past_the_room_loses_nothing(self):
        with mock.patch.object(transport, "AHEAD_S", 2):
            await self.begins(plays=False)
            await self.bot.says("old", *range(1, 101), rate=VOICE, stops=False)
            await asyncio.sleep(0.01)
            await self.bot.broadcast_interruption()
            await asyncio.sleep(0.01)
            before = len(self.phone.socket.pcm)
            await self.bot.begins("new")
            await self.bot.gives(LOUD * 960, "new", VOICE)
            await self.bot.gives(LOUD * 960, "new", VOICE)
            await self.bot.ends("new")
            await asyncio.sleep(0.01)
        after = self.phone.socket.pcm[before:]
        self.assertAlmostEqual(loud(after), 1280, delta=8)


class Ends(Conversation):
    async def test_a_conversation_that_ends_itself_says_its_last_sentence_first(self):
        await self.begins()
        await self.bot.says("a", *range(1, 26), stops=False)
        await self.bot.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        begun = self.now()
        await asyncio.wait_for(self.talking, 5)
        self.assertEqual(self.phone.left, 25)
        self.assertGreaterEqual(self.now() - begun, 25 * PIECE_S)
        self.assertIs(self.talk.over.result(), Why.SAID)
        self.assertTrue(self.talk.goes_on)

    async def test_the_caller_hangs_up_in_the_last_sentence(self):
        await self.begins(plays=False)
        await self.bot.says("a", *range(1, 51))
        await self.bot.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        await asyncio.sleep(1)
        self.others.put_nowait(None)
        self.phone.audio.break_off()
        await asyncio.wait_for(self.talking, 1)
        self.assertFalse(self.talk.goes_on)
        self.assertIs(self.talk.over.result(), Why.GONE)

    async def test_the_caller_hangs_up_in_the_middle_of_a_word(self):
        await self.begins()
        await self.bot.says("a", *range(1, 51))
        await asyncio.sleep(0.5)
        self.others.put_nowait(None)
        self.phone.audio.break_off()
        await asyncio.wait_for(self.talking, 1)
        self.assertIs(self.talk.over.result(), Why.GONE)

    async def test_a_program_that_stops_does_not_wait_for_the_last_sentence(self):
        await self.begins(plays=False)
        await self.bot.says("a", *range(1, 51))
        await self.bot.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        await asyncio.sleep(1)
        self.talking.cancel()
        done, _ = await asyncio.wait({self.talking}, timeout=1)
        self.assertEqual(done, {self.talking})
        self.assertTrue(self.talking.cancelled())

    async def test_a_service_that_can_no_longer_work_ends_the_conversation(self):
        await self.begins()
        await self.bot.push_error("no key", category=ErrorCategory.AUTHENTICATION)
        await asyncio.wait_for(self.talking, 1)
        self.assertTrue(self.talk.goes_on)
        self.assertIs(self.talk.over.result(), Why.FAILED)


if __name__ == "__main__":
    unittest.main()
