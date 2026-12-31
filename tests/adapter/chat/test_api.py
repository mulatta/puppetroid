import contextlib
import hashlib
import http.client
import io
import json
import socket
import statistics
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from invented import (
    APP,
    CUT_AT,
    PICTURE,
    TEXTS_ONLY,
    Sender,
    ingest,
    parse,
    picture,
    posted,
    rights,
)

from puppetroid.adapter.chat import api as api_module
from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.channel import Executed, Failed
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import (
    FailureReason,
    Kept,
    Missing,
    NotKept,
    Stored,
)
from puppetroid.adapter.chat.notification import SCHEMA, record
from puppetroid.adapter.chat.outbox import enqueue
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.status import Board, Down, Status, Up
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.clients import read_token_hash
from puppetroid.adapter.notifications import Posted

WAIT = 5
LIFETIME_MS = 90_000
NOW_MS = 1_800_000_000_000
PRIVATE = ("invented", "Invented", "1001", "2002", "3001", "key-1")
PHOTO = PICTURE
TOKEN = "invented-token"
TOKEN_HASH = "sha256:" + hashlib.sha256(TOKEN.encode()).hexdigest()
OTHER_TOKEN = "invented-other-token"
OTHER_HASH = "sha256:" + hashlib.sha256(OTHER_TOKEN.encode()).hexdigest()
CLIENT = "first"
OTHER = "second"


class Owner:
    def __init__(self):
        self.texts = []

    async def send(self, store, chat_id, text, ref):
        self.texts.append(text)
        return Executed()


class ApiCase(unittest.TestCase):
    keepalive_s = 60.0

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = root / "db"
        self.files = Files(root / "files")
        self.bodies = Files(root / "outgoing")
        self.store = Store(self.database, SCHEMA)
        self.addCleanup(self.store.close)
        self.store.declare(rights(CLIENT, OTHER))
        for chat_id in ("2002", "2003", "2004", "2005"):
            self.store.assign(chat_id, CLIENT)
        self.feed = Feed()
        self.wake = threading.Event()
        self.now_ms = NOW_MS
        self.board = Board(Status(Down(NOW_MS - 90_000)))
        api = Api(
            self.database,
            APP,
            {
                CLIENT: read_token_hash(TOKEN_HASH),
                OTHER: read_token_hash(OTHER_HASH),
            },
            self.feed,
            self.wake.set,
            self.board,
            self.files,
            self.bodies,
            self.keepalive_s,
            lifetime_ms=LIFETIME_MS,
            now_ms=lambda: self.now_ms,
        )
        self.server = Server(("127.0.0.1", 0), api)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.seq = 0

    def give(self, chat_id, client):
        for former in (CLIENT, OTHER):
            if former != client:
                self.store.unassign(chat_id, former)
        self.store.assign(chat_id, client)

    def notify(self, chat_id="2002", allow=True, files=(), **fields):
        self.seq += 1
        if allow:
            self.store.allow(chat_id)
        message_id = 3000 + self.seq
        event = posted(self.seq, message_id, chat_id, **fields)
        result = record(
            self.store,
            Posted(event["session"], event["seq"], event),
            parse(event),
            {str(message_id): files},
        )
        assert isinstance(result, Stored)
        if result.new:
            self.feed.publish(result.new[-1].seq)
        return result.new

    def connect(self):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_address[1], timeout=WAIT
        )
        self.addCleanup(connection.close)
        return connection

    def request(self, method, path, body=None, token=TOKEN, raw=None, generation=None):
        connection = self.connect()
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        if generation is not None:
            headers["Store-Generation"] = generation
        payload = raw if body is None else json.dumps(body).encode()
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def keep(self, data, chat_id="2002", allow=True, mime="image/jpeg", **fields):
        kept = Kept(hashlib.sha256(data).hexdigest(), mime, len(data))
        self.files.write(kept.sha256, (data,))
        return self.notify(chat_id, allow, [kept], text=PHOTO, **fields)[0]

    def fetch(self, path, token=TOKEN):
        connection = self.connect()
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()

    def send(
        self,
        chat_id="2002",
        text="invented answer",
        client_key="key-1",
        token=TOKEN,
        generation=None,
    ):
        body = {"chat_id": chat_id, "text": text, "client_key": client_key}
        return self.request(
            "POST", "/v1/outbox", body, token=token, generation=generation
        )

    def stream(self, after, token=TOKEN, last_event_id=None, **filters):
        connection = self.connect()
        headers = {"Authorization": f"Bearer {token}"}
        if last_event_id is not None:
            headers["Last-Event-ID"] = last_event_id
        query = urlencode(({} if after is None else {"after": after}) | filters)
        connection.request("GET", f"/v1/events?{query}", headers=headers)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/event-stream")
        return response

    def send_pieces(
        self, texts, chat_id="2002", client_key="key-1", token=TOKEN, generation=None
    ):
        body = {"chat_id": chat_id, "texts": texts, "client_key": client_key}
        return self.request(
            "POST", "/v1/replies", body, token=token, generation=generation
        )

    def outbox(self):
        return self.store.db.execute("SELECT count(*) FROM outbox").fetchone()[0]


def read_block(response):
    lines = []
    while (line := response.readline().decode().rstrip("\n")) != "":
        lines.append(line)
    return lines


def read_kind(response):
    while True:
        fields = dict(
            line.split(": ", 1) for line in read_block(response) if line[0] != ":"
        )
        if fields:
            return fields["event"], int(fields["id"]), json.loads(fields["data"])


def read_event(response):
    kind, seq, data = read_kind(response)
    assert kind == "message", kind
    return seq, data


def read_item(response):
    kind, seq, data = read_kind(response)
    assert kind == "item", kind
    assert seq == data["seq"], (seq, data)
    return data


def read_result(response):
    while (data := read_item(response))["state"] == "sending":
        pass
    return data


class KeptConnection(ApiCase):
    def test_an_answer_does_not_wait_for_the_client_to_acknowledge_the_headers(self):
        connection = self.connect()
        taken = []
        for _ in range(21):
            start = time.perf_counter()
            connection.request(
                "GET", "/v1/messages", headers={"Authorization": f"Bearer {TOKEN}"}
            )
            response = connection.getresponse()
            response.read()
            taken.append(time.perf_counter() - start)
            self.assertEqual(response.status, 200)
        self.assertLess(statistics.median(taken), 0.02)


class Token(ApiCase):
    def test_wrong_token_gets_nothing(self):
        self.notify()
        requests = [
            ("GET", "/v1/events?after=0", None),
            ("GET", "/v1/chats", None),
            ("GET", "/v1/health", None),
            ("GET", "/v1/chats/2002", None),
            ("GET", "/v1/outbox/1", None),
            ("GET", "/v1/messages", None),
            ("GET", "/v1/files/1", None),
            ("GET", "/v1/unknown", None),
            (
                "POST",
                "/v1/outbox",
                {"chat_id": "2002", "text": "invented answer", "client_key": "key-1"},
            ),
        ]
        for token in ("another-token", "", None):
            for method, path, body in requests:
                with self.subTest(token=token, method=method, path=path):
                    status, answer = self.request(method, path, body, token=token)
                    self.assertEqual((status, answer), (401, {"error": "unauthorized"}))
        self.assertEqual(self.outbox(), 0)

    def test_hash_of_the_token_is_not_a_token(self):
        status, _ = self.request("GET", "/v1/chats/2002", token=TOKEN_HASH)
        self.assertEqual(status, 401)

    def test_right_token_is_let_in(self):
        self.notify()
        status, _ = self.request("GET", "/v1/chats/2002")
        self.assertEqual(status, 200)

    def test_token_of_each_client_is_let_in(self):
        for token in (TOKEN, OTHER_TOKEN):
            with self.subTest(token=token):
                status, _ = self.request("GET", "/v1/health", token=token)
                self.assertEqual(status, 200)

    def test_name_of_a_client_is_not_a_token(self):
        status, _ = self.request("GET", "/v1/health", token=CLIENT)
        self.assertEqual(status, 401)

    def test_hash_that_is_not_sha256_is_refused(self):
        for value in ("", "invented", "sha256:", "sha256:abc", "md5:" + "0" * 32):
            with self.subTest(value=value), self.assertRaises(ValueError):
                read_token_hash(value)


class Allowed(ApiCase):
    def test_message_to_a_chat_that_is_not_allowed_is_refused(self):
        self.notify("2003", allow=False)
        for chat_id in ("2003", "2004"):
            with self.subTest(chat_id=chat_id):
                status, answer = self.send(chat_id)
                self.assertEqual((status, answer), (403, {"error": "chat_not_allowed"}))
        self.assertEqual(self.outbox(), 0)

    def test_chat_named_by_a_phone_number_is_found(self):
        for chat_id in ("+821000000001", "+821000000001,+821000000002"):
            self.store.assign(chat_id, CLIENT)
            self.notify(chat_id)
            with self.subTest(chat_id=chat_id):
                status, answer = self.request("GET", f"/v1/chats/{chat_id}")
                self.assertEqual((status, answer["chat_id"]), (200, chat_id))

    def test_chat_that_is_not_allowed_is_not_found(self):
        self.notify("2003", allow=False)
        status, answer = self.request("GET", "/v1/chats/2003")
        self.assertEqual((status, answer), (404, {"error": "not_found"}))

    def test_reply_to_a_chat_that_is_denied_during_the_request_never_leaves(self):
        self.notify()
        may_send = Store.may_send

        def deny():
            store = Store(self.database, SCHEMA)
            store.deny("2002")
            store.close()

        denying = threading.Thread(target=deny)

        def allowed_and_then_denied(store, client, chat_id):
            allowed = may_send(store, client, chat_id)
            denying.start()
            denying.join(0.1)
            return allowed

        with mock.patch.object(Store, "may_send", allowed_and_then_denied):
            self.send()
        denying.join()
        self.store.allow("2002")
        owner = Owner()
        Sender(self.store, owner).send_next(lambda: self.now_ms)
        self.assertEqual(owner.texts, [])

    def test_item_of_a_chat_that_was_denied_fails_for_its_client(self):
        self.notify()
        _, queued = self.send()
        self.store.deny("2002")
        self.assertEqual(
            self.request("GET", f"/v1/outbox/{queued['id']}"),
            (200, queued | {"state": "failed", "reason": "chat_not_allowed"}),
        )

    def test_stream_leaves_out_a_chat_that_is_not_allowed(self):
        self.notify("2003", allow=False, text="invented hidden")
        self.notify("2002", text="invented shown")
        self.notify("2003", allow=False, text="invented hidden")
        self.notify("2002", text="invented last")
        response = self.stream(0)
        texts = [read_event(response)[1]["text"] for _ in range(2)]
        self.assertEqual(texts, ["invented shown", "invented last"])


class Clients(ApiCase):
    def setUp(self):
        super().setUp()
        self.give("2003", OTHER)
        self.store.unassign("2004", CLIENT)

    def texts(self, response, count):
        return [read_event(response)[1]["text"] for _ in range(count)]

    def test_two_clients_stream_at_once_and_each_gets_its_chats(self):
        first, second = self.stream(0), self.stream(0, OTHER_TOKEN)
        self.notify("2002", text="invented first")
        self.notify("2003", text="invented second")
        self.notify("2004", text="invented nobody's")
        self.notify("2003", text="invented second again")
        self.notify("2002", text="invented first again")
        self.assertEqual(
            self.texts(first, 2), ["invented first", "invented first again"]
        )
        self.assertEqual(
            self.texts(second, 2), ["invented second", "invented second again"]
        )

    def test_list_holds_the_chats_of_the_client_that_asks(self):
        for chat_id in ("2002", "2003", "2004"):
            self.notify(chat_id)
        listed = {
            token: [
                chat["chat_id"]
                for chat in self.request("GET", "/v1/chats", token=token)[1]["chats"]
            ]
            for token in (TOKEN, OTHER_TOKEN)
        }
        self.assertEqual(listed, {TOKEN: ["2002"], OTHER_TOKEN: ["2003"]})

    def test_chat_of_another_client_reads_like_one_that_is_not_allowed(self):
        mine = self.keep(picture(), "2002")
        self.store.set_alias("2002", "invented-mine")
        _, queued = self.send()
        other = self.keep(picture(), "2003")
        self.store.set_alias("2003", "invented-other")
        _, waiting = self.send("2003", client_key="key-2", token=OTHER_TOKEN)
        nobody = self.keep(picture(), "2004")
        denied = self.keep(picture(), "2005", allow=False)
        self.store.set_alias("2005", "invented-denied")
        for path, found in (
            ("/v1/chats/{}", ("2002", "2003", "2004", "2005", "2009")),
            (
                "/v1/chats/{}",
                ("invented-mine", "invented-other", "invented-denied", "invented"),
            ),
            (
                "/v1/files/{}",
                (*(kept.files[0].id for kept in (mine, other, nobody, denied)), 99),
            ),
            ("/v1/outbox/{}", (queued["id"], waiting["id"], 99)),
        ):
            mine_status, *others = (
                self.fetch(path.format(name))[::2] for name in found
            )
            with self.subTest(path=path):
                self.assertEqual(mine_status[0], 200)
                self.assertEqual(
                    set(others), {(404, json.dumps({"error": "not_found"}).encode())}
                )

    def test_message_to_a_chat_of_another_client_is_refused_like_any_other(self):
        for chat_id in ("2002", "2003", "2004"):
            self.notify(chat_id)
        self.store.set_alias("2003", "invented-other")
        for chat_id in ("2003", "invented-other", "2004", "2005", "2009"):
            with self.subTest(chat_id=chat_id):
                status, answer = self.send(chat_id)
                self.assertEqual((status, answer), (403, {"error": "chat_not_allowed"}))
        self.assertEqual(self.outbox(), 0)
        self.assertEqual(self.send("2003", token=OTHER_TOKEN)[0], 202)

    def test_moved_chat_is_the_chat_of_its_new_client_from_then_on(self):
        self.notify("2002", text="invented before")
        self.store.set_alias("2002", "invented-alias")
        first, second = self.stream(0), self.stream(0, OTHER_TOKEN)
        self.assertEqual(self.texts(first, 1), ["invented before"])
        self.give("2002", OTHER)
        self.notify("2002", allow=False, text="invented after")
        self.notify("2005", text="invented other chat")
        self.assertEqual(self.texts(second, 1), ["invented after"])
        self.assertEqual(self.texts(first, 1), ["invented other chat"])
        for name in ("2002", "invented-alias"):
            with self.subTest(name=name):
                self.assertEqual(self.request("GET", f"/v1/chats/{name}")[0], 404)
                self.assertEqual(self.send(name)[0], 403)
                self.assertEqual(
                    self.request("GET", f"/v1/chats/{name}", token=OTHER_TOKEN)[0], 200
                )
        late = self.stream(0, OTHER_TOKEN)
        self.assertEqual(self.texts(late, 1), ["invented after"])

    def test_two_clients_stream_one_chat_and_only_one_answers(self):
        self.store.add_reader("2002", OTHER)
        self.notify("2002", text="invented first")
        first, second = self.stream(0), self.stream(0, OTHER_TOKEN)
        self.notify("2002", text="invented second")
        for response in (first, second):
            self.assertEqual(
                self.texts(response, 2), ["invented first", "invented second"]
            )
        self.assertEqual(
            self.send(token=OTHER_TOKEN), (403, {"error": "chat_not_allowed"})
        )
        self.assertEqual(self.outbox(), 0)
        self.assertEqual(self.send()[0], 202)
        listed = [
            self.request("GET", "/v1/chats", token=token)[1]["chats"]
            for token in (TOKEN, OTHER_TOKEN)
        ]
        self.assertEqual(
            [[(chat["chat_id"], chat["can_reply"]) for chat in one] for one in listed],
            [[("2002", True)], [("2002", False)]],
        )

    def test_client_that_answered_before_reads_on_and_its_waiting_reply_fails(self):
        self.notify("2002", text="invented before")
        _, waiting = self.send()
        self.store.assign("2002", OTHER)
        self.notify("2002", text="invented after")
        first = self.stream(0)
        self.assertEqual(self.texts(first, 1), ["invented before"])
        failed = read_item(first)
        self.assertEqual(
            (failed["id"], failed["state"], failed["reason"]),
            (waiting["id"], "failed", "chat_not_allowed"),
        )
        self.assertEqual(self.texts(first, 1), ["invented after"])
        self.assertEqual(self.send(client_key="key-2")[0], 403)
        self.assertEqual(self.texts(self.stream(0, OTHER_TOKEN), 1), ["invented after"])

    def test_client_taken_off_a_chat_gets_nothing_more_of_it(self):
        self.store.add_reader("2002", OTHER)
        kept = self.keep(picture(), "2002")
        stream = self.stream(0, OTHER_TOKEN)
        read_event(stream)
        self.store.unassign("2002", OTHER)
        self.notify("2002", text="invented after")
        self.notify("2003", text="invented other chat")
        self.assertEqual(self.texts(stream, 1), ["invented other chat"])
        found = self.request("GET", "/v1/messages", token=OTHER_TOKEN)[1]["messages"]
        self.assertEqual([one["text"] for one in found], ["invented other chat"])
        path = f"/v1/files/{kept.files[0].id}"
        self.assertEqual(self.fetch(path, OTHER_TOKEN)[0], 404)
        self.assertEqual(self.fetch(path)[0], 200)

    def test_client_that_the_host_lets_only_read_is_refused(self):
        self.notify("2002")
        self.store.declare(rights(OTHER, none=[CLIENT]))
        self.assertEqual(self.send(), (403, {"error": "chat_not_allowed"}))
        chats = self.request("GET", "/v1/chats")[1]["chats"]
        self.assertEqual([chat["can_reply"] for chat in chats], [False])

    def test_client_that_sends_to_any_chat_sends_where_another_answers(self):
        self.store.declare(rights(CLIENT, any=[OTHER]))
        self.store.add_reader("2002", OTHER)
        self.notify("2002")
        self.assertEqual(
            [
                [chat["can_reply"] for chat in listed["chats"]]
                for token in (TOKEN, OTHER_TOKEN)
                for listed in [self.request("GET", "/v1/chats", token=token)[1]]
            ],
            [[True], [True]],
        )
        self.assertEqual(self.send(text="invented aside", token=OTHER_TOKEN)[0], 202)
        self.assertEqual(self.send(text="invented answer")[0], 202)
        pieces = ["invented first", "invented second"]
        self.assertEqual(self.send_pieces(pieces, "2002", "key-2", OTHER_TOKEN)[0], 202)
        owner = Owner()
        sender = Sender(self.store, owner)
        for _ in range(4):
            sender.send_next(lambda: self.now_ms)
        self.assertEqual(owner.texts, ["invented aside", "invented answer", *pieces])

    def test_client_that_sends_to_any_chat_is_refused_where_it_does_not_read(self):
        self.store.declare(rights(CLIENT, any=[OTHER]))
        self.store.add_reader("2004", OTHER)
        self.notify("2002")
        for chat_id in ("2002", "2004", "2009"):
            with self.subTest(chat_id=chat_id):
                self.assertEqual(
                    self.send(chat_id, token=OTHER_TOKEN),
                    (403, {"error": "chat_not_allowed"}),
                )
                self.assertEqual(
                    self.send_pieces(["invented aside"], chat_id, token=OTHER_TOKEN),
                    (403, {"error": "chat_not_allowed"}),
                )
        self.assertEqual(self.outbox(), 0)

    def test_one_client_key_of_two_clients_gives_each_its_own_item(self):
        self.notify("2002")
        self.notify("2003")
        _, mine = self.send("2002", "invented first")
        _, other = self.send("2003", "invented second", token=OTHER_TOKEN)
        self.assertNotEqual(mine["id"], other["id"])
        self.assertEqual((mine["chat_id"], other["chat_id"]), ("2002", "2003"))
        self.assertEqual(self.send("2002", "invented first")[1], mine)
        self.assertEqual(self.outbox(), 2)

    def test_reply_that_waits_when_its_chat_moves_fails_for_its_client(self):
        self.notify("2002")
        _, waiting = self.send()
        self.give("2002", OTHER)
        owner = Owner()
        self.assertIsNone(Sender(self.store, owner).send_next(lambda: self.now_ms))
        self.assertEqual(owner.texts, [])
        self.assertEqual(
            self.request("GET", f"/v1/outbox/{waiting['id']}"),
            (200, waiting | {"state": "failed", "reason": "chat_not_allowed"}),
        )
        self.assertEqual(
            self.request("GET", f"/v1/outbox/{waiting['id']}", token=OTHER_TOKEN),
            (404, {"error": "not_found"}),
        )
        _, new = self.send(text="invented new", token=OTHER_TOKEN)
        Sender(self.store, owner).send_next(lambda: self.now_ms)
        self.assertEqual(owner.texts, ["invented new"])
        _, sent = self.request("GET", f"/v1/outbox/{new['id']}", token=OTHER_TOKEN)
        self.assertEqual(sent["state"], "executed")

    def test_file_from_before_a_chat_moved_is_not_found_by_either_client(self):
        data = picture()
        before = self.keep(data, "2002")
        self.give("2002", OTHER)
        after = self.keep(data, "2002", allow=False)
        self.assertEqual(self.fetch(f"/v1/files/{before.files[0].id}")[0], 404)
        self.assertEqual(
            self.fetch(f"/v1/files/{before.files[0].id}", OTHER_TOKEN)[0], 404
        )
        self.assertEqual(self.fetch(f"/v1/files/{after.files[0].id}")[0], 404)
        self.assertEqual(
            self.fetch(f"/v1/files/{after.files[0].id}", OTHER_TOKEN)[2], data
        )


class Messages(ApiCase):
    def test_message_is_queued_and_sent(self):
        self.notify()
        status, queued = self.send()
        self.assertEqual((status, queued["state"]), (202, "queued"))
        self.assertTrue(self.wake.is_set())
        owner = Owner()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.texts, ["invented answer"])
        status, sent = self.request("GET", f"/v1/outbox/{queued['id']}")
        self.assertEqual(
            (status, sent),
            (
                200,
                {
                    "id": queued["id"],
                    "chat_id": "2002",
                    "client_key": "key-1",
                    "state": "executed",
                    "reason": None,
                    "predecessor_id": None,
                },
            ),
        )

    def test_repeated_client_key_gives_the_same_item(self):
        self.notify()
        _, first = self.send(text="invented answer")
        _, again = self.send(text="invented answer")
        self.assertEqual(again, first)
        self.assertEqual(self.outbox(), 1)
        owner = Owner()
        sender = Sender(self.store, owner)
        sender.send_next(lambda: 0)
        sender.send_next(lambda: 0)
        self.assertEqual(owner.texts, ["invented answer"])
        _, after = self.send(text="invented answer")
        self.assertEqual((after["id"], after["state"]), (first["id"], "executed"))

    def test_repeated_client_key_gives_the_item_after_the_right_to_send_went(self):
        self.notify()
        _, first = self.send()
        Sender(self.store, Owner()).send_next(lambda: 0)
        self.store.assign("2002", OTHER)
        status, again = self.send()
        self.assertEqual((status, again["id"]), (202, first["id"]))
        self.assertEqual(again["state"], "executed")
        self.assertEqual(self.send(client_key="key-2")[0], 403)
        self.assertEqual(self.outbox(), 1)

    def test_space_after_the_store_of_a_request_changes_nothing(self):
        self.notify()
        seen = self.store.generation()
        self.assertEqual(self.send(generation=f"{seen} ")[0], 202)

    def test_message_for_the_store_that_the_client_saw_is_queued_once(self):
        self.notify()
        seen = self.request("GET", "/v1/health")[1]["store"]["generation"]
        status, queued = self.send(generation=seen)
        self.assertEqual(status, 202)
        self.assertEqual(self.send(generation=seen), (202, queued))
        self.assertEqual(self.send(), (202, queued))
        self.assertEqual(self.outbox(), 1)

    def test_message_for_a_store_that_was_replaced_is_refused_and_not_kept(self):
        self.notify()
        seen = self.store.generation()
        self.assertEqual(self.send(generation=seen)[0], 202)
        self.store.reset()
        for generation in (seen, "invented", ""):
            with self.subTest(generation=generation):
                self.assertEqual(
                    self.send(generation=generation), (412, {"error": "store_replaced"})
                )
        self.store.assign("2002", CLIENT)
        self.notify()
        self.assertEqual(self.send(generation=seen), (412, {"error": "store_replaced"}))
        self.assertEqual(self.outbox(), 0)
        self.assertEqual(self.send(generation=self.store.generation())[0], 202)

    def test_client_key_with_other_content_is_a_conflict(self):
        self.notify("2002")
        self.notify("2003")
        _, first = self.send("2002", "invented answer")
        for chat_id, text in (("2002", "another text"), ("2003", "invented answer")):
            with self.subTest(chat_id=chat_id, text=text):
                self.assertEqual(
                    self.send(chat_id, text),
                    (409, {"error": "idempotency_conflict"}),
                )
        self.assertEqual(self.outbox(), 1)
        self.assertEqual(self.send("2002", "invented answer"), (202, first))

    def test_send_limit_leaves_the_eleventh_message_queued(self):
        self.notify()
        items = [self.send(client_key=f"key-{n}")[1] for n in range(11)]
        owner = Owner()
        sender = Sender(self.store, owner, 10)
        while sender.send_next(lambda: 0) is not None:
            pass
        states = [
            self.request("GET", f"/v1/outbox/{queued['id']}")[1]["state"]
            for queued in items
        ]
        self.assertEqual(states, ["executed"] * 10 + ["queued"])
        self.assertEqual(len(owner.texts), 10)

    def test_message_for_a_chat_without_a_notification_says_why_it_waits(self):
        self.store.allow("2004")
        _, queued = self.send("2004")
        self.assertEqual(
            (queued["state"], queued["reason"]), ("queued", "no_reply_target")
        )

    def test_message_that_waited_for_its_lifetime_reads_as_expired(self):
        self.store.allow("2004")
        _, queued = self.send("2004")
        self.now_ms += LIFETIME_MS - 1
        _, waiting = self.request("GET", f"/v1/outbox/{queued['id']}")
        self.assertEqual(
            (waiting["state"], waiting["reason"]), ("queued", "no_reply_target")
        )
        self.now_ms += 1
        _, expired = self.request("GET", f"/v1/outbox/{queued['id']}")
        self.assertEqual((expired["state"], expired["reason"]), ("failed", "expired"))
        _, again = self.send("2004")
        self.assertEqual(again, expired)
        self.assertEqual(self.outbox(), 1)

    def test_unknown_item_is_not_found(self):
        status, answer = self.request("GET", "/v1/outbox/404")
        self.assertEqual((status, answer), (404, {"error": "not_found"}))

    def test_request_that_is_no_message_is_refused(self):
        self.notify()
        whole = {"chat_id": "2002", "text": "invented answer", "client_key": "key-1"}
        bodies: list[object] = [
            {key: value for key, value in whole.items() if key != missing}
            for missing in whole
        ]
        bodies += [whole | {"text": ""}, whole | {"chat_id": 2002}, ["invented"]]
        for body in bodies:
            with self.subTest(body=body):
                status, answer = self.request("POST", "/v1/outbox", body)
                self.assertEqual((status, answer), (400, {"error": "invalid_request"}))
        status, _ = self.request("POST", "/v1/outbox", raw=b"{invented")
        self.assertEqual(status, 400)
        self.assertEqual(self.outbox(), 0)

    def test_body_that_is_too_long_is_refused(self):
        self.notify()
        status, answer = self.send(text="x" * 70_000)
        self.assertEqual((status, answer), (413, {"error": "too_large"}))
        self.assertEqual(self.outbox(), 0)


class SentFiles(ApiCase):
    data = b"invented" * 20_000

    def setUp(self):
        super().setUp()
        self.notify()
        self.reads = []

    def path(self, **given):
        whole = {"chat_id": "2002", "client_key": "key-1", "name": "a.png"}
        return f"/v1/outbox/files?{urlencode(whole | given)}"

    def send(self, data=None, token=TOKEN, generation=None, **given):
        return self.request(
            *("POST", self.path(**given), None, token),
            self.data if data is None else data,
            generation,
        )

    def rows(self):
        return self.store.db.execute(
            "SELECT file_name, file_sha256, file_body FROM outbox"
        ).fetchall()

    def kept(self):
        held = {}
        for name in self.bodies.names():
            with self.bodies.open(name) as file:
                held[name] = file.read()
        return held

    def test_file_is_on_the_disk_when_it_is_answered(self):
        status, answer = self.send(name="사진 1.png")
        self.assertEqual(
            (status, answer),
            (
                202,
                {
                    "id": answer["id"],
                    "chat_id": "2002",
                    "client_key": "key-1",
                    "state": "queued",
                    "reason": None,
                    "predecessor_id": None,
                },
            ),
        )
        ((name, sha256, body),) = self.rows()
        self.assertEqual(name, "사진 1.png")
        self.assertEqual(sha256, hashlib.sha256(self.data).hexdigest())
        self.assertEqual(self.kept(), {body: self.data})
        self.assertNotIn(sha256, body)
        self.assertEqual(
            self.request("GET", f"/v1/outbox/{answer['id']}"), (200, answer)
        )

    def test_same_request_returns_the_existing_item_and_keeps_one_body(self):
        first = self.send()
        self.store.set_alias("2002", "invented-alias")
        for chat_id in ("2002", "invented-alias"):
            self.assertEqual(self.send(chat_id=chat_id), first)
        ((_, _, body),) = self.rows()
        self.assertEqual(self.kept(), {body: self.data})

    def test_same_key_for_anything_else_is_a_conflict_and_keeps_no_body(self):
        self.send()
        conflict = (409, {"error": "idempotency_conflict"})
        self.assertEqual(self.send(b"other"), conflict)
        self.assertEqual(self.send(name="b.png"), conflict)
        self.notify("2003")
        self.assertEqual(self.send(chat_id="2003"), conflict)
        text = {"chat_id": "2002", "text": "a.png", "client_key": "key-1"}
        self.assertEqual(self.request("POST", "/v1/outbox", text), conflict)
        self.request("POST", "/v1/outbox", text | {"client_key": "key-2"})
        self.assertEqual(self.send(client_key="key-2"), conflict)
        self.assertEqual(len(self.kept()), 1)

    def test_file_for_a_chat_that_the_client_may_not_send_to_keeps_no_body(self):
        self.store.add_reader("2002", CLIENT)
        self.assertEqual(self.send(), (403, {"error": "chat_not_allowed"}))
        self.assertEqual(
            self.send(generation="invented"), (412, {"error": "store_replaced"})
        )
        self.assertEqual((self.rows(), self.kept()), ([], {}))

    def test_error_after_the_file_was_queued_keeps_its_body(self):
        with (
            mock.patch.object(Api, "announce", side_effect=RuntimeError),
            mock.patch.object(Server, "handle_error"),
            self.assertRaises(http.client.RemoteDisconnected),
        ):
            self.send()
        ((_, _, body),) = self.rows()
        self.assertEqual(self.kept(), {body: self.data})

    def test_file_that_is_refused_is_not_written(self):
        invalid = (400, {"error": "invalid_request"})
        for name in ("", "a/b.png", "a\nb.png", "a\x7f.png", "a" * 256):
            with self.subTest(name=name):
                self.assertEqual(self.send(name=name), invalid)
        self.assertEqual(self.send(b""), invalid)
        self.assertEqual(self.send(chat_id=""), invalid)
        self.assertEqual(self.send(client_key=""), invalid)
        self.assertEqual(self.send(name="a.exe"), (415, {"error": "unsupported_type"}))
        self.assertEqual(
            self.send(token="invented-wrong-token"), (401, {"error": "unauthorized"})
        )
        self.assertFalse(self.bodies.directory.exists())

    def test_app_that_takes_no_files_refuses_each(self):
        self.server.api = replace(self.server.api, app=TEXTS_ONLY)
        self.assertEqual(self.send(), (415, {"error": "no_files"}))
        self.assertFalse(self.bodies.directory.exists())

    def test_file_of_the_largest_size_is_taken_and_a_larger_one_is_not(self):
        self.server.api = replace(self.server.api, max_sent=len(self.data))
        self.assertEqual(self.send()[0], 202)
        self.assertEqual(
            self.send(self.data + b"x", client_key="key-2"),
            (413, {"error": "too_large"}),
        )

    def test_connection_serves_the_next_request_after_a_file(self):
        connection = self.connect()
        headers = {"Authorization": f"Bearer {TOKEN}"}
        for name, status in (("a.png", 202), ("a.exe", 415), ("a.png", 202)):
            connection.request("POST", self.path(name=name), self.data, headers)
            response = connection.getresponse()
            self.assertEqual((response.status, response.will_close), (status, False))
            response.read()

    def test_body_whose_end_is_unclear_is_not_read_as_a_request(self):
        text = json.dumps({"chat_id": "2002", "text": "invented", "client_key": "key"})
        inner = (
            f"POST /v1/outbox HTTP/1.1\r\nHost: invented\r\n"
            f"Authorization: Bearer {TOKEN}\r\n"
            f"Content-Length: {len(text)}\r\n\r\n{text}"
        )
        self.notify()
        for path in (self.path(), "/v1/outbox"):
            for unclear in (
                "Transfer-Encoding: chunked",
                "Transfer-Encoding: chunked\r\nContent-Length: 0",
                f"Content-Length: 0\r\nContent-Length: {len(inner)}",
                f"Content-Length : {len(inner)}",
            ):
                with (
                    self.subTest(path=path, unclear=unclear),
                    socket.create_connection(
                        self.server.server_address, timeout=WAIT
                    ) as client,
                ):
                    client.sendall(
                        f"POST {path} HTTP/1.1\r\nHost: invented\r\n"
                        f"Authorization: Bearer {TOKEN}\r\n"
                        f"{unclear}\r\n\r\n{inner}".encode()
                    )
                    said = b"".join(iter(lambda: client.recv(65536), b""))
                    self.assertEqual(said.count(b"HTTP/1.1 "), 1)
                    self.assertTrue(said.startswith(b"HTTP/1.1 400 "))
        self.assertEqual(self.rows(), [])

    def test_body_that_breaks_off_leaves_nothing(self):
        with socket.create_connection(self.server.server_address) as client:
            client.sendall(
                f"POST {self.path()} HTTP/1.1\r\nHost: invented\r\n"
                f"Authorization: Bearer {TOKEN}\r\n"
                f"Content-Length: {len(self.data)}\r\n\r\n".encode()
                + self.data[:-1]
            )
            self.eventually(lambda: self.bodies.names())
            (name,) = self.bodies.names()
            self.assertTrue(name.endswith(".partial"))
        self.eventually(lambda: not self.bodies.names())
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.send()[0], 202)

    def eventually(self, check):
        ends = time.monotonic() + WAIT
        while not check():
            self.assertLess(time.monotonic(), ends)
            time.sleep(0.002)


FIRST, SECOND, THIRD = "invented first", "invented second", "invented third"


class Pieces(ApiCase):
    def shown(self, items):
        found = [self.request("GET", f"/v1/outbox/{item['id']}")[1] for item in items]
        return [(item["state"], item["reason"]) for item in found]

    def test_pieces_for_a_store_that_was_replaced_are_refused_and_not_kept(self):
        self.notify()
        seen = self.store.generation()
        status, queued = self.send_pieces([FIRST, SECOND], generation=seen)
        self.assertEqual(status, 202)
        self.assertEqual(
            self.send_pieces([FIRST, SECOND], generation=seen), (202, queued)
        )
        self.store.reset()
        self.store.assign("2002", CLIENT)
        self.notify()
        self.assertEqual(
            self.send_pieces([FIRST, SECOND], generation=seen),
            (412, {"error": "store_replaced"}),
        )
        self.assertEqual(self.outbox(), 0)
        now = self.store.generation()
        self.assertEqual(self.send_pieces([FIRST, SECOND], generation=now)[0], 202)
        self.assertEqual(self.outbox(), 2)

    def test_repeated_pieces_give_their_items_after_the_right_to_send_went(self):
        self.notify()
        _, first = self.send_pieces([FIRST, SECOND])
        self.store.assign("2002", OTHER)
        status, again = self.send_pieces([FIRST, SECOND])
        self.assertEqual(status, 202)
        self.assertEqual(
            [(item["id"], item["state"], item["reason"]) for item in again["items"]],
            [
                (first["items"][0]["id"], "failed", "chat_not_allowed"),
                (first["items"][1]["id"], "failed", "predecessor_not_executed"),
            ],
        )
        self.assertEqual(self.send_pieces([FIRST, SECOND], client_key="key-2")[0], 403)
        self.assertEqual(self.send_pieces([FIRST])[0], 403)
        self.assertEqual(self.outbox(), 2)

    def test_pieces_are_queued_as_items_that_each_name_the_one_before(self):
        self.notify()
        status, queued = self.send_pieces([FIRST, SECOND, THIRD])
        self.assertEqual(status, 202)
        first, second, third = (item["id"] for item in queued["items"])
        self.assertEqual(
            queued,
            {
                "items": [
                    {
                        "id": item_id,
                        "chat_id": "2002",
                        "client_key": "key-1",
                        "state": "queued",
                        "reason": None,
                        "predecessor_id": predecessor_id,
                    }
                    for item_id, predecessor_id in (
                        (first, None),
                        (second, first),
                        (third, second),
                    )
                ]
            },
        )
        self.assertTrue(self.wake.is_set())
        owner = Owner()
        sender = Sender(self.store, owner)
        while sender.send_next(lambda: self.now_ms) is not None:
            pass
        self.assertEqual(owner.texts, [FIRST, SECOND, THIRD])
        self.assertEqual(
            self.request("GET", f"/v1/outbox/{third}"),
            (200, queued["items"][2] | {"state": "executed"}),
        )

    def test_same_key_with_the_same_texts_gives_the_same_items(self):
        self.notify()
        _, first = self.send_pieces([FIRST, SECOND])
        self.assertEqual(self.send_pieces([FIRST, SECOND]), (202, first))
        self.assertEqual(self.outbox(), 2)
        Sender(self.store, Owner()).send_next(lambda: self.now_ms)
        _, after = self.send_pieces([FIRST, SECOND])
        self.assertEqual(
            [(item["id"], item["state"]) for item in after["items"]],
            [
                (first["items"][0]["id"], "executed"),
                (first["items"][1]["id"], "queued"),
            ],
        )

    def test_same_key_with_other_texts_is_a_conflict(self):
        self.notify("2002")
        self.notify("2003")
        self.send_pieces([FIRST, SECOND])
        others = (
            ("2002", [FIRST]),
            ("2002", [FIRST, SECOND, THIRD]),
            ("2002", [SECOND, FIRST]),
            ("2003", [FIRST, SECOND]),
        )
        for chat_id, texts in others:
            with self.subTest(chat_id=chat_id, texts=texts):
                self.assertEqual(
                    self.send_pieces(texts, chat_id),
                    (409, {"error": "idempotency_conflict"}),
                )
        self.assertEqual(
            self.send(text=FIRST), (409, {"error": "idempotency_conflict"})
        )
        self.assertEqual(self.outbox(), 2)

    def test_pieces_behind_one_that_lost_its_chat_fail_for_that_piece(self):
        self.notify()
        _, queued = self.send_pieces([FIRST, SECOND])
        self.store.assign("2002", OTHER)
        self.assertEqual(
            self.shown(queued["items"]),
            [("failed", "chat_not_allowed"), ("failed", "predecessor_not_executed")],
        )

    def test_one_text_and_a_list_of_one_text_share_their_key(self):
        self.notify()
        _, one = self.send(text=FIRST)
        self.assertEqual(self.send_pieces([FIRST]), (202, {"items": [one]}))
        _, listed = self.send_pieces([SECOND], client_key="key-2")
        self.assertEqual(
            self.send(text=SECOND, client_key="key-2"), (202, listed["items"][0])
        )
        self.assertEqual(self.outbox(), 2)

    def test_list_with_a_text_that_is_not_valid_stores_nothing(self):
        self.notify()
        whole = {"chat_id": "2002", "texts": [FIRST, SECOND], "client_key": "key-1"}
        bodies: list[object] = [
            {key: value for key, value in whole.items() if key != missing}
            for missing in whole
        ]
        bodies += [
            whole | {"texts": texts}
            for texts in ([], [FIRST, ""], [FIRST, 7], [FIRST, None], FIRST, [[FIRST]])
        ]
        bodies += [whole | {"text": FIRST, "texts": None}, ["invented"]]
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(
                    self.request("POST", "/v1/replies", body),
                    (400, {"error": "invalid_request"}),
                )
        self.assertEqual(self.outbox(), 0)
        self.assertEqual(self.send_pieces([FIRST, SECOND])[0], 202)

    def test_request_that_is_too_long_as_a_whole_stores_nothing(self):
        self.notify()
        piece = "x" * 30_000
        self.assertEqual(self.send_pieces([piece, piece])[0], 202)
        self.assertEqual(
            self.send_pieces([piece, piece, piece], client_key="key-2"),
            (413, {"error": "too_large"}),
        )
        self.assertEqual(self.outbox(), 2)

    def test_pieces_for_a_chat_that_the_client_does_not_answer_in_are_refused(self):
        self.notify("2003")
        self.give("2003", OTHER)
        self.store.add_reader("2003", CLIENT)
        self.assertEqual(
            self.send_pieces([FIRST, SECOND], "2003"),
            (403, {"error": "chat_not_allowed"}),
        )
        self.assertEqual(self.outbox(), 0)

    def test_pieces_after_one_that_fails_say_which_item_they_waited_for(self):
        self.notify()
        _, queued = self.send_pieces([FIRST, SECOND, THIRD])
        owner = FailingAt(2)
        sender = Sender(self.store, owner)
        while sender.send_next(lambda: self.now_ms) is not None:
            pass
        self.assertEqual(owner.texts, [FIRST, SECOND])
        self.assertEqual(
            self.shown(queued["items"]),
            [
                ("executed", None),
                ("failed", "rejected"),
                ("failed", "predecessor_not_executed"),
            ],
        )

    def test_stream_tells_each_piece_and_the_ones_that_fail_after_a_failure(self):
        self.notify()
        response = self.stream(0)
        read_event(response)
        _, queued = self.send_pieces([FIRST, SECOND])
        first, second = queued["items"]
        told = [read_item(response) for _ in queued["items"]]
        self.assertEqual(
            [{name: item[name] for name in first} for item in told], [first, second]
        )
        Sender(self.store, FailingAt(1)).send_next(lambda: self.now_ms)
        self.feed.publish(self.feed.latest() + 2)
        failed = [read_result(response), read_result(response)]
        self.assertEqual(
            [(item["id"], item["state"], item["reason"]) for item in failed],
            [
                (first["id"], "failed", "rejected"),
                (second["id"], "failed", "predecessor_not_executed"),
            ],
        )

    def test_later_piece_counts_its_lifetime_from_the_send_before_it(self):
        self.notify()
        _, queued = self.send_pieces([FIRST, SECOND])
        self.now_ms += LIFETIME_MS - 1
        Sender(self.store, Owner(), lifetime_ms=LIFETIME_MS).send_next(
            lambda: self.now_ms
        )
        self.now_ms += LIFETIME_MS - 1
        self.assertEqual(
            self.shown(queued["items"]), [("executed", None), ("queued", None)]
        )
        self.now_ms += 1
        self.assertEqual(
            self.shown(queued["items"]), [("executed", None), ("failed", "expired")]
        )


class FailingAt:
    def __init__(self, place):
        self.place = place
        self.texts = []

    async def send(self, store, chat_id, text, ref):
        self.texts.append(text)
        return Failed("rejected") if len(self.texts) == self.place else Executed()


class Chats(ApiCase):
    def test_chat_has_a_name_and_a_kind(self):
        self.notify("2002")
        self.seq += 1
        ingest(self.store, posted(self.seq, 3900, "2003", is_group=True))
        self.store.allow("2003")
        self.assertEqual(
            [self.request("GET", f"/v1/chats/{chat}") for chat in ("2002", "2003")],
            [
                (
                    200,
                    {
                        "chat_id": "2002",
                        "alias": None,
                        "name": "Invented Chat 2002",
                        "chat_kind": "direct",
                    },
                ),
                (
                    200,
                    {
                        "chat_id": "2003",
                        "alias": None,
                        "name": "Invented Chat 2003",
                        "chat_kind": "group",
                    },
                ),
            ],
        )

    def test_unknown_chat_is_not_found(self):
        self.store.allow("2004")
        status, _ = self.request("GET", "/v1/chats/2004")
        self.assertEqual(status, 404)

    def test_list_holds_each_allowed_chat_that_posted(self):
        self.notify("2002")
        self.seq += 1
        group = posted(self.seq, 3900, "2003", is_group=True) | {"actions": []}
        ingest(self.store, group)
        self.store.allow("2003")
        self.notify("2004", allow=False)
        self.store.allow("2005")
        self.assertEqual(
            self.request("GET", "/v1/chats"),
            (
                200,
                {
                    "chats": [
                        {
                            "chat_id": "2002",
                            "alias": None,
                            "name": "Invented Chat 2002",
                            "chat_kind": "direct",
                            "can_reply": True,
                            "last_message_ms": 1,
                        },
                        {
                            "chat_id": "2003",
                            "alias": None,
                            "name": "Invented Chat 2003",
                            "chat_kind": "group",
                            "can_reply": False,
                            "last_message_ms": None,
                        },
                    ]
                },
            ),
        )

    def test_list_tells_the_time_of_the_message_stored_last(self):
        self.notify("2002")
        self.notify("2003")
        self.notify("2002")
        _, listed = self.request("GET", "/v1/chats")
        self.assertEqual(
            [(chat["chat_id"], chat["last_message_ms"]) for chat in listed["chats"]],
            [("2002", 3), ("2003", 2)],
        )

    def test_list_is_in_the_order_of_the_chat_id_as_a_number(self):
        self.store.assign("300", CLIENT)
        self.notify("2002")
        self.notify("300")
        _, listed = self.request("GET", "/v1/chats")
        self.assertEqual([chat["chat_id"] for chat in listed["chats"]], ["300", "2002"])

    def test_list_is_empty_while_no_chat_is_allowed(self):
        self.notify("2002", allow=False)
        self.assertEqual(self.request("GET", "/v1/chats"), (200, {"chats": []}))


class Aliases(ApiCase):
    def setUp(self):
        super().setUp()
        self.notify("2002")
        self.notify("2003")
        self.store.set_alias("2003", "invented-alias")

    def test_chat_is_found_by_its_alias_and_keeps_its_id(self):
        by_alias = self.request("GET", "/v1/chats/invented-alias")
        self.assertEqual(
            by_alias,
            (
                200,
                {
                    "chat_id": "2003",
                    "alias": "invented-alias",
                    "name": "Invented Chat 2003",
                    "chat_kind": "direct",
                },
            ),
        )
        self.assertEqual(self.request("GET", "/v1/chats/2003"), by_alias)

    def test_list_carries_the_alias_of_each_chat(self):
        _, listed = self.request("GET", "/v1/chats")
        self.assertEqual(
            [(chat["chat_id"], chat["alias"]) for chat in listed["chats"]],
            [("2002", None), ("2003", "invented-alias")],
        )

    def test_alias_that_no_chat_has_is_not_found(self):
        for alias in ("another-alias", "Invented-Alias", "a" * 33):
            with self.subTest(alias=alias):
                self.assertEqual(self.request("GET", f"/v1/chats/{alias}")[0], 404)

    def test_alias_of_a_chat_that_is_not_allowed_is_not_found_and_takes_nothing(self):
        self.store.deny("2003")
        self.assertEqual(self.request("GET", "/v1/chats/invented-alias")[0], 404)
        self.assertEqual(
            self.send("invented-alias"), (403, {"error": "chat_not_allowed"})
        )
        self.assertEqual(self.outbox(), 0)

    def test_message_to_an_alias_is_queued_for_its_chat(self):
        status, queued = self.send("invented-alias")
        self.assertEqual(
            (status, queued["chat_id"], queued["state"]), (202, "2003", "queued")
        )
        self.assertEqual(
            self.store.db.execute("SELECT chat_id FROM outbox").fetchone()[0], "2003"
        )
        owner = Owner()
        Sender(self.store, owner).send_next(lambda: 0)
        self.assertEqual(owner.texts, ["invented answer"])

    def test_message_to_an_alias_that_no_chat_has_is_refused(self):
        self.assertEqual(
            self.send("another-alias"), (403, {"error": "chat_not_allowed"})
        )
        self.assertEqual(self.outbox(), 0)

    def test_client_key_sent_to_the_alias_and_to_the_id_gives_one_item(self):
        _, first = self.send("invented-alias")
        _, again = self.send("2003")
        self.assertEqual(again, first)
        self.assertEqual(self.outbox(), 1)

    def test_event_carries_the_alias_that_its_chat_has_when_it_is_read(self):
        self.notify("2003")

        def read():
            response = self.stream(0)
            return [read_event(response)[1] for _ in range(3)]

        self.assertEqual(
            [(data["chat_id"], data["chat_alias"]) for data in read()],
            [("2002", None), ("2003", "invented-alias"), ("2003", "invented-alias")],
        )
        self.store.set_alias("2003", None)
        self.assertEqual([data["chat_alias"] for data in read()], [None] * 3)


class Healthz(ApiCase):
    def up(self, device_ready=True):
        self.board.post(Status(Up(NOW_MS - 60_000, device_ready)))

    def test_adapter_with_its_owner_answers_without_a_token(self):
        self.up()
        for token in (None, "another-token", TOKEN):
            with self.subTest(token=token):
                self.assertEqual(
                    self.request("GET", "/healthz", token=token), (200, {})
                )

    def test_adapter_without_its_owner_is_unavailable_and_says_no_more(self):
        self.assertEqual(
            self.request("GET", "/healthz", token=None),
            (503, {"error": "unavailable"}),
        )

    def test_stopped_account_is_unavailable(self):
        self.up()
        self.notify()
        ingest(self.store, posted(2, 3002, account_id="1009"))
        self.assertEqual(
            self.request("GET", "/healthz", token=None),
            (503, {"error": "unavailable"}),
        )

    def test_phone_that_is_not_ready_leaves_the_adapter_available(self):
        self.up(device_ready=False)
        self.assertEqual(self.request("GET", "/healthz", token=None)[0], 200)

    def test_only_the_one_path_is_open(self):
        self.up()
        for path in ("/healthz/", "/healthz/detail", "/health", "/v1/healthz"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path, token=None)[0], 401)


class Health(ApiCase):
    def health(self):
        status, health = self.request("GET", "/v1/health")
        self.assertEqual(status, 200)
        return health

    def test_health_of_a_new_adapter_without_its_owner(self):
        self.assertEqual(
            self.health(),
            {
                "owner": {
                    "connected": False,
                    "since_ms": NOW_MS - 90_000,
                    "device_ready": False,
                    "last_event_ms": None,
                },
                "halted": False,
                "store": {
                    "generation": self.store.generation(),
                    "latest_seq": 0,
                    "last_message_ms": None,
                },
                "outbox": {
                    "queued": 0,
                    "sending": 0,
                    "executed": 0,
                    "failed": 0,
                    "unknown": 0,
                    "oldest_queued_age_ms": None,
                },
                "reported": {"parse_failures": {}, "skipped": {}, "dropped": 0},
                "files": {"kept": 0, "bytes": 0, "failed": {}},
            },
        )

    def test_health_counts_the_files_kept_and_the_reasons_of_the_others(self):
        self.store.db.execute(
            "UPDATE store SET generation = ?", ("".join(PRIVATE[2:5]) + "0" * 20,)
        )
        same = picture(40)
        self.keep(same)
        self.keep(same, "2003", allow=False)
        self.keep(picture(60, fill=1))
        self.notify(files=[NotKept(Missing.TOO_LARGE, "image/", 99)])
        self.notify(files=[NotKept(Missing.GONE)])
        self.notify("2003", allow=False, files=[NotKept(Missing.GONE)])
        health = self.health()
        self.assertEqual(
            health["files"],
            {"kept": 2, "bytes": 100, "failed": {"gone": 1, "too_large": 1}},
        )
        del health["store"]["generation"]
        for private in (*PRIVATE, *self.store.kept_hashes()):
            self.assertNotIn(private, json.dumps(health))

    def test_health_of_an_adapter_at_work(self):
        self.board.post(
            Status(
                Up(NOW_MS - 60_000, device_ready=True),
                last_event_ms=NOW_MS - 2_000,
                parse_failures={
                    FailureReason.NO_MESSAGE_ID: 2,
                    FailureReason.NO_CHAT_ID: 1,
                },
                skipped={FailureReason.NO_SENDER: 1},
                dropped=3,
            )
        )
        self.notify()
        self.notify()
        self.send(client_key="key-1")
        Sender(self.store, Owner()).send_next(lambda: self.now_ms)
        self.send(client_key="key-2")
        self.now_ms += 1_500
        self.send(client_key="key-3")
        self.now_ms += 500
        health = self.health()
        self.assertEqual(
            health,
            {
                "owner": {
                    "connected": True,
                    "since_ms": NOW_MS - 60_000,
                    "device_ready": True,
                    "last_event_ms": NOW_MS - 2_000,
                },
                "halted": False,
                "store": {
                    "generation": self.store.generation(),
                    "latest_seq": 2,
                    "last_message_ms": 2,
                },
                "outbox": {
                    "queued": 2,
                    "sending": 0,
                    "executed": 1,
                    "failed": 0,
                    "unknown": 0,
                    "oldest_queued_age_ms": 2_000,
                },
                "reported": {
                    "parse_failures": {"no_chat_id": 1, "no_message_id": 2},
                    "skipped": {"no_sender": 1},
                    "dropped": 3,
                },
                "files": {"kept": 0, "bytes": 0, "failed": {}},
            },
        )

    def test_health_counts_nothing_of_the_chats_of_another_client(self):
        self.board.post(Status(Up(NOW_MS - 60_000, device_ready=True), dropped=3))
        self.give("2003", OTHER)
        self.keep(picture(40))
        self.notify(files=[NotKept(Missing.GONE)])
        self.send()
        mine = self.health()
        _, other = self.request("GET", "/v1/health", token=OTHER_TOKEN)
        self.assertEqual(
            (mine["store"]["latest_seq"], mine["store"]["last_message_ms"]), (2, 2)
        )
        self.assertEqual(mine["outbox"]["queued"], 1)
        self.assertEqual(mine["files"], {"kept": 1, "bytes": 40, "failed": {"gone": 1}})
        self.assertEqual(
            other["store"],
            {
                "generation": self.store.generation(),
                "latest_seq": 0,
                "last_message_ms": None,
            },
        )
        self.assertEqual(
            other["outbox"],
            {
                "queued": 0,
                "sending": 0,
                "executed": 0,
                "failed": 0,
                "unknown": 0,
                "oldest_queued_age_ms": None,
            },
        )
        self.assertEqual(other["files"], {"kept": 0, "bytes": 0, "failed": {}})
        for shared in ("owner", "halted", "reported"):
            self.assertEqual(other[shared], mine[shared])

    def test_link_that_waits_for_the_phone_is_connected_and_not_ready(self):
        self.board.post(Status(Up(NOW_MS - 60_000)))
        owner = self.health()["owner"]
        self.assertEqual((owner["connected"], owner["device_ready"]), (True, False))

    def test_stopped_account_is_halted(self):
        self.notify()
        ingest(self.store, posted(2, 3002, account_id="1009"))
        self.assertTrue(self.health()["halted"])

    def test_item_past_its_lifetime_counts_as_failed_and_not_as_waiting(self):
        self.notify()
        self.send(client_key="key-1")
        self.now_ms += LIFETIME_MS - 1_000
        self.send(client_key="key-2")
        self.now_ms += 1_000
        outbox = self.health()["outbox"]
        self.assertEqual(
            (outbox["queued"], outbox["failed"], outbox["oldest_queued_age_ms"]),
            (1, 1, 1_000),
        )


class Routes(ApiCase):
    def test_unknown_path_is_not_found(self):
        for path in ("/", "/v1", "/v1/chats/", "/v1/chats/invented", "/v2/events"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 404)

    def test_send_and_its_item_are_gone_from_the_path_of_the_messages(self):
        self.notify()
        body = {"chat_id": "2002", "text": "invented answer", "client_key": "key-1"}
        self.assertEqual(
            self.request("POST", "/v1/messages", body),
            (405, {"error": "method_not_allowed"}),
        )
        self.assertEqual(self.outbox(), 0)
        _, queued = self.send()
        self.assertEqual(
            self.request("GET", f"/v1/messages/{queued['id']}"),
            (404, {"error": "not_found"}),
        )

    def test_wrong_method_is_refused(self):
        self.assertEqual(self.request("GET", "/v1/outbox")[0], 405)
        self.assertEqual(self.request("POST", "/v1/outbox/1", {})[0], 405)
        self.assertEqual(self.request("POST", "/v1/events?after=0", {})[0], 405)
        self.assertEqual(self.request("POST", "/v1/chats", {})[0], 405)
        self.assertEqual(self.request("POST", "/v1/health", {})[0], 405)
        self.assertEqual(self.request("POST", "/healthz", {}, token=None)[0], 405)

    def test_no_request_is_logged(self):
        self.notify()
        with contextlib.redirect_stderr(io.StringIO()) as logged:
            self.request("GET", "/v1/chats/2002")
            self.request("GET", "/v1/chats/2003")
            self.request("GET", "/v1/outbox/1", token="another-token")
            self.send()
        self.assertEqual(logged.getvalue(), "")


class Events(ApiCase):
    def test_stream_starts_after_the_given_seq(self):
        first = self.notify(text="invented first")[0]
        self.notify(text="invented second")
        self.notify(text="invented third")
        response = self.stream(first.seq)
        events = [read_event(response) for _ in range(2)]
        self.assertEqual(
            [data["text"] for _, data in events], ["invented second", "invented third"]
        )
        self.assertEqual(
            [seq for seq, _ in events], [data["seq"] for _, data in events]
        )
        self.assertLess(first.seq, events[0][0])
        self.assertLess(events[0][0], events[1][0])

    def test_event_holds_the_message(self):
        stored = self.notify(text="invented first\nsecond line")[0]
        _, data = read_event(self.stream(0))
        self.assertEqual(
            data,
            {
                "seq": stored.seq,
                "chat_id": "2002",
                "chat_alias": None,
                "chat_name": "Invented Chat 2002",
                "chat_kind": "direct",
                "message_id": "3001",
                "sender": "Invented Sender",
                "sender_key": "invented-sender",
                "text": "invented first\nsecond line",
                "message_kind": "text",
                "truncated": False,
                "time_ms": 1,
                "files": [],
            },
        )

    def test_event_of_a_message_with_a_file_says_how_to_fetch_it(self):
        stored = self.keep(picture(64))
        _, data = read_event(self.stream(0))
        self.assertEqual(
            (data["message_kind"], data["text"], data["files"]),
            (
                "picture",
                PHOTO,
                [
                    {
                        "state": "ready",
                        "id": stored.files[0].id,
                        "name": None,
                        "mime": "image/jpeg",
                        "size": 64,
                    }
                ],
            ),
        )
        self.assertNotIn(self.store.kept_hashes().pop(), json.dumps(data))

    def test_event_of_a_message_whose_picture_failed_says_why(self):
        large = self.notify(files=[NotKept(Missing.TOO_LARGE, "image/", 99)])
        unread = self.notify(files=[NotKept(Missing.UNREADABLE)])
        response = self.stream(0)
        events = [read_event(response)[1] for _ in range(2)]
        self.assertEqual(
            [event["files"] for event in events],
            [
                [
                    {
                        "state": "failed",
                        "id": large[0].files[0].id,
                        "name": None,
                        "mime": "image/",
                        "size": 99,
                        "reason": "too_large",
                    }
                ],
                [
                    {
                        "state": "failed",
                        "id": unread[0].files[0].id,
                        "name": None,
                        "mime": None,
                        "size": None,
                        "reason": "unreadable",
                    }
                ],
            ],
        )

    def test_message_lists_each_of_its_files_in_order_with_its_name(self):
        data = picture(64)
        kept = Kept(hashlib.sha256(data).hexdigest(), "image/jpeg", 64, "a\n/b.jpg")
        self.files.write(kept.sha256, (data,))
        lost = NotKept(Missing.LOST, "image/png", None, 'invented "two".png')
        self.notify()
        (stored,) = self.notify(files=[kept, lost, replace(kept, name="last.jpg")])
        first, second, third = (file.id for file in stored.files)
        listed = [
            {
                "state": "ready",
                "id": first,
                "name": "a\n/b.jpg",
                "mime": "image/jpeg",
                "size": 64,
            },
            {
                "state": "failed",
                "id": second,
                "name": 'invented "two".png',
                "mime": "image/png",
                "size": None,
                "reason": "lost",
            },
            {
                "state": "ready",
                "id": third,
                "name": "last.jpg",
                "mime": "image/jpeg",
                "size": 64,
            },
        ]
        self.assertEqual(read_event(self.stream(1))[1]["files"], listed)
        _, found = self.request("GET", "/v1/messages")
        self.assertEqual([said["files"] for said in found["messages"]], [listed, []])
        self.assertEqual(
            [self.fetch(f"/v1/files/{name}")[0] for name in (first, second, third)],
            [200, 404, 200],
        )

    def test_event_tells_the_kind_and_a_cut_text_that_the_app_reads(self):
        photo, long = PICTURE, "x" * CUT_AT
        self.notify(text=photo)
        self.notify(text=long)
        response = self.stream(0)
        events = [read_event(response)[1] for _ in range(2)]
        self.assertEqual(
            [(e["message_kind"], e["truncated"], e["text"]) for e in events],
            [("picture", False, photo), ("text", True, long)],
        )

    def test_stream_holds_nothing_from_before_a_chat_was_allowed(self):
        self.notify("2003", allow=False, text="invented before")
        response = self.stream(0)
        self.store.allow("2003")
        self.notify("2003", text="invented after")
        self.assertEqual(read_event(response)[1]["text"], "invented after")
        again = self.stream(0)
        self.assertEqual(read_event(again)[1]["text"], "invented after")

    def test_stream_stays_open_for_later_messages(self):
        self.notify(text="invented first")
        response = self.stream(0)
        read_event(response)
        self.notify(text="invented later")
        self.assertEqual(read_event(response)[1]["text"], "invented later")
        self.notify("2003", text="invented other")
        self.assertEqual(read_event(response)[1]["chat_id"], "2003")

    def test_stream_names_the_generation_of_its_store(self):
        self.notify()
        for after in (0, 5):
            with self.subTest(after=after):
                response = self.stream(after)
                self.assertEqual(
                    response.getheader("Store-Generation"), self.store.generation()
                )

    def test_stream_resumes_after_the_last_event_id(self):
        first = self.notify(text="invented first")[0]
        self.notify(text="invented second")
        for after in (None, 0, first.seq + 1):
            with self.subTest(after=after):
                response = self.stream(after, last_event_id=str(first.seq))
                self.assertEqual(read_event(response)[1]["text"], "invented second")

    def test_last_event_id_that_is_no_seq_is_refused(self):
        for query in ("", "?after=0"):
            for value in ("", "invented", "-1", "1.5"):
                with self.subTest(query=query, value=value):
                    connection = self.connect()
                    connection.request(
                        "GET",
                        f"/v1/events{query}",
                        headers={
                            "Authorization": f"Bearer {TOKEN}",
                            "Last-Event-ID": value,
                        },
                    )
                    response = connection.getresponse()
                    self.assertEqual(
                        (response.status, json.loads(response.read())),
                        (400, {"error": "invalid_request"}),
                    )

    def test_stream_needs_a_seq_to_start_after(self):
        for query in ("", "?after=", "?after=invented", "?after=-1"):
            with self.subTest(query=query):
                status, answer = self.request("GET", f"/v1/events{query}")
                self.assertEqual((status, answer), (400, {"error": "invalid_request"}))


class Filters(ApiCase):
    def texts(self, response, count):
        return [read_event(response)[1]["text"] for _ in range(count)]

    def test_stream_of_a_chat_holds_that_chat_only(self):
        self.notify("2003", text="invented before")
        self.store.set_alias("2003", "invented-alias")
        for chat in ("2003", "invented-alias"):
            with self.subTest(chat=chat):
                response = self.stream(0, chat=chat)
                self.notify("2002", text="invented elsewhere")
                self.notify("2003", text="invented here")
                self.assertEqual(
                    self.texts(response, 2), ["invented before", "invented here"]
                )

    def test_stream_of_a_chat_goes_on_with_what_arrives(self):
        response = self.stream(0, chat="2003")
        self.notify("2002", text="invented elsewhere")
        self.notify("2003", text="invented here")
        self.notify("2002", text="invented elsewhere again")
        self.notify("2003", text="invented here again")
        self.assertEqual(
            self.texts(response, 2), ["invented here", "invented here again"]
        )

    def test_stream_of_a_sender_holds_that_sender_only(self):
        response = self.stream(0, sender="key-a")
        self.notify("2002", text="invented other", sender_key="key-b")
        self.notify("2002", text="invented first", sender_key="key-a")
        self.notify("2003", text="invented keyless", sender_key=None)
        self.notify("2003", text="invented second", sender_key="key-a")
        self.assertEqual(self.texts(response, 2), ["invented first", "invented second"])

    def test_stream_of_a_chat_and_a_sender_holds_what_passes_both(self):
        response = self.stream(0, chat="2003", sender="key-a")
        self.notify("2002", text="invented other chat", sender_key="key-a")
        self.notify("2003", text="invented other sender", sender_key="key-b")
        self.notify("2003", text="invented both", sender_key="key-a")
        self.assertEqual(self.texts(response, 1), ["invented both"])

    def test_stream_of_another_clients_chat_holds_nothing(self):
        self.give("2003", OTHER)
        self.store.allow("2002")
        response = self.stream(0, chat="2003")
        self.notify("2003", text="invented other's")
        _, queued = self.send()
        self.assertEqual(read_kind(response)[2]["id"], queued["id"])

    def test_filtered_stream_still_tells_every_item_of_the_client(self):
        self.notify("2002")
        self.notify("2003")
        response = self.stream(0, chat="2003", sender="invented-sender")
        self.assertEqual(read_event(response)[1]["chat_id"], "2003")
        _, queued = self.send("2002")
        self.assertEqual(read_item(response)["id"], queued["id"])

    def test_chat_that_cannot_be_one_is_refused(self):
        status, answer = self.request("GET", "/v1/events?after=0&chat=Invented%20Chat")
        self.assertEqual((status, answer), (400, {"error": "invalid_request"}))

    def test_filter_without_a_value_filters_nothing(self):
        self.notify(text="invented first")
        response = self.stream(0, chat="", sender="")
        self.assertEqual(self.texts(response, 1), ["invented first"])


class ItemEvents(ApiCase):
    def sent(self, owner=None):
        found = Sender(self.store, owner or Owner()).send_next(lambda: self.now_ms)
        assert found is not None
        self.feed.publish(self.feed.latest() + 1)
        return found

    def test_stream_tells_the_state_of_a_reply_among_the_messages(self):
        first = self.notify(text="invented first")[0]
        response = self.stream(0)
        self.assertEqual(read_event(response)[0], first.seq)
        _, queued = self.send()
        told = read_item(response)
        self.assertEqual(
            told,
            {
                "seq": told["seq"],
                "id": queued["id"],
                "chat_id": "2002",
                "client_key": "key-1",
                "state": "queued",
                "reason": None,
                "predecessor_id": None,
            },
        )
        self.assertLess(first.seq, told["seq"])
        self.sent()
        executed = read_result(response)
        self.assertEqual(
            (executed["id"], executed["state"], executed["reason"]),
            (queued["id"], "executed", None),
        )
        self.assertLess(told["seq"], executed["seq"])
        later = self.notify(text="invented later")[0]
        self.assertEqual(read_event(response)[0], later.seq)
        self.assertLess(executed["seq"], later.seq)

    def test_stream_from_a_seq_tells_the_items_changed_after_it(self):
        self.notify()
        _, first = self.send(client_key="key-1")
        _, second = self.send(client_key="key-2")
        self.sent()
        replay = self.stream(0)
        read_event(replay)
        told = [read_item(replay) for _ in range(2)]
        self.assertEqual(
            [(data["id"], data["state"]) for data in told],
            [(second["id"], "queued"), (first["id"], "executed")],
        )
        resumed = self.stream(told[0]["seq"])
        self.assertEqual(read_item(resumed), told[1])

    def test_stream_skips_nothing_that_is_stored_between_its_reads(self):
        self.notify()
        stored = []
        done = threading.Event()

        def change():
            number = len(stored)
            if number == 40:
                done.set()
                return
            store = Store(self.database, SCHEMA)
            event = posted(100 + number, 4000 + number)
            stored.append(ingest(store, event).new[0].seq)
            key = f"key-{number}"
            queued = enqueue(
                store, CLIENT, "2002", Text("an answer"), key, NOW_MS, LIFETIME_MS
            )
            stored.append(queued.seq)
            store.close()

        class Interrupted(Store):
            def __init__(self, path, schema):
                super().__init__(path, schema)
                self.db.set_trace_callback(
                    lambda statement: (
                        change() if statement.lstrip().startswith("SELECT") else None
                    )
                )

        with mock.patch.object(api_module, "Store", Interrupted):
            response = self.stream(1)
        self.assertTrue(done.wait(WAIT))
        told = []
        while not told or told[-1] < stored[-1]:
            told.append(read_kind(response)[1])
        self.assertEqual(told, stored)

    def test_failed_reply_says_why(self):
        self.notify()
        _, queued = self.send()
        response = self.stream(0)
        read_event(response)
        read_item(response)
        self.sent(FailingOwner())
        failed = read_result(response)
        self.assertEqual(
            (failed["id"], failed["state"], failed["reason"]),
            (queued["id"], "failed", "rejected"),
        )

    def test_reply_past_its_lifetime_is_told_as_expired(self):
        self.store.allow("2004")
        _, queued = self.send("2004")
        self.now_ms += LIFETIME_MS
        response = self.stream(0)
        expired = read_item(response)
        self.assertEqual(
            (expired["id"], expired["state"], expired["reason"]),
            (queued["id"], "failed", "expired"),
        )

    def test_stream_tells_a_client_only_its_own_items(self):
        self.give("2003", OTHER)
        self.notify("2002")
        self.notify("2003")
        self.send("2003", client_key="key-other", token=OTHER_TOKEN)
        self.send("2002", client_key="key-mine")
        self.give("2004", OTHER)
        self.store.allow("2004")
        self.send("2004", client_key="key-moved", token=OTHER_TOKEN)
        self.give("2004", CLIENT)
        self.store.allow("2005")
        self.send("2005", client_key="key-gone")
        self.give("2005", OTHER)
        response = self.stream(0)
        read_event(response)
        self.assertEqual(read_item(response)["client_key"], "key-mine")
        gone = read_item(response)
        self.assertEqual(
            (gone["client_key"], gone["state"], gone["reason"]),
            ("key-gone", "failed", "chat_not_allowed"),
        )
        self.notify("2002", text="invented after")
        self.assertEqual(read_event(response)[1]["text"], "invented after")


class FailingOwner:
    async def send(self, store, chat_id, text, ref):
        return Failed("rejected")


class Fetch(ApiCase):
    def test_file_comes_with_its_type_and_its_bytes(self):
        data = picture(300_000)
        stored = self.keep(data, mime="image/png")
        self.assertEqual(
            self.fetch(f"/v1/files/{stored.files[0].id}"), (200, "image/png", data)
        )

    def test_file_needs_the_token(self):
        stored = self.keep(picture())
        for token in (None, "another"):
            status, _, body = self.fetch(f"/v1/files/{stored.files[0].id}", token)
            self.assertEqual(
                (status, json.loads(body)), (401, {"error": "unauthorized"})
            )

    def test_file_of_a_chat_that_is_not_allowed_is_not_found(self):
        stored = self.keep(picture(), "2003", allow=False)
        self.assertEqual(self.fetch(f"/v1/files/{stored.files[0].id}")[0], 404)
        self.store.allow("2003")
        self.assertEqual(self.fetch(f"/v1/files/{stored.files[0].id}")[0], 404)
        later = self.keep(picture(), "2003")
        self.assertEqual(self.fetch(f"/v1/files/{later.files[0].id}")[0], 200)
        self.store.deny("2003")
        self.assertEqual(self.fetch(f"/v1/files/{later.files[0].id}")[0], 404)

    def test_picture_of_two_chats_is_found_for_the_allowed_one_only(self):
        data = picture()
        allowed = self.keep(data)
        denied = self.keep(data, "2003", allow=False)
        self.assertEqual(len(self.store.kept_hashes()), 1)
        self.assertEqual(self.fetch(f"/v1/files/{allowed.files[0].id}")[2], data)
        status, _, body = self.fetch(f"/v1/files/{denied.files[0].id}")
        self.assertEqual((status, json.loads(body)), (404, {"error": "not_found"}))

    def test_message_without_a_kept_file_has_none_to_fetch(self):
        plain = self.notify()[0]
        failed = self.notify(files=[NotKept(Missing.LOST)])[0]
        lost = failed.files[0].id
        for name in (plain.seq + 1, lost, lost + 1, "abc", "0" * 19):
            self.assertEqual(self.fetch(f"/v1/files/{name}")[0], 404, name)

    def test_client_finds_no_file_of_a_chat_of_another_client(self):
        self.give("2003", OTHER)
        one, two = picture(fill=1), picture(fill=2)
        kept = [
            Kept(hashlib.sha256(data).hexdigest(), "image/jpeg", len(data))
            for data in (one, two)
        ]
        for file, data in zip(kept, (one, two), strict=True):
            self.files.write(file.sha256, (data,))
        mine = self.notify(files=kept)[0].files
        other = self.notify("2003", files=kept)[0].files
        for files, token in ((mine, TOKEN), (other, OTHER_TOKEN)):
            self.assertEqual(
                [self.fetch(f"/v1/files/{file.id}", token)[2] for file in files],
                [one, two],
            )
        for files, token in ((other, TOKEN), (mine, OTHER_TOKEN)):
            for file in files:
                status, _, body = self.fetch(f"/v1/files/{file.id}", token)
                self.assertEqual(
                    (status, json.loads(body)), (404, {"error": "not_found"})
                )

    def test_file_whose_bytes_are_gone_is_not_found(self):
        stored = self.keep(picture())
        self.files.keep_only(())
        self.assertEqual(self.fetch(f"/v1/files/{stored.files[0].id}")[0], 404)

    def test_file_is_not_found_by_its_hash(self):
        self.keep(picture())
        sha256 = self.store.kept_hashes().pop()
        self.assertEqual(self.fetch(f"/v1/files/{sha256}")[0], 404)

    def test_file_cannot_be_written(self):
        stored = self.keep(picture())
        status, body = self.request("POST", f"/v1/files/{stored.files[0].id}", raw=b"")
        self.assertEqual((status, body), (405, {"error": "method_not_allowed"}))


class KeepAlive(ApiCase):
    keepalive_s = 0.01

    def test_idle_stream_sends_comments(self):
        response = self.stream(0)
        self.assertEqual(read_block(response), [": keep-alive"])
        self.notify(text="invented later")
        self.assertEqual(read_event(response)[1]["text"], "invented later")

    def test_open_stream_tells_a_reply_that_expires(self):
        self.store.allow("2004")
        _, queued = self.send("2004")
        response = self.stream(0)
        self.assertEqual(read_item(response)["state"], "queued")
        self.now_ms += LIFETIME_MS
        expired = read_item(response)
        self.assertEqual(
            (expired["id"], expired["state"], expired["reason"]),
            (queued["id"], "failed", "expired"),
        )


if __name__ == "__main__":
    unittest.main()
