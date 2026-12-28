import unittest
from collections.abc import Callable

from audio_helper.clock import Clock
from naming import Run, named, runs
from phone import Phone, Stuck
from record import Began, Finished, HungUp, Record
from script import After, Into, Left, Pause, Piece, Reader, Script, Speech, Turn, When
from scripts import SCRIPTS
from vendors import Reply, Vendors

RATE = 16000
TICK = 320
READER = Reader(0, 1, (16,), 1)
REPLY = (Piece(0, "yes"),)


class Exchange:
    def __init__(self, plays: Callable[[int], bytes]) -> None:
        self.plays = plays
        self.heard = b""
        self.ticks = 0
        self.over = False

    def swap(self, spoken: bytes) -> bytes:
        self.heard += spoken
        self.ticks += 1
        return self.plays(self.ticks)

    def hang_up(self) -> None:
        self.over = True


class PhoneTest(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def talk(
        self, when: When, *, answers: bool = True
    ) -> tuple[Exchange, Record]:
        first = Turn(After(40), (Speech(20, "one", 0, 0),), REPLY)
        second = Turn(
            when, (Speech(20, "two", 0, 0), Pause(40), Speech(20, "three", 0, 0)), REPLY
        )
        script = Script((first, second), After(20), READER)
        record = Record(RATE)
        vendors = Vendors(script, record)
        vendors.listening = True

        def plays(tick: int) -> bytes:
            if tick == 10 and answers:
                vendors.reply = Reply(0, 0, "yes", 0, 5 * TICK, said="yes")
            if 13 <= tick < 18 and answers:
                return named((tick - 13) * TICK, TICK)
            if tick == 40:
                vendors.reply = Reply(1, 1, "yes", 5 * TICK, 5 * TICK, said="yes")
            return bytes(2 * TICK)

        exchange = Exchange(plays)
        await Phone(script, record, vendors).talk(exchange, lambda: None)
        return exchange, record

    def spoke(self, exchange: Exchange) -> list[Run]:
        found, _ = runs(exchange.heard)
        return [Run(run.at // TICK, run.first, run.count) for run in found]

    async def test_each_turn_begins_when_the_script_says(self) -> None:
        for when, tick in ((Into(40), 14), (Left(40), 15), (After(60), 19)):
            with self.subTest(when=when):
                exchange, _ = await self.talk(when)
                self.assertEqual(
                    self.spoke(exchange),
                    [
                        Run(2, 0, TICK),
                        Run(tick, TICK, TICK),
                        Run(tick + 3, 2 * TICK, TICK),
                    ],
                )
                self.assertTrue(exchange.over)

    async def test_the_record_has_each_part_and_the_end(self) -> None:
        _, record = await self.talk(Into(40))
        told = [
            (type(event), event.turn, event.part)
            for event in record.events
            if isinstance(event, Began | Finished)
        ]
        parts = [(0, 0), (1, 0), (1, 1)]
        self.assertEqual(
            told, [(kind, *part) for part in parts for kind in (Began, Finished)]
        )
        self.assertIsInstance(record.events[-1], HungUp)

    async def test_a_reply_that_never_comes_ends_the_run(self) -> None:
        with self.assertRaises(Stuck):
            await self.talk(Into(40), answers=False)

    async def test_a_caller_that_nobody_hears_gives_up_after_two_seconds(self) -> None:
        script = Script(
            (Turn(After(40), (Speech(20, "one", 0, 0),), REPLY),), After(20), READER
        )
        record = Record(RATE)
        vendors = Vendors(script, record)
        vendors.listening = True
        exchange = Exchange(lambda tick: bytes(2 * TICK))
        with self.assertRaisesRegex(Stuck, "never heard the caller"):
            await Phone(script, record, vendors).talk(exchange, lambda: None)
        self.assertEqual(exchange.ticks, 2 + 100)

    async def lost(self, when: When) -> int:
        turn = Turn(After(40), (Speech(20, "one", 0, 0),), REPLY)
        script = Script((turn,), when, READER)
        record = Record(RATE)
        vendors = Vendors(script, record)
        vendors.listening = True

        def plays(tick: int) -> bytes:
            if tick == 10:
                vendors.reply = Reply(0, 0, "yes", 0, 5 * TICK, said="yes")
            return named(0, TICK) if tick == 13 else bytes(2 * TICK)

        exchange = Exchange(plays)
        await Phone(script, record, vendors).talk(exchange, lambda: None)
        return exchange.ticks

    async def test_a_reply_that_breaks_off_is_over_after_two_seconds(self) -> None:
        self.assertEqual(await self.lost(After(20)), 13 + 100)
        with self.assertRaisesRegex(Stuck, "fell silent"):
            await self.lost(Into(3000))

    async def test_the_caller_of_sent_begins_while_the_end_still_plays(self) -> None:
        script = SCRIPTS["sent"]
        record = Record(RATE)
        vendors = Vendors(script, record)
        vendors.listening = True
        end = 50 * TICK

        def plays(tick: int) -> bytes:
            if tick == 60:
                vendors.reply = Reply(0, 0, "yes", 0, end, said="yes")
            if 60 <= tick < 110 and vendors.reply is not None:
                played.append((tick - 59) * TICK)
                return named((tick - 60) * TICK, TICK)
            if tick == 150:
                vendors.reply = Reply(1, 1, "yes", end, end + TICK, said="yes")
                return named(end, TICK)
            return bytes(2 * TICK)

        played: list[int] = []
        exchange = Exchange(plays)
        await Phone(script, record, vendors).talk(exchange, lambda: None)
        began = [event.at for event in record.events if isinstance(event, Began)][1]
        before = [tick for tick in record.ticks if tick.at < began and any(tick.played)]
        self.assertEqual((end - len(before) * TICK) * 1000 // RATE, 100)


if __name__ == "__main__":
    unittest.main()
