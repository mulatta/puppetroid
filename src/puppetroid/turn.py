import asyncio
import math
import secrets
import time
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from .adapter.access import Macro
from .adapter.request import NO_LEASE, TIMED_OUT
from .files import Files
from .peer import Peer


class LeaseError(Exception):
    pass


class State(StrEnum):
    IDLE = "idle"
    RECONCILING = "reconciling"
    LEASED = "leased"
    DRAINING = "draining"
    SINGLE = "single"


class Server(StrEnum):
    STOPPED = "stopped"
    SERVING = "serving"
    UNKNOWN = "unknown"


@dataclass(eq=False)
class Lease:
    device: str
    holder: Peer
    timeout: int
    macro: Macro | None = None
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    ops: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended: str | None = None
    used: bool = False
    expires: float = math.inf
    timer: asyncio.TimerHandle | None = None
    opened: int | None = None
    files: Files = field(default_factory=Files)


@dataclass(eq=False)
class Single:
    run: Callable[[], Coroutine[Any, Any, None]]
    answer: asyncio.Future[Any]


class Stale(Exception):
    def __init__(
        self,
        version: int,
        popup: str | None = None,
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
    holder: Lease | None = None
    waiting: deque[Party] = field(default_factory=deque)
    server: Server = Server.UNKNOWN
    connection: int = 0
    version: int = field(default_factory=lambda: secrets.randbits(52))
    idle: asyncio.TimerHandle | None = None

    def ask(self, party: Party) -> None:
        if party not in self.waiting:
            self.waiting.append(party)

    def grant(self) -> Party | None:
        if self.state is not State.IDLE or not self.waiting:
            return None
        party = self.waiting.popleft()
        self.set_idle(None)
        if isinstance(party, Lease):
            self.state = State.LEASED
            self.holder = party
            party.settled.set()
            if self.serving:
                self.server_may_run()
                party.used = True
        elif isinstance(party, Single):
            self.state = State.SINGLE
        else:
            self.state = State.RECONCILING
        return party

    def withdraw(self, party: Party) -> None:
        if party in self.waiting:
            self.waiting.remove(party)

    def require(self, lease: Lease) -> None:
        if self.state is not State.LEASED or self.holder is not lease:
            raise LeaseError(lease.ended or NO_LEASE)
        if time.monotonic() >= lease.expires:
            raise LeaseError(TIMED_OUT)

    def end(self, lease: Lease, why: str) -> bool:
        if lease.ended:
            return False
        lease.ended = why
        if lease.timer is not None:
            lease.timer.cancel()
            lease.timer = None
        if self.holder is not lease:
            self.waiting.remove(lease)
            lease.settled.set()
            return False
        self.state = State.DRAINING
        return True

    def finish(self) -> None:
        self.state = State.IDLE
        self.holder = None

    def singles(self) -> list[Single]:
        return [party for party in self.waiting if isinstance(party, Single)]

    def leases(self) -> list[Lease]:
        held = [self.holder] if self.holder else []
        return held + [party for party in self.waiting if isinstance(party, Lease)]

    @property
    def reconcile_pending(self) -> bool:
        return self.state is State.RECONCILING or RECONCILE in self.waiting

    @property
    def serving(self) -> bool:
        return self.server is Server.SERVING

    @property
    def unconfirmed(self) -> bool:
        return self.server is not Server.STOPPED

    def set_idle(self, idle: asyncio.TimerHandle | None) -> None:
        if self.idle is not None:
            self.idle.cancel()
        self.idle = idle

    def cool(self) -> bool:
        self.set_idle(None)
        if self.state is not State.IDLE or self.waiting or not self.serving:
            return False
        self.state = State.SINGLE
        return True

    def server_may_run(self) -> None:
        self.server = Server.UNKNOWN

    def server_started(self, connection: int) -> None:
        if connection == self.connection:
            self.server = Server.SERVING

    def server_stopped(self, connection: int) -> None:
        if connection == self.connection:
            self.server = Server.STOPPED

    def disconnected(self) -> None:
        self.connection += 1
        self.version += 1
        self.server = Server.UNKNOWN
