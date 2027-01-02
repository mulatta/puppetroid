import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from math import inf
from typing import Any, Literal

from aiohttp import (
    ClientConnectorError,
    ClientError,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    ConnectionTimeoutError,
    TCPConnector,
    WSMsgType,
)
from yarl import URL

from .audio import Audio
from .facts import Fact, Known, Seen, Unreadable, learned, listed, seen
from .want import (
    LONG_PAUSE_S,
    LOST,
    NEVER_LEFT,
    PASSING,
    PAUSE_S,
    Act,
    Aim,
    Answer,
    Handshake,
    How,
    Look,
    Lost,
    Open,
    Over,
    PlaceDial,
    Plan,
    Read,
    ReadDial,
    Reply,
    Request,
    Want,
    aimed,
    closed,
    follow,
    planned,
    replied,
    sent,
)
from .wire import (
    NoWebSocket,
    asked_as,
    events_of,
    json_of,
    opened_as,
    refuse,
    reply_of,
    sent_once,
)

log = logging.getLogger(__name__)

REOPEN_S = 5.0
REPLY_S = 2.0
POST_S = 60.0
ARRIVES_S = 60.0
DIALS_S = 10.0
POLL_S = 2.0
PING_S = 2.0
CLOSE_S = 5.0
EARLY_S = 0.001
SILENT_STREAM_S = 20.0
EVENTS_OF_A_STREAM = 1000
LONGEST_LINE = 1 << 20
KEPT_DIALS = 100
GONE = (ClientError, OSError)


class NotServed(Exception):
    def __init__(self, status: int, error: str | None) -> None:
        super().__init__(status, error)
        self.status = status
        self.error = error


@dataclass(frozen=True, slots=True)
class Contact:
    state: Literal["connecting", "connected", "lost", "refused"]
    why: str | None = None
    failures: int = 0
    since: datetime = field(default_factory=lambda: datetime.now(UTC))


class Errand:
    def __init__(self, exchange: "Exchange", want: Want, shown: Seen | None) -> None:
        self.want = want
        self.shown = shown
        self.over: Over | None = None
        self.held = False
        self.finished = False
        self.offered: Audio | None = None
        self._exchange = exchange
        self._plan = Plan()
        self._news = asyncio.Event()
        self._under_way: dict[str, tuple[Request, asyncio.Task[Reply | None]]] = {}
        self._rests: dict[type[Request], float] = {}
        self._timer: asyncio.TimerHandle | None = None
        self._acted = self._looks_since = self._looked = -inf
        self._poll_at = self._now + POLL_S
        self._patience: dict[type[Request], float] = {
            Answer: POLL_S,
            PlaceDial: DIALS_S,
        }
        self._free = False
        self._failing: float | None = None
        self._hearing: str | None = None
        self._audio: Audio | None = None
        self._warned = False

    @property
    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    @property
    def had(self) -> bool:
        return self.held and self.want.aim is Aim.HAVE

    @property
    def idle(self) -> bool:
        busy = self._under_way or self._plan.act or self._plan.look
        return self.finished or not busy

    async def until(self, ready: Callable[[], bool]) -> None:
        while not ready():
            self._exchange.check()
            await self._news.wait()

    def tell(self) -> None:
        self._news.set()
        self._news = asyncio.Event()

    def aim(self, aim: Aim) -> None:
        if self.over is None:
            self.want = aimed(self.want, aim)
            self.step()

    def step(self) -> None:
        if self.finished:
            return
        try:
            self._step()
        except Exception as failure:
            self._exchange.fail(failure)
            raise

    def _step(self) -> None:
        known = self._exchange.known
        self.want = follow(self.want, known)
        plan = planned(self.want, known)
        if plan.over is not None and self.over is None:
            self.over = plan.over
            self.want = aimed(self.want, Aim.LEAVE)
            plan = planned(self.want, known)
        self._plan = plan
        shown = None if self.want.id is None else known.on(self.want.id)
        self.shown = shown or self.shown
        freed, self._free = not self._free, shown is not None and shown.free
        if self.want.again and self._free and freed:
            self._rest(Answer, PAUSE_S)
        if plan.held:
            self.held = True
            self._exchange.have(self.shown)
        if plan.done:
            self.finish()
            return
        self._arm(min(self._keep_ear(), self._keep_act(), self._keep_look()))
        self.tell()

    def finish(self, over: Over | None = None) -> None:
        self.over = self.over or over
        self.finished = True
        self._hush()
        self._arm(inf)
        for _, task in self._under_way.values():
            task.cancel()
        self._exchange.forget(self)
        self.tell()

    def _rest(self, kind: type[Request], pause: float) -> None:
        self._rests[kind] = max(self._rests.get(kind, 0), self._now + pause)

    def _waits(self, when: float) -> bool:
        return when - self._now > EARLY_S

    def _arm(self, when: float) -> None:
        if self._timer is not None:
            self._timer.cancel()
        loop = asyncio.get_running_loop()
        self._timer = None if when == inf else loop.call_at(when, self.step)

    def _keep_act(self) -> float:
        act, under_way = self._plan.act, self._under_way.get("act")
        if act is None or (under_way is not None and under_way[0] == act):
            return inf
        rest = self._rests.get(type(act), 0)
        if self._waits(rest):
            return rest
        if under_way is not None:
            under_way[1].cancel()
        else:
            self._acted = self._now
            self._start("act", act, self._exchange.ask(act))
        return inf

    def _keep_look(self) -> float:
        look, at_once = self._plan.look, self._plan.at_once
        busy = "look" in self._under_way or ("ear" in self._under_way and not at_once)
        if look is None or busy:
            return inf
        due = self._looked + self._look_pause(look) if at_once else self._poll_at
        if self._waits(due):
            return due
        self._looks_since = self._now
        self._start("look", look, self._exchange.ask(look))
        return inf

    def _look_pause(self, look: Look) -> float:
        if isinstance(look, Read):
            return PAUSE_S
        gone_by = self._looked - self._acted
        return max(PAUSE_S, min(gone_by, ARRIVES_S - gone_by))

    def _keep_ear(self) -> float:
        audio, under_way = self._plan.audio, self._under_way.get("ear")
        if under_way is not None:
            heard = self._hearing
            other = isinstance(audio, Open) and heard not in (None, audio.hold)
            if audio is None or other:
                self._hush()
                under_way[1].cancel()
            return inf
        if audio is None:
            return inf
        rest = self._rests.get(type(audio), 0)
        if self._waits(rest):
            return rest
        self._hearing = audio.hold if isinstance(audio, Open) else None
        self._start("ear", audio, self._hear(audio))
        return inf

    def _start(
        self, slot: str, request: Request, work: Coroutine[Any, Any, Reply | None]
    ) -> None:
        self.want = sent(self.want, request)
        task = self._exchange.spawn(work)
        self._under_way[slot] = request, task
        task.add_done_callback(partial(self._came, slot, request))

    def _came(
        self, slot: str, request: Request, task: asyncio.Task[Reply | None]
    ) -> None:
        del self._under_way[slot]
        if task.cancelled():
            self.step()
            return
        if (failure := task.exception()) is not None:
            self._exchange.fail(failure)
            return
        if slot == "look":
            self._looked, self._poll_at = self._now, self._now + POLL_S
        if (reply := task.result()) is not None:
            if reply.status != 200 and self._is_old(reply):
                reply = NEVER_LEFT
            self.want, pause = replied(self.want, request, reply)
            if isinstance(request, ReadDial) and self._looked_enough(reply):
                self.want = replace(self.want, sought=False)
                self._exchange.keep_newest_dials()
            self._rest(type(request), pause if slot != "ear" else self._pause(pause))
            self._exchange.learn(*reply.facts)
        self.step()
        act = self._under_way.get("act")
        if slot == "look" and act and reply and self._never_came(act[0], reply):
            self._patience[type(act[0])] *= 2
            act[1].cancel()

    def _is_old(self, reply: Reply) -> bool:
        return any(fact.run < self._exchange.known.run for fact in reply.facts)

    def _looked_enough(self, seen_since: Reply) -> bool:
        left, gone_by = self.want.aim is Aim.LEAVE, self._looks_since - self._acted
        late = gone_by >= ARRIVES_S - EARLY_S
        return left and late and seen_since.error == "not_found"

    def _never_came(self, act: Request, seen_since: Reply) -> bool:
        patience = self._patience.get(type(act), inf)
        if self._looks_since - self._acted < patience - EARLY_S:
            return False
        if isinstance(act, Answer):
            return seen_since.status == 200 and self._free
        dial = seen_since.dial
        return seen_since.error == "not_found" or (dial is not None and not dial.waits)

    def _pause(self, least: float = PAUSE_S) -> float:
        if self._failing is None:
            self._failing = self._now
        late = self._now - self._failing >= REOPEN_S
        return max(least, LONG_PAUSE_S if late else PAUSE_S)

    async def _hear(self, request: Handshake) -> Reply | None:
        ws = await self._exchange.open(request)
        if isinstance(ws, Reply):
            if not self._warned and ws.error not in PASSING:
                self._warned = True
                self._exchange.warn_of_audio(request.id, ws.status)
            return ws
        self.want, _ = replied(self.want, request, Reply(200))
        self._failing = None
        ended = False
        try:
            async for message in ws:
                if message.type is WSMsgType.BINARY:
                    if self._audio is not None:
                        self._audio.put(message.data)
                elif message.type is WSMsgType.TEXT:
                    ended = self._heard(ws, json_of(message.data)) or ended
        except Unreadable:
            pass
        finally:
            self._hush()
            with suppress(TimeoutError):
                async with asyncio.timeout(PAUSE_S):
                    await ws.close()
        self.want = closed(self.want, self._hearing, ws.close_code, ended)
        self._rest(Open, self._pause())
        self._poll_at = self._now
        return None

    def _heard(self, ws: ClientWebSocketResponse, message: Any) -> bool:
        match message:
            case {"type": "held", "call": call}:
                shown = seen(call)
                self._hearing = shown.hold
                self._exchange.learn(shown)
            case {"type": "start", "rate": int(rate), "seconds_left": int(left)} if (
                self._hearing is not None
            ):
                before = self.offered
                resumed = self._audio is not None if before is None else before.resumed
                self._audio = Audio(ws, self._hearing, rate, left, resumed)
                self.offered = self._audio
                self.tell()
            case {"type": "mark", "name": str(name)} if self._audio is not None:
                self._audio.came_back(name, True)
            case {"type": "ended"}:
                return True
        return False

    def _hush(self) -> None:
        if self._audio is not None:
            self._audio.break_off()


class Exchange:
    def __init__(self, url: str, token: str) -> None:
        self.known = Known()
        self.contact = Contact("connecting")
        self._url = url.rstrip("/")
        address = URL(url)
        if address.scheme not in ("http", "https") or not address.host:
            raise ValueError("an address has http:// or https:// and a host")
        self._service = f"{address.host}:{address.port}"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._bell = asyncio.Event()
        self.errands: list[Errand] = []
        self._replaced: set[str] = set()
        self._had: set[tuple[int, str, int]] = set()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._failure: BaseException | None = None

    async def open_up(self) -> None:
        self._http = ClientSession(
            headers=self._headers,
            connector=TCPConnector(force_close=True),
            raise_for_status=refuse,
            middlewares=[sent_once],
        )
        self._following = self.spawn(self._follow())

    async def close(self, checks: bool) -> None:
        try:
            with suppress(TimeoutError):
                async with asyncio.timeout(CLOSE_S):
                    await self._leave_all()
        finally:
            for errand in list(self.errands):
                errand.finish(Lost("closed"))
            tasks = [self._following, *self._tasks]
            for task in tasks:
                task.cancel()
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                await self._http.close()
        if checks:
            self.check()

    async def _leave_all(self) -> None:
        errands = list(self.errands)
        for errand in errands:
            if errand.want.how is not How.DECLINE:
                errand.aim(Aim.LEAVE)
        for errand in errands:
            await errand.until(lambda errand=errand: errand.idle)

    def is_elsewhere(self, call: Seen) -> bool:
        held = call.state == "active" and call.held_by is not None
        return held and ring_of(call) not in self._had

    async def offers(self, wanted: Callable[[Seen], bool]) -> AsyncIterator[Seen]:
        given: set[tuple[int, str, int]] = set()
        while True:
            bell = self._bell
            calls = [call for call in self.known.calls.values() if call.on]
            given &= set(map(ring_of, calls))
            new = [c for c in calls if ring_of(c) not in given and wanted(c)]
            if new:
                given.add(ring_of(new[0]))
                yield new[0]
                continue
            if not await self._rang(bell):
                return

    async def changes(self) -> AsyncIterator[Known]:
        while True:
            bell = self._bell
            if self.known.listed >= 0:
                yield self.known
            if not await self._rang(bell):
                return

    async def _rang(self, bell: asyncio.Event) -> bool:
        self.check()
        if self._following.done():
            if not self._following.cancelled():
                self._following.result()
            return False
        await bell.wait()
        return True

    def begin(self, want: Want, shown: Seen | None) -> Errand:
        if want.key in self._replaced:
            want = replace(want, stop=Lost("replaced"), aim=Aim.NOTHING)
        for before in [one for one in self.errands if one.want.key == want.key]:
            left = before.want.aim is Aim.LEAVE
            if not left or before.want.number != want.number:
                raise ValueError("this line uses the key for another dial")
            if before.want.id is not None:
                return before
            before.finish(Lost("closed"))
            want = replace(want, loose=before.want.loose)
        errand = Errand(self, want, shown)
        self.errands.append(errand)
        errand.step()
        return errand

    def have(self, shown: Seen | None) -> None:
        if shown is not None:
            self._had.intersection_update(map(ring_of, self.known.calls.values()))
            self._had.add(ring_of(shown))

    def forget(self, errand: Errand) -> None:
        self.errands.remove(errand)
        if errand.over == Lost("replaced"):
            self._replaced.add(errand.want.key)

    def keep_newest_dials(self) -> None:
        unsought = [errand for errand in self.errands if not errand.want.sought]
        for errand in unsought[:-KEPT_DIALS]:
            errand.finish()

    def warn_of_audio(self, id: str, status: int) -> None:
        why = f"status {status}" if status else "no reply"
        log.warning("no audio of %s from %s: %s", id, self._service, why)

    def fail(self, failure: BaseException) -> None:
        self._failure = self._failure or failure
        self._ring()
        for errand in self.errands:
            errand.tell()

    def check(self) -> None:
        if self._failure is not None:
            raise RuntimeError("the line failed") from self._failure

    def _ring(self) -> None:
        self._bell.set()
        self._bell = asyncio.Event()

    def learn(self, *facts: Fact) -> None:
        known = self.known
        for fact in facts:
            known = learned(known, fact)
        if known is self.known:
            return
        self.known = known
        self._ring()
        for errand in list(self.errands):
            errand.step()

    def spawn[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _to(self, path: str) -> URL:
        return URL(f"{self._url}/v1/{path}", encoded=True)

    async def ask(self, request: Act | Look) -> Reply:
        method, path, body = asked_as(request)
        seconds = REPLY_S if method == "GET" else POST_S
        limit = ClientTimeout(total=seconds, sock_connect=REPLY_S)
        try:
            async with self._http.request(
                method, self._to(path), timeout=limit, json=body
            ) as response:
                return reply_of(request, response.status, await response.read())
        except (ClientConnectorError, ConnectionTimeoutError):
            return NEVER_LEFT
        except GONE:
            return LOST

    async def open(self, request: Handshake) -> ClientWebSocketResponse | Reply:
        try:
            async with asyncio.timeout(REPLY_S):
                return await self._http.ws_connect(
                    self._to(opened_as(request)), heartbeat=PING_S
                )
        except NoWebSocket as refused:
            return reply_of(request, refused.status, refused.body)
        except ClientConnectorError:
            return NEVER_LEFT
        except GONE:
            return LOST

    def _connected(self) -> None:
        before = self.contact
        if before.state == "connected":
            return
        self.contact = Contact("connected")
        since = before.since.isoformat(timespec="seconds")
        failed = f", {before.failures} tries failed since {since}"
        log.info("connected to %s%s", self._service, failed if before.failures else "")

    def _failed(self, why: str) -> None:
        before = self.contact
        if before.state != "lost":
            log.warning("no connection to %s: %s", self._service, why)
            before = Contact("lost")
        self.contact = replace(before, why=why, failures=before.failures + 1)

    async def _follow(self) -> None:
        try:
            while True:
                try:
                    await self._stream()
                except (*GONE, Unreadable) as failure:
                    reason = getattr(failure, "strerror", None)
                    self._failed(reason or type(failure).__name__)
                await asyncio.sleep(PAUSE_S)
        except NotServed as refused:
            self.contact = Contact("refused", f"status {refused.status}")
            log.error("%s refuses this client: %s", self._service, self.contact.why)
            raise
        except Exception as failure:
            self.fail(failure)
            raise
        finally:
            self._ring()

    async def _stream(self) -> None:
        limit = ClientTimeout(total=None, sock_read=SILENT_STREAM_S)
        async with asyncio.timeout(REPLY_S):
            response = await self._http.get(
                self._to("events"), timeout=limit, read_bufsize=LONGEST_LINE
            )
        async with response:
            if response.status != 200:
                reply = reply_of(None, response.status, await response.read())
                if reply.status == 401:
                    raise NotServed(reply.status, reply.error)
                self._failed(f"status {reply.status}")
                return
            events = 0
            async for name, data in events_of(response):
                self.learn(listed(data) if name == "calls" else seen(data))
                self._connected()
                events += 1
                if events > EVENTS_OF_A_STREAM:
                    return
        self._failed("the stream ended")


def ring_of(call: Seen) -> tuple[int, str, int]:
    return call.run, call.id, call.since
