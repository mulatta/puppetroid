import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol, runtime_checkable

from puppetroid.adapter.chat.model import Missing, Offered, Parsed, ParseFailure
from puppetroid.adapter.chat.status import Finding
from puppetroid.adapter.chat.store import Schema, Store, Write
from puppetroid.adapter.screen import Selector

type Claim = Callable[[], bool]
type Read = Callable[[Offered], Awaitable[bytes | Missing]]


@dataclass(frozen=True, slots=True)
class Link:
    socket: Path
    adapter: str
    retry_s: float = 5.0


@dataclass(frozen=True, slots=True)
class Connected:
    pass


@dataclass(frozen=True, slots=True)
class Ready:
    pass


@dataclass(frozen=True, slots=True)
class Open:
    lost: threading.Event


@dataclass(frozen=True, slots=True)
class Disconnected:
    pass


@dataclass(frozen=True, slots=True)
class Batch:
    parsed: Parsed | ParseFailure
    write: Write
    read: Read


@dataclass(frozen=True, slots=True)
class Lost:
    count: int


type News = Connected | Ready | Open | Disconnected | Batch | Lost


@dataclass(frozen=True, slots=True)
class Executed:
    pass


@dataclass(frozen=True, slots=True)
class Failed:
    reason: str | None


@dataclass(frozen=True, slots=True)
class Unknown:
    pass


@dataclass(frozen=True, slots=True)
class Retry:
    reason: str


type SendResult = Executed | Failed | Unknown | Retry


@dataclass(frozen=True, slots=True)
class Waits:
    reason: str


@dataclass(frozen=True, slots=True)
class Ends:
    reason: str


type Unclaimed = Waits | Ends


class Sends(Protocol):
    def send(self, store: Store, chat_id: str, text: str, ref: str) -> SendResult: ...


class Channel(Sends, Protocol):
    def receive(self, store: Store) -> AsyncGenerator[News]: ...

    async def committed(self, store: Store) -> None: ...

    async def report(self, findings: list[Finding]) -> None: ...


@runtime_checkable
class FileChannel(Channel, Protocol):
    async def send_file(
        self,
        store: Store,
        chat_id: str,
        name: str,
        body: BinaryIO,
        ref: str,
        claim: Claim,
    ) -> SendResult | Unclaimed | None: ...


class Adapter(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def schema(self) -> Schema: ...

    @property
    def kind(self) -> Callable[[str], str]: ...

    @property
    def truncated(self) -> Callable[[str], bool]: ...

    def channel(self, link: Link) -> Channel: ...


@runtime_checkable
class FileAdapter(Adapter, Protocol):
    @property
    def refuses(self) -> Callable[[str], bool]: ...

    def channel(self, link: Link) -> FileChannel: ...


type Sharing = Callable[[Sequence[Selector]], FileAdapter]
