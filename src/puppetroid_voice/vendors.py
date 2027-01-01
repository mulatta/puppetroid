import asyncio
import io
import wave
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from functools import partial
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout, FormData, request
from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    TranscriptionFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessorSetup
from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import SegmentedSTTService, STTService
from pipecat.services.tts_service import TTSService
from pipecat.utils.time import time_now_iso8601

from puppetroid_voice.brain import Vendors
from puppetroid_voice.brief import Cascade, Credential, Preset
from puppetroid_voice.sound import Sound

OPENAI_RATE = 24000
OPENAI_WRITES_S = 10.0
OPENAI_SPEAKS_S = 10.0
QWEN_LANGUAGES = {
    "de": "German",
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "pt": "Portuguese",
    "ru": "Russian",
    "zh": "Chinese",
}


class ElevenLabsTts(ElevenLabsTTSService):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(reuse_context_id_within_turn=False, **kwargs)
        self._push_text_frames = True
        self._stopped: str | None = None
        self._free = asyncio.Event()
        self._free.set()
        self._connecting = asyncio.Lock()

    async def _connect_websocket(self) -> None:
        async with self._connecting:
            await super()._connect_websocket()

    async def tts_process_generator(
        self, context_id: str, generator: AsyncGenerator[Frame | None]
    ) -> None:
        await self._free.wait()
        self._free.clear()
        try:
            await super().tts_process_generator(context_id, generator)
            await self.flush_audio(context_id)
            await self._close_context(context_id)
        finally:
            if not self.audio_context_available(context_id):
                self._free.set()

    async def on_turn_context_created(self, context_id: str) -> None:
        pass

    async def on_turn_context_completed(self) -> None:
        self._turn_context_id = None

    async def on_audio_context_completed(self, context_id: str) -> None:
        await super().on_audio_context_completed(context_id)
        await self.push_frame(TTSStoppedFrame(context_id=context_id))
        self._free.set()

    async def on_audio_context_interrupted(self, context_id: str) -> None:
        self._free.set()
        await super().on_audio_context_interrupted(context_id)

    async def add_word_timestamps(
        self,
        word_times: Sequence[Any],
        context_id: str | None = None,
        includes_inter_frame_spaces: bool | None = None,
        pre_merge_tokens: bool = False,
    ) -> None:
        pass

    async def push_frame(
        self, frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM
    ) -> None:
        if isinstance(frame, TTSStoppedFrame):
            if frame.context_id == self._stopped:
                return
            self._stopped = frame.context_id
        await super().push_frame(frame, direction)


class OpenAiStt(SegmentedSTTService):
    def __init__(self, url: str, model: Cascade) -> None:
        super().__init__(
            settings=STTSettings(model=model.stt.name, language=model.language)
        )
        self._writes = partial(_writes, url, model)

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None]:
        try:
            text = await self._writes(audio)
        except (ClientError, TimeoutError) as failure:
            await self.push_error(
                str(failure), exception=failure, force_treat_as_permanent=True
            )
            return
        if text:
            yield TranscriptionFrame(text, "", time_now_iso8601())


class OpenAiTts(TTSService):
    def __init__(self, url: str, model: Cascade) -> None:
        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            reuse_context_id_within_turn=False,
            settings=TTSSettings(
                model=model.tts.name, voice=_voice(model), language=model.language
            ),
        )
        self._url = _speech_of(url)
        self._key = model.tts.key
        self._how = _manner(model)
        self._http: ClientSession | None = None

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        self._http = ClientSession(headers=_bearer(self._key), raise_for_status=True)

    async def cleanup(self) -> None:
        await super().cleanup()
        if self._http is not None:
            await self._http.close()

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None]:
        assert self._http is not None
        try:
            async with self._http.post(
                self._url, json=self._how | {"input": text}
            ) as answer:
                async for frame in self._stream_audio_frames_from_iterator(
                    answer.content.iter_any(),
                    in_sample_rate=OPENAI_RATE,
                    context_id=context_id,
                ):
                    yield frame
        except (ClientError, TimeoutError) as failure:
            yield ErrorFrame(error=str(failure), exception=failure)
        await self.remove_audio_context(context_id)


async def _writes(url: str, model: Cascade, audio: bytes) -> str:
    form = FormData({"model": model.stt.name})
    if language := _language(model):
        form.add_field("language", language)
    form.add_field("file", audio, filename="said.wav", content_type="audio/wav")
    async with request(
        "POST",
        f"{url.rstrip('/')}/v1/audio/transcriptions",
        data=form,
        headers=_bearer(model.stt.key),
        raise_for_status=True,
        timeout=ClientTimeout(total=OPENAI_WRITES_S),
    ) as answer:
        return (await answer.json())["text"].strip()


async def _hears(url: str, model: Cascade, sound: Sound[int]) -> str:
    file = io.BytesIO()
    with wave.open(file, "wb") as said:
        said.setnchannels(1)
        said.setsampwidth(2)
        said.setframerate(sound.rate)
        said.writeframes(sound.pcm)
    return await _writes(url, model, file.getvalue())


async def _speaks(url: str, model: Cascade, text: str) -> Sound[int]:
    async with request(
        "POST",
        _speech_of(url),
        json=_manner(model) | {"input": text},
        headers=_bearer(model.tts.key),
        raise_for_status=True,
        timeout=ClientTimeout(total=OPENAI_SPEAKS_S),
    ) as answer:
        return Sound(OPENAI_RATE, await answer.read())


def _speech_of(url: str) -> str:
    return f"{url.rstrip('/')}/v1/audio/speech"


def _manner(model: Cascade) -> dict[str, str]:
    manner = {
        "model": model.tts.name,
        "voice": _voice(model),
        "response_format": "pcm",
        "stream_format": "audio",
    }
    named = QWEN_LANGUAGES.get(_language(model))
    if named and "qwen" in model.tts.name.lower():
        manner["language"] = named
    return manner


def _bearer(key: Credential) -> dict[str, str]:
    return {"Authorization": f"Bearer {key.reveal()}"}


def _language(model: Cascade) -> str:
    return (model.language or "").partition("-")[0].lower()


def _voice(model: Cascade) -> str:
    voice = model.tts.voice
    return voice.name if isinstance(voice, Preset) else voice.id


def _elevenlabs_tts(model: Cascade) -> TTSService:
    return ElevenLabsTts(
        api_key=model.tts.key.reveal(),
        settings=ElevenLabsTts.Settings(
            model=model.tts.name, voice=_voice(model), language=model.language
        ),
    )


def _elevenlabs_stt(model: Cascade) -> STTService:
    return ElevenLabsRealtimeSTTService(
        api_key=model.stt.key.reveal(),
        settings=ElevenLabsRealtimeSTTService.Settings(
            model=model.stt.name, language=model.language
        ),
    )


def known(openai_stt: str | None = None, openai_tts: str | None = None) -> Vendors:
    hear: dict[str, Callable[[Cascade], STTService]] = {"elevenlabs": _elevenlabs_stt}
    speak: dict[str, Callable[[Cascade], TTSService]] = {"elevenlabs": _elevenlabs_tts}
    hears: dict[str, Callable[[Cascade, Sound[int]], Awaitable[str]]] = {}
    speaks: dict[str, Callable[[Cascade, str], Awaitable[Sound[int]]]] = {}
    if openai_stt is not None:
        hear["openai"] = partial(OpenAiStt, openai_stt)
        hears["openai"] = partial(_hears, openai_stt)
    if openai_tts is not None:
        speak["openai"] = partial(OpenAiTts, openai_tts)
        speaks["openai"] = partial(_speaks, openai_tts)
    return Vendors(hear, speak, hears, speaks)
