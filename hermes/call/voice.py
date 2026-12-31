import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any, Literal

import aiohttp

VERSION = 1
SILENCE_S = 45

type Then = Literal["more", "pause", "end"]


class Voice:
    def __init__(self, http: aiohttp.ClientSession) -> None:
        self._http = http

    async def register(self, keys: Mapping[str, str]) -> dict[str, Any]:
        body = {"version": VERSION, "keys": keys, "incoming": None}
        return await self._ask("PUT", "/v1/agent", body)

    @asynccontextmanager
    async def events(
        self, welcome: Mapping[str, Any]
    ) -> AsyncGenerator[AsyncIterator[tuple[str, dict[str, Any]]]]:
        place = {"run": welcome["run"], "after": welcome["seq"]}
        async with self._http.get("/v1/events", params=place) as response:
            if response.status >= 400:
                raise _refusal(await response.json())
            yield _events(response.content)

    async def dial(self, key: str, number: str, brief: Mapping[str, Any]) -> str:
        body = {"client_key": key, "number": number, "brief": brief}
        return (await self._ask("POST", "/v1/dials", body))["id"]

    async def say(self, call: str, turn: int, at: int, text: str, then: Then) -> None:
        body = {"turn": turn, "at": at, "text": text, "then": then}
        await self._ask("POST", f"/v1/calls/{call}/say", body)

    async def end(self, call: str) -> None:
        await self._ask("POST", f"/v1/calls/{call}/end")

    async def _ask(
        self, method: str, path: str, body: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        async with self._http.request(method, path, json=body) as response:
            told = await response.json()
        if response.status >= 400:
            raise _refusal(told)
        return told


@asynccontextmanager
async def connected(socket: str) -> AsyncGenerator[Voice]:
    async with aiohttp.ClientSession(
        "http://voice",
        connector=aiohttp.UnixConnector(socket),
        timeout=aiohttp.ClientTimeout(total=None, sock_read=SILENCE_S),
    ) as http:
        yield Voice(http)


async def _events(
    lines: aiohttp.StreamReader,
) -> AsyncGenerator[tuple[str, dict[str, Any]]]:
    name = ""
    async for line in lines:
        field, _, value = line.decode().strip().partition(": ")
        if field == "event":
            name = value
        elif field == "data":
            yield name, json.loads(value)


def _refusal(told: Mapping[str, Any]) -> ConnectionError:
    field = f" ({told['field']})" if told["field"] else ""
    return ConnectionError(
        f"the voice program: {told['error']}{field}: {told['message']}"
    )
