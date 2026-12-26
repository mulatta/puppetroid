import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Any, Self

from aiohttp import (
    ClientError,
    ClientResponse,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    TCPConnector,
    WSMsgType,
)

PAUSE_S = 0.5
LONG_PAUSE_S = 1
REOPEN_S = 5
REPLY_S = 2
POST_S = 60
POLL_S = 1
SETTLE_S = 3
ENDING_S = 5
PING_S = 5
SILENT_STREAM_S = 45
PIECE = 65536
STOPS = {4001: "replaced", 4005: "taken"}
PAUSES = {
    "busy": 2,
    "ended": PAUSE_S,
    "held_by_another": POLL_S,
    "no_audio_link": PAUSE_S,
    "not_connected": 1,
    "not_ringing": PAUSE_S,
    "rejected": PAUSE_S,
    "unknown": SETTLE_S,
}
NO_AUDIO = {401: "unauthorized", 404: "not_found", 426: "upgrade_required"}
WHYS = {
    "client",
    "remote",
    "unattended",
    "time_limit",
    "audio_link",
    "link",
    "owner",
    "other",
}
CALLERS = {"listed", "stranger"}
REASONS = {"busy", "not_connected", "no_audio_link", "not_enabled", "rejected"}
GONE = (ClientError, OSError, TimeoutError)


@dataclass(frozen=True)
class Told:
    id: str
    number: str | None
    state: str
    held_by: str | None
    why: str | None
    caller: str | None

    @property
    def free(self) -> bool:
        return self.state == "ringing" and self.held_by is None

    @property
    def elsewhere(self) -> bool:
        return self.state == "active" and self.held_by == "another"

    @property
    def placed(self) -> bool:
        return self.state == "dialing" and self.held_by == "you"


class Stage(Enum):
    OFFERED = auto()
    ASKED = auto()
    HELD = auto()
    DECLINED = auto()
    HANGING_UP = auto()
    ELSEWHERE = auto()
    TAKING = auto()
    PLACED = auto()


@dataclass(frozen=True)
class Ended:
    why: str


@dataclass(frozen=True)
class Lost:
    why: str


class Wish(Enum):
    ANSWER = auto()
    END = auto()
    TAKE = auto()
    HOLD = auto()


@dataclass(frozen=True)
class Failed:
    reason: str


@dataclass(frozen=True)
class Unknown:
    pass


@dataclass(frozen=True)
class Refusal:
    status: int
    error: str | None


type Standing = Stage | Ended | Lost
type Fact = Told | Lost | Wish
type Outcome = Placed | Failed | Unknown | Refusal


def step(standing: Standing, fact: Fact) -> Standing:
    match standing, fact:
        case ((Ended() | Lost()), _):
            return standing
        case _, Lost():
            return fact
        case Stage.OFFERED, Wish.ANSWER:
            return Stage.ASKED
        case Stage.ELSEWHERE, Wish.TAKE:
            return Stage.TAKING
        case Stage.PLACED, Wish.HOLD:
            return Stage.HELD
        case Stage.OFFERED, Wish.END:
            return Stage.DECLINED
        case ((Stage.ASKED | Stage.HELD), Wish.END):
            return Stage.HANGING_UP
        case _, Wish():
            return standing
        case _, Told(state="ended"):
            return Ended(fact.why or "other")
        case _, Told(state="withdrawn"):
            return Lost("withdrawn")
        case ((Stage.ASKED | Stage.TAKING), Told(held_by="you")):
            return Stage.HELD
        case ((Stage.ELSEWHERE | Stage.TAKING), Told(elsewhere=True)):
            return standing
        case ((Stage.ELSEWHERE | Stage.TAKING), Told(held_by=None)):
            return Lost("not_held")
        case ((Stage.PLACED | Stage.HELD | Stage.HANGING_UP), Told(held_by="you")):
            return standing
        case Stage.HELD, Told(free=True):
            return Stage.ASKED
        case _, Told(free=True):
            return standing
        case ((Stage.OFFERED | Stage.ASKED), Told(held_by=None | "another")) if (
            fact.state != "active"
        ):
            return standing
        case _, Told(held_by=None):
            return Lost("not_held")
        case ((Stage.PLACED | Stage.HELD | Stage.HANGING_UP), Told(state="active")):
            return Lost("taken")
        case _, Told():
            return Lost("another")


class NotHeld(Exception):
    def __init__(self, standing: Standing) -> None:
        super().__init__(standing)
        self.standing = standing


class Refused(Exception):
    def __init__(self, status: int, error: str | None = None) -> None:
        super().__init__(status)
        self.status = status
        self.error = error


async def refuse(reply: ClientResponse) -> None:
    if reply.status < 400 or "Upgrade" not in reply.request_info.headers:
        return
    try:
        body = json.loads(await reply.read())
    except ValueError:
        body = None
    match body:
        case {"error": str(error)}:
            raise Refused(reply.status, error)
    raise Refused(reply.status)


def told(call: dict[str, Any]) -> Told:
    held_by, why, caller = call["held_by"], call["why"], call.get("caller", "listed")
    return Told(
        call["id"],
        call["number"],
        call["state"],
        held_by if held_by in ("you", None) else "another",
        why if why is None or why in WHYS else "other",
        caller if caller is None or caller in CALLERS else "stranger",
    )


class Feed[T]:
    def __init__(self) -> None:
        self._items: asyncio.Queue[T | None] = asyncio.Queue()

    def _put(self, item: T) -> None:
        self._items.put_nowait(item)

    def _close(self) -> None:
        self._items.put_nowait(None)

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> T:
        item = await self._items.get()
        if item is None:
            self._close()
            raise StopAsyncIteration
        return item


class Audio(Feed[bytes]):
    def __init__(
        self, ws: ClientWebSocketResponse, rate: int, seconds_left: int
    ) -> None:
        super().__init__()
        self.rate = rate
        self.seconds_left = seconds_left
        self._ws = ws
        self._marks: dict[str, asyncio.Future[bool]] = {}
        self._marked = 0

    async def send(self, samples: bytes) -> bool:
        if len(samples) % 2:
            raise ValueError("audio holds whole samples of two bytes")
        for at in range(0, len(samples), PIECE):
            if not await self._sent(self._ws.send_bytes(samples[at : at + PIECE])):
                return False
        return not self._ws.closed

    async def mark(self) -> bool:
        self._marked += 1
        name = str(self._marked)
        back = self._marks[name] = asyncio.get_running_loop().create_future()
        try:
            if not await self._sent(self._ws.send_json({"type": "mark", "name": name})):
                return False
            return await back
        finally:
            self._marks.pop(name, None)

    async def clear(self) -> bool:
        return await self._sent(self._ws.send_json({"type": "clear"}))

    async def _sent(self, sending: Coroutine[Any, Any, None]) -> bool:
        try:
            await sending
        except ConnectionError:
            return False
        return True

    def _came_back(self, name: str) -> None:
        back = self._marks.get(name)
        if back is not None and not back.done():
            back.set_result(True)

    def _close(self) -> None:
        super()._close()
        for back in self._marks.values():
            if not back.done():
                back.set_result(False)


class Call:
    def __init__(self, line: "Line", first: Told, stage: Stage = Stage.OFFERED) -> None:
        self.id = first.id
        self.number = first.number
        self.audio: Feed[Audio] = Feed()
        self.placed = stage is Stage.PLACED
        self._standing: Standing = stage
        self._line = line
        self._told = first
        self._news = asyncio.Event()
        self._heard = asyncio.Event()
        self._ws: ClientWebSocketResponse | None = None
        self._rest = 0.0
        self._free_since = 0.0

    @property
    def standing(self) -> Standing:
        return self._standing

    @property
    def caller(self) -> str | None:
        return self._told.caller

    @property
    def over(self) -> bool:
        return isinstance(self._standing, Ended | Lost)

    def answer(self) -> AbstractAsyncContextManager[Self]:
        return self._hold(Wish.ANSWER)

    @asynccontextmanager
    async def _hold(self, wish: Wish) -> AsyncGenerator[Self]:
        before = self._standing
        self._learn(wish)
        if self._standing is before:
            raise NotHeld(before)
        attending = asyncio.create_task(self._attend())
        try:
            while self._standing in (Stage.ASKED, Stage.TAKING, Stage.HANGING_UP):
                await self._news.wait()
            if self._standing is not Stage.HELD:
                raise NotHeld(self._standing)
            yield self
        finally:
            self._learn(Lost("left"))
            attending.cancel()
            await asyncio.wait({attending})
            if not attending.cancelled():
                attending.result()

    async def end(self) -> None:
        self._learn(Wish.END)
        while self._standing in (Stage.DECLINED, Stage.HANGING_UP):
            await self._pause(await self._hang_up())
            await self._read_again()

    def _hear(self, fact: Told) -> None:
        if fact.free:
            self._free_since = asyncio.get_running_loop().time()
        self._learn(fact)
        self._heard.set()
        self._heard = asyncio.Event()

    def _learn(self, fact: Fact) -> None:
        if isinstance(fact, Told):
            self._told = fact
        before, self._standing = self._standing, step(self._standing, fact)
        if self._standing != before:
            self._news.set()
            self._news = asyncio.Event()

    async def _read_again(self) -> None:
        while not self.over and not await self._read():
            await self._pause(PAUSE_S)

    async def _read(self) -> bool:
        status, body = await self._line._request("GET", f"/v1/calls/{self.id}", REPLY_S)
        if status == 200:
            self._learn(told(body))
        elif 400 <= status < 500:
            self._learn(Lost(body.get("error", "refused")))
        return 200 <= status < 500

    async def _post(self, what: str) -> tuple[int, str | None]:
        path = f"/v1/calls/{self.id}/{what}"
        status, body = await self._line._request("POST", path, POST_S)
        if status == 200:
            self._learn(told(body))
        return status, body.get("error")

    async def _pause(self, seconds: float) -> None:
        if self.over:
            return
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._news.wait()

    async def _attend(self) -> None:
        try:
            while not self.over:
                match self._standing:
                    case Stage.ASKED:
                        await self._ask()
                    case Stage.TAKING:
                        await self._take()
                    case Stage.HELD:
                        await self._talk()
                    case _:
                        await self._news.wait()
        finally:
            self._learn(Lost("failed"))
            self.audio._close()

    async def _ask(self) -> None:
        if not self._told.free:
            await self._pause(POLL_S)
            if self._standing is Stage.ASKED:
                await self._read()
            return
        rest = self._free_since + self._rest - asyncio.get_running_loop().time()
        if rest > 0:
            await self._pause(rest)
            return
        asking = self._line._spawn(self._post("answer"))
        while self._standing is Stage.ASKED and not asking.done():
            await self._reply(asking)
            if self._standing is not Stage.ASKED or asking.done():
                break
            if await self._read() and self._told.free:
                return
        if self._standing is not Stage.ASKED:
            return
        status, error = asking.result()
        if error == "unknown":
            self._learn(replace(self._told, held_by="you"))
        elif error == "held_by_another":
            self._learn(replace(self._told, held_by="another"))
        elif error is None or error in PAUSES or status >= 500:
            self._rest = PAUSES.get(error or "", PAUSE_S)
            await self._pause(self._rest)
            await self._read_again()
        else:
            self._learn(Lost(error))

    async def _reply(self, asking: asyncio.Task[Any]) -> None:
        news = asyncio.ensure_future(self._news.wait())
        await asyncio.wait(
            {asking, news}, timeout=POLL_S, return_when=asyncio.FIRST_COMPLETED
        )
        news.cancel()

    async def _take(self) -> None:
        heard = self._heard
        match await self._listen(take=True):
            case "not_active":
                await heard.wait()
            case "ending":
                await self._pause(ENDING_S)
                await self._read_again()
            case "held_by_another":
                self._learn(Lost("held_by_another"))
            case _:
                await self._read_again()
                if self._standing is Stage.TAKING:
                    self._learn(Lost("another"))
                await self._pause(PAUSE_S)

    async def _talk(self) -> None:
        loop = asyncio.get_running_loop()
        since = loop.time()
        while self._standing is Stage.HELD:
            if await self._listen() is None:
                since = loop.time()
            await self._read_again()
            late = loop.time() - since > REOPEN_S
            await self._pause(LONG_PAUSE_S if late else PAUSE_S)

    async def _listen(self, take: bool = False) -> str | None:
        try:
            async with asyncio.timeout(REPLY_S):
                ws = await self._line._audio(self.id, take)
        except Refused as refused:
            if refused.status in NO_AUDIO:
                self._learn(Lost(NO_AUDIO[refused.status]))
            return refused.error or "refused"
        except GONE:
            return "gone"
        if take:
            self._learn(replace(self._told, held_by="you"))
        self._ws = ws
        audio: Audio | None = None
        try:
            async for message in ws:
                if message.type is WSMsgType.BINARY and audio is not None:
                    audio._put(message.data)
                if message.type is not WSMsgType.TEXT:
                    continue
                match json.loads(message.data):
                    case {"type": "start", "rate": rate, "seconds_left": left}:
                        audio = Audio(ws, rate, left)
                        self.audio._put(audio)
                    case {"type": "mark", "name": name} if audio is not None:
                        audio._came_back(name)
                    case {"type": "ended", "why": why}:
                        call = {"state": "ended", "why": why}
                        self._learn(told(vars(self._told) | call))
        finally:
            self._ws = None
            if audio is not None:
                audio._close()
            await ws.close()
        if ws.close_code in STOPS:
            self._learn(Lost(STOPS[ws.close_code]))
        return None

    async def _hang_up(self) -> float:
        if self._ws is not None and self._standing is Stage.HANGING_UP:
            with suppress(ConnectionError):
                await self._ws.send_json({"type": "end"})
                return SETTLE_S
        status, error = await self._post("end")
        return SETTLE_S if status == 200 else PAUSES.get(error or "", PAUSE_S)


class Elsewhere:
    def __init__(self, call: Call) -> None:
        self.id = call.id
        self.number = call.number
        self._call = call

    @property
    def caller(self) -> str | None:
        return self._call.caller

    def take(self) -> AbstractAsyncContextManager[Call]:
        return self._call._hold(Wish.TAKE)


class Placed:
    def __init__(self, call: Call) -> None:
        self.id = call.id
        self.number = call.number
        self._call = call

    @property
    def caller(self) -> str | None:
        return self._call.caller

    def hold(self) -> AbstractAsyncContextManager[Call]:
        return self._call._hold(Wish.HOLD)


class Line:
    def __init__(self, url: str, token: str) -> None:
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._offers: Feed[Call] = Feed()
        self._calls: dict[str, Call] = {}
        self._elsewhere: dict[str, Call] = {}
        self._more = asyncio.Event()
        self._found: dict[str, Call] = {}
        self._finds = asyncio.Event()
        self._dialing = 0
        self._tasks: set[asyncio.Task[Any]] = set()

    async def __aenter__(self) -> Self:
        self._http = ClientSession(
            headers=self._headers,
            connector=TCPConnector(force_close=True),
            raise_for_status=refuse,
        )
        self._following = self._spawn(self._follow())
        return self

    async def __aexit__(self, *_: object) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._http.close()

    async def __aiter__(self) -> AsyncIterator[Call]:
        async for call in self._offers:
            if call.standing is Stage.OFFERED:
                yield call
        await asyncio.wait({self._following})
        if not self._following.cancelled():
            self._following.result()

    async def elsewhere(self) -> AsyncIterator[Elsewhere]:
        while not self._following.done():
            await self._more.wait()
            self._more.clear()
            while self._elsewhere:
                yield Elsewhere(self._elsewhere.popitem()[1])
        if not self._following.cancelled():
            self._following.result()

    async def placed(self) -> AsyncIterator[Placed]:
        while not self._following.done():
            await self._finds.wait()
            self._finds.clear()
            while self._found and not self._dialing:
                yield Placed(self._found.popitem()[1])
        if not self._following.cancelled():
            self._following.result()

    async def dial(self, number: str, key: str) -> Outcome:
        self._dialing += 1
        try:
            return await self._dial({"number": number, "client_key": key})
        finally:
            self._dialing -= 1
            self._finds.set()

    async def _dial(self, asked: dict[str, str]) -> Outcome:
        while True:
            status, dial = await self._request("POST", "/v1/dials", POST_S, asked)
            error = dial.get("error")
            match status, dial:
                case 200, {"state": "placed", "call": str(id), "number": str(dialed)}:
                    return Placed(await self._own(id, dialed))
                case 200, {"state": "failed", "reason": reason}:
                    return Failed(reason if reason in REASONS else "rejected")
                case 200, {"state": "unknown"}:
                    return Unknown()
                case 200, _:
                    await asyncio.sleep(POLL_S)
                case _ if 400 <= status < 500 or error == "not_connected":
                    return Refusal(status, error)
                case _:
                    await asyncio.sleep(PAUSE_S)

    async def _own(self, id: str, number: str) -> Call:
        self._found.pop(id, None)
        call = self._calls.get(id)
        if call is None or call.over:
            first = Told(id, number, "dialing", "you", None, None)
            call = self._calls[id] = Call(self, first, Stage.PLACED)
            await call._read_again()
        return call

    def _spawn[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _request(
        self, method: str, path: str, seconds: float, sent: object = None
    ) -> tuple[int, dict[str, Any]]:
        limit = ClientTimeout(total=seconds)
        try:
            async with self._http.request(
                method, self._url + path, timeout=limit, json=sent
            ) as response:
                body = await response.read()
        except GONE:
            return 0, {}
        try:
            return response.status, json.loads(body)
        except ValueError:
            return response.status, {}

    async def _audio(self, id: str, take: bool) -> ClientWebSocketResponse:
        url = f"{self._url}/v1/calls/{id}/audio"
        asked = {"take": "true"} if take else None
        return await self._http.ws_connect(url, params=asked, heartbeat=PING_S)

    async def _follow(self) -> None:
        try:
            while True:
                with suppress(*GONE):
                    await self._stream()
                await asyncio.sleep(PAUSE_S)
        finally:
            self._offers._close()
            self._more.set()
            self._finds.set()

    async def _stream(self) -> None:
        limit = ClientTimeout(total=None, sock_read=SILENT_STREAM_S)
        async with asyncio.timeout(REPLY_S):
            response = await self._http.get(self._url + "/v1/events", timeout=limit)
        async with response:
            if 400 <= response.status < 500:
                raise Refused(response.status)
            if response.status != 200:
                return
            for call in self._calls.values():
                self._spawn(call._read_again())
            name, data = "", ""
            async for raw in response.content:
                field, _, value = raw.decode().rstrip("\r\n").partition(":")
                match field:
                    case "event":
                        name = value.strip()
                    case "data":
                        data += value
                    case "" if not value:
                        if name == "call" and data:
                            self._hear(told(json.loads(data)))
                        name, data = "", ""

    def _hear(self, fact: Told) -> None:
        known = self._calls.get(fact.id)
        if known is not None:
            known._hear(fact)
        if fact.free and (known is None or known.over):
            self._calls[fact.id] = Call(self, fact)
            self._offers._put(self._calls[fact.id])
        if fact.elsewhere and (known is None or known.over):
            call = Call(self, fact, Stage.ELSEWHERE)
            self._calls[fact.id] = self._elsewhere[fact.id] = call
            self._more.set()
        if fact.placed and (known is None or known.over):
            call = Call(self, fact, Stage.PLACED)
            self._calls[fact.id] = self._found[fact.id] = call
            self._finds.set()
        self._calls = {id: call for id, call in self._calls.items() if not call.over}
        self._found = {
            id: call
            for id, call in self._found.items()
            if call.standing is Stage.PLACED
        }
        self._elsewhere = {
            id: call
            for id, call in self._elsewhere.items()
            if call.standing is Stage.ELSEWHERE
        }
