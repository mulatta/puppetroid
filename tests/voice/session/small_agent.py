import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector
from voice_contract import EVENTS, fits, misfit

LONGEST_S = 60
NO_LIMIT = ClientTimeout(total=None)

type Event = tuple[str, dict[str, Any]]


class SmallAgent:
    def __init__(self, socket: Path, keys: dict[str, str], incoming: Any) -> None:
        self.hello = {"version": 1, "keys": keys, "incoming": incoming}
        self.events: list[Event] = []
        self.answers: list[dict[str, Any]] = []
        self.wrong: list[str] = []
        self.run = ""
        self.seq = 0
        self._session = ClientSession(
            connector=UnixConnector(str(socket)), timeout=NO_LIMIT
        )
        self._news = asyncio.Event()
        self._reading: asyncio.Task[None] | None = None

    async def ask(
        self, method: str, path: str, body: Any = None
    ) -> tuple[int, dict[str, Any]]:
        url = f"http://voice{path}"
        limit = ClientTimeout(total=LONGEST_S)
        async with self._session.request(
            method, url, json=body, timeout=limit
        ) as response:
            data = await response.json()
        self.answers.append(data)
        if wrong := misfit(method, path, response.status, data):
            self.wrong.append(wrong)
        return response.status, data

    async def connects(self) -> None:
        status, welcome = await self.ask("PUT", "/v1/agent", self.hello)
        assert status == 200, welcome
        if welcome["run"] != self.run:
            self.run, self.seq = welcome["run"], welcome["seq"]
        opened = asyncio.Event()
        self._reading = asyncio.create_task(self._read(opened))
        await opened.wait()

    async def _read(self, opened: asyncio.Event) -> None:
        url = f"http://voice/v1/events?run={self.run}&after={self.seq}"
        name = ""
        try:
            async with self._session.get(url) as response:
                assert response.status == 200, await response.text()
                async for line in response.content:
                    opened.set()
                    if line.startswith(b"event: "):
                        name = line.removeprefix(b"event: ").decode().strip()
                    if line.startswith(b"data: "):
                        self._takes(name, json.loads(line.removeprefix(b"data: ")))
        except ClientError:
            pass
        finally:
            opened.set()

    def _takes(self, name: str, data: dict[str, Any]) -> None:
        if data["seq"] != self.seq + 1 or not fits(data, EVENTS[name]):
            self.wrong.append(f"{name} {data} after {self.seq}")
        self.seq = data["seq"]
        self.events.append((name, data))
        self._news.set()
        self._news = asyncio.Event()

    async def leaves(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
            await asyncio.gather(self._reading, return_exceptions=True)

    async def closes(self) -> None:
        await self.leaves()
        await self._session.close()

    @property
    def listens(self) -> bool:
        return self._reading is not None and not self._reading.done()

    async def follows(self) -> AsyncIterator[Event]:
        at = 0
        while True:
            while at == len(self.events):
                await self._news.wait()
            yield self.events[at]
            at += 1

    async def until(
        self, name: str, right: Callable[[dict[str, Any]], bool] = lambda _: True
    ) -> dict[str, Any]:
        async with asyncio.timeout(LONGEST_S):
            while True:
                for told, data in self.events:
                    if told == name and right(data):
                        return data
                await self._news.wait()

    def told(self, *names: str) -> list[dict[str, Any]]:
        return [data for name, data in self.events if name in names]

    async def turn(self, number: int) -> dict[str, Any]:
        return await self.until("turn", lambda told: told["turn"] == number)

    async def heard(self, number: int) -> tuple[str, bool]:
        told = await self.until("heard", lambda told: told["turn"] == number)
        return told["text"], told["whole"]

    async def state(self, state: str) -> dict[str, Any]:
        return await self.until("call", lambda told: told["state"] == state)

    async def dials(self, brief: Any, number: str, key: str = "k1") -> Any:
        body = {"client_key": key, "number": number, "brief": brief}
        return await self.ask("POST", "/v1/dials", body)

    async def says(
        self, call: str, turn: int, at: int, text: str, then: str = "end"
    ) -> tuple[int, dict[str, Any]]:
        body = {"turn": turn, "at": at, "text": text, "then": then}
        return await self.ask("POST", f"/v1/calls/{call}/say", body)

    async def ends(self, call: str) -> tuple[int, dict[str, Any]]:
        return await self.ask("POST", f"/v1/calls/{call}/end")
