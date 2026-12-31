import asyncio
import json
import os
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from itertools import count
from typing import Any

import aiohttp
from hermes_cli.chat_launch import hermes_command
from hermes_cli.profiles import get_profile_dir
from hermes_constants import get_hermes_home

ANSWER_S = 30


class Hermes:
    def __init__(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        self.on_event: Callable[[dict[str, Any]], None] = lambda event: None
        self._socket = socket
        self._ids = count(1)
        self._asked: dict[int, asyncio.Future[dict[str, Any]]] = {}

    async def read(self) -> None:
        async for message in self._socket:
            frame = json.loads(message.data)
            if frame.get("method") == "event":
                self.on_event(frame["params"])
            elif "method" not in frame:
                self._asked.pop(frame["id"]).set_result(frame)
        raise ConnectionError("the gateway closed the connection")

    async def ask(self, method: str, **params: Any) -> dict[str, Any]:
        id = next(self._ids)
        answer = self._asked[id] = asyncio.get_running_loop().create_future()
        frame = {"jsonrpc": "2.0", "id": id, "method": method, "params": params}
        await self._socket.send_json(frame)
        async with asyncio.timeout(ANSWER_S):
            told = await answer
        if "error" in told:
            raise ConnectionError(f"the gateway: {method}: {told['error']['message']}")
        return told["result"]


@asynccontextmanager
async def attached(profile: str | None) -> AsyncGenerator[Hermes]:
    home = get_profile_dir(profile) if profile else get_hermes_home()
    child = await asyncio.create_subprocess_exec(
        *hermes_command(["gateway", "attach", "--json"]),
        env=os.environ | {"HERMES_HOME": str(home)},
        stdout=asyncio.subprocess.PIPE,
    )
    async with asyncio.timeout(ANSWER_S):
        out, _ = await child.communicate()
    told = json.loads(out)
    if "url" not in told:
        raise ConnectionError(told["message"])
    async with (
        aiohttp.ClientSession() as http,
        http.ws_connect(
            told["url"], protocols=told["protocols"], max_msg_size=0
        ) as socket,
    ):
        yield Hermes(socket)
