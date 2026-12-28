import asyncio
import logging
import math
import os
import sys
from array import array

from puppetroid.call_client.line import Audio, Call, Line, NotHeld

URL = os.environ["CALLS_URL"]
TOKEN = os.environ["CALLS_TOKEN"]
SECONDS = 10
LOUD = 8000


def tone(rate: int) -> bytes:
    wave = (math.sin(2 * math.pi * 440 * n / rate) for n in range(rate * SECONDS))
    return array("h", (round(6000 * sample) for sample in wave)).tobytes()


async def speak(call: Call, audio: Audio) -> None:
    await audio.send(tone(audio.rate))
    left = await audio.mark()
    if await left:
        await asyncio.sleep(0.5)
        await call.end()


async def talk(call: Call) -> None:
    print("holds", call.id, flush=True)
    async with asyncio.TaskGroup() as tasks:
        async for audio in call.audio:
            print("hears", audio.rate, "resumed" if audio.resumed else "", flush=True)
            speaking = tasks.create_task(speak(call, audio))
            async for samples in audio:
                if not speaking.done() and max(map(abs, array("h", samples))) > LOUD:
                    await audio.clear()
    print("over", call.over, flush=True)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    async with Line(URL, TOKEN) as line:
        if numbers := sys.argv[1:]:
            async with line.dial(numbers[0]) as call:
                await talk(call)
            return
        async for ring in line.rings():
            try:
                async with ring.answer() as call:
                    await talk(call)
            except NotHeld as failed:
                print("not held", failed.over, flush=True)


asyncio.run(main())
