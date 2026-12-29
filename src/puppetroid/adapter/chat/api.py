import base64
import json
import re
import secrets
import shutil
import socket
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO
from urllib.parse import parse_qs, urlsplit

from puppetroid.adapter import mcp
from puppetroid.adapter.chat.channel import Adapter, FileAdapter
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import MAX_SENT, Files
from puppetroid.adapter.chat.mcp import instructions, tools
from puppetroid.adapter.chat.model import (
    ALIAS,
    CHAT_ID,
    AllowedChat,
    Arrived,
    Client,
    Cursor,
    Item,
    Kept,
    Newest,
    NotServed,
    OtherStore,
    Query,
    ReusedKey,
    StoredFile,
    StoredMessage,
)
from puppetroid.adapter.chat.outbox import (
    LIFETIME_S,
    changed_after,
    clock_ms,
    counts,
    enqueue_pieces,
    expire,
    item,
)
from puppetroid.adapter.chat.payload import File, Payload, Text
from puppetroid.adapter.chat.status import Board, Up
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.clients import known_client

MAX_BODY = 65536
MAX_DISCARDED = 16 * MAX_BODY
PIECE = 65536
BATCH = 500
PAGE = 50
MAX_PAGE = 500
MAX_DIGITS = 18
MAX_INTEGER = 2**63
FILE_NAME = re.compile(r"[^/\x00-\x1f\x7f]{1,255}")

type Body = dict[str, object]
type Route = tuple[str, re.Pattern[str], Callable[..., None]]


@dataclass(frozen=True, slots=True)
class Api:
    database: Path
    app: Adapter
    clients: Mapping[str, bytes]
    feed: Feed
    wake: threading.Event
    board: Board
    files: Files
    bodies: Files
    keepalive_s: float = 15.0
    lifetime_ms: int = LIFETIME_S * 1000
    now_ms: Callable[[], int] = clock_ms
    max_sent: int = MAX_SENT

    def chat(self, chat: AllowedChat) -> Body:
        return {
            "chat_id": chat.chat_id,
            "alias": chat.alias,
            "name": chat.name,
            "chat_kind": kind(chat.is_group),
            "can_reply": chat.can_reply,
            "last_message_ms": chat.last_message_ms,
        }

    def message(self, stored: StoredMessage) -> Body:
        return message(self.app, stored)

    def item(self, found: Item) -> Body:
        return {
            "id": found.id,
            "chat_id": found.chat_id,
            "client_key": found.client_key,
            "state": found.state.value,
            "reason": found.reason,
            "predecessor_id": found.predecessor_id,
        }

    def announce(self, queued: Item) -> None:
        self.feed.publish(queued.seq)
        self.wake.set()

    def open_file(
        self, store: Store, client: str, file_id: int
    ) -> tuple[Kept, BinaryIO] | None:
        kept = store.served_file(client, file_id)
        if kept is None:
            return None
        try:
            return kept, self.files.open(kept.sha256)
        except FileNotFoundError:
            return None


class Refusal(Exception):
    def __init__(self, status: HTTPStatus, error: str) -> None:
        super().__init__(error)
        self.status = status
        self.error = error


INVALID = Refusal(HTTPStatus.BAD_REQUEST, "invalid_request")
NOT_FOUND = Refusal(HTTPStatus.NOT_FOUND, "not_found")
TOO_LARGE = Refusal(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too_large")
NO_FILES = Refusal(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "no_files")
UNSUPPORTED_TYPE = Refusal(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "unsupported_type")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], api: Api) -> None:
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)
        self.api = api


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    disable_nagle_algorithm = True
    store: Store
    body: bytes
    unread: int
    client: str

    @property
    def api(self) -> Api:
        assert isinstance(self.server, Server)
        return self.server.api

    def setup(self) -> None:
        super().setup()
        self.store = Store(self.api.database, self.api.app.schema)

    def finish(self) -> None:
        self.store.close()
        super().finish()

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _handle(self) -> None:
        self.unread = 0
        try:
            self.unread = self._length()
            if not self._methods(UPLOADS):
                self.body = self._read_body()
            methods = self._methods(OPEN_ROUTES)
            if not methods:
                self.client = self._authenticate()
                methods = self._methods(ROUTES + MCP_ROUTES)
            if not methods:
                raise NOT_FOUND
            if self.command not in methods:
                raise Refusal(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")
            handler, found = methods[self.command]
            handler(self, *found.groups())
        except Refusal as refusal:
            if self.unread > MAX_DISCARDED:
                self.close_connection = True
            else:
                self.rfile.read(self.unread)
            self.send_json(refusal.status, {"error": refusal.error})
        except ConnectionError:
            self.close_connection = True

    def _methods(
        self, routes: list[Route]
    ) -> dict[str, tuple[Callable[..., None], re.Match[str]]]:
        return {
            method: (handler, found)
            for method, path, handler in routes
            if (found := path.fullmatch(urlsplit(self.path).path))
        }

    def _length(self) -> int:
        length = self.headers.get("Content-Length", "0")
        if not length.isascii() or not length.isdigit():
            self.close_connection = True
            raise INVALID
        return int(length)

    def _read_body(self) -> bytes:
        if self.unread > MAX_BODY:
            raise TOO_LARGE
        body = self.rfile.read(self.unread)
        self.unread = 0
        return body

    def pieces(self) -> Iterator[bytes]:
        while self.unread:
            wanted = min(PIECE, self.unread)
            piece = self.rfile.read(wanted)
            if len(piece) < wanted:
                raise ConnectionAbortedError("the body broke off")
            self.unread -= wanted
            yield piece

    def _authenticate(self) -> str:
        client = known_client(self.api.clients, self.headers.get("Authorization"))
        if client is None:
            raise Refusal(HTTPStatus.UNAUTHORIZED, "unauthorized")
        return client

    def given(self) -> dict[str, str]:
        given = parse_qs(urlsplit(self.path).query)
        return {name: values[-1] for name, values in given.items()}

    def send_json(
        self,
        status: HTTPStatus,
        body: Body | None,
        headers: Mapping[str, str] = MappingProxyType({}),
    ) -> None:
        payload = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in headers.items():
            self.send_header(name, value)
        if status is HTTPStatus.UNAUTHORIZED:
            self.send_header("WWW-Authenticate", "Bearer")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)


def stream_events(handler: Handler) -> None:
    given = handler.given()
    after = handler.headers.get("Last-Event-ID")
    if after is None:
        after = given.get("after", "")
    if not after.isascii() or not after.isdigit():
        raise INVALID
    followed = Query(
        chat=_chat(handler.store, given["chat"]) if "chat" in given else None,
        sender=given.get("sender"),
        limit=BATCH,
    )
    api = handler.api
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Store-Generation", handler.store.generation())
    handler.send_header("Connection", "close")
    handler.end_headers()
    seq = int(after)
    try:
        while True:
            latest = api.feed.latest()
            expire(handler.store, api.now_ms())
            while batch := _events_after(handler, followed, seq):
                handler.wfile.write(b"".join(event for _, event in batch))
                seq = batch[-1][0]
            handler.wfile.flush()
            if not api.feed.wait_past(latest, api.keepalive_s):
                handler.wfile.write(b": keep-alive\n\n")
    except OSError:
        pass


def _events_after(
    handler: Handler, followed: Query, seq: int
) -> list[tuple[int, bytes]]:
    api = handler.api
    with handler.store.snapshot():
        messages = handler.store.find(
            Client(handler.client), replace(followed, order=Arrived(seq))
        ).messages
        items = changed_after(handler.store, handler.client, seq, BATCH)
    complete_to = min(
        (batch[-1].seq for batch in (messages, items) if len(batch) == BATCH),
        default=None,
    )
    events = sorted(
        [
            (stored.seq, _sse("message", stored.seq, api.message(stored)))
            for stored in messages
        ]
        + [
            (
                changed.seq,
                _sse("item", changed.seq, {"seq": changed.seq} | api.item(changed)),
            )
            for changed in items
        ]
    )
    return [event for event in events if complete_to is None or event[0] <= complete_to]


def find_messages(handler: Handler) -> None:
    given = handler.given()
    query = Query(
        order=Newest(_cursor(given["cursor"]) if "cursor" in given else None),
        chat=_chat(handler.store, given["chat"]) if "chat" in given else None,
        sender=given.get("sender"),
        since_ms=_whole(given["since"]) if "since" in given else None,
        until_ms=_whole(given["until"]) if "until" in given else None,
        text=given.get("q"),
        limit=_whole(given["limit"]) if "limit" in given else PAGE,
    )
    if not 1 <= query.limit <= MAX_PAGE:
        raise INVALID
    page = handler.store.find(Client(handler.client), query)
    following = None
    if page.more:
        last = page.messages[-1]
        following = _sealed(Cursor(last.message.time_ms, last.seq, page.position))
    handler.send_json(
        HTTPStatus.OK,
        {
            "messages": [handler.api.message(found) for found in page.messages],
            "next": following,
        },
        {
            "Feed-Position": str(page.position),
            "Store-Generation": handler.store.generation(),
        },
    )


def queue_item(handler: Handler) -> None:
    body = _reply(handler)
    (queued,) = _queue_texts(handler, body, [body.get("text")])
    handler.send_json(HTTPStatus.ACCEPTED, handler.api.item(queued))


def queue_pieces(handler: Handler) -> None:
    body = _reply(handler)
    queued = _queue_texts(handler, body, body.get("texts"))
    handler.send_json(
        HTTPStatus.ACCEPTED, {"items": [handler.api.item(piece) for piece in queued]}
    )


def queue_file(handler: Handler) -> None:
    api = handler.api
    if not isinstance(api.app, FileAdapter):
        raise NO_FILES
    given = handler.given()
    chat, client_key = given.get("chat_id"), given.get("client_key")
    name = given.get("name", "")
    if not (chat and client_key and FILE_NAME.fullmatch(name) and handler.unread):
        raise INVALID
    if handler.unread > api.max_sent:
        raise TOO_LARGE
    if api.app.refuses(name):
        raise UNSUPPORTED_TYPE
    body = secrets.token_hex(16)
    sha256 = api.bodies.write(body, handler.pieces())
    try:
        (queued,) = _queue(handler, chat, client_key, [File(name, sha256, body)])
    except Refusal:
        api.bodies.remove((body,))
        raise
    match queued.payload:
        case File(body=kept) if kept != body:
            api.bodies.remove((body,))
    handler.send_json(HTTPStatus.ACCEPTED, api.item(queued))


def _reply(handler: Handler) -> Body:
    try:
        body = json.loads(handler.body)
    except ValueError:
        raise INVALID from None
    if not isinstance(body, dict):
        raise INVALID
    return body


def _queue_texts(handler: Handler, body: Body, texts: object) -> tuple[Item, ...]:
    chat, client_key = body.get("chat_id"), body.get("client_key")
    if (
        not isinstance(chat, str)
        or not isinstance(client_key, str)
        or not isinstance(texts, list)
        or not (chat and client_key and texts)
        or not all(isinstance(text, str) and text for text in texts)
    ):
        raise INVALID
    return _queue(handler, chat, client_key, [Text(text) for text in texts])


def _queue(
    handler: Handler, chat: str, client_key: str, payloads: Sequence[Payload]
) -> tuple[Item, ...]:
    api = handler.api
    named = handler.headers.get("Store-Generation")
    queued = enqueue_pieces(
        handler.store,
        handler.client,
        chat,
        payloads,
        client_key,
        api.now_ms(),
        api.lifetime_ms,
        None if named is None else named.strip(),
    )
    if isinstance(queued, OtherStore):
        raise Refusal(HTTPStatus.PRECONDITION_FAILED, "store_replaced")
    if isinstance(queued, NotServed):
        raise Refusal(HTTPStatus.FORBIDDEN, "chat_not_allowed")
    if isinstance(queued, ReusedKey):
        raise Refusal(HTTPStatus.CONFLICT, "idempotency_conflict")
    api.announce(queued[-1])
    return queued


def show_item(handler: Handler, item_id: str) -> None:
    found = item(handler.store, handler.client, int(item_id), handler.api.now_ms())
    if found is None:
        raise NOT_FOUND
    handler.send_json(HTTPStatus.OK, handler.api.item(found))


def send_file(handler: Handler, file_id: str) -> None:
    opened = handler.api.open_file(handler.store, handler.client, int(file_id))
    if opened is None:
        raise NOT_FOUND
    kept, file = opened
    with file:
        handler.send_response(HTTPStatus.OK)
        handler.send_header("Content-Type", kept.mime)
        handler.send_header("Content-Length", str(kept.size))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        try:
            shutil.copyfileobj(file, handler.wfile)
        except OSError:
            handler.close_connection = True


def list_chats(handler: Handler) -> None:
    allowed = handler.store.allowed_chats(handler.client)
    handler.send_json(
        HTTPStatus.OK, {"chats": [handler.api.chat(chat) for chat in allowed]}
    )


def show_chat(handler: Handler, named: str) -> None:
    chat = handler.store.chat(handler.store.resolve(named))
    if chat is None or not handler.store.serves(handler.client, chat.chat_id):
        raise NOT_FOUND
    handler.send_json(
        HTTPStatus.OK,
        {
            "chat_id": chat.chat_id,
            "alias": chat.alias,
            "name": chat.name,
            "chat_kind": kind(chat.is_group),
        },
    )


def answer_mcp(handler: Handler) -> None:
    api, store, client = handler.api, handler.store, handler.client
    handler.send_json(
        *mcp.answer(
            client,
            handler.headers,
            handler.body,
            instructions(api, store, client),
            tools(api, store, client),
        )
    )


def check_health(handler: Handler) -> None:
    if not isinstance(handler.api.board.read().owner, Up) or handler.store.halted():
        raise Refusal(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable")
    handler.send_json(HTTPStatus.OK, {})


def show_health(handler: Handler) -> None:
    api = handler.api
    status = api.board.read()
    now_ms = api.now_ms()
    latest_seq, last_message_ms = handler.store.latest(handler.client)
    in_state, first_queued_expiry_ms = counts(handler.store, handler.client, now_ms)
    files = handler.store.file_counts(handler.client)
    oldest_queued_age_ms = (
        None
        if first_queued_expiry_ms is None
        else max(0, now_ms - (first_queued_expiry_ms - api.lifetime_ms))
    )
    handler.send_json(
        HTTPStatus.OK,
        {
            "owner": {
                "connected": isinstance(status.owner, Up),
                "since_ms": status.owner.since_ms,
                "device_ready": isinstance(status.owner, Up)
                and status.owner.device_ready,
                "last_event_ms": status.last_event_ms,
            },
            "halted": handler.store.halted(),
            "store": {
                "generation": handler.store.generation(),
                "latest_seq": latest_seq,
                "last_message_ms": last_message_ms,
            },
            "outbox": {state.value: count for state, count in in_state.items()}
            | {"oldest_queued_age_ms": oldest_queued_age_ms},
            "reported": {
                "parse_failures": _by_reason(status.parse_failures),
                "skipped": _by_reason(status.skipped),
                "dropped": status.dropped,
            },
            "files": {
                "kept": files.kept,
                "bytes": files.bytes,
                "failed": _by_reason(files.failed),
            },
        },
    )


OPEN_ROUTES: list[Route] = [
    ("GET", re.compile(r"/healthz"), check_health),
]

UPLOADS: list[Route] = [
    ("POST", re.compile(r"/v1/outbox/files"), queue_file),
]

ROUTES: list[Route] = [
    *UPLOADS,
    ("GET", re.compile(r"/v1/health"), show_health),
    ("GET", re.compile(r"/v1/events"), stream_events),
    ("GET", re.compile(r"/v1/messages"), find_messages),
    ("POST", re.compile(r"/v1/outbox"), queue_item),
    ("POST", re.compile(r"/v1/replies"), queue_pieces),
    ("GET", re.compile(r"/v1/outbox/(\d{1,18})"), show_item),
    ("GET", re.compile(r"/v1/files/(\d{1,18})"), send_file),
    ("GET", re.compile(r"/v1/chats"), list_chats),
    ("GET", re.compile(rf"/v1/chats/({CHAT_ID.pattern}|{ALIAS.pattern})"), show_chat),
]

MCP_ROUTES: list[Route] = [("POST", re.compile(mcp.PATH), answer_mcp)]


def _whole(value: str) -> int:
    if not value.isascii() or not value.isdigit() or len(value) > MAX_DIGITS:
        raise INVALID
    return int(value)


def _chat(store: Store, named: str) -> str:
    if not CHAT_ID.fullmatch(named) and not ALIAS.fullmatch(named):
        raise INVALID
    return store.resolve(named)


def _sealed(cursor: Cursor) -> str:
    place = json.dumps([cursor.time_ms, cursor.seq, cursor.position])
    return base64.urlsafe_b64encode(place.encode()).decode().rstrip("=")


def _cursor(sealed: str) -> Cursor:
    try:
        place = json.loads(base64.urlsafe_b64decode(sealed + "=" * (-len(sealed) % 4)))
    except ValueError:
        raise INVALID from None
    if (
        not isinstance(place, list)
        or len(place) != 3
        or not all(type(part) is int and abs(part) < MAX_INTEGER for part in place)
    ):
        raise INVALID
    return Cursor(*place)


def kind(is_group: bool) -> str:
    return "group" if is_group else "direct"


def _by_reason[Reason: Enum](counted: Mapping[Reason, int]) -> dict[str, int]:
    return {
        reason.value: counted[reason]
        for reason in sorted(counted, key=lambda reason: reason.value)
    }


def _file(stored: StoredFile) -> Body:
    file = stored.file
    body: Body = {
        "state": "ready" if isinstance(file, Kept) else "failed",
        "id": stored.id,
        "name": file.name,
        "mime": file.mime,
        "size": file.size,
    }
    return body if isinstance(file, Kept) else body | {"reason": file.reason.value}


def message(app: Adapter, stored: StoredMessage) -> Body:
    said = stored.message
    return {
        "seq": stored.seq,
        "chat_id": said.chat_id,
        "chat_alias": stored.chat_alias,
        "chat_name": said.chat_name,
        "chat_kind": kind(said.is_group),
        "message_id": said.message_id,
        "sender": said.sender,
        "sender_key": said.sender_key,
        "text": said.text,
        "message_kind": app.kind(said.text),
        "truncated": app.truncated(said.text),
        "time_ms": said.time_ms,
        "files": [_file(file) for file in stored.files],
    }


def _sse(kind: str, seq: int, data: Body) -> bytes:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {kind}\nid: {seq}\ndata: {payload}\n\n".encode()
