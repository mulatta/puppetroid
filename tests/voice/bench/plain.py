import asyncio
import json
import os
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType
from call import Voice, answer
from speaker import Faults, Speaker, asked, mic


class Plain:
    def __init__(
        self,
        voice: Voice,
        stt: ClientWebSocketResponse,
        agent: ClientWebSocketResponse,
        tts: ClientWebSocketResponse,
        notes: ClientWebSocketResponse,
        faults: Faults,
    ) -> None:
        self.voice = voice
        self.stt = stt
        self.agent = agent
        self.tts = tts
        self.notes = notes
        self.faults = faults
        self.speaker = Speaker(voice, faults)
        self.text = ""
        self.asking: asyncio.Task[None] | None = None
        self.ask = 0
        self.thinking = False
        self.reading = 0
        self.stopping = 0

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(work)
                for work in (
                    self.decide(),
                    self.gather(),
                    self.collect(),
                    self.speaker.run(),
                )
            ]
            await self.hear()
            if self.faults.crash_at_close:
                os._exit(17)
            for task in tasks:
                task.cancel()

    async def hear(self) -> None:
        loop = asyncio.get_running_loop()
        late: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()

        async def pass_on() -> None:
            while True:
                due, pcm = await late.get()
                await asyncio.sleep(due - loop.time())
                await self.stt.send_bytes(pcm)

        passing = asyncio.create_task(pass_on())
        async for pcm in mic(self.voice, self.faults):
            if self.faults.hear_ms:
                late.put_nowait((loop.time() + self.faults.hear_ms / 1000, pcm))
            else:
                await self.stt.send_bytes(pcm)
        passing.cancel()

    async def decide(self) -> None:
        async for message in self.stt:
            match json.loads(message.data):
                case {"type": "started"}:
                    if self.asking is not None:
                        self.asking.cancel()
                    if self.busy() and not self.faults.deaf:
                        await self.interrupt()
                case {"type": "final", "text": text}:
                    self.text = f"{self.text} {text}".strip()
                    self.asking = asyncio.create_task(self.turn())

    async def turn(self) -> None:
        await asyncio.sleep((self.faults.patience_ms + self.faults.decide_ms) / 1000)
        self.ask += 1
        self.thinking = True
        self.speaker.begin()
        text, self.text = self.text, ""
        await self.agent.send_json({"type": "turn", "id": self.ask, "text": text})

    def busy(self) -> bool:
        return bool(self.thinking or self.reading or self.speaker.busy)

    async def interrupt(self) -> None:
        self.ask += 1
        self.thinking = False
        self.reading = 0
        self.stopping += 1
        heard = await self.speaker.stop()
        await self.notes.send_json({"type": "heard", "samples": heard})
        await self.agent.send_json({"type": "stop"})
        await self.tts.send_json({"type": "stop"})

    async def gather(self) -> None:
        text = ""
        async for message in self.agent:
            told = json.loads(message.data)
            if told["id"] != self.ask:
                text = ""
                continue
            text += told.get("text", "")
            over = told["type"] == "done"
            if text.strip() and (over or text.rstrip()[-1] in ".?!"):
                await asyncio.sleep(self.faults.gather_ms / 1000)
                if told["id"] != self.ask:
                    continue
                self.reading += 1
                await self.tts.send_json({"type": "say", "text": text})
                text = ""
            if over:
                self.thinking = False

    async def collect(self) -> None:
        rest = b""
        size = self.speaker.size
        async for message in self.tts:
            if message.type is WSMsgType.BINARY:
                rest += message.data
                whole = len(rest) // size * size
                if not self.stopping:
                    self.speaker.queue(rest[:whole])
                rest = rest[whole:]
                continue
            told = json.loads(message.data)
            if told["type"] == "stopped":
                self.stopping -= 1
            elif not self.stopping:
                self.reading -= 1
                self.speaker.queue(rest)
            rest = b""


async def main(faults: Faults) -> None:
    places: dict[str, Any] = json.loads(os.environ["VOICE_BENCH"])

    async def talk(voice: Voice) -> None:
        async with (
            ClientSession() as session,
            session.ws_connect(f"{places['stt']}?rate={voice.rate}") as stt,
            session.ws_connect(places["agent"]) as agent,
            session.ws_connect(f"{places['tts']}?rate={voice.rate}") as tts,
            session.ws_connect(places["notes"]) as notes,
        ):
            await Plain(voice, stt, agent, tts, notes, faults).run()

    if faults.one_call:
        places["calls"] = 1
    await answer(places, talk)


if __name__ == "__main__":
    asyncio.run(main(asked()))
