import asyncio
import base64
import json
import subprocess
import wave
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path

import numpy as np
import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.frames.frames import (
    InputAudioRawFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)
from pipecat.services.cartesia.tts import CartesiaTTSService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.tests.utils import SleepFrame, run_test
from pipecat_resampler import Resampler
from websockets.asyncio.server import Request, Response, ServerConnection, serve

RATE = 16000
KEY = "a key"
FRAME = 640

pytestmark = pytest.mark.asyncio


class Vendor:
    def __init__(self, header: str, value: str) -> None:
        self.header = header
        self.value = value
        self.url = ""
        self.paths: list[str] = []
        self.heard = b""
        self.asked: list[dict] = []

    @asynccontextmanager
    async def open(self) -> AsyncGenerator["Vendor"]:
        async with serve(
            self._answer, "127.0.0.1", 0, process_request=self._admit
        ) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            self.url = f"ws://127.0.0.1:{port}"
            yield self

    def _admit(self, ws: ServerConnection, request: Request) -> Response | None:
        if request.headers.get(self.header) != self.value:
            return ws.respond(HTTPStatus.UNAUTHORIZED, "")
        self.paths.append(request.path)
        return None

    async def _answer(self, ws: ServerConnection) -> None:
        async for message in ws:
            if isinstance(message, bytes):
                self.heard += message
                continue
            asked = json.loads(message)
            self.asked.append(asked)
            if asked.get("transcript"):
                context = {"context_id": asked["context_id"]}
                data = base64.b64encode(sound(FRAME // 2)).decode()
                await ws.send(json.dumps({"type": "chunk", "data": data, **context}))
                await ws.send(json.dumps({"type": "done", **context}))


def sound(count: int) -> bytes:
    return np.arange(1, count + 1, dtype=np.int16).tobytes()


async def test_the_stt_gets_the_sound_of_the_caller_unchanged() -> None:
    said = sound(RATE // 5)
    frames = [
        InputAudioRawFrame(said[at : at + FRAME], RATE, 1)
        for at in range(0, len(said), FRAME)
    ]
    async with Vendor("Authorization", f"Token {KEY}").open() as vendor:
        stt = DeepgramSTTService(api_key=KEY, sample_rate=RATE, base_url=vendor.url)
        await run_test(stt, frames_to_send=[*frames, SleepFrame(sleep=0.2)])
    assert vendor.heard == said


async def test_the_tts_is_opened_asked_and_heard() -> None:
    async with Vendor("X-API-Key", KEY).open() as vendor:
        tts = CartesiaTTSService(
            api_key=KEY,
            sample_rate=RATE,
            url=f"{vendor.url}/tts/websocket",
            settings=CartesiaTTSService.Settings(voice="a voice"),
        )
        down, _ = await asyncio.wait_for(
            run_test(
                tts,
                frames_to_send=[TTSSpeakFrame("Gladly."), SleepFrame(sleep=0.3)],
            ),
            timeout=10,
        )
    assert vendor.paths[0].startswith("/tts/websocket")
    asked = next(asked for asked in vendor.asked if asked.get("transcript"))
    assert asked["transcript"].strip() == "Gladly."
    assert asked["voice"]["id"] == "a voice"
    assert asked["output_format"]["sample_rate"] == RATE
    played = b"".join(
        frame.audio for frame in down if isinstance(frame, TTSAudioRawFrame)
    )
    assert played.startswith(sound(FRAME // 2))


def line(text: str, folder: Path) -> bytes:
    file = folder / "line.wav"
    subprocess.run(["espeak-ng", "-v", "en-us", "-w", file, text], check=True)
    with wave.open(str(file)) as said:
        samples = np.frombuffer(said.readframes(said.getnframes()), np.int16)
        rate = said.getframerate()
    loud = np.flatnonzero(np.abs(samples) > 300)
    said = Resampler(rate, RATE).resample(samples[loud[0] : loud[-1] + 1])
    return np.frombuffer(said, np.int16).tobytes()


@pytest.mark.parametrize(
    ("text", "state"),
    [
        ("Yes.", EndOfTurnState.COMPLETE),
        ("My number is, um", EndOfTurnState.INCOMPLETE),
    ],
)
async def test_smart_turn_tells_a_finished_line_from_an_unfinished_one(
    text: str, state: EndOfTurnState, tmp_path: Path
) -> None:
    from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import (
        LocalSmartTurnAnalyzerV3,
    )

    turn = LocalSmartTurnAnalyzerV3()
    turn.set_sample_rate(RATE)
    turn.append_audio(line(text, tmp_path), is_speech=True)
    turn.append_audio(bytes(2 * RATE // 5), is_speech=False)
    try:
        assert (await turn.analyze_end_of_turn())[0] is state
    finally:
        await turn.cleanup()
