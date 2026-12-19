import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

ALIAS = re.compile("[a-z][a-z0-9-]{0,31}")
CLIENT = re.compile("[a-z][a-z0-9-]{0,31}")


@dataclass(frozen=True, slots=True)
class Message:
    chat_id: str
    account_id: str | None
    message_id: str
    sender: str
    sender_key: str | None
    text: str
    time_ms: int
    is_group: bool
    chat_name: str


@dataclass(frozen=True, slots=True)
class ReplyTarget:
    session: str
    key: str
    action: int


class FailureReason(Enum):
    NO_CHAT_ID = "no_chat_id"
    NO_CHAT_NAME = "no_chat_name"
    NO_GROUP_FLAG = "no_group_flag"
    NO_MESSAGES = "no_messages"
    NO_MESSAGE_ID = "no_message_id"
    NO_SENDER = "no_sender"
    NO_TEXT = "no_text"
    NO_TIME = "no_time"


class Missing(Enum):
    UNREADABLE = "unreadable"
    TOO_LARGE = "too_large"
    DROPPED = "dropped"
    LOST = "lost"
    EXPIRED = "expired"
    GONE = "gone"
    MISMATCH = "mismatch"
    TIMEOUT = "timeout"
    UNSUPPORTED_TYPE = "unsupported_type"
    CHAT_NOT_ALLOWED = "chat_not_allowed"
    SENDER_NOT_ALLOWED = "sender_not_allowed"
    EVICTED = "evicted"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Offered:
    id: str
    sha256: str
    size: int
    mime: str | None


@dataclass(frozen=True, slots=True)
class Kept:
    sha256: str
    mime: str
    size: int


@dataclass(frozen=True, slots=True)
class NotKept:
    reason: Missing
    mime: str | None = None
    size: int | None = None


@dataclass(frozen=True, slots=True)
class Parsed:
    messages: tuple[Message, ...] = ()
    reply: ReplyTarget | None = None
    skipped: tuple[FailureReason, ...] = ()
    truncated: int = 0
    files: Mapping[str, Offered | NotKept] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParseFailure:
    reason: FailureReason


@dataclass(frozen=True, slots=True)
class App:
    name: str
    title: str
    parse: Callable[[Mapping[str, object]], Parsed | ParseFailure]
    kind: Callable[[str], str]
    truncated: Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class StoredMessage:
    seq: int
    message: Message
    file: Kept | NotKept | None = None
    chat_alias: str | None = None


class Access(Enum):
    DENIED = "denied"
    ALLOWED = "allowed"
    RESTRICTED = "restricted"


@dataclass(frozen=True, slots=True)
class Chat:
    chat_id: str
    name: str
    is_group: bool
    access: Access
    alias: str | None = None


@dataclass(frozen=True, slots=True)
class AllowedChat:
    chat_id: str
    name: str
    is_group: bool
    can_reply: bool
    restricted: bool
    last_message_ms: int | None
    alias: str | None


@dataclass(frozen=True, slots=True)
class ChatSender:
    sender_key: str | None
    name: str
    messages: int
    last_ms: int
    allowed: bool


@dataclass(frozen=True, slots=True)
class Cursor:
    session: str
    seq: int


@dataclass(frozen=True, slots=True)
class Stored:
    new: tuple[StoredMessage, ...] = ()
    skipped: tuple[FailureReason, ...] = ()


@dataclass(frozen=True, slots=True)
class AccountMismatch:
    pass


class State(Enum):
    QUEUED = "queued"
    SENDING = "sending"
    EXECUTED = "executed"
    FAILED = "failed"
    UNKNOWN = "unknown"


TRANSITIONS: dict[State, frozenset[State]] = {
    State.QUEUED: frozenset({State.SENDING, State.FAILED}),
    State.SENDING: frozenset(
        {State.EXECUTED, State.FAILED, State.UNKNOWN, State.QUEUED}
    ),
    State.EXECUTED: frozenset(),
    State.FAILED: frozenset(),
    State.UNKNOWN: frozenset(),
}


@dataclass(frozen=True, slots=True)
class Item:
    id: int
    chat_id: str
    text: str
    client_key: str
    state: State
    reason: str | None
    seq: int


@dataclass(frozen=True, slots=True)
class ReusedKey:
    pass


class Outcome(Enum):
    EXECUTED = "executed"
    FAILED = "failed"
    UNKNOWN = "unknown"


NOT_CONNECTED = "not_connected"
SESSION_ENDED = "session_ended"
NO_REPLY_TARGET = "no_reply_target"
EXPIRED = "expired"
CHAT_NOT_ALLOWED = "chat_not_allowed"
UNSENT = frozenset({NOT_CONNECTED, SESSION_ENDED})


@dataclass(frozen=True, slots=True)
class ReplyResult:
    outcome: Outcome
    reason: str | None = None

    def state(self) -> State:
        if self.outcome is Outcome.FAILED and self.reason in UNSENT:
            return State.QUEUED
        return State(self.outcome.value)


class OwnerLost(Exception):
    pass


class Owner(Protocol):
    def reply(self, target: ReplyTarget, text: str) -> ReplyResult: ...
