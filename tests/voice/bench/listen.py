import argparse
import asyncio
import os
import sys
import time
import wave
from array import array
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    InputAudioRawFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.workers.runner import WorkerRunner

from puppetroid_voice.brief import Cascade, Credential, Custom, Stt, Tts
from puppetroid_voice.vendors import known

LANGUAGE = "ko"
KEYS = {"openai": "OPENAI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
HEARS = {"openai": "Qwen/Qwen3-ASR-1.7B", "elevenlabs": "scribe_v3_live"}
SPEAKS = {
    "openai": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "elevenlabs": "eleven_flash_v2_5",
}
VOICES = {"openai": "Sohee", "elevenlabs": "OZ0L6eISlOejga3XjDFt"}
PRICED = "2026-12-31"
SPEAKS_PER_LETTER = 0.04 / 1000
HEARS_PER_S = 0.22 / 3600
LETTERS_A_SECOND = 5
PIECE_S = 0.02
QUIET_S = 0.2
TAIL_S = 3.0
LOUD = 300
STARTS_S = 15
READS_S = 30


class Failed(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Recording:
    speaker: str
    number: int
    pcm: bytes
    first_ms: float


@dataclass(frozen=True, slots=True)
class Written:
    text: str
    final_ms: float | None


class Tap(FrameProcessor):
    def __init__(self, came: asyncio.Queue[tuple[float, Frame]]) -> None:
        super().__init__()
        self._came = came

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSAudioRawFrame | TTSStoppedFrame | TranscriptionFrame):
            self._came.put_nowait((time.monotonic(), frame))
        await self.push_frame(frame, direction)


@asynccontextmanager
async def running(
    name: str, service: FrameProcessor, rate: int
) -> AsyncGenerator[tuple[PipelineWorker, asyncio.Queue[tuple[float, Frame]]]]:
    came: asyncio.Queue[tuple[float, Frame]] = asyncio.Queue()
    started = asyncio.Event()
    worker = PipelineWorker(
        Pipeline([service, Tap(came)]),
        params=PipelineParams(
            audio_in_sample_rate=rate,
            audio_out_sample_rate=rate,
            enable_metrics=False,
            enable_usage_metrics=False,
        ),
        enable_rtvi=False,
        enable_turn_tracking=False,
        idle_timeout_secs=None,
    )

    @worker.event_handler("on_pipeline_started")
    async def on_started(_: PipelineWorker, frame: Frame) -> None:
        started.set()

    @worker.event_handler("on_pipeline_error")
    async def on_error(_: PipelineWorker, frame: ErrorFrame) -> None:
        print(f"{name}: {frame.error}", file=sys.stderr)
        if not service.is_usable:
            came.put_nowait((time.monotonic(), frame))

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    task = asyncio.create_task(runner.run())
    try:
        async with asyncio.timeout(STARTS_S):
            await started.wait()
        yield worker, came
    finally:
        task.cancel()
        await asyncio.wait({task})


def cascade(vendor: str, voice: str) -> Cascade:
    key = Credential(os.environ.get(KEYS[vendor], ""))
    return Cascade(
        LANGUAGE,
        Stt(vendor, HEARS[vendor], key),
        Tts(vendor, SPEAKS[vendor], key, Custom(vendor, voice)),
    )


async def speaks(
    speaker: str, service: TTSService, sentences: Sequence[str], rate: int, folder: Path
) -> list[Recording]:
    (folder / speaker).mkdir(parents=True, exist_ok=True)
    made = []
    async with running(speaker, service, rate) as (worker, came):
        for number, text in enumerate(sentences, 1):
            asked = time.monotonic()
            await worker.queue_frame(TTSSpeakFrame(text))
            pcm, first = b"", None
            async with asyncio.timeout(READS_S):
                while True:
                    at, frame = await came.get()
                    if isinstance(frame, ErrorFrame):
                        raise Failed
                    if isinstance(frame, TTSStoppedFrame):
                        break
                    if isinstance(frame, TTSAudioRawFrame):
                        first = first or at
                        pcm += frame.audio
            if first is None:
                raise Failed
            with wave.open(str(folder / speaker / f"{number}.wav"), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(rate)
                file.writeframes(pcm)
            made.append(Recording(speaker, number, pcm, (first - asked) * 1000))
    return made


def last_loud_s(pcm: bytes, rate: int) -> float:
    samples = array("h", pcm)
    loud = (at for at in reversed(range(len(samples))) if abs(samples[at]) > LOUD)
    return next(loud, 0) / rate


async def hears(
    listener: str, service: STTService, made: Sequence[Recording], rate: int
) -> list[Written]:
    written = []
    async with running(listener, service, rate) as (worker, came):
        for recording in made:
            said_s = last_loud_s(recording.pcm, rate)
            end = 2 * round((said_s + TAIL_S) * rate)
            pcm = recording.pcm.ljust(end, b"\0")[:end]
            step = 2 * round(PIECE_S * rate)
            await worker.queue_frame(VADUserStartedSpeakingFrame())
            begun, speaking = time.monotonic(), True
            for at in range(0, len(pcm), step):
                sent_s = (at + step) / 2 / rate
                await asyncio.sleep(begun + sent_s - time.monotonic())
                await worker.queue_frame(
                    InputAudioRawFrame(pcm[at : at + step], rate, 1)
                )
                if speaking and sent_s >= said_s + QUIET_S:
                    speaking = False
                    await worker.queue_frame(VADUserStoppedSpeakingFrame(QUIET_S))
            texts, final_ms = [], None
            while not came.empty():
                at_s, frame = came.get_nowait()
                if isinstance(frame, ErrorFrame):
                    raise Failed
                if isinstance(frame, TranscriptionFrame):
                    texts.append(frame.text.strip())
                    final_ms = (at_s - begun - said_s) * 1000
            written.append(Written(" ".join(texts), final_ms))
    return written


async def compare(asked: argparse.Namespace) -> int:
    lines = asked.sentences.read_text().splitlines()
    sentences = [line.strip() for line in lines if line.strip()]
    vendors = known(asked.openai_stt, asked.openai_tts)
    paid = bool(os.environ.get(KEYS["elevenlabs"]))
    takes_part = {"openai": asked.openai_tts is not None, "elevenlabs": paid}
    voices = [
        (vendor, voice)
        for vendor in SPEAKS
        if takes_part[vendor]
        for voice in [voice for of, voice in asked.voice if of == vendor]
        or [VOICES[vendor]]
    ]
    if paid:
        letters = sum(map(len, sentences))
        spoken = letters * sum(vendor == "elevenlabs" for vendor, _ in voices)
        heard_s = letters / LETTERS_A_SECOND + TAIL_S * len(sentences)
        dollars = spoken * SPEAKS_PER_LETTER + len(voices) * heard_s * HEARS_PER_S
        print(
            f"ElevenLabs takes about ${dollars:.3f} at its prices of {PRICED}",
            flush=True,
        )
    made: list[Recording] = []
    for vendor, voice in voices:
        speaker = f"{vendor}-{voice}"
        service = vendors.tts[vendor](cascade(vendor, voice))
        try:
            made += await speaks(speaker, service, sentences, asked.rate, asked.folder)
        except (Failed, TimeoutError):
            print(f"{speaker} did not speak", file=sys.stderr)
    if not made:
        print("Nobody spoke. Give --openai-tts or ELEVENLABS_API_KEY", file=sys.stderr)
        return 1
    written: dict[str, list[Written]] = {}
    for vendor in HEARS:
        if vendor not in vendors.stt or (vendor == "elevenlabs" and not paid):
            continue
        ear = vendors.stt[vendor](cascade(vendor, VOICES[vendor]))
        try:
            written[vendor] = await hears(vendor, ear, made, asked.rate)
        except (Failed, TimeoutError):
            print(f"{vendor} did not hear", file=sys.stderr)
    for number, text in enumerate(sentences, 1):
        print(f"\n{number}. {text}")
        for at, recording in enumerate(made):
            if recording.number != number:
                continue
            print(f"  {recording.speaker}: first sound {recording.first_ms:.0f} ms")
            for vendor, texts in written.items():
                if (final_ms := texts[at].final_ms) is not None:
                    print(f"    {vendor} in {final_ms:.0f} ms: {texts[at].text}")
    print("\nMedians")
    for speaker in dict.fromkeys(one.speaker for one in made):
        firsts = [one.first_ms for one in made if one.speaker == speaker]
        print(f"  {speaker}: first sound {median(firsts):.0f} ms")
    for vendor, texts in written.items():
        if finals := [one.final_ms for one in texts if one.final_ms is not None]:
            print(f"  {vendor}: final text {median(finals):.0f} ms")
    print(f"\nThe recordings are in {asked.folder}")
    return 0


def a_voice(text: str) -> tuple[str, str]:
    vendor, _, voice = text.partition("=")
    if vendor not in SPEAKS or not voice:
        raise argparse.ArgumentTypeError(f"needs {'|'.join(SPEAKS)}=VOICE")
    return vendor, voice


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="voice-listen",
        description="Record the voices of a server with the API of OpenAI and of"
        " ElevenLabs, and let both write the recordings down. ElevenLabs takes part when"
        " ELEVENLABS_API_KEY is set. A key of the servers goes into OPENAI_API_KEY.",
    )
    root.add_argument("sentences", type=Path, help="a file with one sentence a line")
    root.add_argument("folder", type=Path, help="where the recordings go")
    root.add_argument("--rate", type=int, choices=(8000, 16000), default=16000)
    root.add_argument(
        "--openai-stt",
        metavar="URL",
        help="the address of a server that runs Qwen3-ASR behind the API of OpenAI",
    )
    root.add_argument(
        "--openai-tts",
        metavar="URL",
        help="the address of a server that runs Qwen3-TTS behind the API of OpenAI",
    )
    root.add_argument(
        "--voice",
        type=a_voice,
        action="append",
        default=[],
        metavar="VENDOR=VOICE",
        help="a voice to hear instead of the vendor's default here; may be given again",
    )
    return root


if __name__ == "__main__":
    sys.exit(asyncio.run(compare(parser().parse_args())))
