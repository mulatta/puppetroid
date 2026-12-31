import asyncio
import json
import re
import tempfile
import threading
import unittest
from dataclasses import fields
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from client import (
    Chat,
    Client,
    File,
    Inbound,
    Item,
    NoFile,
    Passed,
    Position,
    Refused,
    Renewed,
    Unreachable,
)

REPOSITORY = Path(__file__).resolve().parents[3]
CONTRACT = json.loads((REPOSITORY / "contract/public/chat-api.json").read_text())
SHAPES = CONTRACT["shapes"]
TOKEN = "invented-token"
GENERATION = "invented-generation"
BYTES = b"invented file"
WAIT = 5


def route(method, path):
    [found] = [
        r for r in CONTRACT["routes"] if (r["method"], r["path"]) == (method, path)
    ]
    return found


EVENTS = route("GET", "/v1/events")["response"]["examples"]
MESSAGES = [
    EVENTS["message"],
    *route("GET", "/v1/messages")["response"]["example"]["messages"],
]


def conforms(value, kind):
    if isinstance(kind, dict):
        if "one_of" in kind:
            return any(conforms(value, one) for one in kind["one_of"])
        if "array" in kind:
            return isinstance(value, list) and all(
                conforms(entry, kind["array"]) for entry in value
            )
        if "map" in kind:
            return isinstance(value, dict) and all(
                conforms(entry, kind["map"]) for entry in value.values()
            )
        return (
            isinstance(value, dict)
            and value.keys() == kind.keys()
            and all(conforms(value[name], kind[name]) for name in kind)
        )
    if kind in SHAPES:
        return conforms(value, SHAPES[kind])
    return {
        "string": isinstance(value, str),
        "chat_or_alias": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }[kind]


def within(value, field):
    if not conforms(value, field["kind"]):
        return False
    if isinstance(value, str):
        return len(value) >= field.get("minLength", 0)
    return field.get("minimum", value) <= value <= field.get("maximum", value)


def text_within(text, field):
    if field["kind"] == "integer":
        return text.isdigit() and within(int(text), field)
    return within(text, field)


def body_within(body, fields):
    required = {name for name, field in fields.items() if field.get("required")}
    return (
        isinstance(body, dict)
        and required <= body.keys() <= fields.keys()
        and all(within(body[name], fields[name]) for name in body)
    )


class Adapter(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Answer)
        self.problems = []
        self.named = []
        self.events = list(EVENTS.items())
        self.answers = {}


class Answer(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.answer()

    def do_POST(self):
        self.answer()

    def answer(self):
        adapter = self.server
        assert isinstance(adapter, Adapter)
        url = urlsplit(self.path)
        for listed in CONTRACT["routes"]:
            pattern = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", listed["path"])
            matched = re.fullmatch(pattern, url.path)
            if listed["method"] == self.command and matched:
                break
        else:
            adapter.problems.append(f"{self.command} {url.path} is not listed")
            return self.reply(404, {"error": "not_found"})
        problems = self.check(listed, matched.groupdict(), parse_qsl(url.query))
        if problems:
            adapter.problems.extend(problems)
            return self.reply(400, {"error": "invalid_request"})
        response = listed["response"]
        key = (listed["method"], listed["path"])
        if key in adapter.answers:
            return self.reply(*adapter.answers[key])
        if response.get("content_type") == "text/event-stream":
            return self.stream(response, adapter.events)
        if response.get("content_type") == "file":
            return self.reply(response["status"], BYTES)
        return self.reply(response["status"], response["example"])

    def check(self, listed, params, query):
        problems = []
        where = f"{listed['method']} {listed['path']}"
        if listed["token"] and self.headers["Authorization"] != f"Bearer {TOKEN}":
            problems.append(f"{where} lacks the token")
        for name, value in params.items():
            if not text_within(value, listed["params"][name]):
                problems.append(f"{where} has {name} {value!r}")
        for name, value in query:
            field = listed.get("query", {}).get(name)
            if field is None or not text_within(value, field):
                problems.append(f"{where} has the query {name}={value!r}")
        for name in listed.get("headers", {}):
            self.server.named.append(self.headers.get(name))
        for name, field in listed.get("query", {}).items():
            if field.get("required") and name not in dict(query):
                problems.append(f"{where} lacks the query {name}")
        length = int(self.headers["Content-Length"] or 0)
        if listed.get("content_type") == "file":
            if self.rfile.read(length) != BYTES:
                problems.append(f"{where} has other bytes")
        elif "body" in listed:
            body = json.loads(self.rfile.read(length))
            if not body_within(body, listed["body"]):
                problems.append(f"{where} has the body {body!r}")
        elif length:
            problems.append(f"{where} has a body")
        return problems

    def reply(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def stream(self, response, events):
        self.send_response(response["status"])
        self.send_header("Content-Type", response["content_type"])
        for name in response["headers"]:
            self.send_header(name, GENERATION if name == "Store-Generation" else "")
        self.send_header("Connection", "close")
        self.end_headers()
        for name, data in events:
            self.wfile.write(
                f"event: {name}\nid: {data['seq']}\ndata: {json.dumps(data)}\n\n".encode()
            )


class Contract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = Adapter()
        self.addCleanup(self.adapter.server_close)
        self.addCleanup(self.adapter.shutdown)
        threading.Thread(
            target=self.adapter.serve_forever, args=(0.01,), daemon=True
        ).start()
        host, port = self.adapter.server_address[:2]
        self.client = Client(f"http://{host}:{port}", TOKEN, WAIT)

    def tearDown(self):
        self.assertEqual(self.adapter.problems, [])

    def assert_typed(self, value):
        for field in fields(value):
            self.assertIsInstance(getattr(value, field.name), field.type, field.name)

    def error(self, name):
        return CONTRACT["errors"][name], {"error": name}

    async def read(self, position):
        events = []

        async def handle(event):
            events.append(event)

        async with asyncio.timeout(WAIT):
            await self.client.stream(position, handle)
        return events

    async def test_stream_tells_the_store_generation(self):
        with self.assertRaises(Renewed) as renewed:
            await self.read(Position())
        self.assertEqual(renewed.exception.generation, GENERATION)

    async def test_each_message_example_arrives_with_its_fields(self):
        self.adapter.events = [("message", message) for message in MESSAGES]
        arrived = await self.read(Position(0, GENERATION))
        self.assertEqual(len(arrived), len(MESSAGES))
        for inbound, message in zip(arrived, MESSAGES, strict=True):
            with self.subTest(seq=message["seq"]):
                self.assertIsInstance(inbound, Inbound)
                for field in fields(Inbound):
                    if field.name != "files":
                        self.assertEqual(
                            getattr(inbound, field.name), message[field.name]
                        )

    async def test_message_examples_tell_a_ready_and_a_failed_file(self):
        self.adapter.events = [("message", message) for message in MESSAGES]
        arrived = await self.read(Position(0, GENERATION))
        states = set()
        for inbound, message in zip(arrived, MESSAGES, strict=True):
            expected = [
                File(file["id"], file["name"], file["mime"], file["size"])
                if file["state"] == "ready"
                else NoFile(file["name"], file["reason"], file["mime"])
                for file in message["files"]
            ]
            self.assertEqual(inbound.files, tuple(expected))
            states |= {type(file) for file in inbound.files}
        self.assertEqual(states, {File, NoFile})

    async def test_item_event_tells_the_state_of_its_item(self):
        example = EVENTS["item"]
        self.adapter.events = [("item", example)]
        [passed] = await self.read(Position(0, GENERATION))
        item = Item(example["id"], example["chat_id"], "key", "executed", None)
        self.assertEqual(passed, Passed(example["seq"], item))
        self.assert_typed(item)

    async def test_events_of_a_chat_are_read_up_to_one_of_them(self):
        first, last = EVENTS["message"], EVENTS["item"]
        after, chat_id = Position(first["seq"] - 1, GENERATION), first["chat_id"]
        found = await self.client.between(chat_id, after, last["seq"])
        self.assertEqual([event.seq for event in found], [first["seq"]])
        with self.assertRaises(Unreachable):
            await self.client.between(chat_id, after, last["seq"] + 1)
        with self.assertRaises(Renewed):
            await self.client.between(chat_id, Position(), last["seq"])

    async def test_newest_messages_are_read_page_by_page_until_enough_count(self):
        example = route("GET", "/v1/messages")["response"]["example"]
        newest, older = [message["seq"] for message in example["messages"]]
        for count, counts, found in (
            (1, lambda message: True, [newest]),
            (2, lambda message: message.seq != newest, [older]),
        ):
            with self.subTest(count=count):
                messages = await self.client.newest("2002", count, counts)
                self.assertEqual([message.seq for message in messages], found)

    async def test_stored_reply_is_its_queued_items(self):
        example = route("POST", "/v1/replies")["response"]["example"]["items"]
        texts = ["invented answer", "invented end"]
        items = await self.client.reply(example[0]["chat_id"], texts, "key", GENERATION)
        self.assertEqual(
            items,
            tuple(
                Item(item["id"], item["chat_id"], item["client_key"], "queued", None)
                for item in example
            ),
        )
        for item in items:
            self.assert_typed(item)

    async def test_stored_file_is_its_queued_item(self):
        example = route("POST", "/v1/outbox/files")["response"]["example"]
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "a.png"
        path.write_bytes(BYTES)
        item = await asyncio.to_thread(
            self.client.post_file, "2002", path, "a.png", "key", GENERATION
        )
        self.assertEqual(
            item, Item(example["id"], example["chat_id"], "key", "queued", None)
        )
        self.assert_typed(item)
        self.assertEqual(self.adapter.named, [GENERATION])

    async def test_item_that_is_looked_up_tells_its_state_and_reason(self):
        example = route("GET", "/v1/outbox/{id}")["response"]["example"]
        item = await asyncio.to_thread(self.client.look_up, example["id"])
        self.assertEqual(
            item,
            Item(example["id"], example["chat_id"], "key", "failed", "expired"),
        )
        self.assert_typed(item)

    async def test_item_that_is_not_found_is_none(self):
        self.adapter.answers[("GET", "/v1/outbox/{id}")] = self.error("not_found")
        self.assertIsNone(await asyncio.to_thread(self.client.look_up, 5))

    async def test_reply_names_the_store_that_it_is_for(self):
        await self.client.reply("2002", ["invented answer"], "key", GENERATION)
        self.assertEqual(self.adapter.named, [GENERATION])

    async def test_store_is_the_one_that_the_health_names(self):
        example = route("GET", "/v1/health")["response"]["example"]
        self.assertEqual(await self.client.store(), example["store"]["generation"])

    async def test_refused_reply_tells_its_error(self):
        self.adapter.answers[("POST", "/v1/replies")] = self.error("chat_not_allowed")
        with self.assertRaises(Refused) as refused:
            await self.client.reply("2002", ["invented answer"], "key", GENERATION)
        self.assertEqual(
            (refused.exception.status, refused.exception.error),
            (CONTRACT["errors"]["chat_not_allowed"], "chat_not_allowed"),
        )

    async def test_chat_has_its_name_and_kind(self):
        example = route("GET", "/v1/chats/{chat}")["response"]["example"]
        chat = await self.client.chat(example["chat_id"])
        self.assertEqual(
            chat, Chat(example["chat_id"], example["name"], example["chat_kind"])
        )
        self.assert_typed(chat)

    async def test_chat_that_is_not_found_is_none(self):
        self.adapter.answers[("GET", "/v1/chats/{chat}")] = self.error("not_found")
        self.assertIsNone(await self.client.chat("2003"))

    async def test_file_is_its_bytes(self):
        self.assertEqual(await self.client.file(13), BYTES)
