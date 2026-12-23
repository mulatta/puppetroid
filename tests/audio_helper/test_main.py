import asyncio
import contextlib
import os
import socket
import unittest

from clock import Clock
from fakebluez import FakeBluez
from fakeradio import HOST, PHONE, FakeRadio

from puppetroid.audio_helper import main
from puppetroid.audio_helper.errors import Broken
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
        link.bonded(PHONE)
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
        bluez = FakeBluez()
        bluez.hangs = True
        self.assertLess(await self.took(bluez), 5)


if __name__ == "__main__":
    unittest.main()
