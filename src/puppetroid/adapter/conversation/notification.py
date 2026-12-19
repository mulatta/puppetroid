import re
from collections.abc import Mapping

from puppetroid.adapter.conversation.model import Missing, NotKept, Offered, ReplyTarget

SHA256 = re.compile("[0-9a-f]{64}")


def offered_file(media: object) -> Offered | NotKept | None:
    if media is None:
        return None
    described = mapping(media)
    mime = described.get("mime")
    mime = mime if isinstance(mime, str) else None
    state, reason = described.get("state"), described.get("reason")
    if state == "failed" and reason in Missing:
        return NotKept(Missing(reason), mime)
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
        return NotKept(Missing.OTHER, mime)
    return Offered(name, sha256, size, mime)


def reply_target(event: Mapping[str, object]) -> ReplyTarget | None:
    session = event.get("session")
    key = event.get("key")
    actions = event.get("actions")
    if (
        not isinstance(session, str)
        or not isinstance(key, str)
        or not isinstance(actions, list)
    ):
        return None
    for action in map(mapping, actions):
        index = whole(action.get("index"))
        if index is not None and action.get("inputs"):
            return ReplyTarget(session, key, index)
    return None


def mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
