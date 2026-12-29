import asyncio
import contextlib
import contextvars
import copy
import json
import logging
import math
import random
import tempfile
from collections.abc import Callable, Coroutine, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlencode

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    TraceConfig,
    TraceRequestEndParams,
    UnixConnector,
    WSMsgType,
    WSServerHandshakeError,
)
from belief import (
    NOBODY,
    Ask,
    Belief,
    Book,
    Breach,
    Fact,
    Hold,
    Ledger,
    Look,
    Sight,
)
from belief import verdict as judged
from bench import CLIENTS, DIALS, NUMBER, TOKENS
from fakecompanion import Phone
from fakelink import FakeLink
from gates import Gates, Passage
from test_call_audio import Linked
from turning import Clock

from contract import CONTRACT, LIMITS
from puppetroid.adapter import Connection, calls, connect
from puppetroid.adapter.call_service import api
from puppetroid.adapter.call_service import desk as desk_module
from puppetroid.adapter.call_service.api import Api, listening
from puppetroid.adapter.call_service.call import Client
from puppetroid.adapter.call_service.desk import Desk
from puppetroid.adapter.call_service.dials import Dials
from puppetroid.adapter.call_service.holds import Holds
from puppetroid.adapter.call_service.numbers import Numbers
from puppetroid.adapter.call_service.store import NAME, Store
from puppetroid.adapter.numbers import Home

CALL, BESIDE, ANOTHER_ID = "c7", "c8", "c9"
NUMBER_BESIDE = "+15550100124"
REOPEN_S = LIMITS["reopen_seconds"]
DIAL = CONTRACT["shapes"]["dial"]
OVER, REPLACED, LOST, TAKEN, RELEASED = 1000, 4001, 4003, 4005, 4006
NAMES = ("first", "second", "third")
TAKERS = frozenset({"second", "third"})
DIALERS = frozenset({"first", "third"})
NEVER_S = 86400
OURS: dict[str, Any] = copy.deepcopy(DIALS)
OURS["devices"]["phone"]["dial"] = {"ring": NEVER_S, "longest": NEVER_S}
LONGEST_S = 60.0
LONGEST_TAKEN_S = 600.0
RETRY_S = 0.02
TICK_S = 0.03
PATIENCE_S = 0.02
EDGE_S = 0.05
EARLY_S = 0.5
AHEAD_S = 3.0
STOP_S = 0.1
CLOSING_S = 3.0
PROBES = 4
UPGRADE = {
    "Connection": "Upgrade",
    "Upgrade": "websocket",
    "Sec-WebSocket-Version": "13",
    "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA==",
}
ANSWER_REFUSALS: tuple[tuple[calls.Reason, str], ...] = (
    ("rejected", "rejected"),
    ("not_ringing", "not_ringing"),
    ("busy", "busy"),
    ("no_audio_link", "no_audio_link"),
    ("not_connected", "not_connected"),
)
DIAL_REFUSALS: tuple[tuple[calls.Reason, str], ...] = (
    ("rejected", "rejected"),
    ("busy", "busy"),
    ("not_connected", "not_connected"),
    ("no_audio_link", "no_audio_link"),
    ("not_declared", "not_enabled"),
)
SERVICE: contextvars.ContextVar[int] = contextvars.ContextVar("service", default=0)
REFUSAL: contextvars.ContextVar[list[Any] | None] = contextvars.ContextVar(
    "refusal", default=None
)

type World = dict[str, Any]
type Reply = tuple[int, Any]


@dataclass(eq=False)
class Post:
    what: str
    client: str
    reply: asyncio.Task[Reply]
    ask: Ask | None = None
    word: str | None = None
    since: int | None = None


@dataclass(eq=False)
class Stream:
    client: str
    told: list[tuple[str, Any]] = field(default_factory=list)
    began: bool = False
    over: bool = False


@dataclass(eq=False)
class Socket:
    client: str
    ask: Ask
    opening: asyncio.Task[ClientWebSocketResponse | Reply]
    rev: int | None = None
    ws: ClientWebSocketResponse | None = None
    told: list[tuple[float, Any]] = field(default_factory=list)
    heard: list[bytes] = field(default_factory=list)
    code: int | None = None
    closed_at: float | None = None
    opened_with: int = 0
    fate: int | None = None
    settled: bool = False

    @property
    def pending(self) -> bool:
        return not self.opening.done()

    @property
    def open(self) -> bool:
        return self.ws is not None and self.closed_at is None

    def refusal(self) -> Reply:
        got = self.opening.result()
        if not isinstance(got, tuple):
            raise Breach(f"the service let {self.ask} have a websocket")
        return got

    def messages(self, name: str) -> list[tuple[float, Any]]:
        return [(at, said) for at, said in self.told if said.get("type") == name]

    async def read(self) -> None:
        assert self.ws is not None
        loop = asyncio.get_running_loop()
        while True:
            message = await self.ws.receive()
            if message.type is WSMsgType.BINARY:
                self.heard.append(message.data)
            elif message.type is WSMsgType.TEXT:
                self.told.append((loop.time(), json.loads(message.data)))
            else:
                self.code, self.closed_at = self.ws.close_code, loop.time()
                return


async def refusal_is_read(
    session: ClientSession, context: Any, params: TraceRequestEndParams
) -> None:
    kept = REFUSAL.get()
    if kept is not None and params.response.status != 101:
        kept.append((params.response.status, await params.response.json()))


class Stage(Linked):
    loop_factory = Clock
    config = OURS

    async def asyncSetUp(self) -> None:
        loop = asyncio.get_running_loop()
        assert isinstance(loop, Clock)
        loop.set_debug(False)
        self.loop = loop
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(desk_module, "RETRY_S", RETRY_S))
        self.enterContext(mock.patch.object(api, "STOP_S", STOP_S))
        silent = logging.NullHandler()
        logging.getLogger().addHandler(silent)
        self.addCleanup(logging.getLogger().removeHandler, silent)
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        loop.door = self.state / "http.sock"
        self.away = self.socket.with_name("away.sock")
        self.links: list[Connection] = []
        self.enterContext(mock.patch.object(desk_module, "connect", self.linking))
        self.gates = Gates()
        for op in ("end", "audio", "answer", "dial"):
            gate = getattr(self.gates, op)(getattr(calls, op))
            self.enterContext(mock.patch.object(calls, op, gate))
        self.enterContext(
            mock.patch.object(calls, "any_event", self.gates.event(calls.any_event))
        )
        self.enterContext(
            mock.patch.object(
                calls.CallAudio, "close", self.gates.close(calls.CallAudio.close)
            )
        )
        self.sessions = {name: self.session(name) for name in NAMES}
        self.random = random.Random(self.id())
        self.belief = Belief(CALL, NUMBER, Ledger(0))
        self.beside: Belief | None = None
        self.now_at: list[tuple[str, int]] = []
        self.posts: list[Post] = []
        self.streams: list[Stream] = []
        self.sockets: list[Socket] = []
        self.sights: list[Sight] = []
        self.words: dict[Hold, str] = {}
        self.requests: list[dict[str, Any]] = []
        self.requested: Passage | None = None
        self.exchanged: list[bytes] = []
        self.rang = "ringing"
        self.took = self.was_lone = False
        self.keys = self.lives = 0
        self.asked_to_dial: dict[str, Any] = {}
        self.dial_reason: str | None = None
        self.dial_id: str | None = None
        self.dialed_at = self.asked_at = self.over_at = 0.0
        self.answered_at = self.vacant_at = self.lone_at = 0.0
        self.end_asked_at = self.end_stands_until = 0.0
        self.connected_at = self.left_at = self.counted_at = None
        self.tasks: list[asyncio.Task[Any]] = []
        self.addAsyncCleanup(self.clean)

    connected_at: float | None
    left_at: float | None
    counted_at: float | None

    def session(self, name: str) -> ClientSession:
        reads = TraceConfig()
        reads.on_request_end.append(refusal_is_read)
        session = ClientSession(
            headers={"Authorization": f"Bearer {TOKENS[name]}"},
            connector=UnixConnector(str(self.loop.door), force_close=True),
            timeout=ClientTimeout(total=None),
            trace_configs=[reads],
        )
        self.addAsyncCleanup(session.close)
        return session

    async def linking(self, adapter: str, path: Path) -> Connection:
        connection = await connect(adapter, path)
        self.links.append(connection)
        return connection

    async def clean(self) -> None:
        self.loop.hands.until = math.inf
        self.gates.closing = False
        for passage in list(self.gates.waiting):
            passage.go.set()
        for socket in self.sockets:
            if socket.open and socket.ws is not None:
                await socket.ws.close()
        await self.die()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def now(self) -> float:
        return self.loop.time()

    def start[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self.tasks.append(task)
        return task

    async def until(self, happened: Callable[[], bool], what: str) -> None:
        await self.loop.quiet()
        if not happened():
            await self.loop.turn(self.now() + PATIENCE_S)
        if not happened():
            raise Breach(f"{what} does not come")

    async def serve(self) -> None:
        self.lives += 1
        context = contextvars.copy_context()
        context.run(SERVICE.set, self.lives)
        await self.loop.create_task(self.begin(), context=context)
        self.streams = [self.follows_events(name) for name in NAMES]
        await self.until(
            lambda: all(stream.told for stream in self.streams), "an event stream"
        )
        runs = {told[0][1]["run"] for told in (one.told for one in self.streams)}
        if len(runs) != 1 or min(runs) <= self.belief.ledger.run:
            raise Breach(f"a start shows the runs {runs}")
        self.belief.starts(runs.pop())
        ledgers = {CALL: self.belief.ledger}
        if self.beside is not None:
            self.beside.starts(self.service_run)
            ledgers[BESIDE] = self.beside.ledger
        self.book = Book(self.service_run, ledgers)

    def follows_events(self, client: str) -> Stream:
        stream = Stream(client)
        self.start(self.watch(stream))
        return stream

    async def watch(self, stream: Stream) -> None:
        name = ""
        with contextlib.suppress(ClientError):
            async with self.sessions[stream.client].get("http://calls/v1/events") as on:
                if on.status != 200:
                    raise Breach(f"an event stream got {on.status}")
                async for line in on.content:
                    if line.startswith(b"event: "):
                        name = line.removeprefix(b"event: ").decode().strip()
                    elif line.startswith(b"data: "):
                        data = json.loads(line.removeprefix(b"data: "))
                        stream.told.append((name, data))
        stream.over = True

    async def begin(self) -> None:
        self.store = Store(self.state / NAME)
        service = Desk(
            Numbers(self.store),
            Home.of("+1"),
            LONGEST_S,
            "agent",
            self.socket,
            "ring",
            [
                Client(name, name in TAKERS, "any" if name in DIALERS else "none")
                for name in NAMES
            ],
            LONGEST_TAKEN_S,
            run=self.store.start(),
            dials=Dials(self.store),
            holds=Holds(self.store),
        )
        self.door = contextlib.AsyncExitStack()
        await self.door.enter_async_context(
            listening(Api(service, CLIENTS), ("127.0.0.1", 0))
        )
        self.following = asyncio.create_task(service.run())

    async def die(self) -> None:
        if self.lives <= 0:
            return
        mine = [
            task
            for task in asyncio.all_tasks()
            if task.get_context().get(SERVICE) == self.lives
        ]
        lives, self.lives = self.lives, -self.lives
        closing = asyncio.create_task(self.door.aclose())
        for task in mine:
            task.cancel()
        await asyncio.gather(*mine, closing, return_exceptions=True)
        self.store.close()
        self.lives = -lives

    async def ask(self, client: str, method: str, path: str, body: Any = None) -> Reply:
        url = f"http://calls/v1/{path}"
        try:
            async with self.sessions[client].request(method, url, json=body) as told:
                return told.status, await told.json()
        except ClientConnectionError:
            return 0, None

    def valued(self, ask: Ask) -> Fact:
        if ask.key is not None:
            return {"run": ask.run, "client_key": ask.key}
        if ask.hold is None:
            return {"run": ask.run, "hold": "no hold of any call"}
        return {"run": ask.run, "hold": self.belief.ledger.values[ask.hold]}

    def send(self, ask: Ask) -> Coroutine[Any, Any, Reply]:
        given = self.valued(ask)
        if ask.kind in ("take", "open"):
            return self.ask_for_audio(ask)
        if ask.kind == "decline":
            given = {"run": ask.run}
        return self.ask(ask.client, "POST", f"calls/{CALL}/{ask.kind}", given)

    def audio_path(self, ask: Ask) -> str:
        take = {"take": "true"} if ask.kind == "take" else {}
        return (
            f"http://calls/v1/calls/{CALL}/audio?{urlencode(self.valued(ask) | take)}"
        )

    async def ask_for_audio(self, ask: Ask) -> Reply:
        url = self.audio_path(ask)
        async with self.sessions[ask.client].get(url, headers=UPGRADE) as told:
            if told.status == 101:
                raise Breach(f"the service let {ask} have a websocket")
            return told.status, await told.json()

    async def opens(self, ask: Ask) -> ClientWebSocketResponse | Reply:
        kept: list[Any] = []
        REFUSAL.set(kept)
        try:
            return await self.sessions[ask.client].ws_connect(self.audio_path(ask))
        except WSServerHandshakeError:
            return kept[0]
        except ClientConnectionError:
            return 0, None

    def post(self, what: str, client: str, work: Any, ask: Ask | None = None) -> Post:
        post = Post(what, client, self.start(work), ask)
        self.posts.append(post)
        return post

    def key(self) -> str:
        self.keys += 1
        return f"key-{self.keys}"

    @property
    def service_run(self) -> int:
        return self.belief.ledger.run

    def verdict(self, ask: Ask, world: World) -> str:
        return self.verdict_at(self.belief.look, ask, world)

    def verdict_at(self, look: Look | None, ask: Ask, world: World) -> str:
        used, ending = self.belief.used, self.belief.is_ending(world, look)
        return judged(ask, self.service_run, look, used, ending, TAKERS)

    def allows(self, ask: Ask, world: World) -> None:
        if (told := self.verdict(ask, world)) != "acts":
            raise Breach(f"the model lets {ask} act, and the contract says {told}")

    async def listen(self, phone: Phone) -> None:
        while line := await phone.reader.readline():
            message = json.loads(line)
            if message != {"type": "ping"}:
                self.requests.append(message)

    async def beat(self) -> None:
        while True:
            self.phone.send(type="pong")
            await self.exchange()
            await asyncio.sleep(1)

    async def exchange(self) -> tuple[bytes, bytes]:
        sample = (1 + len(self.exchanged) % 65535).to_bytes(2, "little")
        self.exchanged.append(sample)
        return sample, await self.wire.exchange(sample)

    async def ring(self, world: World) -> None:
        self.operate(lambda numbers: numbers.allow(NUMBER))
        self.operate(lambda numbers: numbers.allow(NUMBER_BESIDE))
        self.phone = await self.up()
        self.wire: FakeLink = await self.sounding()
        self.start(self.listen(self.phone))
        self.start(self.beat())
        self.loop.hands.until = self.now()
        if world["phase"] == "Ringing":
            self.beside = Belief(BESIDE, NUMBER_BESIDE, Ledger(0))
        await self.serve()
        await self.until(lambda: bool(self.links), "the service at its owner")
        if world["phase"] == "Ringing":
            self.phone.call(BESIDE, "ringing", NUMBER_BESIDE)
            self.phone.call(CALL, "ringing", NUMBER)
        else:
            self.rang = "absent"

    def operate(self, change: Callable[[Numbers], object]) -> None:
        with contextlib.closing(Store(self.state / NAME)) as store:
            change(Numbers(store))

    def tells(self, state: str, **said: Any) -> None:
        if self.asked_to_dial:
            said |= {"dialed": True, "request": self.asked_to_dial["request"]}
        self.rang = state
        self.phone.call(CALL, state, NUMBER, **said)

    def word_comes(self, kind: str, word: str) -> None:
        for post in self.posts:
            if kind == ("dial" if post.ask is None else post.ask.kind):
                post.word = word

    def word_of_owner(self) -> str:
        outcome = self.requested.outcome if self.requested else None
        if isinstance(outcome, calls.Failed):
            known = outcome.reason in ("busy", "no_audio_link", "not_connected")
            return outcome.reason if known else "rejected"
        return "ok" if isinstance(outcome, calls.Executed) else "unknown"

    @contextlib.contextmanager
    def displaced(self, before: World, fate: int) -> Generator[None]:
        for socket in self.sockets:
            if socket.ws is not None and socket.fate is None and not socket.settled:
                socket.fate = fate
        self.gates.closing = before["seat"] != NOBODY
        try:
            yield
        finally:
            self.gates.closing = False

    def wanted(self, op: str) -> list[Passage]:
        return [
            passage
            for passage in self.gates.waiting
            if passage.op == op and not passage.go.is_set()
        ]

    def own_ends(self) -> list[Passage]:
        return [one for one in self.wanted("end") if one is not self.requested]

    def asked_of_phone(self, kind: str) -> list[dict[str, Any]]:
        return [message for message in self.requests if message["type"] == kind]

    def replies(self, request: dict[str, Any], outcome: str, reason: str = "") -> None:
        self.requests.remove(request)
        said = {"reason": reason} if reason else {}
        self.phone.send(type="result", id=request["id"], outcome=outcome, **said)

    def ends_at_phone(self, id: str) -> list[dict[str, Any]]:
        requests = self.asked_of_phone("end")
        if {request["call"] for request in requests} != {id}:
            raise Breach(f"the phone was asked for {requests}, not to end call {id}")
        return requests

    async def hangs_up(self) -> None:
        for request in self.ends_at_phone(CALL):
            self.replies(request, "executed")
        await self.is_over("host")

    async def is_over(self, cause: str) -> None:
        self.tells("ended", cause=cause, ms=900)
        await self.loop.quiet()
        for request in self.asked_of_phone("end"):
            self.replies(request, "failed", "no such call")
        for passage in self.wanted("end"):
            passage.go.set()
        await self.loop.quiet()
