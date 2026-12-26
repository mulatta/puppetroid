import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from collections.abc import Set as AbstractSet
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal

from puppetroid.adapter import SOCKET, Connection, NotSent, Refused, calls, connect
from puppetroid.adapter.calls import CallAudio, Executed, Failed, Unknown

from .numbers import Numbers, Standing, shown

log = logging.getLogger(__name__)

RETRY_S = 1.0
REOPEN_S = 5.0
LONGEST_S = 180
LONGEST_TAKEN_S = 3600
ENDING_S = 5.0
BUSY_S = 0.05
BUSY_TRIES = 20
KEPT = 100
MAX_NEWS = 100

type State = Literal["ringing", "active", "ended"]
type Shown = State | Literal["withdrawn"]
type Caller = Literal["listed", "stranger"]
type Others = Literal["ring", "decline", "serve"]
type Cause = Literal["client", "unattended", "time_limit"]
type Why = Cause | Literal["remote", "link", "audio_link", "owner", "other"]
type Error = Literal[
    "not_found",
    "held_by_another",
    "not_held",
    "not_ringing",
    "not_active",
    "ending",
    "ended",
    "busy",
    "no_audio_link",
    "rejected",
    "not_connected",
    "unknown",
]
type Op[T] = Callable[[Connection, str], Awaitable[T]]


ERRORS: dict[calls.Reason, Error] = {
    "not_connected": "not_connected",
    "unknown_call": "ended",
    "not_ringing": "not_ringing",
    "not_holder": "not_held",
    "busy": "busy",
    "no_audio_link": "no_audio_link",
    "rejected": "rejected",
}


async def _hang_up(connection: Connection, id: str) -> calls.Outcome:
    return await calls.end(connection, id, held=True)


async def _turn_away(connection: Connection, id: str) -> calls.Outcome:
    return await calls.end(connection, id, ref="not_allowed")


def _by(client: str | None) -> str | None:
    return None if client is None else f"client:{client}"


class Declined(Exception):
    def __init__(self, error: Error) -> None:
        super().__init__(error)
        self.error: Error = error


@dataclass(frozen=True, slots=True)
class Seen:
    id: str
    number: str | None
    caller: Caller | None
    state: Shown
    holder: str | None = None
    why: Why | None = None


@dataclass(eq=False)
class Seat:
    replaced: asyncio.Event = field(default_factory=asyncio.Event)
    left: asyncio.Event = field(default_factory=asyncio.Event)
    taken: bool = False


@dataclass(eq=False)
class Call:
    id: str
    number: str | None
    state: State = "ringing"
    holder: str | None = None
    why: Why | None = None
    cause: Cause | None = None
    answering: asyncio.Task[None] | None = None
    answered: float = 0.0
    ending: bool = False
    ends: int = 0
    seat: Seat | None = None
    vacant: asyncio.TimerHandle | None = None
    longest: asyncio.TimerHandle | None = None
    over: asyncio.Event = field(default_factory=asyncio.Event)


type News = asyncio.Queue[Seen | None]


@dataclass(eq=False)
class Watcher:
    client: str
    news: News = field(default_factory=asyncio.Queue)
    shown: dict[str, Seen] = field(default_factory=dict)


class Desk:
    def __init__(
        self,
        numbers: Numbers,
        country: str | None = None,
        longest_s: float = LONGEST_S,
        adapter: str = "calls",
        socket: Path = SOCKET,
        others: Others = "ring",
        takers: AbstractSet[str] = frozenset(),
        longest_taken_s: float = LONGEST_TAKEN_S,
    ) -> None:
        self._numbers = numbers
        self._country = country
        self._longest_s = longest_s
        self._adapter = adapter
        self._socket = socket
        self._others: Others = others
        self._takers = takers
        self._longest_taken_s = max(longest_s, longest_taken_s)
        self._owner: Connection | None = None
        self._failure: str | None = None
        self._calls: dict[str, Call] = {}
        self._orphans: dict[str, asyncio.Event] = {}
        self._declining: dict[str, asyncio.Event] = {}
        self._watchers: set[Watcher] = set()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def run(self) -> None:
        while True:
            try:
                await self._follow()
            except (OSError, Refused) as e:
                if str(e) != self._failure:
                    self._failure = str(e)
                    log.warning("no connection to the owner: %s", self._failure)
            await asyncio.sleep(RETRY_S)

    async def _follow(self) -> None:
        connection = await connect(self._adapter, self._socket)
        try:
            await calls.subscribe(connection)
            self._owner, self._failure = connection, None
            log.info("the owner tells of calls")
            while True:
                self._told(await calls.event(connection))
        finally:
            self._owner = None
            self._forsake()
            await connection.close()

    def _forsake(self) -> None:
        self._declining.clear()
        for call in list(self._calls.values()):
            if call.state != "ended":
                if call.holder is not None:
                    self._orphans[call.id] = asyncio.Event()
                self._over(call, "owner")

    def _told(self, event: calls.Event) -> None:
        id = event.call
        if id in self._orphans:
            if isinstance(event, calls.Ended):
                self._orphans.pop(id).set()
            else:
                log.info("call %s outlived the last owner connection", id)
                self._orphans[id].set()
                over = self._orphans[id] = asyncio.Event()
                self._spawn(self._end_orphan(event, over))
            return
        if (declining := self._declining.pop(id, None)) is not None:
            declining.set()
            if event == calls.Ended(id, "adapter"):
                log.info("call %s was declined, its number is not allowed", id)
        call = self._calls.get(id)
        if call is not None and call.state == "ended":
            call = None
        match event:
            case calls.Ringing(number=given):
                number = shown(given, self._country)
                if self._meant_for(self._numbers.standing(number)) != "serve":
                    log.info("a call rings that no client is served")
                    if self._declines(number):
                        over = self._declining[id] = asyncio.Event()
                        self._spawn(
                            self._end_until(
                                id, over, _turn_away, lambda: self._declines(number)
                            )
                        )
                    return
                log.info("call %s rings", id)
                call = self._calls[id] = Call(id, number)
                self._publish(call)
            case calls.Active() if call is not None:
                call.state = "active"
                self._publish(call)
            case calls.Ended(why=why) if call is not None:
                if why == "adapter":
                    self._over(call, call.cause or "other")
                else:
                    self._over(call, why)

    def _meant_for(self, standing: Standing | None) -> Others:
        match standing:
            case Standing.LISTED:
                return "serve"
            case Standing.BLOCKED:
                return "decline"
            case None:
                return self._others

    def _declines(self, number: str | None) -> bool:
        return self._meant_for(self._numbers.standing(number)) == "decline"

    def _stop_timers(self, call: Call) -> None:
        for timer in (call.vacant, call.longest):
            if timer is not None:
                timer.cancel()
        call.vacant = call.longest = None

    def _let_go(self, call: Call) -> None:
        self._stop_timers(call)
        call.holder, call.ending, call.cause = None, False, None
        log.info("no client holds call %s any more", call.id)
        self._publish(call)

    def _over(self, call: Call, why: Why) -> None:
        self._stop_timers(call)
        call.state, call.why = "ended", why
        call.over.set()
        log.info("call %s ended: %s", call.id, why)
        self._publish(call)
        self._calls[call.id] = self._calls.pop(call.id)
        ended = [id for id, other in self._calls.items() if other.state == "ended"]
        for id in ended[:-KEPT]:
            del self._calls[id]

    def _publish(self, call: Call, refused: str | None = None) -> None:
        seen = self._seen(call)
        for watcher in list(self._watchers):
            last = watcher.shown.get(call.id)
            if seen.state == "withdrawn" and last is None:
                continue
            if watcher.client == refused and last == seen:
                continue
            if seen.state not in ("ended", "withdrawn"):
                watcher.shown[call.id] = seen
            else:
                watcher.shown.pop(call.id, None)
            if watcher.news.qsize() >= MAX_NEWS:
                self._watchers.discard(watcher)
                watcher.news.put_nowait(None)
            else:
                watcher.news.put_nowait(seen)

    @contextmanager
    def watch(self, client: str) -> Generator[News]:
        watcher = Watcher(client)
        for seen in self.now():
            watcher.shown[seen.id] = seen
            watcher.news.put_nowait(seen)
        self._watchers.add(watcher)
        try:
            yield watcher.news
        finally:
            self._watchers.discard(watcher)

    def now(self) -> list[Seen]:
        live = (call for call in self._calls.values() if call.state != "ended")
        return [
            seen for call in live if (seen := self._seen(call)).state != "withdrawn"
        ]

    def _seen(self, call: Call) -> Seen:
        standing = self._numbers.standing(call.number)
        if call.holder is None and self._meant_for(standing) != "serve":
            return Seen(call.id, None, None, "withdrawn")
        caller = "listed" if standing is Standing.LISTED else "stranger"
        return Seen(call.id, call.number, caller, call.state, call.holder, call.why)

    def show(self, id: str) -> Seen:
        return self._seen(self._find(id))

    def _find(self, id: str) -> Call:
        call = self._calls.get(id)
        if call is None or self._seen(call).state == "withdrawn":
            raise Declined("not_found")
        return call

    async def _ask[T](self, op: Op[T], id: str) -> T:
        if self._owner is None:
            raise Declined("not_connected")
        try:
            return await op(self._owner, id)
        except NotSent:
            raise Declined("not_connected") from None
        except ConnectionError:
            raise Declined("unknown") from None
        except OSError:
            raise Declined("not_connected") from None
        except Refused as e:
            log.warning("the owner refused an op: %s", e)
            raise Declined("rejected") from None

    def _spawn[T](self, work: Awaitable[T]) -> asyncio.Task[T]:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def answer(self, client: str, id: str) -> Seen:
        call = self._find(id)
        if call.holder is None and call.state == "ringing":
            call.holder = client
            call.answering = self._spawn(self._answer(call))
        if call.holder is None and call.state == "active":
            raise Declined("not_ringing")
        self._check(client, call)
        if call.answering is not None and (
            call.state == "ringing" or not call.answering.done()
        ):
            await asyncio.shield(call.answering)
        return self._seen(call)

    def _check(self, client: str, call: Call) -> None:
        if call.state == "ended":
            raise Declined("ended")
        if call.holder is None:
            raise Declined("not_held")
        if call.holder != client:
            raise Declined("held_by_another")

    async def _answer(self, call: Call) -> None:
        error: Error | None = None
        try:
            outcome = await self._ask(
                partial(calls.answer, ref=_by(call.holder)), call.id
            )
            error = _error(outcome)
        except Declined as e:
            error = e.error
        if error not in (None, "unknown"):
            refused, call.holder = call.holder, None
            if call.state != "ended":
                self._publish(call, refused)
            raise Declined(error)
        if call.state == "ended":
            raise Declined("ended")
        call.answered = asyncio.get_running_loop().time()
        self._limit(call, self._longest_s)
        if call.seat is None:
            self._vacate(call)
        self._publish(call)
        if error is not None:
            raise Declined(error)

    def _limit(self, call: Call, longest_s: float) -> None:
        if call.longest is not None:
            call.longest.cancel()
        call.longest = asyncio.get_running_loop().call_at(
            call.answered + longest_s, self._hang_up, call, "time_limit"
        )

    def _vacate(self, call: Call) -> None:
        call.vacant = asyncio.get_running_loop().call_later(
            REOPEN_S, self._hang_up, call, "unattended"
        )

    async def end(self, client: str, id: str) -> Seen:
        call = self._find(id)
        held = call.holder == client
        if held and call.answering is not None:
            await asyncio.wait({call.answering})
        if call.state == "ended":
            return self._seen(call)
        if held or call.state != "ringing" or call.holder is not None:
            self._check(client, call)
        if not call.ending:
            call.cause = "client"
        op = partial(calls.end, ref=_by(client), held=call.holder == client)
        error: Error | None = "rejected"
        call.ends += 1
        try:
            error = _error(await self._ask(op, id))
        finally:
            if error in (None, "unknown"):
                asyncio.get_running_loop().call_later(
                    ENDING_S, self._end_is_spent, call
                )
            else:
                self._end_is_spent(call)
        if error is not None:
            raise Declined(error)
        return self._seen(call)

    def _end_is_spent(self, call: Call) -> None:
        call.ends -= 1

    def seconds_left(self, call: Call) -> int:
        if call.ending or call.over.is_set():
            return 0
        if call.longest is None:
            return int(self._longest_s)
        left = call.longest.when() - asyncio.get_running_loop().time()
        return max(0, int(left))

    def hang_up(self, client: str, call: Call) -> None:
        if call.holder == client:
            self._hang_up(call, "client")

    def _hang_up(self, call: Call, cause: Cause) -> None:
        if not call.ending:
            call.ending, call.cause = True, cause
            self._spawn(self._end_held(call, call.holder))

    async def _end_held(self, call: Call, holder: str | None) -> None:
        if call.answering is not None:
            await asyncio.wait({call.answering})
        if call.holder != holder:
            call.ending, call.cause = False, None
            return
        client = holder if call.cause == "client" else None
        op = partial(calls.end, ref=_by(client), held=True)
        if await self._end_until(call.id, call.over, op) == "not_holder":
            self._let_go(call)

    async def _end_orphan(
        self, event: calls.Ringing | calls.Active, over: asyncio.Event
    ) -> None:
        reason = await self._end_until(event.call, over, _hang_up)
        if reason == "not_holder" and not over.is_set():
            self._orphans.pop(event.call, None)
            self._told(event)

    async def _end_until(
        self,
        id: str,
        over: asyncio.Event,
        op: Op[calls.Outcome],
        wanted: Callable[[], bool] = lambda: True,
    ) -> calls.Reason | None:
        owner = self._owner
        while (
            owner is not None
            and self._owner is owner
            and not over.is_set()
            and wanted()
        ):
            with contextlib.suppress(Declined):
                match await self._ask(op, id):
                    case Failed(reason=("unknown_call" | "not_holder") as reason):
                        return reason
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(over.wait(), RETRY_S)
        return None

    def _take(self, client: str, call: Call) -> None:
        if call.state != "active" or call.longest is None:
            raise Declined("not_active")
        if call.ending or call.ends:
            raise Declined("ending")
        call.holder = client
        if call.seat is not None:
            call.seat.taken = True
        self._limit(call, self._longest_taken_s)
        log.info("client %s took call %s", client, call.id)
        self._publish(call)

    @asynccontextmanager
    async def attend(
        self, client: str, id: str, take: bool = False
    ) -> AsyncGenerator[tuple[Call, Seat, CallAudio]]:
        call = self._find(id)
        others = call.state != "ended" and call.holder not in (None, client)
        if take and others and client in self._takers:
            self._take(client, call)
        self._check(client, call)
        while call.seat is not None:
            call.seat.replaced.set()
            await call.seat.left.wait()
        self._check(client, call)
        seat = call.seat = Seat()
        try:
            audio = await self._open(call, client)
            try:
                if seat.taken:
                    self._check(client, call)
                if call.vacant is not None:
                    call.vacant.cancel()
                    call.vacant = None
                yield call, seat, audio
            finally:
                await audio.close()
        finally:
            call.seat = None
            seat.left.set()
            if call.state != "ended" and call.longest and call.vacant is None:
                self._vacate(call)

    async def _open(self, call: Call, client: str) -> CallAudio:
        tries = BUSY_TRIES
        while True:
            opened = await self._ask(partial(calls.audio, ref=_by(client)), call.id)
            if isinstance(opened, CallAudio):
                return opened
            tries -= 1
            if opened != Failed("busy") or tries == 0:
                raise Declined(_error(opened) or "unknown")
            await asyncio.sleep(BUSY_S)


def _error(outcome: calls.Outcome) -> Error | None:
    match outcome:
        case Executed():
            return None
        case Unknown():
            return "unknown"
        case Failed(reason=reason):
            return ERRORS[reason]
