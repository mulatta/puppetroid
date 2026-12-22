import http.client
import json
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from lookup_performance import BUSY, CHATS, MESSAGES, WAIT, fill, serve

from puppetroid.adapter.chat.api import Handler
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.store import Store

CLIENT = "first"
PAGE = 100
RUNS = 7
CALLS = 100
LIMIT = 1.5


def over_api(connection):
    query = urlencode({"chat": BUSY, "limit": PAGE})
    connection.request(
        "GET",
        f"/v1/messages?{query}",
        headers={"Authorization": f"Bearer {CLIENT}"},
    )
    return connection.getresponse().read()


def over_mcp(connection):
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "messages", "arguments": {"chat": BUSY, "limit": PAGE}},
    }
    connection.request(
        "POST",
        "/mcp",
        json.dumps(body).encode(),
        {"Authorization": f"Bearer {CLIENT}"},
    )
    return connection.getresponse().read()


def seqs_of_api(answer):
    return [message["seq"] for message in json.loads(answer)["messages"]][::-1]


def seqs_of_mcp(answer):
    (content,) = json.loads(answer)["result"]["content"]
    return [message["seq"] for message in json.loads(content["text"])["messages"]]


@mock.patch.object(Handler, "disable_nagle_algorithm", True)
def medians_ms(directory, count=MESSAGES, runs=RUNS, calls=CALLS):
    database = Path(directory) / "db"
    store = Store(database, SCHEMA)
    fill(store, count)
    server = serve(database)
    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=WAIT
    )
    readers = {"/v1/messages": over_api, "messages": over_mcp}
    medians = {name: [] for name in readers}
    try:
        for _ in range(runs):
            taken = {name: [] for name in readers}
            for _ in range(calls):
                answers = {}
                for name, read in readers.items():
                    start = time.perf_counter()
                    answers[name] = read(connection)
                    taken[name].append((time.perf_counter() - start) * 1000)
                seqs = seqs_of_api(answers["/v1/messages"])
                assert len(seqs) == PAGE, len(seqs)
                assert seqs == seqs_of_mcp(answers["messages"])
            for name, found in taken.items():
                medians[name].append(statistics.median(found))
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        store.close()
    return medians


class McpLookup(unittest.TestCase):
    def test_100_messages_against_the_api(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        medians = medians_ms(directory)
        api, mcp = (statistics.median(found) for found in medians.values())
        self.assertLess(mcp, LIMIT * api, medians)


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else MESSAGES
    with tempfile.TemporaryDirectory() as directory:
        medians = medians_ms(directory, count)
    print(f"{count} messages in up to {CHATS} chats, {RUNS} runs of {CALLS} calls")
    for name, found in medians.items():
        print(
            f"{name}: median of the runs {statistics.median(found):.3f} ms,"
            f" from {min(found):.3f} to {max(found):.3f} ms"
        )
    api, mcp = (statistics.median(found) for found in medians.values())
    print(f"messages took {mcp / api:.2f} times /v1/messages")
