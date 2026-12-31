import asyncio
import hashlib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from puppetroid.adapter.chat import outbox
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    FailureReason,
    Item,
    Parsed,
    ParseFailure,
    Rights,
    Send,
    Stored,
)
from puppetroid.adapter.chat.model import (
    Message as Said,
)
from puppetroid.adapter.chat.notification import App, offered_file, record
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.notifications import Posted, mapping, whole

type Message = dict[str, Any]

RIGHTS = Path(__file__).with_name("invented.toml")
NOT_CONNECTED: Message = {"outcome": "failed", "reason": "not_connected"}
SESSION_ENDED: Message = {"outcome": "failed", "reason": "session_ended"}
REJECTED: Message = {"outcome": "failed", "reason": "rejected", "detail": "unknown key"}
JPEG = b"\xff\xd8\xff\xe0"
ID = "invented.id"
PICTURE = "[invented picture]"
CUT_AT = 100


class Sender:
    def __init__(self, *given: Any, **named: Any) -> None:
        self._sender = outbox.Sender(*given, **named)

    def send_next(self, clock: Callable[[], int]) -> Item | None:
        return asyncio.run(self._sender.send_next(clock))


def parse(event: Mapping[str, object]) -> Parsed | ParseFailure:
    chat = mapping(event.get("extras"))
    chat_id = chat.get("invented.chat")
    if chat_id is None:
        return Parsed()
    if not isinstance(chat_id, str):
        return ParseFailure(FailureReason.NO_CHAT_ID)
    account_id = chat.get("invented.account")
    entries = event.get("messages")
    read = [
        _said(mapping(entry), chat_id, account_id, chat)
        for entry in (entries if isinstance(entries, list) else [])
    ]
    messages = tuple(
        sorted(
            (found for found, _ in read if isinstance(found, Said)),
            key=lambda found: int(found.message_id),
        )
    )
    skipped = tuple(found for found, _ in read if isinstance(found, FailureReason))
    if not messages:
        return ParseFailure(skipped[-1] if skipped else FailureReason.NO_MESSAGES)
    return Parsed(
        messages=messages,
        skipped=skipped,
        truncated=whole(event.get("truncated")) or 0,
        files={
            found.message_id: (file,)
            for found, media in read
            if isinstance(found, Said) and (file := offered_file(media))
        },
    )


def _said(
    entry: Mapping[str, object],
    chat_id: str,
    account_id: object,
    chat: Mapping[str, object],
) -> tuple[Said | FailureReason, object]:
    message_id = whole(mapping(entry.get("extras")).get(ID))
    if message_id is None:
        return FailureReason.NO_MESSAGE_ID, None
    sender, text, sender_key = (
        entry.get(key) for key in ("sender", "text", "sender_key")
    )
    if not isinstance(sender, str):
        return FailureReason.NO_SENDER, None
    if not isinstance(text, str):
        return FailureReason.NO_TEXT, None
    said = Said(
        chat_id=chat_id,
        account_id=account_id if isinstance(account_id, str) else None,
        message_id=str(message_id),
        sender=sender,
        sender_key=sender_key if isinstance(sender_key, str) else None,
        text=text,
        time_ms=whole(entry.get("time")) or 0,
        is_group=chat.get("invented.group") is True,
        chat_name=str(chat.get("invented.name")),
    )
    return said, entry.get("media")


def kind(text: str) -> str:
    return "picture" if text == PICTURE else "text"


def truncated(text: str) -> bool:
    return len(text) >= CUT_AT


def refuses(name: str) -> bool:
    return name.endswith(".exe")


SHOWN = {"res_id": "invented.app:id/shown"}
SHOWN_IN_TESTAPP = {"res_id": "puppetroid.testapp:id/shown"}
TEXTS_ONLY = App("invented", "Sample", parse, kind, truncated)
APP = TEXTS_ONLY.sharing(refuses, [SHOWN, SHOWN_IN_TESTAPP])


SCHEMA = APP.schema


def ingest(store: Store, event: Message) -> Stored | AccountMismatch | ParseFailure:
    return record(store, Posted(event["session"], event["seq"], event), parse(event))


def rights(
    *listed: str,
    none: Iterable[str] = (),
    any: Iterable[str] = (),
) -> dict[str, Rights]:
    return (
        {name: Rights(Send.LISTED) for name in listed}
        | {name: Rights(Send.NONE) for name in none}
        | {name: Rights(Send.ANY) for name in any}
    )


def picture(size: int = 64, fill: int = 0, signature: bytes = JPEG) -> bytes:
    return signature + bytes([fill]) * (size - len(signature))


def ready(media: str, data: bytes, mime: str | None = "image/jpeg") -> Message:
    return {
        "state": "ready",
        "id": media,
        "uri": f"content://invented/{media}",
        "mime": mime,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def unready(reason: str) -> Message:
    return {
        "state": "failed",
        "uri": "content://invented/failed",
        "mime": "image/",
        "reason": reason,
        "detail": "InventedException",
    }


def posted(
    seq: int,
    message_id: int | None,
    chat_id: str = "2002",
    session: str = "invented-session",
    account_id: str = "1001",
    text: str = "invented text",
    media: Message | None = None,
    sender_key: str | None = "invented-sender",
    is_group: bool = False,
    time: int | None = None,
) -> Message:
    extras = {} if message_id is None else {ID: message_id}
    return {
        "event": "posted",
        "session": session,
        "seq": seq,
        "package": "invented.app",
        "key": f"invented-key-{chat_id}",
        "shortcut_id": f"invented-shortcut-{chat_id}",
        "post_time": seq,
        "title": "Invented Sender",
        "text": text,
        "messages": [
            {
                "text": text,
                "time": seq if time is None else time,
                "sender": "Invented Sender",
                "sender_key": sender_key,
                "extras": extras,
                "media": media,
            }
        ],
        "truncated": 0,
        "extras": {
            "invented.account": account_id,
            "invented.chat": chat_id,
            "invented.name": f"Invented Chat {chat_id}",
            "invented.group": is_group,
        },
        "actions": [
            {"index": 0, "title": "invented read", "inputs": []},
            {"index": 1, "title": "invented reply", "inputs": ["invented_input"]},
        ],
    }
