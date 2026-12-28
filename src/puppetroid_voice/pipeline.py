import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from pipecat.frames.frames import (
    AggregatedTextFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    SystemFrame,
    TextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner

from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Converse, Talk, Why
from puppetroid_voice.speech import WrongSpeech
from puppetroid_voice.trace import Point, Trace
from puppetroid_voice.transport import LineOutput, LineTransport
from puppetroid_voice.vigil import Patience, Trouble, Vigil

type Cast = Callable[[Brief, LineTransport], Sequence[FrameProcessor]]

LOOK_S = 0.5
CANCEL_S = 2.0
POINTS = {
    TranscriptionFrame: Point.FINAL,
    LLMContextFrame: Point.ASKED,
    LLMTextFrame: Point.THOUGHT,
    AggregatedTextFrame: Point.TOLD,
    TTSAudioRawFrame: Point.READ,
}

log = logging.getLogger(__name__)


@dataclass
class TroubleFrame(SystemFrame):
    trouble: Trouble


class Watch(BaseObserver):
    def __init__(self, trace: Trace, vigil: Vigil) -> None:
        super().__init__(observe_every_push=False)
        self._trace = trace
        self._vigil = vigil

    async def on_push_frame(self, data: FramePushed) -> None:
        frame = data.frame
        if not isinstance(data.source, LineOutput):
            self._follow(frame, asyncio.get_running_loop().time())
        for kind, point in POINTS.items():
            if isinstance(frame, kind):
                ago = data.source.get_clock().get_time() - data.timestamp
                text = frame.text if isinstance(frame, TextFrame) else ""
                self._trace.note(point, time.monotonic_ns() - ago, text)

    def _follow(self, frame: Frame, at: float) -> None:
        vigil = self._vigil
        match frame:
            case UserStartedSpeakingFrame():
                vigil.speaks(True, at)
                vigil.is_cut()
            case UserStoppedSpeakingFrame():
                vigil.speaks(False, at)
            case TranscriptionFrame() | InterimTranscriptionFrame():
                vigil.hears(at)
            case InterruptionFrame():
                vigil.is_cut()
            case LLMContextFrame():
                vigil.asks(frame.id, at)
            case TTSSpeakFrame() if _can_be_said(frame.text):
                vigil.asks(frame.id, at)
                vigil.words(at)
            case (
                LLMFullResponseStartFrame() | LLMTextFrame() | LLMFullResponseEndFrame()
            ) if vigil.contexts.lag:
                vigil.moves(at)
            case LLMFullResponseStartFrame():
                vigil.begins(at)
            case LLMTextFrame() if _can_be_said(frame.text) and not frame.skip_tts:
                vigil.words(at)
            case LLMFullResponseEndFrame():
                vigil.answers_nothing_more(at)
            case LLMTextFrame() | AggregatedTextFrame() | TTSStartedFrame():
                vigil.moves(at)
            case TTSAudioRawFrame() | TTSStoppedFrame():
                context = vigil.contexts.of(frame.context_id)
                if context is None or context.cut:
                    return
                if isinstance(frame, TTSStoppedFrame):
                    vigil.has_read(at)
                elif frame.audio and context.made:
                    vigil.says(context, at)
            case EndFrame():
                vigil.ends(at)


def _can_be_said(text: str) -> bool:
    return any(letter.isalnum() for letter in text)


def conversing(cast: Cast, patience: Patience | None = None) -> Converse:
    async def converse(brief: Brief, talk: Talk) -> None:
        now = asyncio.get_running_loop().time
        vigil = Vigil(patience or Patience(), talk.contexts, now())
        worker = PipelineWorker(
            Pipeline(list(cast(brief, LineTransport(talk, vigil)))),
            params=PipelineParams(
                audio_in_sample_rate=talk.rate,
                audio_out_sample_rate=talk.rate,
                enable_metrics=False,
                enable_usage_metrics=False,
            ),
            enable_rtvi=False,
            enable_turn_tracking=False,
            idle_timeout_secs=None,
            cancel_timeout_secs=CANCEL_S,
            observers=[Watch(talk.trace, vigil)],
        )

        async def tells(trouble: Trouble) -> None:
            what = "a conversation is in trouble: %s"
            aside(partial(log.warning, what, trouble.value))
            if vigil.patience.ends or vigil.ending:
                talk.leave(Why.FAILED)
            else:
                await worker.queue_frame(TroubleFrame(trouble))

        async def keeps_watch() -> None:
            while True:
                await asyncio.sleep(LOOK_S)
                trouble = vigil.trouble(now(), talk.last_left)
                if trouble is not None:
                    await tells(trouble)

        dead: set[FrameProcessor] = set()
        refused: list[WrongSpeech] = []

        @worker.event_handler("on_pipeline_error")
        async def on_error(_: PipelineWorker, frame: ErrorFrame) -> None:
            failed, failure = frame.processor, frame.exception
            what, kind = "%s failed: %s %s", type(failure).__name__
            if isinstance(failure, WrongSpeech):
                kind = f"{kind}, {failure}"
                refused.append(failure)
                talk.leave(Why.FAILED)
            aside(partial(log.warning, what, str(failed), str(frame.category), kind))
            if failed is not None and not failed.is_usable and failed not in dead:
                dead.add(failed)
                await tells(Trouble.DEAD)

        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(worker)
        running = asyncio.create_task(runner.run())
        watching = asyncio.create_task(keeps_watch())
        try:
            await asyncio.wait({running, talk.over}, return_when="FIRST_COMPLETED")
        finally:
            talk.leave(Why.FAILED)
            watching.cancel()
            running.cancel()
            await asyncio.wait({running, watching})
        if not running.cancelled():
            running.result()
        if refused:
            raise refused[0]

    return converse
