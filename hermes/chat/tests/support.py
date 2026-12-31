import asyncio
import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from client import Client, Replies, Reply

from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.channel import Ends
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import MAX_SENT, Files
from puppetroid.adapter.chat.model import (
    Kept,
    Message,
    Parsed,
    Rights,
    Send,
    Stored,
    StoredMessage,
)
from puppetroid.adapter.chat.notification import App as NotificationApp
from puppetroid.adapter.chat.outbox import (
    FileSender,
    Sender,
    Turn,
    clock_ms,
    enqueue,
    expire,
)
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.sms import App as SmsApp
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.clients import read_token_hash

CODE = Path(__file__).resolve().parent.parent
TOKEN = "invented-token"
TOKEN_HASH = "sha256:" + hashlib.sha256(TOKEN.encode()).hexdigest()
CLIENT = "first"
NOW_MS = 1_800_000_000_000
ALLOWED = "2002"
DENIED = "2003"
LOST = "invented reply that expired"
PHOTO = "[invented photo]"
PHOTOS = "[3 invented photos]"
VIDEO = "[invented video]"
EMOTICON = "[invented emoticon]"
KINDS = {PHOTO: "photo", PHOTOS: "photos", VIDEO: "video", EMOTICON: "emoticon"}
CUT_AT = 100
JPEG = b"\xff\xd8\xff\xe0 invented picture"
WEBP = b"RIFF\x18\x00\x00\x00WEBPVP8 invented"
INVENTED = NotificationApp(
    "invented",
    "Invented",
    lambda event: Parsed(),
    lambda text: KINDS.get(text, "text"),
    lambda text: len(text) >= CUT_AT,
)
SHARING = INVENTED.sharing(lambda name: name.endswith(".apk"), ())
SMS = SmsApp(None)
MANIFESTS = {
    "puppetroid-invented": CODE / "tests" / "puppetroid-invented" / "plugin.yaml",
    "puppetroid-kakaotalk": CODE.parent / "puppetroid-kakaotalk" / "plugin.yaml",
    "puppetroid-sms": CODE.parent / "puppetroid-sms" / "plugin.yaml",
}
if packaged := os.environ.get("PUPPETROID_PLUGIN"):
    MANIFESTS[packaged] = Path(os.environ["PUPPETROID_PLUGIN_MANIFEST"])


def message_event(seq, **fields):
    return {
        "seq": seq,
        "chat_id": ALLOWED,
        "chat_name": "Invented Chat",
        "chat_kind": "direct",
        "message_id": str(3000 + seq),
        "sender": "Invented Sender",
        "sender_key": None,
        "text": "invented text",
        "message_kind": "text",
        "truncated": False,
        "time_ms": NOW_MS,
        "files": [],
    } | fields


def plugin_dir(channel, where):
    made = where / channel
    made.mkdir(parents=True)
    for source in CODE.glob("*.py"):
        (made / source.name).symlink_to(source)
    (made / "plugin.yaml").symlink_to(MANIFESTS[channel])
    return made


class Served:
    app = INVENTED
    max_sent = MAX_SENT

    def now_ms(self):
        return clock_ms()

    def serve(self, home, cleanup):
        self.home = home
        self.cleanup = cleanup
        self.database = self.home / "db"
        self.files = Files(self.home / "files")
        self.bodies = Files(self.home / "outgoing")
        self.store = Store(self.database, self.app.schema)
        cleanup(self.store.close)
        self.store.declare({CLIENT: Rights(Send.LISTED)})
        self.feed = Feed()
        api = Api(
            self.database,
            self.app,
            {CLIENT: read_token_hash(TOKEN_HASH)},
            self.feed,
            threading.Event().set,
            Board(Status(Down(NOW_MS))),
            self.files,
            self.bodies,
            max_sent=self.max_sent,
        )
        self.server = Server(("127.0.0.1", 0), api)
        cleanup(self.server.server_close)
        cleanup(self.server.shutdown)
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.allow(ALLOWED)
        self.posted = 0

    def replace_store(self):
        self.store.close()
        for file in self.home.glob("db*"):
            file.unlink()
        self.store = Store(self.database, self.app.schema)
        self.cleanup(self.store.close)
        self.store.declare({CLIENT: Rights(Send.LISTED)})
        self.allow(ALLOWED)
        self.posted = 0

    def allow(self, chat_id):
        self.store.allow(chat_id)
        self.store.assign(chat_id, CLIENT)

    def post(self, chat_id=ALLOWED, **fields):
        return self.record(chat_id, **fields).seq

    def record(
        self,
        chat_id=ALLOWED,
        age_ms=0,
        text="invented text",
        is_group=False,
        file=None,
        sender_key="invented-sender",
        sender="Invented Sender",
    ) -> StoredMessage:
        self.posted += 1
        message = Message(
            chat_id=chat_id,
            account_id="1001",
            message_id=str(3000 + self.posted),
            sender=sender,
            sender_key=sender_key,
            text=text,
            time_ms=self.now_ms() - age_ms,
            is_group=is_group,
            chat_name=f"Invented Chat {chat_id}",
        )
        files = {} if file is None else {message.message_id: [file]}
        stored = self.store.record(Parsed((message,)), files)
        assert isinstance(stored, Stored)
        self.feed.publish(stored.new[-1].seq)
        return stored.new[-1]

    def keep(self, data, mime="image/jpeg", text=PHOTO, chat_id=ALLOWED):
        kept = Kept(hashlib.sha256(data).hexdigest(), mime, len(data))
        self.files.write(kept.sha256, (data,))
        return self.record(chat_id, text=text, file=kept).files[0].id

    def leave(self, *results):
        left = []

        class Channel:
            async def send(_, store, chat_id, text, ref):
                left.append(text)
                return results[len(left) - 1]

        with self.store.transaction() as db:
            db.execute(
                "INSERT OR IGNORE INTO notification_targets"
                " SELECT DISTINCT chat_id, 'invented', 'invented-key', 1 FROM outbox"
            )

        self._send(lambda store: Sender(store, Channel()), len(results))
        return left

    def leave_files(self, *results):
        left = []

        class Channel:
            async def send_file(_, store, chat_id, name, body, ref, claim):
                left.append((name, body.read()))
                result = results[len(left) - 1]
                if not isinstance(result, Ends):
                    assert claim()
                return result

        with self.store.transaction() as db:
            db.execute(
                "INSERT OR IGNORE INTO notification_shortcuts"
                " SELECT DISTINCT chat_id, 'invented' FROM outbox"
            )
        self._send(
            lambda store: FileSender(
                store, Channel(), self.bodies, lambda item: None, 0, Turn()
            ),
            len(results),
        )
        return left

    def _send(self, sender_of, count):
        async def send():
            with contextlib.closing(Store(self.database, self.app.schema)) as store:
                sender = sender_of(store)
                for _ in range(count):
                    await sender.send_next(clock_ms)

        with ThreadPoolExecutor(1) as phone:
            phone.submit(asyncio.run, send()).result()

    def queued_files(self):
        found = []
        for chat_id, name, body in self.store.db.execute(
            "SELECT chat_id, file_name, file_body FROM outbox"
            " WHERE file_name IS NOT NULL ORDER BY id"
        ):
            with self.bodies.open(body) as file:
                found.append((chat_id, name, file.read()))
        return found

    def lose(self, chat_id, folder):
        key = f"{clock_ms():013}-{0:032x}"
        item = enqueue(self.store, CLIENT, chat_id, Text(LOST), key, clock_ms(), 60_000)
        expire(self.store, clock_ms() + 3_600_000)
        Replies(folder, Client(self.url, TOKEN)).note(
            Reply(key, chat_id, (item.id,), ("that expired",))
        )
        return time.strftime("%H:%M")

    def outbox(self):
        return [
            tuple(row)
            for row in self.store.db.execute(
                "SELECT chat_id, text FROM outbox WHERE text != ? ORDER BY id", (LOST,)
            )
        ]


class AdapterCase(Served, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.serve(home, self.addCleanup)


class ListingApi(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, messages, files):
        super().__init__(("127.0.0.1", 0), ListingAnswer)
        self.messages = messages
        self.files = files
        self.outbox = []
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def serve(self, cleanup):
        cleanup(self.server_close)
        cleanup(self.shutdown)
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()


class ListingAnswer(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        api = self.server
        assert isinstance(api, ListingApi)
        url = urlsplit(self.path)
        if url.path == "/v1/events":
            after = int(parse_qs(url.query)["after"][0])
            events = [
                f"id: {message['seq']}\ndata: {json.dumps(message)}\n\n"
                for message in api.messages
                if message["seq"] > after
            ]
            return self.reply(200, "".join(events).encode())
        file = api.files.get(url.path.removeprefix("/v1/files/"))
        return self.reply(404, b"{}") if file is None else self.reply(200, file)

    def do_POST(self):
        api = self.server
        assert isinstance(api, ListingApi)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        items = []
        for text in body["texts"]:
            api.outbox.append((body["chat_id"], text))
            items.append(
                {
                    "id": len(api.outbox),
                    "chat_id": body["chat_id"],
                    "client_key": body["client_key"],
                    "state": "queued",
                    "reason": None,
                    "predecessor_id": len(api.outbox) - 1 if items else None,
                }
            )
        self.reply(202, json.dumps({"items": items}).encode())

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Store-Generation", "invented-generation")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LossyProxy:
    def __init__(self, port):
        self.port = port
        self.lose = 0
        self.requests = 0

    async def start(self):
        self.server = await asyncio.start_server(self.relay, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def close(self):
        self.server.close()
        await self.server.wait_closed()

    async def relay(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = [
                line
                for line in head.rstrip(b"\r\n").split(b"\r\n")
                if not line.lower().startswith(b"connection:")
            ]
            length = 0
            for line in lines:
                name, _, value = line.partition(b":")
                if name.lower() == b"content-length":
                    length = int(value)
            body = await reader.readexactly(length)
            is_write = head.startswith(b"POST ")
            self.requests += is_write
            upstream_reader, upstream_writer = await asyncio.open_connection(
                "127.0.0.1", self.port
            )
            upstream_writer.write(
                b"\r\n".join([*lines, b"Connection: close", b"", b""]) + body
            )
            answer = await upstream_reader.read()
            upstream_writer.close()
            if self.lose and is_write:
                self.lose -= 1
            else:
                writer.write(answer)
                await writer.drain()
        finally:
            writer.close()
