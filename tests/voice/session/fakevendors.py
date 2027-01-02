import asyncio
from collections.abc import AsyncGenerator

from fakewire import RATE
from pipecat.frames.frames import (
    Frame,
    InterimTranscriptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    STTMetadataFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStoppedFrame,
)
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies

from puppetroid_voice.brain import Vendors
from puppetroid_voice.brief import Cascade
from puppetroid_voice.sound import Sound

CHARACTER_S = 0.05


class FakeStt(STTService):
    def __init__(self, model: Cascade) -> None:
        super().__init__(settings=STTSettings(model=None, language=None))
        self.model = model

    @property
    def supports_ttfs(self) -> bool:
        return False

    def service_metadata_frame(self) -> STTMetadataFrame:
        frame = super().service_metadata_frame()
        frame.user_turn_strategies = ExternalUserTurnStrategies()
        return frame

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None]:
        yield None

    async def begins(self) -> None:
        await self.broadcast_frame(ProposedUserStartedSpeakingFrame)

    async def guesses(self, text: str) -> None:
        await self.push_frame(InterimTranscriptionFrame(text, "", ""))

    async def writes(self, text: str) -> None:
        await self.push_frame(TranscriptionFrame(text, "", "", finalized=True))

    async def stops(self) -> None:
        await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)

    async def hears(self, text: str) -> None:
        await self.begins()
        if text:
            await self.writes(text)
        await self.stops()


class FakeTts(TTSService):
    def __init__(self, model: Cascade) -> None:
        super().__init__(
            push_start_frame=True,
            reuse_context_id_within_turn=False,
            settings=TTSSettings(model=None, voice=None, language=None),
        )
        self.model = model
        self.read: list[str] = []
        self.speaks = True

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None]:
        self.read.append(text)
        if not self.speaks:
            return
        pcm = b"\1\2" * round(len(text) * CHARACTER_S * RATE)
        yield TTSAudioRawFrame(pcm, RATE, 1, context_id=context_id)
        yield TTSStoppedFrame(context_id=context_id)
        await self.remove_audio_context(context_id)


class Made:
    def __init__(self) -> None:
        self.stt: list[FakeStt] = []
        self.tts: list[FakeTts] = []
        self.broken: set[str] = set()
        self.asked: list[str] = []
        self.may_answer = asyncio.Event()
        self.may_answer.set()

    def _stt(self, model: Cascade) -> FakeStt:
        self.stt.append(FakeStt(model))
        return self.stt[-1]

    def _tts(self, model: Cascade) -> FakeTts:
        self.tts.append(FakeTts(model))
        return self.tts[-1]

    @property
    def vendors(self) -> Vendors:
        return Vendors(
            {"writer": self._stt},
            {"reader": self._tts},
            {"writer": self._hears},
            {"reader": self._speaks},
        )

    async def _speaks(self, model: Cascade, text: str) -> Sound[int]:
        self.asked.append(text)
        await self.may_answer.wait()
        return Sound(RATE, b"" if "tts" in self.broken else text.encode("utf-16-le"))

    async def _hears(self, model: Cascade, sound: Sound[int]) -> str:
        text = sound.pcm.decode("utf-16-le")
        self.asked.append(f"heard {text}")
        return "" if "stt" in self.broken else text
