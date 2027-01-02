import asyncio
import json
import os
import uuid
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from itertools import count
from typing import Any

import aiohttp
from agent.context_references import inert_references
from hermes_cli.chat_launch import hermes_command
from hermes_cli.profiles import get_profile_dir
from hermes_constants import get_hermes_home

ANSWER_S = 30
STOP_S = 10
REPLY_S = 120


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


class Session:
    def __init__(self, hermes: Hermes, key: str, id: str) -> None:
        self.on_event: Callable[[str, dict[str, Any]], None] = lambda kind, told: None
        self._hermes = hermes
        self._key = key
        self._id = id
        self._submission = ""
        self._admission: str | None = None
        self._generation = 0
        self._final: dict[str, Any] = {}
        self._started = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()

    def told(self, event: dict[str, Any]) -> None:
        kind, payload = event["type"], event.get("payload") or {}
        if (
            kind == "message.start"
            and payload.get("user_submission_id") == self._submission
        ):
            self._admission = event["admission_id"]
            self._generation = event["execution_generation"]
            self._started.set()
        if self._admission is None or event.get("admission_id") != self._admission:
            return
        if kind == "message.complete":
            self._final = payload
            self._idle.set()
        self.on_event(kind, payload)

    async def submit(self, name: str, text: str) -> None:
        async with asyncio.timeout(STOP_S):
            await self._idle.wait()
        self._submission = f"{self._key}-{name}"
        self._admission = None
        self._started.clear()
        self._idle.clear()
        await self._hermes.ask(
            "prompt.submit",
            session_id=self._id,
            submission_id=self._submission,
            text=_inert(text),
        )

    async def reply(self, name: str, text: str) -> str:
        await self.submit(name, text)
        async with asyncio.timeout(REPLY_S):
            await self._idle.wait()
        final = self._final
        return final.get("text", "") if final.get("status") == "complete" else ""

    async def stop(self) -> None:
        async with asyncio.timeout(STOP_S):
            if self._idle.is_set():
                return
            await self._started.wait()
            if not self._idle.is_set():
                await self._hermes.ask(
                    "session.interrupt",
                    session_id=self._id,
                    execution_generation=self._generation,
                )


def _inert(text: str) -> str:
    # Hermes reads the file that an @ names, and runs a text that begins with a slash.
    text = inert_references(text).lstrip()
    return "／" + text[1:] if text.startswith("/") else text


async def admitted(profile: str | None) -> dict[str, Any]:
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
    return told


@asynccontextmanager
async def attached(profile: str | None) -> AsyncGenerator[Hermes]:
    door = await admitted(profile)
    async with (
        aiohttp.ClientSession() as http,
        http.ws_connect(
            door["url"], protocols=door["protocols"], max_msg_size=0
        ) as socket,
    ):
        yield Hermes(socket)


@asynccontextmanager
async def opened(
    profile: str | None, toolsets: Sequence[str], prompt: str
) -> AsyncGenerator[Session]:
    async with attached(profile) as hermes, asyncio.TaskGroup() as group:
        reading = group.create_task(hermes.read())
        key = str(uuid.uuid4())
        made = await hermes.ask(
            "session.create",
            request_id=key,
            source="tool",
            toolsets=list(toolsets),
            client={"name": "puppetroid-call"},
            client_env={"HERMES_EPHEMERAL_SYSTEM_PROMPT": prompt},
        )
        session = Session(hermes, key, made["session_id"])
        hermes.on_event = session.told
        yield session
        reading.cancel()
