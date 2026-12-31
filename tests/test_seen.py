import asyncio
import json
import subprocess
import unittest
from typing import Any

from fakecompanion import Adapter
from fakescreen import DUMP, INFO, NOTES, PACKAGE, TOAST
from test_lease import PLUGGED, OnePhone

ROW = {"text": "우유"}
TAP = {"selector": ROW}
SEEN = (
    ("app.start", {"package": PACKAGE}),
    ("input.tap", TAP),
    ("input.text", {"selector": {"class": "android.widget.EditText"}, "text": "달걀"}),
    ("input.key", {"key": "back"}),
    ("input.swipe", {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50}),
)
DECLARED = {
    "version": 1,
    "devices": {"phone": {"holdIdle": 0}},
    "adapters": {
        name: {"device": "phone", "user": name, "requires": {"screen": True}}
        for name in ("test", "agent")
    },
    "operators": ["alice"],
}


class Seen(OnePhone):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["agent"] = self.users.stranger
        self.users.uids["alice"] = self.users.stranger + 1
        self.config.write_text(json.dumps(DECLARED))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers = {
            DUMP: NOTES,
            "click": True,
            "setText": True,
            "pressKeyCode": True,
            "swipe": True,
        }

    async def adapter(self) -> Adapter:
        self.users.connect_as("test")
        return await super().adapter()

    async def agent(self) -> Adapter:
        self.users.connect_as("agent")
        agent = await Adapter.connect(self.socket, "agent")
        self.addAsyncCleanup(agent.close)
        return agent

    async def operator(self) -> Adapter:
        self.users.connect_as("alice")
        operator = await Adapter.connect(self.socket)
        self.addAsyncCleanup(operator.close)
        return operator

    async def version(self, agent: Adapter) -> int:
        return (await agent.call("screen.read"))["version"]

    def clicks(self) -> list[tuple[str, list[Any]]]:
        return [call for call in self.phone.calls if call[0] == "click"]


class Count(Seen):
    async def test_a_read_and_a_wait_outside_a_lease_name_the_same_count(self):
        agent = await self.agent()
        read = await agent.call("screen.read")
        waited = await agent.call(
            "screen.wait", selector=ROW, until="present", timeout=0
        )
        self.assertIsInstance(read["version"], int)
        self.assertEqual(waited["version"], read["version"])
        self.assertTrue(waited["met"])

    async def test_info_and_toast_outside_a_lease_name_the_count_of_a_read(self):
        self.phone.answers |= {"deviceInfo": INFO, "getLastToast": TOAST}
        agent = await self.agent()
        seen = await self.version(agent)
        info = await agent.call("screen.info")
        toast = await agent.call("screen.toast")
        self.assertEqual((info["version"], toast["version"]), (seen, seen))
        self.assertEqual((info["package"], toast["text"]), (PACKAGE, TOAST))
        self.assertEqual(await self.version(agent), seen)

    async def test_each_write_of_a_lease_adds_one_and_its_reads_add_nothing(self):
        holder = await self.leased()
        first = await self.version(holder)
        self.assertEqual(await self.version(holder), first)
        await holder.call("input.tap", **TAP)
        await holder.call("input.key", key="back")
        self.assertEqual(await self.version(holder), first + 2)

    async def test_a_reconcile_run_and_a_shell_add_one_each(self):
        agent = await self.agent()
        before = await self.version(agent)
        self.owner.request("phone", "interval")
        await self.owner.settle()
        self.assertEqual(await self.version(agent), before + 1)
        self.owner.shell = lambda name, argv, stdin: subprocess.CompletedProcess(
            argv, 0, "", ""
        )
        alice = await self.operator()
        await alice.call("device.shell", argv=["true"])
        self.assertEqual(await self.version(agent), before + 2)

    async def test_a_restore_after_a_lease_adds_one(self):
        self.config.write_text(
            json.dumps(
                DECLARED | {"devices": {"phone": {"holdIdle": 0, "idleScreen": "home"}}}
            )
        )
        self.assertTrue(self.owner.load(), self.owner.config_error)
        agent = await self.agent()
        before = await self.version(agent)
        holder = await self.leased()
        await holder.call("lease.close")
        await self.owner.settle()
        self.assertEqual(await self.version(agent), before + 1)


class Broken(Seen):
    async def test_a_read_that_breaks_the_owner_gets_an_error_and_frees_the_turn(self):
        agent = await self.agent()
        self.phone.breaks = {DUMP}
        error = await self.error(agent, "screen.read")
        self.assertEqual(error, "the owner failed: RuntimeError")
        [record] = [r for r in self.recorded.records() if r.get("op") == "screen.read"]
        self.assertEqual(record["result"], f"error: {error}")
        self.phone.breaks = set()
        await self.version(agent)

    async def test_an_answer_that_is_no_unicode_is_an_error(self):
        agent = await self.agent()
        self.phone.answers["getLastToast"] = "\ud83d"
        error = await self.error(agent, "screen.toast")
        self.assertEqual(error, "the owner failed: UnicodeEncodeError")


class Write(Seen):
    async def test_a_write_with_a_current_seen_runs_and_moves_the_count(self):
        agent = await self.agent()
        seen = await self.version(agent)
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen), {"outcome": "done"}
        )
        self.assertEqual(self.clicks(), [("click", [120, 80, 100])])
        self.assertEqual(await self.version(agent), seen + 1)

    async def test_each_write_takes_seen(self):
        agent = await self.agent()
        for op, args in SEEN:
            with self.subTest(op=op):
                seen = await self.version(agent)
                self.assertEqual(
                    await agent.call(op, **args, seen=seen), {"outcome": "done"}
                )

    async def test_a_scroll_takes_seen_and_moves_the_count(self):
        agent = await self.agent()
        self.phone.answers["scrollTo"] = True
        seen = await self.version(agent)
        scrolled = await agent.call(
            "screen.scroll",
            container={"class": "android.widget.FrameLayout"},
            target=ROW,
            seen=seen,
        )
        self.assertEqual(scrolled, {"outcome": "done", "found": True})
        self.assertEqual(await self.version(agent), seen + 1)

    async def test_a_write_after_another_writers_op_is_stale_and_touches_nothing(self):
        agent = await self.agent()
        seen = await self.version(agent)
        holder = await self.leased()
        await holder.call("input.key", key="back")
        await holder.call("lease.close")
        self.phone.calls.clear()
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen),
            {"outcome": "failed", "reason": "stale", "version": seen + 1},
        )
        self.assertEqual(self.phone.calls, [])
        record = [r for r in self.recorded.records() if r.get("op") == "input.tap"][-1]
        self.assertEqual(
            (record["peer"], record["result"], record["args"]["seen"]),
            ("adapter:agent", "failed: stale", seen),
        )
        seen = await self.version(agent)
        self.assertEqual(
            await agent.call("input.tap", **TAP, seen=seen), {"outcome": "done"}
        )

    async def test_its_own_write_makes_the_next_one_stale(self):
        agent = await self.agent()
        seen = await self.version(agent)
        await agent.call("input.tap", **TAP, seen=seen)
        result = await agent.call("input.tap", **TAP, seen=seen)
        self.assertEqual(result["reason"], "stale")

    async def test_a_write_with_seen_waits_while_a_lease_holds_the_turn(self):
        agent = await self.agent()
        seen = await self.version(agent)
        holder = await self.leased()
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await asyncio.sleep(0.1)
        self.assertFalse(tap.done())
        self.assertEqual(self.clicks(), [])
        await holder.call("lease.close")
        self.assertEqual(
            await asyncio.wait_for(tap, 5),
            {"ok": True, "result": {"outcome": "done"}},
        )

    async def test_a_write_with_neither_a_lease_nor_seen_is_refused(self):
        agent = await self.agent()
        for op, args in SEEN:
            with self.subTest(op=op):
                self.assertIn("lease.open", await self.error(agent, op, **args))
        self.assertEqual(self.phone.calls, [])

    async def test_seen_beside_a_lease_is_refused(self):
        holder = await self.leased()
        seen = await self.version(holder)
        error = await self.error(holder, "input.tap", **TAP, seen=seen)
        self.assertIn("seen", error)
        self.assertEqual(self.clicks(), [])

    async def test_the_cli_writes_with_no_seen_and_reads_with_no_lease(self):
        alice = await self.operator()
        self.assertIn("seen", await self.error(alice, "input.tap", **TAP, seen=0))
        self.assertIn("lease.open", await self.error(alice, "screen.read"))
        self.assertEqual(self.phone.calls, [])

    async def test_an_op_outside_a_lease_stops_the_server_after_it(self):
        agent = await self.agent()
        seen = await self.version(agent)
        await agent.call("input.tap", **TAP, seen=seen)
        await self.owner.settle()
        self.assertEqual(self.phone.log[0], "start")
        self.assertEqual(self.phone.log[-1], "stop")
        self.assertEqual(self.phone.log.count("start"), 2)
        self.assertEqual(self.phone.log.count("stop"), 2)
        self.assertNotIn("home", self.phone.log)


class Unplugged(Seen):
    def replug(self) -> None:
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)

    async def refused(self, tap: asyncio.Task[dict[str, Any]]) -> None:
        response = await asyncio.wait_for(tap, 5)
        self.assertEqual(response["result"].get("reason"), "stale", response)
        await self.owner.settle()
        self.assertEqual(self.clicks(), [])

    async def test_a_write_that_waited_across_an_unplug_is_stale(self):
        agent = await self.agent()
        holder = await self.leased()
        seen = await self.version(holder)
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        self.replug()
        await holder.call("lease.close")
        await self.refused(tap)

    async def test_a_write_whose_server_starts_during_an_unplug_is_stale(self):
        agent = await self.agent()
        seen = await self.version(agent)
        await self.owner.settle()
        self.phone.log.clear()
        self.phone.hold("start")
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: self.phone.log == ["start"])
        self.replug()
        self.phone.release()
        await self.refused(tap)

    async def test_a_write_on_a_read_that_an_unplug_met_is_stale(self):
        agent = await self.agent()
        self.phone.hold(DUMP)
        read = self.start(agent, "screen.read")
        await self.until(lambda: DUMP in self.phone.log)
        self.owner.on_devices({})
        self.phone.release()
        seen = (await asyncio.wait_for(read, 5))["result"]["version"]
        holder = await self.leased()
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        self.owner.on_devices(PLUGGED)
        await holder.call("lease.close")
        await self.refused(tap)


if __name__ == "__main__":
    unittest.main()
