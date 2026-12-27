import asyncio
import contextlib
import copy
import hashlib
import json
import logging
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest import mock

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType
from fakecompanion import WAIT, Phone
from fakelink import FakeLink
from test_call_audio import LINKED, RATE, Linked
from test_call_ops import NUMBER

from puppetroid.adapter.call_service import api
from puppetroid.adapter.call_service import desk as desk_module
from puppetroid.adapter.call_service import store as store_module
from puppetroid.adapter.call_service.api import Api, listening
from puppetroid.adapter.call_service.desk import Client as Rights
from puppetroid.adapter.call_service.desk import Desk
from puppetroid.adapter.call_service.dials import PER_DAY, Dials
from puppetroid.adapter.call_service.numbers import Numbers
from puppetroid.adapter.call_service.store import NAME, Store

STRANGER = "+15550100199"
RING = 40
DIALS: dict[str, Any] = copy.deepcopy(LINKED)
DIALS["devices"]["phone"]["dial"] = {"ring": RING, "longest": 600}
TOKENS = {name: f"token-of-{name}" for name in ("first", "second", "third")}
CLIENTS = {
    name: hashlib.sha256(token.encode()).digest() for name, token in TOKENS.items()
}

__all__ = ["NUMBER", "RATE", "STRANGER", "WAIT", "FakeLink", "Phone", "Service"]


class Client:
    def __init__(self, service: "Service", session: ClientSession) -> None:
        self.service = service
        self.session = session

    @property
    def url(self) -> str:
        return self.service.url

    async def ask(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        async with self.session.request(method, self.url + path, json=body) as response:
            return response.status, await response.json()

    async def get(self, path: str) -> tuple[int, Any]:
        return await self.ask("GET", path)

    async def post(self, path: str, body: Any = None) -> tuple[int, Any]:
        return await self.ask("POST", path, body)

    async def dial(self, number: str, key: str = "k1") -> tuple[int, Any]:
        return await self.post("/v1/dials", {"number": number, "client_key": key})

    async def calls(self) -> Any:
        return (await self.get("/v1/calls"))[1]["calls"]

    async def talk(self, call: str = "c7", query: str = "") -> ClientWebSocketResponse:
        url = f"{self.url}/v1/calls/{call}/audio{query}"
        return await self.session.ws_connect(url)

    async def take(self) -> ClientWebSocketResponse:
        return await self.talk(query="?take=true")


class Events:
    def __init__(self, response: Any) -> None:
        self.response = response

    async def next(self) -> dict[str, Any]:
        async with asyncio.timeout(WAIT):
            while True:
                line = await self.response.content.readline()
                assert line, "the stream ended"
                if line.startswith(b"data: "):
                    return json.loads(line.removeprefix(b"data: "))

    async def until(self, state: str) -> dict[str, Any]:
        while (told := await self.next())["state"] != state:
            pass
        return told


SPILLS = "CREATE TABLE spilled (data BLOB);" + "".join(
    f"CREATE TEMP TRIGGER {what}_{table} AFTER {what} ON {table}"
    " BEGIN INSERT INTO spilled VALUES (zeroblob(100000)); END;"
    for what, table in (("INSERT", "dials"), ("UPDATE", "dials"))
)


class Service(Linked):
    loop_factory = None
    longest_s: float = 60
    longest_taken_s: float = 600
    takers: frozenset[str] = frozenset()
    dialers: Mapping[str, desk_module.Right] = MappingProxyType({})
    country = "+1"
    dials_per_day: int = PER_DAY
    never_dial: tuple[str, ...] = ()
    reopen_s: float = 30
    others: desk_module.Others = "ring"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk_module, "RETRY_S", 0.02))
        self.enterContext(mock.patch.object(store_module, "RETRY_S", 0.02))
        self.enterContext(mock.patch.object(desk_module, "REOPEN_S", self.reopen_s))
        self.logs = self.enterContext(self.assertLogs(level=logging.INFO)).output
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(self.state / NAME)
        self.addCleanup(self.store.close)
        self.numbers = Numbers(self.store)
        self.numbers.allow(NUMBER)
        self.today = 1000000.0
        self.enterContext(mock.patch.object(api, "STOP_S", 0.1))
        await self.listen()
        self.first = await self.client("first")
        self.second = await self.client("second")
        self.third = await self.client("third")

    def write_through(self) -> None:
        with contextlib.suppress(sqlite3.Error):
            self.store.do(lambda _: None)

    def comes_true(self, true: Callable[[], bool]) -> None:
        until = time.monotonic() + WAIT * 5
        while not true():
            self.assertLess(time.monotonic(), until)
            time.sleep(0.005)

    def fill_the_disk(self) -> None:
        self.write_through()
        writing = self.store._writer._db
        writing.executescript(SPILLS)
        (pages,) = writing.execute("PRAGMA page_count").fetchone()
        writing.execute(f"PRAGMA max_page_count = {pages}")

    def free_the_disk(self) -> None:
        self.store._writer._db.execute(f"PRAGMA max_page_count = {1 << 30}")

    def after_a_crash(self) -> Store:
        there = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.write_through()
        shutil.copytree(self.state, there, dirs_exist_ok=True)
        store = Store(there / NAME)
        self.addCleanup(store.close)
        store.start()
        return store

    async def listen(self) -> None:
        self.store.start()
        self.dials = Dials(self.store)
        self.desk = Desk(
            self.numbers,
            self.country,
            self.longest_s,
            "agent",
            self.socket,
            self.others,
            [
                Rights(name, name in self.takers, self.dialers.get(name, "none"))
                for name in TOKENS
            ],
            self.longest_taken_s,
            dials=self.dials,
            dials_per_day=self.dials_per_day,
            never_dial=self.never_dial,
            clock=lambda: self.today,
        )
        self.door = contextlib.AsyncExitStack()
        self.addAsyncCleanup(self.door.aclose)
        port = await self.door.enter_async_context(
            listening(Api(self.desk, CLIENTS), ("127.0.0.1", 0))
        )
        self.url = f"http://127.0.0.1:{port}"

    async def client(self, name: str) -> Client:
        session = ClientSession(headers={"Authorization": f"Bearer {TOKENS[name]}"})
        self.addAsyncCleanup(session.close)
        return Client(self, session)

    async def starts_again(self) -> None:
        await self.stop()
        await self.door.aclose()
        self.logs.clear()
        await self.listen()
        self.serve()
        await self.said("the owner tells of calls")

    def serve(self) -> None:
        self.users.connect_as("agent")
        self.following = asyncio.create_task(self.desk.run())
        self.addAsyncCleanup(self.stop)

    async def stop(self) -> None:
        self.following.cancel()
        await asyncio.gather(self.following, return_exceptions=True)

    def lose_the_owner(self) -> None:
        owner = self.desk._owner
        assert owner is not None
        owner._writer.close()

    async def follow(self, client: Client) -> Events:
        response = await client.session.get(f"{self.url}/v1/events")
        self.addCleanup(response.close)
        self.assertEqual(response.status, 200)
        return Events(response)

    async def started(self) -> tuple[Phone, Events]:
        phone = await self.up()
        self.serve()
        await self.said("the owner tells of calls")
        return phone, await self.follow(self.first)

    async def said(self, text: str, times: int = 1) -> None:
        async with asyncio.timeout(WAIT):
            while sum(text in line for line in self.logs) < times:
                await asyncio.sleep(0.005)

    async def ringing(self, call: str = "c7") -> tuple[Phone, Events]:
        phone, events = await self.started()
        phone.call(call, "ringing", NUMBER)
        await events.until("ringing")
        return phone, events

    async def settle(self, phone: Phone, op: str, outcome: str = "executed") -> None:
        request = await self.asked(phone, op, "c7")
        phone.send(type="result", id=request["id"], outcome=outcome)

    async def held(self) -> tuple[Phone, Events]:
        phone, events = await self.ringing()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        status, call = await answering
        self.assertEqual((status, call["held_by"]), (200, "you"))
        phone.call("c7", "active", NUMBER)
        await events.until("active")
        return phone, events

    async def conversing(
        self,
    ) -> tuple[Phone, Events, FakeLink, ClientWebSocketResponse]:
        link = await self.sounding()
        phone, events = await self.held()
        ws = await self.first.talk()
        self.addAsyncCleanup(ws.close)
        await self.starts(link, ws)
        return phone, events, link, ws

    async def starts(self, link: FakeLink, ws: ClientWebSocketResponse) -> int:
        await self.opened_to(1)
        await link.exchange(b"\x01\x00")
        start = await self.told(ws)
        left = start.get("seconds_left")
        self.assertEqual(start, {"type": "start", "rate": RATE, "seconds_left": left})
        self.assertIs(type(left), int)
        self.assertEqual(await self.told(ws), b"\x01\x00")
        return left

    async def opened_to(self, count: int) -> None:
        line = self.owner.companions["phone"].line
        assert line is not None
        async with asyncio.timeout(WAIT):
            while True:
                call = line.live.call if line.live else None
                if (call is not None and call.talk is not None) == bool(count):
                    return
                await asyncio.sleep(0.005)

    async def told(self, ws: ClientWebSocketResponse) -> Any:
        message = await asyncio.wait_for(ws.receive(), WAIT)
        match message.type:
            case WSMsgType.TEXT:
                return json.loads(message.data)
            case WSMsgType.BINARY:
                return message.data
            case _:
                return (ws.close_code, message.extra)

    async def closing(self, ws: ClientWebSocketResponse) -> Any:
        while isinstance(told := await self.told(ws), (bytes, dict)):
            pass
        return told

    async def ends(self, phone: Phone, events: Events, why: str) -> None:
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual((await events.until("ended"))["why"], why)
