import asyncio
import os
import statistics
import time
import unittest

from live_scene import LiveScene

ANSWERS = int(os.environ.get("ANSWERS", "60"))
SENTENCES = 10
APART_S = 0.02
LONGEST_MS = 10


def shown(what: str, times: list[float]) -> str:
    cuts = statistics.quantiles(times, n=100)
    return (
        f"{what}: n {len(times)}, median {statistics.median(times):.2f} ms,"
        f" p99 {cuts[-1]:.2f} ms, longest {max(times):.2f} ms"
    )


class Piece(LiveScene):
    async def test_a_piece_reaches_the_vendor_within_milliseconds(self):
        self.small = await self.small_agent()
        self.shows("c7", "ringing")
        self.call = (await self.small.state("on"))["id"]
        await self.until(lambda: self.vendors.stt is not None)
        self.turns = 0
        for then in ("pause", "more"):
            times = [ms for _ in range(ANSWERS) for ms in await self.answer(then)]
            print(shown(f"a piece with then={then}", times))
            self.assertLessEqual(statistics.quantiles(times, n=100)[-1], LONGEST_MS)

    async def answer(self, then: str) -> list[float]:
        self.turns += 1
        await self.vendors.hears(f"Go on, {self.turns}.")
        await self.small.turn(self.turns)
        self.vendors.read.clear()
        sent, at = [], 0
        for number in range(SENTENCES + 1):
            text = f"Number {number} is free. "
            sent.append(time.monotonic_ns())
            await self.small.says(self.call, self.turns, at, text, then)
            at += len(text)
            await asyncio.sleep(APART_S)
        await self.until(lambda: len(self.vendors.read) >= SENTENCES)
        completed = sent if then == "pause" else sent[1:]
        read = [when for when, _ in self.vendors.read[:SENTENCES]]
        self.assertEqual(self.vendors.read[0][1], "Number 0 is free.")
        return [
            (when - begun) / 1e6
            for begun, when in zip(completed[:SENTENCES], read, strict=True)
        ]


if __name__ == "__main__":
    unittest.main()
