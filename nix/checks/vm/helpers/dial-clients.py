import asyncio
import json
import os
import sys
import time
from array import array
from pathlib import Path

from aiohttp import ClientSession, WSMsgType

URL = os.environ["CALLS_URL"]
NUMBER = os.environ["NUMBER"]
ROUNDS = int(sys.argv[1])
VOICES = (1111, 2222)
END = Path("/run/dialers-end")


def client(name):
    return ClientSession(URL, headers={"Authorization": f"Bearer {os.environ[name]}"})


async def follow(session, seen, listening):
    async with session.get("/v1/events", timeout=None) as events:
        listening.set()
        async for line in events.content:
            if line.startswith(b"data: "):
                call = json.loads(line.removeprefix(b"data: "))
                seen.put_nowait((time.monotonic(), call))


async def until(seen, state):
    while True:
        at, call = await asyncio.wait_for(seen.get(), 60)
        if call["state"] == state:
            return at, call


async def dial(session, number, key):
    body = {"number": number, "client_key": key}
    async with session.post("/v1/dials", json=body) as answered:
        return answered.status, await answered.json()


async def speak(ws, voice, rate):
    chunk = array("h", [voice] * (rate // 10)).tobytes()
    while True:
        await ws.send_bytes(chunk)
        await asyncio.sleep(0.1)


class Turn:
    def __init__(self, ws, voice):
        self.ws = ws
        self.voice = voice
        self.started = asyncio.Event()
        self.following = asyncio.create_task(self.follow())

    async def follow(self):
        speaking = None
        while (message := await self.ws.receive()).type is not WSMsgType.CLOSE:
            if message.type is not WSMsgType.TEXT:
                continue
            told = json.loads(message.data)
            if told["type"] == "start":
                speaking = asyncio.create_task(speak(self.ws, self.voice, told["rate"]))
                self.started.set()
        if speaking is not None:
            speaking.cancel()
            await asyncio.gather(speaking, return_exceptions=True)
        return [message.data, message.extra]


async def placed(session, number, key, seen):
    both = await asyncio.gather(dial(session, number, key), dial(session, number, key))
    answers = [*both, await dial(session, number, key)]
    _, dialing = await until(seen, "dialing")
    return answers, dialing


async def settled(seen):
    began = time.monotonic()
    while True:
        at, call = await asyncio.wait_for(seen.get(), 60)
        if call["state"] in ("active", "ended"):
            return call, round(at - began, 3)


async def taken_over(first, second, id, seen):
    turn = Turn(await first.ws_connect(f"/v1/calls/{id}/audio"), VOICES[0])
    await asyncio.wait_for(turn.started.wait(), 30)
    await asyncio.sleep(2)
    taken = Turn(await second.ws_connect(f"/v1/calls/{id}/audio?take=true"), VOICES[1])
    closed = await asyncio.wait_for(turn.following, 5)
    await asyncio.wait_for(taken.started.wait(), 5)
    async with first.post(f"/v1/calls/{id}/end") as ended:
        end = [ended.status, (await ended.json())["error"]]
    print(json.dumps({"closed": closed, "end": end}), flush=True)
    while not END.exists():
        await asyncio.sleep(0.1)
    await taken.ws.send_json({"type": "end"})
    await asyncio.wait_for(taken.following, 10)
    _, over = await until(seen, "ended")
    return over


async def main():
    async with client("FIRST") as first, client("SECOND") as second:
        seen, listening = asyncio.Queue(), asyncio.Event()
        following = asyncio.create_task(follow(first, seen, listening))
        await asyncio.wait_for(listening.wait(), 30)
        dials, dialing = await placed(first, NUMBER, "call-0", seen)
        id = dialing["id"]
        async with second.get(f"/v1/calls/{id}") as shown:
            others = (await shown.json())["held_by"]
        call, after = await settled(seen)
        print(json.dumps({"dials": dials, "dialing": dialing, "others": others}))
        print(json.dumps({"became": call, "after": after}), flush=True)
        if call["state"] == "active":
            print(json.dumps({"ended": await taken_over(first, second, id, seen)}))
        took = []
        for n in range(1, ROUNDS + 1):
            await asyncio.sleep(3)
            began = time.monotonic()
            placing = asyncio.create_task(dial(first, NUMBER, f"call-{n}"))
            at, dialing = await until(seen, "dialing")
            took.append(at - began)
            status, answer = await placing
            assert (status, answer["call"]) == (200, dialing["id"]), answer
            call, _ = await settled(seen)
            if call["state"] == "active":
                async with first.post(f"/v1/calls/{dialing['id']}/end") as ended:
                    assert ended.status == 200, await ended.text()
                await until(seen, "ended")
        print(json.dumps({"to_dialing": took}), flush=True)
        following.cancel()


asyncio.run(main())
