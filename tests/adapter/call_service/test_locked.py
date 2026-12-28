import asyncio
import contextlib
import os
import sqlite3
import threading
import time
import unittest
from itertools import pairwise
from types import MappingProxyType

from aiohttp import ClientWebSocketResponse
from bench import DIALS, NUMBER, error
from continuity import Talking

from puppetroid.adapter.call_service.store import NAME

LOCKED_S = float(os.environ.get("LOCKED_S", "1.5"))
LONGEST_S = 0.5


class Locked(Talking):
    config = DIALS
    takers = frozenset({"second"})
    dialers = MappingProxyType({"first": "listed"})

    def locks(self) -> None:
        taken = threading.Event()

        def hold() -> None:
            path = self.state / NAME
            with contextlib.closing(sqlite3.connect(path, autocommit=True)) as other:
                other.execute("BEGIN IMMEDIATE")
                taken.set()
                time.sleep(LOCKED_S)
                other.execute("COMMIT")

        locking = threading.Thread(target=hold)
        locking.start()
        self.addCleanup(locking.join)
        taken.wait()

    async def test_a_store_that_another_locks_stops_no_audio(self):
        async def take() -> ClientWebSocketResponse:
            self.locks()
            return await self.second.take()

        record = await self.handed_over([self.first.talk, take], LOCKED_S + 0.5)
        came = sorted(at for turn in record.turns for at, _ in turn.came)
        longest = max(after - before for before, after in pairwise(came))
        print(
            f"locked for {LOCKED_S} s, the longest pause of the audio: {longest:.3f} s"
        )
        self.assertLess(longest, LONGEST_S)
        self.assertGreater(came[-1] - came[0], LOCKED_S)
        self.assertEqual((record.phone.strange, record.clients.strange), (0, 0))
        (past,) = self.past()
        self.assertEqual((past.client, past.why), ("first", "taken"))

    async def test_a_dial_waits_for_a_locked_store_and_nothing_else_does(self):
        phone, _ = await self.started()
        now = asyncio.get_running_loop().time
        self.locks()
        begun = now()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        again = asyncio.create_task(self.first.dial(NUMBER))
        longest = 0.0
        while now() - begun < LOCKED_S - 0.2:
            asked = now()
            self.assertEqual(await self.second.calls(), [])
            longest = max(longest, now() - asked)
            await asyncio.sleep(0.02)
        print(f"locked for {LOCKED_S} s, the longest answer: {longest:.3f} s")
        self.assertLess(longest, LONGEST_S)
        self.assertFalse(placing.done())
        self.assertEqual(await self.first.dial(NUMBER, "another"), (409, error("busy")))
        status, waits = await self.first.get("/v1/dials?client_key=dial-key")
        self.assertEqual((status, waits["state"], waits["call"]), (200, "sent", None))
        self.assertEqual(await self.first.dialed(waits["id"]), (200, waits))
        for path in ("?client_key=dial-key", f"/{waits['id']}"):
            self.assertEqual((await self.second.get(f"/v1/dials{path}"))[0], 404)
        sent = await phone.receive()
        assert sent is not None
        self.assertGreaterEqual(now() - begun, LOCKED_S - 0.1)
        self.assertEqual((sent["type"], sent["number"]), ("dial", NUMBER))
        phone.send(type="result", id=sent["id"], outcome="failed", reason="x")
        status, dial = await placing
        self.assertEqual(
            (status, dial["id"], dial["state"]), (200, sent["request"], "failed")
        )
        self.assertEqual(await again, (200, dial))


del Talking

if __name__ == "__main__":
    unittest.main()
