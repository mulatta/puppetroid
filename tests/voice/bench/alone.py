import asyncio
import json
import os
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType
from call import Voice, answer
from speaker import Faults, Speaker, asked, mic


async def main(faults: Faults) -> None:
    places: dict[str, Any] = json.loads(os.environ["VOICE_BENCH"])

    async def talk(voice: Voice) -> None:
        async with (
            ClientSession() as session,
            session.ws_connect(f"{places['alone']}?rate={voice.rate}") as bench,
            session.ws_connect(places["notes"]) as notes,
        ):
            await carry(voice, bench, notes, faults)

    await answer(places, talk)


async def carry(
    voice: Voice,
    bench: ClientWebSocketResponse,
    notes: ClientWebSocketResponse,
    faults: Faults,
) -> None:
    speaker = Speaker(voice, faults)

    async def play() -> None:
        async for message in bench:
            if message.type is WSMsgType.BINARY:
                speaker.queue(message.data)
                continue
            match json.loads(message.data):
                case {"type": "interrupt"}:
                    if speaker.busy and not faults.deaf:
                        heard = await speaker.stop()
                        await notes.send_json({"type": "heard", "samples": heard})
                    speaker.begin()

    tasks = [asyncio.create_task(work) for work in (speaker.run(), play())]
    async for pcm in mic(voice, faults):
        await bench.send_bytes(pcm)
    for task in tasks:
        task.cancel()


if __name__ == "__main__":
    asyncio.run(main(asked()))
