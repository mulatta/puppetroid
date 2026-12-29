import asyncio
import contextlib
import hashlib
import logging
import threading
from collections import Counter
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from puppetroid.adapter.chat.channel import (
    Adapter,
    Batch,
    Channel,
    Connected,
    Disconnected,
    FileChannel,
    Link,
    Lost,
    News,
    Open,
    Read,
    Ready,
    Sends,
)
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import (
    MAX_FILE,
    MAX_TOTAL,
    Files,
    picture_type,
)
from puppetroid.adapter.chat.model import (
    File,
    Item,
    Kept,
    Missing,
    NotKept,
    Offered,
    Parsed,
    ParseFailure,
    State,
    Stored,
)
from puppetroid.adapter.chat.outbox import (
    LIFETIME_S,
    FileSender,
    Sender,
    Turn,
    clock_ms,
    remove_ended,
)
from puppetroid.adapter.chat.status import Board, Down, Finding, Status, Up
from puppetroid.adapter.chat.store import Schema, Store

log = logging.getLogger(__name__)

IDLE_S = 1.0
WORTH_A_LINE = frozenset(Missing) - {
    Missing.CHAT_NOT_ALLOWED,
    Missing.NOT_CARRIED,
}


@dataclass(frozen=True, slots=True)
class Limits:
    max_file: int = MAX_FILE
    max_total: int = MAX_TOTAL
    read_s: float = 30.0


@dataclass(frozen=True, slots=True)
class Sending:
    lost: threading.Event
    texts: asyncio.Future[None]
    files: asyncio.Task[None] | None


@dataclass(frozen=True, slots=True)
class Service:
    database: Path
    adapter: Adapter
    link: Link
    feed: Feed
    wake: threading.Event
    board: Board
    files: Files
    bodies: Files
    limits: Limits
    sends_per_minute: int | None = None
    lifetime_ms: int = LIFETIME_S * 1000
    turn: Turn = field(default_factory=Turn)

    async def run(self) -> None:
        store = Store(self.database, self.adapter.schema)
        channel = self.adapter.channel(self.link)
        sweeping = asyncio.create_task(self._sweep(store))
        sweeping.add_done_callback(_cancel_on_failure(asyncio.current_task()))
        try:
            store.evict(self.limits.max_total)
            self.files.keep_only(store.kept_hashes())
            async with contextlib.aclosing(channel.receive(store)) as received:
                await self._attend(store, channel, received)
        finally:
            sweeping.cancel()
            try:
                await _ended(sweeping)
            finally:
                store.close()

    async def _sweep(self, store: Store) -> None:
        while True:
            remove_ended(store, self.bodies)
            await asyncio.sleep(IDLE_S)

    async def _attend(
        self, store: Store, channel: Channel, received: AsyncGenerator[News]
    ) -> None:
        sending = None
        gap = False
        reported: list[Finding] = []
        try:
            while True:
                step = asyncio.ensure_future(anext(received))
                try:
                    news = await asyncio.shield(step)
                except asyncio.CancelledError:
                    try:
                        await self._stop(sending)
                    finally:
                        sending = None
                        step.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await step
                    raise
                match news:
                    case Connected():
                        gap = False
                        self._post(owner=Up(clock_ms()))
                    case Ready():
                        owner = self.board.read().owner
                        if isinstance(owner, Up):
                            self._post(owner=replace(owner, device_ready=True))
                        reported = self._findings(store, self.board.read())
                        await channel.report(reported)
                    case Open(lost=lost):
                        sending = self._start(channel, lost)
                    case Disconnected():
                        await self._stop(sending)
                        sending = None
                        self._post(owner=Down(clock_ms()))
                    case Batch() if gap:
                        pass
                    case Batch() | Lost():
                        try:
                            status = await self._take(store, news)
                        except ConnectionError:
                            gap = True
                            continue
                        self.board.post(status)
                        await channel.committed(store)
                        findings = self._findings(store, status)
                        if findings != reported:
                            await channel.report(findings)
                            reported = findings
        finally:
            await self._stop(sending)

    def _post(self, **changes: object) -> None:
        self.board.post(replace(self.board.read(), **changes))

    def _findings(self, store: Store, status: Status) -> list[Finding]:
        return status.findings(store.halted(), self.adapter.title)

    async def _take(self, store: Store, news: Batch | Lost) -> Status:
        status = replace(self.board.read(), last_event_ms=clock_ms())
        match news:
            case Batch(parsed=parsed, write=write, read=read):
                files = await self._settle(store, parsed, read)
                match store.record(parsed, files, write):
                    case Stored(new=new, skipped=skipped):
                        status = replace(
                            status,
                            skipped=Counter(status.skipped) + Counter(skipped),
                        )
                        if any(
                            isinstance(file, Kept)
                            for kept in files.values()
                            for file in kept
                        ):
                            self.files.remove(store.evict(self.limits.max_total))
                        if new:
                            self.feed.publish(new[-1].seq)
                            self.wake.set()
                    case ParseFailure(reason=reason):
                        status = replace(
                            status,
                            parse_failures=Counter(status.parse_failures)
                            + Counter([reason]),
                        )
            case Lost(count=count):
                status = replace(status, dropped=status.dropped + count)
        return status

    async def _settle(
        self, store: Store, parsed: Parsed | ParseFailure, read: Read
    ) -> dict[str, list[File]]:
        if isinstance(parsed, ParseFailure) or not parsed.files or store.halted():
            return {}
        chat = parsed.messages[0]
        account = store.account_id()
        if account is not None and chat.account_id not in (None, account):
            return {}
        known = store.known(chat.chat_id, parsed.files)
        allowed = store.is_read(chat.chat_id)
        fetched: dict[str, File] = {}
        settled: dict[str, list[File]] = {}
        for message_id, offers in parsed.files.items():
            if message_id in known:
                continue
            settled[message_id] = []
            for offer in offers:
                if isinstance(offer, NotKept):
                    file = offer
                elif reason := _declined(offer, allowed, self.limits.max_file):
                    file = NotKept(reason, offer.mime, offer.size, offer.name)
                else:
                    content = offer.sha256 or offer.id
                    if content not in fetched:
                        fetched[content] = store.kept(content) or await self._read(
                            read, offer
                        )
                    file = replace(fetched[content], name=offer.name)
                if isinstance(file, NotKept) and file.reason in WORTH_A_LINE:
                    log.warning(
                        "a file of a message was not kept: %s", file.reason.value
                    )
                settled[message_id].append(file)
        return settled

    async def _read(self, read: Read, file: Offered) -> File:
        try:
            async with asyncio.timeout(self.limits.read_s):
                data = await read(file)
        except TimeoutError:
            return NotKept(Missing.TIMEOUT, file.mime, file.size)
        if isinstance(data, Missing):
            return NotKept(data, file.mime, file.size)
        size = len(data)
        if size > self.limits.max_file:
            return NotKept(Missing.TOO_LARGE, file.mime, size)
        mime = picture_type(data)
        if mime is None:
            return NotKept(Missing.UNSUPPORTED_TYPE, file.mime, size)
        sha256 = file.sha256 or hashlib.sha256(data).hexdigest()
        await asyncio.to_thread(self.files.write, sha256, (data,))
        return Kept(sha256, mime, size)

    def _start(self, channel: Channel, lost: threading.Event) -> Sending:
        task = asyncio.current_task()
        texts = asyncio.get_running_loop().run_in_executor(
            None,
            send_until_lost,
            self.database,
            self.adapter.schema,
            channel,
            lost,
            self.wake,
            self.feed,
            self.link.retry_s,
            self.sends_per_minute,
            self.lifetime_ms,
            self.turn,
        )
        texts.add_done_callback(_cancel_on_failure(task))
        if not isinstance(channel, FileChannel):
            return Sending(lost, texts, None)
        files = asyncio.create_task(self._send_files(channel))
        files.add_done_callback(_cancel_on_failure(task))
        return Sending(lost, texts, files)

    async def _send_files(self, channel: FileChannel) -> None:
        def changed(item: Item) -> None:
            self.feed.publish(item.seq)
            self.wake.set()

        with contextlib.closing(Store(self.database, self.adapter.schema)) as store:
            sender = FileSender(
                store,
                channel,
                self.bodies,
                changed,
                self.link.retry_s,
                self.turn,
                self.sends_per_minute,
            )
            while True:
                sent = await sender.send_next(clock_ms)
                if sent is None or sent.state is State.QUEUED:
                    await asyncio.sleep(IDLE_S)

    async def _stop(self, sending: Sending | None) -> None:
        if sending is not None:
            sending.lost.set()
            self.wake.set()
            if sending.files is None:
                await _ended(sending.texts)
            else:
                sending.files.cancel()
                await _ended(sending.texts, sending.files)


def _cancel_on_failure(
    task: asyncio.Task[object] | None,
) -> Callable[[asyncio.Future[None]], None]:
    def cancel(ended: asyncio.Future[None]) -> None:
        if not ended.cancelled() and ended.exception() is not None and task is not None:
            task.cancel()

    return cancel


async def _ended(*futures: asyncio.Future[None]) -> None:
    await asyncio.wait(futures)
    for future in futures:
        if not future.cancelled():
            future.result()


def _declined(file: Offered, chat_allowed: bool, max_file: int) -> Missing | None:
    if not chat_allowed:
        return Missing.CHAT_NOT_ALLOWED
    if file.mime is not None and not file.mime.startswith("image/"):
        return Missing.UNSUPPORTED_TYPE
    if file.size is not None and file.size > max_file:
        return Missing.TOO_LARGE
    return None


def send_until_lost(
    database: Path,
    schema: Schema,
    channel: Sends,
    lost: threading.Event,
    wake: threading.Event,
    feed: Feed,
    retry_s: float,
    sends_per_minute: int | None,
    lifetime_ms: int,
    turn: Turn,
) -> None:
    store = Store(database, schema)
    try:
        sender = Sender(store, channel, sends_per_minute, lifetime_ms, turn)
        while not lost.is_set():
            wake.clear()
            sent = sender.send_next(clock_ms)
            if sent is None:
                wake.wait(IDLE_S)
                continue
            feed.publish(sent.seq)
            if sent.state is State.QUEUED:
                lost.wait(retry_s)
    finally:
        store.close()
