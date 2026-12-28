import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

ALIAS = re.compile("[a-z][a-z0-9-]{0,31}")
CHAT_ID = re.compile(r"\+?[0-9]+(?:,\+?[0-9]+)*")
OPERATOR = "@cli"
ME = "me"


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
    NOT_CARRIED = "not_carried"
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
    sha256: str | None
    size: int | None
    mime: str | None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Kept:
    sha256: str
    mime: str
    size: int
    name: str | None = None


@dataclass(frozen=True, slots=True)
class NotKept:
    reason: Missing
    mime: str | None = None
    size: int | None = None
    name: str | None = None


type File = Kept | NotKept


@dataclass(frozen=True, slots=True)
class StoredFile:
    id: int
    file: File


@dataclass(frozen=True, slots=True)
class Parsed:
    messages: tuple[Message, ...] = ()
    skipped: tuple[FailureReason, ...] = ()
    truncated: int = 0
    files: Mapping[str, Sequence[Offered | NotKept]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParseFailure:
    reason: FailureReason


@dataclass(frozen=True, slots=True)
class StoredMessage:
    seq: int
    message: Message
    files: tuple[StoredFile, ...] = ()
    chat_alias: str | None = None


@dataclass(frozen=True, slots=True)
class Client:
    name: str


@dataclass(frozen=True, slots=True)
class Operator:
    pass


type Scope = Client | Operator


@dataclass(frozen=True, slots=True)
class Cursor:
    time_ms: int
    seq: int
    position: int


@dataclass(frozen=True, slots=True)
class Newest:
    before: Cursor | None = None


@dataclass(frozen=True, slots=True)
class Arrived:
    after: int = 0


@dataclass(frozen=True, slots=True)
class Query:
    order: Newest | Arrived = Newest()
    chat: str | None = None
    sender: str | None = None
    since_ms: int | None = None
    until_ms: int | None = None
    text: str | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class Page:
    messages: tuple[StoredMessage, ...]
    more: bool
    position: int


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
class ChatClients:
    answers: str | None = None
    readers: frozenset[str] = frozenset()

    def names(self) -> frozenset[str]:
        return self.readers if self.answers is None else self.readers | {self.answers}


@dataclass(frozen=True, slots=True)
class Rules:
    alias: str | None
    senders: Literal["everyone"] | frozenset[str]
    clients: ChatClients


@dataclass(frozen=True, slots=True)
class Known:
    name: str
    is_group: bool


@dataclass(frozen=True, slots=True)
class RuledChat:
    chat_id: str
    known: Known | None
    rules: Rules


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
    predecessor_id: int | None = None


@dataclass(frozen=True, slots=True)
class ReusedKey:
    pass


@dataclass(frozen=True, slots=True)
class NotServed:
    pass


@dataclass(frozen=True, slots=True)
class OtherStore:
    pass


EXPIRED = "expired"
PREDECESSOR_NOT_EXECUTED = "predecessor_not_executed"
CHAT_NOT_ALLOWED = "chat_not_allowed"
