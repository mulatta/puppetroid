import hashlib
import http.client
import json
import statistics
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from invented import APP, ingest
from performance import CHATS, MESSAGES, lines, percentile_95

from puppetroid.adapter.chat.api import Api, Server
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import Files
from puppetroid.adapter.chat.model import Stored
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Store

LIMIT_MS = 100
WAIT = 60
CLIENTS = ("first", "second", "third")


class Reader(threading.Thread):
    def __init__(self, port, client):
        super().__init__(daemon=True)
        self.port = port
        self.client = client
        self.open = threading.Event()
        self.received = {}
        self.message_ids = []

    def run(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        connection.request(
            "GET",
            "/v1/events?after=0",
            headers={"Authorization": f"Bearer {self.client}"},
        )
        response = connection.getresponse()
        self.open.set()
        data = None
        while len(self.received) < MESSAGES:
            line = response.readline()
            if line.startswith(b"data: "):
                data = json.loads(line.removeprefix(b"data: "))
            elif line == b"\n" and data is not None:
                self.received[data["seq"]] = time.perf_counter()
                self.message_ids.append(data["message_id"])
                data = None
        connection.close()


def latencies_ms(directory, gap_s=0.0, clients=CLIENTS):
    database = Path(directory) / "db"
    store = Store(database, SCHEMA)
    for number in range(CHATS):
        store.allow(str(2000 + number))
        store.assign(str(2000 + number), clients[0])
        for client in clients[1:]:
            store.add_reader(str(2000 + number), client)
    feed = Feed()
    api = Api(
        database,
        APP,
        {client: hashlib.sha256(client.encode()).digest() for client in clients},
        feed,
        threading.Event().set,
        Board(Status(Down(0))),
        Files(database.with_name("files")),
        Files(database.with_name("outgoing")),
    )
    server = Server(("127.0.0.1", 0), api)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    readers = [Reader(server.server_address[1], client) for client in clients]
    for reader in readers:
        reader.start()
        assert reader.open.wait(WAIT)
    stored = {}
    try:
        for line in list(lines(MESSAGES)):
            result = ingest(store, json.loads(line))
            at = time.perf_counter()
            assert isinstance(result, Stored)
            for new in result.new:
                stored[new.seq] = at
            feed.publish(result.new[-1].seq)
            time.sleep(gap_s)
        for reader in readers:
            reader.join(WAIT)
            assert not reader.is_alive()
    finally:
        server.shutdown()
        server.server_close()
        store.close()
    for reader in readers:
        assert sorted(stored) == sorted(reader.received)
        assert reader.message_ids == sorted(reader.message_ids, key=int)
        assert len(set(reader.message_ids)) == MESSAGES
    return [
        (reader.received[seq] - at) * 1000
        for reader in readers
        for seq, at in stored.items()
    ]


class StoredMessageToStream(unittest.TestCase):
    def test_95th_percentile_of_1000_messages_to_each_of_3_readers(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        latencies = latencies_ms(directory)
        self.assertEqual(len(latencies), len(CLIENTS) * MESSAGES)
        self.assertLess(percentile_95(latencies), LIMIT_MS)


if __name__ == "__main__":
    gap_s = float(sys.argv[1]) / 1000 if len(sys.argv) > 1 else 0.0
    clients = CLIENTS[: int(sys.argv[2])] if len(sys.argv) > 2 else CLIENTS
    for run in range(1, 8):
        with tempfile.TemporaryDirectory() as directory:
            latencies = latencies_ms(directory, gap_s, clients)
        print(
            f"run {run}: median {statistics.median(latencies):.3f} ms,"
            f" p95 {percentile_95(latencies):.3f} ms, max {max(latencies):.3f} ms"
        )
