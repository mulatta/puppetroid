import contextlib
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import listen
from vendorwire import HEARD, SOUND_S, ElevenLabs, Qwen


class Listens(unittest.IsolatedAsyncioTestCase):
    async def compares(self, keys: dict[str, str], *arguments: str) -> str:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sentences = self.folder / "sentences.txt"
        sentences.write_text("Is the café open?\n\nWe are four.\n")
        asked = listen.parser().parse_args(
            [str(sentences), str(self.folder), *arguments]
        )
        told = io.StringIO()
        with (
            mock.patch.dict("os.environ", keys, clear=True),
            mock.patch.object(listen, "TAIL_S", 0.6),
            contextlib.redirect_stdout(told),
        ):
            self.assertEqual(await listen.compare(asked), 0)
        return told.getvalue()

    async def test_qwen_alone_needs_no_key(self):
        for rate in (8000, 16000):
            with self.subTest(rate=rate):
                async with ElevenLabs().open() as wire, Qwen().open() as server:
                    told = await self.compares(
                        {}, "--qwen", server.url, "--rate", str(rate)
                    )
                self.assertEqual(wire.paths, [])
                self.assertEqual(server.read, ["Is the café open?", "We are four."])
                self.assertEqual({one["voice"] for one in server.asked}, {"Sohee"})
                self.assertEqual(told.count("  qwen-Sohee: first sound"), 3)
                self.assertNotIn("$", told)
                for number in (1, 2):
                    file = self.folder / "qwen-Sohee" / f"{number}.wav"
                    with wave.open(str(file)) as said:
                        shape = said.getnchannels(), said.getsampwidth()
                        self.assertEqual(shape, (1, 2))
                        self.assertEqual(said.getframerate(), rate)
                        self.assertAlmostEqual(
                            said.getnframes(), rate * SOUND_S, delta=rate / 1000
                        )

    async def test_elevenlabs_speaks_too_and_hears_every_recording(self):
        voices = ("--voice", "qwen=Ryan", "--voice", "elevenlabs=a-voice")
        async with ElevenLabs().open() as wire, Qwen().open() as server:
            told = await self.compares(
                {"ELEVENLABS_API_KEY": "a-key"}, "--qwen", server.url, *voices
            )
        self.assertTrue(told.startswith("ElevenLabs takes about $"))
        self.assertEqual(
            sorted(
                str(file.relative_to(self.folder)) for file in self.folder.glob("*/*")
            ),
            [
                "elevenlabs-a-voice/1.wav",
                "elevenlabs-a-voice/2.wav",
                "qwen-Ryan/1.wav",
                "qwen-Ryan/2.wav",
            ],
        )
        self.assertEqual(wire.finals, 4)
        self.assertEqual(told.count(HEARD), 4)


if __name__ == "__main__":
    unittest.main()
