import asyncio
from unittest import mock

from test_phone_ops import Ops
from test_sms_ops import OwnerSocket

from puppetroid import companion


class Leases(Ops):
    async def test_a_lease_is_recorded_when_it_opens_and_when_it_ends(self):
        adapter = await self.adapter()
        await adapter.call("lease.open", timeout=30)
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(
            [
                {k: r.get(k) for k in ("peer", "device", "event", "timeout", "why")}
                for r in self.recorded.records("lease")
            ],
            [
                {
                    "peer": "adapter:test",
                    "device": "phone",
                    "event": "opened",
                    "timeout": 30,
                    "why": None,
                },
                {
                    "peer": "adapter:test",
                    "device": "phone",
                    "event": "ended",
                    "timeout": None,
                    "why": "the lease was closed",
                },
            ],
        )

    async def test_a_reconcile_run_is_recorded_at_its_start_and_its_end(self):
        runs = self.recorded.records("run")
        self.assertEqual(
            [(r["device"], r["event"], r.get("findings")) for r in runs],
            [("phone", "start", None), ("phone", "end", 0)],
        )
        self.assertIsInstance(runs[1]["ms"], int)


class Link(OwnerSocket):
    async def test_the_link_is_recorded_when_it_comes_up_and_when_it_closes(self):
        phone = await self.up()
        phone.close()
        await self.until_recorded("link", 2)
        self.assertEqual(
            [
                (r["device"], r["event"], r.get("session"), r.get("why"))
                for r in self.recorded.records("link")
            ],
            [
                ("phone", "up", "s1", None),
                ("phone", "closed", None, "the companion closed the link"),
            ],
        )

    async def test_a_link_that_the_owner_stops_is_recorded_as_closed_by_it(self):
        await self.up()
        self.owner.on_devices({})
        await self.until_recorded("link", 2)
        closed = self.recorded.records("link")[1]
        self.assertEqual(closed["why"], "the owner closed the link")

    async def test_a_silent_companion_is_recorded_as_closed_by_its_silence(self):
        with mock.patch.object(companion, "SILENCE", 0.2):
            phone = await self.up()
            await self.until_recorded("link", 2)
            phone.close()
        closed = self.recorded.records("link")[1]
        self.assertEqual(
            (closed["event"], closed["why"]),
            ("closed", "no line from the companion in 0.2 s"),
        )

    async def until_recorded(self, kind: str, count: int) -> None:
        async with asyncio.timeout(5):
            while len(self.recorded.records(kind)) < count:
                await asyncio.sleep(0.01)
