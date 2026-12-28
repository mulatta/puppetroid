import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from loguru import logger
from pipecat.audio.utils import create_stream_resampler
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    DataFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputDTMFFrame,
    OutputDTMFUrgentFrame,
    StartFrame,
    SystemFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameCallback, FrameDirection
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import BaseTransport, TransportParams

from puppetroid_voice.phone import Account, Piece, Resumed, Spoken, Talk
from puppetroid_voice.sound import Sound
from puppetroid_voice.speech import Context, WrongSpeech
from puppetroid_voice.vigil import Vigil

NEVER_S = 1e9
PIECE_S = 0.04
AHEAD_S = 600.0
PROBE_S = 1.0

logger.disable("pipecat")


@dataclass
class HeardFrame(SystemFrame):
    rate: int
    spoken: tuple[Spoken, ...]


@dataclass
class ResumedFrame(SystemFrame):
    resumed: Resumed


@dataclass
class UnsaidFrame(SystemFrame):
    context_id: str


@dataclass
class ProbeFrame(SystemFrame):
    passed: Callable[[], Awaitable[None]] = field(repr=False)


@dataclass
class PieceFrame(DataFrame):
    piece: Piece = field(repr=False)


class Cutter:
    def __init__(self, rate: int) -> None:
        self._rate = rate
        self._size = 2 * round(rate * PIECE_S)
        self.begin()

    def begin(self) -> None:
        self._resampler = create_stream_resampler()
        self._half = b""

    async def cut(self, context: Context, frame: OutputAudioRawFrame) -> list[Piece]:
        pcm = self._half + frame.audio
        whole = len(pcm) // 2 * 2
        self._half = pcm[whole:]
        return self._pieces(
            context,
            await self._resampler.resample(pcm[:whole], frame.sample_rate, self._rate),
        )

    async def rest(self, context: Context) -> list[Piece]:
        return self._pieces(context, await self._resampler.flush())

    def _pieces(self, context: Context, pcm: bytes) -> list[Piece]:
        return [
            Piece(context, Sound(self._rate, pcm[at : at + self._size]))
            for at in range(0, len(pcm), self._size)
        ]


def _place(frame: InterruptionFrame) -> int:
    return max(frame.id, frame.broadcast_sibling_id or 0)


class LineOutput(BaseOutputTransport):
    def __init__(self, talk: Talk, vigil: Vigil, params: TransportParams) -> None:
        super().__init__(params)
        self._talk = talk
        self._vigil = vigil
        self._cutter = Cutter(talk.rate)
        self._ahead = 0
        self._unsaid: Context | None = None
        self._speaks = asyncio.Event()
        self._stopped = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)
        self._tasks = [
            self.create_task(self._talk.carry()),
            self.create_task(self._follow()),
        ]

    async def stop(self, frame: EndFrame) -> None:
        await super().stop(frame)
        await self._talk.finish()

    async def cleanup(self) -> None:
        await super().cleanup()
        for task in self._tasks:
            await self.cancel_task(task)

    async def queue_frame(
        self,
        frame: Frame,
        direction: FrameDirection = FrameDirection.DOWNSTREAM,
        callback: FrameCallback | None = None,
    ) -> None:
        contexts, kept = self._talk.contexts, not frame.interruptible
        match frame:
            case InterruptionFrame():
                await self.cut(frame)
                contexts.passes(_place(frame))
            case TTSStartedFrame():
                context = contexts.begin(frame.context_id, kept, frame.id)
                if context is None:
                    return
                self._cutter.begin()
            case TTSAudioRawFrame():
                context = contexts.sound(frame.context_id, kept, frame.sample_rate)
                if context is not None:
                    await self._put(await self._cutter.cut(context, frame))
                return
            case TTSStoppedFrame():
                context = contexts.end(frame.context_id, kept)
                if context is None:
                    return
                await self._put(await self._cutter.rest(context))
            case OutputAudioRawFrame() | OutputDTMFFrame() | OutputDTMFUrgentFrame():
                raise WrongSpeech("sound came that is no speech of a context")
            case EndFrame() if contexts.open is not None:
                await self._put(await self._cutter.rest(contexts.open))
        await super().queue_frame(frame, direction, callback)

    async def cut(self, frame: InterruptionFrame) -> None:
        account = self._talk.cut(_place(frame))
        if account is None:
            return
        self._vigil.is_cut(_place(frame))
        self._ahead = self._talk.contexts.ahead
        self._stopped.set()
        await self.push_frame(
            HeardFrame(account.rate, account.spoken), FrameDirection.UPSTREAM
        )

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        if isinstance(frame, ProbeFrame):
            await frame.passed()
            return
        await super().process_frame(frame, direction)

    async def write_frame(self, frame: Frame) -> bool:
        match frame:
            case PieceFrame() if not frame.piece.context.cut:
                samples = frame.piece.sound.samples
                frame.piece.context.ahead -= samples
                self._ahead -= samples
                await self._say(frame.piece)
            case TTSStoppedFrame():
                self._stopped.set()
        return False

    async def _put(self, pieces: list[Piece]) -> None:
        for piece in pieces:
            context, samples = piece.context, piece.sound.samples
            if context is self._unsaid:
                return
            if self._ahead + samples > AHEAD_S * self._talk.rate:
                self._unsaid = context
                await self.push_frame(
                    UnsaidFrame(context.name), FrameDirection.UPSTREAM
                )
                return
            context.made += samples
            context.ahead += samples
            self._ahead += samples
            frame = PieceFrame(piece)
            frame.interruptible = not context.kept
            await super().queue_frame(frame)

    async def _say(self, piece: Piece) -> None:
        self._stopped.clear()
        if not self._speaks.is_set():
            self._speaks.set()
            await self.broadcast_frame(BotStartedSpeakingFrame)
        if await self._talk.say(piece):
            name, pcm = piece.context.name, piece.sound.pcm
            await self.push_frame(
                TTSAudioRawFrame(pcm, self._talk.rate, 1, context_id=name)
            )

    async def _follow(self) -> None:
        while not self._talk.over.done():
            await self._speaks.wait()
            await self._talk.silence()
            await self._stopped.wait()
            if self._talk.silent:
                self._speaks.clear()
                await self.broadcast_frame(BotStoppedSpeakingFrame)


class LineInput(BaseInputTransport):
    def __init__(
        self, talk: Talk, vigil: Vigil, output: LineOutput, params: TransportParams
    ) -> None:
        super().__init__(params)
        self._talk = talk
        self._vigil = vigil
        self._output = output
        self._hearing: asyncio.Task[None] | None = None
        self._ended = False
        self._asked: float | None = None
        self._ask_at = 0.0
        self._deaf_since: float | None = None

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)
        self._hearing = self.create_task(self._hear())

    async def cleanup(self) -> None:
        await super().cleanup()
        if self._hearing is not None:
            await self.cancel_task(self._hearing)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        match frame:
            case InterruptionFrame():
                await self._output.cut(frame)
            case EndFrame():
                self._ended = True
        await super().process_frame(frame, direction)

    async def _hear(self) -> None:
        async for heard in self._talk.hears():
            match heard:
                case Account():
                    await self.push_frame(HeardFrame(heard.rate, heard.spoken))
                case Resumed():
                    await self.push_frame(ResumedFrame(heard))
                case _:
                    await self._take(heard)

    async def _take(self, pcm: bytes) -> None:
        now = self._now()
        if self._ended or self._deaf_since is not None:
            return
        if self._asked is None and now >= self._ask_at:
            self._asked = self._vigil.behind = now
            await self.push_frame(ProbeFrame(self._passed))
        elif (
            self._asked is not None
            and now - self._asked >= self._vigil.patience.answer_s
        ):
            self._deaf_since = now
            return
        await self.push_audio_frame(InputAudioRawFrame(pcm, self._talk.rate, 1))

    async def _passed(self) -> None:
        now, since = self._now(), self._deaf_since
        self._asked = self._vigil.behind = self._deaf_since = None
        self._ask_at = now + PROBE_S
        if since is not None:
            await self.push_frame(ResumedFrame(Resumed(now - since, 0)))

    def _now(self) -> float:
        return asyncio.get_running_loop().time()


class LineTransport(BaseTransport):
    def __init__(self, talk: Talk, vigil: Vigil) -> None:
        super().__init__()
        self.talk = talk
        params = TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_out_end_silence_secs=0,
            write_timeout_secs=NEVER_S,
        )
        self._output = LineOutput(talk, vigil, params)
        self._input = LineInput(talk, vigil, self._output, params)

    def input(self) -> LineInput:
        return self._input

    def output(self) -> LineOutput:
        return self._output
