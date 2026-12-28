import asyncio
import json
import os
import sys
from pathlib import Path

from small_agent import SmallAgent
from voice_scene import KEYS


async def main() -> None:
    socket = Path(os.environ["VOICE_FOLDER"]) / "agent.sock"
    agent = SmallAgent(socket, KEYS, json.loads(sys.argv[1]))
    await agent.connects()
    turn = 0
    while True:
        turn += 1
        asked = await agent.turn(turn)
        await agent.says(asked["call"], turn, 0, f"You said {asked['text']}")


asyncio.run(main())
