import asyncio
import hashlib
import os
import statistics
import time
import unittest
from collections.abc import Mapping
from types import MappingProxyType

from bench import NUMBER, WAIT, Client, Events, FakeLink, Phone, Service

from puppetroid.adapter.call_service.recordings import Record

TICKS = int(os.environ.get("TICKS", "1000"))
ROUNDS = int(os.environ.get("ROUNDS", "5"))
TICK_S = 0.02
CHUNK = 640
MEDIAN_MS = 5
P99_MS = 20
MODES: Mapping[str, Record] = MappingProxyType(
    {"first": "off", "second": "sent", "third": "both"}
)


def noise(seed: int) -> bytes:
    return hashlib.shake_256(seed.to_bytes(4)).digest(CHUNK)


def shown(each: list[float]) -> str:
    cuts = statistics.quantiles(each, n=100)
    return (
        f"n {len(each)}, median {statistics.median(each):.2f}, p99 {cuts[-1]:.2f},"
        f" max {max(each):.2f}"
    )


class Recorded(Service):
    records = MODES

    async def up(self) -> Phone:
        phone = await super().up()
        beating = asyncio.create_task(self.beat(phone))
        self.addCleanup(beating.cancel)
        return phone

    async def beat(self, phone: Phone) -> None:
        while True:
            phone.send(type="pong")
            await asyncio.sleep(1)

    async def carried(
        self, phone: Phone, events: Events, link: FakeLink, client: Client, id: str
    ) -> tuple[list[float], list[float]]:
        phone.call(id, "ringing", NUMBER)
        await events.until("ringing")
        answering = asyncio.create_task(client.answer(id))
        request = await self.asked(phone, "answer", id)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual((await answering)[0], 200)
        phone.call(id, "active", NUMBER)
        await events.until("active")
        ws = await client.talk(id)
        await self.starts(link, ws)
        loop = asyncio.get_running_loop()
        delays, late = [], []
        begun = loop.time() + TICK_S
        for tick in range(TICKS):
            due = begun + tick * TICK_S
            await asyncio.sleep(max(0.0, due - loop.time()))
            late.append((loop.time() - due) * 1e3)
            await ws.send_bytes(noise(tick))
            heard = noise(TICKS + tick)
            sent = time.perf_counter()
            await link.exchange(heard)
            got = await asyncio.wait_for(ws.receive_bytes(), WAIT)
            delays.append((time.perf_counter() - sent) * 1e3)
            self.assertEqual(got, heard)
        phone.call(id, "ended", NUMBER, cause="remote", ms=9)
        await events.until("ended")
        await ws.close()
        await self.desk.rest()
        return delays, late

    async def test_recording_adds_no_delay_to_the_audio_of_a_call(self):
        link = await self.sounding()
        phone, events = await self.started()
        clients = {"off": self.first, "sent": self.second, "both": self.third}
        delays: dict[str, list[float]] = {mode: [] for mode in clients}
        late: dict[str, list[float]] = {mode: [] for mode in clients}
        medians: dict[str, list[float]] = {mode: [] for mode in clients}
        call = 0
        for _ in range(ROUNDS):
            for mode, client in clients.items():
                call += 1
                one, behind = await self.carried(
                    phone, events, link, client, f"c{call}"
                )
                delays[mode] += one
                late[mode] += behind
                medians[mode].append(statistics.median(one))
        assert self.recordings is not None
        rows = self.recordings.all()
        self.assertEqual(
            [(row.sides, row.state, row.frames) for row in rows],
            [
                ("sent", "closed", 1 + TICKS * CHUNK // 2),
                ("both", "closed", 1 + TICKS * CHUNK // 2),
            ]
            * ROUNDS,
        )
        for mode in clients:
            rounds = ", ".join(f"{median:.2f}" for median in medians[mode])
            print(f"{mode}: phone to client, ms: {shown(delays[mode])}")
            print(f"{mode}: medians of the rounds, ms: {rounds}")
            print(f"{mode}: tick behind its time, ms: {shown(late[mode])}")
        for each in (delays, late):
            base = each["off"]
            for mode in ("sent", "both"):
                added = statistics.median(each[mode]) - statistics.median(base)
                tail = (
                    statistics.quantiles(each[mode], n=100)[-1]
                    - statistics.quantiles(base, n=100)[-1]
                )
                self.assertLessEqual(added, MEDIAN_MS)
                self.assertLessEqual(tail, P99_MS)


del Service

if __name__ == "__main__":
    unittest.main()
