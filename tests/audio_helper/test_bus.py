import asyncio
import os
import unittest

from clock import Clock
from dbus_fast import Variant
from dbus_fast.errors import DBusError
from fakebluez import FIRST, SECOND, STRANGER, FakeBluez, controller, device
from fakeradio import HOST, OTHER, PHONE, FakeRadio

from puppetroid.audio_helper.bus import ADAPTER, DBUS, DEVICE, Agent, Bus
from puppetroid.audio_helper.errors import Broken, Busy, Refused
from puppetroid.audio_helper.link import Link, Pcm, Side
from puppetroid.tell import Pair, Want

HANDS_FREE = "0000111e-0000-1000-8000-00805f9b34fb"
BONDED = f"{FIRST}/dev"


class Bluez(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    def link(self) -> Link:
        return Link(FakeRadio(), lambda _: None, HOST, Want.DOWN)

    async def met(self, bluez: FakeBluez) -> Bus:
        bus = bluez.bus()
        await bus.meet()
        await bus.quiet()
        return bus

    async def test_the_radio_goes_off_and_no_window_stays(self):
        bluez = FakeBluez({FIRST: controller(powered=True)})
        await self.met(bluez)
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_change_that_is_under_way_is_waited_for(self):
        bluez = FakeBluez()
        bluez.busy = 3
        await self.met(bluez)
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_radio_that_is_still_going_off_is_turned_on_after_that(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.did.clear()
        bluez.busy = 3
        started = asyncio.get_running_loop().time()
        await bus.power(True)
        self.assertEqual(bluez.did, [("Powered", True)])
        self.assertLess(asyncio.get_running_loop().time() - started, 2)

    async def test_a_window_whose_last_change_is_under_way_is_closed_after_that(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.did.clear()
        bluez.busy = 3
        await bus.close_window()
        self.assertEqual(bluez.did, [("Pairable", False)])

    async def test_a_radio_that_stays_busy_is_given_up(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.busy = 1000
        with self.assertRaisesRegex(Broken, "Powered"):
            await bus.power(True)

    async def test_a_bond_of_another_controller_is_nobodys(self):
        for adapter, found in ((FIRST, True), (SECOND, False)):
            with self.subTest(adapter=adapter):
                bus = await self.met(
                    FakeBluez(
                        {
                            FIRST: controller(),
                            SECOND: controller(),
                            f"{adapter}/dev": device(adapter, PHONE.address),
                        }
                    )
                )
                await bus.appear()
                link = self.link()
                await bus.serve(link)
                self.assertEqual(bool(link.bonds), found)
                self.assertEqual(link.strangers, {})

    async def test_a_bond_that_appears_without_a_question_is_a_strangers(self):
        bus = await self.met(FakeBluez())
        await bus.appear()
        link = self.link()
        await bus.serve(link)
        bus._added(f"{FIRST}/dev", device(FIRST, PHONE.address))
        self.assertEqual(link.bonds, {})
        self.assertEqual(list(link.strangers), [f"{FIRST}/dev"])

    async def test_a_controller_that_is_gone_is_told_from_a_bond_that_is_gone(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        await bus.present()
        bluez.objects = {}
        with self.assertRaisesRegex(Broken, "controller went away"):
            await bus.present()

    async def test_a_host_without_a_controller_is_waited_for(self):
        bluez = FakeBluez({})
        bus = bluez.bus()
        await bus.meet()
        waiting = asyncio.create_task(bus.arrive())
        await asyncio.sleep(120)
        self.assertFalse(waiting.done())
        bluez.says(FIRST, "InterfacesAdded", FIRST, controller())
        await asyncio.wait_for(waiting, 1)
        await bus.quiet()
        self.assertEqual(bluez.did, [("Powered", False), ("Pairable", False)])

    async def test_a_bluez_that_goes_away_ends_the_wait_for_a_controller(self):
        bluez = FakeBluez({})
        bus = bluez.bus()
        await bus.meet()
        waiting = asyncio.create_task(bus.arrive())
        await asyncio.sleep(5)
        bluez.says("/", "NameOwnerChanged", "org.bluez", ":1.1", "", sender=DBUS)
        with self.assertRaisesRegex(Broken, "BlueZ went away"):
            await asyncio.wait_for(waiting, 1)

    async def test_only_bluez_itself_says_that_the_radio_went_off(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        await bus.power(True)
        bluez.turned(False, sender=STRANGER)
        self.assertFalse(bus.broken.done())
        self.assertTrue(bus.objects[FIRST, ADAPTER]["Powered"])
        bluez.turned(False)
        with self.assertRaisesRegex(Broken, "was turned off"):
            await asyncio.wait_for(bus.watch(), 60)

    async def test_the_radio_that_the_helper_turns_off_is_no_fault(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        await bus.power(True)
        await bus.power(False)
        self.assertFalse(bus.broken.done())

    async def test_the_timers_are_set_again_once_the_window_is_open(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.did.clear()
        await bus.open_window(120)
        timers = [("PairableTimeout", 120), ("DiscoverableTimeout", 120)]
        opened = [("Pairable", True), ("Discoverable", True)]
        self.assertEqual(bluez.did, [*timers, *opened, *timers])
        await bus.close_window()
        self.assertEqual(bluez.did[-2:], [("Pairable", False), ("Discoverable", False)])

    async def test_a_bluez_that_says_busy_is_told_from_a_phone_out_of_reach(self):
        for text, kind in (("busy", Busy), ("page-timeout", Refused)):
            with self.subTest(text=text):
                bluez = FakeBluez()
                bus = await self.met(bluez)
                bluez.unreached = f"br-connection-{text}"
                with self.assertRaisesRegex(Refused, text) as refused:
                    await bus.connect(PHONE)
                self.assertIs(type(refused.exception), kind)

    async def wanted(self, bluez: FakeBluez) -> None:
        bus = await self.met(bluez)
        await bus.appear()
        link = Link(bus, lambda _: None, bus.host, Want.UP)
        await bus.serve(link)

        async def repeat() -> None:
            while True:
                await asyncio.sleep(3)
                link.told(Want.UP)

        tasks = [asyncio.create_task(link.run()), asyncio.create_task(repeat())]

        async def stop() -> None:
            for task in tasks:
                task.cancel()
            await asyncio.wait(tasks)

        self.addAsyncCleanup(stop)
        await asyncio.sleep(0.1)
        bluez.did.clear()

    def out_of_reach(self) -> FakeBluez:
        bluez = FakeBluez({FIRST: controller(), BONDED: device(FIRST, PHONE.address)})
        bluez.unreached = "br-connection-page-timeout"
        return bluez

    def connected(self, bluez: FakeBluez, connected: bool) -> None:
        said = {"Connected": Variant("b", connected)}
        bluez.says(BONDED, "PropertiesChanged", DEVICE, said, [])

    def turns_off(self, bluez: FakeBluez) -> int:
        return bluez.did.count(("Powered", False))

    async def test_a_phone_that_bluez_has_connected_and_that_refuses_starts_afresh(
        self,
    ):
        bluez = self.out_of_reach()
        await self.wanted(bluez)
        await asyncio.sleep(60)
        self.assertEqual(self.turns_off(bluez), 0)
        self.connected(bluez, True)
        await asyncio.sleep(29)
        self.assertEqual(self.turns_off(bluez), 0)
        await asyncio.sleep(2)
        self.assertEqual(self.turns_off(bluez), 1)
        self.assertEqual(bluez.did[-1], ("Powered", True))

    async def test_a_phone_that_bluez_no_longer_has_connected_is_only_away(self):
        bluez = self.out_of_reach()
        await self.wanted(bluez)
        self.connected(bluez, True)
        await asyncio.sleep(20)
        self.connected(bluez, False)
        await asyncio.sleep(300)
        self.assertEqual(self.turns_off(bluez), 0)

    async def test_a_radio_that_went_off_has_nobody_connected_whatever_bluez_said_last(
        self,
    ):
        bluez = self.out_of_reach()
        await self.wanted(bluez)
        self.connected(bluez, True)
        await asyncio.sleep(31)
        self.assertEqual(self.turns_off(bluez), 1)
        await asyncio.sleep(600)
        self.assertEqual(self.turns_off(bluez), 1)

    async def test_a_pairing_without_a_passkey_is_refused_in_an_open_window(self):
        link = self.link()
        link.told(Pair(120))
        with self.assertRaises(DBusError):
            Agent(link).RequestAuthorization(OTHER.path)

    async def test_a_phone_that_opens_the_profile_is_refused_also_when_wanted(self):
        link = self.link()
        link.found(PHONE)
        for wanted in Want:
            with self.subTest(wanted=wanted):
                link.told(wanted)
                with self.assertRaises(DBusError):
                    Agent(link).AuthorizeService(PHONE.path, HANDS_FREE)

    async def test_a_question_to_a_bluez_that_is_stopped_does_not_start_it(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.there = False
        with self.assertRaisesRegex(Broken, "controller went away"):
            await bus.present()
        self.assertFalse(bluez.started)

    async def test_a_call_without_an_answer_is_named_without_the_phone(self):
        bluez = FakeBluez()
        bus = await self.met(bluez)
        bluez.hangs = {"GetAll", "Set", "RemoveDevice"}
        for asking, call in (
            (bus.watch(), "GetAll of org.bluez.AgentManager1"),
            (bus.close_window(), "Set of Pairable"),
            (bus.forget(PHONE), "RemoveDevice of org.bluez.Adapter1"),
        ):
            with self.subTest(call=call):
                with self.assertRaises(Broken) as silent:
                    await asking
                self.assertEqual(str(silent.exception), f"BlueZ does not answer {call}")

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
