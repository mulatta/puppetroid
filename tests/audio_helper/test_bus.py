import asyncio
import os
import unittest

from clock import Clock
from fakebluez import FIRST, FakeBluez, controller
from fakeradio import PHONE

from puppetroid.audio_helper.link import Pcm, Side


class Bluez(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def test_the_radio_goes_off_and_no_window_stays(self):
        bluez = FakeBluez({FIRST: controller(powered=True)})
        await bluez.bus().quiet()
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_change_that_is_under_way_is_waited_for(self):
        bluez = FakeBluez()
        bluez.busy = 3
        await bluez.bus().quiet()
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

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
