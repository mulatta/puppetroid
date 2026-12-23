import asyncio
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

from puppetroid import helper
from puppetroid.adapter import Connection, calls, frames
from puppetroid.adapter.calls import Failed
from puppetroid.adapter.frames import Audio, Frame, Start, Stop, Tell
from puppetroid.config import ConfigError
from puppetroid.helper import Helper
from puppetroid.model import COMPANION, Reason
from puppetroid.owner import run_device
from puppetroid.peer import Peers
from puppetroid.tell import (
    Asked,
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

OWN = 990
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
    async def asyncSetUp(self):
        await super().asyncSetUp()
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
        phone = await self.up()
        phone.calls()
        connected = await self.helper()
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
        await self.active(agent, phone)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))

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

    async def test_the_owner_says_first_which_link_it_wants(self):
        connected = await self.helper()
        self.assertEqual(await connected.told(), Want.DOWN)
        self.owner.audio_links["phone"].want(Want.UP)
        self.assertEqual(await connected.told(), Want.UP)
        connected.writer.close()
        await self.logged("audio helper left")
        self.assertEqual(await (await self.helper()).told(), Want.UP)

    async def test_the_owner_repeats_its_wish_for_the_link_and_no_other(self):
        self.assertEqual(helper.REPEAT, 3)
        with mock.patch.object(helper, "REPEAT", 0.01):
            connected = await self.helper()
            self.assertEqual(await connected.told(), Want.DOWN)
            link = self.owner.audio_links["phone"]
            link.want(Want.UP)
            for _ in range(5):
                self.assertEqual(await connected.told(), Want.UP)
            link.want(Want.DOWN)
            while await connected.told() is Want.UP:
                pass
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(connected.told(), 0.1)
            link.want(Want.UP)
            connected.writer.close()
            await self.logged("audio helper left")
            self.assertIsNone(link.again)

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
        self.assertEqual(self.owner.audio_links["phone"].wanted, Want.DOWN)

    async def started(self, connected: FakeHelper) -> bytes:
        connected.send(Start(RATE))
        return await connected.exchange(tone(CHUNK))


del Linked

if __name__ == "__main__":
    unittest.main()
