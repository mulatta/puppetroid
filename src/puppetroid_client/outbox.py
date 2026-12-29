import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .failure import Exit, Failure, Unsure, WrongUse
from .feed import GENERATION, Place, store_name
from .http import Api, Body, NotTheApi, Refused, Unreachable, part
from .output import note
from .show import row

PATIENCE_S = 60.0
RETRY_S = 1.0
POLL_S = 0.3
SILENT_S = 2.0
AGAIN = "Asking again for up to a minute"
NEW_STORE = (
    "the service has a new store, and a key means nothing there. {} Look at the chat"
    " before you send it again"
)
EARLIER_REQUEST = (
    "This send asks no more. An earlier request of this send may have reached a store,"
    " so whether the message was sent is not known."
)
EARLIER_SEND = (
    "This send sent nothing. Whether an earlier one with the key was sent is not known."
)
OUTCOMES = {
    "queued": Exit.WAITING,
    "sending": Exit.WAITING,
    "executed": Exit.DONE,
    "failed": Exit.FAILED,
}


class Interrupted(Failure):
    def __init__(self) -> None:
        super().__init__("interrupted")


class Replaced(Failure):
    def __init__(self) -> None:
        super().__init__(
            "the service has a new store, and this send was for the one before"
        )


@dataclass(frozen=True, slots=True)
class NotQueued:
    cause: Failure
    sure: bool
    store: str | None


def outcome(item: Body) -> Exit:
    return OUTCOMES.get(part(item, "state", str), Exit.UNKNOWN)


def store_at_start(api: Api, used_before: bool) -> str | NotQueued:
    told = False
    ends = time.monotonic() + PATIENCE_S
    while True:
        try:
            return store_name(api)
        except Failure as e:
            if not used_before or not e.passing or time.monotonic() > ends:
                return NotQueued(e, not used_before, None)
            if not told:
                note(f"{e}. {AGAIN}")
                told = True
        time.sleep(RETRY_S)


def queue(
    api: Api,
    chat: str,
    chat_id: Callable[[], str],
    sent: str | Path,
    key: str,
    used_before: bool,
    store: str | None,
) -> tuple[Place, Body] | NotQueued:
    named = {"chat_id": chat, "client_key": key}
    asked = posting = told = False
    ends = time.monotonic() + PATIENCE_S
    try:
        while True:
            posting = False
            try:
                found = store_name(api)
                if store is None:
                    store = found
                if found != store:
                    raise Replaced
                posting = True
                item = _checked(_posted(api, named, sent, store), store)
                asked = True
                to = item.get("chat_id")
                if item.get("client_key") != key or (to != chat and to != chat_id()):
                    raise NotTheApi
                return Place(item["id"], store), item
            except Failure as e:
                asked = asked or (posting and _may_have_queued(e))
                sure = not asked and not used_before
                if isinstance(e, Replaced) and not sure:
                    earlier = EARLIER_REQUEST if asked else EARLIER_SEND
                    return NotQueued(Unsure(NEW_STORE.format(earlier)), sure, store)
                if sure or not e.passing or time.monotonic() > ends:
                    return NotQueued(e, sure, store)
                if not told:
                    note(f"{e}. {AGAIN}")
                    told = True
            time.sleep(RETRY_S)
    except KeyboardInterrupt:
        return NotQueued(Interrupted(), not (asked or posting or used_before), store)


def _posted(api: Api, named: dict[str, str], sent: str | Path, store: str) -> Body:
    headers = {GENERATION: store}
    try:
        if isinstance(sent, str):
            return api.post("/v1/outbox", named | {"text": sent}, headers)
        with _opened(sent) as file:
            query = named | {"name": sent.name}
            return api.post_file("/v1/outbox/files", query, file, headers)
    except Refused as e:
        if e.status == 412:
            raise Replaced from None
        raise


def _opened(path: Path) -> BinaryIO:
    try:
        return path.open("rb")
    except OSError as e:
        raise WrongUse(f"cannot read {path}: {e.strerror}") from None


def find(api: Api, at: Place) -> Body | None:
    try:
        found = _checked(api.body(f"/v1/outbox/{at.seq}"), at.store)
    except Refused as e:
        if e.status != 404:
            raise
        found = None
    if store_name(api) != at.store:
        raise Unsure(
            f"item {at} is of another store than the one that the service has now, so"
            " what became of the message is not known"
        )
    if found is not None and found["id"] != at.seq:
        raise NotTheApi
    return found


def _checked(item: Body, store: str | None) -> Body:
    number = part(item, "id", int)
    outcome(item)
    return item | {"item": str(Place(number, store))}


def _may_have_queued(failure: Failure) -> bool:
    match failure:
        case Unreachable(asked=asked):
            return asked
        case NotTheApi():
            return True
    return failure.passing


def until_done(api: Api, at: Place, item: Body) -> Iterator[Body]:
    sent = item["client_key"], item["chat_id"]
    started = heard = time.monotonic()
    lost, told = False, None
    while outcome(item) is Exit.WAITING:
        time.sleep(POLL_S)
        try:
            found = find(api, at)
        except Unsure:
            raise
        except Failure as e:
            if not e.passing or time.monotonic() - heard > PATIENCE_S:
                raise Unsure(
                    f"{e}. The service took the message as item {at}, and what"
                    f" became of it is not known. The command outbox {at} asks"
                    " again"
                ) from None
            if not lost:
                note(f"{e}. {AGAIN}")
                lost = True
            continue
        if found is None or (found.get("client_key"), found.get("chat_id")) != sent:
            raise Unsure(
                f"the service took the message as item {at} and no longer has it, so"
                " what became of it is not known"
            )
        item, heard, lost = found, time.monotonic(), False
        yield item
        now = item["state"], item.get("reason")
        if heard - started > SILENT_S and now != told and outcome(item) is Exit.WAITING:
            note(f"waiting for item {at}\t{row(*now)}")
            told = now
