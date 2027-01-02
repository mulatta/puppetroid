import asyncio
import json
import subprocess
import time
import unittest
from collections.abc import Coroutine, Sequence
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakescreen import DUMP, NOTES
from fakeserver import FakeServer
from test_client_orders import Held
from test_clients import ALL, BACK, CLIENTS, CONFIG, Gatewayed, client, token
from test_companion import MSG
from test_screen_apps import ROW
from test_share import CONFIG as SHARING
from test_share import Files

from puppetroid import owner as owner_module
from puppetroid.companion import Up
from puppetroid.cut import until_cut
from puppetroid.model import Desired
from puppetroid.reconcile import CommandFailed, Outcome
from puppetroid.socket import ClientConnection, listen

SWIPE = {"from": {"x": 1, "y": 1}, "to": {"x": 9, "y": 9}, "ms": 10000}
TAKEN = {"ok": False, "error": "the phone was taken"}
WHO = {
    "alice": CLIENTS["alice"],
    "carol": client("carol", **ALL),
    "agent": client("agent", apps="all", shell=True),
}


def took(cut: str | None, stopped: bool = True) -> dict[str, Any]:
    return {"cut": cut, "stopped": stopped, "left": 300}


class Taking(Gatewayed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare(**WHO)
        await self.owner.settle()
        self.phone.answers["swipe"] = True
        self.shells_stopped = 0
        self.owner.stop_shells = self.stop_shells
        self.ran.clear()
        self.phone.log.clear()

    def stop_shells(self, name: str) -> bool:
        self.shells_stopped += 1
        return True

    async def seen(self, connection: Adapter) -> str:
        return (await connection.call("screen.read", all=True))["name"]

    async def swiping(self, name: str = "agent") -> asyncio.Task[dict[str, Any]]:
        connection = await self.come(name)
        screen = await self.seen(connection)
        self.phone.hold("swipe")
        swipe = self.start(connection, "input.swipe", screen=screen, **SWIPE)
        await self.until(lambda: "swipe" in self.phone.log)
        return swipe

    def holds(self) -> list[dict[str, Any]]:
        kept = ("peer", "event", "why", "taken_from", "cut")
        return [
            {name: record[name] for name in kept if name in record}
            for record in self.recorded.records("hold")
        ]

    async def quiet(self, *tasks: asyncio.Task[Any]) -> None:
        await asyncio.sleep(0.1)
        self.assertEqual([task.result() for task in tasks if task.done()], [])


class Take(Taking):
    async def test_it_cuts_a_swipe_and_answers_when_the_server_has_stopped(self):
        swipe = await self.swiping()
        started = time.monotonic()
        self.assertEqual(await self.get("alice", "device.take"), took("input.swipe"))
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.phone.log[-3:], ["swipe", "swipe ended", "stop"])
        self.assertEqual(await swipe, {"ok": True, "result": {"outcome": "unknown"}})
        self.assertEqual(self.shells_stopped, 1)

    async def test_an_op_between_two_of_its_calls_sends_no_next_one(self):
        agent = await self.come("agent")
        screen = await self.seen(agent)
        self.phone.hold("waitForIdle")
        tap = self.start(agent, "input.tap", screen=screen, selector=ROW)
        await self.until(lambda: "waitForIdle" in self.phone.log)
        await self.get("alice", "device.take")
        self.assertEqual(await tap, TAKEN)
        self.assertNotIn("click", self.phone.log)

    async def test_nobody_else_writes_until_the_taker_gives_it_back(self):
        await self.get("alice", "device.take")
        agent = await self.come("agent")
        read = self.start(agent, "screen.read")
        shell = self.start(agent, "device.shell", argv=["true"])
        lease = self.start(await self.adapter(), "lease.open")
        person = self.start(await self.operator(), "lease.open", device="phone")
        self.owner.request("phone", "interval")
        await self.quiet(read, shell, lease, person)
        self.assertEqual(self.ran, [])
        for other in ("agent", "carol"):
            await self.ask(other, "device.give_back")
        await self.ask("agent", "screen.done")
        await self.quiet(read, shell, lease, person)
        await self.get("alice", "device.give_back")
        self.assertTrue((await read)["ok"])
        self.assertEqual(self.holds()[1]["why"], "returned")

    async def test_the_taker_works_at_once_and_its_older_screens_are_old(self):
        alice = await self.come("alice")
        before = await self.seen(alice)
        await alice.call("device.take")
        stale = await alice.call("input.key", screen=before, **BACK)
        self.assertEqual(stale["reason"], "stale")
        now = await self.seen(alice)
        self.assertEqual(
            await alice.call("input.key", screen=now, **BACK), {"outcome": "done"}
        )
        self.assertEqual((await alice.call("device.shell", argv=["id"]))["status"], 0)

    async def test_what_a_script_sends_at_its_end_gives_nothing_back(self):
        await self.get("alice", "device.take")
        await self.get("alice", "screen.done")
        await self.quiet(self.start(await self.come("agent"), "screen.read"))

    async def test_only_a_client_with_take_may_take_it(self):
        refused = await self.ask("agent", "device.take")
        self.assertEqual(refused["error"], "client 'agent' has no right to device.take")
        self.assertEqual(self.holds(), [])

    async def test_a_second_take_of_the_taker_cuts_nothing(self):
        await self.get("alice", "device.take")
        alice = await self.come("alice")
        screen = await self.seen(alice)
        self.assertEqual(await self.get("alice", "device.take"), took(None))
        self.assertEqual(
            await alice.call("input.key", screen=screen, **BACK), {"outcome": "done"}
        )
        self.assertEqual([hold["event"] for hold in self.holds()], ["took"])
        self.assertEqual(self.shells_stopped, 1)

    async def test_a_taker_may_take_it_from_another(self):
        await self.get("alice", "device.take")
        swipe = await self.swiping("alice")
        self.assertEqual(await self.get("carol", "device.take"), took("input.swipe"))
        self.assertEqual((await swipe)["result"], {"outcome": "unknown"})
        await self.quiet(self.start(await self.come("alice"), "screen.read"))

    async def test_of_two_takes_at_once_the_later_one_has_it(self):
        await self.swiping()
        self.phone.hold("stop")
        first = self.start(await self.come("alice"), "device.take")
        await self.until(lambda: "stop" in self.phone.log)
        second = self.start(await self.come("carol"), "device.take")
        self.assertEqual(await first, TAKEN)
        await self.quiet(second)
        self.phone.release()
        self.assertEqual((await second)["result"], took(None))

    async def test_the_audit_says_who_took_it_from_whom_and_what_was_cut(self):
        await self.swiping()
        await self.get("alice", "device.take")
        await self.get("carol", "device.take")
        await self.get("carol", "device.give_back")
        began, lost, *rest = self.holds()
        self.assertEqual(began, {"peer": "client:agent", "event": "began"})
        self.assertEqual(
            lost, {"peer": "client:agent", "event": "ended", "why": "taken"}
        )
        self.assertEqual(
            rest,
            [
                {
                    "peer": "client:alice",
                    "event": "took",
                    "taken_from": "client:agent",
                    "cut": "input.swipe",
                },
                {"peer": "client:alice", "event": "ended", "why": "taken"},
                {
                    "peer": "client:carol",
                    "event": "took",
                    "taken_from": "client:alice",
                },
                {"peer": "client:carol", "event": "ended", "why": "returned"},
            ],
        )
        self.assertEqual(self.ops("device.take")[-1]["result"], "stopped")


class Written(Held):
    async def test_a_read_that_waits_for_the_audit_during_a_take_names_an_old_screen(
        self,
    ):
        alice, agent = await self.come("alice"), await self.come("agent")
        begun = [await self.begin(c, "screen.read") for c in (alice, agent)]
        await self.get("alice", "device.take")
        names = []
        for read, settles in begun:
            settles.set_result(None)
            names.append((await read)["result"]["name"])
        self.assertEqual(await self.press("alice", names[0]), "stale")
        await self.get("alice", "device.give_back")
        self.assertEqual(await self.press("agent", names[1]), "stale")
        self.assertNotIn("pressKeyCode", self.phone.log)


class Others(Taking):
    async def leased(self, op: str, step: str, **args: Any) -> tuple[Adapter, Any]:
        adapter = await self.adapter()
        await adapter.call("lease.open")
        self.phone.hold(step)
        running = self.start(adapter, op, **args)
        await self.until(lambda: step in self.phone.log)
        return adapter, running

    async def test_a_lease_ends_with_its_op_and_restores_nothing(self):
        self.owner.home = lambda name: self.phone.restore()
        devices = {"phone": {"idleScreen": "home"}, "tablet": {}}
        self.config.write_text(
            json.dumps(CONFIG | {"clients": WHO, "devices": devices})
        )
        self.assertTrue(self.owner.load(), self.owner.config_error)
        adapter, swipe = await self.leased("input.swipe", "swipe", **SWIPE)
        self.assertEqual(await self.get("alice", "device.take"), took("input.swipe"))
        self.assertEqual((await swipe)["result"], {"outcome": "unknown"})
        self.assertEqual(await adapter.request("input.key", **BACK), TAKEN)
        self.assertNotIn("home", self.phone.log)
        [ended] = [r for r in self.recorded.records("lease") if r["event"] == "ended"]
        self.assertEqual(ended["why"], "the phone was taken")
        self.assertEqual(self.holds()[0]["taken_from"], "adapter:test")

    async def test_a_lease_between_two_ops_ends_too(self):
        adapter = await self.adapter()
        await adapter.call("lease.open")
        self.assertEqual(await self.get("alice", "device.take"), took(None))
        self.assertEqual(await adapter.request("input.key", **BACK), TAKEN)

    async def test_a_lease_that_waits_for_nobody_is_refused(self):
        await self.get("alice", "device.take")
        refused = await (await self.adapter()).request("lease.open", unless_in_use=True)
        self.assertEqual(refused["reason"], "screen_in_use")

    async def test_the_end_of_a_lease_that_waits_for_the_phone_is_cut(self):
        adapter = await self.adapter()
        await adapter.call("lease.open")
        await adapter.call("input.key", **BACK)
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        self.assertEqual(await self.get("alice", "device.take"), took(None, False))

    async def test_a_run_is_cut_off_and_runs_again_after_the_taker(self):
        def run(name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
            self.ran.append((name, "reconcile"))
            held.append(hold)
            with until_cut(self.reconciling.set):
                self.reconciling.wait(5)
            with until_cut():
                self.ran.append((name, "its next command"))
            return Outcome([])

        held: list[frozenset[str]] = []
        self.owner.run = run
        self.owner.reverts["phone"] = owner_module.Reverts({"settings": 3})
        status = self.owner.ran["phone"]
        self.reconciling.clear()
        asked = self.start(await self.come("alice"), "device.reconcile")
        await self.until(lambda: bool(self.ran))
        self.assertEqual(
            await self.get("carol", "device.take"), took("device.reconcile")
        )
        self.assertEqual(self.ran, [("phone", "reconcile")])
        self.assertEqual((await asked)["error"], "phone: the run did not end")
        self.assertIs(self.owner.ran["phone"], status)
        await self.get("carol", "device.give_back")
        await self.until(lambda: ("phone", "its next command") in self.ran)
        self.assertEqual(held, [frozenset(), frozenset()])

    async def test_a_shell_command_that_was_cut_may_go_on(self):
        def shell(
            name: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            self.ran.append((name, "shell"))
            self.reconciling.clear()
            with until_cut(self.reconciling.set):
                self.reconciling.wait(5)
            action = owner_module.ACTION.get()
            assert action is not None
            action.may_go_on = True
            raise CommandFailed("cut off")

        self.owner.shell = shell
        ran = self.start(await self.come("agent"), "device.shell", argv=["input"])
        await self.until(lambda: bool(self.ran))
        self.assertEqual(
            await self.get("alice", "device.take"), took("device.shell", False)
        )
        self.assertEqual(await ran, TAKEN)
        self.assertEqual(self.holds()[0]["taken_from"], "client:agent")

    async def test_a_warm_server_stays_for_the_taker(self):
        await self.get("agent", "screen.read")
        self.phone.log.clear()
        self.assertEqual(await self.get("alice", "device.take"), took(None))
        await self.get("alice", "screen.read")
        self.assertNotIn("start", self.phone.log)
        self.assertNotIn("stop", self.phone.log)


class Unsure(Taking):
    async def test_a_phone_that_cannot_be_asked_is_taken_all_the_same(self):
        await self.swiping()
        self.phone.fails.add("stop")
        self.assertEqual(
            await self.get("alice", "device.take"), took("input.swipe", False)
        )
        await self.quiet(self.start(await self.come("agent"), "screen.read"))
        self.phone.fails.clear()
        self.phone.log.clear()
        await self.get("alice", "screen.read")
        self.assertEqual(self.phone.log[:2], ["stop", "start"])

    async def test_a_phone_that_does_not_answer_holds_the_answer_for_a_limit(self):
        self.enterContext(mock.patch.object(owner_module, "TAKE_WAIT", 0.3))
        await self.swiping()
        self.phone.hold("stop")
        self.assertEqual(
            await self.get("alice", "device.take"), took("input.swipe", False)
        )
        self.phone.release()
        await self.until(lambda: "stop ended" in self.phone.log)
        self.assertEqual(await self.get("alice", "device.take"), took(None))

    async def test_a_process_that_a_shell_left_and_that_stays_is_told(self):
        self.owner.stop_shells = lambda name: False
        self.assertEqual(await self.get("alice", "device.take"), took(None, False))


class End(Taking):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(owner_module, "TAKE_IDLE", 1))

    async def test_it_goes_back_when_the_taker_leaves_it_idle(self):
        alice = await self.come("alice")
        await alice.call("device.take")
        read = self.start(await self.come("agent"), "screen.read")
        started = time.monotonic()
        while not read.done():
            self.assertLess(time.monotonic() - started, 5)
            self.start(alice, "screen.read")
            await asyncio.sleep(0.1)
        self.assertGreater(time.monotonic() - started, 0.8)
        self.assertIn("idle", [hold.get("why") for hold in self.holds()])

    async def test_what_the_taker_does_keeps_it(self):
        alice = await self.come("alice")
        await alice.call("device.take")
        read = self.start(await self.come("agent"), "screen.read")
        for _ in range(4):
            await asyncio.sleep(0.5)
            await alice.call("input.key", screen=await self.seen(alice), **BACK)
        self.assertFalse(read.done())
        await asyncio.sleep(0.5)
        await alice.call("device.take")
        await asyncio.sleep(0.7)
        self.assertFalse(read.done())

    async def test_it_ends_with_the_right(self):
        alice = await self.come("alice")
        await alice.call("device.take")
        self.declare(**WHO | {"alice": WHO["alice"] | {"take": False}})
        await self.get("agent", "screen.read")
        self.assertEqual(self.holds()[1]["why"], "unregistered")

    async def test_it_outlives_the_connection_of_the_taker(self):
        alice = await self.come("alice")
        await alice.call("device.take")
        await alice.close()
        await self.quiet(self.start(await self.come("agent"), "screen.read"))


class WithCompanion(Files):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["gateway"] = self.users.stranger
        self.configure(
            SHARING
            | {"gateway": "gateway", "clients": {n: WHO[n] for n in ("alice", "carol")}}
            | {"devices": {"phone": SHARING["devices"]["phone"] | {"holdIdle": 0}}}
        )
        self.owner.stop_shells = lambda name: True
        server = self.owner.servers["phone"]
        assert isinstance(server, FakeServer)
        server.answers[DUMP] = NOTES
        self.gateway = self.socket.with_name("client.sock")
        listening = await listen(self.owner, self.gateway, ClientConnection)
        self.addAsyncCleanup(listening.wait_closed)
        self.addCleanup(listening.close)

    async def as_client(self, name: str, op: str) -> dict[str, Any]:
        self.users.connect_as("gateway")
        connection = await Adapter.connect(self.gateway)
        self.addAsyncCleanup(connection.close)
        await connection.call("hello", token=token(name), protocol=2)
        return await connection.call(op)

    async def take(self, name: str = "alice") -> dict[str, Any]:
        return await self.as_client(name, "device.take")

    def later(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.create_task(work)
        self.addCleanup(task.cancel)
        return task


class Shares(WithCompanion):
    async def test_a_share_that_was_cut_is_unknown_and_the_app_gets_no_file(self):
        self.answer = None
        adapter = await self.leased()
        await self.put(adapter)
        sharing = self.later(self.share(adapter))
        async with asyncio.timeout(5):
            while not self.started:
                await asyncio.sleep(0.01)
        self.assertEqual(await self.take(), took("share.send"))
        self.assertEqual(await sharing, {"ok": True, "result": {"outcome": "unknown"}})
        self.assertEqual(self.stored, {})
        self.refused(await self.share(await self.adapter()), None)

    async def test_an_app_loses_a_file_of_a_share_that_ended_before_the_take(self):
        adapter = await self.leased()
        await self.put(adapter)
        await self.put(adapter, "b.png")
        self.assertEqual((await self.share(adapter))["result"], {"outcome": "executed"})
        fetched = self.later(adapter.request("files.fetched", file="a.png", timeout=30))
        await asyncio.sleep(0.05)
        self.assertEqual(await self.take(), took(None))
        self.refused(await fetched, "lost")
        self.refused(
            await adapter.request("files.fetched", file="a.png", timeout=0), "lost"
        )
        self.assertEqual(
            await adapter.call("files.fetched", file="b.png", timeout=0),
            {"fetched": False},
        )

    async def test_without_the_companion_an_offered_file_may_go_on(self):
        adapter = await self.leased()
        await self.put(adapter)
        await self.share(adapter)
        self.phone.close()
        self.serving.cancel()
        async with asyncio.timeout(5):
            while isinstance(self.owner.companions["phone"].link, Up):
                await asyncio.sleep(0.01)
        self.assertEqual(await self.take(), took(None, False))

    async def test_a_companion_that_says_nothing_may_go_on(self):
        adapter = await self.leased()
        await self.put(adapter)
        await self.share(adapter)
        self.withdraws = False
        with mock.patch("puppetroid.companion.REPLY_TIMEOUT", 0.2):
            self.assertEqual(await self.take(), took(None, False))

    async def test_without_a_share_nothing_is_withdrawn(self):
        await self.take()
        self.heard.clear()
        self.assertEqual(await self.take("carol"), took(None))
        self.assertNotIn("withdraw", self.heard)

    async def test_a_share_after_a_take_is_withdrawn_by_the_next(self):
        await self.take()
        await self.as_client("alice", "device.give_back")
        adapter = await self.leased()
        await self.put(adapter)
        await self.share(adapter)
        self.assertEqual(await self.take(), took(None))
        self.assertEqual(self.stored, {})

    async def test_an_action_of_a_notification_is_unknown_to_who_waits(self):
        await self.take()
        await self.as_client("alice", "device.give_back")
        self.heard.clear()
        messenger = await self.adapter()
        await messenger.call("notifications.subscribe")
        self.phone.post(MSG)
        posted = await messenger.event()
        named = {"session": posted["session"], "key": posted["key"], "action": 1}
        act = self.later(messenger.request("notifications.act", **named))
        async with asyncio.timeout(5):
            while "act" not in self.heard:
                await asyncio.sleep(0.01)
        self.assertEqual(await self.take(), took("notifications.act"))
        self.assertEqual(await act, {"ok": True, "result": {"outcome": "unknown"}})
        self.assertIn("withdraw", self.heard)

    async def test_what_takes_no_turn_goes_on_while_the_phone_is_taken(self):
        messenger = await self.adapter()
        await messenger.call("notifications.subscribe")
        await self.take()
        self.phone.post(MSG)
        posted = await messenger.event()
        named = {"session": posted["session"], "key": posted["key"], "action": 0}
        reply = self.later(messenger.request("notifications.reply", text="a", **named))
        async with asyncio.timeout(5):
            while "reply" not in self.heard:
                await asyncio.sleep(0.01)
        await self.put(messenger)
        self.assertFalse(reply.done())


if __name__ == "__main__":
    unittest.main()
