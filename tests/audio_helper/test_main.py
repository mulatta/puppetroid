import asyncio
import contextlib
import unittest

from clock import Clock
from fakebluez import FakeBluez

from puppetroid.audio_helper import main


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
