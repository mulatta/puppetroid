import asyncio
import base64
import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from puppetroid.adapter import MAX_LINE, PROTOCOL
from puppetroid.adapter.chat.model import (
    AccountMismatch,
    FailureReason,
    Parsed,
    ParseFailure,
    Stored,
)
from puppetroid.adapter.chat.model import (
    Message as Said,
)
from puppetroid.adapter.chat.notification import App, offered_file, record
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.notifications import Posted, mapping, whole

type Message = dict[str, Any]

EXECUTED: Message = {"outcome": "executed"}
NOT_CONNECTED: Message = {"outcome": "failed", "reason": "not_connected"}
SESSION_ENDED: Message = {"outcome": "failed", "reason": "session_ended"}
REJECTED: Message = {"outcome": "failed", "reason": "rejected", "detail": "unknown key"}
SILENT = None
PIECE = 180000
JPEG = b"\xff\xd8\xff\xe0"
ID = "invented.id"
PICTURE = "[invented picture]"
CUT_AT = 100


class FakeOwner:
    def __init__(self, path: Path, adapter: str = "invented") -> None:
        self.path = path
        self.adapter = adapter
        self.ready = asyncio.Event()
        self.ready.set()
        self.unacknowledged: list[Message] = []
        self.acks: list[tuple[str, int]] = []
        self.replies: list[Message] = []
        self.refs: list[str | None] = []
        self.acts: list[Message] = []
        self.answers: list[Message | asyncio.Event | None] = []
        self.health: list[Message] | None = None
        self.reports = 0
        self.ops: list[str] = []
        self.subscriptions = 0
        self.refuse: dict[str, str] = {}
        self.on_ack: Callable[[str, int], None] = lambda session, seq: None
        self.held: dict[tuple[str, int, str], bytes] = {}
        self.reads: list[tuple[str, int]] = []
        self.on_read: Callable[[str, int], None] = lambda media, offset: None
        self.answers_reads = True
        self.rows: list[Message] = []
        self.sms_reads: list[Message] = []
        self.parts: dict[int, bytes | str] = {}
        self.part_reads: list[tuple[int, int]] = []
        self.on_part: Callable[[int, int], None] = lambda part, offset: None
        self.unlinked = False
        self.sends: list[Message] = []
        self.send_answers: list[Message | None] = []
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._subscribers: set[asyncio.StreamWriter] = set()
        self._texters: set[asyncio.StreamWriter] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def connections(self) -> int:
        return len(self._writers)

    async def start(self) -> None:
        self._server = await asyncio.start_unix_server(
            self._serve, self.path, limit=MAX_LINE
        )

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()
        self.hang_up()
        await self._server.wait_closed()
        self.path.unlink(missing_ok=True)
        self._server = None

    def hang_up(self) -> None:
        for task in self._tasks:
            task.cancel()
        for writer in self._writers:
            writer.close()

    def post(self, event: Message) -> None:
        self.unacknowledged.append(event)
        self.tell(event)

    def hold(self, event: Message, files: dict[str, bytes]) -> None:
        for media, data in files.items():
            self.held[event["session"], event["seq"], media] = data

    def add_row(self, row: Message) -> None:
        self.rows.append(row)
        for writer in self._texters:
            _send(writer, {"event": "row", "table": row["table"], "id": row["id"]})

    def link(self) -> None:
        self.unlinked = False
        for table in {row["table"] for row in self.rows}:
            newest = max(row["id"] for row in self.rows if row["table"] == table)
            for writer in self._texters:
                _send(writer, {"event": "row", "table": table, "id": newest})

    def tell(self, event: Message) -> None:
        for writer in self._subscribers:
            _send(writer, event)

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._writers.add(writer)
        greeted = False
        try:
            while line := await reader.readline():
                request = json.loads(line)
                self.ops.append(request["op"])
                if request["op"] == "hello":
                    greeted = self._hello(writer, request)
                elif not greeted:
                    _refuse(writer, request, "this op needs hello first")
                else:
                    task = asyncio.ensure_future(self._handle(writer, request))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
        except OSError:
            pass
        finally:
            self._writers.discard(writer)
            self._subscribers.discard(writer)
            self._texters.discard(writer)
            writer.close()

    def _hello(self, writer: asyncio.StreamWriter, request: Message) -> bool:
        if request["args"] != {"adapter": self.adapter, "protocol": PROTOCOL}:
            _refuse(writer, request, "no such adapter or protocol")
            return False
        _answer(writer, request, {"device": "phone", "protocol": PROTOCOL})
        return True

    async def _handle(self, writer: asyncio.StreamWriter, request: Message) -> None:
        op, args = request["op"], request["args"]
        if op in self.refuse:
            _refuse(writer, request, self.refuse[op])
            return
        match op:
            case "device.wait_ready":
                await self.ready.wait()
                _answer(writer, request, {})
            case "health.report":
                self.health = args["findings"]
                self.reports += 1
                _answer(writer, request, {})
            case "notifications.subscribe":
                _answer(writer, request, {})
                for event in self.unacknowledged:
                    _send(writer, event)
                self._subscribers.add(writer)
                self.subscriptions += 1
            case "notifications.ack":
                self.on_ack(args["session"], args["seq"])
                self.acks.append((args["session"], args["seq"]))
                self.unacknowledged = [
                    event
                    for event in self.unacknowledged
                    if event["session"] != args["session"] or event["seq"] > args["seq"]
                ]
                self.held = {
                    (session, seq, media): data
                    for (session, seq, media), data in self.held.items()
                    if session != args["session"] or seq > args["seq"]
                }
                _answer(writer, request, {})
            case "notifications.media":
                offset = args["offset"]
                self.on_read(args["media"], offset)
                self.reads.append((args["media"], offset))
                data = self.held.get((args["session"], args["seq"], args["media"]))
                if data is None:
                    _refuse(writer, request, f"no file {args['media']!r}")
                elif self.answers_reads:
                    _answer(writer, request, _piece(data, offset))
            case "notifications.reply":
                self.replies.append(args)
                self.refs.append(request.get("ref"))
                answer = self.answers.pop(0) if self.answers else EXECUTED
                if isinstance(answer, asyncio.Event):
                    await answer.wait()
                    answer = EXECUTED
                if answer is not SILENT:
                    _answer(writer, request, answer)
            case "sms.subscribe":
                self._texters.add(writer)
                _answer(writer, request, {})
            case "sms.read":
                after = args["after"]
                self.sms_reads.append(after)
                if self.unlinked:
                    _refuse(writer, request, "no link", "not_connected")
                    return
                rows = [row for row in self.rows if row["id"] > after[row["table"]]]
                _answer(writer, request, {"rows": rows[: args["limit"]]})
            case "sms.media":
                part, offset = args["part"], args["offset"]
                self.on_part(part, offset)
                self.part_reads.append((part, offset))
                if self.unlinked:
                    _refuse(writer, request, "no link", "not_connected")
                    return
                match self.parts.get(part, "gone"):
                    case str(reason):
                        _refuse(writer, request, f"no part {part}", reason)
                    case bytes(data):
                        _answer(writer, request, _piece(data, offset))
            case "sms.send":
                self.sends.append(args | {"ref": request.get("ref")})
                answer = self.send_answers.pop(0) if self.send_answers else EXECUTED
                if answer is not SILENT:
                    _answer(writer, request, answer)
            case "notifications.act":
                self.acts.append(args)
                _answer(writer, request, EXECUTED)
            case _:
                _refuse(writer, request, f"unknown op {op!r}")


def _send(writer: asyncio.StreamWriter, message: Message) -> None:
    if writer.is_closing():
        return
    writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")


def _answer(writer: asyncio.StreamWriter, request: Message, result: Message) -> None:
    _send(writer, {"id": request["id"], "ok": True, "result": result})


def _piece(data: bytes, offset: int) -> Message:
    piece = data[offset : offset + PIECE]
    return {
        "data": base64.b64encode(piece).decode(),
        "last": offset + len(piece) == len(data),
    }


def _refuse(
    writer: asyncio.StreamWriter,
    request: Message,
    error: str,
    reason: str | None = None,
) -> None:
    named = {} if reason is None else {"reason": reason}
    _send(writer, {"id": request["id"], "ok": False, "error": error} | named)


def parse(event: Mapping[str, object]) -> Parsed | ParseFailure:
    chat = mapping(event.get("extras"))
    chat_id = chat.get("invented.chat")
    if chat_id is None:
        return Parsed()
    if not isinstance(chat_id, str):
        return ParseFailure(FailureReason.NO_CHAT_ID)
    account_id = chat.get("invented.account")
    entries = event.get("messages")
    read = [
        _said(mapping(entry), chat_id, account_id, chat)
        for entry in (entries if isinstance(entries, list) else [])
    ]
    messages = tuple(
        sorted(
            (found for found, _ in read if isinstance(found, Said)),
            key=lambda found: int(found.message_id),
        )
    )
    skipped = tuple(found for found, _ in read if isinstance(found, FailureReason))
    if not messages:
        return ParseFailure(skipped[-1] if skipped else FailureReason.NO_MESSAGES)
    return Parsed(
        messages=messages,
        skipped=skipped,
        truncated=whole(event.get("truncated")) or 0,
        files={
            found.message_id: (file,)
            for found, media in read
            if isinstance(found, Said) and (file := offered_file(media))
        },
    )


def _said(
    entry: Mapping[str, object],
    chat_id: str,
    account_id: object,
    chat: Mapping[str, object],
) -> tuple[Said | FailureReason, object]:
    message_id = whole(mapping(entry.get("extras")).get(ID))
    if message_id is None:
        return FailureReason.NO_MESSAGE_ID, None
    sender, text, sender_key = (
        entry.get(key) for key in ("sender", "text", "sender_key")
    )
    if not isinstance(sender, str):
        return FailureReason.NO_SENDER, None
    if not isinstance(text, str):
        return FailureReason.NO_TEXT, None
    said = Said(
        chat_id=chat_id,
        account_id=account_id if isinstance(account_id, str) else None,
        message_id=str(message_id),
        sender=sender,
        sender_key=sender_key if isinstance(sender_key, str) else None,
        text=text,
        time_ms=whole(entry.get("time")) or 0,
        is_group=chat.get("invented.group") is True,
        chat_name=str(chat.get("invented.name")),
    )
    return said, entry.get("media")


def kind(text: str) -> str:
    return "picture" if text == PICTURE else "text"


def truncated(text: str) -> bool:
    return len(text) >= CUT_AT


APP = App("invented", "Sample", parse, kind, truncated)


SCHEMA = APP.schema


def ingest(store: Store, event: Message) -> Stored | AccountMismatch | ParseFailure:
    return record(store, Posted(event["session"], event["seq"], event), parse(event))


def picture(size: int = 64, fill: int = 0, signature: bytes = JPEG) -> bytes:
    return signature + bytes([fill]) * (size - len(signature))


def ready(media: str, data: bytes, mime: str | None = "image/jpeg") -> Message:
    return {
        "state": "ready",
        "id": media,
        "uri": f"content://invented/{media}",
        "mime": mime,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def unready(reason: str) -> Message:
    return {
        "state": "failed",
        "uri": "content://invented/failed",
        "mime": "image/",
        "reason": reason,
        "detail": "InventedException",
    }


def posted(
    seq: int,
    message_id: int | None,
    chat_id: str = "2002",
    session: str = "invented-session",
    account_id: str = "1001",
    text: str = "invented text",
    media: Message | None = None,
    sender_key: str | None = "invented-sender",
    is_group: bool = False,
    time: int | None = None,
) -> Message:
    extras = {} if message_id is None else {ID: message_id}
    return {
        "event": "posted",
        "session": session,
        "seq": seq,
        "package": "invented.app",
        "key": f"invented-key-{chat_id}",
        "post_time": seq,
        "title": "Invented Sender",
        "text": text,
        "messages": [
            {
                "text": text,
                "time": seq if time is None else time,
                "sender": "Invented Sender",
                "sender_key": sender_key,
                "extras": extras,
                "media": media,
            }
        ],
        "truncated": 0,
        "extras": {
            "invented.account": account_id,
            "invented.chat": chat_id,
            "invented.name": f"Invented Chat {chat_id}",
            "invented.group": is_group,
        },
        "actions": [
            {"index": 0, "title": "invented read", "inputs": []},
            {"index": 1, "title": "invented reply", "inputs": ["invented_input"]},
        ],
    }
