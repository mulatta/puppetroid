import asyncio
import concurrent.futures
import contextlib
import mimetypes
import sqlite3
import threading
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import BinaryIO, Protocol

from puppetroid.adapter import (
    Connection,
    Mismatch,
    NotSent,
    Refused,
    connect,
    notifications,
)
from puppetroid.adapter.chat.channel import (
    Batch,
    Claim,
    Connected,
    Disconnected,
    Ends,
    Executed,
    Failed,
    Link,
    Lost,
    News,
    Open,
    Ready,
    Retry,
    SendResult,
    Unclaimed,
    Unknown,
)
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    File,
    Missing,
    NotKept,
    Offered,
    Parsed,
    ParseFailure,
    Stored,
)
from puppetroid.adapter.chat.status import Finding
from puppetroid.adapter.chat.store import Schema, Store, Write
from puppetroid.adapter.notifications import (
    Dropped,
    Event,
    Media,
    Notifications,
    Outcome,
    Posted,
    Ran,
    Removed,
    ReplyTarget,
    Unavailable,
    reply_target,
    share_target,
)
from puppetroid.adapter.request import SCREEN_IN_USE
from puppetroid.adapter.screen import KEYS, Device, Selector, SharedFile
from puppetroid.adapter.screen import Failed as NotDone

NO_REPLY_TARGET = "no_reply_target"
NOT_CONNECTED = "not_connected"
SESSION_ENDED = "session_ended"
UNKNOWN_KEY = "unknown_key"
REFUSED = "refused"
TOO_LONG = "too_long"
SHARE = "share"
PASSING = frozenset({"locked", "asleep", "lost"})
REFUSED_UNSHARED = frozenset({"unknown_file", "incomplete", "lost", NOT_CONNECTED})
TYPES = mimetypes.MimeTypes()
LOOK_S = 30
LOOK_AGAIN_S = 0.1
NAMES = {field: key for key, field in KEYS.items()}

TARGETS = """
CREATE TABLE notification_targets (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    session TEXT NOT NULL,
    key TEXT NOT NULL,
    action INTEGER NOT NULL
) STRICT;
"""

SHORTCUTS = """
CREATE TABLE notification_shortcuts (
    chat_id TEXT PRIMARY KEY REFERENCES chats ON DELETE CASCADE,
    shortcut TEXT NOT NULL
) STRICT;
CREATE VIEW sendable AS
    SELECT chat_id, 'text' AS payload FROM notification_targets
    UNION ALL SELECT chat_id, 'file' FROM notification_shortcuts;
"""

SCHEMA = Schema(
    tables=f"""
CREATE TABLE cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session TEXT NOT NULL,
    seq INTEGER NOT NULL
) STRICT;
{TARGETS}
{SHORTCUTS}
""",
    waiting=NO_REPLY_TARGET,
    upgrades=MappingProxyType(
        {
            10: f"""
{TARGETS}
INSERT INTO notification_targets (chat_id, session, key, action)
    SELECT chat_id, reply_session, reply_key, reply_action FROM chats
    WHERE reply_session IS NOT NULL AND reply_key IS NOT NULL
        AND reply_action IS NOT NULL;
""",
            19: f"DROP VIEW IF EXISTS sendable;{SHORTCUTS}",
        }
    ),
)


@dataclass(frozen=True, slots=True)
class Cursor:
    session: str
    seq: int


class Source(Protocol):
    def events(self) -> AsyncGenerator[Event]: ...

    async def ack(self, session: str, seq: int) -> None: ...

    async def report(self, findings: list[Finding]) -> None: ...

    async def reply(self, target: ReplyTarget, text: str, ref: str) -> Outcome: ...

    async def media(self, posted: Posted, media: Media) -> bytes: ...


@dataclass(frozen=True, slots=True)
class App:
    name: str
    title: str
    parse: Callable[[Mapping[str, object]], Parsed | ParseFailure]
    kind: Callable[[str], str]
    truncated: Callable[[str], bool]

    @property
    def schema(self) -> Schema:
        return SCHEMA

    def channel(self, link: Link) -> "NotificationChannel":
        return NotificationChannel(
            self, Notifications(link.adapter, link.socket, link.retry_s)
        )

    def sharing(
        self, refuses: Callable[[str], bool], shown: Sequence[Selector]
    ) -> "SharingApp":
        return SharingApp(
            self.name,
            self.title,
            self.parse,
            self.kind,
            self.truncated,
            refuses,
            shown,
        )


class NotificationChannel:
    def __init__(self, app: App, source: Source) -> None:
        self._app = app
        self._source = source
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lost = threading.Event()

    async def receive(self, store: Store) -> AsyncGenerator[News]:
        self._loop = asyncio.get_running_loop()
        async with contextlib.aclosing(self._source.events()) as events:
            async for event in events:
                match event:
                    case notifications.Connected():
                        yield Connected()
                    case notifications.Ready():
                        yield Ready()
                    case notifications.Subscribed():
                        self._lost = threading.Event()
                        yield Open(self._lost)
                    case notifications.Disconnected():
                        self._lost.set()
                        yield Disconnected()
                    case Posted():
                        yield self._batch(event)
                    case Removed():
                        pass
                    case Dropped(count=count):
                        yield Lost(count)

    async def committed(self, store: Store) -> None:
        stored = cursor(store)
        if stored is not None:
            await self._source.ack(stored.session, stored.seq)

    async def report(self, findings: list[Finding]) -> None:
        await self._source.report(findings)

    def send(self, store: Store, chat_id: str, text: str, ref: str) -> SendResult:
        row = store.db.execute(
            "SELECT session, key, action, (SELECT seq FROM cursor) AS seq"
            " FROM notification_targets WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        if row is None:
            return Retry(NO_REPLY_TARGET)
        if self._loop is None:
            return Retry(NOT_CONNECTED)
        target = ReplyTarget(row["session"], row["key"], row["action"])
        call = self._source.reply(target, text, ref)
        try:
            outcome = asyncio.run_coroutine_threadsafe(call, self._loop).result()
        except NotSent:
            self._lost.set()
            return Retry(NOT_CONNECTED)
        except (ConnectionError, concurrent.futures.CancelledError):
            self._lost.set()
            return Unknown()
        except Refused:
            return Failed(REFUSED)
        except ValueError:
            return Failed(TOO_LONG)
        match outcome.ran:
            case Ran.EXECUTED:
                return Executed()
            case Ran.UNKNOWN:
                return Unknown()
        if outcome.reason == SESSION_ENDED:
            with store.transaction() as db:
                db.execute(
                    "DELETE FROM notification_targets WHERE session = ?",
                    (target.session,),
                )
            return Retry(SESSION_ENDED)
        if outcome.reason == UNKNOWN_KEY:
            with store.transaction() as db:
                db.execute(
                    "DELETE FROM notification_targets WHERE session = ? AND key = ?"
                    " AND (SELECT seq FROM cursor) IS ?",
                    (target.session, target.key, row["seq"]),
                )
            return Retry(NO_REPLY_TARGET)
        if outcome.reason == NOT_CONNECTED:
            return Retry(NOT_CONNECTED)
        return Failed(outcome.reason)

    def _batch(self, posted: Posted) -> Batch:
        parsed = self._app.parse(posted.event)

        async def read(offer: Offered) -> bytes | Missing:
            assert offer.sha256 is not None and offer.size is not None
            media = Media(offer.id, offer.sha256, offer.size, offer.mime)
            try:
                return await self._source.media(posted, media)
            except Refused:
                return Missing.GONE
            except Mismatch:
                return Missing.MISMATCH

        return Batch(parsed, _rows(posted, parsed), read)


@dataclass(frozen=True, slots=True)
class SharingApp(App):
    refuses: Callable[[str], bool]
    shown: Sequence[Selector]

    def channel(self, link: Link) -> "SharingChannel":
        source = Notifications(link.adapter, link.socket, link.retry_s)
        return SharingChannel(self, source, link)


class SharingChannel(NotificationChannel):
    def __init__(self, app: SharingApp, source: Source, link: Link) -> None:
        super().__init__(app, source)
        self._shown = [
            {NAMES[field]: value for field, value in node.items()} for node in app.shown
        ]
        self._link = link

    async def send_file(
        self,
        store: Store,
        chat_id: str,
        name: str,
        body: BinaryIO,
        ref: str,
        claim: Claim,
    ) -> SendResult | Unclaimed | None:
        shortcut = store.db.execute(
            "SELECT shortcut FROM notification_shortcuts WHERE chat_id = ?", (chat_id,)
        ).fetchone()["shortcut"]
        mime, packed = TYPES.guess_type(name)
        if mime is None or packed is not None:
            mime = "application/octet-stream"
        phone = await connect(self._link.adapter, self._link.socket)
        try:
            async with (
                phone.put_file(name, mime, body) as file,
                phone.screen(SHARE, unless_in_use=True) as screen,
            ):
                await self._shows(screen)
                if not claim():
                    return None
                return await self._share(phone, screen, shortcut, file, ref)
        except Refused as e:
            if e.reason != SCREEN_IN_USE:
                raise
            return Ends(e.reason)
        finally:
            await phone.close()

    async def _share(
        self,
        phone: Connection,
        screen: Device,
        shortcut: str,
        file: SharedFile,
        ref: str,
    ) -> SendResult:
        try:
            shared = await screen.share(shortcut, [file], ref)
        except Refused as e:
            return Retry(e.reason) if e.reason in REFUSED_UNSHARED else Unknown()
        match shared:
            case {"outcome": "failed", "reason": reason} if reason in PASSING:
                return Retry(reason)
            case {"outcome": "failed"}:
                return Failed(shared.get("reason"))
        try:
            seen = shared["outcome"] == "executed" and await self._sent(
                phone, screen, file
            )
        finally:
            with contextlib.suppress(Refused, ConnectionError, NotDone):
                await screen.press("home")
        return Executed() if seen else Unknown()

    async def _sent(self, phone: Connection, screen: Device, file: SharedFile) -> bool:
        ends = time.monotonic() + LOOK_S
        if not await phone.fetched(file, LOOK_S):
            return False
        while not await self._shows(screen):
            if time.monotonic() >= ends:
                return False
            await asyncio.sleep(LOOK_AGAIN_S)
        return True

    async def _shows(self, screen: Device) -> bool:
        for node in self._shown:
            with contextlib.suppress(NotDone):
                if await screen(**node).exists:
                    return True
        return False


def record(
    store: Store,
    posted: Posted,
    parsed: Parsed | ParseFailure,
    files: Mapping[str, Sequence[File]] = MappingProxyType({}),
) -> Stored | AccountMismatch | ParseFailure:
    return store.record(parsed, files, _rows(posted, parsed))


def cursor(store: Store) -> Cursor | None:
    row = store.db.execute("SELECT session, seq FROM cursor").fetchone()
    return None if row is None else Cursor(row["session"], row["seq"])


def offered_file(media: object) -> Offered | NotKept | None:
    match notifications.offered_file(media):
        case Media(id=name, sha256=sha256, size=size, mime=mime):
            return Offered(name, sha256, size, mime)
        case Unavailable(reason=reason, mime=mime):
            return NotKept(
                Missing(reason) if reason in Missing else Missing.OTHER, mime
            )
    return None


def _rows(posted: Posted, parsed: Parsed | ParseFailure) -> Write:
    chat_id = (
        parsed.messages[0].chat_id
        if isinstance(parsed, Parsed) and parsed.messages
        else None
    )
    target = None if chat_id is None else reply_target(posted.event)
    shortcut = share_target(posted.event)

    def write(db: sqlite3.Connection) -> None:
        db.execute(
            "INSERT INTO cursor (id, session, seq) VALUES (1, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET session = excluded.session, seq ="
            " CASE WHEN session = excluded.session"
            " THEN max(seq, excluded.seq) ELSE excluded.seq END",
            (posted.session, posted.seq),
        )
        if chat_id is None:
            return
        if shortcut is not None:
            db.execute(
                "INSERT INTO notification_shortcuts (chat_id, shortcut) VALUES (?, ?)"
                " ON CONFLICT (chat_id) DO UPDATE SET shortcut = excluded.shortcut",
                (chat_id, shortcut),
            )
        if target is None:
            db.execute("DELETE FROM notification_targets WHERE chat_id = ?", (chat_id,))
            return
        db.execute(
            "INSERT INTO notification_targets (chat_id, session, key, action)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (chat_id) DO UPDATE SET"
            " session = excluded.session, key = excluded.key,"
            " action = excluded.action",
            (chat_id, target.session, target.key, target.action),
        )

    return write
