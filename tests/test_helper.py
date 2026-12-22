import asyncio
import json
import unittest
from typing import Any

from fakecompanion import WAIT, Phone
from test_call_audio import CHUNK, LINKED, RATE, Linked, tone

from puppetroid import helper
from puppetroid.adapter import Connection, calls, frames
from puppetroid.adapter.calls import Failed
from puppetroid.adapter.frames import Audio, Frame, Start
from puppetroid.config import ConfigError
from puppetroid.peer import Peers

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

    async def exchange(self, samples: bytes) -> bytes:
        self.send(Audio(samples))
        answer = await asyncio.wait_for(frames.read(self.reader), WAIT)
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
        await self.logged("audio link closed: the helper closed it")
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

    async def started(self, connected: FakeHelper) -> bytes:
        connected.send(Start(RATE))
        return await connected.exchange(tone(CHUNK))


del Linked

if __name__ == "__main__":
    unittest.main()
