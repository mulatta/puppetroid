import json
import os
import sys
from collections import deque
from collections.abc import AsyncGenerator
from pathlib import Path

from cascade import Places, Stt, Vendor, told
from pipecat.frames.frames import Frame, TTSAudioRawFrame, TTSStoppedFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessorSetup
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

from puppetroid_voice.brain import Vendors
from puppetroid_voice.cli import main
from puppetroid_voice.transport import HeardFrame


class Reader(TTSService):
    def __init__(self, places: Places) -> None:
        super().__init__(
            push_start_frame=True,
            reuse_context_id_within_turn=False,
            settings=TTSSettings(model=None, voice=None, language=None),
        )
        self._vendor = Vendor(self, places["tts"], self._told)
        self._notes = Vendor(self, places["notes"], self._told)
        self._saying: deque[str] = deque()
        self._made: dict[str, int] = {}
        self._stopping = 0

    async def setup(self, setup: FrameProcessorSetup) -> None:
        await super().setup(setup)
        await self._vendor.open(self.sample_rate)
        await self._notes.open()

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._vendor.close()
        await self._notes.close()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        if isinstance(frame, HeardFrame) and frame.spoken:
            heard = {one.context_id: one.heard for one in frame.spoken}
            samples = 0
            for context, made in self._made.items():
                if not heard:
                    break
                samples += heard.pop(context, made)
            await self._notes.send({"type": "heard", "samples": samples})
            self._made.clear()
        await super().process_frame(frame, direction)

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None]:
        self._saying.append(context_id)
        self._made[context_id] = 0
        await self._vendor.send({"type": "say", "text": text})
        yield None

    async def on_audio_context_interrupted(self, context_id: str) -> None:
        if self._saying:
            self._saying.clear()
            self._stopping += 1
            await self._vendor.send({"type": "stop"})

    async def _told(self, told: bytes | dict[str, str]) -> None:
        if isinstance(told, dict) and told["type"] == "stopped":
            self._stopping -= 1
        elif self._stopping:
            return
        elif isinstance(told, bytes):
            name = self._saying[0]
            if name in self._made:
                self._made[name] += len(told) // 2
            sound = TTSAudioRawFrame(told, self.sample_rate, 1, context_id=name)
            await self.append_to_audio_context(name, sound)
        else:
            name = self._saying.popleft()
            stopped = TTSStoppedFrame(context_id=name)
            await self.append_to_audio_context(name, stopped)
            await self.remove_audio_context(name)


if __name__ == "__main__":
    places: Places = json.loads(os.environ["VOICE_BENCH"])
    folder = Path(os.environ["VOICE_FOLDER"])
    token = folder / "token"
    token.write_text(places["token"])
    vendors = Vendors(
        {"writer": lambda _: Stt(places)}, {"reader": lambda _: Reader(places)}
    )
    asked = ["--calls", places["call"], "--token-file", str(token)]
    asked += ["--socket", str(folder / "agent.sock"), "--state-dir", str(folder)]
    sys.exit(main(asked, vendors, told if "VOICE_TRACE" in os.environ else None))
