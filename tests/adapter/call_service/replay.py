import asyncio
import contextlib
import contextvars
import copy
import json
import math
import os
import selectors
import tempfile
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Coroutine
from concurrent.futures import Executor
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    TCPConnector,
    WSMsgType,
)
from bench import CLIENTS, DIALS, NUMBER, TOKENS
from fakecompanion import Phone, described
from fakelink import FakeLink
from itf import Step
from test_call_audio import Linked

from puppetroid import audio as owner_audio
from puppetroid import companion
from puppetroid.adapter import Connection, calls, connect
from puppetroid.adapter.call_service import api
from puppetroid.adapter.call_service import desk as desk_module
from puppetroid.adapter.call_service.api import Api, listening
from puppetroid.adapter.call_service.desk import Client, Desk
from puppetroid.adapter.call_service.dials import Dials
from puppetroid.adapter.call_service.numbers import Numbers

CONTRACT = Path(__file__).resolve().parents[3] / "contract/public/calls-api.json"
REOPEN_S = json.loads(CONTRACT.read_text())["limits"]["reopen_seconds"]["value"]
CALL = "c7"
REPLACED = 4001
TAKEN = 4005
NOBODY = "nobody"
NAMES = ("first", "second", "third")
TAKERS = frozenset({"second", "third"})
DIALERS = frozenset({"first", "third"})
KEY = "the call"
NEVER_S = 86400
OURS: dict[str, Any] = copy.deepcopy(DIALS)
OURS["devices"]["phone"]["dial"] = {"ring": NEVER_S, "longest": NEVER_S}
LONGEST_S = 60.0
LONGEST_TAKEN_S = 600.0
RETRY_S = 0.02
TICK_S = 0.03
EDGE_S = 0.01
EARLY_S = 0.5
STOP_S = 0.1
LAG_S = 0.0002
UPGRADE = {
    "Connection": "Upgrade",
    "Upgrade": "websocket",
    "Sec-WebSocket-Version": "13",
    "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA==",
}
SERVICE: contextvars.ContextVar[int] = contextvars.ContextVar("service", default=0)

type World = dict[str, Any]
type Play = Callable[["Replay", World, World, str], Awaitable[None]]


class Gap(Exception):
    pass


class Hands(selectors.DefaultSelector):
    def __init__(self) -> None:
        super().__init__()
        self.passed = 0.0
        self.threads = 0
        self.until = math.inf
        self.still: list[asyncio.Future[None]] = []

    def select(
        self, timeout: float | None = None
    ) -> list[tuple[selectors.SelectorKey, int]]:
        ready = super().select(0)
        if ready or timeout == 0:
            return ready
        if self.threads or (timeout is None and self.until == math.inf):
            return super().select(None)
        spent = time.perf_counter() + LAG_S
        while time.perf_counter() < spent:
            os.sched_yield()
            if ready := super().select(0):
                return ready
        if timeout is not None and self.passed + timeout <= self.until + 1e-9:
            self.passed += timeout
            return []
        if not self.still:
            raise RuntimeError("the replay waits for what does not come")
        for future in self.still:
            if not future.done():
                future.set_result(None)
        self.still.clear()
        return []


class Clock(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.hands = Hands()
        super().__init__(self.hands)

    def time(self) -> float:
        return self.hands.passed

    def run_in_executor[T](
        self, executor: Executor | None, func: Callable[..., T], *args: Any
    ) -> asyncio.Future[T]:
        self.hands.threads += 1
        future = super().run_in_executor(executor, func, *args)
        future.add_done_callback(self._returned)
        return future

    def _returned(self, future: asyncio.Future[Any]) -> None:
        self.hands.threads -= 1


@dataclass(eq=False)
class Passage:
    op: str
    ref: str | None
    held: bool
    go: asyncio.Event = field(default_factory=asyncio.Event)
    outcome: Any = None


@dataclass(eq=False)
class Gate:
    op: str
    real: Callable[..., Awaitable[Any]]
    waiting: list[Passage]

    async def __call__(self, connection: Connection, call: str, **given: Any) -> Any:
        passage = Passage(self.op, given.get("ref"), given.get("held", False))
        self.waiting.append(passage)
        try:
            await passage.go.wait()
        finally:
            self.waiting.remove(passage)
        passage.outcome = await self.real(connection, call, **given)
        return passage.outcome


async def held(passage: Passage, waiting: list[Passage]) -> None:
    waiting.append(passage)
    try:
        await passage.go.wait()
    finally:
        waiting.remove(passage)
    if passage.held:
        raise ConnectionError("the owner was lost before it told of this")


@dataclass(eq=False)
class Withheld:
    real: Callable[[Connection], Awaitable[calls.AnyEvent]]
    waiting: list[Passage]
    flying: Callable[[], bool]

    async def __call__(self, connection: Connection) -> calls.AnyEvent:
        event = await self.real(connection)
        if isinstance(event, calls.Ended | calls.DialedEnded):
            await held(Passage("event", None, False), self.waiting)
        elif isinstance(event, calls.Dialing) and self.flying():
            await held(Passage("dialing", None, False), self.waiting)
        return event


@dataclass(eq=False)
class Answered:
    real: Callable[..., Awaitable[calls.Dialed | calls.Failed | calls.Unknown]]
    waiting: list[Passage]

    async def __call__(
        self, connection: Connection, number: str, request: str, **given: Any
    ) -> calls.Dialed | calls.Failed | calls.Unknown:
        outcome = await self.real(connection, number, request, **given)
        if not isinstance(outcome, calls.Unknown):
            await held(Passage("dialed", given.get("ref"), False), self.waiting)
        return outcome


@dataclass(eq=False)
class Socket:
    client: str
    opening: asyncio.Task[ClientWebSocketResponse]
    ws: ClientWebSocketResponse | None = None
    heard: list[bytes] = field(default_factory=list)
    told: list[Any] = field(default_factory=list)
    closed: tuple[int | None, str] | None = None
    closed_at: float = 0.0
    refused: int | None = None

    @property
    def pending(self) -> bool:
        return not self.opening.done()

    @property
    def open(self) -> bool:
        return self.ws is not None and self.closed is None

    async def read(self) -> None:
        assert self.ws is not None
        while True:
            message = await self.ws.receive()
            if message.type is WSMsgType.BINARY:
                self.heard.append(message.data)
            elif message.type is WSMsgType.TEXT:
                self.told.append(json.loads(message.data))
            else:
                self.closed = (self.ws.close_code, str(message.extra or ""))
                self.closed_at = asyncio.get_running_loop().time()
                return


class Replay(Linked):
    loop_factory = Clock
    config = OURS
    plays: ClassVar[dict[str, Play]] = {}
    played: ClassVar[Counter[str]] = Counter()
    cuts: ClassVar[Counter[str]] = Counter()
    whole: ClassVar[int] = 0

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        loop = asyncio.get_running_loop()
        assert isinstance(loop, Clock)
        self.hands = loop.hands
        self.enterContext(mock.patch.object(desk_module, "RETRY_S", RETRY_S))
        self.enterContext(mock.patch.object(api, "STOP_S", STOP_S))
        self.enterContext(self.assertLogs(level="INFO"))
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.away = self.socket.with_name("away.sock")
        self.links: list[Connection] = []
        self.enterContext(mock.patch.object(desk_module, "connect", self.linking))
        self.passages: list[Passage] = []
        for op in ("end", "audio"):
            gate = Gate(op, getattr(calls, op), self.passages)
            self.enterContext(mock.patch.object(calls, op, gate))
        withheld = Withheld(calls.any_event, self.passages, lambda: self.flying)
        self.enterContext(mock.patch.object(calls, "any_event", withheld))
        answered = Answered(calls.dial, self.passages)
        self.enterContext(mock.patch.object(calls, "dial", answered))
        self.flying = False
        self.dialed_at = 0.0
        self.asked_to_dial: dict[str, Any] = {}
        self.refused = 0
        self.sessions = {name: self.session(name) for name in NAMES}
        self.sockets: list[Socket] = []
        self.posts: dict[str, asyncio.Task[tuple[int, Any]]] = {}
        self.requests: list[dict[str, Any]] = []
        self.rang = self.shown = "ringing"
        self.took = False
        self.known = True
        self.marks = 0
        self.lives = 0
        self.port = 0
        self.answered_at = self.vacant_at = self.lone_at = self.left_at = 0.0
        self.asked_at = self.counted_at = 0.0
        self.counts = False
        self.tasks: list[asyncio.Task[Any]] = []
        self.requested: Passage | None = None
        self.ender = NOBODY
        self.addAsyncCleanup(self.clean)

    def session(self, name: str) -> ClientSession:
        session = ClientSession(
            headers={"Authorization": f"Bearer {TOKENS[name]}"},
            connector=TCPConnector(force_close=True),
            timeout=ClientTimeout(total=None),
        )
        self.addAsyncCleanup(session.close)
        return session

    async def linking(self, adapter: str, path: Path) -> Connection:
        connection = await connect(adapter, path)
        self.links.append(connection)
        return connection

    async def clean(self) -> None:
        self.hands.until = math.inf
        for passage in self.passages:
            passage.go.set()
        for socket in self.sockets:
            if socket.ws is not None:
                await socket.ws.close()
        await self.die()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def now(self) -> float:
        return self.hands.passed

    def start[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self.tasks.append(task)
        return task

    async def still(self) -> None:
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.hands.still.append(future)
        await future

    async def until(self, when: float) -> None:
        if when > self.now():
            self.hands.until = when
            asyncio.get_running_loop().call_at(when, lambda: None)
        await self.still()

    async def serve(self) -> None:
        self.lives += 1
        context = contextvars.copy_context()
        context.run(SERVICE.set, self.lives)
        await asyncio.get_running_loop().create_task(self.begin(), context=context)

    async def begin(self) -> None:
        self.numbers = Numbers(self.state / "state.db")
        self.dials = Dials(self.state / "state.db")
        service = Desk(
            self.numbers,
            "+1",
            LONGEST_S,
            "agent",
            self.socket,
            "ring",
            [
                Client(name, name in TAKERS, "any" if name in DIALERS else "none")
                for name in NAMES
            ],
            LONGEST_TAKEN_S,
            dials=self.dials,
        )
        self.door = contextlib.AsyncExitStack()
        self.port = await self.door.enter_async_context(
            listening(Api(service, CLIENTS), ("127.0.0.1", self.port))
        )
        self.url = f"http://127.0.0.1:{self.port}"
        self.following = asyncio.create_task(service.run())

    async def die(self) -> None:
        if not self.lives:
            return
        mine = [
            task
            for task in asyncio.all_tasks()
            if task.get_context().get(SERVICE) == self.lives
        ]
        self.lives = -self.lives
        closing = asyncio.create_task(self.door.aclose())
        for task in mine:
            task.cancel()
        await asyncio.gather(*mine, closing, return_exceptions=True)
        self.numbers.close()
        self.dials.close()
        self.lives = 0

    async def ask(self, client: str, method: str, path: str) -> tuple[int, Any]:
        url = f"{self.url}/v1/calls/{CALL}{path}"
        try:
            async with self.sessions[client].request(method, url) as response:
                return response.status, await response.json()
        except ClientConnectionError:
            return 0, None

    async def place(self, client: str, key: str) -> tuple[int, Any]:
        body = {"number": NUMBER, "client_key": key}
        try:
            async with self.sessions[client].post(
                f"{self.url}/v1/dials", json=body
            ) as response:
                return response.status, await response.json()
        except ClientConnectionError:
            return 0, None

    def tells(self, state: str, **said: Any) -> None:
        if self.asked_to_dial:
            said |= {"dialed": True, "request": self.asked_to_dial["request"]}
        self.phone.call(CALL, state, NUMBER, **said)

    def strays(self, world: World) -> bool:
        return (
            world["running"]
            and world["owner"]
            and world["seen"] == "over"
            and world["dialer"] != NOBODY
            and world["dial"] != "Sent"
            and world["phase"] in ("Dialing", "Active")
        )

    async def refusal(self, client: str, query: str) -> tuple[int, Any]:
        url = f"{self.url}/v1/calls/{CALL}/audio{query}"
        async with self.sessions[client].get(url, headers=UPGRADE) as response:
            if response.status == 101:
                return 101, None
            return response.status, await response.json()

    async def done[T](self, task: asyncio.Task[T], what: str) -> T:
        await self.still()
        self.assertTrue(task.done(), f"{what} got no answer")
        return task.result()

    async def listen(self, phone: Phone) -> None:
        while line := await phone.reader.readline():
            message = json.loads(line)
            if message != {"type": "ping"}:
                self.requests.append(message)

    async def beat(self, phone: Phone, link: FakeLink) -> None:
        while True:
            phone.send(type="pong")
            await link.exchange(b"\0\0")
            await asyncio.sleep(1)

    async def ring(self, rings: bool) -> None:
        owner = Numbers(self.state / "state.db")
        owner.allow(NUMBER)
        owner.close()
        self.phone = await self.up()
        self.wire = await self.sounding()
        await self.serve()
        if rings:
            self.phone.call(CALL, "ringing", NUMBER)
        else:
            self.rang, self.known = "absent", False
        while rings and (await self.ask("first", "GET", ""))[0] != 200:
            await asyncio.sleep(0.005)
        while not rings and not self.links:
            await asyncio.sleep(0.005)
        self.hands.until = self.now()
        self.start(self.listen(self.phone))
        self.start(self.beat(self.phone, self.wire))
        await self.still()

    def socket_of(self, client: str, kind: str) -> Socket | None:
        found = [
            socket
            for socket in self.sockets
            if socket.client == client and getattr(socket, kind)
        ]
        return found[-1] if found else None

    def wanted(self, op: str, **said: Any) -> list[Passage]:
        return [
            passage
            for passage in self.passages
            if passage.op == op
            and not passage.go.is_set()
            and all(getattr(passage, name) == value for name, value in said.items())
        ]

    def ends_asked(self) -> list[dict[str, Any]]:
        return [message for message in self.requests if message["type"] == "end"]

    def replies(self, request: dict[str, Any], outcome: str, reason: str = "") -> None:
        self.requests.remove(request)
        said = {"reason": reason} if reason else {}
        self.phone.send(type="result", id=request["id"], outcome=outcome, **said)

    async def hangs_up(self) -> None:
        requests = self.ends_asked()
        self.assertTrue(requests, "the phone was not asked to end the call")
        for request in requests:
            self.replies(request, "executed")
        await self.over("host")

    async def over(self, cause: str) -> None:
        self.shown, self.rang = self.rang, "ended"
        self.counts = False
        self.tells("ended", cause=cause, ms=900)
        await self.still()
        for passage in self.wanted("end"):
            passage.go.set()
        await self.still()

    def limit(self, world: World) -> float:
        longest = LONGEST_TAKEN_S if world["moved"] else LONGEST_S
        return self.answered_at + longest

    def due(self, world: World) -> dict[str, float]:
        due = {}
        counting = world["seen"] == "on" and world["ending"] == "no"
        if counting and world["vacant"]:
            due["NobodyCame"] = self.vacant_at + REOPEN_S
        if counting and world["timed"]:
            due["TimeIsUp"] = self.limit(world)
        if self.lone(world):
            due["OwnerEnds"] = self.lone_at + owner_audio.UNATTENDED
        if self.flying and world["order"] == "Given":
            due["DialResultNeverComes"] = self.dialed_at + companion.DIAL_WAIT
        return due

    def lone(self, world: World) -> bool:
        return self.rang == "active" and self.counts and world["audio"] == NOBODY

    async def arrives(self, passage: Passage | None) -> None:
        waiting = self.wanted("end")
        if passage is not None:
            waiting = waiting[: waiting.index(passage)]
        for earlier in waiting:
            earlier.go.set()
        if passage is not None:
            passage.go.set()
        await self.still()
        refused = calls.Failed("not_holder")
        if any(earlier.outcome == refused for earlier in waiting):
            raise Gap("race: the requests of one connection arrive in their order")

    async def passes(self, world: World, when: float, action: str = "") -> None:
        for name, at in self.due(world).items():
            if name != action and at <= when + EDGE_S:
                raise Gap(f"time order: {name} is due before {action or 'the step'}")
        if world["next"] != NOBODY and when > self.now() + TICK_S + EDGE_S:
            raise Gap("race: a websocket that is replaced is closed at once")
        wanted = self.wanted("end")
        await self.until(when)
        if self.calm(world) and action not in ("NobodyCame", "TimeIsUp"):
            self.assertEqual(
                self.wanted("end"),
                wanted,
                f"{action or 'the step'}: the service asks to end a call that nothing ends",
            )

    def calm(self, world: World) -> bool:
        idle = world["ending"] == "no" and not world["orphan"]
        idle = idle and not self.strays(world)
        return idle and world["asked"] == "nothing" and world["phase"] != "Ended"

    def follow(self, before: World, after: World, action: str) -> None:
        if after["timed"] and not before["timed"]:
            self.answered_at = self.counted_at or self.now()
        if after["vacant"] and not before["vacant"]:
            closed = action == "WebsocketCloses" and self.left_at
            self.vacant_at = closed or self.counted_at or self.now()
        self.counted_at = 0.0
        if self.lone(after) and not self.was_lone:
            self.lone_at = self.now()
        self.was_lone = self.lone(after)
        self.left_at = 0.0
        if after["running"] and after["seen"] == "on":
            self.known = True

    async def follows(self, steps: list[Step]) -> str | None:
        self.assertEqual(steps[0].did, "Began")
        await self.ring(steps[0].state["phase"] == "Ringing")
        self.was_lone = False
        await self.compare(steps[0].state, "Began")
        for at, (last, step) in enumerate(pairwise(steps), 1):
            before, after = last.state, step.state
            if step.did not in self.plays:
                self.fail(f"the driver does not know the action {step.did}")
            where = f"step {at} {step.did}"
            try:
                await self.plays[step.did](self, before, after, step.by)
                self.follow(before, after, step.did)
                await self.passes(after, self.now() + TICK_S)
                await self.compare(after, where)
            except Gap as cut:
                Replay.cuts[str(cut)] += 1
                return f"{where}: {cut}"
            except AssertionError as error:
                error.add_note(f"at {where}")
                raise
            Replay.played[step.did] += 1
        Replay.whole += 1
        return None

    async def compare(self, world: World, where: str) -> None:
        if not world["running"]:
            status, _ = await self.done(self.start(self.ask("first", "GET", "")), where)
            self.assertEqual(status, 0, f"{where}: a service that died answers")
            return
        shown = {name: self.start(self.ask(name, "GET", "")) for name in NAMES}
        await self.still()
        for name, asking in shown.items():
            self.assertIn(
                self.view(world, *asking.result()),
                self.expected(world, name),
                f"{where}: what {name} is shown",
            )
        await self.hears(world, where)
        if self.calm(world):
            self.assertEqual(
                [(p.ref, p.held) for p in self.wanted("end")],
                [],
                f"{where}: the service asks to end a call that nothing ends",
            )

    def view(self, world: World, status: int, call: Any) -> tuple[str, str | None]:
        if status != 200:
            return str(status), None
        if world["seen"] == "over":
            return call["state"], None
        return call["state"], call["held_by"]

    def expected(self, world: World, name: str) -> list[tuple[str, str | None]]:
        if not self.known:
            return [("404", None)]
        if world["seen"] == "over":
            return [("ended", None)] + [("404", None)] * (not world["allowed"])
        if world["holder"] == NOBODY and not world["allowed"]:
            return [("404", None)]
        state = world["phase"].lower() if world["phase"] != "Ended" else self.shown
        return [(state, self.held_by(world, name))]

    def held_by(self, world: World, name: str) -> str | None:
        if world["holder"] == NOBODY:
            return None
        return "you" if world["holder"] == name else "another"

    async def hears(self, world: World, where: str) -> None:
        self.marks += 1
        mark = bytes([1 + self.marks % 250, 1 + self.marks // 250])
        await self.wire.exchange(mark)
        await self.still()
        heard = {s.client for s in self.sockets if mark in s.heard}
        audio = world["audio"]
        self.assertLessEqual(heard, {audio}, f"{where}: who hears the other party")
        sure = (
            world["seen"] == "on"
            and world["phase"] == "Active"
            and world["taken"]
            and world["request"] == "none"
            and not world["unsure"]
            and world["next"] == NOBODY
            and audio != NOBODY
        )
        if sure:
            self.assertEqual(heard, {audio}, f"{where}: who hears the other party")
        if world["seen"] == "on" and world["next"] == NOBODY:
            opened = {s.client for s in self.sockets if s.open}
            self.assertLessEqual(
                opened, {world["seat"]}, f"{where}: whose websocket is open"
            )
            if audio != NOBODY:
                self.assertEqual(opened, {audio}, f"{where}: whose websocket is open")


def play(did: str) -> Callable[[Play], Play]:
    def known(function: Play) -> Play:
        Replay.plays[did] = function
        return function

    return known


@play("Answer")
async def answer(self: Replay, before: World, after: World, client: str) -> None:
    await self.arrives(None)
    self.asked_at = self.now()
    self.posts[client] = self.start(self.ask(client, "POST", "/answer"))
    await self.still()
    if self.posts[client].done():
        self.fail(
            f"the answer came before the phone decided: {self.posts[client].result()}"
        )
    asked = [message["type"] for message in self.requests]
    self.assertEqual(asked.count("answer"), 1, "the phone was not asked to answer")


def replaced(before: World) -> None:
    if before["next"] != NOBODY:
        raise Gap("race: a websocket that is replaced is closed at once")


def answer_asked(self: Replay) -> dict[str, Any]:
    (request,) = [message for message in self.requests if message["type"] == "answer"]
    return request


@play("PhoneDecides")
async def phoneDecides(self: Replay, before: World, after: World, client: str) -> None:
    answer_asked(self)
    self.took = self.rang == "ringing"
    self.assertEqual(after["request"], "taken" if self.took else "refused")


@play("ResultArrives")
async def resultArrives(self: Replay, before: World, after: World, client: str) -> None:
    replaced(before)
    self.counts = self.took
    if self.took:
        self.replies(answer_asked(self), "executed")
    else:
        self.replies(answer_asked(self), "failed", "not ringing")
    status, call = await self.done(self.posts[before["holder"]], "the answer")
    if self.took:
        self.assertEqual((status, call["held_by"]), (200, "you"))
    else:
        self.assertGreaterEqual(status, 400)


@play("ResultNeverComes")
async def resultNeverComes(
    self: Replay, before: World, after: World, client: str
) -> None:
    replaced(before)
    self.requests.remove(answer_asked(self))
    self.counted_at = self.asked_at + companion.REPLY_TIMEOUT
    await self.passes(before, self.counted_at + EDGE_S, "ResultNeverComes")
    self.counts = True
    status, _ = await self.done(self.posts[before["holder"]], "the answer")
    self.assertEqual(status, 504)


@play("BecomesActive")
async def becomesActive(self: Replay, before: World, after: World, client: str) -> None:
    self.rang = "active"
    self.tells("active")
    await self.still()


async def opens(self: Replay, before: World, client: str, query: str) -> None:
    url = f"{self.url}/v1/calls/{CALL}/audio{query}"
    socket = Socket(client, self.start(self.sessions[client].ws_connect(url)))
    self.sockets.append(socket)
    await self.still()
    settle_sockets(self)
    self.assertIsNone(socket.refused, f"the service let {client} have no websocket")
    self.assertTrue(socket.pending, "the websocket opened before its audio")
    if before["seat"] == NOBODY:
        self.assertEqual(
            [passage.ref for passage in self.wanted("audio")], [f"client:{client}"]
        )


@play("Connect")
async def connect_(self: Replay, before: World, after: World, client: str) -> None:
    await opens(self, before, client, "")


@play("Take")
async def take(self: Replay, before: World, after: World, client: str) -> None:
    await opens(self, before, client, "?take=true")


@play("AudioOpens")
async def audioOpens(self: Replay, before: World, after: World, client: str) -> None:
    socket = self.socket_of(before["seat"], "pending")
    passages = self.wanted("audio", ref=f"client:{before['seat']}")
    self.assertTrue(socket and passages, "the service does not open the audio")
    assert socket is not None
    passages[0].go.set()
    socket.ws = await self.done(socket.opening, "the websocket")
    self.start(socket.read())
    await self.still()


async def fails(self: Replay, passage: Passage) -> None:
    there = self.socket.exists()
    if there:
        self.socket.rename(self.away)
    passage.go.set()
    await self.still()
    if there:
        self.away.rename(self.socket)


def settle_sockets(self: Replay) -> None:
    for socket in self.sockets:
        if socket.ws is None and socket.opening.cancelled():
            socket.refused = 0
        if socket.ws is None and socket.opening.done() and socket.refused is None:
            error = socket.opening.exception()
            self.assertIsInstance(error, ClientError)
            socket.refused = getattr(error, "status", 0)


@play("WebsocketCloses")
async def websocketCloses(
    self: Replay, before: World, after: World, client: str
) -> None:
    seat = self.socket_of(before["seat"], "open")
    gone = self.socket_of(before["seat"], "closed")
    self.left_at = gone.closed_at if gone else self.now()
    if before["next"] != NOBODY and (seat or gone):
        self.assertIsNone(seat, "the service left a websocket open that was replaced")
        assert gone is not None and gone.closed is not None
        taken = before["moved"] or before["next"] != before["seat"]
        codes = (REPLACED, TAKEN) if taken else (REPLACED,)
        self.assertIn(gone.closed[0], codes, "how the replaced websocket closed")
    if seat is not None:
        assert seat.ws is not None
        self.start(seat.ws.close())
        await self.still()
        self.assertIsNotNone(seat.closed, "the websocket did not close")
        self.left_at = self.now()
    promoted = self.socket_of(after["seat"], "pending")
    while True:
        waiting = [socket for socket in self.sockets if socket.pending]
        passages = self.wanted("audio")
        if not passages or (waiting and waiting[0] is promoted):
            break
        await fails(self, passages[0])
    settle_sockets(self)
    waiting = [socket for socket in self.sockets if socket.pending]
    self.assertEqual(waiting, [promoted] if promoted else [], "who waits for the audio")
    if promoted is not None:
        self.assertEqual(
            [passage.ref for passage in self.wanted("audio")],
            [f"client:{promoted.client}"],
        )


def spoken(self: Replay, before: World) -> Socket:
    replaced(before)
    socket = self.socket_of(before["seat"], "open")
    if socket is None:
        raise Gap("race: a websocket opens only with its audio")
    return socket


@play("EndOverTheWebsocket")
async def endOverTheWebsocket(
    self: Replay, before: World, after: World, client: str
) -> None:
    socket = spoken(self, before)
    assert socket.ws is not None
    await socket.ws.send_json({"type": "end"})
    await self.still()
    if before["request"] == "none":
        ref = f"client:{before['seat']}"
        self.assertTrue(
            self.wanted("end", ref=ref, held=True), "the service does not ask to end"
        )


@play("EndOverTheWebsocketIsIgnored")
async def endOverTheWebsocketIsIgnored(
    self: Replay, before: World, after: World, client: str
) -> None:
    socket = spoken(self, before)
    assert socket.ws is not None
    wanted = self.wanted("end")
    await socket.ws.send_json({"type": "end"})
    await self.still()
    self.assertEqual(self.wanted("end"), wanted, "an end that is not allowed was asked")


@play("EndByRequest")
async def endByRequest(self: Replay, before: World, after: World, client: str) -> None:
    wanted = self.wanted("end")
    self.posts[client] = self.start(self.ask(client, "POST", "/end"))
    self.ender = client
    await self.still()
    new = [passage for passage in self.wanted("end") if passage not in wanted]
    self.assertEqual(
        [(passage.ref, passage.held) for passage in new],
        [(f"client:{client}", after["asked"] == "an end")],
        "the end that the service passes on",
    )
    (self.requested,) = new


async def request_goes(self: Replay) -> bool:
    passed = self.requested is not None and not self.requested.go.is_set()
    if passed:
        await self.arrives(self.requested)
    return passed


@play("RequestEndsTheCall")
async def requestEndsTheCall(
    self: Replay, before: World, after: World, client: str
) -> None:
    passed = await request_goes(self)
    counted = before["holder"] == NOBODY and (before["taken"] or before["unsure"])
    declined = [bool(request.get("decline")) for request in self.ends_asked()]
    self.assertEqual(declined[-1:], [before["asked"] == "a decline" and not counted])
    await self.hangs_up()
    if passed:
        status, _ = await self.done(self.posts[self.ender], "the end")
        self.assertEqual(status, 200)


@play("RequestHasNoEffect")
async def requestHasNoEffect(
    self: Replay, before: World, after: World, client: str
) -> None:
    passed = await request_goes(self)
    for request in self.ends_asked():
        late = request.get("decline") and self.rang != "ringing"
        self.replies(request, "failed", "not ringing" if late else "no effect")
    if passed:
        status, _ = await self.done(self.posts[self.ender], "the end")
        self.assertGreaterEqual(status, 400)
    await self.still()


async def lapses(self: Replay, before: World, action: str, when: float) -> None:
    wanted = self.wanted("end")
    await self.passes(before, when - EDGE_S, action)
    self.assertEqual(
        self.wanted("end"), wanted, f"{action}: the service asks too early"
    )
    await self.passes(before, when + EDGE_S, action)
    if before["request"] == "none":
        self.assertTrue(
            self.wanted("end", ref=None, held=True),
            f"{action}: the service does not ask to end the call",
        )


@play("NobodyCame")
async def nobodyCame(self: Replay, before: World, after: World, client: str) -> None:
    await lapses(self, before, "NobodyCame", self.vacant_at + REOPEN_S)


@play("TimePasses")
async def timePasses(self: Replay, before: World, after: World, client: str) -> None:
    almost = self.limit(before) - EARLY_S
    self.assertLess(self.now(), almost, "the time of the call is over already")
    await self.passes(before, almost, "TimePasses")


@play("TimeIsUp")
async def timeIsUp(self: Replay, before: World, after: World, client: str) -> None:
    await lapses(self, before, "TimeIsUp", self.limit(before))


async def asks(self: Replay) -> Passage:
    passages = [
        passage
        for passage in self.wanted("end", held=True)
        if passage is not self.requested
    ]
    self.assertTrue(passages, "the service does not ask to end the call")
    return passages[0]


@play("EndWorks")
async def endWorks(self: Replay, before: World, after: World, client: str) -> None:
    await self.arrives(await asks(self))
    await self.hangs_up()


@play("EndHasNoEffect")
async def endHasNoEffect(
    self: Replay, before: World, after: World, client: str
) -> None:
    await self.arrives(await asks(self))
    for request in self.ends_asked():
        self.replies(request, "failed", "no effect")
    await self.still()


@play("OwnerRefusesTheEnd")
async def ownerRefusesTheEnd(
    self: Replay, before: World, after: World, client: str
) -> None:
    replaced(before)
    asked, passage = len(self.requests), await asks(self)
    await self.arrives(passage)
    self.assertEqual(passage.outcome, calls.Failed("not_holder"))
    self.assertEqual(
        len(self.requests), asked, "the owner asked the phone to end a call of a person"
    )


@play("PhoneSaysWhoAnswered")
async def phoneSaysWhoAnswered(
    self: Replay, before: World, after: World, client: str
) -> None:
    if self.rang == "ended":
        self.phone.calls()
    else:
        self.phone.calls(described(CALL, self.rang, NUMBER, answered=self.took))
    self.counts = self.took
    await self.still()


@play("OtherPartyEnds")
async def otherPartyEnds(
    self: Replay, before: World, after: World, client: str
) -> None:
    await self.over("remote")


@play("OwnerEnds")
async def ownerEnds(self: Replay, before: World, after: World, client: str) -> None:
    await self.passes(
        before, self.lone_at + owner_audio.UNATTENDED + EDGE_S, "OwnerEnds"
    )
    await self.hangs_up()


def flush(self: Replay) -> None:
    for passage in self.wanted("end"):
        passage.go.set()


@play("EndIsTold")
async def endIsTold(self: Replay, before: World, after: World, client: str) -> None:
    (event,) = self.wanted("event")
    event.go.set()
    await self.still()


def forsaken(before: World) -> World:
    return before | {"seen": "over", "next": NOBODY}


async def answer_is_lost(self: Replay, before: World, action: str) -> None:
    if before["request"] != "none":
        self.requests.remove(answer_asked(self))
        lost = self.asked_at + companion.REPLY_TIMEOUT + EDGE_S
        await self.passes(forsaken(before), lost, action)
        self.counts = self.rang != "ended"


@play("OwnerIsLost")
async def ownerIsLost(self: Replay, before: World, after: World, client: str) -> None:
    if before["asked"] != "nothing":
        await request_goes(self)
    self.socket.rename(self.away)
    self.flying = False
    for op in ("event", "dialing", "dialed"):
        for passage in self.wanted(op):
            passage.held = True
            passage.go.set()
    for link in self.links:
        await link.close()
    self.links.clear()
    await self.still()
    flush(self)
    await self.still()
    await answer_is_lost(self, before, "OwnerIsLost")


@play("OwnerIsBack")
async def ownerIsBack(self: Replay, before: World, after: World, client: str) -> None:
    replaced(before)
    self.away.rename(self.socket)
    back = before | {"owner": True}
    await self.passes(back, self.now() + 2 * RETRY_S, "OwnerIsBack")


@play("ServiceDies")
async def serviceDies(self: Replay, before: World, after: World, client: str) -> None:
    if before["asked"] != "nothing":
        await request_goes(self)
    if self.socket.exists():
        self.socket.rename(self.away)
    self.flying = False
    dying = self.start(self.die())
    await self.passes(forsaken(before), self.now() + 2 * STOP_S, "ServiceDies")
    self.assertTrue(dying.done(), "the service did not stop")
    self.links.clear()
    self.known = False
    await answer_is_lost(self, before, "ServiceDies")
    for socket in self.sockets:
        if socket.pending:
            socket.opening.cancel()
    await self.still()
    settle_sockets(self)


@play("ServiceStarts")
async def serviceStarts(self: Replay, before: World, after: World, client: str) -> None:
    await self.serve()
    await self.still()


@play("Deny")
async def deny(self: Replay, before: World, after: World, client: str) -> None:
    operator = Numbers(self.state / "state.db")
    operator.deny(NUMBER)
    operator.close()


async def unchanged(
    self: Replay, work: Coroutine[Any, Any, tuple[int, Any]], what: str
) -> tuple[int, Any]:
    passages, asked = list(self.passages), list(self.requests)
    status, body = await self.done(self.start(work), what)
    self.assertEqual(
        (self.passages, self.requests), (passages, asked), f"{what} reached the owner"
    )
    return status, body


@play("AnswerIsRefused")
async def answerIsRefused(
    self: Replay, before: World, after: World, client: str
) -> None:
    status, body = await unchanged(
        self, self.ask(client, "POST", "/answer"), "a refused answer"
    )
    self.assertGreaterEqual(status, 400, body)


@play("ConnectIsRefused")
async def connectIsRefused(
    self: Replay, before: World, after: World, client: str
) -> None:
    status, body = await unchanged(
        self, self.refusal(client, ""), "a refused websocket"
    )
    self.assertGreaterEqual(status, 400, body)


@play("TakeIsRefused")
async def takeIsRefused(self: Replay, before: World, after: World, client: str) -> None:
    status, body = await unchanged(
        self, self.refusal(client, "?take=true"), "a refused take"
    )
    self.assertGreaterEqual(status, 400, body)


@play("EndRequestIsRefused")
async def endRequestIsRefused(
    self: Replay, before: World, after: World, client: str
) -> None:
    status, body = await unchanged(
        self, self.ask(client, "POST", "/end"), "a refused end"
    )
    if status == 200:
        self.assertEqual(body["state"], "ended")
    else:
        self.assertGreaterEqual(status, 400, body)


@play("Dials")
async def dials(self: Replay, before: World, after: World, client: str) -> None:
    self.flying, self.dialed_at = True, self.now()
    self.posts[client] = self.start(self.place(client, KEY))
    await self.still()
    self.assertFalse(self.posts[client].done(), "the dial came back before the phone")
    asked = [message for message in self.requests if message["type"] == "dial"]
    self.assertEqual(len(asked), 1, "the phone was not asked to dial once")
    (self.asked_to_dial,) = asked


def phone_answers(self: Replay, outcome: str, **said: str) -> None:
    asked = self.asked_to_dial
    if asked in self.requests:
        self.requests.remove(asked)
        if self.now() < self.dialed_at + companion.DIAL_WAIT:
            self.phone.send(type="result", id=asked["id"], outcome=outcome, **said)


@play("PhoneDials")
async def phoneDials(self: Replay, before: World, after: World, client: str) -> None:
    phone_answers(self, "executed")
    self.rang, self.counts = "dialing", True
    self.tells("dialing")
    await self.still()


@play("PhoneRefusesTheDial")
async def phoneRefusesTheDial(
    self: Replay, before: World, after: World, client: str
) -> None:
    phone_answers(self, "failed", reason="refused by Android")
    await self.still()


@play("DialResultArrives")
async def dialResultArrives(
    self: Replay, before: World, after: World, client: str
) -> None:
    waiting = self.wanted("dialing") + self.wanted("dialed")
    self.assertTrue(waiting, "the owner said nothing of the dial")
    self.flying = False
    for passage in waiting:
        passage.go.set()
    status, dial = await self.done(self.posts[before["dialer"]], "the dial")
    placed = before["order"] == "Obeyed"
    self.assertEqual(
        (status, dial["state"], dial["call"]),
        (200, "placed", CALL) if placed else (200, "failed", None),
    )


@play("DialResultNeverComes")
async def dialResultNeverComes(
    self: Replay, before: World, after: World, client: str
) -> None:
    gone = self.dialed_at + companion.DIAL_WAIT + EDGE_S
    await self.passes(before, gone, "DialResultNeverComes")
    self.flying = False
    status, dial = await self.done(self.posts[before["dialer"]], "the dial")
    self.assertEqual((status, dial["state"]), (200, "unknown"))


@play("PickedUp")
async def pickedUp(self: Replay, before: World, after: World, client: str) -> None:
    self.rang = "active"
    self.tells("active")
    await self.still()


@play("DialIsRefused")
async def dialIsRefused(self: Replay, before: World, after: World, client: str) -> None:
    self.refused += 1
    status, body = await unchanged(
        self, self.place(client, f"another call {self.refused}"), "a refused dial"
    )
    self.assertGreaterEqual(status, 400, body)


@play("DialIsRepeated")
async def dialIsRepeated(
    self: Replay, before: World, after: World, client: str
) -> None:
    status, dial = await unchanged(self, self.place(client, KEY), "a repeated dial")
    self.assertEqual(
        (status, dial["id"], dial["state"]),
        (200, self.asked_to_dial["request"], before["dial"].lower()),
    )
