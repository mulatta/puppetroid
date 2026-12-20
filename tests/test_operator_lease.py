import asyncio
import json
import unittest
from typing import Any

from fakecompanion import Adapter
from fakescreen import DUMP, NOTES, PACKAGE
from test_lease import OnePhone, config

OPERATED = json.loads(config()) | {"operators": ["alice"]}
TAP = {"selector": {"text": "우유"}}


class Operated(OnePhone):
    declared: dict[str, Any] = OPERATED

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["alice"] = self.users.stranger
        self.users.uids["bob"] = self.users.stranger + 1
        self.config.write_text(json.dumps(self.declared))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers = {DUMP: NOTES, "click": True}

    async def operator(self) -> Adapter:
        self.users.connect_as("alice")
        operator = await Adapter.connect(self.socket)
        self.addAsyncCleanup(operator.close)
        return operator

    async def adapter(self) -> Adapter:
        self.users.connect_as("test")
        return await super().adapter()

    def leases(self) -> list[dict[str, Any]]:
        return [
            {name: record.get(name) for name in ("peer", "device", "event", "why")}
            for record in self.recorded.records("lease")
        ]


class Lease(Operated):
    async def test_an_operator_writes_inside_a_lease_and_the_phone_is_restored(self):
        alice = await self.operator()
        await alice.call("lease.open")
        self.assertEqual(
            await alice.call("app.start", package=PACKAGE), {"outcome": "done"}
        )
        self.assertEqual(await alice.call("input.tap", **TAP), {"outcome": "done"})
        await alice.call("lease.close")
        await self.owner.settle()
        self.assertEqual(
            [self.phone.calls[0], self.phone.calls[-1]],
            [("am start", [PACKAGE]), ("click", [120, 80, 100])],
        )
        self.assertEqual(self.phone.log[-2:], ["stop", "home"])

    async def test_the_records_name_the_operator_and_the_device(self):
        alice = await self.operator()
        await alice.call("lease.open", device="phone")
        await alice.call("input.tap", **TAP)
        await alice.call("lease.close")
        await self.owner.settle()
        who = f"cli:{self.users.uids['alice']}"
        self.assertEqual(
            self.leases(),
            [
                {"peer": who, "device": "phone", "event": "opened", "why": None},
                {
                    "peer": who,
                    "device": "phone",
                    "event": "ended",
                    "why": "the lease was closed",
                },
            ],
        )
        ops = self.recorded.records("op")
        self.assertEqual(
            [(r["peer"], r.get("device"), r["op"], r["result"]) for r in ops],
            [
                (who, "phone", "lease.open", "ok"),
                (who, "phone", "input.tap", "done"),
                (who, "phone", "lease.close", "ok"),
            ],
        )

    async def test_an_op_of_an_operator_needs_a_lease(self):
        alice = await self.operator()
        self.assertIn("lease.open", await self.error(alice, "input.tap", **TAP))
        self.assertEqual(self.phone.log, [])

    async def test_a_lease_of_an_operator_ends_with_its_connection(self):
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.close()
        adapter = await self.adapter()
        await adapter.call("lease.open", wait=5)
        self.assertEqual(self.leases()[1]["why"], "the connection closed")

    async def test_an_operator_who_left_the_config_loses_the_lease(self):
        alice = await self.operator()
        await alice.call("lease.open")
        self.config.write_text(config())
        self.owner.load()
        await self.owner.settle()
        ended = self.leases()[1]
        self.assertEqual(ended["event"], "ended")
        self.assertIn("operator", ended["why"])
        adapter = await self.adapter()
        await adapter.call("lease.open", wait=5)

    async def test_an_unknown_device_is_refused(self):
        alice = await self.operator()
        self.assertIn(
            "'tablet' is not declared",
            await self.error(alice, "lease.open", device="tablet"),
        )

    async def test_an_adapter_names_no_device(self):
        adapter = await self.adapter()
        self.assertIn("CLI", await self.error(adapter, "lease.open", device="phone"))
        await adapter.call("lease.open")


class Turn(Operated):
    async def test_an_operator_waits_behind_an_adapter_that_holds_the_turn(self):
        adapter = await self.leased()
        alice = await self.operator()
        opening = self.start(alice, "lease.open")
        await asyncio.sleep(0.2)
        self.assertFalse(opening.done())
        await adapter.call("lease.close")
        self.assertTrue((await asyncio.wait_for(opening, 5))["ok"])

    async def test_an_adapter_waits_behind_an_operator_who_holds_the_turn(self):
        alice = await self.operator()
        await alice.call("lease.open")
        adapter = await self.adapter()
        opening = self.start(adapter, "lease.open")
        await asyncio.sleep(0.2)
        self.assertFalse(opening.done())
        await alice.call("lease.close")
        self.assertTrue((await asyncio.wait_for(opening, 5))["ok"])

    async def test_the_turn_goes_in_the_order_asked_whoever_asks(self):
        holder = await self.leased()
        peers, asked = [], []
        for connect in (self.adapter, self.operator, self.adapter):
            peers.append(await connect())
            asked.append(self.start(peers[-1], "lease.open"))
            await asyncio.sleep(0.05)
        for turn, held in enumerate([holder, *peers[:-1]]):
            await held.call("lease.close")
            self.assertTrue((await asyncio.wait_for(asked[turn], 5))["ok"])
            await asyncio.sleep(0.05)
            self.assertEqual(
                [opening.done() for opening in asked],
                [place <= turn for place in range(len(asked))],
            )

    async def test_an_operator_who_will_not_wait_is_refused_at_once(self):
        await self.leased()
        alice = await self.operator()
        self.assertIn("not free", await self.error(alice, "lease.open", wait=0))


class SeveralDevices(Operated):
    declared = OPERATED | {"devices": {"phone": {"idleScreen": "home"}, "tablet": {}}}

    async def test_without_a_device_the_owner_names_its_devices(self):
        alice = await self.operator()
        self.assertIn("phone, tablet", await self.error(alice, "lease.open"))

    async def test_a_lease_holds_the_turn_of_the_device_it_names(self):
        alice = await self.operator()
        await alice.call("lease.open", device="tablet")
        adapter = await self.adapter()
        await adapter.call("lease.open", wait=0)


if __name__ == "__main__":
    unittest.main()
