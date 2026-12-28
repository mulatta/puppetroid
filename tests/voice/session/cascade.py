import asyncio
import gc
import json
import logging
import os
import sys
from collections import deque
from collections.abc import AsyncGenerator, Callable, Sequence
from functools import partial
from itertools import takewhile
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType
from fakewire import BRIEF
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    STTMetadataFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
)
from pipecat.processors.frame_processor import (
    FrameDirection,
    FrameProcessor,
    FrameProcessorSetup,
)
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies

from puppetroid.call_client.line import Line
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Attendant
from puppetroid_voice.pipeline import Cast, conversing
from puppetroid_voice.trace import Stage
from puppetroid_voice.transport import HeardFrame, LineTransport

type Places = dict[str, str]


class Vendor:
    def __init__(
        self, owner: FrameProcessor, url: str, got: Callable[[Any], Any]
    ) -> None:
        self._owner = owner
        self._url = url
        self._got = got
        self._session: ClientSession | None = None
        self._reading: asyncio.Task[None] | None = None
        self.socket: ClientWebSocketResponse | None = None

    async def open(self, rate: int | None = None) -> None:
        self._session = ClientSession()
        query = {} if rate is None else {"rate": str(rate)}
        self.socket = await self._session.ws_connect(self._url, params=query)
        self._reading = asyncio.create_task(self._read(self.socket))

    async def _read(self, socket: ClientWebSocketResponse) -> None:
        failure = None
        try:
            async for message in socket:
                binary = message.type is WSMsgType.BINARY
                await self._got(message.data if binary else json.loads(message.data))
        except Exception as why:  # noqa: BLE001
            failure = why
        await self._owner.push_error(
            "the connection of a vendor is over", failure, force_treat_as_permanent=True
        )

    async def send(self, what: bytes | dict[str, Any]) -> None:
        assert self.socket is not None
        if isinstance(what, bytes):
            await self.socket.send_bytes(what)
        else:
            await self.socket.send_json(what)

    async def close(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
        if self.socket is not None:
            await self.socket.close()
        if self._session is not None:
            await self._session.close()


class Stt(STTService):
    def __init__(self, places: Places) -> None:
        super().__init__(settings=STTSettings(model=None, language=None))
        self._vendor = Vendor(self, places["stt"], self._told)

    @property
    def supports_ttfs(self) -> bool:
        return False

    def service_metadata_frame(self) -> STTMetadataFrame:
        frame = super().service_metadata_frame()
        frame.user_turn_strategies = ExternalUserTurnStrategies()
        return frame

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        await self._vendor.open(self.sample_rate)

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._vendor.close()

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None]:
        await self._vendor.send(audio)
        yield None

    async def _told(self, told: dict[str, str]) -> None:
        match told:
            case {"type": "started"}:
                await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
            case {"type": "partial", "text": text}:
                await self.push_frame(InterimTranscriptionFrame(text, "", ""))
            case {"type": "final", "text": text}:
                await self.push_frame(TranscriptionFrame(text, "", "", finalized=True))
                await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)


class Brain(FrameProcessor):
    def __init__(self, places: Places) -> None:
        super().__init__()
        self._agent = Vendor(self, places["agent"], self._told)
        self._notes = Vendor(self, places["notes"], self._told)
        self._ask = 0
        self._answering = False

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        await self._agent.open()
        await self._notes.open()

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._agent.close()
        await self._notes.close()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        match frame:
            case LLMContextFrame():
                self._ask += 1
                self._answering = False
                last = frame.context.get_messages()[-1]
                assert isinstance(last, dict)
                asked = {"type": "turn", "id": self._ask, "text": last["content"]}
                await self._agent.send(asked)
                return
            case InterruptionFrame():
                self._ask += 1
                await self._agent.send({"type": "stop"})
            case HeardFrame():
                if frame.spoken:
                    heard = {"type": "heard", "samples": frame.spoken[-1].heard}
                    await self._notes.send(heard)
                return
        await self.push_frame(frame, direction)

    async def _told(self, told: dict[str, Any]) -> None:
        if told["id"] != self._ask:
            return
        if not self._answering:
            self._answering = True
            await self.push_frame(LLMFullResponseStartFrame())
        if told["type"] == "text":
            await self.push_frame(LLMTextFrame(told["text"]))
        else:
            await self.push_frame(LLMFullResponseEndFrame())


class Tts(TTSService):
    def __init__(self, places: Places) -> None:
        super().__init__(
            push_start_frame=True,
            settings=TTSSettings(model=None, voice=None, language=None),
        )
        self._vendor = Vendor(self, places["tts"], self._told)
        self._saying: deque[str] = deque()
        self._whole: str | None = None
        self._stopping = 0

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        await self._vendor.open(self.sample_rate)

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._vendor.close()

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None]:
        self._saying.append(context_id)
        await self._vendor.send({"type": "say", "text": text})
        yield None

    async def flush_audio(self, context_id: str | None = None) -> None:
        self._whole = context_id
        await self._ends(context_id)

    async def on_audio_context_interrupted(self, context_id: str) -> None:
        if self._saying:
            self._saying.clear()
            self._stopping += 1
            await self._vendor.send({"type": "stop"})

    async def _ends(self, context_id: str | None) -> None:
        if context_id == self._whole and context_id not in self._saying:
            stopped = TTSStoppedFrame(context_id=context_id)
            await self.append_to_audio_context(context_id, stopped)
            await self.remove_audio_context(context_id)

    async def _told(self, told: bytes | dict[str, str]) -> None:
        if isinstance(told, dict) and told["type"] == "stopped":
            self._stopping -= 1
        elif self._stopping:
            return
        elif isinstance(told, bytes):
            context = self._saying[0]
            sound = TTSAudioRawFrame(told, self.sample_rate, 1, context_id=context)
            await self.append_to_audio_context(context, sound)
        else:
            await self._ends(self._saying.popleft())


class Alone(FrameProcessor):
    def __init__(self, places: Places, rate: int) -> None:
        super().__init__()
        self._rate = rate
        self._bench = Vendor(self, places["alone"], self._told)
        self._notes = Vendor(self, places["notes"], self._told)
        self._made: dict[str, int] = {}
        self._begun = 0
        self._context: str | None = None

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        await self._bench.open(self._rate)
        await self._notes.open()

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._bench.close()
        await self._notes.close()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        match frame:
            case InputAudioRawFrame():
                await self._bench.send(frame.audio)
            case HeardFrame():
                if frame.spoken:
                    last = frame.spoken[-1]
                    named = self._made.items()
                    before = takewhile(lambda one: one[0] != last.context_id, named)
                    heard = sum(made for _, made in before) + last.heard
                    await self._notes.send({"type": "heard", "samples": heard})
                self._made.clear()
            case _:
                await self.push_frame(frame, direction)

    async def _told(self, told: bytes | dict[str, str]) -> None:
        if isinstance(told, bytes):
            if self._context is None:
                self._begun += 1
                self._context = str(self._begun)
                self._made[self._context] = 0
                await self.push_frame(TTSStartedFrame(context_id=self._context))
            self._made[self._context] += len(told) // 2
            sound = TTSAudioRawFrame(told, self._rate, 1, context_id=self._context)
            await self.push_frame(sound)
        elif told["type"] == "interrupt":
            self._context = None
            await self.broadcast_interruption()
        elif self._context is not None:
            await self.push_frame(TTSStoppedFrame(context_id=self._context))
            self._context = None


def cascade(places: Places, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
    context = LLMContextAggregatorPair(LLMContext())
    return [
        line.input(),
        Stt(places),
        context.user(),
        Brain(places),
        Tts(places),
        line.output(),
        context.assistant(),
    ]


def alone(places: Places, _: Brief, line: LineTransport) -> Sequence[FrameProcessor]:
    return [line.input(), Alone(places, line.talk.rate), line.output()]


def told(stages: dict[Stage, float]) -> None:
    with open(os.environ["VOICE_TRACE"], "a") as kept:
        print(json.dumps(stages), file=kept)


async def main(cast: Callable[..., Sequence[FrameProcessor]]) -> None:
    places: Places = json.loads(os.environ["VOICE_BENCH"])
    took = told if "VOICE_TRACE" in os.environ else None
    bound: Cast = partial(cast, places)
    async with Line(places["call"], places["token"]) as line:
        await Attendant(BRIEF, conversing(bound), took=took).attend(line)


if __name__ == "__main__":
    logging.basicConfig(level=os.environ.get("VOICE_LOG", "WARNING"))
    gc.collect()
    gc.freeze()
    asyncio.run(main(alone if "--alone" in sys.argv else cascade))
