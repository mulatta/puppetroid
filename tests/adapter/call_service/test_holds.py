import asyncio
import unittest
from types import MappingProxyType

from bench import DIALS, NUMBER, RATE, WAIT, Phone, Timed
from fakecompanion import described

from puppetroid.adapter.call_service.holds import Holds, Past


class Kept(Timed):
    config = DIALS
    takers = frozenset({"second"})
    dialers = MappingProxyType({"first": "any"})

    def rows(self) -> list[tuple[str, str, str, str, str]]:
        return [
            (one.call, one.client, one.direction, one.began, one.why)
            for one in self.past()
        ]

    async def over(self, phone: Phone, why: str = "remote") -> None:
        phone.call("c7", "ended", NUMBER, cause=why, ms=9)
        await self.said("call c7 ended")

    async def test_each_hold_of_a_call_has_a_row_with_its_times_and_its_samples(self):
        phone, _, link, ws = await self.conversing()
        began = self.today
        await ws.send_bytes(b"\x01\x00" * RATE)
        await ws.send_json({"type": "mark", "name": "said"})
        await link.exchange(bytes(320))
        async with asyncio.timeout(WAIT):
            while not isinstance(await self.told(ws), bytes):
                pass
        self.assertEqual(self.past(), [])
        self.today += 36
        taken = await self.second.take()
        self.addAsyncCleanup(taken.close)
        self.assertEqual(await self.closing(ws), (4005, "taken"))
        (first,) = self.past()
        self.today += 24
        await self.over(phone)
        self.assertEqual(self.past()[0], first)
        _, second = self.past()
        self.assertEqual(
            (first.call, first.client, first.direction, first.began, first.why),
            ("c7", "first", "incoming", "answer", "taken"),
        )
        self.assertEqual((first.started, first.ended), (began, began + 36))
        self.assertGreaterEqual(first.samples_in, 161)
        self.assertEqual(first.samples_out, RATE)
        self.assertEqual(
            second,
            Past(
                "c7",
                "second",
                "incoming",
                "take",
                began + 36,
                began + 60,
                "remote",
                0,
                0,
            ),
        )

    async def test_an_answer_that_the_phone_refused_has_a_row(self):
        phone, _ = await self.ringing()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer", "failed")
        self.assertEqual((await answering)[0], 502)
        self.assertEqual(
            self.rows(), [("c7", "first", "incoming", "answer", "refused")]
        )
        await self.answered(phone, self.second)
        await self.over(phone, "link")
        self.assertEqual(
            self.rows(),
            [
                ("c7", "first", "incoming", "answer", "refused"),
                ("c7", "second", "incoming", "answer", "link"),
            ],
        )

    async def test_a_dial_has_a_row(self):
        phone, events = await self.started()
        placing = asyncio.create_task(self.first.dial(NUMBER))
        asked = await phone.receive()
        assert asked is not None
        phone.send(type="result", id=asked["id"], outcome="executed")
        for state, said in (
            ("dialing", {}),
            ("ended", {"cause": "remote", "ms": None}),
        ):
            marked = described("c9", state, NUMBER, dialed=True, **said)
            phone.send(type="call", **marked, request=asked["request"])
        await placing
        await events.until("ended")
        self.assertEqual(self.rows(), [("c9", "first", "outgoing", "dial", "remote")])

    async def test_a_call_that_no_client_held_has_none(self):
        phone, _ = await self.ringing()
        await self.over(phone)
        self.assertEqual(self.past(), [])

    async def test_a_service_that_stops_writes_the_hold_that_it_leaves(self):
        await self.held()
        await self.stop()
        self.assertEqual(self.rows(), [("c7", "first", "incoming", "answer", "owner")])

    async def test_a_crash_loses_only_the_hold_that_is_open(self):
        phone, _ = await self.held()
        await self.sounding()
        ws = await self.second.take()
        self.addAsyncCleanup(ws.close)
        await self.said("client second took call c7")
        kept = Holds(self.after_a_crash()).find()
        self.assertEqual([(one.client, one.why) for one in kept], [("first", "taken")])
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        await self.said("call c7 ended")

    async def test_a_row_that_the_disk_refuses_stops_no_call_and_is_written_later(self):
        phone, events = await self.held()
        self.fill_the_disk()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        self.assertEqual((await events.until("ended"))["why"], "remote")
        phone.call("c8", "ringing", NUMBER)
        await events.until("ringing", "c8")
        self.assertEqual(self.past(), [])
        await self.said("the disk did not take who held call c7")
        self.free_the_disk()
        self.comes_true(lambda: bool(Holds(self.store).find()))
        self.assertEqual(self.rows(), [("c7", "first", "incoming", "answer", "remote")])
        await self.said("the disk took who held call c7")


del Timed

if __name__ == "__main__":
    unittest.main()
