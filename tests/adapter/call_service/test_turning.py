import asyncio
import time
import unittest

from turning import Clock, Stuck


class Turned(unittest.TestCase):
    def setUp(self) -> None:
        self.loop = Clock()
        self.addCleanup(self.loop.close)
        self.loop.hands.until = 0.0

    def test_time_stands_until_it_is_turned(self):
        async def sleeps() -> list[bool]:
            asleep = asyncio.ensure_future(asyncio.sleep(5))
            await self.loop.quiet()
            seen = [asleep.done()]
            await self.loop.turn(4.9)
            seen.append(asleep.done())
            await self.loop.turn(5.1)
            return [*seen, asleep.done()]

        self.assertEqual(self.loop.run_until_complete(sleeps()), [False, False, True])
        self.assertEqual(round(self.loop.time(), 3), 5.1)

    def test_what_a_thread_still_does_is_under_way(self):
        async def works() -> bool:
            slow = asyncio.ensure_future(asyncio.to_thread(time.sleep, 0.05))
            await self.loop.quiet()
            return slow.done()

        self.assertTrue(self.loop.run_until_complete(works()))
        self.assertEqual(self.loop.time(), 0.0)

    def test_a_wait_for_what_nothing_brings_ends(self):
        async def waits() -> None:
            await asyncio.Event().wait()

        waiting = self.loop.create_task(waits())
        with self.assertRaises(Stuck):
            self.loop.run_until_complete(waiting)
        waiting.cancel()
        self.loop.hands.until = float("inf")
        with self.assertRaises(asyncio.CancelledError):
            self.loop.run_until_complete(waiting)


if __name__ == "__main__":
    unittest.main()
