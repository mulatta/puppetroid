import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

log = logging.getLogger(__name__)

BACKFILL = 50
NO = frozenset({"false", "0", "no", "off"})


@dataclass(frozen=True, slots=True)
class Gate:
    require_mention: bool
    mention_patterns: tuple[re.Pattern[str], ...]
    free_response_chats: frozenset[str]

    def answers(self, chat_id: str, is_group: bool, text: str) -> bool:
        return (
            not is_group
            or not self.require_mention
            or chat_id in self.free_response_chats
            or any(pattern.search(text) for pattern in self.mention_patterns)
        )

    @property
    def mute(self) -> bool:
        return self.require_mention and not self.mention_patterns


def read_gate(
    require_mention: object, mention_patterns: object, free_response_chats: object
) -> Gate:
    return Gate(
        is_on(require_mention),
        tuple(_compiled(_items(mention_patterns, "\n"))),
        frozenset(str(chat).strip() for chat in _items(free_response_chats, ",")),
    )


def is_on(setting: object) -> bool:
    return str(setting).strip().lower() not in NO


def read_length(setting: object, default: int | None) -> int | None:
    if setting is None:
        return default
    said = str(setting).strip().lower()
    if said in NO:
        return None
    if said.isdecimal() and int(said) > 1:
        return int(said)
    log.warning(
        "max_message_length is neither a number above 1 nor off, and is left out"
    )
    return default


def read_limit(is_wanted: object, limit: object) -> int:
    said = str(limit).strip().lower()
    if not is_on(is_wanted) or said in NO:
        return 0
    if limit is None:
        return BACKFILL
    if said.isdecimal():
        return int(said)
    log.warning("history_backfill_limit is neither a number nor off, and is left out")
    return BACKFILL


def _items(raw: object, separator: str) -> Sequence[object]:
    if raw is None:
        return []
    if isinstance(raw, list | tuple):
        return raw
    if not isinstance(raw, str):
        return [raw]
    try:
        listed = json.loads(raw)
    except ValueError:
        listed = None
    return listed if isinstance(listed, list) else raw.split(separator)


def _compiled(patterns: Sequence[object]) -> list[re.Pattern[str]]:
    compiled = []
    for number, pattern in enumerate(patterns, 1):
        if not isinstance(pattern, str) or not pattern.strip():
            continue
        try:
            compiled.append(re.compile(pattern.strip(), re.IGNORECASE))
        except re.error:
            log.warning(
                "mention pattern %d is no regular expression and is left out", number
            )
    return compiled
