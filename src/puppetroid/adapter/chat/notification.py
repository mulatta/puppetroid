from collections.abc import Mapping

from puppetroid.adapter import notifications
from puppetroid.adapter.chat.model import Missing, NotKept, Offered, ReplyTarget
from puppetroid.adapter.notifications import Media, Unavailable, mapping, whole

__all__ = ["mapping", "offered_file", "reply_target", "whole"]


def offered_file(media: object) -> Offered | NotKept | None:
    match notifications.offered_file(media):
        case Media(id=name, sha256=sha256, size=size, mime=mime):
            return Offered(name, sha256, size, mime)
        case Unavailable(reason=reason, mime=mime):
            return NotKept(
                Missing(reason) if reason in Missing else Missing.OTHER, mime
            )
    return None


def reply_target(event: Mapping[str, object]) -> ReplyTarget | None:
    target = notifications.reply_target(event)
    if target is None:
        return None
    return ReplyTarget(target.session, target.key, target.action)
