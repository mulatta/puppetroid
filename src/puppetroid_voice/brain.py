import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Literal

from pipecat.frames.frames import (
    AggregatedTextFrame,
    BotStoppedSpeakingFrame,
    DataFrame,
    EndWorkerFrame,
    Frame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    StartFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.turns.empty_user_turn import EmptyUserTurnConfig

from puppetroid_voice.answer import Speech
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief, Cascade, Refused, below
from puppetroid_voice.conversation import Conversation, Cut, Leave, Say
from puppetroid_voice.phone import Talk, place
from puppetroid_voice.phone import Why as TalkIsOver
from puppetroid_voice.pipeline import Cast, TroubleFrame
from puppetroid_voice.sound import Sound
from puppetroid_voice.transport import HeardFrame, LineTransport
from puppetroid_voice.vigil import Trouble

EVERY_NOISE = LLMUserAggregatorParams(
    empty_user_turn=EmptyUserTurnConfig(max_consecutive_recoveries=sys.maxsize)
)

DIGITS = "1, 2, 3."
SILENCE = Sound(16000, bytes(32000))

log = logging.getLogger(__name__)

type Part = Literal["stt", "tts"]


@dataclass(frozen=True, slots=True)
class Vendors:
    stt: Mapping[str, Callable[[Cascade], STTService]]
    tts: Mapping[str, Callable[[Cascade], TTSService]]
    hears: Mapping[str, Callable[[Cascade, Sound[int]], Awaitable[str]]] = field(
        default_factory=dict
    )
    speaks: Mapping[str, Callable[[Cascade, str], Awaitable[Sound[int]]]] = field(
        default_factory=dict
    )

    def cascade(self, brief: Brief, path: str) -> Cascade:
        model = brief.model
        path = below(path, "model")
        if not isinstance(model, Cascade):
            raise Refused(below(path, "kind"), "cascade")
        for part, vendor, known in (
            ("stt", model.stt.vendor, self.stt),
            ("tts", model.tts.vendor, self.tts),
        ):
            if vendor not in known:
                names = ", ".join(sorted(known)) or "none"
                wanted = f"a vendor that this program knows, and it knows {names}"
                raise Refused(below(below(path, part), "vendor"), wanted)
        return model

    async def fault(self, brief: Brief) -> Part | None:
        model = self.cascade(brief, "")
        words = brief.first or brief.announcement or brief.goodbye or DIGITS
        sound: Sound[int] | None = None
        part: Part = "tts"
        try:
            if speaks := self.speaks.get(model.tts.vendor):
                sound = await speaks(model, words)
                if not sound.samples:
                    return "tts"
            part = "stt"
            if hears := self.hears.get(model.stt.vendor):
                text = await hears(model, sound or SILENCE)
                if sound and not text:
                    return "stt"
        except Exception as failure:  # noqa: BLE001
            what = "the check of a speech server failed: %s, %s"
            aside(partial(log.warning, what, part, place(failure)))
            return part
        return None


@dataclass
class SpeechFrame(DataFrame):
    speech: Speech = field(repr=False)
    over: bool = False


class Ear(FrameProcessor):
    def __init__(self, call: Conversation) -> None:
        super().__init__()
        self._call = call

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InterimTranscriptionFrame | TranscriptionFrame):
            final = isinstance(frame, TranscriptionFrame)
            self._call.guesses(frame.text, final)
        await self.push_frame(frame, direction)


class Brain(FrameProcessor):
    def __init__(self, call: Conversation, talk: Talk, voice: TTSService) -> None:
        super().__init__()
        self._call = call
        self._talk = talk
        self._voice = voice
        self._saying: Speech | None = None
        self._pushing = asyncio.Lock()
        self._obeying: asyncio.Task[None] | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        match frame:
            case LLMContextFrame():
                self._call.asks(_said(frame.context))
                return
            case InterruptionFrame():
                async with self._pushing:
                    self._call.stops()
                    await self._cuts(frame, direction)
                return
            case TroubleFrame():
                self._fails(frame.trouble)
            case UserStartedSpeakingFrame():
                self._call.speaks(True)
            case UserStoppedSpeakingFrame():
                self._call.speaks(False)
            case HeardFrame():
                self._call.was_cut()
            case BotStoppedSpeakingFrame():
                self._call.fell_silent()
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self._obeying = self.create_task(self._obey())

    async def cleanup(self) -> None:
        await super().cleanup()
        if self._obeying is not None:
            await self.cancel_task(self._obeying)

    async def _obey(self) -> None:
        while True:
            order = await self._call.orders.get()
            async with self._pushing:
                match order:
                    case Cut():
                        await self._cuts(InterruptionFrame())
                    case Leave():
                        await self._closes()
                        await self.push_frame(EndWorkerFrame(), FrameDirection.UPSTREAM)
                    case Say(speech) if not speech.cut:
                        await self._says(order)

    async def _cuts(
        self,
        frame: InterruptionFrame,
        direction: FrameDirection = FrameDirection.DOWNSTREAM,
    ) -> None:
        self._saying = None
        await self.push_frame(frame, direction)

    async def _says(self, order: Say) -> None:
        speech = order.speech
        if speech.kept:
            await self._closes()
            await self._marks(speech)
            words = TTSSpeakFrame(order.text)
            words.interruptible = False
            await self.push_frame(words)
            await self._marks(speech, over=True)
            return
        if self._saying is not speech:
            await self._closes()
            await self._marks(speech)
            await self.push_frame(LLMFullResponseStartFrame())
            self._saying = speech
        if order.text:
            await self.push_frame(LLMTextFrame(order.text))
        if order.then == "pause":
            await self.push_frame(LLMFullResponseEndFrame())
            await self.push_frame(LLMFullResponseStartFrame())
        if order.then == "end":
            await self._closes()

    async def _closes(self) -> None:
        if (speech := self._saying) is not None:
            self._saying = None
            await self.push_frame(LLMFullResponseEndFrame())
            await self._marks(speech, over=True)

    async def _marks(self, speech: Speech, over: bool = False) -> None:
        mark = SpeechFrame(speech, over)
        mark.interruptible = not speech.kept
        await self.push_frame(mark)

    def _fails(self, trouble: Trouble) -> None:
        call = self._call
        silent = trouble is Trouble.UNANSWERED and not call.awaits_agent
        mute = not self._voice.is_usable or silent or call.leaving
        match trouble:
            case Trouble.QUIET:
                call.finish("quiet")
            case Trouble.UNANSWERED if call.awaits_agent:
                call.finish("agent_silent")
            case _:
                call.finish("voice_failed", "tts" if mute else "stt")
        if mute:
            self._talk.leave(TalkIsOver.FAILED)


class Scribe(FrameProcessor):
    def __init__(self, call: Conversation) -> None:
        super().__init__()
        self._call = call
        self._speech: Speech | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        match frame:
            case SpeechFrame():
                self._speech = None if frame.over else frame.speech
                if frame.over:
                    self._call.passed(frame.speech)
                return
            case AggregatedTextFrame(context_id=str(name)) if (
                self._speech and not isinstance(frame, TTSTextFrame)
            ):
                self._call.reads(self._speech, name, frame.text)
        await self.push_frame(frame, direction)


def _said(context: LLMContext) -> str:
    last = context.get_messages()[-1]
    if isinstance(last, dict) and last.get("role") == "user":
        return str(last.get("content", ""))
    return ""


def cascading(call: Conversation, vendors: Vendors) -> Cast:
    def cast(brief: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
        model = vendors.cascade(brief, "")
        voice = vendors.tts[model.tts.vendor](model)
        return [
            line.input(),
            vendors.stt[model.stt.vendor](model),
            Ear(call),
            LLMContextAggregatorPair(LLMContext(), user_params=EVERY_NOISE).user(),
            Brain(call, line.talk, voice),
            voice,
            line.output(),
            Scribe(call),
        ]

    return cast
