import asyncio
import json
import unittest
from typing import Any

from fakecompanion import Adapter
from fakescreen import DUMP, NOTES, PACKAGE
from test_lease import OnePhone, config

from puppetroid.socket import MAX_STDIN

OPERATED = json.loads(config()) | {"operators": ["alice"]}
TAP = {"selector": {"text": "우유"}}
SCRIPT = 'd(text="우유").click()\nd.press("home")\n'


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
            [call for call in self.phone.calls if call[0] in ("am start", "click")],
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

    async def test_an_operator_may_ask_for_up_to_the_cli_lease_timeout(self):
        alice = await self.operator()
        self.assertIn("600 s", await self.error(alice, "lease.open", timeout=601))
        self.assertEqual(await alice.call("lease.open", timeout=600), {"timeout": 600})
        [opened] = self.recorded.records("lease")
        self.assertEqual(opened["timeout"], 600)

    async def test_an_adapter_still_gets_at_most_the_lease_timeout(self):
        adapter = await self.adapter()
        self.assertIn("60 s", await self.error(adapter, "lease.open", timeout=61))
        self.assertEqual(await adapter.call("lease.open", timeout=60), {"timeout": 60})

    async def test_an_adapter_names_no_device(self):
        adapter = await self.adapter()
        self.assertIn("CLI", await self.error(adapter, "lease.open", device="phone"))
        await adapter.call("lease.open")


class Script(Operated):
    async def test_a_lease_with_a_script_is_a_maintenance_record_that_it_names(self):
        alice = await self.operator()
        opened = await alice.call("lease.open", script=SCRIPT)
        [record] = self.recorded.records("maintenance")
        self.assertEqual(opened, {"timeout": 60, "record": record["id"]})
        self.assertEqual(
            {name: record.get(name) for name in ("peer", "device", "op", "result")},
            {
                "peer": f"cli:{self.users.uids['alice']}",
                "device": "phone",
                "op": "lease.open",
                "result": "ok",
            },
        )
        self.assertEqual(
            record["args"], self.recorded.args("lease.open", script=SCRIPT)
        )

    async def test_an_op_of_the_run_carries_the_ref_that_names_the_record(self):
        alice = await self.operator()
        opened = await alice.call("lease.open", script=SCRIPT)
        ref = f"run:{opened['record']}"
        await alice.connection.call("input.tap", ref=ref, **TAP)
        await alice.connection.call("lease.close", ref=ref)
        self.assertEqual(
            [(r["op"], r["ref"]) for r in self.recorded.records("op")],
            [("input.tap", ref), ("lease.close", ref)],
        )

    async def test_a_lease_without_a_script_is_an_op_record_and_names_none(self):
        alice = await self.operator()
        self.assertEqual(await alice.call("lease.open"), {"timeout": 60})
        self.assertEqual(self.recorded.records("maintenance"), [])
        self.assertEqual([r["op"] for r in self.recorded.records("op")], ["lease.open"])

    async def test_a_refused_lease_still_records_its_script(self):
        await self.leased()
        alice = await self.operator()
        refused = await self.error(alice, "lease.open", script=SCRIPT, wait=0)
        [record] = self.recorded.records("maintenance")
        self.assertEqual(
            record["args"], self.recorded.args("lease.open", script=SCRIPT, wait=0)
        )
        self.assertEqual(record["result"], f"error: {refused}")

    async def test_a_script_up_to_16_kib_is_taken_and_more_is_refused(self):
        alice = await self.operator()
        whole = "#" * MAX_STDIN
        self.assertIn(
            f"{MAX_STDIN} bytes",
            await self.error(alice, "lease.open", script=whole + "#"),
        )
        self.assertIn("text", await self.error(alice, "lease.open", script=["d"]))
        self.assertEqual(self.leases(), [])
        await alice.call("lease.open", script=whole)

    async def test_an_adapter_names_no_script(self):
        adapter = await self.adapter()
        self.assertIn("CLI", await self.error(adapter, "lease.open", script=SCRIPT))
        self.assertEqual(self.leases(), [])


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
