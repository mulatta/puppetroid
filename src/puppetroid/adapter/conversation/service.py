import asyncio
import concurrent.futures
import logging
import threading
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from puppetroid.adapter import Connection, Mismatch, NotSent, Refused, connect
from puppetroid.adapter.conversation.feed import Feed
from puppetroid.adapter.conversation.files import (
    MAX_FILE,
    MAX_TOTAL,
    Files,
    picture_type,
)
from puppetroid.adapter.conversation.ingest import record
from puppetroid.adapter.conversation.model import (
    NOT_CONNECTED,
    App,
    Cursor,
    Kept,
    Missing,
    NotKept,
    Offered,
    Outcome,
    OwnerLost,
    Parsed,
    ParseFailure,
    ReplyResult,
    ReplyTarget,
    State,
    Stored,
)
from puppetroid.adapter.conversation.outbox import Sender, clock_ms
from puppetroid.adapter.conversation.status import Board, Down, Finding, Up
from puppetroid.adapter.conversation.store import Store

log = logging.getLogger(__name__)

IDLE_S = 1.0
REFUSED = "refused"
TOO_LONG = "too_long"
WORTH_A_LINE = frozenset(Missing) - {
    Missing.CHAT_NOT_ALLOWED,
    Missing.SENDER_NOT_ALLOWED,
}


@dataclass(frozen=True, slots=True)
class Link:
    socket: Path
    adapter: str
    retry_s: float = 5.0


@dataclass(frozen=True, slots=True)
class Limits:
    max_file: int = MAX_FILE
    max_total: int = MAX_TOTAL
    read_s: float = 30.0


class SocketOwner:
    def __init__(self, connection: Connection, loop: asyncio.AbstractEventLoop) -> None:
        self.lost = threading.Event()
        self._connection = connection
        self._loop = loop

    def reply(self, target: ReplyTarget, text: str) -> ReplyResult:
        call = self._connection.call(
            "notifications.reply",
            session=target.session,
            key=target.key,
            action=target.action,
            text=text,
        )
        try:
            result = asyncio.run_coroutine_threadsafe(call, self._loop).result()
        except NotSent:
            self.lost.set()
            return ReplyResult(Outcome.FAILED, NOT_CONNECTED)
        except (ConnectionError, concurrent.futures.CancelledError) as e:
            self.lost.set()
            raise OwnerLost from e
        except Refused:
            return ReplyResult(Outcome.FAILED, REFUSED)
        except ValueError:
            return ReplyResult(Outcome.FAILED, TOO_LONG)
        return ReplyResult(Outcome(result["outcome"]), result.get("reason"))


@dataclass(frozen=True, slots=True)
class Service:
    database: Path
    app: App
    link: Link
    feed: Feed
    wake: threading.Event
    board: Board
    files: Files
    limits: Limits

    async def run(self) -> None:
        store = Store(self.database)
        try:
            store.evict(self.limits.max_total)
            self.files.keep_only(store.kept_hashes())
            failure = None
            while True:
                try:
                    connection = await connect(self.link.adapter, self.link.socket)
                except (OSError, Refused) as e:
                    why = f"cannot reach the owner: {e}"
                else:
                    log.info("connected to the owner, device %s", connection.device)
                    failure = None
                    up = Up(clock_ms())
                    self._post(owner=up)
                    try:
                        await self._attend(connection, store, up)
                    except* (ConnectionError, Refused) as e:
                        why = f"lost the owner: {e.exceptions[0]}"
                    finally:
                        self._post(owner=Down(clock_ms()))
                        await connection.close()
                if why != failure:
                    log.warning("%s", why)
                failure = why
                await asyncio.sleep(self.link.retry_s)
        finally:
            store.close()

    def _post(self, **changes: object) -> None:
        self.board.post(replace(self.board.read(), **changes))

    async def _attend(self, connection: Connection, store: Store, up: Up) -> None:
        await connection.call("device.wait_ready")
        self._post(owner=replace(up, device_ready=True))
        reported = self.board.read().findings(store.halted(), self.app.title)
        await connection.call("health.report", findings=reported)
        await connection.call("notifications.subscribe")
        log.info("subscribed to notifications")
        owner = SocketOwner(connection, asyncio.get_running_loop())
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self._receive(connection, store, reported))
            tasks.create_task(self._send(owner))

    async def _receive(
        self, connection: Connection, store: Store, reported: list[Finding]
    ) -> None:
        acked: Cursor | None = None
        while True:
            event = await connection.event()
            status = replace(self.board.read(), last_event_ms=clock_ms())
            match event["event"]:
                case "posted":
                    parsed = self.app.parse(event)
                    files = await self._settle(connection, store, event, parsed)
                    match record(store, event, parsed, files):
                        case Stored(new=new, skipped=skipped):
                            status = replace(
                                status,
                                skipped=Counter(status.skipped) + Counter(skipped),
                            )
                            if any(isinstance(file, Kept) for file in files.values()):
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
                case "removed":
                    store.forget_target(event["session"], event["key"])
                case "dropped":
                    status = replace(status, dropped=status.dropped + event["count"])
            self.board.post(status)
            cursor = store.cursor()
            if cursor is not None and cursor != acked:
                await connection.call(
                    "notifications.ack", session=cursor.session, seq=cursor.seq
                )
                acked = cursor
            findings = status.findings(store.halted(), self.app.title)
            if findings != reported:
                await connection.call("health.report", findings=findings)
                reported = findings

    async def _settle(
        self,
        connection: Connection,
        store: Store,
        event: dict[str, Any],
        parsed: Parsed | ParseFailure,
    ) -> dict[str, Kept | NotKept]:
        if isinstance(parsed, ParseFailure) or not parsed.files or store.halted():
            return {}
        chat = parsed.messages[0]
        account = store.account_id()
        if account is not None and chat.account_id not in (None, account):
            return {}
        known = store.known(chat.chat_id, parsed.files)
        allowed = store.allowed(chat.chat_id) and chat.chat_id in store.assigned()
        senders = {said.message_id: said.sender_key for said in parsed.messages}
        read: dict[str, Kept | NotKept] = {}
        settled: dict[str, Kept | NotKept] = {}
        for message_id, offer in parsed.files.items():
            if message_id in known:
                continue
            if isinstance(offer, NotKept):
                file = offer
            elif reason := _declined(
                offer,
                allowed,
                store.admits(chat.chat_id, senders[message_id]),
                self.limits.max_file,
            ):
                file = NotKept(reason, offer.mime, offer.size)
            else:
                if offer.sha256 not in read:
                    read[offer.sha256] = store.kept(offer.sha256) or await self._read(
                        connection, event, offer
                    )
                file = read[offer.sha256]
            if isinstance(file, NotKept) and file.reason in WORTH_A_LINE:
                log.warning("a file of a message was not kept: %s", file.reason.value)
            settled[message_id] = file
        return settled

    async def _read(
        self, connection: Connection, event: dict[str, Any], file: Offered
    ) -> Kept | NotKept:
        described = {"id": file.id, "size": file.size, "sha256": file.sha256}
        try:
            async with asyncio.timeout(self.limits.read_s):
                data = await connection.media(event["session"], event["seq"], described)
        except Refused:
            return NotKept(Missing.GONE, file.mime, file.size)
        except Mismatch:
            return NotKept(Missing.MISMATCH, file.mime, file.size)
        except TimeoutError:
            return NotKept(Missing.TIMEOUT, file.mime, file.size)
        mime = picture_type(data)
        if mime is None:
            return NotKept(Missing.UNSUPPORTED_TYPE, file.mime, file.size)
        await asyncio.to_thread(self.files.write, file.sha256, data)
        return Kept(file.sha256, mime, file.size)

    async def _send(self, owner: SocketOwner) -> None:
        sending = asyncio.get_running_loop().run_in_executor(
            None,
            send_until_lost,
            self.database,
            owner,
            self.wake,
            self.feed,
            self.link.retry_s,
        )
        try:
            await asyncio.shield(sending)
        finally:
            owner.lost.set()
            self.wake.set()
            await sending


def _declined(
    file: Offered, chat_allowed: bool, sender_allowed: bool, max_file: int
) -> Missing | None:
    if not chat_allowed:
        return Missing.CHAT_NOT_ALLOWED
    if not sender_allowed:
        return Missing.SENDER_NOT_ALLOWED
    if file.mime is not None and not file.mime.startswith("image/"):
        return Missing.UNSUPPORTED_TYPE
    if file.size > max_file:
        return Missing.TOO_LARGE
    return None


def send_until_lost(
    database: Path,
    owner: SocketOwner,
    wake: threading.Event,
    feed: Feed,
    retry_s: float,
) -> None:
    store = Store(database)
    try:
        sender = Sender(store, owner)
        while not owner.lost.is_set():
            wake.clear()
            sent = sender.send_next(clock_ms())
            if sent is None:
                wake.wait(IDLE_S)
                continue
            feed.publish(sent.seq)
            if sent.state is State.QUEUED:
                owner.lost.wait(retry_s)
    finally:
        store.close()
