import asyncio
import logging
import re
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from puppetroid.adapter import SOCKET, Connection, NotSent, Refused, connect

log = logging.getLogger(__name__)

SHA256 = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class ReplyTarget:
    session: str
    key: str
    action: int


@dataclass(frozen=True, slots=True)
class Action:
    index: int
    title: str | None
    inputs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Media:
    id: str
    sha256: str
    size: int
    mime: str | None


@dataclass(frozen=True, slots=True)
class Unavailable:
    reason: str | None
    mime: str | None


@dataclass(frozen=True, slots=True)
class Posted:
    session: str
    seq: int
    event: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Removed:
    session: str
    key: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class Dropped:
    where: str | None
    session: str | None
    count: int


@dataclass(frozen=True, slots=True)
class Connected:
    device: str | None


@dataclass(frozen=True, slots=True)
class Ready:
    pass


@dataclass(frozen=True, slots=True)
class Subscribed:
    pass


@dataclass(frozen=True, slots=True)
class Disconnected:
    why: str


type Event = Connected | Ready | Subscribed | Posted | Removed | Dropped | Disconnected


class Ran(Enum):
    EXECUTED = "executed"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Outcome:
    ran: Ran
    reason: str | None = None
    detail: str | None = None


class Notifications:
    def __init__(
        self, adapter: str, socket: str | Path = SOCKET, retry_s: float = 5.0
    ) -> None:
        self.adapter = adapter
        self.socket = socket
        self.retry_s = retry_s
        self._connection: Connection | None = None
        self._acked: tuple[str, int] | None = None
        self._broken: str | None = None

    async def events(self) -> AsyncGenerator[Event]:
        failure = None
        while True:
            try:
                connection = await connect(self.adapter, self.socket)
            except (OSError, Refused) as e:
                why = f"cannot reach the owner: {e}"
            else:
                log.info("connected to the owner, device %s", connection.device)
                failure = None
                why = "the owner closed the connection"
                self._connection, self._acked, self._broken = connection, None, None
                try:
                    yield Connected(connection.device)
                    await connection.call("device.wait_ready")
                    yield Ready()
                    await connection.call("notifications.subscribe")
                    log.info("subscribed to notifications")
                    yield Subscribed()
                    while True:
                        event = read_event(await connection.event())
                        if event is not None:
                            yield event
                except (ConnectionError, Refused) as e:
                    why = f"lost the owner: {self._broken or e}"
                finally:
                    self._connection = None
                    await connection.close()
                yield Disconnected(why)
            if why != failure:
                log.warning("%s", why)
            failure = why
            await asyncio.sleep(self.retry_s)

    async def ack(self, session: str, seq: int) -> None:
        if self._acked != (session, seq) and await self._tell(
            "notifications.ack", session=session, seq=seq
        ):
            self._acked = (session, seq)

    async def report(self, findings: list[dict[str, str]]) -> None:
        await self._tell("health.report", findings=findings)

    async def reply(
        self, target: ReplyTarget, text: str, ref: str | None = None
    ) -> Outcome:
        return _outcome(
            await self._live().call(
                "notifications.reply",
                ref,
                session=target.session,
                key=target.key,
                action=target.action,
                text=text,
            )
        )

    async def act(self, session: str, key: str, action: int) -> Outcome:
        return _outcome(
            await self._live().call(
                "notifications.act", session=session, key=key, action=action
            )
        )

    async def media(self, posted: Posted, media: Media) -> bytes:
        described = {"id": media.id, "size": media.size, "sha256": media.sha256}
        return await self._live().media(posted.session, posted.seq, described)

    def _live(self) -> Connection:
        if self._connection is None:
            raise NotSent("not connected to the owner")
        return self._connection

    async def _tell(self, op: str, **args: Any) -> bool:
        connection = self._connection
        if connection is None:
            return False
        try:
            await connection.call(op, **args)
        except (ConnectionError, Refused) as e:
            self._broken = str(e)
            await connection.close()
            return False
        return True


def _outcome(result: Mapping[str, Any]) -> Outcome:
    return Outcome(Ran(result["outcome"]), result.get("reason"), result.get("detail"))


def read_event(message: Mapping[str, Any]) -> Posted | Removed | Dropped | None:
    match message.get("event"):
        case "posted":
            session, seq = message.get("session"), whole(message.get("seq"))
            if not isinstance(session, str) or seq is None:
                raise TypeError("posted event without a session and a seq")
            return Posted(session, seq, message)
        case "removed":
            return Removed(message["session"], message["key"], message.get("reason"))
        case "dropped":
            return Dropped(
                message.get("where"), message.get("session"), message["count"]
            )
    return None


def reply_target(event: Mapping[str, object]) -> ReplyTarget | None:
    session = event.get("session")
    key = event.get("key")
    listed = event.get("actions")
    if (
        not isinstance(session, str)
        or not isinstance(key, str)
        or not isinstance(listed, list)
    ):
        return None
    for action in map(mapping, listed):
        index = whole(action.get("index"))
        if index is not None and action.get("inputs"):
            return ReplyTarget(session, key, index)
    return None


def share_target(event: Mapping[str, object]) -> str | None:
    shortcut = event.get("shortcut_id")
    return shortcut if isinstance(shortcut, str) and shortcut else None


def actions(event: Mapping[str, object]) -> tuple[Action, ...]:
    listed = event.get("actions")
    found = []
    for action in map(mapping, listed if isinstance(listed, list) else []):
        index = whole(action.get("index"))
        if index is None:
            continue
        title = action.get("title")
        inputs = action.get("inputs")
        found.append(
            Action(
                index,
                title if isinstance(title, str) else None,
                tuple(
                    name
                    for name in (inputs if isinstance(inputs, list) else [])
                    if isinstance(name, str)
                ),
            )
        )
    return tuple(found)


def offered_file(media: object) -> Media | Unavailable | None:
    if media is None:
        return None
    described = mapping(media)
    mime = described.get("mime")
    mime = mime if isinstance(mime, str) else None
    state, reason = described.get("state"), described.get("reason")
    if state == "failed" and isinstance(reason, str):
        return Unavailable(reason, mime)
    name, sha256, size = (described.get(key) for key in ("id", "sha256", "size"))
    size = whole(size)
    if (
        state != "ready"
        or not isinstance(name, str)
        or not isinstance(sha256, str)
        or not SHA256.fullmatch(sha256)
        or size is None
        or size < 0
    ):
        return Unavailable(None, mime)
    return Media(name, sha256, size, mime)


def mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
