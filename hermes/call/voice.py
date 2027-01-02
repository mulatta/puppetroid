import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

import aiohttp

VERSION = 1
SILENCE_S = 45
BROKEN = (OSError, aiohttp.ClientError)

type Then = Literal["more", "pause", "end"]


class Refused(ConnectionError):
    def __init__(self, told: Mapping[str, Any]) -> None:
        field = f" ({told['field']})" if told["field"] else ""
        super().__init__(
            f"the voice program: {told['error']}{field}: {told['message']}"
        )
        self.error = str(told["error"])
        self.at: int | None = told["at"]


@dataclass(frozen=True, slots=True)
class Place:
    run: str
    after: int


class Voice:
    def __init__(self, http: aiohttp.ClientSession) -> None:
        self._http = http

    async def register(
        self, keys: Mapping[str, str], incoming: Mapping[str, Any] | None
    ) -> Place:
        body = {"version": VERSION, "keys": keys, "incoming": incoming}
        welcome = await self._ask("PUT", "/v1/agent", body)
        return Place(welcome["run"], welcome["seq"])

    @asynccontextmanager
    async def events(
        self, place: Place
    ) -> AsyncGenerator[AsyncIterator[tuple[str, dict[str, Any]]]]:
        asked = {"run": place.run, "after": place.after}
        async with self._http.get("/v1/events", params=asked) as response:
            if response.status >= 400:
                raise Refused(await response.json())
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
            raise Refused(told)
        return told


@asynccontextmanager
async def connected(socket: str) -> AsyncGenerator[Voice]:
    async with aiohttp.ClientSession(
        "http://voice",
        connector=aiohttp.UnixConnector(socket),
        timeout=aiohttp.ClientTimeout(total=None, sock_read=SILENCE_S),
    ) as http:
        yield Voice(http)


def reason(failure: BaseException) -> str:
    while isinstance(failure, BaseExceptionGroup):
        failure = failure.exceptions[0]
    return str(failure) or type(failure).__name__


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
