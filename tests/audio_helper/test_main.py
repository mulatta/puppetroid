import asyncio
import contextlib
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

from clock import Clock
from fakebluez import FIRST, FakeBluez, controller
from fakeradio import HOST, PHONE, FakeRadio

from puppetroid.audio_helper import main
from puppetroid.audio_helper.bus import Bus
from puppetroid.audio_helper.errors import Broken, Stuck
from puppetroid.audio_helper.link import Link, Side
from puppetroid.tell import Want


class AnOwnerThatHangs(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def test_a_call_ends_at_once_when_the_owner_reads_nothing(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(theirs.close)
        owner = main.Owner(*await asyncio.open_connection(sock=ours))
        self.addCleanup(owner.writer.close)
        radio = FakeRadio()
        radio.reachable = False
        link = radio.link = Link(radio, owner.send, HOST, Want.UP)
        link.found(PHONE)
        failed: list[object] = []
        asyncio.get_running_loop().set_exception_handler(
            lambda _, context: failed.append(context)
        )

        async def carry() -> None:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(link.run())
                tasks.create_task(owner.serve(link))

        carrying = asyncio.create_task(carry())
        await asyncio.sleep(0.1)
        radio.pcms(running=True)
        await asyncio.sleep(0.1)
        far = radio.far[Side.HEARD].samples
        with contextlib.suppress(BrokenPipeError):
            for _ in range(2000):
                os.write(far, bytes(640))
                await asyncio.sleep(0)
                await asyncio.sleep(0)
        await asyncio.sleep(0.1)
        self.assertTrue(carrying.done())
        with self.assertRaises(ExceptionGroup) as ended:
            await carrying
        self.assertEqual(
            [str(cause) for cause in main.causes(ended.exception)],
            ["the owner reads no frames"],
        )
        self.assertIsInstance(main.causes(ended.exception)[0], Broken)
        self.assertEqual(failed, [])
        for end in radio.far.values():
            end.close()


class NoController(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def carry(self, bluez: FakeBluez) -> asyncio.Task[None]:
        async def system() -> Bus:
            return bluez.bus()

        for patch in (
            mock.patch.object(main.Bus, "system", system),
            mock.patch.object(main, "notify", self.notified.append),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        return asyncio.create_task(main.carry(Path("/nowhere/audio.sock")))

    def setUp(self) -> None:
        self.notified: list[str] = []

    async def test_a_controller_that_comes_late_starts_the_helper_and_bluealsa_anew(
        self,
    ):
        bluez = FakeBluez({})
        carrying = await self.carry(bluez)
        await asyncio.sleep(9)
        self.assertNotIn("READY=1", self.notified)
        await asyncio.sleep(120)
        self.assertFalse(carrying.done())
        self.assertIn("READY=1", self.notified)
        bluez.says(FIRST, "InterfacesAdded", FIRST, controller())
        with self.assertRaises(ExceptionGroup) as ended:
            await asyncio.wait_for(carrying, 5)
        self.assertIsInstance(main.causes(ended.exception)[0], Broken)

    async def test_a_controller_that_comes_soon_is_taken_before_bluealsa_starts(self):
        bluez = FakeBluez({})
        carrying = await self.carry(bluez)
        await asyncio.sleep(5)
        bluez.says(FIRST, "InterfacesAdded", FIRST, controller())
        await asyncio.sleep(1)
        self.assertFalse(carrying.done())
        self.assertNotIn("READY=1", self.notified)
        self.assertIn(("Powered", False), bluez.did)
        carrying.cancel()
        await asyncio.wait({carrying})


class TheEnd(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def took(self, bluez: FakeBluez) -> float:
        now = asyncio.get_running_loop().time
        began = now()
        with contextlib.suppress(TimeoutError):
            await main.turn_off(bluez.bus())
        return now() - began

    async def test_the_radio_goes_off_and_a_bluez_that_is_gone_or_hangs_holds_nobody(
        self,
    ):
        bluez = FakeBluez()
        self.assertLess(await self.took(bluez), 0.1)
        self.assertIn(("Powered", False), bluez.did)
        bluez = FakeBluez()
        bluez.there = False
        self.assertLess(await self.took(bluez), 0.1)
        self.assertLess(await self.took(FakeBluez({})), 0.1)
        for member in ("GetManagedObjects", "Set"):
            with self.subTest(member=member):
                bluez = FakeBluez()
                bluez.hangs = {member}
                self.assertLess(await self.took(bluez), 5)


class Status(unittest.TestCase):
    def left(self, error: Exception) -> object:
        async def carry() -> None:
            async with asyncio.TaskGroup():
                raise error

        with self.assertRaises(SystemExit) as left:
            main.run(carry(), "the helper exits")
        return left.exception.code

    def test_systemd_can_tell_a_bluez_that_is_stuck_from_each_other_end(self):
        self.assertEqual(self.left(Stuck("BlueZ is stuck")), 75)
        self.assertEqual(self.left(Broken("BlueZ went away")), 1)
        self.assertEqual(self.left(ValueError()), 1)


if __name__ == "__main__":
    unittest.main()
