import asyncio
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal


class LeaseError(Exception):
    pass


class State(StrEnum):
    IDLE = "idle"
    RECONCILING = "reconciling"
    LEASED = "leased"
    DRAINING = "draining"


class Server(StrEnum):
    STOPPED = "stopped"
    SERVING = "serving"
    UNKNOWN = "unknown"


@dataclass(eq=False)
class Lease:
    device: str
    adapter: str
    timeout: int
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    ops: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended: str | None = None
    used: bool = False


RECONCILE: Literal["reconcile"] = "reconcile"
type Party = Lease | Literal["reconcile"]


@dataclass
class DeviceTurn:
    state: State = State.IDLE
    holder: Lease | None = None
    waiting: deque[Party] = field(default_factory=deque)
    owes_restore: bool = False
    server: Server = Server.UNKNOWN

    def ask(self, party: Party) -> None:
        if party not in self.waiting:
            self.waiting.append(party)

    def grant(self) -> Party | None:
        if self.state is not State.IDLE or not self.waiting:
            return None
        party = self.waiting.popleft()
        if isinstance(party, Lease):
            self.state = State.LEASED
            self.holder = party
            party.settled.set()
        else:
            self.state = State.RECONCILING
        return party

    def require(self, lease: Lease) -> None:
        if self.state is not State.LEASED or self.holder is not lease:
            raise LeaseError(lease.ended or "this op needs lease.open first")

    def end(self, lease: Lease, why: str, restore: bool) -> bool:
        if lease.ended:
            return False
        lease.ended = why
        if self.holder is not lease:
            self.waiting.remove(lease)
            lease.settled.set()
            return False
        self.state = State.DRAINING
        self.owes_restore = restore
        return True

    def finish(self) -> None:
        self.state = State.IDLE
        self.holder = None
        self.owes_restore = False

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

    def server_may_run(self) -> None:
        self.server = Server.UNKNOWN

    def server_started(self) -> None:
        self.server = Server.SERVING

    def server_stopped(self) -> None:
        self.server = Server.STOPPED
