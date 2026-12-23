import unittest

from clock import Clock
from fakebluez import FIRST, FakeBluez, controller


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


if __name__ == "__main__":
    unittest.main()
