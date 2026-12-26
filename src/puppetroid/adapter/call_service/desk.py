import asyncio
import contextlib
import logging
import sqlite3
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterable
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from puppetroid.adapter import SOCKET, Connection, NotSent, Refused, calls, connect
from puppetroid.adapter.calls import CallAudio, Executed, Failed, Unknown

from . import dials
from .dials import DAY_S, PER_DAY, Dial, Dials
from .numbers import PREFIXED, Numbers, Standing, shown
from .recordings import KEEP_DAYS, Record, Recording, Recordings, Tape

log = logging.getLogger(__name__)

RETRY_S = 1.0
REOPEN_S = 5.0
LONGEST_S = 180
LONGEST_TAKEN_S = 3600
ENDING_S = 5.0
BUSY_S = 0.05
BUSY_TRIES = 20
KEPT = 100
SWEEP_S = 3600.0
MAX_NEWS = 100

type State = Literal["dialing", "ringing", "active", "ended"]
type Shown = State | Literal["withdrawn"]
type Caller = Literal["listed", "stranger"]
type Others = Literal["ring", "decline", "serve"]
type Right = Literal["none", "listed", "any"]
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
    "dial_not_allowed",
    "number_not_allowed",
    "invalid_number",
    "idempotency_conflict",
    "dial_limit",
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
REASONS: dict[calls.Reason, dials.Reason] = {
    "busy": "busy",
    "not_connected": "not_connected",
    "no_audio_link": "no_audio_link",
    "not_declared": "not_enabled",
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
class Client:
    name: str
    take: bool = False
    dial: Right = "none"
    record: Record = "sent"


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
    open: bool = False


@dataclass(eq=False)
class Sound:
    opened: float | None = None
    closed: float | None = None
    spoken_s: float = 0.0


@dataclass(eq=False)
class Sending:
    dial: Dial
    done: asyncio.Future[Dial]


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
    sound: Sound = field(default_factory=Sound)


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
        clients: Iterable[Client] = (),
        longest_taken_s: float = LONGEST_TAKEN_S,
        *,
        dials: Dials,
        dials_per_day: int = PER_DAY,
        never_dial: Iterable[str] = (),
        recordings: Recordings | None = None,
        keep_s: float = KEEP_DAYS * DAY_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._numbers = numbers
        self._dials = dials
        self._dials_per_day = dials_per_day
        self._never_dial = tuple(never_dial)
        self._recordings = recordings
        self._keep_s = keep_s
        self._noting = asyncio.Lock()
        self._taping = 0
        self._rested = asyncio.Event()
        self._rested.set()
        self._clock = clock
        self._country = country
        self._longest_s = longest_s
        self._adapter = adapter
        self._socket = socket
        self._others: Others = others
        self._clients = {client.name: client for client in clients}
        self._longest_taken_s = max(longest_s, longest_taken_s)
        self._owner: Connection | None = None
        self._failure: str | None = None
        self._calls: dict[str, Call] = {}
        self._orphans: dict[str, asyncio.Event] = {}
        self._declining: dict[str, asyncio.Event] = {}
        self._strays: dict[str, asyncio.Event] = {}
        self._sending: Sending | None = None
        self._watchers: set[Watcher] = set()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def run(self) -> None:
        if self._recordings is not None:
            self._spawn(self._tend())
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
            self._spawn(self._note())
            while True:
                self._told(await calls.any_event(connection))
        finally:
            self._owner = None
            self._forsake()
            await connection.close()

    def _forsake(self) -> None:
        self._declining.clear()
        self._strays.clear()
        for call in list(self._calls.values()):
            if call.state != "ended":
                if call.holder is not None:
                    self._orphans[call.id] = asyncio.Event()
                self._over(call, "owner")

    def _told(self, event: calls.AnyEvent) -> None:
        id = event.call
        if id in self._orphans:
            if isinstance(event, calls.Ended | calls.DialedEnded):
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
            case calls.Dialing() | calls.DialedActive() | calls.DialedEnded():
                self._told_of_a_dial(event, call)

    def _told_of_a_dial(
        self,
        event: calls.Dialing | calls.DialedActive | calls.DialedEnded,
        call: Call | None,
    ) -> None:
        id, sending = event.call, self._sending
        if id not in self._calls and sending and sending.dial.id == event.request:
            call = self._place(sending, id)
        match event:
            case calls.DialedEnded() if call is None:
                if (over := self._strays.pop(id, None)) is not None:
                    over.set()
            case _ if call is None:
                if id not in self._calls and id not in self._strays:
                    log.info("call %s was dialed for no dial that waits", id)
                    over = self._strays[id] = asyncio.Event()
                    self._spawn(self._end_until(id, over, _hang_up))
            case calls.DialedActive() if call.state == "dialing":
                call.state = "active"
                call.answered = asyncio.get_running_loop().time()
                self._limit(call, self._longest_s)
                if call.seat is None or not call.seat.open:
                    self._vacate(call)
                self._publish(call)
            case calls.DialedEnded(why=why):
                if why == "adapter":
                    self._over(call, call.cause or "other")
                elif why == "limit":
                    self._over(call, "time_limit")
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
        if call.holder is not None or call.sound.opened is not None:
            log.info("call %s audio: %s", call.id, self._sounded(call))
        self._publish(call)
        self._calls[call.id] = self._calls.pop(call.id)
        ended = [id for id, other in self._calls.items() if other.state == "ended"]
        for id in ended[:-KEPT]:
            del self._calls[id]

    def _sounded(self, call: Call) -> str:
        sound = call.sound
        if sound.opened is None:
            return "never opened"
        closed = self._clock() if call.seat else sound.closed or sound.opened
        opened, closed = (
            datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
            for at in (sound.opened, closed)
        )
        return (
            f"opened {opened}, closed {closed},"
            f" the client sent {sound.spoken_s:.1f} s that were not silent"
        )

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
        if call.seat is None or not call.seat.open:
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
        self,
        event: calls.Ringing | calls.Active | calls.Dialing | calls.DialedActive,
        over: asyncio.Event,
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

    def _rights(self, client: str) -> Client:
        return self._clients.get(client) or Client(client)

    def dialed(self, client: str, id: str) -> Dial:
        dial = self._dials.named(client, id)
        if dial is None:
            raise Declined("not_found")
        return dial

    async def dial(self, client: str, number: str, key: str) -> Dial:
        right = self._rights(client).dial
        if right == "none" or self._country is None:
            raise Declined("dial_not_allowed")
        plain = shown(number, self._country)
        if plain is None or PREFIXED.fullmatch(plain):
            raise Declined("invalid_number")
        known = self._dials.keyed(client, key)
        if known is not None:
            if known.number != plain:
                raise Declined("idempotency_conflict")
            if self._sending is not None and self._sending.dial.id == known.id:
                return await asyncio.shield(self._sending.done)
            return known
        standing = self._numbers.standing(plain)
        within = plain.startswith(self._country) or (
            right == "listed" and not plain.startswith("+")
        )
        if (
            not within
            or plain.startswith(self._never_dial)
            or standing is Standing.BLOCKED
            or (right == "listed" and standing is not Standing.LISTED)
        ):
            raise Declined("number_not_allowed")
        if self._owner is None:
            raise Declined("not_connected")
        if self._sending or any(call.state != "ended" for call in self._calls.values()):
            raise Declined("busy")
        now = self._clock()
        if self._dials.since(now - DAY_S) >= self._dials_per_day:
            raise Declined("dial_limit")
        dial = Dial(calls.new_request(), client, key, plain, "sent")
        self._dials.add(dial, now)
        done: asyncio.Future[Dial] = asyncio.get_running_loop().create_future()
        sending = self._sending = Sending(dial, done)
        self._spawn(self._send(sending, self._owner))
        return await asyncio.shield(done)

    async def _send(self, sending: Sending, owner: Connection) -> None:
        dial = sending.dial
        outcome: calls.Dialed | Failed | Unknown
        try:
            outcome = await calls.dial(
                owner, dial.number, dial.id, ref=_by(dial.client)
            )
        except NotSent:
            outcome = Failed("not_connected")
        except OSError:
            outcome = Unknown()
        except Refused as e:
            log.warning("the owner refused a dial: %s", e)
            outcome = Failed("rejected")
        if sending.done.done():
            return
        match outcome:
            case calls.Dialed(call=id):
                self._place(sending, id)
            case Failed(reason=reason, detail=detail):
                worded = detail and not any(map(str.isdigit, detail))
                log.info("dial %s failed: %s", dial.id, detail if worded else reason)
                self._settle(
                    sending,
                    replace(
                        dial, state="failed", reason=REASONS.get(reason, "rejected")
                    ),
                )
            case Unknown():
                log.info("dial %s got no answer, and is not sent again", dial.id)
                self._settle(sending, replace(dial, state="unknown"))

    def _settle(self, sending: Sending, dial: Dial) -> None:
        self._sending = None
        try:
            self._dials.settle(dial)
        except sqlite3.Error as e:
            log.error(
                "dial %s is %s, and the disk did not take that: %s",
                dial.id,
                dial.state,
                e,
            )
        sending.done.set_result(dial)

    def _place(self, sending: Sending, id: str) -> Call:
        dial = replace(sending.dial, state="placed", call=id)
        self._settle(sending, dial)
        call = self._calls[id] = Call(id, dial.number, "dialing", dial.client)
        log.info("call %s is dialed for client %s", id, dial.client)
        self._publish(call)
        return call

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
        if take and others and self._rights(client).take:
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
                if call.sound.opened is None:
                    call.sound.opened = self._clock()
                if seat.taken:
                    self._check(client, call)
                seat.open = True
                if call.vacant is not None:
                    call.vacant.cancel()
                    call.vacant = None
                yield call, seat, audio
            finally:
                call.sound.closed = self._clock()
                await audio.close()
        finally:
            call.seat = None
            seat.left.set()
            if call.state != "ended" and call.longest and call.vacant is None:
                self._vacate(call)

    def record(self, call: Call, client: str, rate: int) -> Tape | None:
        sides = self._rights(client).record
        if self._recordings is None or sides == "off":
            return None
        tape = self._recordings.start(call.id, client, sides, rate, self._clock())
        self._taping += 1
        self._rested.clear()
        return tape

    def recorded(self, tape: Tape) -> None:
        self._spawn(self._close(tape))

    async def rest(self) -> None:
        await self._rested.wait()

    async def _close(self, tape: Tape) -> None:
        try:
            await self._shelve(tape)
        finally:
            self._taping -= 1
            if not self._taping:
                self._rested.set()

    async def _shelve(self, tape: Tape) -> None:
        assert self._recordings is not None
        at = self._clock()
        recording = await asyncio.to_thread(self._recordings.end, tape, at)
        if tape.said:
            log.error("the encoder of a recording of call %s: %s", tape.call, tape.said)
        if recording is None:
            log.error("a recording of call %s is not closed: %s", tape.call, tape.error)
            return
        log.log(
            logging.INFO if recording.state == "closed" else logging.ERROR,
            "recording %d of call %s: %s",
            recording.id,
            recording.call,
            _taped(recording),
        )
        await self._note()

    async def _note(self) -> None:
        if self._recordings is None:
            return
        async with self._noting:
            for recording in await asyncio.to_thread(self._recordings.unnoted):
                owner = self._owner
                if owner is None:
                    return
                ref = f"recording:{recording.id}"
                try:
                    await calls.recording(
                        owner,
                        recording.call,
                        "closed",
                        recording.pcm,
                        recording.sha,
                        ref,
                    )
                except (OSError, Refused) as e:
                    log.warning(
                        "the owner did not take the hashes of recording %d: %s",
                        recording.id,
                        e,
                    )
                    return
                noted = self._recordings.note
                await asyncio.to_thread(noted, recording.id, self._clock())

    async def tend(self) -> None:
        if self._recordings is None:
            return
        before = self._clock() - self._keep_s
        swept = await asyncio.to_thread(self._recordings.sweep, before)
        if swept:
            log.info(
                "deleted %d recordings that ended more than %d days ago",
                swept,
                self._keep_s // DAY_S,
            )
        await self._note()

    async def _tend(self) -> None:
        while True:
            try:
                await self.tend()
            except sqlite3.Error as e:
                log.error("the recordings were not tended: %s", e)
            await asyncio.sleep(SWEEP_S)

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


def _taped(recording: Recording) -> str:
    if recording.frames is None:
        return f"failed, and nothing is kept: {recording.reason}"
    state = "closed" if recording.reason is None else f"cut short ({recording.reason})"
    return (
        f"{state}, client {recording.client}, {recording.sides},"
        f" {recording.frames / recording.rate:.1f} s,"
        f" {recording.dropped / recording.rate:.1f} s dropped,"
        f" pcm sha256:{recording.pcm}, file sha256:{recording.sha}"
    )


def _error(outcome: calls.Outcome) -> Error | None:
    match outcome:
        case Executed():
            return None
        case Unknown():
            return "unknown"
        case Failed(reason=reason):
            return ERRORS[reason]
