import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from .http import Api, Body, NotTheApi, Refused, Reply, Unreachable, part
from .output import note

GENERATION = "Store-Generation"
POSITION = "Feed-Position"
IDLE_S = 45.0
RETRY_S = 1.0
NAME = "[0-9A-Za-z._-]{1,128}"
PLACE = re.compile(f"([0-9]{{1,18}})@({NAME})")


@dataclass(frozen=True, slots=True)
class Place:
    seq: int
    store: str | None

    def __str__(self) -> str:
        return str(self.seq) if self.store is None else f"{self.seq}@{self.store}"


FIRST = Place(0, None)


def place(given: str) -> Place | None:
    if given == "0":
        return FIRST
    found = PLACE.fullmatch(given)
    return None if found is None else Place(int(found[1]), found[2])


def generation(reply: Reply) -> str:
    name = reply.header(GENERATION)
    if not re.fullmatch(NAME, name):
        raise NotTheApi
    return name


def placed(message: Body, store: str) -> Body:
    return message | {"place": str(Place(part(message, "seq", int), store))}


def store_name(api: Api) -> str:
    with api.get("/v1/messages", {"limit": 1}) as reply:
        return generation(reply)


def newest(api: Api, chat: dict[str, str]) -> Place:
    with api.get("/v1/messages", chat | {"limit": 1}) as reply:
        seq = reply.header(POSITION)
        if not seq.isdecimal():
            raise NotTheApi
        return Place(int(seq), generation(reply))


def follow(
    api: Api, chat: Callable[[], dict[str, str]], after: Place
) -> Iterator[Body]:
    lost = False
    while True:
        try:
            query = chat() | {"after": after.seq}
            with api.get("/v1/events", query, IDLE_S) as reply:
                store = generation(reply)
                if after.store not in (None, store):
                    note(
                        "the service has a new store, so the watch goes on with its"
                        " first message"
                    )
                    after = FIRST
                    continue
                if lost:
                    note("connected")
                    lost = False
                for seq, message in _events(reply):
                    if message is not None:
                        yield placed(message, store)
                    after = Place(seq, store)
            why = "the service closed the connection"
        except Unreachable as e:
            why = e.why
        except Refused as e:
            if e.status < 500:
                raise
            why = str(e)
        if not lost:
            note(f"no connection: {why}. Trying again until there is one")
        lost = True
        time.sleep(RETRY_S)


def _events(reply: Reply) -> Iterator[tuple[int, Body | None]]:
    fields: dict[bytes, bytes] = {}
    for line in reply.lines():
        name, _, value = line.rstrip(b"\r\n").partition(b":")
        if line.strip(b"\r\n"):
            fields[name] = value.removeprefix(b" ")
            continue
        seq = fields.get(b"id", b"")
        said = fields.get(b"event", b"message") == b"message" and b"data" in fields
        message = reply.parsed(fields[b"data"]) if said else None
        if seq.isdigit():
            yield int(seq), message
        elif said:
            raise NotTheApi
        fields = {}
