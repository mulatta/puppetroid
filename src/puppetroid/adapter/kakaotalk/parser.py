from collections.abc import Mapping, Sequence

from puppetroid.adapter.chat.model import (
    FailureReason,
    Message,
    NotKept,
    Offered,
    Parsed,
    ParseFailure,
)
from puppetroid.adapter.chat.notification import offered_file
from puppetroid.adapter.kakaotalk.phrases import told_files
from puppetroid.adapter.notifications import mapping, whole


def parse_posted(event: Mapping[str, object]) -> Parsed | ParseFailure:
    tag = event.get("tag")
    if tag is None:
        return Parsed()
    tag_ids = _split_tag(tag)
    if tag_ids is None:
        return ParseFailure(FailureReason.NO_CHAT_ID)
    account_id, chat_id = tag_ids
    chat_name = event.get("shortcut_label")
    if not isinstance(chat_name, str) or not chat_name:
        return ParseFailure(FailureReason.NO_CHAT_NAME)
    is_group = event.get("is_group")
    if not isinstance(is_group, bool):
        return ParseFailure(FailureReason.NO_GROUP_FLAG)
    raw_entries = event.get("messages")
    if not isinstance(raw_entries, list) or not raw_entries:
        return ParseFailure(FailureReason.NO_MESSAGES)

    entries = list(map(mapping, raw_entries))
    read = [
        _message(entry, chat_id, account_id, is_group, chat_name) for entry in entries
    ]
    messages = [found for found in read if isinstance(found, Message)]
    skipped = tuple(found for found in read if isinstance(found, FailureReason))
    if not messages:
        return ParseFailure(skipped[-1])
    files = {
        found.message_id: listed
        for found, entry in zip(read, entries, strict=True)
        if isinstance(found, Message)
        and (listed := _files(found.text, entry.get("media")))
    }
    messages.sort(key=lambda message: int(message.message_id))
    return Parsed(
        messages=tuple(messages),
        skipped=skipped,
        truncated=whole(event.get("truncated")) or 0,
        files=files,
    )


def _message(
    entry: Mapping[str, object],
    chat_id: str,
    account_id: str | None,
    is_group: bool,
    chat_name: str,
) -> Message | FailureReason:
    message_id = _message_id(entry)
    if message_id is None:
        return FailureReason.NO_MESSAGE_ID
    sender = entry.get("sender")
    if not isinstance(sender, str) or not sender:
        return FailureReason.NO_SENDER
    text = entry.get("text")
    if not isinstance(text, str):
        return FailureReason.NO_TEXT
    time_ms = whole(entry.get("time"))
    if time_ms is None:
        return FailureReason.NO_TIME
    sender_key = entry.get("sender_key")
    return Message(
        chat_id=chat_id,
        account_id=account_id,
        message_id=message_id,
        sender=sender,
        sender_key=sender_key if isinstance(sender_key, str) else None,
        text=text,
        time_ms=time_ms,
        is_group=is_group,
        chat_name=chat_name,
    )


def _files(text: str, media: object) -> Sequence[Offered | NotKept]:
    told = told_files(text)
    offered = offered_file(media)
    return told if offered is None else [offered, *told[1:]]


def _split_tag(tag: object) -> tuple[str | None, str] | None:
    if not isinstance(tag, str):
        return None
    parts = tag.split("_")
    if len(parts) > 2 or not all(_is_number(part) for part in parts):
        return None
    return (parts[0] if len(parts) == 2 else None, parts[-1])


def _message_id(holder: Mapping[str, object]) -> str | None:
    value = mapping(holder.get("extras")).get("chatLogId")
    if isinstance(value, str) and _is_number(value):
        return str(int(value))
    number = whole(value)
    if number is None or number < 0:
        return None
    return str(number)


def _is_number(text: str) -> bool:
    return text.isascii() and text.isdigit()
