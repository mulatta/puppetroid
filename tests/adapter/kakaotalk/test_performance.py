import json
import statistics
import tempfile
import time
import unittest
from pathlib import Path

from puppetroid.adapter.chat.notification import record
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.kakaotalk.app import KAKAOTALK
from puppetroid.adapter.notifications import Posted

MESSAGES = 1000
CHATS = 10
HISTORY = 12
LIMIT_MS = 50


def lines(count):
    histories = {str(2000 + number): [] for number in range(CHATS)}
    for seq in range(1, count + 1):
        chat_id = str(2000 + seq % CHATS)
        history = histories[chat_id]
        history.append(
            {
                "sender": f"Invented Sender {seq % 3}",
                "sender_key": f"invented-sender-{seq % 3}",
                "text": f"invented text {seq} " + "x" * 80,
                "time": seq,
                "extras": {"chatLogId": 3_000_000_000_000_000_000 + seq},
            }
        )
        del history[: -HISTORY - 1]
        yield json.dumps(
            {
                "event": "posted",
                "session": "invented-session",
                "seq": seq,
                "key": f"invented-key-{chat_id}",
                "tag": f"1001_{chat_id}",
                "shortcut_label": f"Invented Chat {chat_id}",
                "is_group": True,
                "messages": history,
                "extras": {"chatLogId": 3_000_000_000_000_000_000 + seq},
                "actions": [
                    {"index": 0, "inputs": []},
                    {"index": 1, "inputs": ["invented"]},
                ],
            }
        )


def ingest(store, event):
    return record(
        store, Posted(event["session"], event["seq"], event), KAKAOTALK.parse(event)
    )


def latencies_ms(path, count=MESSAGES):
    store = Store(path, KAKAOTALK.schema)
    latencies = []
    for line in list(lines(count)):
        start = time.perf_counter()
        ingest(store, json.loads(line))
        latencies.append((time.perf_counter() - start) * 1000)
    store.close()
    return latencies


def stored(path):
    store = Store(path, KAKAOTALK.schema)
    count = sum(len(store.messages(chat.chat_id)) for chat in store.chats())
    store.close()
    return count


def percentile_95(latencies):
    return statistics.quantiles(latencies, n=20)[-1]


class EventToStoredMessage(unittest.TestCase):
    def test_95th_percentile_of_1000_messages(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        latencies = latencies_ms(path)
        self.assertEqual(stored(path), MESSAGES)
        self.assertLess(percentile_95(latencies), LIMIT_MS)


if __name__ == "__main__":
    for run in range(1, 8):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            latencies = latencies_ms(path)
            assert stored(path) == MESSAGES
        print(
            f"run {run}: median {statistics.median(latencies):.3f} ms,"
            f" p95 {percentile_95(latencies):.3f} ms, max {max(latencies):.3f} ms"
        )
