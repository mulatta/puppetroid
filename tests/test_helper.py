import asyncio
import copy
import json
import subprocess
import unittest
from typing import Any
from unittest import mock

from fakeadb import FakeAdb
from fakecompanion import WAIT, Phone
from test_bond import ADDRESS, DUMP, ENDS, HOST, OTHER, PHONE, Radio, devices
from test_call_audio import CHUNK, LINKED, RATE, Linked, tone
from test_calls import companion

from puppetroid import audio as audio_module
from puppetroid import companion as companion_module
from puppetroid import helper
from puppetroid.adapter import Connection, calls, frames
from puppetroid.adapter.calls import Failed
from puppetroid.adapter.frames import Audio, Frame, Start, Stop, Tell
from puppetroid.config import ConfigError
from puppetroid.helper import Helper
from puppetroid.model import COMPANION, Finding, Reason
from puppetroid.owner import run_device
from puppetroid.peer import AdapterUser, Peers
from puppetroid.reconcile import CommandFailed, Outcome
from puppetroid.tell import (
    Asked,
    CarriedNothing,
    Confirm,
    Ends,
    FromHelper,
    LinkState,
    Moved,
    Pair,
    Refuse,
    Removed,
    ToHelper,
    Want,
    tell,
    to_helper,
)
from puppetroid.turn import Lease

OWN = 990
DIALED = "5550100"
REQUEST = "0123456789abcdef0123456789abcdef"
UIDS = {
    "root": 0,
    "puppetroid": OWN,
    "messenger": 2001,
    "alice": 3001,
    "audio": 4001,
    "radio": 4002,
    "sound": 4001,
}


class FakeHelper:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer

    def send(self, frame: Frame) -> None:
        self.writer.write(frames.encode(frame))

    def tell(self, message: FromHelper) -> None:
        self.send(tell(message))

    async def told(self) -> ToHelper:
        frame = await self.frame()
        assert isinstance(frame, Tell), frame
        return to_helper(frame)

    async def frame(self) -> Frame | None:
        return await asyncio.wait_for(frames.read(self.reader), WAIT)

    async def exchange(self, samples: bytes) -> bytes:
        self.send(Audio(samples))
        while isinstance(answer := await self.frame(), Tell):
            pass
        assert isinstance(answer, Audio), answer
        return answer.samples

    async def closed(self) -> bool:
        async with asyncio.timeout(WAIT):
            try:
                await self.reader.read()
            except ConnectionError:
                pass
            return True


class Helpers(unittest.TestCase):
    def setUp(self):
        self.peers = Peers(OWN, {2001: "a"}, frozenset({3001}))

    def helpers(self, **users: str) -> dict[str, int]:
        return helper.resolve_helpers(users, self.peers, UIDS.__getitem__)

    def test_each_helper_is_known_by_the_uid_of_its_user(self):
        self.assertEqual(
            self.helpers(phone="audio", other="radio"), {"phone": 4001, "other": 4002}
        )

    def test_a_helper_runs_as_a_user_that_is_nobody_else(self):
        for user in ("root", "puppetroid", "messenger", "alice", "ghost"):
            with self.subTest(user=user), self.assertRaises(ConfigError) as refused:
                self.helpers(phone=user)
            self.assertIn("devices.phone.audioLink", str(refused.exception))

    def test_two_devices_do_not_share_a_helper(self):
        with self.assertRaises(ConfigError):
            self.helpers(phone="audio", other="sound")


class Socket(Linked):
    fake_helper = False

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(companion_module, "SILENCE", 3600))
        self.audio = self.path.with_name("audio.sock")
        server = await helper.listen(self.owner, self.audio)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)

    async def helper(self, user: str = "audio") -> FakeHelper:
        self.users.connect_as(user)
        before = self.users.identified
        connected = FakeHelper(*await asyncio.open_unix_connection(self.audio))
        self.addCleanup(connected.writer.close)
        async with asyncio.timeout(WAIT):
            while self.users.identified == before:
                await asyncio.sleep(0.001)
        return connected

    async def carrying(self) -> tuple[Connection, Phone, FakeHelper]:
        connected = await self.bonded()
        phone = await self.up()
        phone.calls()
        self.assertEqual(await connected.told(), Want.UP)
        connected.tell(Moved(LinkState.IDLE))
        connected.send(Start(RATE))
        agent = await self.agent()
        await self.active(agent, phone)
        self.assertEqual(await connected.exchange(tone(CHUNK)), bytes(CHUNK))
        return agent, phone, connected

    async def test_the_audio_crosses_the_socket_both_ways(self):
        agent, _, connected = await self.carrying()
        audio = await self.opened(agent)
        await connected.exchange(tone(CHUNK))
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(tone(CHUNK))])
        await audio.play(tone(CHUNK, 9))
        async with asyncio.timeout(WAIT):
            while (got := await connected.exchange(tone(CHUNK))) == bytes(CHUNK):
                pass
        self.assertEqual(got, tone(CHUNK, 9))

    async def test_the_socket_opens_to_the_owner_alone(self):
        self.assertEqual(self.audio.stat().st_mode & 0o777, 0o600)

    async def test_another_user_is_no_helper(self):
        for user in ("agent", "messenger", "radio"):
            with self.subTest(user=user):
                self.assertTrue(await (await self.helper(user)).closed())
        phone = await self.up()
        agent = await self.agent()
        phone.calls()
        phone.call("c7", "ringing")
        await calls.subscribe(agent)
        await self.event(agent)
        self.assertEqual(await calls.answer(agent, "c7"), Failed("no_audio_link"))

    async def test_a_second_helper_is_refused_and_changes_nothing(self):
        _, phone, connected = await self.carrying()
        self.assertTrue(await (await self.helper()).closed())
        await connected.exchange(tone(CHUNK))
        await self.quiet(phone)

    async def test_a_helper_that_goes_ends_the_call_once_and_may_come_back(self):
        agent, phone, connected = await self.carrying()
        connected.writer.close()
        await self.ended_once(phone)
        await self.logged("audio helper left: it closed the connection")
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        again = await self.helper()
        again.send(Start(RATE))
        await again.exchange(tone(CHUNK))

    async def test_the_helper_hears_of_a_call_that_its_link_carried_nothing_for(self):
        with mock.patch.object(audio_module, "WAIT", 0.15):
            _, phone, connected = await self.carrying()
            await self.ended_once(phone)
            await self.logged("the audio link carried nothing")
            self.assertEqual(await connected.told(), CarriedNothing())

    async def test_an_intentional_stop_after_bond_loss_does_not_end_the_call(self):
        with mock.patch.object(audio_module, "WAIT", 0.15):
            agent, phone, connected = await self.carrying()
            audio = await self.opened(agent)
            connected.tell(Ends(HOST, None))
            self.assertEqual(await connected.told(), Want.DOWN)
            self.assertEqual(await connected.exchange(tone(CHUNK)), bytes(CHUNK))
            connected.send(Stop())
            await self.quiet(phone)
            await self.quiet(phone)
            connected.tell(ENDS)
            self.assertEqual(await connected.told(), Want.UP)
            connected.send(Start(RATE))
            await connected.exchange(tone(CHUNK, 8))
            self.assertEqual(
                await self.frames(audio, 2), [Start(RATE), Audio(tone(CHUNK, 8))]
            )

    async def test_a_helper_that_breaks_the_protocol_loses_the_link(self):
        for broken in (
            frames.encode(Start(RATE)),
            b"\x09\x00\x00",
            b"\x02\x00\x01\x07",
        ):
            with self.subTest(broken=broken):
                _, phone, connected = await self.carrying()
                connected.writer.write(broken)
                self.assertTrue(await connected.closed())
                await self.ended_once(phone)
                phone.call("c7", "ended", cause="host", ms=9)
                await self.quiet(phone)
                phone.close()

    async def test_a_helper_that_does_not_read_loses_the_link(self):
        _, phone, connected = await self.carrying()
        transport = connected.writer.transport
        assert isinstance(transport, asyncio.Transport)
        transport.pause_reading()
        for _ in range(60):
            connected.send(Audio(bytes(60000)))
            await asyncio.sleep(0)
        await self.logged("bytes of frames unread")
        await self.ended_once(phone)

    async def test_a_config_with_another_helper_ends_the_link(self):
        _, phone, connected = await self.carrying()
        device: dict[str, Any] = {"calls": True, "audioLink": "radio"}
        self.path.write_text(json.dumps(LINKED | {"devices": {"phone": device}}))
        self.assertTrue(self.owner.load())
        self.assertTrue(await connected.closed())
        await self.ended_once(phone)
        self.assertTrue(await (await self.helper("audio")).closed())
        self.assertEqual(await self.started(await self.helper("radio")), bytes(CHUNK))

    async def reported(self, message: FromHelper) -> Helper:
        link = self.owner.audio_links["phone"]
        async with asyncio.timeout(WAIT):
            while link.helper is None or message not in (
                link.helper.moved,
                link.helper.ends,
                Asked(link.helper.passkey or ""),
            ):
                await asyncio.sleep(0.001)
        return link.helper

    async def radio(self) -> Radio:
        await self.owner.settle()
        radio = Radio()
        radio.apps[COMPANION] = companion()
        radio.dialer = COMPANION
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb(radio)))
        self.owner.run = run_device
        return radio

    async def test_the_bond_follows_the_current_helper_and_both_ends(self):
        link = self.owner.audio_links["phone"]
        await self.radio()
        self.assertFalse(link.bonded())
        connected = await self.helper()
        connected.tell(ENDS)
        await self.reported(ENDS)
        self.assertEqual((await self.owner.plan("phone"))["findings"], [])
        self.assertFalse(link.bonded())
        _, findings = await self.owner.reconcile_now("phone")
        self.assertEqual(findings, [])
        self.assertTrue(link.bonded())
        for ends in (Ends(HOST, OTHER), Ends(OTHER, PHONE), Ends(HOST, None)):
            connected.tell(ends)
            await self.reported(ends)
            self.assertFalse(link.bonded())
        connected.writer.close()
        await self.logged("audio helper left")
        self.assertFalse(link.bonded())
        again = await self.helper()
        self.assertFalse(link.bonded())
        again.tell(ENDS)
        await self.reported(ENDS)
        self.assertTrue(link.bonded())
        self.owner.on_devices({})
        self.assertFalse(link.bonded())

    async def test_a_failed_or_changed_observation_replaces_the_previous_bond(self):
        radio = await self.radio()
        connected = await self.helper()
        connected.tell(ENDS)
        await self.reported(ENDS)
        link = self.owner.audio_links["phone"]
        for key, value, reason in (
            (ADDRESS, "null", Reason.COMMAND_FAILED),
            (DUMP, "unknown", Reason.COMMAND_FAILED),
            (DUMP, devices(), Reason.DIFFERS),
        ):
            await self.owner.reconcile_now("phone")
            self.assertTrue(link.bonded())
            original = radio.answers[key]
            radio.answers[key] = value
            _, findings = await self.owner.reconcile_now("phone")
            self.assertFalse(link.bonded())
            self.assertIn(
                reason, [f.reason for f in findings if f.path == "audioLink.bond"]
            )
            radio.answers[key] = original
        radio.fail = DUMP
        await self.owner.reconcile_now("phone")
        status = (self.owner.state / "phone" / "status.json").read_text()
        written = self.written()
        for secret in (HOST, PHONE, "123456"):
            self.assertNotIn(secret, status)
            self.assertNotIn(secret, self.stderr.getvalue())
            self.assertNotIn(f'"{secret}"'.encode(), written)

    async def bonded(self) -> FakeHelper:
        await self.radio()
        connected = await self.helper()
        self.assertEqual(await connected.told(), Want.DOWN)
        connected.tell(ENDS)
        await self.reported(ENDS)
        await self.owner.reconcile_now("phone")
        return connected

    async def ringing(self) -> tuple[Connection, Phone, FakeHelper]:
        connected = await self.bonded()
        phone = await self.up()
        phone.calls()
        self.assertEqual(await connected.told(), Want.UP)
        phone.call("c7", "ringing")
        agent = await self.agent()
        await calls.subscribe(agent)
        self.assertEqual(await self.event(agent), calls.Ringing("c7", None))
        return agent, phone, connected

    async def waiting(
        self,
    ) -> tuple[Connection, Phone, FakeHelper, asyncio.Task[calls.Outcome]]:
        agent, phone, connected = await self.ringing()
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        await self.reserved()
        return agent, phone, connected, answering

    async def reserved(self) -> None:
        companion = self.owner.companions["phone"]
        async with asyncio.timeout(WAIT):
            while companion.pending is None:
                await asyncio.sleep(0.001)

    async def stays_wanted(self, connected: FakeHelper) -> None:
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(1):
                while await connected.told() is Want.UP:
                    pass
        self.assertEqual(self.owner.audio_links["phone"].wanted, Want.UP)

    async def test_the_owner_reserves_one_call_until_idle(self):
        agent, phone, connected, answering = await self.waiting()
        phone.call("c8", "ringing")
        await self.event(agent)
        for id in ("c7", "c8"):
            self.assertEqual(await calls.answer(agent, id), Failed("busy"))
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        connected.tell(Moved(LinkState.HANDSHAKE))
        await self.quiet(phone)
        connected.tell(Moved(LinkState.IDLE))
        request = await self.asked(phone, "answer", "c7")
        self.assertEqual(await calls.answer(agent, "c7"), Failed("busy"))
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        phone.call("c7", "active")
        phone.call("c9", "ringing", app=True)
        await self.event(agent)
        phone.call("c9", "active", app=True)
        self.assertEqual(await connected.told(), Want.DOWN)
        phone.call("c9", "ended", app=True, cause="other")
        self.assertEqual(await connected.told(), Want.UP)
        phone.call("c7", "ended", cause="remote")
        await self.stays_wanted(connected)
        self.assertEqual(
            [
                (r["event"], r.get("why"))
                for r in self.recorded.records("audio_link")
                if r["event"] in ("up", "down")
            ],
            [("up", None), ("down", "app"), ("up", None)],
        )

    async def test_the_link_is_up_without_a_call_and_an_answer_waits_for_nothing(self):
        agent, phone, connected = await self.ringing()
        connected.tell(Moved(LinkState.IDLE))
        await self.reported(Moved(LinkState.IDLE))
        phone.call("c7", "ended", cause="remote")
        await self.event(agent)
        await self.stays_wanted(connected)
        phone.call("c8", "ringing")
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c8"))
        request = await self.asked(phone, "answer", "c8")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        self.assertIsNone(self.owner.companions["phone"].pending)

    async def test_the_ring_tone_is_the_audio_of_no_call(self):
        agent, phone, connected = await self.ringing()
        connected.tell(Moved(LinkState.CARRYING))
        connected.send(Start(RATE))
        for _ in range(3):
            self.assertEqual(await connected.exchange(tone(CHUNK)), bytes(CHUNK))
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        await self.settle(phone, "answer")
        await answering
        phone.call("c7", "active")
        self.assertEqual(await self.event(agent), calls.Active("c7"))
        audio = await self.opened(agent)
        await connected.exchange(tone(CHUNK, 5))
        self.assertEqual(
            await self.frames(audio, 2), [Start(RATE), Audio(tone(CHUNK, 5))]
        )
        phone.call("c7", "ended", cause="remote")
        await self.event(agent)
        self.assertEqual(self.recorded.records("call")[-1]["audio_in"], CHUNK)

    async def answer_during_ring_tone(self, before: LinkState) -> None:
        _, phone, connected, answering = await self.waiting()
        connected.tell(Moved(before))
        connected.tell(Moved(LinkState.CARRYING))
        self.assertEqual(await self.started(connected), bytes(CHUNK))
        await self.settle(phone, "answer")
        self.assertEqual(await answering, calls.Executed())

    async def test_the_ring_tone_starts_as_soon_as_the_link_is_idle(self):
        await self.answer_during_ring_tone(LinkState.IDLE)

    async def test_the_helper_goes_from_handshake_to_carrying_the_ring_tone(self):
        await self.answer_during_ring_tone(LinkState.HANDSHAKE)

    async def test_the_reserved_call_becomes_active_before_idle(self):
        _, phone, connected, answering = await self.waiting()
        phone.call("c7", "active")
        self.assertEqual(await answering, Failed("not_ringing"))
        await self.stays_wanted(connected)
        connected.tell(Moved(LinkState.IDLE))
        await self.quiet(phone)

    async def test_the_caller_gives_up_before_idle(self):
        _, phone, connected, answering = await self.waiting()
        phone.call("c7", "ended", cause="remote")
        self.assertEqual(await answering, Failed("unknown_call"))
        await self.stays_wanted(connected)
        await self.quiet(phone)

    async def test_usb_breaks_before_idle(self):
        _, phone, connected, answering = await self.waiting()
        phone.close()
        self.assertEqual(await answering, Failed("not_connected"))
        self.assertEqual(await connected.told(), Want.DOWN)

    async def test_adb_loses_the_phone_before_idle(self):
        _, _, connected, answering = await self.waiting()
        self.owner.on_devices({})
        self.assertEqual(await answering, Failed("not_connected"))
        self.assertEqual(await connected.told(), Want.DOWN)

    async def test_a_replacement_helper_cannot_take_the_reservation(self):
        _, phone, connected, answering = await self.waiting()
        device = {"calls": True, "audioLink": "radio"}
        self.path.write_text(json.dumps(LINKED | {"devices": {"phone": device}}))
        self.assertTrue(self.owner.load())
        self.assertTrue(await connected.closed())
        self.assertEqual(await answering, Failed("no_audio_link"))
        self.assertEqual(await (await self.helper("radio")).told(), Want.DOWN)
        await self.quiet(phone)

    async def test_another_call_goes_out_before_idle(self):
        _, phone, connected, answering = await self.waiting()
        phone.call("c8", "dialing", dialed=True)
        self.assertEqual(await answering, Failed("busy"))
        await self.stays_wanted(connected)
        await self.quiet(phone)

    async def test_the_asking_adapter_leaves_before_idle(self):
        agent, phone, connected, answering = await self.waiting()
        await agent.close()
        await asyncio.gather(answering, return_exceptions=True)
        await self.stays_wanted(connected)
        connected.tell(Moved(LinkState.IDLE))
        await self.quiet(phone)

    async def test_end_with_held_withdraws_without_declining(self):
        agent, phone, connected, answering = await self.waiting()
        self.assertEqual(await calls.end(agent, "c7", held=True), Failed("not_holder"))
        self.assertEqual(await answering, Failed("rejected", "withdrawn"))
        await self.stays_wanted(connected)
        await self.quiet(phone)

    async def test_end_without_held_withdraws_and_declines(self):
        agent, phone, connected, answering = await self.waiting()
        ending = asyncio.create_task(calls.end(agent, "c7"))
        self.assertEqual(await answering, Failed("rejected", "withdrawn"))
        request = await self.asked(phone, "end", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, calls.Executed())
        await self.stays_wanted(connected)

    async def test_the_answer_waits_at_most_ten_seconds_and_can_be_retried(self):
        self.assertEqual(companion_module.LINK_WAIT, 10)
        with mock.patch.object(companion_module, "LINK_WAIT", 0.1):
            agent, phone, connected, answering = await self.waiting()
            self.assertEqual(await answering, Failed("no_audio_link"))
        await self.stays_wanted(connected)
        await self.quiet(phone)
        again = asyncio.create_task(calls.answer(agent, "c7"))
        connected.tell(Moved(LinkState.IDLE))
        await self.settle(phone, "answer", "failed")
        self.assertEqual(await again, Failed("rejected"))
        await self.stays_wanted(connected)

    async def dial_waiting(
        self,
    ) -> tuple[Connection, Phone, FakeHelper, asyncio.Task[Any]]:
        dials = copy.deepcopy(LINKED)
        dials["devices"]["phone"]["dial"] = {}
        self.path.write_text(json.dumps(dials))
        self.assertTrue(self.owner.load())
        connected = await self.bonded()
        phone = await self.up()
        phone.calls()
        self.assertEqual(await connected.told(), Want.UP)
        agent = await self.agent()
        dialing = asyncio.create_task(calls.dial(agent, DIALED, REQUEST))
        await self.reserved()
        return agent, phone, connected, dialing

    async def test_a_dial_waits_for_the_link_and_goes_out_at_idle(self):
        _, phone, connected, dialing = await self.dial_waiting()
        connected.tell(Moved(LinkState.HANDSHAKE))
        await self.quiet(phone)
        connected.tell(Moved(LinkState.IDLE))
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual(
            (asked["type"], asked["number"], asked["request"]),
            ("dial", DIALED, REQUEST),
        )
        phone.call("c9", "dialing", DIALED, dialed=True, request=REQUEST)
        self.assertEqual(await dialing, calls.Dialed("c9"))
        await self.stays_wanted(connected)

    async def test_a_call_that_rings_withdraws_a_dial_that_waits(self):
        _, phone, connected, dialing = await self.dial_waiting()
        phone.call("c1", "ringing")
        self.assertEqual(await dialing, Failed("busy"))
        connected.tell(Moved(LinkState.IDLE))
        await self.quiet(phone)

    async def test_a_dial_that_waits_for_the_link_holds_an_install(self):
        _, _, _, dialing = await self.dial_waiting()
        companion = self.owner.companions["phone"]
        self.assertTrue(companion.has_a_call)
        dialing.cancel()

    async def test_a_dial_waits_at_most_ten_seconds_and_dials_nothing_then(self):
        with mock.patch.object(companion_module, "LINK_WAIT", 0.1):
            _, phone, connected, dialing = await self.dial_waiting()
            self.assertEqual(await dialing, Failed("no_audio_link"))
        connected.tell(Moved(LinkState.IDLE))
        await self.quiet(phone)

    async def test_a_dial_that_waits_is_not_sent_once_the_device_declares_no_dial(self):
        _, phone, connected, dialing = await self.dial_waiting()
        self.path.write_text(json.dumps(LINKED))
        self.assertTrue(self.owner.load())
        connected.tell(Moved(LinkState.IDLE))
        self.assertEqual(await dialing, Failed("not_declared"))
        await self.quiet(phone)

    async def test_a_reload_that_takes_dial_and_the_link_says_not_declared(self):
        _, phone, _, dialing = await self.dial_waiting()
        gone = copy.deepcopy(LINKED)
        del gone["devices"]["phone"]["audioLink"]
        self.path.write_text(json.dumps(gone))
        self.assertTrue(self.owner.load())
        self.assertEqual(await dialing, Failed("not_declared"))
        await self.quiet(phone)

    async def test_a_reload_that_takes_dial_and_moves_the_link_says_not_declared(self):
        _, phone, _, dialing = await self.dial_waiting()
        moved = copy.deepcopy(LINKED)
        moved["devices"]["phone"]["audioLink"] = "radio"
        self.path.write_text(json.dumps(moved))
        self.assertTrue(self.owner.load())
        self.assertEqual(await dialing, Failed("not_declared"))
        await self.quiet(phone)

    def unclaim(self, config: dict[str, Any]) -> None:
        unclaimed = copy.deepcopy(config)
        unclaimed["adapters"]["agent"]["claims"] = []
        self.path.write_text(json.dumps(unclaimed))
        self.assertTrue(self.owner.load())

    async def test_a_dial_that_waits_is_not_sent_once_its_adapter_lost_the_claim(self):
        _, phone, connected, dialing = await self.dial_waiting()
        self.unclaim(json.loads(self.path.read_text()))
        connected.tell(Moved(LinkState.IDLE))
        self.assertEqual(await dialing, Failed("rejected", "withdrawn"))
        await self.quiet(phone)

    async def test_an_answer_that_waits_is_not_sent_once_its_adapter_lost_the_claim(
        self,
    ):
        _, phone, connected, answering = await self.waiting()
        self.unclaim(LINKED)
        connected.tell(Moved(LinkState.IDLE))
        self.assertEqual(await answering, Failed("rejected", "withdrawn"))
        await self.quiet(phone)

    async def test_a_dial_is_written_only_while_the_device_declares_dial(self):
        _, phone, _, dialing = await self.dial_waiting()
        waiting = self.owner.companions["phone"]
        declared = []
        send = companion_module.Up.send

        def observe(up: companion_module.Up, message: dict[str, Any]) -> None:
            if message["type"] == "dial":
                declared.append(waiting.dial_limits is not None)
            send(up, message)

        self.enterContext(mock.patch.object(companion_module.Up, "send", observe))
        self.path.write_text(json.dumps(LINKED))
        self.owner.audio_links["phone"].told(tell(Moved(LinkState.IDLE)))
        asyncio.get_running_loop().call_soon(self.owner.load)
        await phone.receive()
        self.assertEqual(declared, [True])
        dialing.cancel()

    async def test_a_dial_whose_adapter_leaves_while_it_waits_is_not_sent(self):
        agent, phone, connected, dialing = await self.dial_waiting()
        dialing.cancel()
        await agent.close()
        companion = self.owner.companions["phone"]
        async with asyncio.timeout(WAIT):
            while companion.pending is not None:
                await asyncio.sleep(0.001)
        connected.tell(Moved(LinkState.IDLE))
        await self.quiet(phone)

    async def test_idle_from_before_the_call_of_an_app_does_not_answer_the_next_one(
        self,
    ):
        agent, phone, connected = await self.ringing()
        phone.call("c8", "active", app=True)
        self.assertEqual(await self.wish(connected), Want.DOWN)
        connected.tell(Moved(LinkState.IDLE))
        await self.reported(Moved(LinkState.IDLE))
        phone.call("c8", "ended", app=True, cause="other")
        self.assertEqual(await connected.told(), Want.UP)
        again = asyncio.create_task(calls.answer(agent, "c7"))
        await self.reserved()
        await self.quiet(phone)
        connected.tell(Moved(LinkState.IDLE))
        await self.settle(phone, "answer")
        self.assertEqual(await again, calls.Executed())

    async def test_an_answer_that_is_cancelled_at_idle_is_not_sent(self):
        _, phone, _ = await self.ringing()
        companion = self.owner.companions["phone"]
        answering = asyncio.create_task(
            companion.answer_call("agent", "c7", lambda: True, object())
        )
        await self.reserved()
        self.owner.audio_links["phone"].told(tell(Moved(LinkState.IDLE)))
        answering.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await answering
        self.assertIsNone(companion.pending)
        await self.quiet(phone)

    async def test_a_changed_bond_cancels_and_refuses_an_answer(self):
        agent, phone, connected, answering = await self.waiting()
        connected.tell(Ends(OTHER, PHONE))
        self.assertEqual(await answering, Failed("no_audio_link"))
        self.assertEqual(await connected.told(), Want.DOWN)
        self.assertEqual(await calls.answer(agent, "c7"), Failed("no_audio_link"))
        connected.writer.close()
        await self.logged("audio helper left")
        self.assertEqual(await (await self.helper()).told(), Want.DOWN)
        await self.quiet(phone)

    async def test_an_answer_waits_for_the_next_helper(self):
        _, phone, connected, answering = await self.waiting()
        connected.writer.close()
        await self.logged("audio helper left")
        again = await self.helper()
        self.assertEqual(await again.told(), Want.DOWN)
        await self.quiet(phone)
        again.tell(ENDS)
        self.assertEqual(await again.told(), Want.UP)
        again.tell(Moved(LinkState.IDLE))
        await self.settle(phone, "answer")
        self.assertEqual(await answering, calls.Executed())

    async def test_an_answer_that_comes_while_the_helper_is_away_waits_for_the_next(
        self,
    ):
        agent, phone, connected = await self.ringing()
        connected.writer.close()
        await self.logged("audio helper left")
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        again = await self.helper()
        self.assertEqual(await again.told(), Want.DOWN)
        again.tell(ENDS)
        self.assertEqual(await again.told(), Want.UP)
        again.tell(Moved(LinkState.IDLE))
        await self.settle(phone, "answer")
        self.assertEqual(await answering, calls.Executed())

    async def test_a_run_that_could_not_read_the_phone_keeps_the_bond(self):
        agent, phone, connected = await self.ringing()

        def unread(*args: object) -> Outcome:
            raise CommandFailed("invented")

        self.owner.run = unread
        await self.owner.reconcile_now("phone")
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        connected.tell(Moved(LinkState.IDLE))
        await self.settle(phone, "answer")
        self.assertEqual(await answering, calls.Executed())

    async def test_an_answer_whose_helper_stays_away_fails_in_time(self):
        with mock.patch.object(companion_module, "LINK_WAIT", 0.2):
            _, phone, connected, answering = await self.waiting()
            connected.writer.close()
            self.assertEqual(await answering, Failed("no_audio_link"))
        await self.quiet(phone)

    async def test_the_next_helper_without_the_bond_refuses_the_answer(self):
        _, phone, connected, answering = await self.waiting()
        connected.writer.close()
        await self.logged("audio helper left")
        again = await self.helper()
        again.tell(Ends(HOST, None))
        self.assertEqual(await answering, Failed("no_audio_link"))
        await self.quiet(phone)

    async def test_the_caller_gives_up_while_no_helper_is_there(self):
        _, phone, connected, answering = await self.waiting()
        connected.writer.close()
        await self.logged("audio helper left")
        phone.call("c7", "ended", cause="remote")
        self.assertEqual(await answering, Failed("unknown_call"))

    async def test_no_answer_before_the_first_list(self):
        connected = await self.bonded()
        phone = await self.up()
        phone.call("c7", "ringing")
        agent = await self.agent()
        await calls.subscribe(agent)
        await self.event(agent)
        self.assertEqual(await calls.answer(agent, "c7"), Failed("not_connected"))
        await self.quiet(phone)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(connected.told(), 0.1)

    async def test_the_owner_repeats_up_only_until_it_loses_the_list(self):
        self.assertEqual(helper.REPEAT, 3)
        with mock.patch.object(helper, "REPEAT", 0.01):
            _, phone, connected, answering = await self.waiting()
            for _ in range(5):
                self.assertEqual(await connected.told(), Want.UP)
            phone.close()
            self.assertEqual(await answering, Failed("not_connected"))
            while await connected.told() is Want.UP:
                pass
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(connected.told(), 0.1)

    async def wanted(self) -> tuple[FakeHelper, Phone]:
        connected = await self.bonded()
        phone = await self.up()
        phone.calls()
        self.assertEqual(await connected.told(), Want.UP)
        return connected, phone

    async def wish(self, connected: FakeHelper) -> ToHelper:
        while (told := await connected.told()) is Want.UP:
            pass
        return told

    async def test_a_run_waits_for_the_link_outside_the_write_turn(self):
        connected, _ = await self.wanted()
        run = asyncio.create_task(self.owner.reconcile_now("phone"))
        lease = Lease("phone", AdapterUser("agent"), 5)
        await self.owner.open_lease(lease, 1)
        self.assertTrue(lease.settled.is_set())
        self.assertFalse(run.done())
        connected.tell(Moved(LinkState.IDLE))
        self.assertEqual((await run)[1], [])

    async def test_a_link_that_does_not_come_up_is_reported_until_it_is_ready(self):
        connected, _ = await self.wanted()
        connected.tell(Moved(LinkState.AWAY))
        clock = asyncio.get_running_loop()
        for _ in range(2):
            before = clock.time()
            _, findings = await self.owner.reconcile_now("phone")
            self.assertEqual(findings, [Finding("audioLink", Reason.NO_LINK)])
            self.assertAlmostEqual(clock.time() - before, 10, places=1)
        connected.tell(Moved(LinkState.IDLE))
        self.assertEqual((await self.owner.reconcile_now("phone"))[1], [])
        self.assertEqual(self.findings(), [])
        connected.tell(Moved(LinkState.AWAY, "the phone is not connected"))
        await self.reported(Moved(LinkState.AWAY, "the phone is not connected"))
        _, findings = await self.owner.reconcile_now("phone")
        self.assertEqual(findings, [Finding("audioLink", Reason.NO_LINK)])

    async def test_a_link_that_nobody_wants_is_no_fault(self):
        connected, phone = await self.wanted()
        connected.tell(Moved(LinkState.AWAY))
        run = asyncio.create_task(self.owner.reconcile_now("phone"))
        await self.logged("run ended with 0 finding(s)")
        phone.call("c7", "active", app=True)
        self.assertEqual(await self.wish(connected), Want.DOWN)
        self.assertEqual((await run)[1], [])

    def finds(self, path: str) -> None:
        bonds = self.owner.audio_links["phone"].bonds
        found = [Finding(path, Reason.DIFFERS)]
        self.owner.run = lambda *_: Outcome(found, bonds=bonds)

    async def waiting_with_a_finding(self) -> asyncio.Task[tuple[int, list[Finding]]]:
        await self.wanted()
        self.finds("panel")
        first = asyncio.create_task(self.owner.reconcile_now("phone"))
        await self.logged("run ended with 1 finding(s)")
        return first

    def findings(self) -> list[dict[str, Any]]:
        status = self.owner.state / "phone" / "status.json"
        return json.loads(status.read_text())["findings"]

    async def test_a_newer_run_keeps_its_findings_when_an_older_one_still_waits(self):
        first = await self.waiting_with_a_finding()
        self.finds("rotation")
        await self.owner.reconcile_now("phone")
        await first
        self.assertEqual(
            [f["path"] for f in self.findings()], ["rotation", "audioLink"]
        )

    async def test_disconnect_discards_the_findings_of_a_run_that_waited(self):
        first = await self.waiting_with_a_finding()
        self.owner.on_devices({})
        await first
        self.assertEqual(self.findings(), [])

    async def test_a_run_that_waited_under_the_old_config_cannot_replace_status(self):
        first = await self.waiting_with_a_finding()
        self.path.write_text(
            json.dumps(LINKED | {"devices": {"phone": {"calls": True}}})
        )
        self.assertTrue(self.owner.load())
        await first
        self.assertEqual(self.findings(), [])

    async def test_the_owner_knows_what_the_helper_says_and_answers_it(self):
        connected = await self.helper()
        await connected.told()
        link = self.owner.audio_links["phone"]
        ends = Ends("02:00:00:00:00:01", "02:00:00:00:00:02")
        connected.tell(ends)
        connected.tell(Moved(LinkState.PAIRING))
        connected.tell(Asked("012345"))
        await self.reported(ends)
        await self.reported(Asked("012345"))
        for message in (Pair(120), Confirm("012345"), Refuse("012345")):
            self.assertTrue(link.ask(message))
            self.assertEqual(await connected.told(), message)
        connected.tell(Moved(LinkState.UNBONDED, "nobody paired"))
        said = await self.reported(Moved(LinkState.UNBONDED, "nobody paired"))
        self.assertIsNone(said.passkey)
        await self.logged("phone: audio link is unbonded: nobody paired")
        for secret in ("012345", "02:00:00"):
            self.assertNotIn(secret, self.stderr.getvalue())
        connected.writer.close()
        await self.logged("audio helper left")
        self.assertFalse(link.ask(Pair(120)))

    async def test_the_owner_records_a_removed_bond_without_the_addresses_or_passkey(
        self,
    ):
        connected = await self.helper()
        connected.tell(Ends("02:00:00:00:00:01", "02:00:00:00:00:02"))
        connected.tell(Asked("012345"))
        connected.tell(Removed())
        connected.tell(Moved(LinkState.DOWN))
        await self.reported(Moved(LinkState.DOWN))
        (record,) = self.recorded.records("pairing")
        self.assertEqual(record["device"], "phone")
        self.assertEqual(record["outcome"], "stranger removed")
        written = self.written()
        for secret in (b'"012345"', b"02:00:00"):
            self.assertNotIn(secret, written)

    async def test_a_helper_that_says_something_else_loses_the_link(self):
        connected = await self.helper()
        connected.send(Tell(b'{"link": "up"}'))
        self.assertTrue(await connected.closed())
        await self.logged("audio helper left: tell: unknown keys")

    async def test_a_helper_writes_no_line_of_its_own_into_the_log(self):
        connected = await self.helper()
        connected.tell(Moved(LinkState.IDLE, 'x\n{"kind": "forged"}'))
        self.assertTrue(await connected.closed())
        await self.logged("audio helper left: tell: why holds")
        self.assertNotIn("forged", self.stderr.getvalue())

    async def test_the_audit_counts_audio_without_a_call_and_hides_secrets(self):
        connected = await self.helper()
        connected.tell(ENDS)
        connected.tell(Moved(LinkState.IDLE))
        connected.send(Start(RATE))
        await connected.exchange(b"secret")
        connected.send(Stop())
        connected.tell(Moved(LinkState.DOWN, f"{PHONE} 012345"))
        connected.writer.close()
        await self.logged("audio helper left")
        records = self.recorded.records("audio_link")
        self.assertEqual(
            [r["event"] for r in records],
            ["connected", "ready", "audio", "audio", "lost", "closed"],
        )
        start, stop = records[2:4]
        self.assertEqual((start["why"], stop["why"]), ("start", "stop"))
        self.assertIsNone(stop["call"])
        self.assertEqual(stop["rate"], RATE)
        self.assertGreaterEqual(stop["ms"], 0)
        self.assertEqual((stop["audio_in"], stop["audio_out"]), (6, 6))
        written = self.written() + self.stderr.getvalue().encode()
        for private in (PHONE.encode(), HOST.encode(), b"012345", b"secret"):
            self.assertNotIn(private, written)

    async def test_closing_the_helper_records_the_audio_of_the_call(self):
        _, _, connected = await self.carrying()
        connected.writer.close()
        await self.logged("audio helper left")
        start, stop = [
            r for r in self.recorded.records("audio_link") if r["event"] == "audio"
        ]
        self.assertIsNone(start["call"])
        self.assertEqual(stop["call"], "c7")
        self.assertEqual((stop["audio_in"], stop["audio_out"]), (CHUNK, CHUNK))

    async def test_an_adapter_tells_nothing(self):
        agent, _, connected = await self.carrying()
        audio = await self.opened(agent)
        await connected.exchange(tone(CHUNK))
        await self.frames(audio, 2)
        audio._writer.write(frames.encode(tell(Want.UP)))
        await self.gone(audio)
        self.assertEqual(self.owner.audio_links["phone"].wanted, Want.UP)

    async def started(self, connected: FakeHelper) -> bytes:
        connected.send(Start(RATE))
        return await connected.exchange(tone(CHUNK))


del Linked

if __name__ == "__main__":
    unittest.main()
