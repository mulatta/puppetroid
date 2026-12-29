import asyncio
import concurrent.futures
import logging
import os
import re
import sqlite3
import sys
import threading
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass
from itertools import groupby
from types import MappingProxyType

from puppetroid.adapter import Connection, NotSent, Refused, connect, sms
from puppetroid.adapter.chat import cli
from puppetroid.adapter.chat.channel import (
    Batch,
    Connected,
    Disconnected,
    Executed,
    Failed,
    Link,
    News,
    Open,
    Read,
    Ready,
    Retry,
    SendResult,
    Unknown,
)
from puppetroid.adapter.chat.model import (
    ME,
    FailureReason,
    Message,
    Missing,
    Offered,
    Parsed,
    ParseFailure,
)
from puppetroid.adapter.chat.status import Finding
from puppetroid.adapter.chat.store import Schema, Store, Write
from puppetroid.adapter.numbers import SEPARATORS, Home

log = logging.getLogger(__name__)

NATIONAL = "PUPPETROID_SMS_NATIONAL"
NOT_CONNECTED = "not_connected"
READ_ONLY = "read_only"
REFUSED = "refused"
TOO_LONG = "too_long"
MAX_TEXT = 30000
PREFIX = re.compile(r"\+[1-9][0-9]{0,4}")
NUMBER = re.compile(r"\+?[0-9]+")

SENDABLE = """
CREATE VIEW sendable AS SELECT chat_id, 'text' AS payload FROM (
    SELECT chat_id FROM chats UNION ALL SELECT chat_id FROM chat_clients
    UNION ALL SELECT chat_id FROM outbox
) WHERE chat_id GLOB '[0-9+]*' AND substr(chat_id, 2) GLOB '[0-9]*'
    AND substr(chat_id, 2) NOT GLOB '*[^0-9]*';
"""

SCHEMA = Schema(
    tables=f"""
CREATE TABLE sms_cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sms INTEGER NOT NULL,
    mms INTEGER NOT NULL
) STRICT;
{SENDABLE}
""",
    waiting=READ_ONLY,
    upgrades=MappingProxyType(
        dict.fromkeys((11, 19), f"DROP VIEW sendable;{SENDABLE}")
    ),
)


def chat_of(address: str, national: str | None) -> str:
    number = address.translate(SEPARATORS)
    if not NUMBER.fullmatch(number):
        return address
    if national is not None and (rest := Home.of(national).significant(number)):
        return national + rest
    return number


def cursor(store: Store) -> sms.Cursor:
    row = store.db.execute("SELECT sms, mms FROM sms_cursor").fetchone()
    return sms.Cursor() if row is None else sms.Cursor(row["sms"], row["mms"])


@dataclass(frozen=True, slots=True)
class App:
    national: str | None
    name: str = "sms"
    title: str = "SMS"

    @property
    def schema(self) -> Schema:
        return SCHEMA

    @property
    def kind(self) -> Callable[[str], str]:
        return lambda text: "text"

    @property
    def truncated(self) -> Callable[[str], bool]:
        return lambda text: len(text) >= MAX_TEXT

    def channel(self, link: Link) -> "SmsChannel":
        return SmsChannel(self.national, link)


class SmsChannel:
    def __init__(self, national: str | None, link: Link) -> None:
        self._national = national
        self._link = link
        self._connection: Connection | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lost = threading.Event()

    async def receive(self, store: Store) -> AsyncGenerator[News]:
        self._loop = asyncio.get_running_loop()
        failure = None
        while True:
            try:
                connection = await connect(self._link.adapter, self._link.socket)
            except (OSError, Refused) as e:
                why = f"cannot reach the owner: {e}"
            else:
                failure = None
                why = "the owner closed the connection"
                self._connection = connection
                try:
                    yield Connected()
                    await connection.call("device.wait_ready")
                    yield Ready()
                    await sms.subscribe(connection)
                    self._lost = threading.Event()
                    yield Open(self._lost)
                    while True:
                        after = cursor(store)
                        found = await sms.next_rows(connection, after)
                        for batch in self._batches(
                            found.rows, after, _reader(connection)
                        ):
                            yield batch
                except (ConnectionError, Refused) as e:
                    why = f"lost the owner: {e}"
                finally:
                    self._connection = None
                    self._lost.set()
                    await connection.close()
                yield Disconnected()
            if why != failure:
                log.warning("%s", why)
            failure = why
            await asyncio.sleep(self._link.retry_s)

    async def committed(self, store: Store) -> None:
        pass

    async def report(self, findings: list[Finding]) -> None:
        connection = self._connection
        if connection is None:
            return
        try:
            await connection.call("health.report", findings=findings)
        except (ConnectionError, Refused):
            await connection.close()

    def send(self, store: Store, chat_id: str, text: str, ref: str) -> SendResult:
        connection, loop = self._connection, self._loop
        if connection is None or loop is None:
            return Retry(NOT_CONNECTED)
        call = sms.send(connection, chat_id, text, ref)
        try:
            outcome = asyncio.run_coroutine_threadsafe(call, loop).result()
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
        match outcome:
            case sms.Executed():
                return Executed()
            case sms.Unknown():
                return Unknown()
            case sms.Failed(reason="not_connected"):
                return Retry(NOT_CONNECTED)
            case sms.Failed(reason=reason):
                return Failed(reason)

    def _batches(
        self, rows: Sequence[sms.Row], after: sms.Cursor, read: Read
    ) -> list[Batch]:
        batches = []
        for _, group in groupby(rows, key=lambda row: self._chat(row) or row):
            taken = tuple(group)
            for row in taken:
                after = after.past(row)
            batches.append(Batch(self._parsed(taken), _advance(after), read))
        return batches

    def _chat(self, row: sms.Row) -> str | None:
        return None if row.address is None else chat_of(row.address, self._national)

    def _parsed(self, rows: tuple[sms.Row, ...]) -> Parsed | ParseFailure:
        chat_id = self._chat(rows[0])
        if chat_id is None:
            return ParseFailure(FailureReason.NO_CHAT_ID)
        return Parsed(
            messages=tuple(_message(chat_id, row) for row in rows),
            files={
                _message_id(row): tuple(
                    Offered(str(part.part), None, None, part.mime, part.name)
                    for part in row.media
                )
                for row in rows
                if row.media
            },
        )


def _message(chat_id: str, row: sms.Row) -> Message:
    inbox = row.type == "inbox"
    return Message(
        chat_id=chat_id,
        account_id=None,
        message_id=_message_id(row),
        sender=chat_id if inbox else ME,
        sender_key=chat_id if inbox else None,
        text=row.body or "",
        time_ms=row.date,
        is_group=False,
        chat_name=chat_id,
    )


def _message_id(row: sms.Row) -> str:
    return f"{row.table}:{row.id}"


def _advance(after: sms.Cursor) -> Write:
    def write(db: sqlite3.Connection) -> None:
        db.execute(
            "INSERT INTO sms_cursor (id, sms, mms) VALUES (1, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET"
            " sms = max(sms, excluded.sms), mms = max(mms, excluded.mms)",
            (after.sms, after.mms),
        )

    return write


def _reader(connection: Connection) -> Read:
    async def read(offer: Offered) -> bytes | Missing:
        try:
            return await sms.media(connection, int(offer.id))
        except Refused as e:
            if e.reason == NOT_CONNECTED:
                await connection.close()
                raise ConnectionError(str(e)) from e
            return Missing(e.reason) if e.reason in Missing else Missing.UNREADABLE

    return read


def main(argv: Sequence[str] | None = None) -> int:
    national = os.environ.get(NATIONAL) or None
    if national is not None and not PREFIX.fullmatch(national):
        print(
            f"{NATIONAL} is {national!r}, and it is a + and a country calling code,"
            " such as +82",
            file=sys.stderr,
        )
        return 2
    return cli.main(App(national), argv)


if __name__ == "__main__":
    raise SystemExit(main())
