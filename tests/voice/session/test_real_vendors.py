import unittest
from array import array

from pipecat.frames.frames import (
    AggregatedTextFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.worker import PipelineParams
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.tests.utils import SleepFrame, WaitUntilFrame, run_test
from vendorwire import HEARD, SOUND_S, ElevenLabs, Opened, Qwen

from puppetroid_voice.brief import Cascade, Credential, Custom, Preset, Stt, Tts
from puppetroid_voice.vendors import known

KEY = "the-key-of-a-vendor"
HEARS = "scribe_v3_live"
SPEAKS = "eleven_flash_v2_5"
QWEN = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
SENTENCES = ["Yes, the café is open.", "How many are you?"]
AGAIN = "Please say that again."


def elevenlabs() -> Cascade:
    key = Credential(KEY)
    voice = Custom("elevenlabs", "a-voice")
    return Cascade(
        "ko", Stt("elevenlabs", HEARS, key), Tts("elevenlabs", SPEAKS, key, voice)
    )


def qwen(language: str | None = "ko") -> Cascade:
    key = Credential(KEY)
    return Cascade(
        language,
        Stt("elevenlabs", HEARS, key),
        Tts("qwen", QWEN, key, Preset("qwen", "Sohee")),
    )


def says(text: str) -> list[Frame]:
    return [LLMFullResponseStartFrame(), LLMTextFrame(text), LLMFullResponseEndFrame()]


async def runs(service: FrameProcessor, frames: list[Frame], rate: int) -> list[Frame]:
    params = PipelineParams(
        audio_in_sample_rate=rate,
        audio_out_sample_rate=rate,
        enable_metrics=False,
        enable_usage_metrics=False,
    )
    down, _ = await run_test(service, frames_to_send=frames, pipeline_params=params)
    return list(down)


def names(frames: list[Frame], kind: type[TTSStartedFrame | TTSStoppedFrame]) -> list:
    return [frame.context_id for frame in frames if isinstance(frame, kind)]


class Hears(unittest.IsolatedAsyncioTestCase):
    async def test_elevenlabs_gets_the_sound_of_the_phone_and_writes_it_down(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                said = array("h", range(1, rate // 5 + 1)).tobytes()
                step = rate // 25
                async with ElevenLabs().open() as wire:
                    down = await runs(
                        known().stt["elevenlabs"](elevenlabs()),
                        [
                            VADUserStartedSpeakingFrame(),
                            *(
                                InputAudioRawFrame(said[at : at + step], rate, 1)
                                for at in range(0, len(said), step)
                            ),
                            VADUserStoppedSpeakingFrame(),
                            WaitUntilFrame(lambda wire=wire: wire.finals),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                self.assertEqual(wire.opened, [Opened(KEY, HEARS, "kor", rate)])
                self.assertNotIn(KEY, "".join(wire.paths))
                self.assertEqual(wire.heard, said)
                told = [one.text for one in down if type(one) is TranscriptionFrame]
                self.assertEqual(told, [HEARD])


class Speaks(unittest.IsolatedAsyncioTestCase):
    def reads_each_sentence_on_its_own(self, down: list[Frame], rate: int) -> None:
        begun = names(down, TTSStartedFrame)
        self.assertEqual(len(set(begun)), 2)
        self.assertEqual(names(down, TTSStoppedFrame), begun)
        told = [
            (one.context_id, one.text)
            for one in down
            if isinstance(one, AggregatedTextFrame)
            and not isinstance(one, TTSTextFrame)
        ]
        self.assertEqual(told, list(zip(begun, SENTENCES, strict=True)))
        for context in begun:
            made = [
                one
                for one in down
                if isinstance(one, TTSAudioRawFrame) and one.context_id == context
            ]
            self.assertEqual({one.sample_rate for one in made}, {rate})
            samples = sum(len(one.audio) // 2 for one in made)
            self.assertAlmostEqual(samples, rate * SOUND_S, delta=rate / 1000)

    async def test_elevenlabs_reads_one_sentence_after_the_other(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                async with ElevenLabs().open() as wire:
                    down = await runs(
                        known().tts["elevenlabs"](elevenlabs()),
                        [
                            *says(" ".join(SENTENCES)),
                            WaitUntilFrame(lambda wire=wire: len(wire.read) == 2),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                opened = Opened(KEY, SPEAKS, "ko", rate, "a-voice")
                self.assertEqual(wire.opened, [opened, opened])
                self.assertNotIn(KEY, "".join(wire.paths))
                self.assertEqual(wire.read, SENTENCES)
                self.assertEqual(wire.most, 1)
                self.reads_each_sentence_on_its_own(down, rate)

    async def test_qwen_gets_one_request_for_each_sentence(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                async with Qwen().open() as server:
                    down = await runs(
                        known(server.url).tts["qwen"](qwen()),
                        [
                            *says(" ".join(SENTENCES)),
                            WaitUntilFrame(lambda server=server: len(server.read) == 2),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                asked = [
                    {
                        "model": QWEN,
                        "input": sentence,
                        "voice": "Sohee",
                        "language": "Korean",
                        "response_format": "pcm",
                        "stream_format": "audio",
                    }
                    for sentence in SENTENCES
                ]
                self.assertEqual(server.asked, asked)
                self.assertEqual(server.keys, [f"Bearer {KEY}"] * 2)
                self.reads_each_sentence_on_its_own(down, rate)

    async def test_qwen_gets_the_language_by_the_name_that_it_knows(self):
        for tag, name in (
            ("en", "English"),
            ("zh-CN", "Chinese"),
            ("nl", "Auto"),
            (None, "Auto"),
        ):
            with self.subTest(tag=tag):
                async with Qwen().open() as server:
                    await runs(
                        known(server.url).tts["qwen"](qwen(tag)),
                        [
                            *says(AGAIN),
                            WaitUntilFrame(lambda server=server: server.read),
                        ],
                        16000,
                    )
                self.assertEqual([one["language"] for one in server.asked], [name])

    async def test_a_sentence_that_is_cut_leaves_elevenlabs_free_for_the_next(self):
        async with ElevenLabs(holds=True).open() as wire:
            await runs(
                known().tts["elevenlabs"](elevenlabs()),
                [
                    *says(" ".join(SENTENCES)),
                    WaitUntilFrame(lambda: wire.asked),
                    SleepFrame(0.1),
                    InterruptionFrame(),
                    WaitUntilFrame(lambda: wire.cancelled),
                    *says(AGAIN),
                    WaitUntilFrame(lambda: wire.read),
                ],
                16000,
            )
        self.assertEqual(wire.asked, [SENTENCES[0], AGAIN])
        self.assertEqual(wire.cancelled, 1)

    async def test_a_sentence_that_is_cut_closes_its_request_to_qwen(self):
        async with Qwen(holds=True).open() as server:
            await runs(
                known(server.url).tts["qwen"](qwen()),
                [
                    *says(" ".join(SENTENCES)),
                    WaitUntilFrame(lambda: server.asked),
                    SleepFrame(0.1),
                    InterruptionFrame(),
                    WaitUntilFrame(lambda: server.cancelled),
                    *says(AGAIN),
                    WaitUntilFrame(lambda: server.read),
                ],
                16000,
            )
        self.assertEqual([one["input"] for one in server.asked], [SENTENCES[0], AGAIN])
        self.assertEqual(server.read, [AGAIN])

    async def test_a_connection_that_breaks_ends_its_sentence_once(self):
        async with ElevenLabs(breaks=True).open() as wire:
            down = await runs(
                known().tts["elevenlabs"](elevenlabs()),
                [
                    *says(" ".join(SENTENCES)),
                    WaitUntilFrame(lambda: wire.read, timeout=15),
                    SleepFrame(0.2),
                ],
                16000,
            )
        self.assertEqual(wire.read, SENTENCES[1:])
        begun = names(down, TTSStartedFrame)
        self.assertEqual(len(begun), 2)
        self.assertEqual(names(down, TTSStoppedFrame), begun)

    async def test_a_voice_that_qwen_does_not_have_leaves_it_unusable(self):
        async with Qwen(status=400).open() as server:
            voice = known(server.url).tts["qwen"](qwen())
            down = await runs(
                voice,
                [*says(AGAIN), WaitUntilFrame(lambda: not voice.is_usable)],
                16000,
            )
        begun = names(down, TTSStartedFrame)
        self.assertEqual(len(begun), 1)
        self.assertEqual(names(down, TTSStoppedFrame), begun)


if __name__ == "__main__":
    unittest.main()
