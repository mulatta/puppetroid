import hashlib
import http.client
import json
import random
import statistics
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

from invented import APP
from performance import percentile_95

from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import Client, Message, Parsed, Query
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Store

MESSAGES = 5000
CHATS = 300
BATCH = 100
RUNS = 30
LIMIT_MS = 100
WAIT = 60
CLIENTS = ("first", "second", "third", "fourth")
READERS = ("third", "fourth")
SERVED = ("2000", "2005", "2050", "2200")
WORDS = (
    "안녕하세요",
    "반갑습니다",
    "회의",
    "내일",
    "점심",
    "확인",
    "부탁드립니다",
    "감사합니다",
    "일정",
    "택배",
    "도착",
    "invented",
    "text",
    "sample",
)
RARE = "세상에 하나뿐인 문장"
BUSY = "2000"
QUIET = "2999"
START_MS = 1_700_000_000_000
LOOKUPS = {
    "newest": ("first", {}, 50),
    "newest, for a client with one message": ("second", {}, 1),
    "one chat": ("first", {"chat": BUSY}, 50),
    "q, 3 characters, in many messages": ("first", {"q": "안녕하"}, 50),
    "q, 3 characters, in one message": ("first", {"q": "하나뿐"}, 1),
    "q, 2 characters, in many messages": ("first", {"q": "회의"}, 50),
    "q, 2 characters, in one message": ("first", {"q": "세상"}, 1),
    "q, in no message": ("first", {"q": "없는말이다"}, 0),
}


def said(chat_id, number, text, time_ms):
    return Message(
        chat_id=chat_id,
        account_id="1001",
        message_id=str(number),
        sender="Invented Sender",
        sender_key=f"invented-{number % 7}",
        text=text,
        time_ms=time_ms,
        is_group=False,
        chat_name=f"Invented Chat {chat_id}",
    )


def fill(store, count):
    chosen = random.Random(1)
    for chat_id in SERVED:
        store.allow(chat_id)
        store.assign(chat_id, "first")
        for client in READERS:
            store.add_reader(chat_id, client)
    for start in range(0, count - 1, BATCH):
        chat_id = str(2000 + min(int(chosen.paretovariate(1.2)) - 1, CHATS - 1))
        store.record(
            Parsed(
                messages=tuple(
                    said(
                        chat_id,
                        number,
                        " ".join(chosen.choices(WORDS, k=chosen.randint(3, 15))),
                        START_MS + number * 1000 + chosen.randint(-500_000, 500_000),
                    )
                    for number in range(start, min(start + BATCH, count - 1))
                )
            )
        )
    store.record(Parsed(messages=(said(BUSY, count, RARE, START_MS + count * 500),)))
    store.allow(QUIET)
    store.assign(QUIET, "second")
    store.record(Parsed(messages=(said(QUIET, count + 1, "invented", START_MS),)))


def serve(database):
    api = Api(
        database,
        APP,
        {client: hashlib.sha256(client.encode()).digest() for client in CLIENTS},
        Feed(),
        threading.Event().set,
        Board(Status(Down(0))),
        Files(database.with_name("files")),
        Files(database.with_name("outgoing")),
    )
    server = Server(("127.0.0.1", 0), api)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    return server


def over_http(connection, client, filters):
    connection.request(
        "GET",
        f"/v1/messages?{urlencode(filters)}",
        headers={"Authorization": f"Bearer {client}"},
    )
    response = connection.getresponse()
    found = json.loads(response.read())
    assert response.status == 200, response.status
    return found["messages"]


def in_store(store, client, filters):
    query = Query(chat=filters.get("chat"), text=filters.get("q"))
    return store.find(Client(client), query).messages


def timed(directory, count=MESSAGES, runs=RUNS):
    database = Path(directory) / "db"
    store = Store(database, SCHEMA)
    fill(store, count)
    server = serve(database)
    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=WAIT
    )
    readers = {"over HTTP": (over_http, connection), "in the store": (in_store, store)}
    latencies = {}
    try:
        for _ in range(runs):
            for name, (client, filters, expected) in LOOKUPS.items():
                for reader, (read, through) in readers.items():
                    start = time.perf_counter()
                    found = read(through, client, filters)
                    taken_ms = (time.perf_counter() - start) * 1000
                    assert len(found) == expected, (name, reader, len(found))
                    latencies.setdefault((name, reader), []).append(taken_ms)
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        store.close()
    return latencies


class Lookup(unittest.TestCase):
    def test_95th_percentile_with_and_without_q(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        for (name, reader), latencies in timed(directory).items():
            with self.subTest(name=name, reader=reader):
                self.assertEqual(len(latencies), RUNS)
                self.assertLess(percentile_95(latencies), LIMIT_MS)


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else MESSAGES
    with tempfile.TemporaryDirectory() as directory:
        timings = timed(directory, count)
        size = (Path(directory) / "db").stat().st_size
    print(f"{count} messages, {size / 1e6:.1f} MB, {RUNS} lookups each")
    for (name, reader), latencies in timings.items():
        print(
            f"{name}, {reader}: {LOOKUPS[name][2]} message(s),"
            f" median {statistics.median(latencies):.2f} ms,"
            f" p95 {percentile_95(latencies):.2f} ms, max {max(latencies):.2f} ms"
        )
