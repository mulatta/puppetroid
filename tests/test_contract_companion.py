import asyncio
import base64
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fakecompanion import FakeCompanion, Phone

from puppetroid import companion
from puppetroid.adapter.request import RequestError
from puppetroid.adb import TimedOut
from puppetroid.config import DialLimits, MediaLimits
from puppetroid.files import Files, Shelf
from puppetroid.reconcile import CommandFailed

CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[1] / "contract/internal/companion.json"
    ).read_text()
)
SESSION = "s1"

type Shape = tuple[str, tuple[str, ...]]


def shapes(messages: list[dict[str, Any]]) -> set[Shape]:
    found: set[Shape] = set()

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            found.add((path, tuple(sorted(value))))
            for name, inner in value.items():
                if name not in CONTRACT["free_form"]:
                    walk(inner, f"{path}.{name}")
        elif isinstance(value, list):
            for inner in value:
                walk(inner, f"{path}[]")

    for message in messages:
        walk(message, message["type"])
    return found


def examples(type: str) -> list[dict[str, Any]]:
    return [m for m in CONTRACT["companion"] if m["type"] == type]


async def received(phone: Phone) -> dict[str, Any]:
    message = await phone.receive()
    assert message is not None
    return message


def padded(message: dict[str, Any], size: int) -> bytes:
    line = json.dumps(message).encode()
    return line[:-1] + b" " * (size - len(line)) + b"}\n"


class Owner(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.peer = FakeCompanion()
        self.addAsyncCleanup(self.peer.close)
        self.logged: list[str] = []
        self.owner = companion.Companion("phone", self.logged.append)
        running = asyncio.create_task(self.owner.run(self.peer.open))
        self.addCleanup(running.cancel)

    async def up(self) -> Phone:
        phone = await self.peer.phone()
        self.addCleanup(phone.close)
        (hello,), (keys,) = examples("hello"), examples("keys")
        phone.send(**hello | {"token": phone.token})
        phone.send(**keys)
        return phone

    async def barrier(self, phone: Phone) -> None:
        reading = asyncio.create_task(self.owner.read_sms({"sms": 0, "mms": 0}, 1))
        request = await received(phone)
        phone.send(type="rows", id=request["id"], rows=[])
        self.assertEqual(await reading, [], self.logged)

    async def test_the_owner_sends_what_the_contract_lists(self):
        self.enterContext(mock.patch.object(companion, "PERIOD", 0.05))
        phone = await self.up()
        (calls,) = examples("calls")
        phone.send(**calls)
        sent = [await received(phone), await phone.ping()]
        (posted,) = examples("posted")
        phone.send(**posted)
        sent.append(await received(phone))
        self.owner.limit(MediaLimits(file=1, total=2))
        sent.append(await received(phone))
        files = Files("messenger", "phone")
        putting = asyncio.create_task(
            self.owner.put(Shelf(), files, "a.png", b"h", True, 1)
        )
        request = await received(phone)
        sent.append(request)
        phone.send(type="stored", id=request["id"], reason="IOException")
        with self.assertRaises(RequestError):
            await putting
        self.owner.clear(files)
        sent.append(await received(phone))
        for call, outcome in (
            (self.owner.reply(SESSION, posted["key"], 0, "hi"), "executed"),
            (self.owner.act(SESSION, posted["key"], 1), "failed"),
        ):
            running = asyncio.create_task(call)
            request = await received(phone)
            sent.append(request)
            phone.send(type="result", id=request["id"], outcome=outcome)
            await running
        reading = asyncio.create_task(self.owner.read_sms({"sms": 0, "mms": 0}, 100))
        request = await received(phone)
        sent.append(request)
        phone.send(type="rows", id=request["id"], rows=[])
        await reading
        opening = asyncio.create_task(self.owner.read_part(11, 0))
        request = await received(phone)
        sent.append(request)
        phone.send(type="part", id=request["id"], reason="gone")
        with self.assertRaises(companion.Unanswered):
            await opening
        sending = asyncio.create_task(self.owner.send_sms("5550100", "hi"))
        request = await received(phone)
        sent.append(request)
        phone.send(type="sent", id=request["id"], outcome="executed")
        await sending
        self.owner.dial_limits = DialLimits()
        self.owner.carry_audio(mock.Mock(ready=True))
        phone.send(type="calls", calls=[])
        await self.barrier(phone)
        (dial,) = (m for m in CONTRACT["owner"] if m["type"] == "dial")
        dialing = asyncio.create_task(
            self.owner.dial_call(
                "agent", dial["number"], dial["request"], lambda: True, object()
            )
        )
        request = await received(phone)
        sent.append(request)
        phone.send(type="result", id=request["id"], outcome="failed", reason="busy")
        await dialing
        self.owner.carry_audio(None)
        (ringing, *_) = examples("call")
        phone.send(**ringing)
        await self.barrier(phone)
        for call, outcome in (
            (self.owner.end_call(ringing["call"]), "failed"),
            (
                self.owner.answer_call(
                    "agent", ringing["call"], lambda: True, object()
                ),
                "executed",
            ),
            (self.owner.end_call(ringing["call"]), "executed"),
        ):
            running = asyncio.create_task(call)
            request = await received(phone)
            sent.append(request)
            phone.send(type="result", id=request["id"], outcome=outcome)
            await running
        withdrawing = asyncio.create_task(self.owner.withdraw())
        request = await received(phone)
        sent.append(request)
        (withdrawn,) = examples("withdrawn")
        phone.send(**withdrawn | {"id": request["id"]})
        self.assertEqual(await withdrawing, withdrawn["streams"])
        phone.close()
        phone = await self.up()
        sent += [await received(phone), await received(phone)]
        self.assertEqual(shapes(sent), shapes(CONTRACT["owner"]))

    async def test_the_owner_takes_what_the_contract_says_the_companion_sends(self):
        (posted,) = examples("posted")
        self.owner.feed.readers = {"reader": {posted["package"]}}
        phone = await self.up()
        await phone.receive()
        for message in CONTRACT["companion"][2:]:
            phone.send(**message)
        await self.barrier(phone)
        streams: dict[str, bytes] = {}
        for piece in examples("piece"):
            data = base64.b64decode(piece["data"])
            streams[piece["stream"]] = streams.get(piece["stream"], b"") + data
        ready = [
            m["media"]["id"]
            for m in posted["messages"]
            if (m["media"] or {}).get("state") == "ready"
        ]
        self.assertTrue(ready)
        for name in ready:
            self.assertEqual(
                self.owner.feed.media("reader", SESSION, posted["seq"], name),
                streams[name],
            )

    async def test_the_owner_waits_as_long_as_the_companion_keeps_a_call(self):
        self.assertEqual(companion.CALL_GRACE, CONTRACT["call_grace"])

    async def test_the_owner_keeps_the_heartbeat_of_the_contract(self):
        heartbeat = CONTRACT["heartbeat"]
        self.assertEqual(
            (companion.PERIOD, companion.SILENCE),
            (heartbeat["period"], heartbeat["silence"]),
        )

    async def test_a_line_of_the_contract_size_arrives_and_a_longer_one_closes(self):
        phone = await self.up()
        await phone.receive()
        (removed,) = examples("removed")
        phone.send_raw(padded(removed, CONTRACT["max_line"]))
        await self.barrier(phone)
        phone.send_raw(padded(removed, CONTRACT["max_line"] + 1))
        self.assertTrue(await phone.closed())


class FakeDevice:
    def __init__(self) -> None:
        self.reversed: tuple[str, str] | None = None
        self.unreversed: list[str] = []
        self.started: tuple[str, ...] = ()
        self.client = socket.socket(socket.AF_UNIX)

    def reverse(self, remote: str, local: str) -> None:
        self.reversed = (remote, local)

    def unreverse(self, remote: str) -> None:
        self.unreversed.append(remote)

    def shell_stdin(self, *args: str) -> None:
        self.started = args
        assert self.reversed is not None
        self.client.connect(self.reversed[1].removeprefix("localfilesystem:"))


class Squatted(FakeDevice):
    def reverse(self, remote: str, local: str) -> None:
        raise CommandFailed("adb: error: cannot bind listener: Address already in use")


class Stuck(FakeDevice):
    def unreverse(self, remote: str) -> None:
        raise TimedOut("phone: adb reverse timed out")


class Asleep(FakeDevice):
    def shell_stdin(self, *args: str) -> None:
        self.started = args


class Late(FakeDevice):
    def __init__(self) -> None:
        super().__init__()
        self.asked, self.made = threading.Event(), threading.Event()

    def reverse(self, remote: str, local: str) -> None:
        self.asked.set()
        self.made.wait()
        super().reverse(remote, local)

    def unreverse(self, remote: str) -> None:
        if self.reversed is not None:
            super().unreverse(remote)


class Start(unittest.IsolatedAsyncioTestCase):
    def on(self, device: FakeDevice) -> None:
        self.addCleanup(device.client.close)
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"RUNTIME_DIRECTORY": runtime}))
        self.enterContext(mock.patch.object(companion, "connect", lambda name: device))

    async def test_a_reverse_that_fails_sends_no_token(self):
        device = Squatted()
        self.on(device)
        with self.assertRaises(CommandFailed):
            await companion.open_companion("phone", "t0ken", companion.BROADCAST)
        self.assertEqual(device.started, ())

    async def test_the_owner_starts_the_companion_as_the_contract_says(self):
        commands = {}
        for start in (companion.BROADCAST, companion.SERVICE):
            device = FakeDevice()
            self.on(device)
            accepted = await companion.open_companion("phone", "t0ken", start)
            accepted.close()
            am, command, n, component, *rest = device.started
            self.assertEqual((am, n), ("am", "-n"))
            commands[command] = component
            extras = dict(zip(rest[1::3], rest[2::3], strict=True))
            self.assertEqual(rest[::3], ["--es"] * len(extras))
            assert device.reversed is not None
            address = device.reversed[0]
            self.assertEqual(
                extras,
                CONTRACT["start"]["extras"] | {"token": "t0ken", "address": address},
            )
            self.assertTrue(address.startswith("localabstract:"), address)
        self.assertEqual(commands, CONTRACT["start"]["commands"])

    async def test_each_link_reverses_a_name_of_its_own(self):
        names = set()
        for _ in range(2):
            device = FakeDevice()
            self.on(device)
            (
                await companion.open_companion("phone", "t0ken", companion.BROADCAST)
            ).close()
            assert device.reversed is not None
            names.add(device.reversed)
        self.assertEqual(len({remote for remote, _ in names}), 2, names)
        self.assertEqual(len({local for _, local in names}), 2, names)

    async def test_the_name_is_gone_once_the_companion_connected(self):
        device = FakeDevice()
        self.on(device)
        (await companion.open_companion("phone", "t0ken", companion.BROADCAST)).close()
        assert device.reversed is not None
        self.assertEqual(device.unreversed, [device.reversed[0]])

    async def test_a_name_that_cannot_be_removed_still_gives_the_link(self):
        device = Stuck()
        self.on(device)
        accepted = await companion.open_companion("phone", "t0ken", companion.BROADCAST)
        accepted.close()

    async def test_a_name_reversed_after_the_time_was_up_is_gone_too(self):
        for times in (1, 2):
            with self.subTest(cancelled=times):
                device = Late()
                self.addCleanup(device.made.set)
                self.on(device)
                opening = asyncio.create_task(
                    companion.open_companion("phone", "t0ken", companion.BROADCAST)
                )
                await asyncio.to_thread(device.asked.wait)
                for _ in range(times):
                    opening.cancel()
                    await asyncio.sleep(0.01)
                device.made.set()
                with self.assertRaises(asyncio.CancelledError):
                    await opening
                async with asyncio.timeout(2):
                    while not device.unreversed:
                        await asyncio.sleep(0.01)
                assert device.reversed is not None
                self.assertEqual(device.unreversed, [device.reversed[0]])
                self.assertEqual(device.started, ())

    async def test_the_name_is_gone_when_the_companion_never_connects(self):
        device = Asleep()
        self.on(device)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(
                companion.open_companion("phone", "t0ken", companion.BROADCAST), 0.2
            )
        assert device.reversed is not None
        self.assertEqual(device.unreversed, [device.reversed[0]])
