import unittest
from array import array
from unittest import mock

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
from vendorwire import (
    HEARD,
    OPENAI_RATE,
    SOUND_S,
    ElevenLabs,
    OpenAi,
    Opened,
    sound,
)

from puppetroid_voice import vendors
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import (
    Brief,
    Cascade,
    Credential,
    Custom,
    End,
    Preset,
    Stt,
    Tts,
)
from puppetroid_voice.vendors import known

KEY = "the-key-of-a-vendor"
HEARS = "scribe_v3_live"
SPEAKS = "eleven_flash_v2_5"
QWEN_HEARS = "Qwen/Qwen3-ASR-1.7B"
QWEN_SPEAKS = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
SENTENCES = ["Yes, the café is open.", "How many are you?"]
AGAIN = "Please say that again."


def elevenlabs() -> Cascade:
    key = Credential(KEY)
    voice = Custom("elevenlabs", "a-voice")
    return Cascade(
        "ko", Stt("elevenlabs", HEARS, key), Tts("elevenlabs", SPEAKS, key, voice)
    )


def openai(language: str | None = "ko", speaks: str = QWEN_SPEAKS) -> Cascade:
    key = Credential(KEY)
    return Cascade(
        language,
        Stt("openai", QWEN_HEARS, key),
        Tts("openai", speaks, key, Preset("openai", "Sohee")),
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


def speech(said: bytes, rate: int) -> list[Frame]:
    step = rate // 25
    return [
        VADUserStartedSpeakingFrame(),
        *(
            InputAudioRawFrame(said[at : at + step], rate, 1)
            for at in range(0, len(said), step)
        ),
        VADUserStoppedSpeakingFrame(),
    ]


def told(frames: list[Frame]) -> list[str]:
    return [one.text for one in frames if type(one) is TranscriptionFrame]


class Hears(unittest.IsolatedAsyncioTestCase):
    async def test_elevenlabs_gets_the_sound_of_the_phone_and_writes_it_down(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                said = array("h", range(1, rate // 5 + 1)).tobytes()
                async with ElevenLabs().open() as wire:
                    down = await runs(
                        known().stt["elevenlabs"](elevenlabs()),
                        [
                            *speech(said, rate),
                            WaitUntilFrame(lambda wire=wire: wire.finals),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                self.assertEqual(wire.opened, [Opened(KEY, HEARS, "kor", rate)])
                self.assertNotIn(KEY, "".join(wire.paths))
                self.assertEqual(wire.heard, said)
                self.assertEqual(told(down), [HEARD])

    async def test_openai_gets_one_request_for_each_stretch_of_speech(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                said = array("h", range(1, rate // 5 + 1)).tobytes()
                async with OpenAi().open() as server:
                    down = await runs(
                        known(openai_stt=server.url).stt["openai"](openai()),
                        [
                            *speech(said, rate),
                            *speech(said, rate),
                            WaitUntilFrame(
                                lambda server=server: len(server.heard) == 2
                            ),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                asked = {"model": QWEN_HEARS, "language": "ko"}
                self.assertEqual(server.asked, [asked, asked])
                self.assertEqual(server.keys, [f"Bearer {KEY}"] * 2)
                for at, sound in server.heard:
                    self.assertEqual(at, rate)
                    self.assertEqual(sound.rstrip(b"\0"), said.rstrip(b"\0"))
                self.assertEqual(told(down), [HEARD, HEARD])

    async def test_openai_gets_the_language_of_the_brief_to_hear_in(self):
        for tag, asked in (("ko-KR", "ko"), ("nb", "nb"), (None, None)):
            with self.subTest(tag=tag):
                async with OpenAi().open() as server:
                    await runs(
                        known(openai_stt=server.url).stt["openai"](openai(tag)),
                        [
                            *speech(b"\1\2" * 800, 8000),
                            WaitUntilFrame(lambda server=server: server.heard),
                        ],
                        8000,
                    )
                self.assertEqual([one.get("language") for one in server.asked], [asked])

    async def test_words_that_openai_does_not_write_down_leave_it_unusable(self):
        async with OpenAi(status=500).open() as server:
            ear = known(openai_stt=server.url).stt["openai"](openai())
            down = await runs(
                ear,
                [
                    *speech(b"\1\2" * 800, 8000),
                    WaitUntilFrame(lambda: not ear.is_usable),
                ],
                8000,
            )
        self.assertEqual(told(down), [])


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
            self.assertAlmostEqual(samples, rate * SOUND_S, delta=rate / 100)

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

    async def test_openai_gets_one_request_for_each_sentence(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                async with OpenAi().open() as server:
                    down = await runs(
                        known(openai_tts=server.url).tts["openai"](openai()),
                        [
                            *says(" ".join(SENTENCES)),
                            WaitUntilFrame(lambda server=server: len(server.read) == 2),
                            SleepFrame(0.2),
                        ],
                        rate,
                    )
                asked = [
                    {
                        "model": QWEN_SPEAKS,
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

    async def test_only_a_model_of_qwen_gets_the_language_to_speak(self):
        for model, tag, name in (
            (QWEN_SPEAKS, "en", "English"),
            (QWEN_SPEAKS, "zh-CN", "Chinese"),
            (QWEN_SPEAKS, "nl", None),
            (QWEN_SPEAKS, None, None),
            ("a-model", "en", None),
        ):
            with self.subTest(model=model, tag=tag):
                async with OpenAi().open() as server:
                    await runs(
                        known(openai_tts=server.url).tts["openai"](openai(tag, model)),
                        [
                            *says(AGAIN),
                            WaitUntilFrame(lambda server=server: server.read),
                        ],
                        16000,
                    )
                self.assertEqual([one.get("language") for one in server.asked], [name])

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

    async def test_a_sentence_that_is_cut_closes_its_request_to_openai(self):
        async with OpenAi(holds=True).open() as server:
            await runs(
                known(openai_tts=server.url).tts["openai"](openai()),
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

    async def test_a_voice_that_openai_does_not_have_leaves_it_unusable(self):
        async with OpenAi(status=400).open() as server:
            voice = known(openai_tts=server.url).tts["openai"](openai())
            down = await runs(
                voice,
                [*says(AGAIN), WaitUntilFrame(lambda: not voice.is_usable)],
                16000,
            )
        begun = names(down, TTSStartedFrame)
        self.assertEqual(len(begun), 1)
        self.assertEqual(names(down, TTSStoppedFrame), begun)


class Checks(unittest.IsolatedAsyncioTestCase):
    async def fault(self, hears: str | None, speaks: str | None) -> str | None:
        both = openai()
        other = elevenlabs()
        model = Cascade(
            "ko",
            both.stt if hears else other.stt,
            both.tts if speaks else other.tts,
        )
        brief = Brief(model, None, AGAIN, None, End())
        return await known(hears, speaks).fault(brief)

    async def test_the_words_of_the_call_are_spoken_and_heard_by_its_models(self):
        async with OpenAi().open() as server:
            self.assertIsNone(await self.fault(server.url, server.url))
        spoken, heard = server.asked
        self.assertEqual((spoken["model"], spoken["input"]), (QWEN_SPEAKS, AGAIN))
        self.assertEqual((spoken["voice"], spoken["language"]), ("Sohee", "Korean"))
        self.assertEqual(heard, {"model": QWEN_HEARS, "language": "ko"})
        self.assertEqual(server.heard, [(OPENAI_RATE, sound(OPENAI_RATE))])
        self.assertEqual(server.keys, [f"Bearer {KEY}"] * 2)

    async def test_the_words_are_the_first_that_the_brief_has(self):
        for first, announcement, goodbye, spoken in (
            ("First.", "Announced.", "Goodbye.", "First."),
            (None, "Announced.", "Goodbye.", "Announced."),
            (None, None, "Goodbye.", "Goodbye."),
            (None, None, None, "1, 2, 3."),
        ):
            with self.subTest(spoken=spoken):
                async with OpenAi().open() as server:
                    brief = Brief(openai(), announcement, first, goodbye, End())
                    both = known(server.url, server.url)
                    self.assertIsNone(await both.fault(brief))
                self.assertEqual(server.asked[0]["input"], spoken)

    async def test_a_gateway_that_lives_does_not_stand_for_a_model_that_is_dead(self):
        async with OpenAi().open() as well, OpenAi().open() as ill:
            for status in (401, 404, 500, 502, 503):
                ill.status = status
                with self.subTest(status=status):
                    self.assertEqual(await self.fault(well.url, ill.url), "tts")
                    self.assertEqual(await self.fault(ill.url, well.url), "stt")
                    self.assertEqual(await self.fault(ill.url, None), "stt")

    async def test_a_server_that_is_down_or_stuck_or_says_nothing_fails(self):
        async with OpenAi(length_s=0).open() as mute:
            self.assertEqual(await self.fault(None, mute.url), "tts")
        self.assertEqual(await self.fault(None, mute.url), "tts")
        async with OpenAi(says=" ").open() as deaf:
            self.assertEqual(await self.fault(deaf.url, deaf.url), "stt")
        async with OpenAi(holds=True).open() as stuck:
            with mock.patch.object(vendors, "OPENAI_SPEAKS_S", 0.2):
                self.assertEqual(await self.fault(stuck.url, stuck.url), "tts")
        async with OpenAi(holds=True).open() as stuck:
            with mock.patch.object(vendors, "OPENAI_WRITES_S", 0.2):
                self.assertEqual(await self.fault(stuck.url, None), "stt")

    async def test_hearing_alone_is_checked_with_silence(self):
        async with OpenAi(says="").open() as server:
            self.assertIsNone(await self.fault(server.url, None))
        self.assertEqual(server.heard, [(16000, bytes(32000))])

    async def test_a_vendor_without_an_address_of_the_operator_is_not_asked(self):
        self.assertIsNone(await self.fault(None, None))

    async def test_a_failure_is_told_without_the_words_and_the_key(self):
        async with OpenAi(status=502).open() as server:
            with self.assertLogs("puppetroid_voice.brain", "WARNING") as logs:
                await self.fault(server.url, server.url)
                self.assertTrue(aside.settle(5))
        [line] = logs.output
        self.assertIn("tts, ClientResponseError", line)
        for hidden in (AGAIN, KEY):
            self.assertNotIn(hidden, line)


if __name__ == "__main__":
    unittest.main()
