import asyncio
import unittest

from puppetroid.adapter.frames import (
    MAX_SAMPLES,
    Audio,
    Carried,
    Clear,
    Frame,
    FrameError,
    Given,
    Mark,
    Start,
    Stop,
    Tell,
    encode,
    read,
)

WIRE: list[tuple[Frame, bytes]] = [
    (Start(8000), b'\x01\x00\x0e{"rate": 8000}'),
    (Audio(b"\x01\x02\x03\x04"), b"\x02\x00\x04\x01\x02\x03\x04"),
    (Mark("끝"), b"\x03\x00\x03\xeb\x81\x9d"),
    (Clear(), b"\x04\x00\x00"),
    (Stop(), b"\x05\x00\x00"),
    (Tell(b"{}"), b"\x06\x00\x02{}"),
    (Given(b"\x01\x02"), b"\x07\x00\x02\x01\x02"),
    (Carried(161), b'\x08\x00\x10{"samples": 161}'),
]


async def reading(data: bytes) -> list[Frame]:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    frames: list[Frame] = []
    while (frame := await read(reader)) is not None:
        frames.append(frame)
    return frames


class Frames(unittest.IsolatedAsyncioTestCase):
    async def test_each_frame_is_a_kind_a_length_and_a_payload(self):
        for frame, wire in WIRE:
            with self.subTest(frame=frame):
                self.assertEqual(encode(frame), wire)
                self.assertEqual(await reading(wire), [frame])

    async def test_frames_that_arrive_together_are_read_one_by_one(self):
        wire = b"".join(wire for _, wire in WIRE)
        self.assertEqual(await reading(wire), [frame for frame, _ in WIRE])

    async def test_the_longest_audio_and_the_longest_mark_pass(self):
        for frame in (Audio(bytes(MAX_SAMPLES)), Mark("m" * 64), Mark("")):
            self.assertEqual(await reading(encode(frame)), [frame])

    async def test_a_payload_that_its_kind_does_not_allow_is_refused(self):
        for wire in (
            b"\x00\x00\x00",
            b"\x09\x00\x00",
            b"\x08\x00\x00",
            b"\x08\x00\x02[]",
            b'\x08\x00\x0f{"samples": -1}',
            b'\x08\x00\x11{"samples": true}',
            b"\x07\x00\x00",
            b"\x07\x00\x01\x01",
            b"\x06\x04\x01" + b" " * 1025,
            b"\x02\x00\x00",
            b"\x02\x00\x03\x01\x02\x03",
            b"\x03\x00\x41" + b"m" * 65,
            b"\x03\x00\x01\xff",
            b"\x04\x00\x01\x00",
            b"\x05\x00\x01\x00",
            b"\x01\x00\x02[]",
            b"\x01\x00\x01{",
            b'\x01\x00\x0b{"rate": 0}',
            b'\x01\x00\x0e{"rate": true}',
            b'\x01\x00\x10{"rate": "8000"}',
            b'\x01\x00\x0f{"rate": 96000}',
        ):
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                await reading(wire)

    async def test_a_stream_that_ends_inside_a_frame_is_refused(self):
        for wire in (b"\x02", b"\x02\x00\x04", b"\x02\x00\x04\x01\x02"):
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                await reading(wire)

    async def test_an_unknown_kind_is_refused_before_its_payload_arrives(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b'{"id": 9}\n')
        with self.assertRaises(FrameError):
            await asyncio.wait_for(read(reader), 1)

    def test_a_frame_that_its_reader_would_refuse_is_not_encoded(self):
        for frame in (
            Audio(b""),
            Audio(b"\x01"),
            Audio(bytes(MAX_SAMPLES + 2)),
            Given(b""),
            Given(bytes(MAX_SAMPLES + 2)),
            Carried(-1),
            Mark("m" * 65),
            Start(0),
            Tell(bytes(1025)),
        ):
            with self.subTest(frame=type(frame)), self.assertRaises(FrameError):
                encode(frame)

    async def test_an_error_holds_nothing_of_the_payload(self):
        for wire in (
            b"\x02\x00\x03abc",
            b"\x07\x00\x03abc",
            b"\x08\x00\x03abc",
            b"\x09\x00\x03abc",
            b"\x04\x00\x03abc",
        ):
            with self.subTest(wire=wire), self.assertRaises(FrameError) as raised:
                await reading(wire)
            self.assertNotIn("abc", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
