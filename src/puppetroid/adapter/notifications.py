import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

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
    reason: str


@dataclass(frozen=True, slots=True)
class Dropped:
    where: str
    session: str
    count: int


def read_event(message: Mapping[str, Any]) -> Posted | Removed | Dropped | None:
    match message.get("event"):
        case "posted":
            session, seq = message.get("session"), whole(message.get("seq"))
            if not isinstance(session, str) or seq is None:
                raise TypeError("posted event without a session and a seq")
            return Posted(session, seq, message)
        case "removed":
            return Removed(message["session"], message["key"], message["reason"])
        case "dropped":
            return Dropped(message["where"], message["session"], message["count"])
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
