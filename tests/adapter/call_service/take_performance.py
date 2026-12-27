import os
import statistics
import unittest

from bench import RATE
from continuity import InTurn, Open, Record

TIMES = int(os.environ.get("TIMES", "100"))
LONGEST_MS = 100


def shown(gaps: list[float]) -> str:
    cuts = statistics.quantiles(gaps, n=20)
    return (
        f"median {statistics.median(gaps):.1f}, p95 {cuts[-1]:.1f}, max {max(gaps):.1f}"
    )


class Measured(InTurn):
    async def measured(self, what: str, opened: list[Open]) -> Record:
        record = await self.handed_over(opened, turn_s=0.307)
        phone, clients = record.phone, record.clients
        gaps = {
            "silence at the phone": [gap / RATE * 1e3 for gap in phone.gaps],
            "loss at the clients": [gap / RATE * 1e3 for gap in clients.gaps],
            "wait at the clients": [wait * 1e3 for wait in record.waits],
        }
        for where, each in gaps.items():
            print(f"{what}, {where}, ms: n {len(each)}, {shown(each)}")
        print(f"{what}: phone {phone.strange, phone.skipped, phone.holes}", end=", ")
        print(f"clients {clients.strange, clients.skipped, clients.holes}")
        for each in gaps.values():
            self.assertEqual(len(each), TIMES)
            self.assertLessEqual(max(each), LONGEST_MS)
        self.assertEqual((phone.strange, phone.skipped), (0, 0))
        self.assertEqual((clients.strange, clients.skipped), (0, 0))
        return record


class HandedOver(Measured):
    async def test_two_clients_take_the_call_from_each_other(self):
        record = await self.measured("take", self.takes(TIMES))
        self.assertEqual({turn.ended for turn in record.turns[:-1]}, {4005})

    async def test_one_client_opens_its_websocket_again(self):
        record = await self.measured("reopen", [self.first.talk] * (TIMES + 1))
        self.assertEqual({turn.ended for turn in record.turns[:-1]}, {4001})


del InTurn

if __name__ == "__main__":
    unittest.main()
