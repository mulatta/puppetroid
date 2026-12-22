from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any, Literal, get_args

from . import Connection, Refused

type Table = Literal["sms", "mms"]
type Kind = Literal["inbox", "sent"]
type Reason = Literal[
    "no_service", "radio_off", "generic_failure", "null_pdu", "not_connected"
]

MAX_ROWS = 1000
NOT_CONNECTED = "not_connected"


@dataclass(frozen=True)
class Part:
    part: int
    mime: str | None
    name: str | None


@dataclass(frozen=True)
class Row:
    table: Table
    id: int
    thread_id: int
    address: str | None
    date: int
    type: Kind
    body: str | None
    media: tuple[Part, ...]


@dataclass(frozen=True)
class Cursor:
    sms: int = 0
    mms: int = 0

    def past(self, row: Row) -> "Cursor":
        return replace(self, **{row.table: row.id})


@dataclass(frozen=True)
class Batch:
    rows: tuple[Row, ...]
    cursor: Cursor


@dataclass(frozen=True)
class Executed:
    pass


@dataclass(frozen=True)
class Failed:
    reason: Reason
    detail: str | None = None


@dataclass(frozen=True)
class Unknown:
    pass


type Outcome = Executed | Failed | Unknown


def _one_of[T](value: Any, kind: Any, name: str) -> T:
    if value not in get_args(kind.__value__):
        raise ValueError(f"{name} {value!r} is not one of {get_args(kind.__value__)}")
    return value


def _row(value: dict[str, Any]) -> Row:
    return Row(
        table=_one_of(value["table"], Table, "table"),
        id=value["id"],
        thread_id=value["thread_id"],
        address=value["address"],
        date=value["date"],
        type=_one_of(value["type"], Kind, "type"),
        body=value["body"],
        media=tuple(Part(p["part"], p["mime"], p["name"]) for p in value["media"]),
    )


async def read(connection: Connection, after: Cursor, limit: int = MAX_ROWS) -> Batch:
    result = await connection.call(
        "sms.read", after={"sms": after.sms, "mms": after.mms}, limit=limit
    )
    rows = tuple(_row(row) for row in result["rows"])
    cursor = after
    for row in rows:
        cursor = cursor.past(row)
    return Batch(rows, cursor)


async def subscribe(connection: Connection) -> None:
    await connection.call("sms.subscribe")


async def new_row(connection: Connection) -> tuple[Table, int]:
    while True:
        event = await connection.event()
        if event["event"] == "row":
            return _one_of(event["table"], Table, "table"), event["id"]


async def next_rows(connection: Connection, after: Cursor) -> Batch:
    while True:
        try:
            batch = await read(connection, after)
        except Refused as e:
            if e.reason != NOT_CONNECTED:
                raise
        else:
            if batch.rows:
                return batch
        await new_row(connection)


async def follow(connection: Connection, after: Cursor) -> AsyncIterator[Batch]:
    await subscribe(connection)
    while True:
        batch = await next_rows(connection, after)
        yield batch
        after = batch.cursor


async def media(connection: Connection, part: int) -> bytes:
    return await connection.pieces("sms.media", part=part)


async def send(
    connection: Connection, address: str, text: str, ref: str | None = None
) -> Outcome:
    result = await connection.call("sms.send", ref, address=address, text=text)
    match result["outcome"]:
        case "executed":
            return Executed()
        case "unknown":
            return Unknown()
        case "failed":
            return Failed(
                _one_of(result["reason"], Reason, "reason"), result.get("detail")
            )
        case other:
            raise ValueError(f"outcome {other!r} is not known")
