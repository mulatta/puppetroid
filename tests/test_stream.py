import base64
import hashlib
import unittest
from typing import Any

from puppetroid.stream import Refused, Stream, StreamError, Whole, receive

DATA = bytes(range(256)) * 3


def pieces(stream: str, data: bytes, size: int = 100) -> list[dict[str, Any]]:
    cuts = [data[at : at + size] for at in range(0, len(data), size)] or [b""]
    messages: list[dict[str, Any]] = [
        {"type": "piece", "stream": stream, "data": base64.b64encode(cut).decode()}
        for cut in cuts
    ]
    messages[-1] |= {"last": True, "sha256": hashlib.sha256(data).hexdigest()}
    return messages


class Receive(unittest.TestCase):
    def setUp(self):
        self.streams: dict[str, Stream] = {}

    def take(self, *messages: dict[str, Any], file: int = 4096, total: int = 8192):
        for message in messages:
            receive(self.streams, message, file, total)

    def test_pieces_join_into_the_bytes_that_were_sent(self):
        self.take(*pieces("m1", DATA))
        self.assertEqual(
            self.streams, {"m1": Whole(DATA, hashlib.sha256(DATA).hexdigest())}
        )

    def test_a_stream_is_not_whole_before_its_last_piece(self):
        self.take(*pieces("m1", DATA)[:-1])
        self.assertIsInstance(self.streams["m1"], bytearray)

    def test_an_empty_stream_is_one_last_piece(self):
        self.take(*pieces("m1", b""))
        self.assertEqual(
            self.streams, {"m1": Whole(b"", hashlib.sha256(b"").hexdigest())}
        )

    def test_two_streams_may_interleave(self):
        first, second = pieces("m1", DATA), pieces("m2", DATA[::-1])
        self.take(*(piece for pair in zip(first, second) for piece in pair))
        self.assertEqual(
            (self.streams["m1"], self.streams["m2"]),
            (
                Whole(DATA, hashlib.sha256(DATA).hexdigest()),
                Whole(DATA[::-1], hashlib.sha256(DATA[::-1]).hexdigest()),
            ),
        )

    def test_bytes_that_do_not_match_the_hash_are_lost(self):
        sent = pieces("m1", DATA)
        sent[-1]["sha256"] = hashlib.sha256(b"other").hexdigest()
        self.take(*sent)
        self.assertEqual(self.streams, {"m1": Refused("lost", True)})

    def test_a_stream_over_the_file_limit_is_refused_and_not_kept(self):
        sent = pieces("m1", DATA)
        self.take(*sent[:-1], file=len(DATA) - 200)
        self.assertEqual(self.streams, {"m1": Refused("too_large", False)})
        self.take(sent[-1], file=len(DATA) - 200)
        self.assertEqual(self.streams, {"m1": Refused("too_large", True)})

    def test_a_stream_at_the_file_limit_is_kept(self):
        self.take(*pieces("m1", DATA), file=len(DATA))
        self.assertIsInstance(self.streams["m1"], Whole)

    def test_past_the_total_the_oldest_stream_goes(self):
        for stream in ("m1", "m2", "m3"):
            self.take(*pieces(stream, DATA), total=2 * len(DATA))
        self.assertEqual(self.streams["m1"], Refused("dropped", True))
        self.assertIsInstance(self.streams["m2"], Whole)
        self.assertIsInstance(self.streams["m3"], Whole)

    def test_a_stream_that_is_still_arriving_goes_too(self):
        self.take(*pieces("m1", DATA)[:-1], total=2 * len(DATA))
        self.take(*pieces("m2", DATA), total=2 * len(DATA))
        self.take(*pieces("m3", DATA), total=2 * len(DATA))
        self.assertEqual(self.streams["m1"], Refused("dropped", False))

    def test_a_piece_after_the_last_is_refused(self):
        sent = pieces("m1", DATA)
        self.take(*sent)
        with self.assertRaises(StreamError):
            self.take(sent[0])

    def test_a_piece_that_is_not_base64_is_refused(self):
        with self.assertRaises(StreamError):
            self.take({"type": "piece", "stream": "m1", "data": "not base64!"})

    def test_a_piece_without_a_stream_is_refused(self):
        for piece in (
            {"type": "piece", "data": ""},
            {"type": "piece", "stream": 1, "data": ""},
            {"type": "piece", "stream": "m1"},
            {"type": "piece", "stream": "m1", "data": "", "last": True},
            {"type": "piece", "stream": "m1", "data": "", "last": "yes"},
        ):
            with self.subTest(piece=piece), self.assertRaises(StreamError):
                self.take(piece)


if __name__ == "__main__":
    unittest.main()
