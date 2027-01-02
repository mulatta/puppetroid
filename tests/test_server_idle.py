import asyncio
import json
import unittest
from typing import Any

from fakescreen import DUMP
from test_lease import PLUGGED
from test_seen import DECLARED, TAP, Seen


def warm(seconds: int, **device: Any) -> str:
    return json.dumps(
        DECLARED
        | {"devices": {"phone": {"holdIdle": 0, "serverIdle": seconds, **device}}}
    )


class ServerIdle(Seen):
    async def warmed(self, seconds: int = 10, **device: Any) -> None:
        self.config.write_text(warm(seconds, **device))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    async def test_ops_outside_a_lease_share_one_start(self):
        await self.warmed()
        agent = await self.agent()
        seen = await self.version(agent)
        await agent.call("input.tap", **TAP, seen=seen)
        await agent.call("input.tap", **TAP, seen=await self.version(agent))
        await self.owner.settle()
        self.assertEqual(self.phone.log.count("start"), 1)
        self.assertNotIn("stop", self.phone.log)

    async def test_another_party_uses_the_same_server(self):
        await self.warmed()
        agent = await self.agent()
        await self.version(agent)
        other = await self.adapter()
        await self.version(other)
        self.assertEqual(self.phone.log.count("start"), 1)
        self.assertNotIn("stop", self.phone.log)

    async def test_without_it_each_op_starts_and_stops_its_server(self):
        await self.warmed(0)
        agent = await self.agent()
        await self.version(agent)
        await self.version(agent)
        await self.owner.settle()
        self.assertEqual(self.phone.log.count("start"), 2)
        self.assertEqual(self.phone.log.count("stop"), 2)
        self.assertEqual(self.phone.log[-1], "stop")

    async def test_the_server_stops_once_it_was_idle_that_long(self):
        await self.warmed(1)
        agent = await self.agent()
        await self.version(agent)
        await asyncio.sleep(0.5)
        self.assertNotIn("stop", self.phone.log)
        await self.until(lambda: "stop" in self.phone.log)
        await self.owner.settle()
        self.assertEqual(self.phone.log[-1], "stop")
        [record] = self.recorded.records("server")
        self.assertEqual(
            (record["device"], record["event"], record["why"]),
            ("phone", "stopped", "idle"),
        )

    async def test_the_audit_says_that_a_stop_failed(self):
        await self.warmed(1)
        agent = await self.agent()
        await self.version(agent)
        self.phone.fails.add("stop")
        await self.until(lambda: len(self.recorded.records("server")) == 2)
        self.assertEqual(
            [(r["event"], r["why"]) for r in self.recorded.records("server")],
            [("stopped", "idle"), ("failed", "idle")],
        )
        self.phone.fails.clear()

    async def test_each_op_counts_the_idle_time_anew(self):
        await self.warmed(1)
        agent = await self.agent()
        await self.version(agent)
        await asyncio.sleep(0.6)
        await self.version(agent)
        await asyncio.sleep(0.6)
        self.assertNotIn("stop", self.phone.log)
        await self.until(lambda: "stop" in self.phone.log)

    async def test_no_stop_runs_during_an_op_that_outlasts_the_idle_time(self):
        await self.warmed(1)
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await asyncio.sleep(1.3)
        self.assertNotIn("stop", self.phone.log)
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        await asyncio.sleep(0.3)
        self.assertNotIn("stop", self.phone.log)
        await self.until(lambda: "stop" in self.phone.log)
        self.assertEqual(self.phone.log[-2:], ["click ended", "stop"])

    async def test_a_server_whose_call_got_no_answer_is_stopped_at_once(self):
        await self.warmed()
        agent = await self.agent()
        seen = await self.version(agent)
        self.phone.fails.add("click")
        response = await agent.call("input.tap", **TAP, seen=seen)
        self.assertEqual(response["outcome"], "unknown")
        await self.owner.settle()
        self.assertEqual(self.phone.log[-2:], ["click", "stop"])
        self.phone.fails.clear()
        await self.version(agent)
        self.assertEqual(self.phone.log.count("start"), 2)

    async def test_a_lease_does_not_use_a_warm_server(self):
        await self.warmed()
        agent = await self.agent()
        await self.version(agent)
        holder = await self.leased()
        await self.version(holder)
        started = [i for i, step in enumerate(self.phone.log) if step == "start"]
        self.assertEqual(len(started), 2)
        self.assertIn("stop", self.phone.log[started[0] : started[1]])
        await holder.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log[-1], "stop")

    async def test_a_lease_that_runs_no_op_stops_a_warm_server_at_its_end(self):
        await self.warmed()
        agent = await self.agent()
        await self.version(agent)
        holder = await self.leased()
        await holder.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log[-1], "stop")
        self.assertEqual(self.phone.log.count("start"), 1)

    async def test_a_reconcile_run_stops_a_warm_server_first(self):
        await self.warmed()
        agent = await self.agent()
        await self.version(agent)
        self.phone.log.clear()
        self.owner.request("phone", "interval")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["stop", "reconcile"])

    async def test_the_owner_stops_a_warm_server_when_it_stops(self):
        await self.warmed()
        agent = await self.agent()
        await self.version(agent)
        await self.owner.stop()
        self.assertEqual(self.phone.log[-1], "stop")
        [record] = self.recorded.records("server")
        self.assertEqual(record["why"], "stopping")

    async def test_it_stops_the_server_of_a_phone_that_left_the_config(self):
        for runs in (False, True):
            with self.subTest(runs=runs):
                await self.asyncSetUp()
                await self.warmed()
                agent = await self.agent()
                await self.version(agent)
                if runs:
                    self.phone.hold(DUMP)
                    self.start(agent, "screen.read")
                    await self.until(lambda: self.phone.log.count(DUMP) == 2)
                self.config.write_text(json.dumps({"version": 1, "devices": {}}))
                self.assertTrue(self.owner.load(), self.owner.config_error)
                stopping = asyncio.create_task(self.owner.stop())
                await asyncio.sleep(0.05)
                self.phone.release()
                await stopping
                self.assertEqual(self.phone.log[-1], "stop")

    async def test_it_leaves_a_phone_alone_that_came_back_without_a_declaration(self):
        await self.warmed()
        self.owner.on_devices({})
        self.config.write_text(json.dumps({"version": 1, "devices": {}}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.owner.on_devices(PLUGGED)
        self.phone.log.clear()
        await self.owner.stop()
        self.assertEqual(self.phone.log, [])

    async def test_it_leaves_a_phone_alone_that_was_away_after_its_declaration_went(
        self,
    ):
        await self.warmed(0)
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.call("screen.read")
        self.config.write_text(
            json.dumps({"version": 1, "devices": {}, "operators": ["alice"]})
        )
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        self.phone.log.clear()
        await self.owner.stop()
        self.assertEqual(self.phone.log, [])


if __name__ == "__main__":
    unittest.main()
