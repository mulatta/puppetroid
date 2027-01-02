import asyncio
import math
import secrets
import time
from collections import deque
from collections.abc import Callable, Coroutine, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from .adapter.access import Macro
from .adapter.request import IN_USE, NO_LEASE, SCREEN_IN_USE, TIMED_OUT
from .audit import HoldEnd
from .cut import ACTION, Action
from .peer import Cli, Holder, Peer
from .phone import Popup
from .reconcile import CommandFailed

TAKEN = "the phone was taken"


class LeaseError(Exception):
    def __init__(self, error: str, reason: str | None = None):
        super().__init__(error)
        self.reason = reason


class Taken(LeaseError):
    def __init__(self) -> None:
        super().__init__(TAKEN)


class State(StrEnum):
    IDLE = "idle"
    RECONCILING = "reconciling"
    LEASED = "leased"
    DRAINING = "draining"
    SINGLE = "single"


class Server(StrEnum):
    STOPPED = "stopped"
    STARTED = "started"
    SERVING = "serving"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Ended:
    why: str
    reason: str | None = None


REFUSED = Ended(IN_USE, SCREEN_IN_USE)


@dataclass(eq=False)
class Lease:
    device: str
    holder: Peer
    timeout: int
    macro: Macro | None = None
    unless_in_use: bool = False
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    ops: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended: Ended | None = None
    used: bool = False
    expires: float = math.inf
    timer: asyncio.TimerHandle | None = None
    opened: int | None = None


@dataclass(eq=False)
class Hold:
    holder: Holder
    idle: int
    timeout: float
    taken: bool = False
    stopped: bool = False
    sure: asyncio.Future[None] | None = None
    began: float = math.inf
    rested: float | None = None
    timer: asyncio.TimerHandle | None = None

    def set_timer(self, timer: asyncio.TimerHandle | None) -> None:
        if self.timer is not None:
            self.timer.cancel()
        self.timer = timer


@dataclass(eq=False)
class Single:
    run: Callable[[], Coroutine[Any, Any, None]]
    answer: asyncio.Future[Any]
    holder: Peer | None = None
    hold: Hold | None = None
    op: str | None = None
    acts: bool = True


class Stale(Exception):
    def __init__(
        self,
        version: int,
        popup: Popup | None = None,
        screen: dict[str, Any] | None = None,
    ):
        super().__init__(f"the screen changed since version {version}")
        self.version = version
        self.popup = popup
        self.screen = screen


RECONCILE: Literal["reconcile"] = "reconcile"
type Party = Lease | Single | Literal["reconcile"]


@dataclass
class DeviceTurn:
    state: State = State.IDLE
    user: Lease | Hold | None = None
    waiting: deque[Party] = field(default_factory=deque)
    server: Server = Server.UNKNOWN
    phone: str | None = None
    connection: int = 0
    version: int = field(default_factory=lambda: secrets.randbits(52))
    idle: asyncio.TimerHandle | None = None
    running: asyncio.Lock = field(default_factory=asyncio.Lock)
    action: Action | None = None

    def ask(self, party: Party) -> None:
        if party not in self.waiting:
            self.waiting.append(party)
            self._refuse_while_in_use()

    def used_by_another(self, holder: Peer) -> bool:
        if self.user is None or self.state is State.DRAINING:
            return False
        return self.user.holder != holder

    def _refuse_while_in_use(self) -> None:
        for lease in list(self.waiting):
            if (
                isinstance(lease, Lease)
                and lease.unless_in_use
                and self.used_by_another(lease.holder)
            ):
                self._drop(lease, REFUSED)

    def _drop(self, lease: Lease, ended: Ended) -> None:
        lease.ended = ended
        self.waiting.remove(lease)
        lease.settled.set()

    def _next(self) -> Party | None:
        hold = self.hold
        if hold is None:
            return self.waiting[0] if self.waiting else None
        own = next(self._of(hold), None)
        if hold.taken:
            return own
        of_cli = (p for p in self.leases() if isinstance(p.holder, Cli))
        return next(of_cli, None) or own

    def _of(self, hold: Hold) -> Iterator[Lease | Single]:
        for party in self.waiting:
            if party != RECONCILE and party.holder == hold.holder:
                yield party

    def grant(self) -> Party | None:
        party = self._next()
        if self.state is not State.IDLE or party is None:
            return None
        self.waiting.remove(party)
        self.set_idle(None)
        if isinstance(party, Lease):
            self.state = State.LEASED
            self.end_hold()
            self.user = party
            party.settled.set()
            if self.serving:
                self.server_may_run()
                party.used = True
        elif isinstance(party, Single):
            self.state = State.SINGLE
            self.action = Action(party.op, party.holder)
            if self.hold is None:
                if party.hold is not None:
                    party.hold.began = time.monotonic()
                    self.user = party.hold
            elif party.acts if self.hold.taken else party.hold is not None:
                self.hold.rested = None
        else:
            self.state = State.RECONCILING
            self.action = Action("device.reconcile", None)
        self._refuse_while_in_use()
        return party

    @contextmanager
    def acting(self, action: Action) -> Generator[None]:
        self.action = action
        token = ACTION.set(action)
        try:
            yield
        except (CommandFailed, ValueError, OSError) as e:
            if action.cut:
                raise action.cut from e
            raise
        finally:
            self.action = None
            ACTION.reset(token)

    def take(self, hold: Hold) -> None:
        self.end_hold()
        hold.began = time.monotonic()
        self.user = hold
        self.version += 1

    def withdraw(self, party: Party) -> None:
        if party in self.waiting:
            self.waiting.remove(party)

    def require(self, lease: Lease) -> None:
        if self.state is not State.LEASED or self.user is not lease:
            raise LeaseError(NO_LEASE if lease.ended is None else lease.ended.why)
        if time.monotonic() >= lease.expires:
            raise LeaseError(TIMED_OUT)

    def end(self, lease: Lease, why: str) -> bool:
        if lease.ended:
            return False
        if lease.timer is not None:
            lease.timer.cancel()
            lease.timer = None
        if self.user is not lease:
            self._drop(lease, Ended(why))
            return False
        lease.ended = Ended(why)
        self.state = State.DRAINING
        return True

    @property
    def hold(self) -> Hold | None:
        return self.user if isinstance(self.user, Hold) else None

    def hold_ends(self, hold: Hold) -> tuple[float, HoldEnd]:
        longest = hold.began + hold.timeout
        busy = hold.rested is None or any(
            not hold.taken or isinstance(party, Single) and party.acts
            for party in self._of(hold)
        )
        idle = math.inf if busy else hold.rested + hold.idle
        return (idle, "idle") if idle < longest else (longest, "timeout")

    def end_hold(self) -> None:
        hold = self.hold
        if hold is None:
            return
        hold.set_timer(None)
        self.user = None
        own = list(self._of(hold))
        self.waiting = deque([p for p in self.waiting if p not in own] + own)

    def finish(self) -> None:
        self.state = State.IDLE
        if self.hold is None:
            self.user = None
        elif self.hold.rested is None:
            self.hold.rested = time.monotonic()

    def singles(self) -> list[Single]:
        return [party for party in self.waiting if isinstance(party, Single)]

    def leases(self) -> list[Lease]:
        held = [self.user] if isinstance(self.user, Lease) else []
        return held + [party for party in self.waiting if isinstance(party, Lease)]

    @property
    def reconcile_pending(self) -> bool:
        return self.state is State.RECONCILING or RECONCILE in self.waiting

    @property
    def serving(self) -> bool:
        return self.server is Server.SERVING

    @property
    def started(self) -> bool:
        return self.server in (Server.STARTED, Server.SERVING)

    @property
    def unconfirmed(self) -> bool:
        return self.server is not Server.STOPPED

    def set_idle(self, idle: asyncio.TimerHandle | None) -> None:
        if self.idle is not None:
            self.idle.cancel()
        self.idle = idle

    def cool(self) -> bool:
        self.set_idle(None)
        if self.state is not State.IDLE or not self.serving:
            return False
        self.state = State.SINGLE
        return True

    def server_may_run(self) -> None:
        self.server = Server.STARTED

    def server_started(self, connection: int) -> None:
        if connection == self.connection:
            self.server = Server.SERVING

    def server_stopped(self, connection: int) -> None:
        if connection == self.connection:
            self.server = Server.STOPPED

    def disconnected(self) -> None:
        self.phone = None
        self.connection += 1
        self.version += 1
        self.server = Server.UNKNOWN
