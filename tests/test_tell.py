import json
import unittest

from puppetroid.adapter.frames import FrameError, Tell
from puppetroid.tell import (
    Asked,
    CancelPairing,
    CarriedNothing,
    Confirm,
    Ends,
    FromHelper,
    LinkState,
    Moved,
    Pair,
    Refuse,
    Removed,
    ToHelper,
    Want,
    from_helper,
    tell,
    to_helper,
)

HOST, PHONE = "02:00:00:00:00:01", "02:00:00:00:00:02"
SAID: list[tuple[FromHelper, object]] = [
    (Moved(LinkState.IDLE), {"state": "idle", "why": None}),
    (Moved(LinkState.DOWN, "asked"), {"state": "down", "why": "asked"}),
    (Ends(HOST, PHONE), {"host": HOST, "phone": PHONE}),
    (Ends(HOST, None), {"host": HOST, "phone": None}),
    (Asked("012345"), {"passkey": "012345"}),
    (Removed(), {"removed": "stranger"}),
]
WANTED: list[tuple[ToHelper, object]] = [
    (Want.UP, {"link": "up"}),
    (Want.DOWN, {"link": "down"}),
    (Pair(120), {"pair": 120}),
    (CancelPairing(), {"pair": "cancel"}),
    (Confirm("012345"), {"confirm": "012345"}),
    (Refuse("012345"), {"refuse": "012345"}),
    (CarriedNothing(), {"carried": "nothing"}),
]


def told(message: object) -> Tell:
    return Tell(json.dumps(message).encode())


class Messages(unittest.TestCase):
    def test_each_message_is_one_json_object(self):
        for message, wire in SAID:
            with self.subTest(message=message):
                self.assertEqual(json.loads(tell(message).text), wire)
                self.assertEqual(from_helper(told(wire)), message)
        for message, wire in WANTED:
            with self.subTest(message=message):
                self.assertEqual(json.loads(tell(message).text), wire)
                self.assertEqual(to_helper(told(wire)), message)

    def test_neither_side_takes_what_the_other_one_says(self):
        for _, wire in SAID:
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                to_helper(told(wire))
        for _, wire in WANTED:
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                from_helper(told(wire))

    def test_an_unknown_key_or_a_wrong_type_is_refused(self):
        for wire in (
            [],
            {},
            {"state": "idle"},
            {"state": "asleep", "why": None},
            {"state": ["idle"], "why": None},
            {"state": "idle", "why": 7},
            {"state": "idle", "why": "x" * 201},
            {"state": "idle", "why": None, "more": 1},
            {"state": "idle", "why": "a\nb"},
            {"state": "idle", "why": "\x1b[2J"},
            {"state": "idle", "why": "\0"},
            {"state": "idle", "why": "a\u2028b"},
            {"state": "idle", "why": "\ud800"},
            {"host": None, "phone": None},
            {"host": HOST.replace(":", "-"), "phone": None},
            {"host": HOST, "phone": 7},
            {"passkey": 12345},
            {"removed": "phone"},
            {"removed": "stranger", "more": 1},
            {"passkey": "12345"},
            {"passkey": "١٢٣٤٥٦"},
        ):
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                from_helper(told(wire))
        for wire in (
            {"link": "sideways"},
            {"link": True},
            {"link": "up", "pair": 1},
            {"pair": 0},
            {"pair": 601},
            {"pair": True},
            {"pair": 1.5},
            {"confirm": True},
            {"confirm": ""},
            {"refuse": 12345},
            {"confirm": "012345", "refuse": "012345"},
            {"carried": "something"},
            {"carried": None},
            {"carried": "nothing", "link": "up"},
        ):
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                to_helper(told(wire))
        for text in (b"", b"{", b"\xff", b"[" * 1000):
            with self.subTest(text=text[:4]), self.assertRaises(FrameError):
                to_helper(Tell(text))

    def test_an_error_holds_no_passkey_and_no_address(self):
        for wire in (
            {"passkey": "1234567"},
            {"host": HOST + "0", "phone": None},
            {"passkey": "123456", "why": 1},
        ):
            with self.subTest(wire=wire), self.assertRaises(FrameError) as raised:
                from_helper(told(wire))
            for secret in ("123456", HOST):
                self.assertNotIn(secret, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
