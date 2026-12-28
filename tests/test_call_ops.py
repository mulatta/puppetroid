import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, FakeCompanion, Phone, Users, described
from fakeserver import FakeServer
from recorded import Recorded

from puppetroid import companion
from puppetroid import socket as socket_module
from puppetroid.model import Desired
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import listen

SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
NUMBER = "+15550100123"
EXECUTED = {"outcome": "executed"}
CONFIG = {
    "version": 1,
    "devices": {"phone": {"calls": True}},
    "adapters": {
        "agent": {
            "device": "phone",
            "user": "agent",
            "requires": {"calls": True},
            "claims": ["calls"],
        },
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG]},
        },
    },
}


def failed(reason: str) -> dict[str, str]:
    return {"outcome": "failed", "reason": reason}


class OwnerSocket(unittest.IsolatedAsyncioTestCase):
    config: dict[str, Any] = CONFIG

    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(self.config))
        self.users = Users("agent", "messenger", "audio", "radio")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.stderr = io.StringIO()
        self.enterContext(contextlib.redirect_stderr(self.stderr))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.companion = FakeCompanion()
        self.addAsyncCleanup(self.companion.close)
        self.recorded = Recorded()
        self.written = self.recorded.to_real_sinks(self)
        owner = Owner(
            config,
            root / "state",
            run=self.run_device,
            open_link=self.companion.open,
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
        )
        owner.load()
        self.owner = owner
        self.path = config
        self.socket = root / "owner.sock"
        server = await listen(owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        owner.on_devices({SERIAL: "device"})

    async def asyncTearDown(self) -> None:
        self.owner.on_devices({})

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        return Outcome([])

    async def up(self) -> Phone:
        phone = await self.companion.phone()
        phone.hello()
        await phone.receive()
        return phone

    async def adapter(self, name: str = "agent") -> Adapter:
        self.users.connect_as(name)
        adapter = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def subscribed(self) -> Adapter:
        agent = await self.adapter()
        await agent.call("call.subscribe")
        return agent

    async def asked(self, phone: Phone, type: str, call: str) -> dict[str, Any]:
        request = await phone.receive()
        assert request is not None
        self.assertEqual((request["type"], request["call"]), (type, call))
        return request

    async def quiet(self, phone: Phone) -> None:
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(phone.receive(), 0.1)

    async def answered(self, agent: Adapter, phone: Phone, call: str) -> None:
        phone.call(call, "ringing", NUMBER)
        answering = asyncio.create_task(agent.call("call.answer", call=call))
        request = await self.asked(phone, "answer", call)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, EXECUTED)
        phone.call(call, "active", NUMBER)

    async def again(self, phone: Phone) -> Phone:
        phone.close()
        return await self.up()

    async def events(self, adapter: Adapter, count: int) -> list[dict[str, Any]]:
        return [await adapter.event() for _ in range(count)]

    def calls(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in record.items() if k not in ("id", "time", "prev")}
            for record in self.recorded.records("call")
        ]


class Subscribe(OwnerSocket):
    async def test_a_call_that_rings_reaches_the_subscriber_with_its_number(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(
            await agent.event(), {"event": "ringing", "call": "c7", "number": NUMBER}
        )

    async def test_a_call_without_a_number_rings_with_null(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing")
        self.assertEqual(
            await agent.event(), {"event": "ringing", "call": "c7", "number": None}
        )

    async def test_a_call_that_turns_active_and_ends_is_told(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=1500)
        await agent.event()
        self.assertEqual(await agent.event(), {"event": "active", "call": "c7"})
        self.assertEqual(
            await agent.event(), {"event": "ended", "call": "c7", "why": "remote"}
        )

    async def test_a_state_that_the_companion_repeats_is_told_once(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=10)
        phone.call("c8", "ringing", NUMBER)
        told = [(e["event"], e["call"]) for e in await self.events(agent, 4)]
        self.assertEqual(
            told,
            [("ringing", "c7"), ("active", "c7"), ("ended", "c7"), ("ringing", "c8")],
        )

    async def test_a_subscriber_learns_of_the_calls_that_are_on(self):
        first = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "active", NUMBER)
        phone.call("c8", "ringing")
        phone.call("c9", "ringing", NUMBER)
        phone.call("c9", "ended", NUMBER, cause="remote", ms=None)
        await self.events(first, 5)
        agent = await self.subscribed()
        self.assertEqual(await agent.event(), {"event": "active", "call": "c7"})
        self.assertEqual(
            await agent.event(), {"event": "ringing", "call": "c8", "number": None}
        )
        self.assertEqual(agent.pending(), 0)

    async def test_one_connection_subscribes_once(self):
        agent = await self.subscribed()
        self.assertFalse((await agent.request("call.subscribe"))["ok"])

    async def test_a_line_the_owner_cannot_read_closes_the_link(self):
        for line in (
            described("c7", "waiting"),
            described("c7", "held"),
            described("c7", "held", explained="no"),
            described("c7", "ringing") | {"number": 5550100},
            described("c7", "ringing") | {"call": 7},
            described("c7", "ringing", app=None),
            described("c7", "ringing", dialed=1),
            described("c7", "ended", cause="bored"),
            described("c7", "ended", cause="remote", ms="1"),
        ):
            with self.subTest(line=line):
                phone = await self.up()
                phone.send(type="call", **line)
                self.assertTrue(await phone.closed())
        self.assertEqual((await self.subscribed()).pending(), 0)


class Answer(OwnerSocket):
    async def test_an_answer_reaches_the_companion_and_the_call_turns_active(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        await agent.event()
        self.assertEqual(await agent.event(), {"event": "active", "call": "c7"})

    async def test_an_answer_that_the_companion_refused_says_why(self):
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        answering = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        phone.send(
            type="result", id=request["id"], outcome="failed", reason="not ringing"
        )
        self.assertEqual(
            await answering, failed("rejected") | {"detail": "not ringing"}
        )

    async def test_an_answer_without_a_result_is_unknown(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.1))
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(
            await agent.call("call.answer", call="c7"), {"outcome": "unknown"}
        )

    async def test_an_answer_while_the_link_is_down_is_not_connected(self):
        agent = await self.adapter()
        self.assertEqual(
            await agent.call("call.answer", call="c7"), failed("not_connected")
        )

    async def test_an_answer_of_a_call_the_owner_does_not_know_fails(self):
        agent = await self.adapter()
        phone = await self.up()
        self.assertEqual(
            await agent.call("call.answer", call="c7"), failed("unknown_call")
        )
        await self.quiet(phone)

    async def test_an_answer_of_a_call_that_does_not_ring_fails(self):
        agent = await self.adapter()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        self.assertEqual(
            await agent.call("call.answer", call="c7"), failed("not_ringing")
        )
        await self.quiet(phone)

    async def test_a_second_answer_is_refused_while_another_call_is_active(self):
        agent = await self.adapter()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual(await agent.call("call.answer", call="c8"), failed("busy"))
        await self.quiet(phone)

    async def test_a_second_answer_is_refused_while_the_first_is_on_its_way(self):
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c8", "ringing", NUMBER)
        first = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        self.assertEqual(await agent.call("call.answer", call="c8"), failed("busy"))
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await first, EXECUTED)

    async def test_an_answer_that_failed_leaves_the_next_call_free(self):
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c8", "ringing", NUMBER)
        first = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        phone.send(type="result", id=request["id"], outcome="failed", reason="gone")
        await first
        second = asyncio.create_task(agent.call("call.answer", call="c8"))
        await self.asked(phone, "answer", "c8")
        second.cancel()

    async def test_a_call_that_ended_leaves_the_next_call_free(self):
        agent = await self.adapter()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone.call("c7", "ended", NUMBER, cause="remote", ms=900)
        await self.answered(agent, phone, "c8")


class End(OwnerSocket):
    async def end(self, agent: Adapter, phone: Phone, call: str) -> Any:
        ending = asyncio.create_task(agent.call("call.end", call=call))
        request = await self.asked(phone, "end", call)
        phone.send(type="result", id=request["id"], outcome="executed")
        return await ending

    async def test_an_end_reaches_the_companion_and_the_call_ends(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        self.assertEqual(await self.end(agent, phone, "c7"), EXECUTED)
        phone.call("c7", "ended", NUMBER, cause="host", ms=1500)
        events = await self.events(agent, 3)
        self.assertEqual(events[2], {"event": "ended", "call": "c7", "why": "adapter"})

    async def test_an_end_declines_a_call_that_rings(self):
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        request = await self.asked(phone, "end", "c7")
        self.assertEqual(request.keys(), {"type", "id", "call"})
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, EXECUTED)

    async def declining(self) -> tuple[Adapter, Phone, asyncio.Task[Any], str]:
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        await agent.event()
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        request = await self.asked(phone, "end", "c7")
        return agent, phone, ending, request["id"]

    async def test_an_end_of_a_call_that_becomes_active_meanwhile_stands(self):
        _, phone, ending, id = await self.declining()
        phone.call("c7", "active", NUMBER)
        phone.send(type="result", id=id, outcome="executed")
        self.assertEqual(await ending, EXECUTED)
        await self.quiet(phone)

    async def test_an_end_after_a_decline_that_failed_is_asked_anew(self):
        agent, phone, declining, id = await self.declining()
        phone.send(type="result", id=id, outcome="failed", reason="no")
        self.assertEqual(await declining, failed("rejected") | {"detail": "no"})
        self.assertEqual(await self.end(agent, phone, "c7"), EXECUTED)

    async def test_an_end_after_a_decline_that_ran_ends_nothing_else(self):
        agent, phone, declining, id = await self.declining()
        answering = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, EXECUTED)
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        await self.quiet(phone)
        phone.send(type="result", id=id, outcome="executed")
        self.assertEqual([await declining, await ending], [EXECUTED, EXECUTED])
        await self.quiet(phone)

    async def test_an_end_takes_an_active_call_that_no_adapter_answered(self):
        agent = await self.subscribed()
        phone = await self.up()
        for call, held in (("c7", {}), ("c8", {"held": True})):
            with self.subTest(held=held):
                phone.call(call, "ringing", NUMBER)
                phone.call(call, "active", NUMBER)
                await self.events(agent, 2)
                ending = asyncio.create_task(agent.call("call.end", call=call, **held))
                request = await self.asked(phone, "end", call)
                phone.send(type="result", id=request["id"], outcome="executed")
                self.assertEqual(await ending, EXECUTED)
                phone.call(call, "ended", NUMBER, cause="host", ms=9)
                self.assertEqual(
                    await agent.event(),
                    {"event": "ended", "call": call, "why": "adapter"},
                )

    async def test_an_end_with_held_declines_nothing(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        await agent.event()
        self.assertEqual(
            await agent.call("call.end", call="c7", held=True), failed("not_holder")
        )
        await self.quiet(phone)

    async def test_an_answer_behind_an_end_reaches_the_phone_behind_it(self):
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        await self.quiet(phone)
        ops = [
            asyncio.create_task(agent.call(op, call="c7"))
            for op in ("call.end", "call.answer")
        ]
        for type in ("end", "answer"):
            request = await self.asked(phone, type, "c7")
            phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await asyncio.gather(*ops), [EXECUTED, EXECUTED])

    async def test_an_end_waits_for_the_answer_that_is_on_its_way(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        answering = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        phone.call("c7", "active", NUMBER)
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed", reason="no")
        await answering
        request = await self.asked(phone, "end", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, EXECUTED)

    async def test_a_repeated_end_ends_nothing(self):
        agent = await self.adapter()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        await self.end(agent, phone, "c7")
        phone.call("c7", "ended", NUMBER, cause="host", ms=1500)
        phone.call("c8", "ringing", NUMBER)
        self.assertEqual(
            await agent.call("call.end", call="c7"), failed("unknown_call")
        )
        await self.quiet(phone)

    async def test_an_end_while_the_link_is_down_is_not_connected(self):
        agent = await self.adapter()
        self.assertEqual(
            await agent.call("call.end", call="c7"), failed("not_connected")
        )

    async def test_an_end_without_a_result_is_unknown(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.1))
        agent = await self.adapter()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        self.assertEqual(
            await agent.call("call.end", call="c7"), {"outcome": "unknown"}
        )

    async def test_an_empty_call_is_refused(self):
        agent = await self.adapter()
        await self.up()
        for op in ("call.answer", "call.end"):
            with self.subTest(op=op):
                self.assertFalse((await agent.request(op, call=""))["ok"])


HIDDEN = (
    ("ringing", {"app": True}),
    ("active", {"app": True}),
    ("dialing", {"app": True, "dialed": True}),
)


class Hidden(OwnerSocket):
    async def test_an_adapter_gets_no_event_of_the_call_of_an_app(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.calls(described("c1", "active", NUMBER, app=True))
        for state, marks in HIDDEN:
            phone.call("c2", state, NUMBER, **marks)
            phone.call("c2", "ended", NUMBER, cause="other", ms=None, **marks)
        phone.call("c3", "ended", NUMBER, cause="other", ms=9, app=True)
        phone.call("c4", "active", app=True)
        phone.call("c7", "ringing", NUMBER)
        ringing = {"event": "ringing", "call": "c7", "number": NUMBER}
        self.assertEqual(await agent.event(), ringing)
        late = await self.adapter()
        await late.call("call.subscribe")
        self.assertEqual(await late.event(), ringing)

    async def test_the_log_names_each_call_of_an_app_once(self):
        phone = await self.up()
        phone.call("c2", "ringing", NUMBER, app=True)
        phone.call("c2", "active", NUMBER, app=True)
        phone.calls(described("c2", "active", NUMBER, app=True))
        phone.call("c2", "ended", NUMBER, cause="other", ms=5, app=True)
        phone.call("c7", "ringing", NUMBER)
        await self.quiet(phone)
        self.assertEqual(
            [line for line in self.stderr.getvalue().splitlines() if "call c" in line],
            ["phone: call c2 counts as the call of an app, so no adapter hears of it"],
        )

    async def test_no_op_reaches_the_call_of_an_app(self):
        agent = await self.subscribed()
        phone = await self.up()
        for state, marks in HIDDEN:
            with self.subTest(state=state, marks=marks):
                phone.call("c2", state, NUMBER, **marks)
                phone.call("c7", "ringing", NUMBER)
                await agent.event()
                for op in ("call.answer", "call.end"):
                    self.assertEqual(
                        await agent.call(op, call="c2"), failed("unknown_call")
                    )
                phone.call("c2", "ended", NUMBER, cause="other", ms=None, **marks)
                phone.call("c7", "ended", NUMBER, cause="other", ms=None)
                await agent.event()
        await self.quiet(phone)

    async def test_an_answer_beside_another_call_is_busy(self):
        agent = await self.subscribed()
        phone = await self.up()
        for state, marks in HIDDEN:
            with self.subTest(state=state, marks=marks):
                phone.call("c2", state, NUMBER, **marks)
                phone.call("c7", "ringing", NUMBER)
                await agent.event()
                answering = asyncio.create_task(agent.call("call.answer", call="c7"))
                if state == "ringing":
                    request = await self.asked(phone, "answer", "c7")
                    phone.send(type="result", id=request["id"], outcome="failed")
                    self.assertEqual((await answering)["reason"], "rejected")
                else:
                    self.assertEqual(await answering, failed("busy"))
                    await self.quiet(phone)
                phone.call("c2", "ended", NUMBER, cause="other", ms=None, **marks)
                phone.call("c7", "ended", NUMBER, cause="other", ms=None)
                await agent.event()

    async def test_a_hold_is_no_event(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone.call("c7", "held", NUMBER, explained=True)
        phone.call("c7", "held", NUMBER, explained=False)
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        events = [event["event"] for event in await self.events(agent, 3)]
        self.assertEqual(events, ["ringing", "active", "ended"])
        self.assertEqual([r["event"] for r in self.calls()][1:], ["answered", "ended"])

    async def test_an_end_reaches_a_call_on_hold(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone.call("c7", "held", NUMBER, explained=True)
        await self.quiet(phone)
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        request = await self.asked(phone, "end", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, EXECUTED)


class Link(OwnerSocket):
    async def test_a_new_link_keeps_the_call_that_it_lists(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone = await self.again(phone)
        phone.calls(described("c7", "active", NUMBER, answered=True))
        phone.call("c7", "ended", NUMBER, cause="host", ms=20)
        events = [event["event"] for event in await self.events(agent, 3)]
        self.assertEqual(events, ["ringing", "active", "ended"])
        self.assertEqual(self.calls()[-1]["peer"], "adapter:agent")

    async def test_a_new_link_ends_the_call_that_it_does_not_list(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone = await self.again(phone)
        phone.calls()
        events = await self.events(agent, 3)
        self.assertEqual(events[2], {"event": "ended", "call": "c7", "why": "other"})
        await self.answered(agent, phone, "c8")

    async def test_a_call_that_the_companion_ended_alone_is_told_on_the_new_link(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone = await self.again(phone)
        phone.call("c7", "ended", NUMBER, cause="link", ms=31000)
        phone.calls()
        events = await self.events(agent, 3)
        self.assertEqual(events[2], {"event": "ended", "call": "c7", "why": "link"})
        await self.answered(agent, phone, "c8")
        told = [(e["event"], e["call"]) for e in await self.events(agent, 2)]
        self.assertEqual(told, [("ringing", "c8"), ("active", "c8")])

    async def test_a_new_link_tells_a_call_that_began_while_it_was_down(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone = await self.again(phone)
        phone.calls(described("c7", "ringing", NUMBER))
        self.assertEqual(
            await agent.event(), {"event": "ringing", "call": "c7", "number": NUMBER}
        )

    async def test_a_list_the_owner_cannot_read_closes_the_link(self):
        ringing = described("c7", "ringing")
        ended = described("c7", "ended", answered=False)
        for calls in ("c7", ["c7"], [ended], [ringing], [ringing | {"answered": 1}]):
            with self.subTest(calls=calls):
                phone = await self.up()
                phone.send(type="calls", calls=calls)
                self.assertTrue(await phone.closed())


class Gate(OwnerSocket):
    async def test_an_adapter_that_does_not_require_calls_is_refused(self):
        messenger = await self.adapter("messenger")
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        for op, args in (
            ("call.subscribe", {}),
            ("call.answer", {"call": "c7"}),
            ("call.end", {"call": "c7"}),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    await messenger.request(op, **args),
                    {"ok": False, "error": "adapter 'messenger' requires no calls"},
                )
        await self.quiet(phone)
        self.assertEqual(messenger.pending(), 0)


class Record(OwnerSocket):
    async def test_a_call_is_recorded_when_it_rings_is_answered_and_ends(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        phone.call("c7", "ended", NUMBER, cause="host", ms=184200)
        await self.events(agent, 3)
        number = self.recorded.audit.hash(NUMBER)
        call = {"kind": "call", "device": "phone", "call": "c7", "number": number}
        self.assertEqual(
            self.calls(),
            [
                call | {"event": "ringing"},
                call | {"event": "answered", "peer": "adapter:agent"},
                call
                | {
                    "event": "ended",
                    "peer": "adapter:agent",
                    "why": "adapter",
                    "ms": 184200,
                },
            ],
        )

    async def test_a_call_that_nobody_answered_has_no_peer_and_no_time(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing")
        phone.call("c7", "ended", cause="remote", ms=None)
        await self.events(agent, 2)
        call = {"kind": "call", "device": "phone", "call": "c7"}
        self.assertEqual(
            self.calls(),
            [call | {"event": "ringing"}, call | {"event": "ended", "why": "remote"}],
        )

    async def test_an_outgoing_call_is_recorded_and_one_of_an_app_is_not(self):
        phone = await self.up()
        for marks in ({"dialed": True}, {"app": True}, {"app": True, "dialed": True}):
            for state in ("dialing", "active"):
                phone.call("c2", state, NUMBER, **marks)
            phone.call("c2", "ended", NUMBER, cause="other", ms=700, **marks)
        await self.quiet(phone)
        self.assertEqual(
            [(r["event"], r.get("peer"), r.get("ms")) for r in self.calls()],
            [("dialed", None, None), ("answered", None, None), ("ended", None, 700)],
        )

    async def test_an_answer_that_failed_leaves_no_holder(self):
        agent = await self.subscribed()
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        answering = asyncio.create_task(agent.call("call.answer", call="c7"))
        request = await self.asked(phone, "answer", "c7")
        phone.send(type="result", id=request["id"], outcome="failed", reason="gone")
        await answering
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        await self.events(agent, 2)
        self.assertNotIn("peer", self.calls()[-1])

    async def test_the_number_reaches_neither_sink_and_no_log_line(self):
        agent = await self.subscribed()
        phone = await self.up()
        await self.answered(agent, phone, "c7")
        ending = asyncio.create_task(agent.call("call.end", call="c7"))
        request = await self.asked(phone, "end", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        await ending
        phone.call("c7", "ended", NUMBER, cause="host", ms=1500)
        phone = await self.again(phone)
        phone.calls(described("c8", "ringing", NUMBER))
        phone.send(type="call", **described("c8", "ringing") | {"number": [NUMBER]})
        self.assertTrue(await phone.closed())
        events = await self.events(agent, 4)
        self.assertEqual(events[0]["number"], NUMBER)
        written = self.written()
        self.assertEqual(len(self.calls()), 4)
        self.assertIn(self.recorded.audit.hash(NUMBER).encode(), written)
        self.assertNotIn(NUMBER.encode(), written)
        self.assertNotIn(NUMBER.removeprefix("+").encode(), written)
        self.assertNotIn(NUMBER.removeprefix("+"), self.stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
