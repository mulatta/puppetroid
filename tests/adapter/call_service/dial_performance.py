import asyncio
import json
import os
import statistics
import time
import unittest
from types import MappingProxyType
from typing import Any

from bench import DIALS, NUMBER, Phone, Service
from fakecompanion import described

from puppetroid.adapter import calls

TIMES = int(os.environ.get("TIMES", "200"))
MOST_ADDED_MS = 50


def shown(took: list[float]) -> str:
    cuts = statistics.quantiles(took, n=20)
    return (
        f"n {len(took)}, median {statistics.median(took):.2f}, p95 {cuts[-1]:.2f},"
        f" max {max(took):.2f}"
    )


class Dialed(Service):
    config = DIALS
    dialers = MappingProxyType({"first": "any"})
    dials_per_day = 10**6

    async def obeys(self, phone: Phone) -> None:
        requests: dict[str, str] = {}
        while (asked := await phone.reader.readline()) is not None:
            message: dict[str, Any] = json.loads(asked)
            match message:
                case {"type": "dial", "id": id, "request": request}:
                    call = f"c{len(requests)}"
                    requests[call] = request
                    phone.send(type="result", id=id, outcome="executed")
                    marked = described(call, "dialing", NUMBER, dialed=True)
                    phone.send(type="call", **marked, request=request)
                case {"type": "end", "id": id, "call": call}:
                    phone.send(type="result", id=id, outcome="executed")
                    marked = described(call, "ended", NUMBER, dialed=True)
                    phone.send(
                        type="call",
                        **marked,
                        request=requests[call],
                        cause="host",
                        ms=1,
                    )

    async def test_the_api_adds_little_to_the_owners_time_from_the_request_to_dialing(
        self,
    ):
        phone, events = await self.started()
        obeying = asyncio.create_task(self.obeys(phone))
        self.addCleanup(obeying.cancel)
        owner = await self.agent()
        await calls.subscribe(owner)

        async def told(kind: type) -> Any:
            while not isinstance(event := await calls.any_event(owner), kind):
                pass
            return event

        direct, served, placed = [], [], 0
        for n in range(TIMES):
            began = time.perf_counter()
            dialing = asyncio.create_task(
                calls.dial(owner, NUMBER, calls.new_request())
            )
            await told(calls.Dialing)
            direct.append((time.perf_counter() - began) * 1e3)
            self.assertIsInstance(await dialing, calls.Dialed)
            await told(calls.DialedEnded)

            began = time.perf_counter()
            placing = asyncio.create_task(self.first.dial(NUMBER, f"call {n}"))
            call = await events.until("dialing")
            served.append((time.perf_counter() - began) * 1e3)
            status, dial = await placing
            placed += (status, dial["state"], dial["call"]) == (
                200,
                "placed",
                call["id"],
            )
            await told(calls.Dialing)
            ending = await self.first.post(f"/v1/calls/{call['id']}/end")
            self.assertEqual(ending[0], 200)
            await events.until("ended")
            await told(calls.DialedEnded)
        added = statistics.median(served) - statistics.median(direct)
        print(f"call.dial to dialing at the owner, ms: {shown(direct)}")
        print(f"POST /v1/dials to the dialing event, ms: {shown(served)}")
        print(f"the API adds {added:.2f} ms between the medians, placed {placed}")
        self.assertEqual(placed, TIMES)
        self.assertLessEqual(added, MOST_ADDED_MS)
        self.assertLessEqual(
            statistics.quantiles(served, n=20)[-1] - statistics.median(direct),
            MOST_ADDED_MS,
        )


del Service

if __name__ == "__main__":
    unittest.main()
