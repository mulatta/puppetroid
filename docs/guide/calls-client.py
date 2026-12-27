import asyncio
import json
import math
import os
from array import array
from typing import Any
from uuid import uuid4

from aiohttp import ClientSession, WSMsgType

URL = os.environ["CALLS_URL"]
TOKEN = os.environ["CALLS_TOKEN"]
SECONDS = 10
LOUD = 8000
PAUSE_S = 2
SHOWN = ("id", "number", "caller", "state", "held_by", "why")


def tone(rate: int) -> bytes:
    wave = (math.sin(2 * math.pi * 440 * n / rate) for n in range(rate * SECONDS))
    return array("h", (round(6000 * sample) for sample in wave)).tobytes()


async def talk(session: ClientSession, call: dict[str, Any]) -> None:
    url = f"{URL}/v1/calls/{call['id']}/audio?run={call['run']}&hold={call['hold']}"
    async with session.ws_connect(url) as ws:
        speaking = False
        async for message in ws:
            if message.type is WSMsgType.BINARY:
                if speaking and max(map(abs, array("h", message.data))) > LOUD:
                    speaking = False
                    await ws.send_json({"type": "clear"})
                continue
            told = json.loads(message.data)
            if told["type"] == "held":
                continue
            print(told, flush=True)
            if told["type"] == "start":
                speaking = True
                await ws.send_bytes(tone(told["rate"]))
                await ws.send_json({"type": "mark", "name": "tone"})
            elif told["type"] == "mark":
                await asyncio.sleep(0.5)
                await ws.send_json({"type": "end"})


async def answer(session: ClientSession, call: dict[str, Any]) -> None:
    url = f"{URL}/v1/calls/{call['id']}/answer"
    asked = {"run": call["run"], "client_key": str(uuid4())}
    async with session.post(url, json=asked) as answered:
        held = await answered.json()
    if answered.ok:
        await talk(session, held)
    else:
        await asyncio.sleep(PAUSE_S)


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
            told = json.loads(line.removeprefix(b"data: "))
            for call in told.get("calls", [told]):
                print({name: call[name] for name in SHOWN}, flush=True)
                if call["state"] == "ringing" and call["held_by"] is None:
                    await answer(session, call)


asyncio.run(main())
