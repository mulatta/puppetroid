import asyncio
import json
import math
import os
from array import array

from aiohttp import ClientSession, WSMsgType

URL = os.environ["CALLS_URL"]
TOKEN = os.environ["CALLS_TOKEN"]
SECONDS = 10
LOUD = 8000
PAUSE_S = 2


def tone(rate: int) -> bytes:
    wave = (math.sin(2 * math.pi * 440 * n / rate) for n in range(rate * SECONDS))
    return array("h", (round(6000 * sample) for sample in wave)).tobytes()


async def talk(session: ClientSession, call: str) -> None:
    async with session.ws_connect(f"{URL}/v1/calls/{call}/audio") as ws:
        speaking = False
        async for message in ws:
            if message.type is WSMsgType.BINARY:
                if speaking and max(map(abs, array("h", message.data))) > LOUD:
                    speaking = False
                    await ws.send_json({"type": "clear"})
                continue
            told = json.loads(message.data)
            print(told, flush=True)
            if told["type"] == "start":
                speaking = True
                await ws.send_bytes(tone(told["rate"]))
                await ws.send_json({"type": "mark", "name": "tone"})
            elif told["type"] == "mark":
                await asyncio.sleep(0.5)
                await ws.send_json({"type": "end"})


async def main() -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with (
        ClientSession(headers=headers) as session,
        session.get(f"{URL}/v1/events", timeout=None) as events,
    ):
        events.raise_for_status()
        async for line in events.content:
            if not line.startswith(b"data: "):
                continue
            call = json.loads(line.removeprefix(b"data: "))
            print(call, flush=True)
            if call["state"] != "ringing" or call["held_by"] is not None:
                continue
            async with session.post(f"{URL}/v1/calls/{call['id']}/answer") as answered:
                pass
            if answered.ok:
                await talk(session, call["id"])
            else:
                await asyncio.sleep(PAUSE_S)


asyncio.run(main())
