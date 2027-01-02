import asyncio
import json
import logging
import os
import re
import threading
import time
import uuid
from bisect import bisect_right
from collections.abc import (
    AsyncGenerator,
    AsyncIterable,
    Awaitable,
    Callable,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)

MAX_AGE_MS = 10 * 60 * 1000
ATTEMPTS = 2
IDLE_S = 45.0
REQUEST_BYTES = 65536
PAGE = 500
FAILED = 64
WAITING = frozenset({"queued", "sending"})
LOOKUP_S = 3.0
KEPT = 10
KEPT_MS = 7 * 24 * 60 * 60 * 1000
OWNER = "me"
LINE_END = re.compile(rb"\r\n|\r|\n")


class Unreachable(Exception):
    pass


class Refused(Exception):
    def __init__(self, status: int, error: str) -> None:
        super().__init__(f"{status} {error}")
        self.status = status
        self.error = error


@dataclass(frozen=True, slots=True)
class File:
    id: int
    name: str | None
    mime: str
    size: int


@dataclass(frozen=True, slots=True)
class NoFile:
    name: str | None
    reason: str | None
    mime: str | None


@dataclass(frozen=True, slots=True)
class Inbound:
    seq: int
    chat_id: str
    chat_alias: str | None
    chat_name: str
    chat_kind: str
    message_id: str
    sender: str
    sender_key: str | None
    text: str
    message_kind: str
    truncated: bool
    time_ms: int
    files: tuple[File | NoFile, ...]

    @property
    def is_from_owner(self) -> bool:
        return (self.sender, self.sender_key) == (OWNER, None)


@dataclass(frozen=True, slots=True)
class Item:
    id: int
    chat_id: str
    client_key: str
    state: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class Passed:
    seq: int
    item: Item | None = None


@dataclass(frozen=True, slots=True)
class Reply:
    key: str
    chat_id: str
    items: tuple[int, ...]
    ends: tuple[str, ...]
    whole: bool = True
    texts: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True, slots=True)
class Ended:
    state: str
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class SentFile:
    key: str
    chat_id: str
    store: str
    name: str
    item: int | Ended


@dataclass(frozen=True, slots=True)
class Lost:
    reply: Reply | SentFile
    arrived: int
    state: str
    reason: str | None


class Fate(Enum):
    ARRIVED = "arrived"
    WAITS = "waits"
    GONE = "gone"


@dataclass(frozen=True, slots=True)
class Chat:
    chat_id: str
    name: str
    chat_kind: str


@dataclass(frozen=True, slots=True)
class Position:
    seq: int = 0
    generation: str = ""


class Renewed(Exception):
    def __init__(self, generation: str) -> None:
        super().__init__("the adapter's store is another one")
        self.generation = generation


class Reached(Exception):
    pass


class Cursor:
    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> Position:
        try:
            seq, generation = self.path.read_text().split()
            return Position(int(seq), generation)
        except (FileNotFoundError, ValueError):
            return Position()

    def write(self, position: Position) -> None:
        _write(self.path, f"{position.seq} {position.generation}\n")


class Names:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.rooms: dict[str, str | None] = {}
        if path.exists():
            self.rooms = json.loads(path.read_text())

    def room(self, name: str) -> str:
        room = self.rooms.get(name, name)
        if room is None:
            raise Refused(404, "no_chat_has_the_alias")
        return room

    def give(self, name: str, room: str | None) -> None:
        rooms = self.rooms | {name: room}
        _write(self.path, json.dumps(rooms))
        self.rooms = rooms


def made_ms(key: str) -> int:
    made = key.partition("-")[0]
    return int(made) if made.isascii() and made.isdigit() else 0


def _new_key() -> str:
    return f"{time.time_ns() // 1_000_000:013}-{uuid.uuid4().hex}"


def _is_recent(key: str) -> bool:
    return time.time_ns() // 1_000_000 - made_ms(key) <= KEPT_MS


def _write(path: Path, text: str, mode: int = 0o666) -> None:
    partial = path.with_name(path.name + ".partial")
    with open(partial, "w", opener=lambda to, how: os.open(to, how, mode)) as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)


class Client:
    def __init__(self, url: str, token: str, timeout_s: float = 10.0) -> None:
        self.url = url
        self.token = token
        self.timeout_s = timeout_s

    def _http(self, read_s: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.url,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=httpx.Timeout(self.timeout_s, read=read_s or self.timeout_s),
            trust_env=False,
        )

    async def stream(
        self,
        position: Position,
        handle: Callable[[Inbound | Passed], Awaitable[None]],
        chat_id: str | None = None,
    ) -> None:
        asked = {"after": str(position.seq)}
        if chat_id is not None:
            asked["chat"] = chat_id
        try:
            async with (
                self._http(IDLE_S) as http,
                http.stream("GET", "/v1/events", params=asked) as response,
            ):
                if response.status_code != 200:
                    await response.aread()
                    raise _refusal(response)
                generation = response.headers.get("Store-Generation", "")
                if generation != position.generation:
                    raise Renewed(generation)
                if chat_id is None:
                    log.info("reading the adapter's events")
                fields: dict[str, str] = {}
                async for line in lines_of(response.aiter_bytes()):
                    if line:
                        name, _, value = line.partition(":")
                        fields[name] = value.removeprefix(" ")
                        continue
                    if fields.get("event", "message") == "message" and "data" in fields:
                        await handle(_inbound(json.loads(fields["data"])))
                    elif fields.get("id", "").isdigit():
                        is_item = fields.get("event") == "item" and "data" in fields
                        item = _item(json.loads(fields["data"])) if is_item else None
                        await handle(Passed(int(fields["id"]), item))
                    fields = {}
        except httpx.HTTPError as e:
            raise Unreachable(type(e).__name__) from e

    async def between(
        self, chat_id: str, after: Position, until: int
    ) -> list[Inbound | Passed]:
        found: list[Inbound | Passed] = []

        async def handle(event: Inbound | Passed) -> None:
            if event.seq >= until:
                raise Reached
            found.append(event)

        try:
            await self.stream(after, handle, chat_id)
        except Reached:
            return found
        raise Unreachable("the adapter closed the stream")

    async def newest(
        self, chat_id: str, count: int, counts: Callable[[Inbound], bool]
    ) -> list[Inbound]:
        found: list[Inbound] = []
        asked = {"chat": chat_id, "limit": str(min(count, PAGE))}
        while True:
            response = await self._request("GET", "/v1/messages", params=asked)
            if response.status_code != 200:
                raise _refusal(response)
            page = response.json()
            found += filter(counts, map(_inbound, page["messages"]))
            if len(found) >= count or page["next"] is None:
                return found[:count]
            asked["cursor"] = page["next"]

    async def store(self) -> str:
        response = await self._request("GET", "/v1/health")
        if response.status_code != 200:
            raise _refusal(response)
        return str(response.json()["store"]["generation"])

    async def reply(
        self, chat_id: str, texts: Sequence[str], client_key: str, store: str
    ) -> tuple[Item, ...]:
        body = _body(chat_id, texts, client_key)
        named = {"Store-Generation": store}
        response = await self._request("POST", "/v1/replies", body, named)
        if response.status_code != 202:
            raise _refusal(response)
        return tuple(_item(item) for item in response.json()["items"])

    def look_up(self, item_id: int) -> Item | None:
        timeout_s = min(self.timeout_s, LOOKUP_S)
        response = self._ask(timeout_s, "GET", f"/v1/outbox/{item_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _refusal(response)
        return _item(response.json())

    def post_file(
        self, chat_id: str, path: Path, name: str, client_key: str, store: str
    ) -> Item:
        with path.open("rb") as file:
            response = self._ask(
                self.timeout_s,
                "POST",
                "/v1/outbox/files",
                params={"chat_id": chat_id, "client_key": client_key, "name": name},
                headers={"Store-Generation": store},
                content=file,
            )
        if response.status_code != 202:
            raise _refusal(response)
        return _item(response.json())

    async def chat(self, chat_id: str) -> Chat | None:
        response = await self._request("GET", f"/v1/chats/{chat_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _refusal(response)
        chat = response.json()
        return Chat(chat["chat_id"], chat["name"], chat["chat_kind"])

    async def file(self, file_id: int) -> bytes:
        response = await self._request("GET", f"/v1/files/{file_id}")
        if response.status_code != 200:
            raise _refusal(response)
        return response.content

    def _ask(
        self, timeout_s: float, method: str, path: str, **sent: Any
    ) -> httpx.Response:
        try:
            with httpx.Client(
                base_url=self.url,
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=timeout_s,
                trust_env=False,
            ) as http:
                return http.request(method, path, **sent)
        except httpx.HTTPError as e:
            raise Unreachable(type(e).__name__) from e

    async def _request(
        self,
        method: str,
        path: str,
        json: Mapping[str, object] | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            async with self._http() as http:
                return await http.request(
                    method, path, json=json, headers=headers, params=params
                )
        except httpx.HTTPError as e:
            raise Unreachable(type(e).__name__) from e


class Replies:
    def __init__(self, folder: Path, client: Client) -> None:
        self.folder = folder
        self.client = client
        self._changing = threading.Lock()
        folder.mkdir(parents=True, exist_ok=True)
        for path in folder.iterdir():
            if path.suffix == ".partial" or not _is_recent(path.name):
                path.unlink(missing_ok=True)

    def note(self, reply: Reply | SentFile) -> None:
        with self._changing:
            _write(self.folder / reply.key, json.dumps(_kept(reply)))
            for older in self._of(reply.chat_id)[:-KEPT]:
                self._drop(older)

    def lost(self, chat_id: str, store: str) -> list[Lost]:
        with self._changing:
            replies = self._of(chat_id)
        found = []
        for reply in replies:
            try:
                fate = fate_of(reply, self.client.look_up, store)
            except (Unreachable, Refused) as e:
                log.warning("cannot ask what became of a reply: %s", e)
                break
            if isinstance(fate, Lost):
                found.append(fate)
            elif fate is not Fate.WAITS:
                self.forget([reply])
        return found

    def forget(self, replies: Iterable[Reply | SentFile]) -> None:
        with self._changing:
            for reply in replies:
                self._drop(reply)

    def _drop(self, reply: Reply | SentFile) -> None:
        (self.folder / reply.key).unlink(missing_ok=True)

    def _of(self, chat_id: str) -> list[Reply | SentFile]:
        replies = []
        for path in self.folder.iterdir():
            try:
                reply = _noted(path.name, json.loads(path.read_text()))
            except (OSError, ValueError, TypeError, KeyError):
                continue
            if reply.chat_id == chat_id and _is_recent(reply.key):
                replies.append(reply)
        return sorted(replies, key=lambda reply: (made_ms(reply.key), _first(reply)))


def _kept(reply: Reply | SentFile) -> dict[str, object]:
    if isinstance(reply, SentFile):
        return asdict(reply)
    return {
        "chat_id": reply.chat_id,
        "items": reply.items,
        "ends": reply.ends,
        "whole": reply.whole,
    }


def _noted(key: str, kept: dict[str, Any]) -> Reply | SentFile:
    chat_id = str(kept["chat_id"])
    if "name" in kept:
        item = kept["item"]
        if isinstance(item, dict):
            item = Ended(str(item["state"]), _optional(item["reason"]))
        else:
            item = _int(item)
        return SentFile(key, chat_id, str(kept["store"]), str(kept["name"]), item)
    items, ends = tuple(map(int, kept["items"])), tuple(map(str, kept["ends"]))
    if not len(ends) == len(items) > 0:
        raise ValueError("a reply has one end for each item")
    return Reply(key, chat_id, items, ends, kept["whole"] is True)


def _first(reply: Reply | SentFile) -> int:
    if isinstance(reply, Reply):
        return reply.items[0]
    return reply.item if isinstance(reply.item, int) else 0


class Shelf:
    def __init__(self, path: Path, holds: int) -> None:
        self.path = path
        self.holds = holds
        self._changing = threading.Lock()

    def read(self) -> dict[str, Any]:
        try:
            kept = json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return kept if isinstance(kept, dict) else {}

    def put(self, key: str, value: object) -> None:
        with self._changing:
            kept = self.read()
            kept.pop(key, None)
            newest = [*kept.items(), (key, value)][-self.holds :]
            _write(self.path, json.dumps(dict(newest)), 0o600)


def fate_of(
    reply: Reply | SentFile, look_up: Callable[[int], Item | None], store: str
) -> Lost | Fate:
    if isinstance(reply, SentFile):
        return _fate_of_file(reply, look_up) if reply.store == store else Fate.GONE
    last = look_up(reply.items[-1])
    if last is None or last.client_key != reply.key:
        return Fate.GONE
    if last.state == "executed":
        if reply.whole:
            return Fate.ARRIVED
        return Lost(reply, len(reply.items), "failed", "too_large")
    if last.state in WAITING:
        return Fate.WAITS
    for arrived, item_id in enumerate(reply.items[:-1]):
        item = look_up(item_id)
        if item is None or item.client_key != reply.key:
            return Fate.GONE
        if item.state in WAITING:
            return Fate.WAITS
        if item.state != "executed":
            return Lost(reply, arrived, item.state, item.reason)
    return Lost(reply, len(reply.items) - 1, last.state, last.reason)


def _fate_of_file(file: SentFile, look_up: Callable[[int], Item | None]) -> Lost | Fate:
    ended = file.item
    if isinstance(ended, int):
        item = look_up(ended)
        if item is None or item.client_key != file.key:
            return Fate.GONE
        if item.state == "executed":
            return Fate.ARRIVED
        if item.state in WAITING:
            return Fate.WAITS
        ended = Ended(item.state, item.reason)
    return Lost(file, 0, ended.state, ended.reason)


async def lines_of(chunks: AsyncIterable[bytes]) -> AsyncGenerator[str]:
    begun, after_cr = b"", False
    async for chunk in chunks:
        if after_cr and chunk[:1] == b"\n":
            chunk, after_cr = chunk[1:], False
        if chunk:
            after_cr = chunk[-1:] == b"\r"
            *lines, begun = LINE_END.split(begun + chunk)
            for line in lines:
                yield line.decode(errors="replace")


async def finish[Result](work: Awaitable[Result]) -> Result:
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        raise


def fitting(chat_id: str, texts: Sequence[str], client_key: str) -> int:
    def size(count: int) -> int:
        body = _body(chat_id, texts[:count], client_key)
        return len(httpx.Request("POST", "http://adapter", json=body).content)

    return bisect_right(range(1, len(texts) + 1), REQUEST_BYTES, key=size)


class Outbound:
    def __init__(
        self,
        client: Client,
        markers: Sequence[str] = (),
        cut: Callable[[str], Sequence[str]] = lambda text: [text],
        end: Callable[[str], str] = lambda text: text,
        earlier_store: str = "",
    ) -> None:
        self.client = client
        self._markers = tuple(markers)
        self._cut = cut
        self._end = end
        self._earlier_store = earlier_store
        self._failed: dict[tuple[str, str], tuple[str, str]] = {}

    async def deliver(self, chat_id: str, text: str, store: str = "") -> Reply:
        text, key, store = self._request(chat_id, text, store)
        texts = self._cut(text)
        sent = texts[: fitting(chat_id, texts, key)]
        store, items = await self._hand_over(
            store, lambda store: self.client.reply(chat_id, sent, key, store)
        )
        if isinstance(items, Unreachable | Refused):
            self._failed[chat_id, text] = key, store
            while len(self._failed) > FAILED:
                del self._failed[next(iter(self._failed))]
            raise items
        if len(sent) < len(texts):
            log.warning(
                "a reply is too large for one request: %d of its %d pieces leave",
                len(sent),
                len(texts),
            )
        return Reply(
            key,
            items[0].chat_id,
            tuple(item.id for item in items),
            tuple(map(self._end, sent)),
            len(sent) == len(texts),
            tuple(sent),
        )

    async def deliver_file(
        self, chat_id: str, path: Path, name: str, store: str = ""
    ) -> SentFile:
        key = _new_key()

        def post(store: str) -> Awaitable[Item]:
            return asyncio.to_thread(
                self.client.post_file, chat_id, path, name, key, store
            )

        try:
            store, answer = await self._hand_over(store, post)
        except OSError:
            return SentFile(key, chat_id, store, name, Ended("failed", "unreadable"))
        match answer:
            case Item():
                return SentFile(key, answer.chat_id, store, name, answer.id)
            case Refused():
                ended = Ended("failed", answer.error)
            case Unreachable():
                ended = Ended("unknown")
        return SentFile(key, chat_id, store, name, ended)

    async def _hand_over[Answer](
        self, store: str, ask: Callable[[str], Awaitable[Answer]]
    ) -> tuple[str, Answer | Unreachable | Refused]:
        attempt = 1
        while True:
            try:
                store = store or await self.client.store()
                return store, await ask(store)
            except (Unreachable, Refused) as e:
                if attempt == 1 and isinstance(e, Refused):
                    return store, e
                if attempt == ATTEMPTS or isinstance(e, Refused):
                    return store, Unreachable(str(e))
                attempt += 1

    def _request(self, chat_id: str, text: str, store: str) -> tuple[str, str, str]:
        for marker in self._markers:
            original = text.removeprefix(marker)
            if original != text:
                if failed := self._failed.pop((chat_id, original), None):
                    return original, *failed
                store = store or self._earlier_store
        return text, _new_key(), store


async def follow(
    client: Client,
    cursor: Cursor,
    accept: Callable[[Inbound, str], Awaitable[None]],
    retry_s: float = 5.0,
    now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
) -> None:
    position = await asyncio.to_thread(cursor.read)

    async def handle(event: Inbound | Passed) -> None:
        nonlocal position
        if (
            isinstance(event, Inbound)
            and not event.is_from_owner
            and now_ms() - event.time_ms <= MAX_AGE_MS
        ):
            await accept(event, position.generation)
        handled = Position(event.seq, position.generation)
        await finish(asyncio.to_thread(cursor.write, handled))
        position = handled

    task = asyncio.current_task()
    assert task is not None
    failure = None
    while True:
        # anyio before 4.16.0 can lose a cancellation that arrives while httpx connects (agronholm/anyio#1214).
        if task.cancelling():
            raise asyncio.CancelledError
        try:
            await client.stream(position, handle)
            why = "the adapter closed the stream"
        except Renewed as renewed:
            if position.generation:
                log.warning(
                    "the adapter's store is another one, so reading starts at its"
                    " first message"
                )
            position = Position(0, renewed.generation)
            continue
        except Unreachable as e:
            why = f"cannot reach the adapter: {e}"
        except Refused as e:
            why = f"the adapter refused the stream: {e}"
        # Hermes may raise anything from accept, and an error that escapes ends the stream until a restart.
        except Exception as e:  # noqa: BLE001
            why = f"could not hand a message over: {type(e).__name__}"
        if why != failure:
            log.warning("%s", why)
        failure = why
        await asyncio.sleep(retry_s)


def _body(chat_id: str, texts: Sequence[str], client_key: str) -> dict[str, object]:
    return {"chat_id": chat_id, "texts": list(texts), "client_key": client_key}


def _refusal(response: httpx.Response) -> Refused:
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError):
        error = "error"
    return Refused(response.status_code, str(error))


def _item(data: dict[str, object]) -> Item:
    return Item(
        _int(data["id"]),
        str(data["chat_id"]),
        str(data["client_key"]),
        str(data["state"]),
        _optional(data.get("reason")),
    )


def _inbound(data: dict[str, object]) -> Inbound:
    return Inbound(
        seq=_int(data["seq"]),
        chat_id=str(data["chat_id"]),
        chat_alias=_optional(data.get("chat_alias")),
        chat_name=str(data["chat_name"]),
        chat_kind=str(data["chat_kind"]),
        message_id=str(data["message_id"]),
        sender=str(data["sender"]),
        sender_key=_optional(data["sender_key"]),
        text=str(data["text"]),
        message_kind=str(data["message_kind"]),
        truncated=data["truncated"] is True,
        time_ms=_int(data["time_ms"]),
        files=_files(data),
    )


def _files(data: dict[str, object]) -> tuple[File | NoFile, ...]:
    files = data["files"]
    if not isinstance(files, list):
        raise TypeError("the adapter sent files that are no list")
    return tuple(_file(file) for file in files)


def _file(data: dict[str, object]) -> File | NoFile:
    name = _optional(data.get("name"))
    if data["state"] == "ready":
        return File(_int(data["id"]), name, str(data["mime"]), _int(data["size"]))
    reason = str(data["reason"]) if data["state"] == "failed" else None
    return NoFile(name, reason, _optional(data.get("mime")))


def _optional(value: object) -> str | None:
    return None if value is None else str(value)


def _int(value: object) -> int:
    if not isinstance(value, int):
        raise TypeError("the adapter sent a number that is no whole number")
    return value
