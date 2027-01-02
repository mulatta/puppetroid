import asyncio
import json
import subprocess
import time
import unittest
from typing import Any

from fakecompanion import Adapter
from fakescreen import DUMP
from test_lease import PLUGGED
from test_seen import DECLARED, TAP, Seen

IN_USE = {
    "ok": False,
    "error": "another party uses the screen",
    "reason": "screen_in_use",
}
ADAPTERS: dict[str, Any] = json.loads(json.dumps(DECLARED["adapters"]))
LISTED = {"device": "phone", "user": "agent", "apps": ["org.example.notes"]}


class Holding(Seen):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare()

    def declare(self, **device: Any) -> None:
        self.write({"devices": {"phone": {"holdIdle": 30, **device}}})

    def write(self, change: dict[str, Any]) -> None:
        self.config.write_text(json.dumps(DECLARED | change))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    async def reading(self) -> tuple[Adapter, int]:
        agent = await self.agent()
        seen = await self.version(agent)
        await self.owner.settle()
        self.phone.log.clear()
        return agent, seen

    def run_asked(self) -> None:
        self.owner.request("phone", "interval")

    def ran(self) -> bool:
        return "reconcile" in self.phone.log

    async def waits(self, *tasks: asyncio.Task[Any]) -> None:
        await asyncio.sleep(0.1)
        self.assertFalse(any(task.done() for task in tasks))

    def holds(self) -> list[tuple[Any, ...]]:
        return [
            (record["peer"], record["device"], record["event"], record.get("why"))
            for record in self.recorded.records("hold")
        ]


class Hold(Holding):
    async def test_a_run_waits_between_two_ops_of_an_agent_until_it_is_done(self):
        agent, seen = await self.reading()
        self.run_asked()
        await asyncio.sleep(0.1)
        self.assertFalse(self.ran())
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen), {"outcome": "done"}
        )
        self.assertFalse(self.ran())
        self.assertEqual(await agent.call("screen.done"), {})
        await self.until(self.ran)

    async def test_other_parties_wait_for_a_hold(self):
        self.owner.shell = lambda name, argv, stdin: subprocess.CompletedProcess(
            argv, 0, "", ""
        )
        agent, seen = await self.reading()
        reads = self.start(await self.adapter(), "screen.read")
        opens = self.start(await self.adapter(), "lease.open")
        shell = self.start(await self.operator(), "device.shell", argv=["true"])
        await self.waits(reads, opens, shell)
        await agent.call("input.tap", **TAP, seen=seen)
        await self.waits(reads, opens, shell)
        await agent.call("screen.done")
        self.assertTrue((await reads)["ok"])
        await self.waits(shell)

    async def test_it_ends_that_long_after_the_end_of_its_last_op(self):
        self.declare(holdIdle=1)
        agent, _ = await self.reading()
        self.run_asked()
        await asyncio.sleep(0.6)
        await self.version(agent)
        await asyncio.sleep(0.6)
        self.assertFalse(self.ran())
        await self.until(self.ran)

    async def test_an_op_that_runs_does_not_count_toward_that_time(self):
        self.declare(holdIdle=1)
        agent, seen = await self.reading()
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        self.run_asked()
        await asyncio.sleep(1.3)
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        await asyncio.sleep(0.3)
        self.assertFalse(self.ran())
        await self.until(self.ran)

    async def test_an_op_that_waits_for_the_stop_of_an_abandoned_call_keeps_it(self):
        self.declare(holdIdle=1)
        agent, seen = await self.reading()
        self.phone.fails.add("click")
        self.phone.hold("stop")
        tapped = await agent.call("input.tap", **TAP, seen=seen)
        self.assertEqual(tapped["outcome"], "unknown")
        self.run_asked()
        again = self.start(agent, "screen.read")
        await asyncio.sleep(1.2)
        self.phone.release()
        self.assertTrue((await again)["ok"])
        self.assertFalse(self.ran())

    async def test_it_ends_after_its_longest_time_although_its_ops_go_on(self):
        self.declare(holdTimeout=1)
        agent, _ = await self.reading()
        self.run_asked()
        started = time.monotonic()
        while not self.ran():
            self.assertLess(time.monotonic() - started, 5)
            await self.version(agent)
        self.assertGreater(time.monotonic() - started, 0.9)

    async def test_who_waited_goes_before_an_op_asked_for_in_the_hold(self):
        self.declare(holdTimeout=1)
        agent, seen = await self.reading()
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: "click" in self.phone.log)
        read = self.start(agent, "screen.read")
        await asyncio.sleep(0.05)
        self.run_asked()
        await asyncio.sleep(1.1)
        self.reconciling.clear()
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        await self.until(self.ran)
        await self.waits(read)
        self.reconciling.set()
        self.assertTrue((await read)["ok"])

    async def test_a_lease_of_the_cli_passes_it_and_ends_it(self):
        agent, seen = await self.reading()
        opens = self.start(await self.adapter(), "lease.open")
        await self.waits(opens)
        alice = await self.operator()
        await alice.call("lease.open", wait=0)
        await alice.call("input.key", key="back")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await alice.call("lease.close")
        self.assertTrue((await opens)["ok"])
        await self.waits(tap)

    async def test_a_write_after_a_lease_of_the_cli_is_stale(self):
        agent, seen = await self.reading()
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.call("input.key", key="back")
        await alice.call("lease.close")
        tapped = await agent.call("input.tap", **TAP, seen=seen)
        self.assertEqual(tapped["reason"], "stale")

    async def test_a_lease_of_the_cli_waits_for_the_op_that_runs_and_no_other(self):
        agent, seen = await self.reading()
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: "click" in self.phone.log)
        read = self.start(agent, "screen.read")
        await asyncio.sleep(0.05)
        opens = self.start(await self.operator(), "lease.open")
        await self.waits(tap, read, opens)
        self.phone.release()
        self.assertTrue((await opens)["ok"])
        await self.waits(read)

    async def test_its_adapters_own_lease_opens_at_once(self):
        agent, _ = await self.reading()
        await agent.call("lease.open", wait=0)
        await agent.call("input.key", key="back")

    async def test_it_ends_when_the_last_connection_of_its_adapter_closes(self):
        agent, _ = await self.reading()
        other = await self.agent()
        self.run_asked()
        await agent.close()
        await asyncio.sleep(0.1)
        self.assertFalse(self.ran())
        await other.close()
        await self.until(self.ran)

    async def test_it_ends_when_a_reload_takes_the_screen_from_its_adapter(self):
        for agent in ({"device": "phone", "user": "agent"}, None):
            with self.subTest(agent=agent):
                self.declare()
                await self.reading()
                self.run_asked()
                adapters = dict(ADAPTERS)
                del adapters["agent"]
                if agent is not None:
                    adapters["agent"] = agent
                self.write({"adapters": adapters})
                await self.until(self.ran)
                await self.owner.settle()

    async def test_a_reload_that_leaves_its_adapter_the_screen_keeps_it(self):
        await self.reading()
        self.run_asked()
        self.write({"adapters": ADAPTERS | {"agent": LISTED}})
        await asyncio.sleep(0.1)
        self.assertFalse(self.ran())

    async def test_done_without_a_hold_is_no_error_and_ends_no_others_hold(self):
        agent, _ = await self.reading()
        other = await self.adapter()
        self.assertEqual(await other.call("screen.done"), {})
        self.run_asked()
        await asyncio.sleep(0.1)
        self.assertFalse(self.ran())
        for _ in range(2):
            self.assertEqual(await agent.call("screen.done"), {})
        await self.until(self.ran)

    async def test_a_hold_idle_of_0_ends_it_with_each_op(self):
        self.declare(holdIdle=0)
        await self.reading()
        other = await self.adapter()
        await other.call("lease.open", wait=1)

    async def test_the_audit_says_when_it_began_and_why_it_ended(self):
        self.declare(holdIdle=1)
        agent, _ = await self.reading()
        await self.version(agent)
        await agent.call("screen.done")
        await self.version(agent)
        await self.until(lambda: len(self.holds()) == 4)
        await self.version(agent)
        await (await self.operator()).call("lease.open")
        await agent.close()
        who = "adapter:agent", "phone"
        self.assertEqual(
            self.holds(),
            [
                (*who, "began", None),
                (*who, "ended", "done"),
                (*who, "began", None),
                (*who, "ended", "idle"),
                (*who, "began", None),
                (*who, "ended", "lease"),
            ],
        )

    async def test_the_audit_tells_its_longest_time_and_a_gone_adapter(self):
        self.declare(holdTimeout=1)
        agent, _ = await self.reading()
        await self.until(lambda: len(self.holds()) == 2)
        await self.version(agent)
        await agent.close()
        await self.until(lambda: len(self.holds()) == 4)
        self.assertEqual(
            [why for _, _, event, why in self.holds() if event == "ended"],
            ["timeout", "gone"],
        )


class Server(Holding):
    def starts_and_stops(self) -> list[str]:
        return [step for step in self.phone.log if step in ("start", "stop")]

    def stops(self) -> list[tuple[Any, ...]]:
        return [
            (record["device"], record["event"], record["why"])
            for record in self.recorded.records("server")
        ]

    async def test_the_ops_of_a_hold_share_one_start(self):
        agent = await self.agent()
        seen = await self.version(agent)
        await agent.call("input.tap", **TAP, seen=seen)
        await self.version(agent)
        await self.owner.settle()
        self.assertEqual(self.starts_and_stops(), ["start"])

    async def test_each_end_of_a_hold_but_a_lease_stops_it_at_once(self):
        adapters = dict(ADAPTERS)
        del adapters["agent"]

        async def waits(agent: Adapter) -> None:
            pass

        async def done(agent: Adapter) -> None:
            await agent.call("screen.done")

        async def unregistered(agent: Adapter) -> None:
            self.write({"adapters": adapters})

        ends = {
            "done": (done, {}),
            "idle": (waits, {"holdIdle": 1}),
            "timeout": (waits, {"holdTimeout": 1}),
            "gone": (Adapter.close, {}),
            "unregistered": (unregistered, {}),
        }
        for why, (end, device) in ends.items():
            with self.subTest(why=why):
                self.declare(**device)
                agent, _ = await self.reading()
                self.assertEqual(self.starts_and_stops(), [])
                before = len(self.stops())
                await end(agent)
                await self.until(lambda: self.starts_and_stops() == ["stop"])
                await self.owner.settle()
                self.assertEqual(self.holds()[-1][2:], ("ended", why))
                self.assertEqual(self.stops()[before:], [("phone", "stopped", "idle")])
                await agent.close()

    async def test_a_lease_that_ends_a_hold_stops_it_before_its_first_op(self):
        await self.reading()
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.call("input.key", key="back")
        self.assertEqual(self.holds()[-1][2:], ("ended", "lease"))
        self.assertEqual(self.starts_and_stops(), ["stop", "start"])

    async def test_a_lease_that_ends_a_hold_and_runs_no_op_stops_it_at_its_end(self):
        await self.reading()
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.starts_and_stops(), ["stop"])

    async def test_it_is_gone_before_the_next_party_writes(self):
        self.owner.shell = lambda name, argv, stdin: (
            self.phone.write("shell") or subprocess.CompletedProcess(argv, 0, "", "")
        )

        async def shell() -> None:
            await (await self.operator()).call("device.shell", argv=["true"])

        async def read() -> None:
            await self.version(await self.adapter())

        async def run() -> None:
            self.run_asked()
            await self.until(self.ran)

        parties = {
            run: ["stop", "reconcile"],
            shell: ["stop", "shell"],
            read: ["stop", "start", DUMP],
        }
        for party, steps in parties.items():
            with self.subTest(party=party.__name__):
                agent, _ = await self.reading()
                asks = asyncio.create_task(party())
                await self.waits(asks)
                await agent.call("screen.done")
                await asks
                self.assertEqual(self.phone.log[: len(steps)], steps)
                await (await self.adapter()).call("screen.done")
                await self.owner.settle()

    async def test_an_op_that_outlasts_the_hold_ends_before_the_stop(self):
        self.declare(holdTimeout=1)
        agent, seen = await self.reading()
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: len(self.holds()) == 2)
        self.assertEqual(self.starts_and_stops(), [])
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        await self.owner.settle()
        self.assertEqual(self.phone.log[-2:], ["click ended", "stop"])

    async def test_it_stays_in_a_hold_past_its_idle_time_and_stops_with_the_hold(self):
        self.declare(serverIdle=1)
        agent, _ = await self.reading()
        await asyncio.sleep(1.2)
        self.assertEqual(self.starts_and_stops(), [])
        await agent.call("screen.done")
        await self.owner.settle()
        self.assertEqual(self.starts_and_stops(), ["stop"])

    async def test_it_stays_after_a_hold_for_the_rest_of_its_idle_time(self):
        self.declare(serverIdle=1)
        agent, _ = await self.reading()
        await agent.call("screen.done")
        await self.version(await self.adapter())
        self.assertEqual(self.starts_and_stops(), [])

    async def test_an_owner_that_stops_in_a_hold_stops_it(self):
        await self.reading()
        await self.owner.stop()
        self.assertEqual(self.starts_and_stops(), ["stop"])
        self.assertEqual(self.stops(), [("phone", "stopped", "stopping")])

    async def test_an_owner_that_stops_during_an_op_stops_it_after_the_op(self):
        agent, seen = await self.reading()
        self.phone.hold("click")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: "click" in self.phone.log)
        stopping = asyncio.create_task(self.owner.stop())
        await self.waits(stopping)
        self.phone.release()
        await stopping
        self.assertTrue((await tap)["ok"])
        self.assertEqual(self.phone.log[-2:], ["click ended", "stop"])
        self.assertEqual(self.stops(), [("phone", "stopped", "stopping")])

    async def test_a_phone_that_was_away_in_a_hold_gets_a_new_one(self):
        agent, _ = await self.reading()
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        await self.version(agent)
        self.assertEqual(self.phone.log, ["stop", "start", DUMP])


class InUse(Holding):
    async def asks(self, **args: Any) -> asyncio.Task[dict[str, Any]]:
        self.asker = await self.adapter()
        return self.start(self.asker, "lease.open", unless_in_use=True, **args)

    async def refused(self) -> None:
        self.assertEqual(await asyncio.wait_for(await self.asks(), 1), IN_USE)

    async def test_a_hold_refuses_the_lease_at_once(self):
        agent, seen = await self.reading()
        await self.refused()
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen), {"outcome": "done"}
        )
        await agent.call("screen.done")
        await self.asker.call("lease.open", unless_in_use=True)

    async def test_an_op_of_an_agent_that_runs_refuses_it(self):
        agent = await self.agent()
        self.phone.hold(DUMP)
        read = self.start(agent, "screen.read")
        await self.until(lambda: DUMP in self.phone.log)
        await self.refused()
        self.phone.release()
        self.assertTrue((await read)["ok"])

    async def test_an_open_lease_of_another_party_refuses_it(self):
        for party in (self.operator, self.agent):
            with self.subTest(party=party.__name__):
                holder = await party()
                await holder.call("lease.open")
                await self.refused()
                await holder.call("lease.close")
                await self.owner.settle()

    async def test_the_audit_names_the_refusal_and_no_lease(self):
        await self.reading()
        await self.refused()
        [record] = [r for r in self.recorded.records() if r.get("op") == "lease.open"]
        self.assertEqual(
            (record["args"], record["result"]),
            ({"unless_in_use": True}, "error: another party uses the screen"),
        )
        self.assertEqual(self.recorded.records("lease"), [])

    async def test_it_waits_for_the_lease_of_its_own_adapter(self):
        holder = await self.leased()
        opens = await self.asks()
        await self.waits(opens)
        await holder.call("lease.close")
        self.assertTrue((await opens)["ok"])

    async def test_its_own_hold_does_not_refuse_it(self):
        asker = await self.adapter()
        await self.version(asker)
        await asker.call("lease.open", unless_in_use=True)

    async def test_it_waits_for_a_run(self):
        self.reconciling.clear()
        self.run_asked()
        await self.until(self.ran)
        opens = await self.asks()
        await self.waits(opens)
        self.reconciling.set()
        self.assertTrue((await opens)["ok"])

    async def test_it_waits_for_the_end_of_another_partys_lease(self):
        alice = await self.operator()
        await alice.call("lease.open")
        await alice.call("input.key", key="back")
        self.phone.hold("stop")
        await alice.call("lease.close")
        await self.until(lambda: self.phone.log[-1] == "stop")
        opens = await self.asks()
        await self.waits(opens)
        self.phone.release()
        self.assertTrue((await opens)["ok"])

    async def test_it_waits_for_a_shell_and_the_stop_of_a_warm_server(self):
        self.declare(serverIdle=1)
        agent, _ = await self.reading()
        await agent.call("screen.done")
        self.phone.hold("stop")
        await self.until(lambda: "stop" in self.phone.log)
        opens = await self.asks()
        await self.waits(opens)
        self.phone.release()
        self.assertTrue((await opens)["ok"])
        await self.asker.call("lease.close")

        self.phone.hold("shell")
        self.owner.shell = lambda name, argv, stdin: (
            self.phone.write("shell") or subprocess.CompletedProcess(argv, 0, "", "")
        )
        alice = await self.operator()
        shell = self.start(alice, "device.shell", argv=["true"])
        await self.until(lambda: "shell" in self.phone.log)
        opens = await self.asks()
        await self.waits(opens)
        self.phone.release()
        self.assertTrue((await shell)["ok"])
        self.assertTrue((await opens)["ok"])

    async def test_a_lease_that_waits_is_refused_when_the_screen_comes_into_use(self):
        for party, op in ((self.agent, "screen.read"), (self.operator, "lease.open")):
            with self.subTest(op=op):
                self.phone.log.clear()
                self.reconciling.clear()
                self.run_asked()
                await self.until(self.ran)
                first = await party()
                uses = self.start(first, op)
                await asyncio.sleep(0.05)
                opens = await self.asks()
                await self.waits(uses, opens)
                self.reconciling.set()
                self.assertEqual(await asyncio.wait_for(opens, 1), IN_USE)
                self.assertTrue((await uses)["ok"])
                await first.close()
                await self.owner.settle()

    async def test_a_lease_that_asked_first_goes_before_an_agent(self):
        self.reconciling.clear()
        self.run_asked()
        await self.until(self.ran)
        opens = await self.asks()
        await asyncio.sleep(0.05)
        read = self.start(await self.agent(), "screen.read")
        await self.waits(opens, read)
        self.reconciling.set()
        self.assertTrue((await opens)["ok"])

    async def test_a_wait_that_runs_out_has_no_reason(self):
        self.reconciling.clear()
        self.run_asked()
        await self.until(self.ran)
        refused = await (await self.asks(wait=0))
        self.assertEqual(
            refused,
            {"ok": False, "error": "the write turn was not free within 0 s"},
        )

    async def test_a_lease_without_the_argument_waits_for_a_hold(self):
        agent, _ = await self.reading()
        opens = self.start(await self.adapter(), "lease.open", unless_in_use=False)
        await self.waits(opens)
        await agent.call("screen.done")
        self.assertTrue((await opens)["ok"])


if __name__ == "__main__":
    unittest.main()
