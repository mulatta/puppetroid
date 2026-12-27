import asyncio
import copy
import json
import unittest
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any
from unittest import mock

from audio_helper.clock import Clock
from fakecompanion import WAIT, Adapter, Phone, described
from fakelink import FakeLink
from fakephone import FakeApp, FakePhone
from test_call_audio import LINKED, Linked
from test_call_ops import CONFIG, EXECUTED, NUMBER, OwnerSocket, failed

from puppetroid import companion, owner
from puppetroid.adapter import Connection, calls
from puppetroid.adapter.frames import Audio, Start
from puppetroid.audio import UNATTENDED
from puppetroid.model import COMPANION, Apk, AppSpec, Desired
from puppetroid.reconcile import IN_CALL, Outcome, reconcile_run

REQUEST = "0123456789abcdef0123456789abcdef"
OTHER = "fedcba9876543210fedcba9876543210"
UNKNOWN = {"outcome": "unknown"}
RING, LONGEST = 40, 600
DIALS: dict[str, Any] = copy.deepcopy(LINKED)
DIALS["devices"]["phone"]["dial"] = {"ring": RING, "longest": LONGEST}


def dialed(
    call: str,
    state: str,
    request: str | None = REQUEST,
    number: str | None = NUMBER,
) -> dict[str, Any]:
    marked = {} if request is None else {"request": request}
    return described(call, state, number, dialed=True) | marked


class Dials(Linked):
    config = DIALS

    async def ready(self) -> tuple[Adapter, Phone]:
        phone = await self.up()
        agent = await self.adapter()
        await agent.call("call.subscribe")
        return agent, phone

    def dial(self, agent: Adapter, request: str = REQUEST) -> asyncio.Task[Any]:
        async def result() -> Any:
            answer = await agent.request("call.dial", number=NUMBER, request=request)
            return answer["result"]

        return asyncio.create_task(result())

    async def passes(
        self, phone: Phone, seconds: int, link: FakeLink | None = None
    ) -> None:
        for _ in range(seconds):
            phone.send(type="pong")
            if link is not None:
                await link.exchange(b"\x01\x00")
            await asyncio.sleep(1)

    async def sent(self, phone: Phone, request: str = REQUEST) -> dict[str, Any]:
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual(
            {k: v for k, v in asked.items() if k != "id"},
            {"type": "dial", "number": NUMBER, "request": request},
        )
        return asked

    async def unknown(self, agent: Adapter, phone: Phone) -> None:
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        await self.passes(phone, companion.DIAL_WAIT)
        self.assertEqual(await dialing, UNKNOWN)

    async def nobodys(self, agent: Adapter, phone: Phone, call: str = "c9") -> None:
        self.assertEqual(
            await agent.event(), {"event": "dialing", "call": call, "request": None}
        )
        self.assertEqual(
            await calls.audio(await self.agent(), call), calls.Failed("not_holder")
        )
        await self.passes(phone, UNATTENDED - 1)
        await self.quiet(phone)
        await self.passes(phone, 1)
        await self.asked(phone, "end", call)

    async def rings_there(self, call: str = "c9") -> tuple[Adapter, Phone]:
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        phone.send(type="call", **dialed(call, "dialing"))
        self.assertEqual(await dialing, EXECUTED | {"call": call})
        self.assertEqual(
            await agent.event(), {"event": "dialing", "call": call, "request": REQUEST}
        )
        return agent, phone


class Dialing(Dials):
    async def test_a_dial_reaches_the_phone_and_answers_with_the_call(self):
        agent, phone = await self.rings_there()
        phone.send(type="call", **dialed("c9", "active"))
        self.assertEqual(
            await agent.event(), {"event": "active", "call": "c9", "request": REQUEST}
        )
        phone.send(type="call", **dialed("c9", "ended"), cause="remote", ms=1200)
        self.assertEqual(
            await agent.event(),
            {"event": "ended", "call": "c9", "why": "remote", "request": REQUEST},
        )

    async def test_the_call_may_show_before_the_phones_result(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        self.assertEqual(await dialing, EXECUTED | {"call": "c9"})
        phone.send(type="result", id=asked["id"], outcome="executed")
        await self.quiet(phone)

    async def test_a_number_takes_digits_after_one_plus_at_most(self):
        agent, phone = await self.ready()
        for number in ("*21*5550100#", "#31#5550100", "555-0100", "+", "++1", "1+2"):
            with self.subTest(number=number):
                answer = await agent.request("call.dial", number=number, request=OTHER)
                self.assertEqual(
                    answer["error"], "number is not digits after at most one +"
                )
        await self.quiet(phone)

    async def test_a_request_is_32_hex_digits(self):
        agent, phone = await self.ready()
        for request in ("table-1", REQUEST.upper(), REQUEST[:-1], REQUEST + "0"):
            with self.subTest(request=request):
                answer = await agent.request(
                    "call.dial", number=NUMBER, request=request
                )
                self.assertEqual(answer["error"], "request is not 32 hex digits")
        await self.quiet(phone)

    async def test_no_dial_beside_a_call(self):
        agent, phone = await self.ready()
        for other in (
            described("c1", "ringing", NUMBER),
            described("c2", "active", NUMBER),
            described("c3", "dialing", NUMBER, dialed=True),
            described("c4", "active", None, app=True),
        ):
            with self.subTest(other=other):
                phone.send(type="call", **other)
                self.assertEqual(await self.dial(agent), failed("busy"))
                phone.send(
                    type="call", **other | {"state": "ended"}, cause="other", ms=None
                )
        await self.quiet(phone)

    async def test_one_dial_at_a_time(self):
        agent, phone = await self.ready()
        first = self.dial(agent)
        await self.sent(phone)
        self.assertEqual(await self.dial(agent, OTHER), failed("busy"))
        await self.quiet(phone)
        first.cancel()

    async def test_no_answer_while_a_dial_is_on_its_way(self):
        agent, phone = await self.ready()
        first = self.dial(agent)
        await self.sent(phone)
        phone.call("c1", "ringing", NUMBER)
        await agent.event()
        self.assertEqual(await agent.call("call.answer", call="c1"), failed("busy"))
        await self.quiet(phone)
        first.cancel()

    async def test_a_refusal_of_the_phone_is_told_with_its_text(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(
            type="result", id=asked["id"], outcome="failed", reason="emergency number"
        )
        asked_at = asyncio.get_running_loop().time()
        self.assertEqual(
            await dialing, failed("rejected") | {"detail": "emergency number"}
        )
        self.assertEqual(asyncio.get_running_loop().time(), asked_at)
        self.assertEqual(agent.pending(), 0)

    async def test_a_dial_whose_call_does_not_show_is_unknown_and_is_not_sent_again(
        self,
    ):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        await self.passes(phone, companion.DIAL_WAIT)
        self.assertEqual(await dialing, UNKNOWN)
        await self.quiet(phone)
        self.assertEqual(agent.pending(), 0)

    async def test_a_call_that_shows_after_unknown_is_nobodys(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        await self.nobodys(agent, phone)

    async def test_a_call_that_shows_as_the_time_is_up_is_told_as_the_dial_was(self):
        agent, phone = await self.ready()
        loop = asyncio.get_running_loop()
        assert isinstance(loop, Clock)
        for call, busy in (("c1", 0), ("c2", 1), ("c3", 2)):
            with self.subTest(busy=busy):
                dialing = self.dial(agent)
                await self.sent(phone)
                await self.passes(phone, companion.DIAL_WAIT - 1)
                phone.send(type="call", **dialed(call, "dialing"))
                loop.selector.passed += busy
                named = (await agent.event())["request"] == REQUEST
                self.assertEqual(
                    await dialing, EXECUTED | {"call": call} if named else UNKNOWN
                )
                phone.send(type="call", **dialed(call, "ended"), cause="other", ms=None)
                await agent.event()

    async def test_a_call_with_another_number_than_the_dialed_one_is_nobodys(self):
        agent, phone = await self.ready()
        for call, number in (
            ("c1", "+15550100124"),
            ("c2", "5550100123"),
            ("c3", None),
        ):
            with self.subTest(number=number):
                dialing = self.dial(agent)
                await self.sent(phone)
                other = dialed(call, "dialing", number=number)
                phone.send(type="call", **other)
                await self.nobodys(agent, phone, call)
                self.assertEqual(await dialing, UNKNOWN)
                await self.logged(
                    f"call {call} went out after a dial of another number"
                )
                phone.send(
                    type="call", **other | {"state": "ended"}, cause="host", ms=1
                )
                await agent.event()
        self.assertNotIn("5550100", self.stderr.getvalue())

    async def test_the_log_says_how_the_number_of_a_call_differs_from_the_dialed_one(
        self,
    ):
        agent, phone = await self.ready()
        local = (
            "13 characters, 11 digits, no + in front, "
            "for 12 characters, 11 digits, a + in front. "
            "The last 4 digits are the same"
        )
        forms = (("c1", "010-5555-0123", local), ("c2", None, "no number"))
        for call, number, form in forms:
            dialing = self.dial(agent)
            await self.sent(phone)
            phone.send(type="call", **dialed(call, "dialing", number=number))
            await self.passes(phone, companion.DIAL_WAIT)
            self.assertEqual(await dialing, UNKNOWN)
            self.assertIn(
                f"phone: call {call} went out after a dial of another number: {form}\n",
                self.stderr.getvalue(),
            )
            phone.send(type="call", **dialed(call, "ended"), cause="host", ms=1)
            await self.passes(phone, 1)
            await phone.receive()
        self.assertNotIn("5550", self.stderr.getvalue())

    async def test_the_log_names_a_call_that_shows_after_unknown(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        await agent.event()
        phone.send(type="call", **dialed("c8", "dialing", None))
        await agent.event()
        self.assertIn(
            "phone: call c9 went out for a dial that does not wait any more\n",
            self.stderr.getvalue(),
        )
        self.assertNotIn("call c8", self.stderr.getvalue())

    async def test_a_second_dial_goes_out_after_unknown_and_takes_no_older_call(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        dialing = self.dial(agent, OTHER)
        await self.sent(phone, OTHER)
        late = dialed("c8", "dialing", OTHER, "+15550100124")
        phone.send(type="call", **late)
        self.assertEqual(
            await agent.event(), {"event": "dialing", "call": "c8", "request": None}
        )
        phone.send(type="call", **late | {"state": "ended"}, cause="other", ms=None)
        await agent.event()
        await self.passes(phone, companion.DIAL_WAIT)
        self.assertEqual(await dialing, UNKNOWN)
        dialing = self.dial(agent)
        await self.sent(phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        self.assertEqual(await dialing, EXECUTED | {"call": "c9"})

    async def test_a_late_call_beside_an_answered_one_takes_nothing_from_it(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        await self.answered(agent, phone, "c1")
        await self.events(agent, 2)
        link = await self.sounding()
        audio = await self.opened(await self.agent(), "c1")
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 2), [Start(8000), Audio(b"\x02\x00")])
        phone.send(type="call", **dialed("c9", "dialing"))
        self.assertIsNone((await agent.event())["request"])
        await link.exchange(b"\x03\x00")
        phone.call("c1", "held", NUMBER, explained=True)
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        await link.exchange(b"\x04\x00")
        await self.passes(phone, UNATTENDED, link)
        await self.asked(phone, "end", "c9")
        phone.send(type="call", **dialed("c9", "ended"), cause="host", ms=1)
        await agent.event()
        phone.call("c1", "active", NUMBER)
        await self.passes(phone, 1)
        await link.exchange(b"\x05\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x05\x00")])
        await audio.close()
        await self.passes(phone, UNATTENDED - 1, link)
        await self.quiet(phone)
        await self.passes(phone, 1, link)
        await self.asked(phone, "end", "c1")

    async def test_a_link_that_breaks_after_the_dial_is_unknown_and_dials_no_more(
        self,
    ):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        phone = await self.again(phone)
        self.assertEqual(await dialing, UNKNOWN)
        phone.calls(dialed("c9", "dialing"))
        await self.nobodys(agent, phone)

    async def test_a_link_that_breaks_after_android_took_the_dial_is_unknown(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="executed")
        await self.quiet(phone)
        phone = await self.again(phone)
        phone.calls(dialed("c9", "dialing"))
        self.assertEqual(await dialing, UNKNOWN)
        self.assertIsNone((await agent.event())["request"])
        await self.quiet(phone)

    async def test_a_named_call_keeps_its_name_over_a_new_link(self):
        agent, phone = await self.rings_there()
        phone = await self.again(phone)
        phone.calls(dialed("c9", "active"))
        self.assertEqual(
            await agent.event(), {"event": "active", "call": "c9", "request": REQUEST}
        )

    async def test_a_refusal_of_the_phone_stands_when_the_link_closes_after_it(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="failed", reason="busy")
        phone.close()
        self.assertEqual(await dialing, failed("rejected") | {"detail": "busy"})

    async def test_a_refusal_of_the_phone_stands_when_a_bad_line_follows_it(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        asked = await self.sent(phone)
        phone.send(type="result", id=asked["id"], outcome="failed", reason="busy")
        phone.send_raw(b"{}\n")
        self.assertEqual(await dialing, failed("rejected") | {"detail": "busy"})

    async def test_a_call_that_shows_stands_when_the_link_ends_after_it(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        phone.close()
        self.assertEqual(await dialing, EXECUTED | {"call": "c9"})

    async def test_a_call_that_is_over_at_its_first_sight_answers_the_dial(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        phone.send(type="call", **dialed("c9", "ended"), cause="other", ms=None)
        self.assertEqual(await dialing, EXECUTED | {"call": "c9"})
        self.assertEqual(
            await agent.event(),
            {"event": "ended", "call": "c9", "why": "other", "request": REQUEST},
        )
        self.assertEqual(self.calls()[-1]["peer"], "adapter:agent")

    async def test_a_call_that_began_and_ended_with_no_link_is_told_by_its_end(self):
        agent, phone = await self.ready()
        phone.send(type="call", **dialed("c9", "ended"), cause="link", ms=None)
        self.assertEqual(
            await agent.event(),
            {"event": "ended", "call": "c9", "why": "link", "request": None},
        )

    async def test_sixteen_ends_that_the_next_link_repeats_are_told_once(self):
        agent, phone = await self.ready()
        kept = [f"e{n}" for n in range(16)]
        for _ in range(2):
            for call in kept:
                phone.send(type="call", **dialed(call, "ended"), cause="link", ms=None)
            phone = await self.again(phone)
        phone.calls()
        phone.call("c1", "ringing", NUMBER)
        events = [event["call"] for event in await self.events(agent, 17)]
        self.assertEqual(events, [*kept, "c1"])

    async def test_an_outgoing_call_without_a_request_is_told_and_can_be_ended(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        phone.send(type="call", **dialed("c8", "dialing", None))
        call = {"call": "c8", "request": None}
        self.assertEqual(await agent.event(), {"event": "dialing"} | call)
        self.assertEqual(self.owner.audio_links["phone"].wanted.name, "UP")
        self.assertEqual(
            await calls.audio(await self.agent(), "c8"), calls.Failed("not_holder")
        )
        ending = asyncio.create_task(agent.call("call.end", call="c8"))
        asked = await self.asked(phone, "end", "c8")
        phone.send(type="result", id=asked["id"], outcome="executed")
        self.assertEqual(await ending, EXECUTED)
        phone.send(type="call", **dialed("c8", "active", None))
        self.assertEqual(await agent.event(), {"event": "active"} | call)
        phone.send(type="call", **dialed("c8", "ended", None), cause="host", ms=5)
        self.assertEqual(
            await agent.event(), {"event": "ended", "why": "adapter"} | call
        )
        await self.passes(phone, companion.DIAL_WAIT)
        self.assertEqual(await dialing, UNKNOWN)

    async def test_an_outgoing_call_that_no_adapter_holds_ends(self):
        agent, phone = await self.ready()
        for call, state, request in (
            ("c1", "dialing", None),
            ("c2", "active", None),
            ("c3", "dialing", OTHER),
            ("c4", "active", OTHER),
        ):
            with self.subTest(request=request, state=state):
                phone.send(type="call", **dialed(call, state, request))
                self.assertEqual((await agent.event())["event"], state)
                await self.passes(phone, UNATTENDED - 1)
                await self.quiet(phone)
                await self.passes(phone, 1)
                await self.asked(phone, "end", call)
                over = dialed(call, "ended", request)
                phone.send(type="call", **over, cause="host", ms=None)
                self.assertEqual((await agent.event())["why"], "unattended")

    async def test_a_later_subscription_lists_a_dialed_call_in_its_state(self):
        _, phone = await self.rings_there()
        late = await self.adapter()
        await late.call("call.subscribe")
        self.assertEqual(
            await late.event(), {"event": "dialing", "call": "c9", "request": REQUEST}
        )
        phone.send(type="call", **dialed("c9", "active"))
        await late.event()
        later = await self.adapter()
        await later.call("call.subscribe")
        self.assertEqual(
            await later.event(), {"event": "active", "call": "c9", "request": REQUEST}
        )

    async def test_an_incoming_call_tells_of_no_request(self):
        agent, phone = await self.ready()
        phone.call("c1", "ringing", NUMBER)
        await agent.event()
        phone.call("c1", "active", NUMBER)
        self.assertEqual(await agent.event(), {"event": "active", "call": "c1"})

    async def test_an_end_hangs_up_a_call_that_still_rings_there(self):
        agent, phone = await self.rings_there()
        ending = asyncio.create_task(agent.call("call.end", call="c9", held=True))
        asked = await self.asked(phone, "end", "c9")
        phone.send(type="result", id=asked["id"], outcome="executed")
        self.assertEqual(await ending, EXECUTED)
        phone.send(type="call", **dialed("c9", "ended"), cause="host", ms=None)
        self.assertEqual(
            await agent.event(),
            {"event": "ended", "call": "c9", "why": "adapter", "request": REQUEST},
        )

    async def test_the_owner_ends_a_call_that_rings_past_the_limit(self):
        agent, phone = await self.rings_there()
        await self.passes(phone, RING - 1)
        await self.quiet(phone)
        await self.passes(phone, 1)
        asked = await self.asked(phone, "end", "c9")
        phone.send(type="result", id=asked["id"], outcome="executed")
        phone.send(type="call", **dialed("c9", "ended"), cause="host", ms=None)
        self.assertEqual(
            await agent.event(),
            {"event": "ended", "call": "c9", "why": "limit", "request": REQUEST},
        )
        self.assertEqual(self.calls()[-1]["why"], "limit")

    async def test_the_owner_ends_a_dialed_call_that_lasts_past_the_limit(self):
        agent, phone = await self.rings_there()
        link = await self.sounding()
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        audio = await self.opened(await self.agent(), "c9")
        await self.passes(phone, LONGEST - 1, link)
        await self.quiet(phone)
        await self.passes(phone, 1, link)
        await self.asked(phone, "end", "c9")
        await self.gone(audio)

    async def test_the_ring_limit_does_not_end_a_call_that_became_active(self):
        agent, phone = await self.rings_there()
        link = await self.sounding()
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        await self.opened(await self.agent(), "c9")
        await self.passes(phone, RING + 5, link)
        await self.quiet(phone)

    async def test_a_dialed_call_carries_audio_once_it_is_active(self):
        agent, phone = await self.rings_there()
        link = await self.sounding()
        audio = await self.opened(await self.agent(), "c9")
        self.assertEqual(await link.exchange(b"\x01\x00"), bytes(2))
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        self.assertEqual(await link.exchange(b"\x02\x00"), bytes(2))
        self.assertEqual(await self.frames(audio, 2), [Start(8000), Audio(b"\x02\x00")])

    async def test_the_audio_ends_with_the_connection_that_dialed_the_call(self):
        agent, phone = await self.rings_there()
        link = await self.sounding()
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        audio = await self.opened(await self.agent(), "c9")
        self.assertEqual(await link.exchange(b"\x02\x00"), bytes(2))
        await audio.play(b"\x11" * 16000)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x01\x00") != b"\x11\x11":
                pass
        await agent.close()
        await asyncio.sleep(0.05)
        self.assertEqual(await link.exchange(bytes(320)), bytes(320))
        await self.gone(audio)
        self.assertEqual(
            await calls.audio(await self.agent(), "c9"), calls.Failed("not_holder")
        )
        await self.passes(phone, UNATTENDED - 1)
        await self.quiet(phone)
        await self.passes(phone, 1)
        await self.asked(phone, "end", "c9")

    async def test_a_call_that_shows_as_the_connection_of_its_dial_closes_has_no_audio(
        self,
    ):
        agent, phone = await self.ready()
        await self.sounding()
        dialing = self.dial(agent)
        await self.sent(phone)
        placing = self.owner.companions["phone"].placing
        assert placing is not None
        self.owner.companions["phone"].control_closed(placing.control)
        phone.send(type="call", **dialed("c9", "dialing"))
        await agent.event()
        phone.send(type="call", **dialed("c9", "active"))
        await agent.event()
        self.assertEqual(
            await calls.audio(await self.agent(), "c9"), calls.Failed("not_holder")
        )
        dialing.cancel()

    async def test_a_dialed_call_keeps_the_audio_link_up(self):
        await self.rings_there()
        link = self.owner.audio_links["phone"]
        self.assertEqual(link.wanted.name, "UP")

    async def test_a_dialed_call_of_an_owner_before_this_one_has_no_holder(self):
        agent, phone = await self.ready()
        phone.send(type="call", **dialed("c9", "dialing", OTHER))
        self.assertEqual(
            await agent.event(), {"event": "dialing", "call": "c9", "request": None}
        )
        self.assertEqual(
            await calls.audio(await self.agent(), "c9"), calls.Failed("not_holder")
        )
        self.assertEqual(self.owner.audio_links["phone"].wanted.name, "UP")

    async def test_the_records_hold_the_number_as_its_hash_only(self):
        agent, phone = await self.rings_there()
        phone.send(type="call", **dialed("c9", "ended"), cause="remote", ms=None)
        await agent.event()
        hashed = self.owner.audit.hash(NUMBER)
        ops = [r for r in self.recorded.records("op") if r["op"] == "call.dial"]
        self.assertEqual(ops[-1]["args"], {"number": hashed, "request": REQUEST})
        self.assertEqual(ops[-1]["result"], "executed")
        placed = self.calls()[-2]
        self.assertEqual(
            (placed["event"], placed["number"], placed["peer"]),
            ("dialed", hashed, "adapter:agent"),
        )
        written = json.dumps(self.recorded.records()) + self.stderr.getvalue()
        self.assertNotIn(NUMBER, written)
        self.assertNotIn(NUMBER.lstrip("+"), written)


class Installing(Dials):
    apk = Path("/apk/companion.apk")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.device = FakePhone(
            apps={COMPANION: FakeApp(19)}, apks={self.apk: (COMPANION, FakeApp(20))}
        )
        self.new: Desired | None = None
        self.during: Callable[[], None] = lambda: None
        install = self.device.install

        def installed(apk: Path) -> None:
            self.during()
            install(apk)

        self.device.install = installed

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        if self.new is None:
            return Outcome([])
        return Outcome(
            reconcile_run(self.device, self.new, hold).findings, observed=False
        )

    async def reconciled(self) -> list[str | None]:
        self.new = Desired(apps={COMPANION: AppSpec("installed", Apk(self.apk, 20))})
        _, findings = await self.owner.reconcile_now("phone")
        return [finding.detail for finding in findings]

    async def held_back(self) -> None:
        self.assertEqual(await self.reconciled(), [IN_CALL])
        self.assertEqual(self.device.apps[COMPANION].version, 19)

    async def installs(self) -> None:
        self.assertEqual(await self.reconciled(), [])
        self.assertEqual(self.device.apps[COMPANION].version, 20)

    async def test_a_dial_holds_an_install_for_a_minute_whatever_came_of_it(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        await dialing
        phone.send(type="call", **dialed("c9", "ended"), cause="other", ms=None)
        await self.passes(phone, 59)
        await self.held_back()
        await self.passes(phone, 1)
        await self.installs()

    async def test_a_dial_that_a_broken_link_took_along_holds_an_install(self):
        agent, phone = await self.ready()
        dialing = self.dial(agent)
        await self.sent(phone)
        await self.again(phone)
        self.assertEqual(await dialing, UNKNOWN)
        await self.held_back()

    async def test_a_call_holds_an_install_until_it_is_over(self):
        _, phone = await self.rings_there()
        link = await self.sounding()
        phone.send(type="call", **dialed("c9", "active"))
        await self.opened(await self.agent(), "c9")
        await self.passes(phone, 61, link)
        await self.held_back()
        phone.send(type="call", **dialed("c9", "ended"), cause="remote", ms=None)
        await self.passes(phone, 1)
        await self.installs()

    async def test_no_companion_is_installed_beside_the_call_of_an_app(self):
        _, phone = await self.ready()
        phone.send(type="call", **described("c4", "active", None, app=True))
        await self.passes(phone, 1)
        await self.held_back()

    def while_the_owner_looks(self, does: Callable[[], Awaitable[None]]) -> Any:
        shell, loop = self.device.shell, asyncio.get_running_loop()

        def looked(*command: str) -> str:
            out = shell(*command)
            if command == ("dumpsys", "telephony.registry"):
                asyncio.run_coroutine_threadsafe(does(), loop).result(WAIT)
            return out

        return mock.patch.object(self.device, "shell", looked)

    async def test_a_call_that_is_reported_while_the_owner_looks_holds_the_install(
        self,
    ):
        _, phone = await self.ready()

        async def reported(call: dict[str, Any]) -> None:
            phone.send(type="call", **call)
            while not self.owner.companions["phone"].has_a_call:
                await asyncio.sleep(0)

        for id, state, number, app in (
            ("c4", "active", None, True),
            ("c1", "ringing", NUMBER, False),
        ):
            with self.subTest(call=id):
                call = described(id, state, number, app=app)
                with self.while_the_owner_looks(partial(reported, call)):
                    await self.held_back()
                over = described(id, "ended", number, app=app)
                phone.send(type="call", **over, cause="remote", ms=None)
                await self.passes(phone, 1)
        await self.installs()

    async def test_a_companion_that_a_reload_made_while_the_owner_looks_is_asked(
        self,
    ):
        await self.ready()
        looks = 0

        async def reloaded() -> None:
            nonlocal looks
            looks += 1
            if looks == 1:
                self.reloaded()
                phone = await OwnerSocket.up(self)
                phone.calls(described("c4", "active", None, app=True))

        with self.while_the_owner_looks(reloaded):
            await self.held_back()
        self.assertEqual(looks, 2)

    async def test_an_install_that_is_held_back_blocks_no_dial(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        await self.held_back()
        dialing = self.dial(agent, OTHER)
        await self.sent(phone, OTHER)
        dialing.cancel()

    async def test_an_owner_that_just_started_reads_the_calls_before_it_installs(self):
        installing = asyncio.create_task(self.reconciled())
        phone = await OwnerSocket.up(self)
        phone.calls(dialed("c9", "dialing"))
        self.assertEqual(await installing, [IN_CALL])
        self.assertEqual(self.device.apps[COMPANION].version, 19)

    async def test_a_companion_that_lists_no_calls_is_installed_after_the_limit(self):
        with mock.patch.object(owner, "LIST_WAIT", 0):
            await self.installs()

    async def meanwhile(self, asks: Callable[[], Awaitable[Any]]) -> Any:
        loop = asyncio.get_running_loop()
        answers: list[Any] = []

        async def asked() -> Any:
            return await asks()

        def during() -> None:
            answers.append(asyncio.run_coroutine_threadsafe(asked(), loop).result(WAIT))

        self.during = during
        await self.installs()
        return answers[0]

    async def test_the_owner_dials_nothing_while_a_companion_installs(self):
        agent, phone = await self.ready()
        self.assertEqual(await self.meanwhile(lambda: self.dial(agent)), failed("busy"))
        await self.quiet(phone)
        dialing = self.dial(agent)
        await self.sent(phone)
        dialing.cancel()

    async def test_the_owner_answers_nothing_while_a_companion_installs(self):
        agent, phone = await self.ready()

        async def answer() -> Any:
            phone.call("c1", "ringing", NUMBER)
            await agent.event()
            return await agent.call("call.answer", call="c1")

        self.assertEqual(await self.meanwhile(answer), failed("busy"))
        await self.quiet(phone)

    def reloaded(self) -> None:
        without = CONFIG | {"devices": {"phone": {}}, "adapters": {}}
        self.path.write_text(json.dumps(without))
        self.assertTrue(self.owner.load())
        self.assertNotIn("phone", self.owner.companions)
        self.path.write_text(json.dumps(CONFIG))
        self.assertTrue(self.owner.load())

    async def test_a_reload_lets_no_answer_out_while_a_companion_installs(self):
        await self.ready()

        async def answer() -> Any:
            self.reloaded()
            phone = await self.up()
            phone.calls()
            agent = await self.subscribed()
            phone.call("c1", "ringing", NUMBER)
            await agent.event()
            return await agent.call("call.answer", call="c1")

        self.assertEqual(await self.meanwhile(answer), failed("busy"))

    async def test_an_install_asks_the_companion_that_a_reload_made_meanwhile(self):
        async def reloads_and_expires() -> bool:
            self.reloaded()
            phone = await OwnerSocket.up(self)
            phone.calls(described("c4", "active", None, app=True))
            raise TimeoutError

        await OwnerSocket.up(self)
        waited = self.owner.companions["phone"].knows_calls
        with mock.patch.object(waited, "wait", reloads_and_expires):
            await self.held_back()

    async def test_a_reload_forgets_no_dial_that_holds_an_install(self):
        agent, phone = await self.ready()
        await self.unknown(agent, phone)
        self.reloaded()
        (await self.up()).calls()
        await self.held_back()


class LibraryDials(Dials):
    async def test_the_library_dials_and_tells_the_events_of_the_call(self):
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        request = calls.new_request()
        dialing = asyncio.create_task(calls.dial(agent, NUMBER, request))
        await self.sent(phone, request)
        phone.send(type="call", **dialed("c9", "dialing", request))
        self.assertEqual(await dialing, calls.Dialed("c9"))
        self.assertEqual(await self.any_event(agent), calls.Dialing("c9", request))
        phone.send(type="call", **dialed("c9", "active", request))
        self.assertEqual(await self.any_event(agent), calls.DialedActive("c9", request))
        phone.send(type="call", **dialed("c9", "ended", request), cause="remote", ms=5)
        self.assertEqual(
            await self.any_event(agent), calls.DialedEnded("c9", request, "remote")
        )
        phone.send(type="call", **dialed("c8", "dialing", None))
        self.assertEqual(await self.any_event(agent), calls.Dialing("c8", None))
        phone.send(type="call", **dialed("c8", "ended", None), cause="other", ms=None)
        self.assertEqual(
            await self.any_event(agent), calls.DialedEnded("c8", None, "other")
        )
        phone.call("c1", "ringing", NUMBER)
        self.assertEqual(await self.any_event(agent), calls.Ringing("c1", NUMBER))
        phone.call("c1", "active", NUMBER)
        self.assertEqual(await self.any_event(agent), calls.Active("c1"))
        phone.call("c1", "ended", NUMBER, cause="remote", ms=5)
        self.assertEqual(await self.any_event(agent), calls.Ended("c1", "remote"))

    async def test_the_events_of_today_tell_of_no_dialed_call(self):
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        dialing = asyncio.create_task(calls.dial(agent, NUMBER, REQUEST))
        await self.sent(phone)
        phone.send(type="call", **dialed("c9", "dialing"))
        await dialing
        phone.send(type="call", **dialed("c9", "active"))
        phone.send(type="call", **dialed("c9", "ended"), cause="host", ms=5)
        phone.call("c1", "ringing", NUMBER)
        self.assertEqual(await self.event(agent), calls.Ringing("c1", NUMBER))

    async def any_event(self, agent: Connection) -> calls.AnyEvent:
        return await asyncio.wait_for(calls.any_event(agent), WAIT)

    async def test_the_library_tells_a_dial_that_stays_unknown(self):
        phone = await self.up()
        agent = await self.agent()
        dialing = asyncio.create_task(calls.dial(agent, NUMBER, REQUEST))
        await self.sent(phone)
        await self.passes(phone, companion.DIAL_WAIT)
        self.assertEqual(await dialing, calls.Unknown())

    async def test_the_library_tells_why_the_owner_dialed_nothing(self):
        phone = await self.up()
        agent = await self.agent()
        phone.call("c1", "ringing", NUMBER)
        self.assertEqual(await calls.dial(agent, NUMBER, REQUEST), calls.Failed("busy"))


class WithoutTheLink(Dials):
    fake_helper = False

    async def test_no_dial_without_an_audio_link(self):
        phone = await self.up()
        phone.calls()
        agent = await self.adapter()
        self.assertEqual(await self.dial(agent), failed("no_audio_link"))
        await self.quiet(phone)

    async def test_no_dial_before_the_phone_listed_its_calls(self):
        phone = await self.up()
        agent = await self.adapter()
        self.assertEqual(await self.dial(agent), failed("not_connected"))
        await self.quiet(phone)


class NotDeclared(Linked):
    async def test_a_device_that_declares_no_dial_dials_nothing(self):
        phone = await self.up()
        agent = await self.adapter()
        answer = await agent.call("call.dial", number=NUMBER, request=REQUEST)
        self.assertEqual(answer, failed("not_declared"))
        await self.quiet(phone)


class Config(OwnerSocket):
    async def test_dial_needs_an_audio_link(self):
        config: dict[str, Any] = copy.deepcopy(CONFIG)
        config["devices"]["phone"]["dial"] = {"ring": RING, "longest": LONGEST}
        self.path.write_text(json.dumps(config))
        self.assertFalse(self.owner.load())
        self.assertIn("devices.phone.dial: needs audioLink", self.stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
