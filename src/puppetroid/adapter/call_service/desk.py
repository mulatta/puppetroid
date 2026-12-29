import asyncio
import contextlib
import logging
import secrets
import sqlite3
import time
from collections import defaultdict
from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Generator,
    Iterable,
    Mapping,
)
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from puppetroid.adapter import SOCKET, Connection, NotSent, Refused, calls, connect
from puppetroid.adapter.calls import CallAudio, Executed, Failed, Unknown
from puppetroid.adapter.numbers import Home

from . import dials
from .call import (
    Answer,
    Call,
    Cause,
    Client,
    Decline,
    End,
    Error,
    GiveUp,
    Go,
    Hold,
    Moment,
    Name,
    Open,
    Request,
    State,
    Take,
    View,
    Why,
    judged,
    view,
)
from .dials import DAY_S, PER_DAY, Dial, Dials, Placed
from .holds import Began, Holds, Past
from .numbers import Numbers, Standing, shown, written
from .recordings import KEEP_DAYS, Recording, Recordings, Sides, Tape, seconds

log = logging.getLogger(__name__)

RETRY_S = 1.0
REOPEN_S = 5.0
LONGEST_S = 200
LONGEST_TAKEN_S = 3600
BUSY_S = 0.05
BUSY_TRIES = 20
KEPT = 100
SWEEP_S = 3600.0
MAX_NEWS = 100

type Others = Literal["ring", "decline", "serve"]
type Gone = Literal["taken", "released", "ended"]
type Op[T] = Callable[[Connection, str], Awaitable[T]]

ERRORS: Mapping[calls.Reason, Error] = {
    "not_connected": "not_connected",
    "busy": "busy",
    "no_audio_link": "no_audio_link",
    "not_ringing": "not_ringing",
}
REASONS: Mapping[calls.Reason, dials.Reason] = {
    "busy": "busy",
    "not_connected": "not_connected",
    "no_audio_link": "no_audio_link",
    "not_declared": "not_enabled",
}


def _by(client: str | None) -> str | None:
    return None if client is None else f"client:{client}"


@dataclass(frozen=True, slots=True)
class Refusal:
    error: str
    run: int | None = None
    rev: int | None = None
    call: View | None = None


class Declined(Exception):
    def __init__(self, error: Error, refusal: Refusal) -> None:
        super().__init__(error)
        self.error: Error = error
        self.refusal = refusal


@dataclass(frozen=True, slots=True)
class Listing:
    run: int
    rev: int
    calls: list[View]


type Word = View | Declined


@dataclass(eq=False)
class Ending:
    cause: Cause | None = None
    ref: str | None = None
    wanted: bool = False
    phone: Literal["unasked", "asked", "may have it"] = "unasked"

    @property
    def lasts(self) -> bool:
        return self.wanted or self.phone == "may have it"


@dataclass(eq=False)
class Held:
    hold: Hold
    at: float
    word: asyncio.Future[Word] | None = None
    gone: Gone | None = None
    over: asyncio.Event = field(default_factory=asyncio.Event)
    samples_in: int = 0
    samples_out: int = 0

    @property
    def client(self) -> str:
        return self.hold.name.client

    @property
    def answering(self) -> bool:
        return self.word is not None and not self.word.done()

    def ends(self, gone: Gone) -> None:
        self.gone = gone
        self.over.set()


@dataclass(eq=False)
class Seat:
    held: Held
    audio: CallAudio | None = None
    hearing: asyncio.Task[None] | None = None
    shut: asyncio.Event = field(default_factory=asyncio.Event)
    left: asyncio.Event = field(default_factory=asyncio.Event)
    open: bool = False
    lost: bool = False

    def lose(self) -> None:
        self.lost = True
        self.shut.set()
        if self.audio is not None:
            self.audio.abort()


@dataclass(eq=False)
class Sound:
    opened: float | None = None
    closed: float | None = None
    spoken_s: float = 0.0
    late: int = 0


@dataclass(eq=False)
class Sending:
    dial: Dial
    done: asyncio.Future[Dial]


@dataclass(eq=False)
class Live:
    call: Call
    held: Held | None = None
    seat: Seat | None = None
    since: float | None = None
    vacant: asyncio.TimerHandle | None = None
    longest: asyncio.TimerHandle | None = None
    sound: Sound = field(default_factory=Sound)


@dataclass(eq=False)
class Watcher:
    client: str
    news: asyncio.Queue[View | None] = field(default_factory=asyncio.Queue)
    shown: set[str] = field(default_factory=set)


class Desk:
    def __init__(
        self,
        numbers: Numbers,
        home: Home | None = None,
        longest_s: float = LONGEST_S,
        adapter: str = "calls",
        socket: Path = SOCKET,
        others: Others = "ring",
        clients: Iterable[Client] = (),
        longest_taken_s: float = LONGEST_TAKEN_S,
        *,
        run: int,
        dials: Dials,
        holds: Holds,
        dials_per_day: int = PER_DAY,
        never_dial: Iterable[str] = (),
        recordings: Recordings | None = None,
        keep_s: float = KEEP_DAYS * DAY_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._run = run
        self._rev = 0
        self._numbers = numbers
        self._dials = dials
        self._holds = holds
        self._dials_per_day = dials_per_day
        self._never_dial = tuple(never_dial)
        self._recordings = recordings
        self._keep_s = keep_s
        self._noting = asyncio.Lock()
        self._taping = 0
        self._rested = asyncio.Event()
        self._rested.set()
        self._clock = clock
        self._home = home
        self._longest_s = longest_s
        self._adapter = adapter
        self._socket = socket
        self._others: Others = others
        self._clients = {client.name: client for client in clients}
        self._longest_taken_s = max(longest_s, longest_taken_s)
        self._owner: Connection | None = None
        self._failure: str | None = None
        self._calls: dict[str, Live] = {}
        self._seats: set[Seat] = set()
        self._used: dict[str, set[Name]] = {}
        self._gone: set[str] = set()
        self._declining: dict[str, asyncio.Event] = {}
        self._endings: defaultdict[str, list[Ending]] = defaultdict(list)
        self._until_over: dict[str, asyncio.Event] = {}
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
        for over in self._until_over.values():
            over.set()
        self._until_over.clear()
        for id in self._endings:
            self._want_no_end(id)
        for seat in self._seats:
            seat.lose()
        for live in list(self._calls.values()):
            if not live.call.over:
                self._over(live, "owner")

    def _told(self, event: calls.AnyEvent) -> None:
        id = event.call
        if (declining := self._declining.pop(id, None)) is not None:
            declining.set()
            if event == calls.Ended(id, "adapter"):
                log.info("call %s was declined, its number is not allowed", id)
        live = self._calls.get(id)
        if live is None:
            live = self._placed(event)
        elif live.call.over:
            live = None
        match event:
            case calls.Ended(why=why) | calls.DialedEnded(why=why):
                self._gone.add(id)
                if (over := self._until_over.pop(id, None)) is not None:
                    over.set()
                if live is not None:
                    self._over(live, self._why(id, why))
                self._endings.pop(id, None)
                return
            case calls.Ringing(number=given):
                if live is None and id not in self._gone:
                    self._rings(id, shown(given, self._home))
                return
            case calls.Active() | calls.DialedActive() if live is not None:
                self._connects(live)
        if live is None or live.held is None:
            self._end_unheld(id)

    def _why(self, id: str, why: calls.DialedWhy) -> Why:
        if why == "adapter":
            asked = (one.cause for one in self._endings[id] if one.phone != "unasked")
            return next(asked, None) or "other"
        return "time_limit" if why == "limit" else why

    def _rings(self, id: str, number: str | None) -> None:
        self._end_until_over(id)
        if self._meant_for(self._numbers.standing(number)) == "serve":
            log.info("call %s rings", id)
            self._begin(id, number, "ringing")
            return
        log.info("a call rings that no client is served")
        if self._declines(number):
            over = self._declining[id] = asyncio.Event()
            ending = Ending(ref="not_allowed")
            self._spawn(
                self._end_until(
                    id, over, lambda: ending if self._declines(number) else None
                )
            )

    def _connects(self, live: Live) -> None:
        if live.call.state == "active":
            return
        if live.held is not None:
            self._count(live)
            if not live.held.answering:
                self._leave_vacant(live)
        self._change(live, state="active")

    def _end_unheld(self, id: str) -> None:
        if self._lasting(id) is None:
            log.info("nobody holds call %s, so the service ends it", id)
            self._endings[id].append(Ending(wanted=True))
        self._end_until_over(id)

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

    def _now(self, number: str | None) -> tuple[bool, bool]:
        standing = self._numbers.standing(number)
        return self._meant_for(standing) == "serve", standing is Standing.LISTED

    def _begin(
        self, id: str, number: str | None, state: State, dial: Name | None = None
    ) -> Live:
        call = Call(id, self._run, self._rev, number, state, dial=dial)
        live = Live(call)
        self._calls.pop(id, None)
        self._calls[id] = live
        if dial is None:
            self._change(live)
        else:
            self._make_hold(live, dial, "dial")
        return live

    def _change(self, live: Live, **new: Any) -> None:
        served, listed = self._now(live.call.number)
        self._rev += 1
        live.call = replace(
            live.call, rev=self._rev, served=served, listed=listed, **new
        )
        self._publish(live.call)

    def _notice(self, live: Live) -> None:
        if self._now(live.call.number) != (live.call.served, live.call.listed):
            self._change(live)

    def _notice_all(self) -> None:
        for live in list(self._calls.values()):
            self._notice(live)

    def _publish(self, call: Call) -> None:
        for watcher in list(self._watchers):
            if call.visible:
                watcher.shown.add(call.id)
            elif call.id in watcher.shown:
                watcher.shown.discard(call.id)
            else:
                continue
            if watcher.news.qsize() >= MAX_NEWS:
                self._watchers.discard(watcher)
                watcher.news.put_nowait(None)
            else:
                watcher.news.put_nowait(view(call, watcher.client))

    @contextmanager
    def watch(
        self, client: str
    ) -> Generator[tuple[Listing, asyncio.Queue[View | None]]]:
        listing = self.now(client)
        watcher = Watcher(client, shown={call.id for call in listing.calls})
        self._watchers.add(watcher)
        try:
            yield listing, watcher.news
        finally:
            self._watchers.discard(watcher)

    def now(self, client: str) -> Listing:
        self._notice_all()
        on = (live.call for live in self._calls.values() if not live.call.over)
        views = [view(call, client) for call in on if call.visible]
        return Listing(self._run, self._rev, views)

    def show(self, client: str, id: str) -> View:
        live = self._calls.get(id)
        if live is not None:
            self._notice(live)
            if live.call.visible:
                return view(live.call, client)
        raise self._declined("not_found")

    def refusal(
        self, error: str, live: Live | None = None, client: str = ""
    ) -> Refusal:
        seen = None if live is None else view(live.call, client)
        return Refusal(error, self._run, self._rev, seen)

    def _declined(
        self, error: Error, live: Live | None = None, client: str = ""
    ) -> Declined:
        return Declined(error, self.refusal(error, live, client))

    def _judged(self, client: str, id: str, request: Request) -> tuple[Live, Go]:
        live = self._calls.get(id)
        if live is not None:
            self._notice(live)
        held = None if live is None else live.held
        used = self._used.get(id, set())
        verdict = judged(
            Moment(
                self._run,
                None if live is None else live.call,
                used,
                held is not None and held.answering,
                bool(self._endings.get(id)),
            ),
            self._rights(client),
            request,
        )
        if verdict == "another_run" or verdict == "not_found" or live is None:
            raise self._declined("not_found" if isinstance(verdict, Go) else verdict)
        if isinstance(request, GiveUp):
            self._used.setdefault(id, set()).add(Name(client, request.key))
        if not isinstance(verdict, Go):
            raise self._declined(verdict, live, client)
        return live, verdict

    async def _ask[T](self, op: Op[T], id: str) -> T | Error:
        if self._owner is None:
            return "not_connected"
        try:
            return await op(self._owner, id)
        except NotSent:
            return "not_connected"
        except ConnectionError:
            return "unknown"
        except OSError:
            return "not_connected"
        except Refused as e:
            log.warning("the owner refused an op: %s", e)
            return "rejected"

    async def _ask_for[T](self, live: Live, held: Held, op: Op[T]) -> T | Error:
        answered = not held.answering
        outcome = await self._ask(op, live.call.id)
        if answered and _reason(outcome) == "not_holder":
            if live.held is held and not live.call.over:
                self._release(live, "refused")
            return "not_held"
        return outcome

    async def _ask_to_end(self, id: str, ending: Ending) -> calls.Outcome | Error:
        endings = self._endings[id]
        if ending not in endings:
            endings.append(ending)
        if ending.phone == "unasked":
            ending.phone = "asked"
        live = self._calls.get(id)
        held = None if live is None else live.held
        op = partial(calls.end, ref=ending.ref, held=held is not None)
        if live is None or held is None:
            outcome = await self._ask(op, id)
        else:
            outcome = await self._ask_for(live, held, op)
        if _error(outcome) in (None, "unknown"):
            ending.phone = "may have it"
        elif ending.phone == "asked":
            ending.phone = "unasked"
            if ending in endings:
                endings.remove(ending)
                if ending.wanted:
                    endings.append(ending)
        return outcome

    def _lasting(self, id: str) -> Ending | None:
        endings = self._endings.get(id, ())
        return next((ending for ending in endings if ending.lasts), None)

    def _want_no_end(self, id: str) -> None:
        endings = self._endings[id]
        for ending in endings:
            ending.wanted = False
        endings[:] = [ending for ending in endings if ending.phone != "unasked"]

    def _end_until_over(self, id: str, pause_s: float = 0) -> None:
        if (
            self._owner is not None
            and id not in self._until_over
            and self._lasting(id) is not None
        ):
            over = self._until_over[id] = asyncio.Event()
            self._spawn(self._see_it_end(id, over, pause_s))

    async def _see_it_end(self, id: str, over: asyncio.Event, pause_s: float) -> None:
        live = self._calls.get(id)
        if live is not None and live.held is not None and live.held.word is not None:
            await asyncio.wait({live.held.word})
        await self._end_until(id, over, lambda: self._lasting(id), pause_s)
        if self._until_over.get(id) is over:
            del self._until_over[id]

    def _spawn[T](self, work: Awaitable[T]) -> asyncio.Task[T]:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _make_hold(self, live: Live, name: Name, began: Began) -> Held:
        hold = Hold(secrets.token_hex(16), name, began)
        held = live.held = Held(hold, self._clock())
        self._used.setdefault(live.call.id, set()).add(name)
        self._change(live, hold=hold)
        return held

    def _part(self, live: Live, gone: Gone, why: str) -> None:
        held = live.held
        assert held is not None
        live.held = None
        held.ends(gone)
        self._keep(live, held, why)

    def _release(self, live: Live, why: str) -> None:
        self._stop_timers(live)
        live.since = None
        self._want_no_end(live.call.id)
        self._part(live, "released", why)
        log.info("no client holds call %s any more", live.call.id)
        self._change(live, hold=None)
        if live.call.state == "active":
            self._end_unheld(live.call.id)

    def _keep(self, live: Live, held: Held, why: str) -> None:
        past = Past(
            live.call.id,
            held.client,
            "incoming" if live.call.dial is None else "outgoing",
            held.hold.began,
            held.at,
            self._clock(),
            why,
            held.samples_in,
            held.samples_out,
        )
        self._holds.add(past)

    def _over(self, live: Live, why: Why) -> None:
        self._stop_timers(live)
        id = live.call.id
        self._change(live, state="ended", why=why)
        log.info("call %s ended: %s", id, why)
        self._tell_sound(live)
        self._calls[id] = self._calls.pop(id)
        ended = [id for id, other in self._calls.items() if other.call.over]
        for forgotten in ended[:-KEPT]:
            del self._calls[forgotten]
            for watcher in self._watchers:
                watcher.shown.discard(forgotten)
        if live.held is not None:
            self._part(live, "ended", why)

    def _tell_sound(self, live: Live) -> None:
        call, sound = live.call, live.sound
        held = call.hold is not None or sound.opened is not None
        if call.over and live.seat is None and held:
            log.info("call %s audio: %s", call.id, self._sounded(live))

    def _sounded(self, live: Live) -> str:
        sound = live.sound
        if sound.opened is None:
            return "never opened"
        opened, closed = (
            datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
            for at in (sound.opened, sound.closed or sound.opened)
        )
        return (
            f"opened {opened}, closed {closed},"
            f" the client sent {sound.spoken_s:.1f} s that were not silent,"
            f" {sound.late} samples arrived after the end with {live.call.why}"
        )

    async def answer(self, client: str, id: str, request: Answer) -> View:
        live, go = self._judged(client, id, request)
        if go is Go.ACT:
            held = self._make_hold(live, Name(client, request.key), "answer")
            held.word = asyncio.get_running_loop().create_future()
            self._spawn(self._answer(live, held, held.word))
        held = live.held
        assert held is not None
        if held.word is None:
            return view(live.call, client)
        if held.answering:
            word = await asyncio.shield(held.word)
            if isinstance(word, Declined):
                raise word
            return word
        word = held.word.result()
        if isinstance(word, Declined):
            raise self._declined(word.error, live, client)
        return view(live.call, client)

    async def _answer(self, live: Live, held: Held, word: asyncio.Future[Word]) -> None:
        op = partial(calls.answer, ref=_by(held.client))
        error = _error(await self._ask(op, live.call.id))
        if live.call.over:
            error = "ended"
        elif error in (None, "unknown"):
            self._count(live)
            self._leave_vacant(live)
            self._change(live)
        else:
            self._release(live, "refused")
        word.set_result(
            view(live.call, held.client)
            if error is None
            else self._declined(error, live, held.client)
        )

    def _count(self, live: Live) -> None:
        if live.since is None:
            live.since = asyncio.get_running_loop().time()
            self._limit(live, self._longest_s)

    def _limit(self, live: Live, longest_s: float) -> None:
        assert live.since is not None
        if live.longest is not None:
            live.longest.cancel()
        live.longest = asyncio.get_running_loop().call_at(
            live.since + longest_s, self._hang_up, live, "time_limit"
        )

    def _leave_vacant(self, live: Live) -> None:
        if live.vacant is None and (live.seat is None or not live.seat.open):
            live.vacant = asyncio.get_running_loop().call_later(
                REOPEN_S, self._hang_up, live, "unattended"
            )

    def _stop_vacant(self, live: Live) -> None:
        if live.vacant is not None:
            live.vacant.cancel()
            live.vacant = None

    def _stop_timers(self, live: Live) -> None:
        self._stop_vacant(live)
        if live.longest is not None:
            live.longest.cancel()
            live.longest = None

    async def end(self, client: str, id: str, request: End | GiveUp) -> View:
        live, go = self._judged(client, id, request)
        if go is Go.OVER:
            return view(live.call, client)
        held = live.held
        assert held is not None
        ending = Ending("client", _by(client))
        self._endings[id].append(ending)
        try:
            if held.word is not None and held.answering:
                await asyncio.wait({held.word})
                live, go = self._judged(client, id, request)
                if go is Go.OVER:
                    return view(live.call, client)
            error = _error(await self._ask_to_end(id, ending))
        finally:
            if ending.phone == "unasked" and ending in self._endings.get(id, ()):
                self._endings[id].remove(ending)
        self._end_until_over(id, RETRY_S)
        if live.call.over:
            return view(live.call, client)
        self._notice(live)
        if error is not None:
            raise self._declined(error, live, client)
        return view(live.call, client)

    async def decline(self, client: str, id: str, request: Decline) -> View:
        live, go = self._judged(client, id, request)
        if go is Go.ACT:
            ending = Ending("client", _by(client))
            error = _error(await self._ask_to_end(id, ending))
            self._end_until_over(id, RETRY_S)
            self._notice(live)
            if live.call.over or error is not None:
                live, go = self._judged(client, id, request)
            if go is Go.ACT and error is not None:
                raise self._declined(error, live, client)
        return view(live.call, client)

    def seconds_left(self, live: Live) -> int:
        if live.call.over or self._lasting(live.call.id) is not None:
            return 0
        if live.longest is None:
            return int(self._longest_s)
        left = live.longest.when() - asyncio.get_running_loop().time()
        return max(0, int(left))

    def hang_up(self, live: Live, held: Held) -> None:
        if live.held is held:
            self._hang_up(live, "client")

    def _hang_up(self, live: Live, cause: Cause) -> None:
        held, id = live.held, live.call.id
        if held is None or live.call.over or self._lasting(id) is not None:
            return
        by = held.client if cause == "client" else None
        self._endings[id].append(Ending(cause, _by(by), wanted=True))
        self._end_until_over(id)

    async def _end_until(
        self,
        id: str,
        over: asyncio.Event,
        wanted: Callable[[], Ending | None],
        pause_s: float = 0,
    ) -> None:
        owner = self._owner
        while True:
            if pause_s:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(over.wait(), pause_s)
            if owner is None or self._owner is not owner or over.is_set():
                return
            if (ending := wanted()) is None:
                return
            if _reason(await self._ask_to_end(id, ending)) == "unknown_call":
                return
            pause_s = RETRY_S

    def _rights(self, client: str) -> Client:
        return self._clients.get(client) or Client(client)

    def dialed(self, client: str, id: str) -> Placed:
        sending = self._sending
        if sending and (sending.dial.client, sending.dial.id) == (client, id):
            return self._shown_dial(sending.dial)
        return self._shown_dial(self._dials.named(client, id))

    def dialed_with(self, client: str, key: str) -> Placed:
        sending = self._sending_with(client, key)
        known = sending.dial if sending else self._dials.keyed(client, key)
        return self._shown_dial(known)

    def _sending_with(self, client: str, key: str) -> Sending | None:
        sending = self._sending
        if sending and (sending.dial.client, sending.dial.key) == (client, key):
            return sending
        return None

    def _shown_dial(self, dial: Dial | None) -> Placed:
        if dial is None:
            raise self._declined("not_found")
        live = None if dial.call is None else self._calls.get(dial.call)
        held = None if live is None else live.held
        made = held is not None and held.hold.began == "dial"
        return Placed(
            dial.id,
            dial.number,
            dial.state,
            dial.call,
            held.hold.value if held is not None and made else None,
            self._run,
            dial.reason,
        )

    async def dial(self, client: str, number: str, key: str) -> Placed:
        sending = self._sending_with(client, key)
        known = sending.dial if sending else self._dials.keyed(client, key)
        if known is None:
            sending = self._place_dial(client, number, key)
        elif known.number not in (number, shown(number, known.home or self._home)):
            raise self._declined("idempotency_conflict")
        elif sending is None:
            return self._shown_dial(known)
        return self._shown_dial(await asyncio.shield(sending.done))

    def _place_dial(self, client: str, number: str, key: str) -> Sending:
        right = self._rights(client).dial
        if right == "none" or self._home is None:
            raise self._declined("dial_not_allowed")
        try:
            plain = written(number, self._home)
        except ValueError:
            raise self._declined("invalid_number") from None
        standing = self._numbers.standing(plain)
        within = plain.startswith(self._home.country) or (
            right == "listed" and not plain.startswith("+")
        )
        if (
            not within
            or plain.startswith(self._never_dial)
            or standing is Standing.BLOCKED
            or (right == "listed" and standing is not Standing.LISTED)
        ):
            raise self._declined("number_not_allowed")
        if self._owner is None:
            raise self._declined("not_connected")
        if self._sending or any(not live.call.over for live in self._calls.values()):
            raise self._declined("busy")
        now = self._clock()
        if self._dials.since(now - DAY_S) >= self._dials_per_day:
            raise self._declined("dial_limit")
        dial = Dial(
            calls.new_request(),
            client,
            key,
            plain,
            self._home.country,
            "sent",
            prefix=self._home.prefix,
        )
        done: asyncio.Future[Dial] = asyncio.get_running_loop().create_future()
        sending = self._sending = Sending(dial, done)
        self._spawn(self._send(sending, self._owner, now))
        return sending

    async def _send(self, sending: Sending, owner: Connection, at: float) -> None:
        dial = sending.dial
        try:
            await asyncio.to_thread(self._dials.add, dial, at)
        except sqlite3.Error as e:
            log.error(
                "the disk did not take dial %s, so it is not sent: %s", dial.id, e
            )
            self._sending = None
            sending.done.set_exception(e)
            return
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
        self._dials.settle(dial)
        sending.done.set_result(dial)

    def _placed(self, event: calls.AnyEvent) -> Live | None:
        match event:
            case (
                calls.Dialing(request=request)
                | calls.DialedActive(request=request)
                | calls.DialedEnded(request=request)
            ) if self._sending is not None and self._sending.dial.id == request:
                return self._place(self._sending, event.call)
        return None

    def _place(self, sending: Sending, id: str) -> Live:
        dial = replace(sending.dial, state="placed", call=id)
        self._settle(sending, dial)
        log.info("call %s is dialed for client %s", id, dial.client)
        return self._begin(id, dial.number, "dialing", Name(dial.client, dial.key))

    def _take(self, live: Live, name: Name) -> None:
        self._part(live, "taken", "taken")
        self._limit(live, self._longest_taken_s)
        log.info("client %s took call %s", name.client, live.call.id)
        self._make_hold(live, name, "take")

    @asynccontextmanager
    async def attend(
        self, client: str, id: str, request: Open | Take
    ) -> AsyncGenerator[tuple[Live, Seat, CallAudio, View]]:
        live, go = self._judged(client, id, request)
        if go is Go.ACT and isinstance(request, Take):
            self._take(live, Name(client, request.key))
        held, taken = live.held, view(live.call, client)
        assert held is not None
        while live.seat is not None:
            live.seat.shut.set()
            await live.seat.left.wait()
            self._judged(client, id, request)
        seat = live.seat = Seat(held)
        self._seats.add(seat)
        try:
            audio = seat.audio = await self._open(live, client, request)
            try:
                self._judged(client, id, request)
                if live.sound.opened is None:
                    live.sound.opened = self._clock()
                seat.open = True
                self._stop_vacant(live)
                yield live, seat, audio, taken
            finally:
                if seat.open:
                    live.sound.closed = self._clock()
                if seat.hearing is None:
                    await audio.close()
                else:
                    await asyncio.wait({seat.hearing})
        finally:
            live.seat = None
            seat.left.set()
            if seat.hearing is None or seat.hearing.done():
                self._seats.discard(seat)
            else:
                seat.hearing.add_done_callback(lambda _: self._seats.discard(seat))
            self._tell_sound(live)
            if (
                live.since is not None
                and live.held is not None
                and not live.held.answering
                and not live.call.over
            ):
                self._leave_vacant(live)

    async def _open(self, live: Live, client: str, request: Open | Take) -> CallAudio:
        held, given = live.held, self._sides(client) is not None
        op = partial(calls.audio, ref=_by(client), given=given)
        assert held is not None
        for _ in range(BUSY_TRIES):
            opened = await self._ask_for(live, held, op)
            if isinstance(opened, CallAudio):
                return opened
            self._judged(client, live.call.id, request)
            if _reason(opened) != "busy":
                break
            await asyncio.sleep(BUSY_S)
        raise self._declined(_error(opened) or "unknown", live, client)

    def _sides(self, client: str) -> Sides | None:
        sides = self._rights(client).record
        return None if self._recordings is None or sides == "off" else sides

    def record(self, live: Live, held: Held, rate: int) -> Tape | None:
        id, sides = live.call.id, self._sides(held.client)
        if self._recordings is None or sides is None:
            return None
        try:
            tape = self._recordings.start(id, held.client, sides, rate, self._clock())
        except RuntimeError as e:
            log.error("call %s is not recorded: %s", id, e)
            return None
        self._taping += 1
        self._rested.clear()
        return tape

    def hears(self, reading: Awaitable[None]) -> asyncio.Task[None]:
        return self._spawn(reading)

    def recorded(self, tape: Tape, told: int | None) -> None:
        self._spawn(self._close(tape, told))

    async def rest(self) -> None:
        await self._rested.wait()

    async def _close(self, tape: Tape, told: int | None) -> None:
        try:
            await self._shelve(tape, told)
        finally:
            self._taping -= 1
            if not self._taping:
                self._rested.set()

    async def _shelve(self, tape: Tape, told: int | None) -> None:
        assert self._recordings is not None
        at = self._clock()
        recording = await asyncio.to_thread(self._recordings.end, tape, at, told)
        if tape.said:
            log.error("the encoder of a recording of call %s: %s", tape.call, tape.said)
        if recording is None:
            fate = "lost" if tape.id is None else "not closed"
            log.error("a recording of call %s is %s: %s", tape.call, fate, tape.error)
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
            try:
                unnoted = await asyncio.to_thread(self._recordings.unnoted)
            except sqlite3.Error as e:
                log.warning("the recordings without a note were not read: %s", e)
                return
            for recording in unnoted:
                owner = self._owner
                if owner is None:
                    return
                try:
                    await tell(owner, recording, "closed")
                except (OSError, Refused) as e:
                    log.warning(
                        "the owner did not take the hashes of recording %d: %s",
                        recording.id,
                        e,
                    )
                    return
                self._recordings.note(recording.id, self._clock())

    async def tend(self) -> None:
        if self._recordings is None:
            return
        if cut := await asyncio.to_thread(self._recordings.recover):
            log.warning("%d recordings were open when the service stopped", cut)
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
            except (sqlite3.Error, OSError) as e:
                log.error("the recordings were not tended: %s", e)
            await asyncio.sleep(SWEEP_S)


async def tell(owner: Connection, recording: Recording, event: calls.Noted) -> None:
    assert recording.pcm is not None and recording.sha is not None
    await calls.recording(
        owner,
        recording.call,
        event,
        recording.pcm,
        recording.sha,
        f"recording:{recording.id}",
        "closed" if recording.state == "closed" else "cut",
        recording.dropped,
        recording.missing,
    )


def _taped(recording: Recording) -> str:
    if recording.frames is None:
        return f"failed, and nothing is kept: {recording.reason}"
    return (
        f"{recording.condition}, client {recording.client}, {recording.sides},"
        f" {seconds(recording.frames, recording.rate)} s,"
        f" pcm sha256:{recording.pcm}, file sha256:{recording.sha}"
    )


def _reason(outcome: object) -> calls.Reason | None:
    return outcome.reason if isinstance(outcome, Failed) else None


def _error(outcome: calls.Outcome | Error) -> Error | None:
    match outcome:
        case Executed():
            return None
        case Unknown():
            return "unknown"
        case Failed(reason=reason):
            return ERRORS.get(reason, "rejected")
        case _:
            return outcome
