import asyncio
import json
import os
import signal
import sys
import tempfile
from pathlib import Path

from aiohttp import ClientSession, ClientWebSocketResponse
from small_agent import SmallAgent
from voice_scene import BRIEF, KEYS

PROGRAM = Path(__file__).with_name("program.py")
LOOK_S = 0.01


class Bridge(SmallAgent):
    async def carries(self, place: str) -> None:
        for_call: ClientWebSocketResponse | None = None
        thinking: asyncio.Task[None] | None = None
        async with ClientSession() as session:
            async for name, data in self.follows():
                match name, data:
                    case "call", {"state": "ringing", "id": call}:
                        for_call = await session.ws_connect(place)
                        thinking = asyncio.create_task(self._thinks(call, for_call))
                    case "call", {"state": "ended"} if for_call and thinking:
                        thinking.cancel()
                        await for_call.close()
                    case "turn", {"turn": turn, "text": text} if for_call:
                        asked = {"type": "turn", "id": turn, "text": text}
                        await for_call.send_json(asked)
                    case "heard", {"whole": False} if for_call:
                        await for_call.send_json({"type": "stop"})

    async def _thinks(self, call: str, place: ClientWebSocketResponse) -> None:
        at: dict[int, int] = {}
        async for message in place:
            told = json.loads(message.data)
            turn, text = told["id"], told.get("text", "")
            then = "more" if told["type"] == "text" else "end"
            await self.says(call, turn, at.get(turn, 0), text, then)
            at[turn] = at.get(turn, 0) + len(text)


async def main() -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    places = json.loads(os.environ["VOICE_BENCH"])
    with tempfile.TemporaryDirectory() as folder:
        env = os.environ | {"VOICE_FOLDER": folder}
        program = await asyncio.create_subprocess_exec(sys.executable, PROGRAM, env=env)
        socket = Path(folder) / "agent.sock"
        while not socket.exists():
            await asyncio.sleep(LOOK_S)
        agent = Bridge(socket, KEYS, BRIEF)
        try:
            await agent.connects()
            await agent.carries(places["agent"])
        finally:
            await agent.closes()
            program.terminate()
            await program.wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        sys.exit(0)
