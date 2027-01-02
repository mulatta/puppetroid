import asyncio
import json
import unittest
from typing import Any
from unittest import mock

from fakecompanion import Adapter, Phone
from fakescreen import DUMP, NOTES
from fakeserver import FakeServer
from test_companion import CONFIG, KEY, MSG, OwnerSocket

from puppetroid import owner as owner_module
from puppetroid.peer import AdapterUser, ClientToken

TAP = {"selector": {"text": "우유"}}
DECLARED = CONFIG | {
    "adapters": {
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG], "screen": True},
            "claims": [f"notifications/{MSG}"],
        },
        "agent": {"device": "phone", "user": "sms", "requires": {"screen": True}},
    }
}


class Act(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.declare()
        await self.owner.settle()
        server = self.owner.servers["phone"]
        assert isinstance(server, FakeServer)
        self.server = server
        self.server.answers = {DUMP: NOTES, "click": True}
        self.server.log.clear()

    def declare(self, **device: Any) -> None:
        phone = {"notifications": [MSG], "holdIdle": 0, **device}
        self.config.write_text(json.dumps(DECLARED | {"devices": {"phone": phone}}))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    async def agent(self) -> Adapter:
        self.users.connect_as("sms")
        agent = await Adapter.connect(self.socket, "agent")
        self.addAsyncCleanup(agent.close)
        return agent

    def start(self, adapter: Adapter, op: str, **args: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(adapter.call(op, **args))
        self.addCleanup(task.cancel)
        return task

    def act(self, messenger: Adapter, session: str = "s1") -> asyncio.Task[Any]:
        return self.start(
            messenger, "notifications.act", session=session, key=KEY, action=1
        )

    async def sent(self, phone: Phone) -> str:
        message = await phone.receive()
        assert message is not None
        self.assertEqual(message["type"], "act")
        return message["id"]

    def executed(self, phone: Phone, id: str) -> None:
        phone.send(type="result", id=id, outcome="executed")

    async def nothing_sent(self, phone: Phone) -> None:
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.1):
                await self.sent(phone)

    async def waits(self, task: asyncio.Task[Any]) -> None:
        await asyncio.sleep(0.1)
        self.assertFalse(task.done())

    async def test_a_write_on_the_screen_before_an_action_is_stale(self):
        messenger, phone = await self.posted()
        agent = await self.agent()
        seen = (await agent.call("screen.read"))["version"]
        act = self.act(messenger)
        id = await self.sent(phone)
        tap = self.start(agent, "input.tap", **TAP, seen=seen)
        await self.waits(tap)
        self.executed(phone, id)
        self.assertEqual(await act, {"outcome": "executed"})
        self.assertEqual(
            await tap, {"outcome": "failed", "reason": "stale", "version": seen + 1}
        )
        self.assertNotIn("click", self.server.log)

    async def test_an_action_waits_for_a_read_and_moves_its_version(self):
        messenger, phone = await self.posted()
        agent = await self.agent()
        self.server.hold(DUMP)
        read = self.start(agent, "screen.read")
        while DUMP not in self.server.log:
            await asyncio.sleep(0.01)
        act = self.act(messenger)
        await self.nothing_sent(phone)
        self.server.release()
        seen = (await read)["version"]
        self.executed(phone, await self.sent(phone))
        await act
        tapped = await agent.call("input.tap", **TAP, seen=seen)
        self.assertEqual(tapped["reason"], "stale")

    async def test_an_action_waits_for_the_hold_of_another_adapter(self):
        self.declare(holdIdle=30)
        messenger, phone = await self.posted()
        agent = await self.agent()
        await agent.call("screen.read")
        act = self.act(messenger)
        await self.waits(act)
        await agent.call("screen.done")
        self.executed(phone, await self.sent(phone))
        self.assertEqual(await act, {"outcome": "executed"})

    async def test_an_action_passes_the_hold_of_its_own_adapter(self):
        self.declare(holdIdle=30)
        messenger, phone = await self.posted()
        await messenger.call("screen.read")
        act = self.act(messenger)
        self.executed(phone, await self.sent(phone))
        self.assertEqual(await act, {"outcome": "executed"})

    async def test_an_action_waits_for_the_lease_of_another_party(self):
        messenger, phone = await self.posted()
        agent = await self.agent()
        await agent.call("lease.open")
        act = self.act(messenger)
        await self.waits(act)
        seq = phone.post(MSG)
        self.assertEqual((await messenger.event())["seq"], seq)
        await messenger.call("notifications.ack", session="s1", seq=seq)
        self.assertEqual(await phone.receive(), {"type": "ack", "seq": seq})
        await agent.call("lease.close")
        self.executed(phone, await self.sent(phone))
        self.assertEqual(await act, {"outcome": "executed"})

    async def test_an_action_runs_as_an_op_of_its_adapters_own_lease(self):
        messenger, phone = await self.posted()
        holder = await self.adapter()
        await holder.call("lease.open")
        seen = (await holder.call("screen.read"))["version"]
        for caller in (messenger, holder):
            act = self.act(caller)
            id = await self.sent(phone)
            read = self.start(holder, "screen.read")
            await self.waits(read)
            self.executed(phone, id)
            self.assertEqual(await act, {"outcome": "executed"})
            seen += 1
            self.assertEqual((await read)["version"], seen)
        self.assertNotIn("stop", self.server.log)

    async def test_a_lease_that_ends_waits_for_the_action_in_it(self):
        messenger, phone = await self.posted()
        await messenger.call("lease.open")
        act = self.act(messenger)
        id = await self.sent(phone)
        await messenger.call("lease.close")
        agent = await self.agent()
        read = self.start(agent, "screen.read")
        await self.waits(read)
        self.executed(phone, id)
        await act
        await read

    async def test_an_op_without_an_answer_is_stopped_before_an_action(self):
        messenger, phone = await self.posted()
        await messenger.call("lease.open")
        self.server.fails = {"click"}
        tapped = await messenger.call("input.tap", **TAP)
        self.assertEqual(tapped["outcome"], "unknown")
        self.server.hold("stop")
        act = self.act(messenger)
        await self.nothing_sent(phone)
        self.server.release()
        self.executed(phone, await self.sent(phone))
        self.assertEqual(await act, {"outcome": "executed"})

    async def test_an_action_keeps_a_warm_server(self):
        self.declare(serverIdle=1)
        messenger, phone = await self.posted()
        agent = await self.agent()
        await agent.call("screen.read")
        act = self.act(messenger)
        self.executed(phone, await self.sent(phone))
        await act
        self.assertNotIn("stop", self.server.log)
        await asyncio.sleep(1.2)
        await self.owner.settle()
        self.assertEqual(self.server.log[-1], "stop")

    async def test_an_owner_that_stops_waits_for_an_action_that_was_sent(self):
        messenger, phone = await self.posted()
        act = self.act(messenger)
        id = await self.sent(phone)
        stopping = asyncio.create_task(self.owner.stop())
        await self.waits(stopping)
        self.executed(phone, id)
        self.assertEqual(await act, {"outcome": "executed"})
        await asyncio.wait_for(stopping, 2)

    async def test_an_owner_that_stops_sends_no_action_that_waits(self):
        messenger, phone = await self.posted()
        await messenger.call("lease.open")
        act = self.act(messenger)
        id = await self.sent(phone)
        other = self.start(
            messenger, "notifications.act", session="s1", key=KEY, action=1
        )
        await self.waits(other)
        stopping = asyncio.create_task(self.owner.stop())
        await self.waits(stopping)
        self.executed(phone, id)
        self.assertEqual(await act, {"outcome": "executed"})
        with self.assertRaisesRegex(Exception, "the owner is stopping"):
            await other
        await asyncio.wait_for(stopping, 2)

    async def test_an_owner_that_stops_sends_no_action_that_waits_for_the_server(self):
        for leased in (False, True):
            with self.subTest(leased=leased):
                await self.asyncSetUp()
                messenger, phone = await self.posted()
                if leased:
                    await messenger.call("lease.open")
                self.server.log.clear()
                self.owner.turns["phone"].server_may_run()
                self.server.hold("stop")
                act = self.act(messenger)
                while "stop" not in self.server.log:
                    await asyncio.sleep(0.01)
                stopping = asyncio.create_task(self.owner.stop())
                await self.waits(stopping)
                self.server.release()
                with self.assertRaisesRegex(AssertionError, "the owner is stopping"):
                    await act
                await asyncio.wait_for(stopping, 2)
                await self.nothing_sent(phone)

    async def test_an_action_whose_turn_just_came_is_not_sent_by_an_owner_that_stops(
        self,
    ):
        for leased in (False, True):
            with self.subTest(leased=leased):
                await self.asyncSetUp()
                messenger, phone = await self.posted()
                if leased:
                    await messenger.call("lease.open")
                turn = self.owner.turns["phone"]
                turn.server_started(turn.connection)
                sent = mock.AsyncMock()
                act = asyncio.create_task(
                    self.owner.act("phone", AdapterUser("messenger"), sent)
                )
                while turn.action is None:
                    await asyncio.sleep(0)
                self.assertTrue(turn.serving)
                await asyncio.wait_for(self.owner.stop(), 2)
                with self.assertRaises(owner_module.Stopping):
                    await act
                sent.assert_not_called()
                self.assertFalse(turn.running.locked())
                await self.nothing_sent(phone)

    async def test_an_owner_that_stops_refuses_who_comes_now(self):
        messenger, phone = await self.posted()
        act = self.act(messenger)
        id = await self.sent(phone)
        stopping = asyncio.create_task(self.owner.stop())
        await self.waits(stopping)
        agent = await self.agent()
        for _ in range(2):
            refused = await asyncio.wait_for(agent.request("lease.open"), 2)
            self.assertEqual(refused["error"], "the owner is stopping")
        await agent.close()
        while self.owner.greeted["agent"]:
            await asyncio.sleep(0.01)
        with self.assertRaises(owner_module.Stopping):
            await self.owner.take("phone", ClientToken("alice"))
        self.executed(phone, id)
        self.assertEqual(await act, {"outcome": "executed"})
        await asyncio.wait_for(stopping, 2)

    async def test_an_owner_that_stops_answers_a_lease_that_waits(self):
        messenger, _ = await self.posted()
        await messenger.call("lease.open")
        waiting = self.start(await self.agent(), "lease.open")
        await self.waits(waiting)
        await self.owner.stop()
        with self.assertRaisesRegex(AssertionError, "the owner is stopping"):
            await asyncio.wait_for(waiting, 2)

    async def test_an_owner_that_stops_runs_no_read_that_waits_in_a_lease(self):
        messenger, phone = await self.posted()
        await messenger.call("lease.open")
        act = self.act(messenger)
        id = await self.sent(phone)
        read = self.start(messenger, "screen.read")
        await self.waits(read)
        stopping = asyncio.create_task(self.owner.stop())
        await self.waits(stopping)
        self.executed(phone, id)
        await act
        with self.assertRaisesRegex(AssertionError, "the owner is stopping"):
            await read
        await asyncio.wait_for(stopping, 2)
        self.assertNotIn(DUMP, self.server.log)

    async def test_an_action_is_unknown_when_the_owner_stops_waiting_for_it(self):
        self.enterContext(mock.patch.object(owner_module, "SEND_WAIT", 0.1))
        self.declare(holdIdle=30)
        messenger, phone = await self.posted()
        await messenger.call("screen.read")
        act = self.act(messenger)
        await self.sent(phone)
        await asyncio.wait_for(self.owner.stop(), 2)
        self.assertEqual(await act, {"outcome": "unknown"})
        self.assertEqual(self.server.log[-1], "stop")

    async def test_an_action_that_cannot_be_sent_answers_during_a_lease(self):
        messenger = await self.subscribed()
        agent = await self.agent()
        await agent.call("lease.open")
        self.assertEqual(
            await asyncio.wait_for(self.act(messenger), 2),
            {"outcome": "failed", "reason": "not_connected"},
        )
        await self.posted(messenger, "s2")
        self.assertEqual(
            await asyncio.wait_for(self.act(messenger), 2),
            {"outcome": "failed", "reason": "session_ended"},
        )

    async def test_an_action_of_a_key_that_is_gone_answers_during_a_lease(self):
        messenger, phone = await self.posted()
        phone.remove(MSG, 1)
        await messenger.event()
        agent = await self.agent()
        await agent.call("lease.open")
        self.assertEqual(
            await asyncio.wait_for(self.act(messenger), 2),
            {"outcome": "failed", "reason": "unknown_key"},
        )

    async def test_an_action_whose_adapter_left_while_it_waited_never_runs(self):
        messenger, phone = await self.posted()
        agent = await self.agent()
        await agent.call("lease.open")
        act = self.act(messenger)
        await self.waits(act)
        await messenger.close()
        await asyncio.gather(act, return_exceptions=True)
        await agent.call("lease.close")
        await self.owner.settle()
        await self.nothing_sent(phone)


if __name__ == "__main__":
    unittest.main()
