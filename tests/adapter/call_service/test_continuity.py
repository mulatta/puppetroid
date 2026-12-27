import unittest
from collections.abc import Iterable
from unittest import mock

import take_performance
from audio_helper.clock import Clock
from bench import RATE
from continuity import (
    CHUNK,
    Fault,
    Heard,
    InTurn,
    Open,
    Record,
    called,
    spoken,
    unchanged,
)
from take_performance import Measured

TAKES = 10
LONGEST_GAP = RATE // 10


class Continuity(InTurn):
    loop_factory = Clock

    async def taken(
        self, to_phone: Fault = unchanged, to_client: Fault = unchanged
    ) -> Record:
        opened = self.takes(TAKES)
        return await self.handed_over(opened, to_phone=to_phone, to_client=to_client)

    def whole(self, heard: Heard) -> None:
        self.assertEqual(heard.turns, TAKES + 1)
        self.assertEqual(len(heard.gaps), TAKES)
        self.assertLessEqual(max(heard.gaps), LONGEST_GAP)
        self.assertEqual((heard.strange, heard.skipped, heard.holes), (0, 0, 0))

    def broken(self, heard: Heard) -> None:
        with self.assertRaises(AssertionError):
            self.whole(heard)

    async def test_each_sample_arrives_at_the_holder_or_from_it_and_no_old_one(self):
        record = await self.taken()
        self.whole(record.phone)
        self.whole(record.clients)
        self.assertLessEqual(max(record.waits), LONGEST_GAP / RATE)
        self.assertEqual({turn.ended for turn in record.turns[:-1]}, {4005})

    async def test_a_call_without_a_sound_is_no_whole_one(self):
        def silent(_: int, chunk: bytes) -> bytes:
            return bytes(len(chunk))

        record = await self.taken(to_phone=silent, to_client=silent)
        self.broken(record.phone)
        self.broken(record.clients)

    async def test_one_chunk_of_the_last_holder_is_found(self):
        def old_to_phone(n: int, chunk: bytes) -> bytes:
            return spoken(0, 0, CHUNK) if n == 40 else chunk

        def old_to_client(n: int, chunk: bytes) -> bytes:
            return called(0, CHUNK) if n == 40 else chunk

        record = await self.taken(to_phone=old_to_phone, to_client=old_to_client)
        self.broken(record.phone)
        self.broken(record.clients)
        self.assertEqual(record.phone.strange, CHUNK)
        self.assertEqual(record.clients.strange, CHUNK)

    async def test_a_gap_that_is_too_long_is_found(self):
        def cut(n: int, chunk: bytes) -> bytes:
            return bytes(len(chunk)) if n % 15 < 7 else chunk

        record = await self.taken(to_phone=cut, to_client=cut)
        self.broken(record.phone)
        self.broken(record.clients)


def twice(n: int, chunk: bytes) -> bytes:
    return chunk[:2] * 2 + chunk[4:] if n == 40 else chunk


def lost(n: int, chunk: bytes) -> bytes:
    return chunk[:2] + chunk[4:] if n == 40 else chunk


class Measuring(Measured):
    loop_factory = Clock
    to_phone: Fault = staticmethod(unchanged)
    to_client: Fault = staticmethod(unchanged)

    async def handed_over(
        self,
        opened: Iterable[Open],
        turn_s: float = 0.3,
        to_phone: Fault = unchanged,
        to_client: Fault = unchanged,
    ) -> Record:
        return await super().handed_over(opened, turn_s, self.to_phone, self.to_client)

    async def takes_measured(self) -> Record:
        with mock.patch.object(take_performance, "TIMES", TAKES):
            return await self.measured("take", self.takes(TAKES))

    async def test_takes_without_a_fault_pass_the_measurement(self):
        await self.takes_measured()

    async def test_a_sample_twice_at_the_phone_fails_the_measurement(self):
        self.to_phone = twice
        with self.assertRaises(AssertionError):
            await self.takes_measured()

    async def test_a_sample_lost_on_its_way_to_a_client_fails_the_measurement(self):
        self.to_client = lost
        with self.assertRaises(AssertionError):
            await self.takes_measured()


del InTurn, Measured

if __name__ == "__main__":
    unittest.main()
