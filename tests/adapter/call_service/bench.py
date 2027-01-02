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
from urllib.parse import urlencode

from aiohttp import (
    ClientSession,
    ClientWebSocketResponse,
    WSMsgType,
)
from audio_helper.clock import Clock
from fakecompanion import WAIT, Phone
from fakelink import FakeLink
from test_call_audio import LINKED, RATE, Linked
from test_call_ops import NUMBER

import contract
from puppetroid import socket as owner_socket
from puppetroid.adapter.call_service import api
from puppetroid.adapter.call_service import desk as desk_module
from puppetroid.adapter.call_service import store as store_module
from puppetroid.adapter.call_service.api import Api, listening
from puppetroid.adapter.call_service.call import Client as Rights
from puppetroid.adapter.call_service.call import Right
from puppetroid.adapter.call_service.desk import Desk
from puppetroid.adapter.call_service.dials import PER_DAY, Dials
from puppetroid.adapter.call_service.holds import Holds, Past
from puppetroid.adapter.call_service.numbers import Numbers
from puppetroid.adapter.call_service.recordings import Record, Recordings
from puppetroid.adapter.call_service.store import NAME, Store
from puppetroid.adapter.numbers import Home

STRANGER = "+15550100199"
RING = 40
DIALS: dict[str, Any] = copy.deepcopy(LINKED)
DIALS["devices"]["phone"]["dial"] = {"ring": RING, "longest": 600}
TOKENS = {name: f"token-of-{name}" for name in ("first", "second", "third")}
CLIENTS = {
    name: hashlib.sha256(token.encode()).digest() for name, token in TOKENS.items()
}

UPGRADE = {
    "Connection": "Upgrade",
    "Upgrade": "websocket",
    "Sec-WebSocket-Version": "13",
    "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA==",
}

__all__ = ["NUMBER", "RATE", "STRANGER", "WAIT", "FakeLink", "Phone", "Service"]


class Like(dict[str, Any]):
    def __eq__(self, other: object) -> bool:
        return isinstance(other, dict) and all(
            name in other and other[name] == value for name, value in self.items()
        )

    def __or__(self, other: Mapping[str, Any]) -> "Like":
        return Like({**self, **other})

    __hash__ = None


def error(name: str, **more: Any) -> Like:
    return Like(error=name, **more)


def call(
    state: str,
    held_by: str | None = None,
    why: str | None = None,
    caller: str = "listed",
    id: str = "c7",
) -> Like:
    return Like(
        id=id,
        number=NUMBER,
        caller=caller,
        state=state,
        held_by=held_by,
        why=why,
    )


WITHDRAWN = Like(
    id="c7",
    number=None,
    caller=None,
    state="withdrawn",
    held_by=None,
    hold=None,
    hold_key=None,
    dial_key=None,
    why=None,
)


SPILLS = "CREATE TABLE spilled (data BLOB);" + "".join(
    f"CREATE TEMP TRIGGER {what}_{table} AFTER {what} ON {table}"
    " BEGIN INSERT INTO spilled VALUES (zeroblob(100000)); END;"
    for what, table in (
        ("INSERT", "dials"),
        ("UPDATE", "dials"),
        ("INSERT", "holds"),
        ("INSERT", "recordings"),
    )
)


class Seen:
    def __init__(self) -> None:
        self.facts: dict[tuple[str, str, int, int], dict[str, Any]] = {}
        self.secrets: set[str] = set()
        self.wrong: list[str] = []

    def add(self, client: str, data: Any) -> None:
        if isinstance(data, list):
            for one in data:
                self.add(client, one)
        elif isinstance(data, dict):
            self.secrets.update(
                data[name]
                for name in ("hold", "hold_key", "dial_key")
                if data.get(name)
            )
            if "held_by" in data:
                self.fact(client, data)
            for one in data.values():
                self.add(client, one)

    def fact(self, client: str, call: dict[str, Any]) -> None:
        pair = (client, call["id"], call["run"], call["rev"])
        if self.facts.setdefault(pair, call) != call:
            self.wrong.append(f"{pair} shows {self.facts[pair]} and {call}")
        mine, over = call["held_by"] == "you", call["state"] == "ended"
        if (call["hold"] is not None) != (mine and not over):
            self.wrong.append(f"the hold is beside its state: {call}")
        if (call["hold_key"] is not None) != mine:
            self.wrong.append(f"the key is beside its hold: {call}")
        if not contract.fits(call, "call"):
            self.wrong.append(f"no call of the contract: {call}")


class Client:
    def __init__(self, service: "Service", name: str, session: ClientSession) -> None:
        self.service = service
        self.name = name
        self.session = session
        self.keys = 0

    @property
    def url(self) -> str:
        return self.service.url

    async def ask(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        async with self.session.request(method, self.url + path, json=body) as response:
            data = await response.json()
        if wrong := contract.misfit(method, path, response.status, data):
            self.service.seen.wrong.append(wrong)
        self.service.seen.add(self.name, data)
        return response.status, data

    async def get(self, path: str) -> tuple[int, Any]:
        return await self.ask("GET", path)

    async def post(self, path: str, body: Any = None) -> tuple[int, Any]:
        return await self.ask("POST", path, body)

    def key(self) -> str:
        self.keys += 1
        return f"{self.name}-key-{self.keys}"

    async def show(self, call: str = "c7") -> tuple[int, Any]:
        return await self.get(f"/v1/calls/{call}")

    async def calls(self) -> Any:
        return (await self.get("/v1/calls"))[1]["calls"]

    async def hold(self, call: str = "c7") -> str:
        _, shown = await self.show(call)
        return shown.get("hold") or "no hold"

    async def answer(
        self, call: str = "c7", key: str | None = None, run: int | None = None
    ) -> tuple[int, Any]:
        body = {"run": run or self.service.run, "client_key": key or self.key()}
        return await self.post(f"/v1/calls/{call}/answer", body)

    async def decline(self, call: str = "c7", run: int | None = None) -> Any:
        body = {"run": run or self.service.run}
        return await self.post(f"/v1/calls/{call}/decline", body)

    async def end(
        self, call: str = "c7", hold: str | None = None, run: int | None = None
    ) -> tuple[int, Any]:
        body = {"run": run or self.service.run, "hold": hold or await self.hold(call)}
        return await self.post(f"/v1/calls/{call}/end", body)

    async def give_up(
        self, key: str, call: str = "c7", run: int | None = None
    ) -> tuple[int, Any]:
        body = {"run": run or self.service.run, "client_key": key}
        return await self.post(f"/v1/calls/{call}/end", body)

    async def dial(self, number: str, key: str = "dial-key") -> tuple[int, Any]:
        return await self.post("/v1/dials", {"number": number, "client_key": key})

    async def dialed(self, id: str) -> tuple[int, Any]:
        return await self.get(f"/v1/dials/{id}")

    async def audio(self, call: str, **query: Any) -> ClientWebSocketResponse:
        asked = {"run": self.service.run} | query
        url = f"{self.url}/v1/calls/{call}/audio?{urlencode(asked)}"
        ws = await self.session.ws_connect(url)
        self.service.holders[ws] = self.name
        return ws

    async def talk(
        self, call: str = "c7", hold: str | None = None
    ) -> ClientWebSocketResponse:
        return await self.audio(call, hold=hold or await self.hold(call))

    async def take(
        self, call: str = "c7", key: str | None = None
    ) -> ClientWebSocketResponse:
        return await self.audio(call, take="true", client_key=key or self.key())

    async def refused(self, call: str = "c7", **query: Any) -> tuple[int, Any]:
        asked = {"run": self.service.run} | query
        path = f"/v1/calls/{call}/audio?{urlencode(asked)}"
        async with self.session.get(self.url + path, headers=UPGRADE) as response:
            if response.status == 101:
                raise AssertionError("the service took the handshake")
            data = await response.json()
        if wrong := contract.misfit("GET", path, response.status, data):
            self.service.seen.wrong.append(wrong)
        self.service.seen.add(self.name, data)
        return response.status, data

    async def refused_talk(
        self, call: str = "c7", hold: str | None = None
    ) -> tuple[int, Any]:
        return await self.refused(call, hold=hold or await self.hold(call))

    async def refused_take(
        self, call: str = "c7", key: str | None = None
    ) -> tuple[int, Any]:
        return await self.refused(call, take="true", client_key=key or self.key())


class Events:
    def __init__(self, client: Client, response: Any) -> None:
        self.client = client
        self.response = response
        self.listing: Any = None
        self.rev = 0

    async def _next(self) -> tuple[str, Any]:
        name = ""
        async with asyncio.timeout(WAIT):
            while True:
                line = await self.response.content.readline()
                assert line, "the stream ended"
                if line.startswith(b"event: "):
                    name = line.removeprefix(b"event: ").decode().strip()
                if line.startswith(b"data: "):
                    data = json.loads(line.removeprefix(b"data: "))
                    self.client.service.seen.add(self.client.name, data)
                    if data["rev"] < self.rev or (name == "call") != bool(self.listing):
                        self.client.service.seen.wrong.append(f"out of order: {data}")
                    self.rev = data["rev"] + 1
                    return name, data

    async def begin(self) -> None:
        name, self.listing = await self._next()
        assert name == "calls", name
        self.rev = self.listing["rev"] + 1

    async def next(self) -> dict[str, Any]:
        return (await self._next())[1]

    async def until(self, state: str, id: str | None = None) -> dict[str, Any]:
        while True:
            told = await self.next()
            if told["state"] == state and id in (None, told["id"]):
                return told


class Service(Linked):
    loop_factory = None
    longest_s: float = 60
    longest_taken_s: float = 600
    takers: frozenset[str] = frozenset()
    dialers: Mapping[str, Right] = MappingProxyType({})
    home: Home | None = Home("+1", "0")
    dials_per_day: int = PER_DAY
    never_dial: tuple[str, ...] = ()
    records: Mapping[str, Record] | None = None
    keep_s: float = 30 * 86400
    reopen_s: float = 30
    others: desk_module.Others = "ring"

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.seen = Seen()
        self.holders: dict[ClientWebSocketResponse, str] = {}
        self.addCleanup(self.saw_nothing_wrong)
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

    def saw_nothing_wrong(self) -> None:
        self.assertEqual(self.seen.wrong, [])
        lines = [*self.logs, *self.recorded.lines, *self.stderr.getvalue().splitlines()]
        of_the_test = "<ClientResponse("
        written = "\n".join(line for line in lines if of_the_test not in line)
        told = [secret for secret in self.seen.secrets if secret in written]
        self.assertEqual(told, [])

    def past(self) -> list[Past]:
        self.write_through()
        return Holds(self.store).find()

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
        self.run = self.store.start(lambda: self.today)
        self.numbers.keep_home(self.home)
        self.dials = Dials(self.store)
        records = self.records or {}
        self.recordings = None
        if self.records is not None:
            files = self.state / "recordings"
            files.mkdir(exist_ok=True)
            self.recordings = Recordings(self.store, files)
            self.addAsyncCleanup(self.rested)
        self.desk = Desk(
            self.numbers,
            self.home,
            self.longest_s,
            "agent",
            self.socket,
            self.others,
            [
                Rights(
                    name,
                    name in self.takers,
                    self.dialers.get(name, "none"),
                    records.get(name, "off"),
                )
                for name in TOKENS
            ],
            self.longest_taken_s,
            run=self.run,
            dials=self.dials,
            holds=Holds(self.store),
            dials_per_day=self.dials_per_day,
            never_dial=self.never_dial,
            recordings=self.recordings,
            keep_s=self.keep_s,
            clock=lambda: self.today,
        )
        self.gateway = contextlib.AsyncExitStack()
        self.addAsyncCleanup(self.gateway.aclose)
        port = await self.gateway.enter_async_context(
            listening(Api(self.desk, CLIENTS), ("127.0.0.1", 0))
        )
        self.url = f"http://127.0.0.1:{port}"

    async def rested(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.desk.rest(), WAIT)

    async def client(self, name: str) -> Client:
        session = ClientSession(headers={"Authorization": f"Bearer {TOKENS[name]}"})
        self.addAsyncCleanup(session.close)
        return Client(self, name, session)

    async def hangs_up(self, phone: Phone, call: str = "c7") -> None:
        request = await self.asked(phone, "end", call)
        phone.send(type="result", id=request["id"], outcome="executed")
        phone.call(call, "ended", NUMBER, cause="host", ms=9)

    async def starts_again(self) -> None:
        await self.stop()
        await self.gateway.aclose()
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

    async def loses_the_owner(self) -> None:
        self.lose_the_owner()
        async with asyncio.timeout(WAIT):
            while self.desk._owner is not None:
                await asyncio.sleep(0.005)

    def the_owner_learns_late_that_a_connection_ended(self) -> None:
        serve, told = owner_socket._serve, asyncio.Event()
        self.addCleanup(told.set)

        class Late:
            def __init__(self, reader: asyncio.StreamReader) -> None:
                self.reader = reader

            async def readline(self) -> bytes:
                line = await self.reader.readline()
                if not line:
                    await told.wait()
                return line

            async def readexactly(self, size: int) -> bytes:
                try:
                    return await self.reader.readexactly(size)
                except (asyncio.IncompleteReadError, OSError):
                    await told.wait()
                    raise

        async def serves(owner: Any, connected: Any, reader: Any, writer: Any) -> None:
            await serve(owner, connected, Late(reader), writer)

        self.enterContext(mock.patch.object(owner_socket, "_serve", serves))

    async def follow(self, client: Client) -> Events:
        response = await client.session.get(f"{self.url}/v1/events")
        self.addCleanup(response.close)
        self.assertEqual(response.status, 200)
        events = Events(client, response)
        await events.begin()
        return events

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
        answering = asyncio.create_task(self.first.answer())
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
        await self.welcomed(ws)
        start = await self.told(ws)
        left = start.get("seconds_left")
        self.assertEqual(start, {"type": "start", "rate": RATE, "seconds_left": left})
        self.assertIs(type(left), int)
        self.assertEqual(await self.told(ws), b"\x01\x00")
        return left

    async def answered(
        self,
        phone: Phone,
        client: Client | None = None,
        key: str | None = None,
        id: str = "c7",
    ) -> str:
        answering = asyncio.create_task((client or self.first).answer(id, key))
        request = await self.asked(phone, "answer", id)
        phone.send(type="result", id=request["id"], outcome="executed")
        status, shown = await answering
        self.assertEqual((status, shown["held_by"]), (200, "you"))
        phone.call(id, "active", NUMBER)
        async with asyncio.timeout(WAIT):
            while (await self.first.show(id))[1]["state"] != "active":
                await asyncio.sleep(0.005)
        return shown["hold"]

    async def welcomed(self, ws: ClientWebSocketResponse) -> dict[str, Any]:
        told = await self.told(ws)
        self.assertEqual(told["type"], "held")
        return told["call"]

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
                told = json.loads(message.data)
                if not contract.listed(told, "to_client"):
                    self.seen.wrong.append(f"no message of the contract: {told}")
                self.seen.add(self.holders.get(ws, ""), told)
                return told
            case WSMsgType.BINARY:
                return message.data
            case _:
                return (ws.close_code, message.extra)

    async def closing(self, ws: ClientWebSocketResponse) -> Any:
        while isinstance(told := await self.told(ws), (bytes, dict)):
            pass
        return told

    async def hears(self, ws: ClientWebSocketResponse) -> tuple[bytes, Any]:
        heard = b""
        while not isinstance(told := await self.told(ws), tuple):
            if isinstance(told, bytes):
                heard += told
        return heard, told

    async def ends(self, phone: Phone, events: Events, why: str) -> None:
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual((await events.until("ended"))["why"], why)


class Timed(Service):
    loop_factory = Clock
    reopen_s = desk_module.REOPEN_S

    async def up(self) -> Phone:
        phone = await super().up()
        beating = asyncio.create_task(self.beat(phone))
        self.addCleanup(beating.cancel)
        return phone

    async def beat(self, phone: Phone) -> None:
        while True:
            phone.send(type="pong")
            await asyncio.sleep(1)

    def now(self) -> float:
        return asyncio.get_running_loop().time()
