from collections.abc import Mapping
from types import MappingProxyType

from puppetroid.adapter.conversation.model import (
    AccountMismatch,
    Kept,
    NotKept,
    Parsed,
    ParseFailure,
    Stored,
)
from puppetroid.adapter.conversation.store import Store


def record(
    store: Store,
    event: Mapping[str, object],
    parsed: Parsed | ParseFailure,
    files: Mapping[str, Kept | NotKept] = MappingProxyType({}),
) -> Stored | AccountMismatch | ParseFailure:
    session = event.get("session")
    seq = event.get("seq")
    if not isinstance(session, str) or not isinstance(seq, int):
        raise TypeError("posted event without a session and a seq")
    if isinstance(parsed, Parsed):
        return store.record(session, seq, parsed, files)
    recorded = store.record(session, seq, Parsed())
    return parsed if isinstance(recorded, Stored) else recorded
