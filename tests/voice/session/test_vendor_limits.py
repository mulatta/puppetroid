import asyncio
import unittest
from unittest import mock

from aiohttp import web
from pipecat.tests.utils import WaitUntilFrame
from test_real_vendors import AGAIN, elevenlabs, openai, runs, speech, told
from vendorwire import OpenAi

from puppetroid_voice import vendors
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief, Cascade, End
from puppetroid_voice.vendors import known

LIMIT_S = 0.2
LATE_S = 2.0


class Explains(OpenAi):
    async def _hears(self, request: web.Request) -> web.Response:
        await request.post()
        told = {"error": {"message": "the model is not loaded"}}
        return web.json_response(told, status=self.status)


async def fault(hears: str | None, speaks: str | None) -> str | None:
    both = openai()
    other = elevenlabs()
    model = Cascade(
        "ko",
        both.stt if hears else other.stt,
        both.tts if speaks else other.tts,
    )
    return await known(hears, speaks).fault(Brief(model, None, AGAIN, None, End()))


class Limits(unittest.IsolatedAsyncioTestCase):
    async def test_a_server_that_never_ends_its_speech_fails_at_the_limit(self):
        async with OpenAi(holds=True).open() as stuck:
            with mock.patch.object(vendors, "OPENAI_SPEAKS_S", LIMIT_S):
                found = await asyncio.wait_for(fault(None, stuck.url), LATE_S)
        self.assertEqual(found, "tts")
        self.assertEqual(stuck.cancelled, 1)

    async def test_a_server_that_never_writes_down_fails_at_the_limit(self):
        async with OpenAi(holds=True).open() as stuck:
            with mock.patch.object(vendors, "OPENAI_WRITES_S", LIMIT_S):
                found = await asyncio.wait_for(fault(stuck.url, None), LATE_S)
        self.assertEqual(found, "stt")
        self.assertEqual(len(stuck.heard), 1)


class Refusals(unittest.IsolatedAsyncioTestCase):
    async def test_a_refusal_that_explains_itself_is_told_as_a_refusal(self):
        for status in (401, 404, 500, 503):
            with self.subTest(status=status):
                async with Explains(status=status).open() as server:
                    with self.assertLogs("puppetroid_voice.brain", "WARNING") as logs:
                        self.assertEqual(await fault(server.url, None), "stt")
                        self.assertTrue(aside.settle(5))
                [line] = logs.output
                self.assertIn("stt, ClientResponseError", line)

    async def test_a_refusal_that_explains_itself_leaves_the_ear_unusable(self):
        async with Explains(status=500).open() as server:
            ear = known(openai_stt=server.url).stt["openai"](openai())
            down = await asyncio.wait_for(
                runs(
                    ear,
                    [
                        *speech(b"\1\2" * 800, 8000),
                        WaitUntilFrame(lambda: not ear.is_usable),
                    ],
                    8000,
                ),
                LATE_S,
            )
        self.assertEqual(told(down), [])


if __name__ == "__main__":
    unittest.main()
