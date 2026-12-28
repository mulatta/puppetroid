import asyncio
import json
import logging
import os
import re
import time
import uuid
from collections.abc import (
    AsyncGenerator,
    AsyncIterable,
    Awaitable,
    Callable,
    Sequence,
)
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

MAX_AGE_MS = 10 * 60 * 1000
ATTEMPTS = 2
IDLE_S = 45.0
FAILED = 64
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


@dataclass(frozen=True, slots=True)
class Passed:
    seq: int


@dataclass(frozen=True, slots=True)
class Item:
    id: int
    state: str


@dataclass(frozen=True, slots=True)
class Chat:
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
        partial = self.path.with_name(self.path.name + ".partial")
        with partial.open("w") as file:
            file.write(f"{position.seq} {position.generation}\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(partial, self.path)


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
    ) -> None:
        after = {"after": position.seq}
        try:
            async with (
                self._http(IDLE_S) as http,
                http.stream("GET", "/v1/events", params=after) as response,
            ):
                if response.status_code != 200:
                    await response.aread()
                    raise _refusal(response)
                generation = response.headers.get("Store-Generation", "")
                if generation != position.generation:
                    raise Renewed(generation)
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
                        await handle(Passed(int(fields["id"])))
                    fields = {}
        except httpx.HTTPError as e:
            raise Unreachable(type(e).__name__) from e

    async def store(self) -> str:
        response = await self._request("GET", "/v1/health")
        if response.status_code != 200:
            raise _refusal(response)
        return str(response.json()["store"]["generation"])

    async def reply(
        self, chat_id: str, texts: Sequence[str], client_key: str, store: str
    ) -> tuple[Item, ...]:
        body = {"chat_id": chat_id, "texts": list(texts), "client_key": client_key}
        named = {"Store-Generation": store}
        response = await self._request("POST", "/v1/replies", body, named)
        if response.status_code != 202:
            raise _refusal(response)
        return tuple(
            Item(item["id"], item["state"]) for item in response.json()["items"]
        )

    async def chat(self, chat_id: str) -> Chat | None:
        response = await self._request("GET", f"/v1/chats/{chat_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _refusal(response)
        chat = response.json()
        return Chat(chat["name"], chat["chat_kind"])

    async def file(self, file_id: int) -> bytes:
        response = await self._request("GET", f"/v1/files/{file_id}")
        if response.status_code != 200:
            raise _refusal(response)
        return response.content

    async def _request(
        self,
        method: str,
        path: str,
        json: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            async with self._http() as http:
                return await http.request(method, path, json=json, headers=headers)
        except httpx.HTTPError as e:
            raise Unreachable(type(e).__name__) from e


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


class Outbound:
    def __init__(
        self,
        client: Client,
        markers: Sequence[str] = (),
        cut: Callable[[str], Sequence[str]] = lambda text: [text],
        earlier_store: str = "",
    ) -> None:
        self.client = client
        self._markers = tuple(markers)
        self._cut = cut
        self._earlier_store = earlier_store
        self._failed: dict[tuple[str, str], tuple[str, str]] = {}

    async def deliver(
        self, chat_id: str, text: str, store: str = ""
    ) -> tuple[Item, ...]:
        text, key, store = self._request(chat_id, text, store)
        texts = self._cut(text)
        attempt = 1
        while True:
            try:
                store = store or await self.client.store()
                return await self.client.reply(chat_id, texts, key, store)
            except (Unreachable, Refused) as e:
                if attempt < ATTEMPTS and isinstance(e, Unreachable):
                    attempt += 1
                    continue
                self._failed[chat_id, text] = key, store
                while len(self._failed) > FAILED:
                    del self._failed[next(iter(self._failed))]
                if attempt > 1 and isinstance(e, Refused):
                    raise Unreachable(str(e)) from e
                raise

    def _request(self, chat_id: str, text: str, store: str) -> tuple[str, str, str]:
        for marker in self._markers:
            original = text.removeprefix(marker)
            if original != text:
                if failed := self._failed.pop((chat_id, original), None):
                    return original, *failed
                store = store or self._earlier_store
        return text, uuid.uuid4().hex, store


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
            and (event.sender, event.sender_key) != (OWNER, None)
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


def _refusal(response: httpx.Response) -> Refused:
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError):
        error = "error"
    return Refused(response.status_code, str(error))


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
