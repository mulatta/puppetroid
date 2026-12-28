import asyncio
import json
import os
import sys
from array import array
from pathlib import Path

from aiohttp import ClientSession, WSMsgType

URL = os.environ["CALLS_URL"]
TAKES = int(sys.argv[1])
VOICES = (1111, 2222)
OTHER_PARTY = 32767
END = Path("/run/takers-end")


def client(name):
    return ClientSession(URL, headers={"Authorization": f"Bearer {os.environ[name]}"})


async def ringing(session):
    async with session.get("/v1/events", timeout=None) as events:
        print("listening", flush=True)
        async for line in events.content:
            if line.startswith(b"data: "):
                told = json.loads(line.removeprefix(b"data: "))
                for call in told.get("calls", [told]):
                    if call["state"] == "ringing":
                        return call


async def speak(ws, voice, rate):
    chunk = array("h", [voice] * (rate // 10)).tobytes()
    for _ in range(10):
        await ws.send_bytes(chunk)
    while True:
        await asyncio.sleep(0.1)
        await ws.send_bytes(chunk)


class Turn:
    def __init__(self, ws, voice):
        self.ws = ws
        self.voice = voice
        self.heard = set()
        self.held = asyncio.get_running_loop().create_future()
        self.started = asyncio.Event()
        self.following = asyncio.create_task(self.follow())

    async def follow(self):
        speaking = None
        while (message := await self.ws.receive()).type is not WSMsgType.CLOSE:
            if message.type is WSMsgType.BINARY:
                self.heard.update(array("h", message.data))
                continue
            told = json.loads(message.data)
            if told["type"] == "held":
                self.held.set_result(told["call"]["hold"])
            elif told["type"] == "start":
                speaking = asyncio.create_task(speak(self.ws, self.voice, told["rate"]))
                self.started.set()
            elif told["type"] == "ended":
                print(told, flush=True)
        if speaking is not None:
            speaking.cancel()
            await asyncio.gather(speaking, return_exceptions=True)
        return [message.data, message.extra]


async def main():
    async with client("FIRST") as first, client("SECOND") as second:
        sessions = (first, second)
        call = await ringing(first)
        path, run = f"/v1/calls/{call['id']}", call["run"]
        asked = {"run": run, "client_key": "the answer"}
        async with first.post(f"{path}/answer", json=asked) as answered:
            answered.raise_for_status()
            hold = (await answered.json())["hold"]
        ws = await first.ws_connect(f"{path}/audio?run={run}&hold={hold}")
        turn = Turn(ws, VOICES[0])
        await turn.started.wait()
        for n in range(TAKES):
            await asyncio.sleep(1)
            old, holder = turn, sessions[(n + 1) % 2]
            ws = await holder.ws_connect(
                f"{path}/audio?run={run}&take=true&client_key=take-{n}"
            )
            turn = Turn(ws, VOICES[(n + 1) % 2])
            closed = await asyncio.wait_for(old.following, 5)
            asked = {"run": run, "hold": await old.held}
            async with sessions[n % 2].post(f"{path}/end", json=asked) as ended:
                end = [ended.status, (await ended.json())["error"]]
            named = {OTHER_PARTY: "the other party", 0: "silence"}
            heard = sorted(named.get(one, str(one)) for one in old.heard)
            print(json.dumps({"closed": closed, "end": end, "heard": heard}))
            await asyncio.wait_for(turn.started.wait(), 5)
        print(f"took {TAKES} times", flush=True)
        while not END.exists():
            await asyncio.sleep(0.1)
        await turn.ws.send_json({"type": "end"})
        await asyncio.wait_for(turn.following, 10)


asyncio.run(main())
