import asyncio
import os
import unittest

from clock import Clock
from fakebluez import FIRST, SECOND, FakeBluez, controller, device
from fakeradio import HOST, OTHER, PHONE, FakeRadio

from puppetroid.audio_helper.bus import Agent
from puppetroid.audio_helper.errors import Broken
from puppetroid.audio_helper.link import Link, Pcm, Side
from puppetroid.tell import Pair, Want


class Bluez(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    def link(self) -> Link:
        return Link(FakeRadio(), lambda _: None, HOST, Want.DOWN)

    async def test_the_radio_goes_off_and_no_window_stays(self):
        bluez = FakeBluez({FIRST: controller(powered=True)})
        await bluez.bus().quiet()
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_change_that_is_under_way_is_waited_for(self):
        bluez = FakeBluez()
        bluez.busy = 3
        await bluez.bus().quiet()
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_bond_of_another_controller_is_nobodys(self):
        for adapter, found in ((FIRST, True), (SECOND, False)):
            with self.subTest(adapter=adapter):
                bus = FakeBluez(
                    {
                        FIRST: controller(),
                        SECOND: controller(),
                        f"{adapter}/dev": device(adapter, PHONE.address),
                    }
                ).bus()
                await bus.quiet()
                await bus.appear()
                link = self.link()
                await bus.serve(link)
                self.assertEqual(bool(link.bonds), found)
                self.assertEqual(link.strangers, {})

    async def test_a_bond_that_appears_without_a_question_is_a_strangers(self):
        bus = FakeBluez().bus()
        await bus.quiet()
        await bus.appear()
        link = self.link()
        await bus.serve(link)
        bus._added(f"{FIRST}/dev", device(FIRST, PHONE.address))
        self.assertEqual(link.bonds, {})
        self.assertEqual(list(link.strangers), [f"{FIRST}/dev"])

    async def test_a_controller_that_is_gone_is_told_from_a_bond_that_is_gone(self):
        bluez = FakeBluez()
        bus = bluez.bus()
        await bus.quiet()
        await bus.present()
        bluez.objects = {}
        with self.assertRaisesRegex(Broken, "controller went away"):
            await bus.present()

    async def test_a_cancel_of_bluez_ends_the_question(self):
        link = self.link()
        link.told(Pair(120))
        question = asyncio.create_task(link.confirm(OTHER.path, "012345"))
        await asyncio.sleep(0)
        Agent(link).Cancel()
        self.assertFalse(await asyncio.wait_for(question, 1))

    async def test_the_pipes_of_a_call_that_ended_before_they_came_are_closed(self):
        bluez = FakeBluez()
        heard = Pcm("/pcm", PHONE.path, Side.HEARD, 16000, True)
        opening = asyncio.create_task(bluez.bus().open(heard))
        await asyncio.sleep(0.1)
        opening.cancel()
        await asyncio.wait({opening})
        self.assertTrue(opening.cancelled())
        pipes = os.pipe(), os.pipe()
        for reading, _ in pipes:
            self.addCleanup(os.close, reading)
            os.set_blocking(reading, False)
        assert bluez.opening is not None
        bluez.opening.set_result(
            bluez.reply("hh", 0, 1, unix_fds=[writing for _, writing in pipes])
        )
        await asyncio.sleep(0.1)
        self.assertEqual([os.read(reading, 1) for reading, _ in pipes], [b"", b""])


if __name__ == "__main__":
    unittest.main()
