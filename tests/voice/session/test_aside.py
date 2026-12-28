import asyncio
import io
import logging
import threading
import time
import unittest

from fakewire import SAMPLES
from loguru import logger
from pipecat.frames.frames import (
    AggregatedTextFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService
from pipecat.utils.errors import ErrorCategory
from pipecat.utils.text.base_text_aggregator import AggregationType
from test_transport import Conversation
from test_voice_talk import Scene

from puppetroid_voice.aside import Aside, aside
from puppetroid_voice.trace import Trace

SECRET = "my card number is nine"


class Keeps(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class Work(unittest.TestCase):
    def test_it_is_done_in_order_and_away_from_the_caller(self):
        done, does = [], Aside()
        for number in range(3):
            does(lambda number=number: done.append((number, threading.get_ident())))
        self.assertTrue(does.settle(5))
        self.assertEqual([number for number, _ in done], [0, 1, 2])
        self.assertNotIn(threading.get_ident(), [thread for _, thread in done])

    def test_what_fails_is_told_by_its_kind_and_the_rest_goes_on(self):
        def fails():
            raise OSError(SECRET)

        does, done = Aside(), []
        with self.assertLogs("puppetroid_voice.aside", "WARNING") as told:
            does(fails)
            does(lambda: done.append(1))
            self.assertTrue(does.settle(5))
        self.assertEqual(done, [1])
        self.assertIn("OSError", told.output[0])
        self.assertNotIn(SECRET, told.output[0])

    def test_work_that_hangs_makes_no_queue_without_end(self):
        gate, does = threading.Event(), Aside(most=10)
        self.addCleanup(gate.set)
        begun = time.monotonic()
        for _ in range(100):
            does(gate.wait)
        self.assertLess(time.monotonic() - begun, 1)
        self.assertGreaterEqual(does.missed, 89)


class Traces(Scene):
    async def heard_through(self, trace: Trace) -> None:
        self.talk.trace = trace
        for number in (1, 2, 3):
            await self.says(number)
            self.phone.takes(1)
            await asyncio.sleep(0)
        self.assertEqual(self.phone.socket.sounds, [1, 2, 3])
        self.assertEqual(self.count(), (3 * SAMPLES, 3 * SAMPLES))

    async def test_a_trace_that_cannot_be_written_loses_no_sound(self):
        def unwritable(_):
            raise OSError("no room")

        with self.assertLogs("puppetroid_voice.aside", "WARNING"):
            await self.heard_through(Trace(unwritable))
            self.assertTrue(aside.settle(5))

    async def test_a_trace_that_takes_long_does_not_stop_the_loop(self):
        begun = time.monotonic()
        await self.heard_through(Trace(lambda _: time.sleep(0.3)))
        self.assertLess(time.monotonic() - begun, 0.2)

    async def test_a_log_that_takes_long_does_not_stop_the_loop(self):
        class Slow(logging.Handler):
            def emit(self, record):
                time.sleep(0.3)

        slow, root = Slow(), logging.getLogger("puppetroid_voice")
        root.addHandler(slow)
        self.addCleanup(root.removeHandler, slow)
        level = root.level
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        begun = time.monotonic()
        await self.heard_through(Trace())
        self.assertLess(time.monotonic() - begun, 0.2)


class Voice(TTSService):
    def __init__(self) -> None:
        super().__init__(settings=TTSSettings(model=None, voice=None, language=None))

    async def run_tts(self, text, context_id):
        raise ValueError(f"cannot read {text!r}")
        yield


class Secrets(Conversation):
    def _cast(self, _, line):
        self.voice = Voice()
        return [line.input(), self.bot, self.voice, line.output()]

    async def test_no_log_at_any_level_has_a_word_that_was_said(self):
        await self.says_no_word()

    async def test_no_step_that_asyncio_tells_has_a_word_that_was_said(self):
        asyncio.get_running_loop().slow_callback_duration = 0
        await self.says_no_word()

    async def says_no_word(self) -> None:
        told = io.StringIO()
        sink = logger.add(told, level=0, backtrace=True, diagnose=True)
        self.addCleanup(logger.remove, sink)
        handler, root = logging.StreamHandler(told), logging.getLogger()
        handler.setLevel(0)
        root.addHandler(handler)
        self.addCleanup(root.removeHandler, handler)
        ours = logging.getLogger("puppetroid_voice")
        ours.setLevel(1)
        self.addCleanup(ours.setLevel, logging.NOTSET)

        await self.begins()
        context = LLMContext([{"role": "user", "content": SECRET}])
        for frame in (
            TranscriptionFrame(SECRET, "", ""),
            LLMContextFrame(context),
            LLMFullResponseStartFrame(),
            LLMTextFrame(SECRET + ". "),
            LLMFullResponseEndFrame(),
            AggregatedTextFrame(SECRET, AggregationType.SENTENCE),
            TTSSpeakFrame(SECRET),
        ):
            await self.bot.push_frame(frame)
        await asyncio.sleep(1)
        await self.voice.push_error(
            f"no voice for {SECRET}",
            ValueError(SECRET),
            category=ErrorCategory.AUTHENTICATION,
        )
        await self.bot.push_frame(TTSSpeakFrame(SECRET))
        await asyncio.wait({self.talking}, timeout=30)
        self.assertTrue(aside.settle(5))
        self.assertIn("Voice#", told.getvalue())
        self.assertNotIn("nine", told.getvalue())

    async def test_a_record_holds_no_processor_and_no_failure(self):
        keeps, ours = Keeps(), logging.getLogger("puppetroid_voice")
        ours.addHandler(keeps)
        self.addCleanup(ours.removeHandler, keeps)
        await self.begins()
        await self.voice.push_error(
            f"no voice for {SECRET}",
            ValueError(SECRET),
            category=ErrorCategory.AUTHENTICATION,
        )
        await asyncio.wait({self.talking}, timeout=5)
        self.assertTrue(aside.settle(5))
        self.assertIn("Voice#", keeps.records[0].getMessage())
        for record in keeps.records:
            self.assertIsNone(record.exc_info)
            assert isinstance(record.args, tuple)
            self.assertEqual({type(one) for one in record.args}, {str})


if __name__ == "__main__":
    unittest.main()
