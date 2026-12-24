import asyncio
import contextlib
import itertools
import os
import sys
import unittest

from clock import Clock
from fakeradio import HOST, OTHER, PHONE, FakeRadio

from puppetroid.adapter.frames import Audio, Frame, Start, Stop, Tell
from puppetroid.audio_helper.errors import Broken, Refused, Stuck
from puppetroid.audio_helper.link import Link, Phone, Side
from puppetroid.tell import (
    Asked,
    CancelPairing,
    CarriedNothing,
    Confirm,
    Ends,
    FromHelper,
    LinkState,
    Moved,
    Pair,
    Refuse,
    Removed,
    Want,
    from_helper,
)

CHUNK = 640
AWAY, HANDSHAKE, IDLE = LinkState.AWAY, LinkState.HANDSHAKE, LinkState.IDLE
DOWN = LinkState.DOWN


class Helper(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    def setUp(self) -> None:
        self.repeats = True

    async def start(
        self,
        bonded: Phone | None = PHONE,
        wanted: Want = Want.DOWN,
        reachable: bool = True,
    ) -> FakeRadio:
        return await self.begin([bonded] if bonded else [], wanted, reachable)

    async def begin(
        self, on_disk: list[Phone], wanted: Want = Want.DOWN, reachable: bool = True
    ) -> FakeRadio:
        self.sent: list[Frame] = []
        self.radio = FakeRadio()
        self.radio.reachable = reachable
        self.link = self.radio.link = Link(self.radio, self.sent.append, HOST, wanted)
        for phone in on_disk:
            self.link.found(phone)
        self.running = asyncio.create_task(self.link.run())
        self.expelling = asyncio.create_task(self.link.expel())
        self.others = [self.expelling, asyncio.create_task(self.repeat(self.link))]
        self.addAsyncCleanup(self.stop)
        await self.wait()
        return self.radio

    async def repeat(self, link: Link) -> None:
        while True:
            await asyncio.sleep(3)
            if self.repeats and link.wanted is Want.UP:
                link.told(Want.UP)

    async def stop(self) -> None:
        for other in self.others:
            other.cancel()
        self.running.cancel()
        with contextlib.suppress(asyncio.CancelledError, Broken):
            await self.running
        for far in self.radio.far.values():
            with contextlib.suppress(OSError):
                far.close()
        self.radio.far.clear()

    async def wait(self, seconds: float = 0.1) -> None:
        await asyncio.sleep(seconds)

    async def want(self, wanted: Want) -> None:
        self.link.told(wanted)
        await self.wait()

    def said(self) -> list[FromHelper]:
        return [from_helper(frame) for frame in self.sent if isinstance(frame, Tell)]

    def states(self) -> list[LinkState]:
        return [said.state for said in self.said() if isinstance(said, Moved)]

    def last(self) -> Moved:
        return [said for said in self.said() if isinstance(said, Moved)][-1]

    def frames(self) -> list[Frame]:
        return [frame for frame in self.sent if not isinstance(frame, Tell)]

    async def broke(self) -> str:
        with self.assertRaises(Broken) as broken:
            await asyncio.wait_for(asyncio.shield(self.running), 60)
        return str(broken.exception)


class Unwanted(Helper):
    async def test_the_radio_of_a_bonded_phone_is_off_until_the_owner_wants_the_link(
        self,
    ):
        radio = await self.start()
        await self.wait(400)
        self.assertEqual(self.said(), [Ends(HOST, PHONE.address), Moved(DOWN)])
        self.assertEqual([what for _, what in radio.did], ["close"])
        await self.want(Want.UP)
        self.assertEqual(self.states()[1:], [AWAY, HANDSHAKE, IDLE])
        self.assertTrue(radio.on)

    async def test_the_link_goes_in_a_call_and_comes_back_when_wanted(self):
        radio = await self.start(wanted=Want.UP)
        radio.pcms(running=True)
        await self.wait()
        await self.want(Want.DOWN)
        self.assertEqual(self.last().state, DOWN)
        self.assertFalse(radio.on)
        self.assertEqual(self.frames(), [Start(16000), Stop()])
        tried = len(radio.times("connect"))
        await self.wait(300)
        self.assertEqual(len(radio.times("connect")), tried)
        await self.want(Want.UP)
        self.assertEqual(
            [said for said in self.said() if isinstance(said, Moved)][-3:],
            [Moved(AWAY), Moved(HANDSHAKE), Moved(IDLE)],
        )

    async def test_a_link_of_the_last_time_does_not_count(self):
        radio = await self.start()
        radio.pcms(running=True)
        radio.reachable = False
        await self.want(Want.UP)
        self.assertEqual(self.states(), [DOWN, AWAY])


class Wanted(Helper):
    async def test_without_a_bond_the_radio_is_off(self):
        radio = await self.start(bonded=None, wanted=Want.UP)
        await self.wait(200)
        self.assertEqual(self.said(), [Ends(HOST, None), Moved(LinkState.UNBONDED)])
        self.assertEqual([what for _, what in radio.did], ["close"])

    async def test_with_two_bonds_at_the_start_it_takes_neither(self):
        radio = await self.begin([PHONE, OTHER], wanted=Want.UP)
        self.assertEqual(
            self.said(),
            [Ends(HOST, None), Moved(LinkState.UNBONDED, "2 devices are bonded")],
        )
        self.assertFalse(radio.on)
        self.link.told(Pair(120))
        await self.wait()
        self.assertEqual((self.link.bonds, self.link.strangers), ({}, {}))
        for phone in (PHONE, OTHER):
            self.assertEqual(len(radio.times(f"forget {phone.path}")), 1)
        self.assertEqual(radio.window, 120)

    async def test_a_controller_that_went_away_is_no_lost_bond(self):
        radio = await self.start()
        told = self.said()
        radio.there = False
        self.link.unbonded(PHONE.path)
        self.assertIn("controller went away", await self.broke())
        self.assertEqual(self.said(), told)

    async def test_a_phone_out_of_reach_is_tried_each_second(self):
        radio = await self.start(wanted=Want.UP, reachable=False)
        await self.wait(9.5)
        at = radio.times("connect")
        self.assertEqual(len(at), 10)
        self.assertLess(at[0], 0.01)
        self.assertEqual({round(b - a, 1) for a, b in itertools.pairwise(at)}, {1.0})
        self.assertEqual(self.states(), [AWAY])

    async def test_a_phone_that_stays_out_of_reach_leaves_the_radio_and_the_helper_alone(
        self,
    ):
        radio = await self.start(wanted=Want.UP, reachable=False)
        await self.wait(120)
        self.assertEqual(len(radio.times("connect")), 121)
        self.assertEqual(radio.times("off"), [])
        self.assertFalse(self.running.done())

    async def test_a_bluez_that_is_only_busy_for_3_seconds_ends_the_helper(self):
        radio = await self.start()
        radio.busy = 1000
        await self.want(Want.UP)
        await self.wait(2.8)
        self.assertFalse(self.running.done())
        await self.wait(0.2)
        self.assertTrue(self.running.done())
        with self.assertRaises(Stuck):
            self.running.result()

    async def test_a_bluez_that_is_busy_for_a_moment_does_not_end_the_helper(self):
        radio = await self.start(reachable=False)
        for _ in range(5):
            radio.busy = 3
            await self.want(Want.UP)
            await self.wait(6)
        for _ in range(5):
            radio.busy = 1000
            await self.want(Want.DOWN)
            await self.want(Want.UP)
            await self.wait(2)
        self.assertFalse(self.running.done())

    async def test_an_answer_that_brings_no_link_counts_as_a_failed_try(self):
        radio = await self.start()
        radio.silent = True
        await self.want(Want.UP)
        await self.wait(5)
        self.assertEqual(self.last().state, AWAY)
        self.assertEqual(len(radio.times("connect")), 6)

    async def test_the_link_is_idle_when_the_phone_answers_and_before_a_codec(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(9)
        self.assertEqual(self.last().state, HANDSHAKE)
        radio.deaf = False
        await self.wait(0.2)
        self.assertEqual(self.last().state, IDLE)
        self.assertTrue(all(pcm.rate is None for pcm in self.link.pcms.values()))

    async def test_a_phone_that_answers_late_in_the_handshake_is_kept(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(28)
        radio.deaf = False
        await self.wait(60)
        self.assertEqual(self.states(), [DOWN, AWAY, HANDSHAKE, IDLE])
        self.assertEqual(len(radio.times("connect")), 1)

    async def test_a_handshake_without_an_answer_ends_and_the_next_one_may_work(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(31)
        radio.deaf = False
        await self.wait(35)
        self.assertEqual(
            [said for said in self.said() if isinstance(said, Moved)][1:],
            [
                Moved(AWAY),
                Moved(HANDSHAKE),
                Moved(AWAY, "nothing answered for 30 s, so the radio goes off"),
                Moved(HANDSHAKE),
                Moved(IDLE),
            ],
        )
        self.assertTrue(radio.on)

    async def test_a_connection_that_never_opens_starts_afresh(self):
        radio = await self.start()
        radio.stalls = True
        await self.want(Want.UP)
        await self.wait(29)
        self.assertEqual(len(radio.times("on")), 1)
        radio.stalls = False
        await self.wait(2)
        self.assertEqual(len(radio.times("off")), 1)
        self.assertEqual(self.states(), [DOWN, AWAY, AWAY, HANDSHAKE, IDLE])

    async def test_a_phone_that_is_near_and_refuses_each_try_starts_afresh(self):
        radio = await self.start(wanted=Want.UP, reachable=False)
        self.link.connected(PHONE.path)
        await self.wait(31)
        self.assertEqual(len(radio.times("off")), 1)
        self.link.disconnected(PHONE.path)
        await self.wait(300)
        self.assertEqual(len(radio.times("off")), 1)

    async def test_a_phone_that_stays_stuck_is_tried_less_and_less_often(self):
        for stuck in ("deaf", "stalls"):
            with self.subTest(stuck):
                radio = await self.start()
                setattr(radio, stuck, True)
                await self.want(Want.UP)
                await self.wait(3600)
                on = radio.times("on")
                self.assertEqual(
                    [round(b - a) for a, b in itertools.pairwise(on)],
                    [30, 60, 120, 240] + [300] * 10,
                )
                self.assertFalse(self.running.done())

    async def test_a_link_that_was_ready_starts_with_the_short_limit_again(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        radio.deaf = False
        await self.wait(130)
        self.assertEqual(self.last().state, IDLE)
        radio.deaf, before = True, len(radio.times("on"))
        self.link.answered = None
        radio.leave()
        await self.wait(35)
        self.assertEqual(len(radio.times("on")), before + 1)

    async def test_a_phone_that_was_stuck_and_went_out_of_reach_starts_with_the_short_limit_again(
        self,
    ):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)
        radio.reachable = False
        radio.leave()
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)
        radio.reachable = True
        await self.wait(29)
        self.assertEqual(len(radio.times("off")), 2)
        await self.wait(3)
        self.assertEqual(len(radio.times("off")), 3)

    async def test_a_phone_that_was_stuck_and_is_away_for_a_moment_keeps_the_longer_limit(
        self,
    ):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)
        radio.reachable, radio.late = False, 5.12
        radio.leave()
        await self.wait(25)
        radio.reachable = True
        await self.wait(115)
        self.assertEqual(len(radio.times("off")), 2)
        await self.wait(12)
        self.assertEqual(len(radio.times("off")), 3)

    async def test_a_phone_that_misses_one_try_after_each_fresh_start_is_tried_less_and_less_often(
        self,
    ):
        radio = await self.start()
        radio.deaf, radio.misses, radio.late = True, 1, 5.12
        await self.want(Want.UP)
        await self.wait(3600)
        self.assertEqual(
            [round(b - a) for a, b in itertools.pairwise(radio.times("on"))],
            [36, 66, 126, 246] + [306] * 10,
        )

    async def test_a_phone_whose_tries_take_20_seconds_to_fail_is_away(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        radio.reachable, radio.late = False, 20
        radio.leave()
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)
        radio.reachable = True
        await self.wait(40)
        self.assertEqual(len(radio.times("off")), 3)

    async def test_a_bluez_that_is_busy_breaks_the_time_that_the_phone_is_away(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        radio.reachable = False
        radio.leave()
        await self.wait(20)
        radio.busy = 2
        await self.wait(25)
        radio.reachable = True
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)

    async def test_a_phone_that_answers_a_try_breaks_the_time_that_it_is_away(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        radio.reachable = False
        radio.leave()
        await self.wait(20)
        radio.reachable, radio.silent = True, True
        await self.wait(2)
        radio.reachable = False
        await self.wait(23)
        radio.reachable, radio.silent = True, False
        await self.wait(100)
        self.assertEqual(len(radio.times("off")), 2)

    async def test_a_bluez_that_is_busy_says_nothing_of_the_phone(self):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        radio.busy = 2
        radio.leave()
        await self.wait(35)
        self.assertEqual(len(radio.times("off")), 2)

    async def test_a_try_that_fails_after_the_short_limit_keeps_the_longer_one(self):
        radio = await self.start(reachable=False)
        radio.late = 40
        await self.want(Want.UP)
        await self.wait(600)
        self.assertEqual([round(at) for at in radio.times("off")], [30])
        self.assertEqual(len(radio.times("connect")), 15)

    async def test_a_phone_that_stays_connected_and_refuses_is_tried_less_and_less_often(
        self,
    ):
        radio = await self.start(reachable=False)
        radio.connects = True
        await self.want(Want.UP)
        await self.wait(3600)
        self.assertEqual(
            [round(b - a) for a, b in itertools.pairwise(radio.times("on"))],
            [30, 60, 120, 240] + [300] * 10,
        )

    async def test_a_link_that_the_owner_did_not_want_starts_with_the_short_limit_again(
        self,
    ):
        radio = await self.start()
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(100)
        await self.want(Want.DOWN)
        await self.want(Want.UP)
        before = len(radio.times("on"))
        await self.wait(29)
        self.assertEqual(len(radio.times("on")), before)
        await self.wait(2)
        self.assertEqual(len(radio.times("on")), before + 1)

    async def test_a_phone_that_connects_by_itself_is_taken(self):
        radio = await self.start(wanted=Want.UP, reachable=False)
        radio.pcms()
        await self.wait()
        self.assertEqual(self.last(), Moved(IDLE))

    async def test_a_phone_that_comes_back_has_to_answer_again(self):
        radio = await self.start(wanted=Want.UP)
        self.assertEqual(self.last(), Moved(IDLE))
        radio.deaf, radio.silent = True, True
        radio.leave()
        await self.wait()
        radio.pcms()
        await self.wait(5)
        self.assertEqual(self.last().state, HANDSHAKE)

    async def test_another_device_that_connects_changes_nothing(self):
        radio = await self.start(wanted=Want.UP, reachable=False)
        for side in Side:
            radio.pcm(side, running=True, phone=OTHER)
        await self.wait()
        self.assertEqual(self.states(), [AWAY])
        self.assertEqual(self.frames(), [])

    async def test_a_lost_bond_is_told(self):
        await self.start()
        self.link.unbonded(PHONE.path)
        await self.wait()
        self.assertEqual(
            self.said()[-2:],
            [Ends(HOST, None), Moved(LinkState.UNBONDED, "the bond is gone")],
        )


class Silence(Helper):
    AFRESH = "a call heard nothing over the link, so the radio goes off"

    def moves(self) -> list[Moved]:
        return [said for said in self.said() if isinstance(said, Moved)]

    async def test_a_link_that_carried_nothing_in_a_call_starts_afresh(self):
        radio = await self.start(wanted=Want.UP)
        self.assertEqual(self.last(), Moved(IDLE))
        await self.wait(600)
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), 1)
        self.assertEqual(
            self.moves()[-3:], [Moved(AWAY, self.AFRESH), Moved(HANDSHAKE), Moved(IDLE)]
        )
        self.assertTrue(radio.on)

    async def test_a_link_that_has_audio_open_and_carried_nothing_starts_afresh(self):
        radio = await self.start(wanted=Want.UP)
        radio.pcms(running=True)
        await self.wait()
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(self.frames(), [Start(16000), Stop()])
        self.assertEqual(len(radio.times("off")), 1)
        self.assertEqual(self.last(), Moved(IDLE))

    async def test_a_link_that_is_not_ready_keeps_its_own_clock(self):
        radio = await self.start()
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(self.states(), [DOWN])
        radio.deaf = True
        await self.want(Want.UP)
        await self.wait(5)
        self.link.told(CarriedNothing())
        await self.wait(24)
        self.assertEqual(radio.times("off"), [])
        await self.wait(2)
        self.assertEqual(len(radio.times("off")), 1)
        await self.wait(58)
        self.assertEqual(len(radio.times("off")), 1)

    async def test_a_phone_that_never_carries_audio_is_started_afresh_less_and_less_often(
        self,
    ):
        radio = await self.start(wanted=Want.UP)
        for _ in range(330):
            self.link.told(CarriedNothing())
            await self.wait(11)
        gaps = [b - a for a, b in itertools.pairwise(radio.times("off"))]
        limits = [60, 120, 240] + [300] * 10
        self.assertEqual(len(gaps), len(limits), gaps)
        for gap, limit in zip(gaps, limits, strict=True):
            self.assertTrue(limit <= gap < limit + 11, gaps)
        self.assertEqual(self.last(), Moved(IDLE))
        self.assertFalse(self.running.done())

    async def test_a_link_that_carried_samples_starts_afresh_at_once_again(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        radio.pcms(running=True)
        await self.wait()
        os.write(radio.far[Side.HEARD].samples, bytes(CHUNK))
        await self.wait()
        self.assertEqual(self.frames()[-1], Audio(bytes(CHUNK)))
        radio.pcms(running=False)
        await self.wait(5)
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), 2)

    async def test_a_link_that_only_opened_audio_has_carried_nothing_yet(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        radio.pcms(running=True)
        await self.wait(5)
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), 1)
        self.assertEqual(self.last(), Moved(LinkState.CARRYING))

    async def test_a_link_that_the_owner_did_not_want_starts_afresh_at_once_again(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        await self.want(Want.DOWN)
        await self.want(Want.UP)
        self.assertEqual(self.last(), Moved(IDLE))
        before = len(radio.times("off"))
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), before + 1)

    async def test_a_handshake_after_a_silent_call_waits_the_longer_limit(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        radio.deaf = True
        self.link.answered = None
        radio.leave()
        await self.wait(59)
        self.assertEqual(len(radio.times("off")), 1)
        await self.wait(2)
        self.assertEqual(len(radio.times("off")), 2)

    async def test_a_phone_that_misses_one_try_after_each_fresh_start_is_not_started_afresh_for_each_call(
        self,
    ):
        radio = await self.start(wanted=Want.UP)
        radio.misses, radio.late = 1, 5.12
        for _ in range(60):
            self.link.told(CarriedNothing())
            await self.wait(11)
        gaps = [b - a for a, b in itertools.pairwise(radio.times("off"))]
        limits = [60, 120, 240]
        self.assertEqual(len(gaps), len(limits), gaps)
        for gap, limit in zip(gaps, limits, strict=True):
            self.assertTrue(limit <= gap < limit + 11, gaps)

    async def test_a_ready_link_ends_the_row_once_the_phone_has_sent_samples(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        radio.pcms(running=True)
        await self.wait()
        os.write(radio.far[Side.HEARD].samples, bytes(CHUNK))
        await self.wait()
        radio.pcms(running=False)
        await self.wait()
        radio.deaf = True
        self.link.answered = None
        radio.leave()
        await self.wait(31)
        self.assertEqual(len(radio.times("off")), 2)
        radio.deaf = False
        await self.wait(5)
        self.assertEqual(self.last(), Moved(IDLE))
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), 3)

    async def test_a_stuck_handshake_after_a_silent_call_does_not_end_the_row(self):
        radio = await self.start(wanted=Want.UP)
        self.link.told(CarriedNothing())
        await self.wait(5)
        radio.deaf = True
        self.link.answered = None
        radio.leave()
        await self.wait(61)
        self.assertEqual(len(radio.times("off")), 2)
        radio.deaf = False
        await self.wait(5)
        self.assertEqual(self.last(), Moved(IDLE))
        self.link.told(CarriedNothing())
        await self.wait()
        self.assertEqual(len(radio.times("off")), 2)


class Wish(Helper):
    async def test_a_new_wish_for_an_idle_link_gets_one_fresh_report(self):
        radio = await self.start(wanted=Want.UP)
        self.assertEqual(self.last(), Moved(IDLE))
        self.sent.clear()
        self.link.told(Want.DOWN)
        await self.want(Want.UP)
        self.assertEqual(self.said(), [Moved(IDLE)])
        await self.want(Want.UP)
        self.assertEqual(self.said(), [Moved(IDLE)])
        self.assertEqual(len(radio.times("connect")), 1)

    async def test_a_new_wish_after_the_phone_leaves_gets_no_idle_report(self):
        radio = await self.start(wanted=Want.UP)
        self.sent.clear()
        self.link.told(Want.DOWN)
        self.link.told(Want.UP)
        radio.reachable = False
        radio.leave()
        await self.wait()
        self.assertEqual(self.states(), [AWAY])

    async def test_a_wish_that_the_owner_does_not_repeat_ends_after_10_seconds(self):
        radio = await self.start(wanted=Want.UP)
        radio.pcms(running=True)
        await self.wait(60)
        self.assertEqual(self.frames(), [Start(16000)])
        self.repeats = False
        self.link.told(Want.UP)
        await self.wait(9.9)
        self.assertTrue(radio.on)
        await self.wait(0.2)
        self.assertFalse(radio.on)
        self.assertEqual(self.frames(), [Start(16000), Stop()])
        self.assertEqual(
            self.last(), Moved(DOWN, "the owner did not repeat its wish for the link")
        )
        await self.want(Want.UP)
        self.assertEqual(self.last(), Moved(IDLE))

    async def test_the_first_wish_ends_too(self):
        self.repeats = False
        radio = await self.start(wanted=Want.UP)
        await self.wait(10)
        self.assertFalse(radio.on)

    async def test_a_wish_that_was_taken_back_does_not_end_a_later_one(self):
        self.repeats = False
        radio = await self.start(wanted=Want.UP)
        await self.wait(5)
        await self.want(Want.DOWN)
        await self.want(Want.UP)
        await self.wait(9)
        self.assertTrue(radio.on)


class PairingWindow(Helper):
    async def ask(
        self, passkey: str = "012345", phone: Phone = PHONE
    ) -> asyncio.Task[bool]:
        question = asyncio.create_task(self.link.confirm(phone.path, passkey))
        await self.wait()
        return question

    async def test_a_pairing_with_the_right_passkey_makes_the_bond(self):
        radio = await self.start()
        self.link.told(Pair(120))
        await self.wait()
        self.assertEqual((self.link.strangers, radio.window), ({}, 120))
        self.assertEqual(len(radio.times(f"forget {PHONE.path}")), 1)
        self.assertNotIn(Removed(), self.said())
        self.assertTrue(radio.on)
        self.assertEqual(self.said()[-2:], [Ends(HOST, None), Moved(LinkState.PAIRING)])
        question = await self.ask()
        self.assertEqual(self.said()[-1], Asked("012345"))
        self.link.told(Confirm("012345"))
        self.assertTrue(await question)
        await self.wait()
        self.assertIsNone(radio.window)
        self.link.bonded(PHONE)
        await self.wait()
        self.assertEqual(self.last(), Moved(DOWN))
        self.assertFalse(radio.on)

    async def paired(self) -> None:
        await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        self.link.told(Confirm("012345"))
        self.assertTrue(await question)
        self.link.bonded(PHONE)
        await self.wait()

    def nobody(self, radio: FakeRadio, stranger: Phone, told: int = 0) -> None:
        self.assertEqual(len(radio.times(f"forget {stranger.path}")), 1)
        self.assertEqual(self.link.bonds, {})
        self.assertEqual(self.link.strangers, {})
        self.assertNotIn(Ends(HOST, stranger.address), self.said()[told:])
        self.assertEqual(self.said()[told:].count(Removed()), 1)

    async def test_a_bond_without_a_question_goes_and_the_window_stays_for_the_phone(
        self,
    ):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        await self.wait()
        self.link.bonded(OTHER)
        await self.wait()
        self.nobody(radio, OTHER)
        self.assertEqual((self.last(), radio.window), (Moved(LinkState.PAIRING), 120))
        question = await self.ask()
        self.link.bonded(OTHER)
        await self.wait()
        self.assertFalse(question.done())
        self.link.told(Confirm("012345"))
        self.assertTrue(await question)
        self.link.bonded(OTHER)
        await self.wait()
        self.assertEqual(len(radio.times(f"forget {OTHER.path}")), 3)
        self.assertEqual(self.said().count(Removed()), 3)
        self.link.bonded(PHONE)
        await self.wait()
        self.assertEqual(self.last(), Moved(DOWN))
        self.assertEqual(self.link.bonds, {PHONE.path: PHONE})

    async def test_a_stranger_whom_bluez_keeps_ends_the_helper(self):
        radio = await self.start(wanted=Want.UP)
        radio.keeps_strangers = True
        self.link.bonded(OTHER)
        await self.wait(0.8)
        self.assertFalse(self.expelling.done())
        await self.wait(0.2)
        with self.assertRaises(Refused):
            await asyncio.wait_for(asyncio.shield(self.expelling), 1)
        self.assertNotIn(Removed(), self.said())

    async def test_a_bond_before_the_answer_to_its_question_goes(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask(phone=OTHER)
        self.link.bonded(OTHER)
        await self.wait()
        self.nobody(radio, OTHER)
        self.link.told(Refuse("012345"))
        self.assertFalse(await question)

    async def test_a_bond_that_comes_after_its_window_goes(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        await self.ask()
        self.link.told(Confirm("012345"))
        await self.wait(31)
        self.link.bonded(PHONE)
        await self.wait()
        self.nobody(radio, PHONE)
        self.assertFalse(radio.on)

    async def test_after_a_lost_bond_only_a_new_question_makes_one(self):
        await self.paired()
        self.link.unbonded(PHONE.path)
        await self.wait()
        told = len(self.said())
        self.link.bonded(PHONE)
        await self.wait()
        self.nobody(self.radio, PHONE, told)
        self.assertFalse(self.radio.on)

    async def test_a_bond_of_a_stranger_does_not_touch_the_call_of_the_phone(self):
        radio = await self.start(wanted=Want.UP, reachable=False)
        radio.pcms(running=True)
        await self.wait()
        self.link.bonded(OTHER)
        await self.wait()
        self.assertEqual(len(radio.times(f"forget {OTHER.path}")), 1)
        self.assertEqual(self.link.bonds, {PHONE.path: PHONE})
        self.assertEqual(self.frames(), [Start(16000)])

    async def test_a_refused_passkey_closes_the_window_and_bonds_nobody(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        self.link.told(Refuse("012345"))
        self.assertFalse(await question)
        await self.wait()
        self.assertIsNone(radio.window)
        self.assertEqual(
            self.last(), Moved(LinkState.UNBONDED, "the owner refused the passkey")
        )

    async def test_the_owner_can_end_a_window_without_a_passkey(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        await self.wait()
        self.link.told(CancelPairing())
        await self.wait()
        self.assertIsNone(radio.window)
        self.assertFalse(radio.on)
        self.assertFalse(await self.link.confirm(PHONE.path, "012345"))

    async def test_cancelling_refuses_a_question_already_on_its_way(self):
        await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        self.link.told(CancelPairing())
        self.assertFalse(await question)

    async def test_no_passkey_is_asked_without_a_window(self):
        await self.start()
        self.assertFalse(await self.link.confirm(OTHER.path, "012345"))
        self.assertNotIn(Asked("012345"), self.said())

    async def test_a_window_serves_one_question(self):
        await self.start(bonded=None)
        self.link.told(Pair(120))
        first = await self.ask()
        self.assertFalse(await self.link.confirm(OTHER.path, "543210"))
        self.link.told(Confirm("543210"))
        self.link.told(Refuse("543210"))
        await self.wait()
        self.assertEqual(self.last(), Moved(LinkState.PAIRING))
        self.assertFalse(first.done())
        self.assertNotIn(Asked("543210"), self.said())

    async def test_a_yes_that_comes_after_a_cancel_confirms_nobody(self):
        await self.start(bonded=None)
        self.link.told(Pair(120))
        first = await self.ask()
        self.link.cancelled()
        self.assertFalse(await first)
        self.link.told(Confirm("012345"))
        self.assertFalse(await self.link.confirm(OTHER.path, "543210"))
        self.link.told(Pair(120))
        second = await self.ask("543210", OTHER)
        self.link.told(Confirm("012345"))
        await self.wait()
        self.assertFalse(second.done())

    async def test_a_window_ends_by_itself(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        await self.wait(119)
        self.assertEqual(radio.window, 120)
        await self.wait(1)
        self.assertIsNone(radio.window)
        self.assertFalse(await question)
        self.assertEqual(
            self.last(), Moved(LinkState.UNBONDED, "nobody paired in time")
        )

    async def test_what_the_old_bond_still_says_does_not_end_the_window(self):
        radio = await self.start()
        self.link.told(Pair(120))
        self.link.bonded(PHONE)
        await self.wait()
        self.assertEqual(self.last(), Moved(LinkState.PAIRING))
        self.assertEqual(self.link.bonds, {})
        self.assertEqual((self.link.strangers, radio.window), ({}, 120))

    async def test_a_phone_that_leaves_ends_its_pairing_and_no_other(self):
        await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        self.link.disconnected(OTHER.path)
        self.link.told(Confirm("012345"))
        self.assertTrue(await question)
        await self.wait()
        self.assertEqual(self.last(), Moved(LinkState.PAIRING))
        self.link.disconnected(PHONE.path)
        await self.wait()
        self.assertEqual(
            self.last(), Moved(LinkState.UNBONDED, "the phone ended the pairing")
        )

    async def test_a_confirmed_pairing_that_makes_no_bond_ends(self):
        await self.start(bonded=None)
        self.link.told(Pair(120))
        question = await self.ask()
        self.link.told(Confirm("012345"))
        self.assertTrue(await question)
        await self.wait(31)
        self.assertEqual(
            self.last(),
            Moved(LinkState.UNBONDED, "the phone did not finish the pairing"),
        )

    async def test_a_second_request_opens_a_whole_window_again(self):
        radio = await self.start(bonded=None)
        self.link.told(Pair(120))
        await self.wait(100)
        self.link.told(Pair(120))
        await self.wait(100)
        self.assertEqual(radio.window, 120)
        self.assertEqual(len(radio.times("open")), 2)


class Calls(Helper):
    async def carrying(self, rate: int = 16000) -> FakeRadio:
        radio = await self.start(wanted=Want.UP, reachable=False)
        radio.pcms(rate, running=True)
        await self.wait()
        self.assertEqual(self.frames(), [Start(rate)])
        return radio

    def left(self) -> bytes:
        return os.read(self.radio.far[Side.SPOKEN].samples, 1 << 16)

    async def test_a_new_wish_gets_a_carrying_report_without_a_break_in_audio(self):
        await self.carrying()
        self.sent.clear()
        self.link.told(Want.DOWN)
        await self.want(Want.UP)
        self.assertEqual(self.said(), [Moved(LinkState.CARRYING)])
        self.assertEqual(self.frames(), [])

    async def test_samples_go_both_ways_in_chunks_of_20_ms(self):
        for rate, chunk in ((16000, 640), (8000, 320)):
            with self.subTest(rate=rate):
                radio = await self.carrying(rate)
                said = os.urandom(chunk * 3)
                for at in range(0, len(said), chunk // 4):
                    os.write(radio.far[Side.HEARD].samples, said[at : at + chunk // 4])
                    await self.wait(0.005)
                self.assertEqual(
                    self.frames()[1:],
                    [Audio(said[at : at + chunk]) for at in range(0, chunk * 3, chunk)],
                )
                self.link.play(Audio(said))
                self.assertEqual(self.left(), said)
                await self.stop()

    @unittest.skipUnless(
        sys.platform == "linux", "only Linux counts what waits at the writing end"
    )
    async def test_what_does_not_leave_is_dropped_and_does_not_pile_up(self):
        await self.carrying()
        for n in range(50):
            self.link.play(Audio(bytes([n]) * CHUNK))
        self.assertEqual(self.left(), b"".join(bytes([n]) * CHUNK for n in range(5)))
        self.link.play(Audio(b"\x07" * CHUNK))
        self.assertEqual(self.left(), b"\x07" * CHUNK)

    @unittest.skipUnless(
        sys.platform == "linux", "only Linux counts what waits at the writing end"
    )
    async def test_a_side_that_takes_no_samples_for_3_seconds_ends_the_helper(self):
        await self.carrying()
        for _ in range(140):
            self.link.play(Audio(bytes(CHUNK)))
            await self.wait(0.02)
        self.left()
        for _ in range(150):
            self.link.play(Audio(bytes(CHUNK)))
            await self.wait(0.02)
        self.assertFalse(self.running.done())
        for _ in range(20):
            self.link.play(Audio(bytes(CHUNK)))
            await self.wait(0.02)
        self.assertIn("takes no samples", await self.broke())

    @unittest.skipUnless(
        sys.platform == "linux", "only Linux counts what waits at the writing end"
    )
    async def test_at_most_the_newest_100_ms_wait_after_a_stall(self):
        await self.carrying()
        said = os.urandom(8192)
        self.link.play(Audio(said))
        self.link.play(Audio(said))
        self.assertEqual(self.left(), said[-5 * CHUNK :])

    async def test_samples_that_come_in_halves_leave_whole(self):
        radio = await self.carrying()
        said = os.urandom(CHUNK * 2)
        for part in (said[: CHUNK + 1], said[CHUNK + 1 :]):
            os.write(radio.far[Side.HEARD].samples, part)
            await self.wait()
        self.assertEqual(self.frames()[1:], [Audio(said[:CHUNK]), Audio(said[CHUNK:])])

    async def test_the_pipes_of_a_call_close_with_it(self):
        radio = await self.carrying()
        far = radio.far.copy()
        for side in Side:
            os.set_blocking(far[side].samples, False)
            far[side].control.setblocking(False)
        radio.pcms(running=False)
        await self.wait()
        self.assertEqual(os.read(far[Side.SPOKEN].samples, 1), b"")
        with self.assertRaises(BrokenPipeError):
            os.write(far[Side.HEARD].samples, b"\0\0")
        for side in Side:
            self.assertEqual(far[side].control.recv(1), b"")

    async def test_nothing_of_a_call_reaches_the_next_one(self):
        radio = await self.carrying()
        os.write(radio.far[Side.HEARD].samples, b"\x01" * 100)
        self.link.play(Audio(b"\x01" * CHUNK))
        await self.wait()
        first = radio.far.copy()
        radio.pcms(running=False)
        await self.wait()
        self.assertEqual(self.frames(), [Start(16000), Stop()])
        self.link.play(Audio(b"\x01" * CHUNK))
        radio.pcms(8000, running=True)
        await self.wait()
        self.assertEqual(self.frames()[2:], [Start(8000)])
        os.write(radio.far[Side.HEARD].samples, b"\x02" * 320)
        self.link.play(Audio(b"\x02" * 320))
        await self.wait()
        self.assertEqual(self.frames()[3:], [Audio(b"\x02" * 320)])
        self.assertEqual(self.left(), b"\x02" * 320)
        for far in first.values():
            far.close()

    async def test_a_call_that_ends_before_its_pipes_open_does_not_end_the_helper(
        self,
    ):
        radio = await self.start(wanted=Want.UP)
        radio.opens = False
        radio.pcms(running=True)
        await self.wait(4)
        radio.pcms(running=False)
        await self.wait(10)
        self.assertEqual(self.last(), Moved(IDLE))
        radio.pcms(running=True)
        await self.wait(4)
        self.assertFalse(self.running.done())
        self.assertIn("refused Open", await self.broke())

    async def test_a_phone_that_leaves_stops_the_audio(self):
        radio = await self.carrying()
        radio.far.pop(Side.HEARD).close()
        radio.leave()
        await self.wait()
        self.assertEqual(self.frames(), [Start(16000), Stop()])
        self.assertEqual(self.last(), Moved(AWAY, "the phone is not connected"))

    async def test_a_pipe_that_closes_in_a_call_ends_the_helper(self):
        for side in Side:
            with self.subTest(side=side):
                radio = await self.carrying()
                radio.far.pop(side).close()
                self.link.play(Audio(bytes(CHUNK)))
                self.assertIn("closed the pipe", await self.broke())
                self.assertEqual(self.frames()[-1], Stop())
                await self.stop()


if __name__ == "__main__":
    unittest.main()
