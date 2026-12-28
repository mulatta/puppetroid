import asyncio
import json
import unittest
from collections.abc import Awaitable, Callable, Sequence
from unittest import mock

from aiohttp import web
from cascade import Brain
from fakewire import Phone, piece
from pipecat.frames.frames import (
    EndWorkerFrame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSStartedFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.errors import ErrorCategory
from test_transport import Agent, Bot, Conversation

from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Why
from puppetroid_voice.pipeline import TroubleFrame
from puppetroid_voice.transport import LineTransport, ResumedFrame
from puppetroid_voice.vigil import Patience, Trouble

TELLS = Patience(ends=False)

type Answers = Callable[[web.WebSocketResponse, dict[str, object]], Awaitable[None]]


class Slow(Bot):
    def __init__(self) -> None:
        super().__init__()
        self.flows = asyncio.Event()
        self.flows.set()

    async def process_frame(self, frame, direction) -> None:
        if isinstance(frame, InputAudioRawFrame):
            await self.flows.wait()
        await super().process_frame(frame, direction)


class Fails(Conversation):
    async def asks(self) -> None:
        context = LLMContext([{"role": "user", "content": "a table"}])
        await self.bot.push_frame(LLMContextFrame(context))

    async def ends_after(self, seconds: float, within: float = 0.6) -> None:
        begun = self.now()
        await asyncio.wait_for(asyncio.shield(self.talk.over), 300)
        self.assertAlmostEqual(self.now() - begun, seconds, delta=within)
        self.assertIs(self.talk.over.result(), Why.FAILED)
        await asyncio.wait({self.talking}, timeout=30)

    def troubles(self) -> list[Trouble]:
        return [frame.trouble for frame in self.bot.of(TroubleFrame)]


class Waits(Fails):
    async def test_a_question_that_nobody_answers_ends_the_talk(self):
        await self.begins()
        await asyncio.sleep(30)
        await self.asks()
        await self.ends_after(15)

    async def test_an_answer_that_is_never_read_out_ends_the_talk(self):
        await self.begins()
        await self.asks()
        await asyncio.sleep(10)
        await self.bot.push_frame(LLMTextFrame("Gladly."))
        await self.ends_after(15)

    async def test_a_sentence_of_the_program_that_is_never_read_out_ends_it(self):
        await self.begins()
        await self.bot.push_frame(TTSSpeakFrame("Hello."))
        await self.ends_after(15)

    async def test_an_agent_that_chooses_to_say_nothing_may(self):
        await self.begins()
        await self.asks()
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(60)
        self.assertFalse(self.talking.done())

    async def test_an_answer_that_is_heard_is_no_trouble(self):
        await self.begins()
        await self.asks()
        await asyncio.sleep(10)
        await self.bot.says("a", 1)
        await asyncio.sleep(60)
        self.assertFalse(self.talking.done())

    async def test_a_caller_who_speaks_on_is_owed_no_answer_yet(self):
        await self.begins()
        await self.asks()
        await asyncio.sleep(10)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(60)
        self.assertFalse(self.talking.done())

    async def test_a_call_in_which_nobody_is_heard_ends(self):
        await self.begins()
        await asyncio.sleep(100)
        await self.bot.push_frame(TranscriptionFrame("hello", "", ""))
        await self.ends_after(120)

    async def test_the_last_words_of_a_program_may_not_hold_the_call(self):
        await self.begins(plays=False)
        await self.bot.says("a", *range(1, 51))
        await self.bot.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
        await self.ends_after(15)

    async def test_the_program_may_choose_to_be_told_and_go_on(self):
        self.patience = TELLS
        await self.begins()
        await self.asks()
        await asyncio.sleep(16)
        self.assertEqual(self.troubles(), [Trouble.UNANSWERED])
        await asyncio.sleep(90)
        self.assertEqual(self.troubles(), [Trouble.UNANSWERED])
        await asyncio.sleep(120)
        self.assertEqual(self.troubles(), [Trouble.UNANSWERED, Trouble.QUIET])
        self.assertFalse(self.talking.done())

    async def test_a_dead_service_is_told_once(self):
        self.patience = TELLS
        await self.begins()
        for _ in range(3):
            await self.bot.push_error("no key", category=ErrorCategory.AUTHENTICATION)
        await asyncio.sleep(1)
        self.assertEqual(self.troubles(), [Trouble.DEAD])
        self.assertFalse(self.talking.done())


class Moves(Fails):
    async def hears(self, text: str = "hello") -> None:
        await self.bot.push_frame(InterimTranscriptionFrame(text, "", ""))

    async def test_empty_sound_is_no_answer(self):
        for stops in (True, False):
            with self.subTest(stops=stops):
                await self.begins()
                await self.asks()
                await self.bot.push_frame(LLMTextFrame("Gladly."))
                await self.bot.says("a", stops=stops)
                await self.ends_after(15)

    async def test_sound_that_comes_behind_the_end_of_its_context_is_no_answer(self):
        await self.begins()
        await self.asks()
        await self.bot.says("a")
        await self.bot.gives(piece(1), "a")
        await self.ends_after(15)

    async def test_sound_that_left_before_the_question_is_no_answer(self):
        await self.begins()
        await self.bot.says("a", 1)
        await asyncio.sleep(0.2)
        await self.asks()
        await self.ends_after(15)

    async def test_sound_that_the_phone_never_plays_is_no_answer(self):
        await self.begins(plays=False)
        await self.asks()
        await self.bot.says("a", 1)
        await asyncio.sleep(60)
        self.assertFalse(self.talking.done())
        await self.ends_after(60)

    async def test_a_caller_who_speaks_is_not_cut_off(self):
        await self.begins()
        await self.bot.broadcast_frame(UserStartedSpeakingFrame)
        for _ in range(200):
            self.phone.audio.put(bytes(640))
            await self.hears()
            await asyncio.sleep(1)
        await asyncio.sleep(200)
        self.assertFalse(self.talk.over.done())
        await self.bot.broadcast_frame(UserStoppedSpeakingFrame)
        await self.ends_after(120)

    async def test_words_without_a_turn_are_a_sound_of_the_caller(self):
        await self.begins()
        for _ in range(10):
            await asyncio.sleep(100)
            await self.hears()
        self.assertFalse(self.talk.over.done())
        await self.ends_after(120)

    async def test_questions_without_a_pause_do_not_hold_the_call(self):
        await self.begins()
        begun = self.now()
        while not self.talk.over.done() and self.now() - begun < 300:
            await self.asks()
            await asyncio.sleep(10)
        self.assertAlmostEqual(self.now() - begun, 20, delta=1)

    async def test_words_that_nobody_ever_reads_out_do_not_hold_the_call(self):
        await self.begins()
        await self.asks()
        begun = self.now()
        while not self.talk.over.done() and self.now() - begun < 300:
            await self.bot.push_frame(LLMTextFrame("Gladly."))
            await asyncio.sleep(10)
        self.assertAlmostEqual(self.now() - begun, 120, delta=11)

    async def test_a_caller_who_speaks_for_long_is_not_cut_off(self):
        await self.begins()
        for _ in range(60):
            await self.bot.broadcast_interruption()
            for _ in range(4):
                await self.hears()
                await asyncio.sleep(1)
            await self.asks()
            await asyncio.sleep(1)
        self.assertFalse(self.talk.over.done())

    async def test_an_answer_that_is_whole_is_owed_nothing_more(self):
        await self.begins()
        await self.asks()
        await self.bot.push_frame(LLMFullResponseStartFrame())
        await self.bot.push_frame(LLMTextFrame("One. Two."))
        await self.bot.says("a", *range(1, 51))
        await self.bot.says("b", *range(51, 101))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(90)
        self.assertFalse(self.talk.over.done())

    async def test_text_that_nobody_is_to_read_is_owed_no_sound(self):
        await self.begins()
        await self.asks()
        silent = LLMTextFrame("[note]")
        silent.skip_tts = True
        await self.bot.push_frame(silent)
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(60)
        self.assertFalse(self.talk.over.done())

    async def test_an_answer_that_no_voice_can_say_is_owed_no_sound(self):
        await self.begins()
        await self.asks()
        await self.bot.push_frame(LLMFullResponseStartFrame())
        await self.bot.push_frame(LLMTextFrame("\N{THUMBS UP SIGN}"))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(60)
        self.assertFalse(self.talk.over.done())

    async def test_a_question_during_protected_speech_is_not_answered_by_it(self):
        await self.begins()
        await self.bot.begins("notice", kept=True)
        await self.asks()
        await self.bot.gives(piece(1) * 50, "notice", kept=True)
        await self.bot.ends("notice", kept=True)
        await self.ends_after(17)

    async def test_an_answer_that_waits_for_the_line_does_not_end_the_call(self):
        await self.begins()
        await self.asks()
        self.phone.audio.break_off()
        await self.bot.says("a", 1)
        await asyncio.sleep(40)
        self.assertFalse(self.talk.over.done())
        self.phone = Phone(resumed=True)
        self.others.put_nowait(self.phone.audio)
        await asyncio.sleep(1)
        self.assertEqual(self.phone.socket.sounds, [1])


class Seconds(Fails):
    async def hears_the_first(self) -> None:
        await self.begins()
        await self.asks()
        await self.bot.push_frame(LLMFullResponseStartFrame())
        await self.bot.push_frame(LLMTextFrame("One."))
        await self.bot.says("a", 1)
        await asyncio.sleep(1)
        self.assertEqual(self.phone.left, 1)

    async def test_an_agent_that_stops_in_its_answer(self):
        await self.hears_the_first()
        await self.ends_after(14)

    async def test_a_sentence_that_nobody_begins_to_read(self):
        await self.hears_the_first()
        await self.bot.push_frame(LLMTextFrame("Two."))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await self.ends_after(15)

    async def test_the_end_of_the_first_sentence_pays_for_no_other(self):
        await self.begins(plays=False)
        await self.asks()
        await self.bot.push_frame(LLMFullResponseStartFrame())
        await self.bot.push_frame(LLMTextFrame("One."))
        await self.bot.says("a", 1)
        await asyncio.sleep(1)
        await self.bot.push_frame(LLMTextFrame("Two."))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(1)
        self.phone.takes(1)
        await self.ends_after(15)

    async def test_a_sentence_that_begins_without_sound(self):
        await self.hears_the_first()
        await self.bot.push_frame(LLMTextFrame("Two."))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await self.bot.push_frame(TTSStartedFrame(context_id="b"))
        await self.ends_after(15)

    async def test_a_sentence_that_stops_in_the_middle(self):
        await self.hears_the_first()
        await self.bot.push_frame(LLMTextFrame("Two."))
        await self.bot.push_frame(LLMFullResponseEndFrame())
        await self.bot.says("b", 2, 3, stops=False)
        await self.ends_after(15)

    async def test_speech_that_nobody_asked_for_and_that_does_not_end(self):
        await self.begins()
        await self.bot.says("a", 1, stops=False)
        await self.ends_after(15)

    async def test_a_sentence_that_was_cut_is_owed_no_more(self):
        await self.hears_the_first()
        await self.bot.says("b", 2, 3, stops=False)
        await self.bot.broadcast_interruption()
        await asyncio.sleep(60)
        self.assertFalse(self.talk.over.done())


class Late(Fails):
    def _cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        self.voice = Agent()
        return [line.input(), self.bot, self.voice, line.output()]

    async def test_what_an_agent_begins_before_it_hears_of_the_cut_is_owed_nothing(
        self,
    ):
        await self.begins()
        await self.asks()
        await self.bot.broadcast_interruption()
        await asyncio.sleep(0.01)
        await self.voice.push_frame(LLMFullResponseStartFrame())
        await self.voice.push_frame(LLMTextFrame("Gladly."))
        await self.voice.push_frame(TTSStartedFrame(context_id="late"))
        await asyncio.sleep(0.01)
        self.voice.stops.set()
        await asyncio.sleep(60)
        self.assertFalse(self.talk.over.done())

    async def test_a_question_that_comes_on_the_heels_of_a_cut_is_owed(self):
        await self.begins()
        self.voice.stops.set()
        await self.bot.broadcast_interruption()
        await self.asks()
        await self.ends_after(15)

    async def test_a_question_that_comes_before_the_agent_has_stopped_is_owed(self):
        await self.begins()
        await self.bot.broadcast_interruption()
        await asyncio.sleep(1)
        await self.asks()
        await self.voice.push_frame(LLMFullResponseEndFrame())
        await asyncio.sleep(1)
        self.voice.stops.set()
        await self.ends_after(14)


class Lags(Fails):
    async def begins(self, *args, **kwargs) -> None:
        with mock.patch("test_transport.Bot", Slow):
            await super().begins(*args, **kwargs)
        assert isinstance(self.bot, Slow)
        self.slow = self.bot

    async def speaks(self, seconds: float) -> None:
        for _ in range(round(seconds * 50)):
            self.phone.audio.put(piece(1)[:640])
            await asyncio.sleep(0.02)

    async def test_a_service_that_takes_no_sound_ends_the_talk(self):
        await self.begins()
        self.slow.flows.clear()
        speaking = asyncio.create_task(self.speaks(30))
        self.addAsyncCleanup(self._stop, speaking)
        await self.ends_after(15, within=1.6)

    async def test_sound_that_no_service_takes_is_dropped_and_told(self):
        self.patience = TELLS
        await self.begins()
        self.slow.flows.clear()
        await self.speaks(40)
        self.slow.flows.set()
        await asyncio.sleep(0.01)
        self.assertLess(len(self.bot.of(InputAudioRawFrame)), 16.1 * 50)
        (told,) = self.bot.of(ResumedFrame)
        self.assertAlmostEqual(told.resumed.deaf_s, 24, delta=1)
        self.assertEqual(self.troubles(), [Trouble.BEHIND])
        before = len(self.bot.of(InputAudioRawFrame))
        await self.speaks(20)
        self.assertEqual(len(self.bot.of(InputAudioRawFrame)), before + 1000)


class Agents(Fails):
    async def serves(self, answers: Answers) -> None:
        async def vendor(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for message in ws:
                await answers(ws, json.loads(message.data))
            return ws

        app = web.Application()
        app.router.add_get("/{name}", vendor)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        at = f"http://127.0.0.1:{runner.addresses[0][1]}"
        self.brain = Brain({"agent": f"{at}/agent", "notes": f"{at}/notes"})
        await self.begins()

    def _cast(self, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        return [line.input(), self.bot, self.brain, line.output()]

    async def test_an_agent_that_closes_its_connection_ends_the_talk(self):
        async def leaves(ws, asked):
            await ws.close()

        await self.serves(leaves)
        await self.asks()
        await self.ends_after(0)

    async def test_an_agent_that_says_what_nobody_can_read_ends_the_talk(self):
        async def babbles(ws, asked):
            await ws.send_str("{")

        await self.serves(babbles)
        await self.asks()
        await self.ends_after(0)

    async def test_an_agent_that_falls_silent_ends_the_talk(self):
        async def sleeps(ws, asked):
            pass

        await self.serves(sleeps)
        await self.asks()
        await self.ends_after(15)


if __name__ == "__main__":
    unittest.main()
