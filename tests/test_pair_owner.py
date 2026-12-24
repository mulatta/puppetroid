import asyncio
import subprocess
import threading
from collections.abc import Callable
from dataclasses import replace
from itertools import chain, repeat
from unittest import mock

from fakeadb import FakeAdb
from fakecompanion import WAIT
from fakeserver import FakeServer
from test_bond import ADDRESS, DUMP, ENDS, HOST, OFF, OTHER, PHONE, Radio, devices
from test_call_audio import LINKED, Linked
from test_calls import companion
from test_pairing import (
    AVAILABLE,
    CANCEL,
    CONNECTED,
    CONTACTS,
    DIALOG,
    KEY,
    KO_AVAILABLE,
    KO_CONNECTED,
    KO_DIALOG,
    KO_NEW,
    KO_SEARCH,
    NEW,
    PAIR,
    SEARCH,
    TITLE,
    node,
)
from test_pairing import HOST as ROW

from puppetroid import phone
from puppetroid.adapter.frames import Tell
from puppetroid.adapter.nodes import Node
from puppetroid.model import COMPANION, Finding, Reason
from puppetroid.owner import run_device
from puppetroid.peer import AdapterUser
from puppetroid.tell import (
    Asked,
    CancelPairing,
    Confirm,
    Ends,
    LinkState,
    Moved,
    Pair,
    Refuse,
    ToHelper,
    Want,
    tell,
    to_helper,
)
from puppetroid.turn import Lease, LeaseError

SETTINGS = (
    "am",
    "start",
    "-W",
    "--user",
    "0",
    "-a",
    "android.settings.BLUETOOTH_SETTINGS",
    "--activity-clear-task",
    "-p",
    "com.android.settings",
)
WINDOW = ("dumpsys", "window")
PAGE = [SEARCH, AVAILABLE, ROW]
KO_PAGE = [KO_SEARCH, KO_AVAILABLE, ROW]


class PairOwner(Linked):
    fake_helper = False
    config = LINKED | {
        "devices": {"phone": {"calls": True, "audioLink": "audio", "radioName": "Desk"}}
    }

    async def asyncSetUp(self):
        await super().asyncSetUp()
        now = asyncio.get_running_loop().time
        self.enterContext(mock.patch("puppetroid.pairing.monotonic", now))
        self.enterContext(mock.patch("puppetroid.companion.SILENCE", 3600))
        await self.owner.settle()
        radio = self.radio = Radio()
        radio.apps[COMPANION] = companion()
        radio.dialer = COMPANION
        radio.answers.update(
            {DUMP: devices(), WINDOW: "isKeyguardShowing=false", SETTINGS: "Status: ok"}
        )
        self.enterContext(mock.patch.object(subprocess, "run", FakeAdb(radio)))
        self.owner.run = run_device
        self.server = FakeServer("phone")
        self.owner.servers["phone"] = self.server
        self.owner.home = lambda name: self.server.restore()
        self.server.answers["click"] = True
        self.screens = self.enterContext(mock.patch.object(phone, "read_screen"))
        self.screens.side_effect = [[CONNECTED, NEW], PAGE, DIALOG, DIALOG]
        self.linked = self.owner.audio_links["phone"]
        self.messages: list[ToHelper] = []
        self.passkey = "001234"
        self.phone_bonds = True
        self.host_bonds = True
        self.linked.plug(mock.Mock(send=self.sent))
        self.linked.told(tell(Ends(HOST, None)))
        self.linked.told(tell(Moved(LinkState.UNBONDED)))
        self.mobile = await self.up()

    def sent(self, frame: Tell):
        message = to_helper(frame)
        self.messages.append(message)
        match message:
            case Pair():
                self.linked.told(tell(Ends(HOST, None)))
                self.linked.told(tell(Moved(LinkState.PAIRING)))
                if self.passkey:
                    self.linked.told(tell(Asked(self.passkey)))
            case Confirm():
                if not self.host_bonds:
                    return
                if self.phone_bonds:
                    self.radio.answers[DUMP] = devices(HOST) + OFF
                self.linked.told(tell(ENDS))
                self.linked.told(tell(Moved(LinkState.DOWN)))
            case Want.UP:
                asyncio.get_running_loop().call_soon(
                    self.linked.told, tell(Moved(LinkState.IDLE))
                )
            case Want.DOWN if self.state() is LinkState.IDLE:
                asyncio.get_running_loop().call_later(
                    0.3, self.linked.told, tell(Moved(LinkState.DOWN))
                )

    def state(self) -> LinkState | None:
        helper = self.linked.helper
        return None if helper is None else helper.moved.state

    async def listed_calls(self, *calls: str):
        self.mobile.calls()
        for call in calls:
            self.mobile.call(call, "ringing")
        companion = self.owner.companions["phone"]
        async with asyncio.timeout(WAIT):
            while companion.listed is None or set(companion.calls) != set(calls):
                await asyncio.sleep(0.001)

    def shows(self, *screens: list[Node]):
        *before, last = screens
        self.screens.side_effect = chain(before, repeat(last))

    def taps(self):
        return [args[:2] for method, args in self.server.calls if method == "click"]

    async def reconcile(self):
        async with asyncio.timeout(WAIT * 10):
            return (await self.owner.reconcile_now("phone"))[1]

    async def test_only_two_matching_reads_confirm_and_the_bond_is_checked_again(self):
        await self.listed_calls()
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(
            self.messages, [Want.DOWN, Pair(120), Confirm("001234"), Want.UP]
        )
        self.assertIn(SETTINGS, self.radio.reads)
        self.assertEqual(self.taps(), [[50, 40], [50, 90], [80, 90]])
        self.assertEqual(self.server.log[-2:], ["home", "stop"])
        self.assertTrue(self.linked.bonded())
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.messages.count(Pair(120)), 1)
        written = self.written()
        self.assertEqual(self.recorded.records("pairing")[-1]["outcome"], "bonded")
        for secret in (HOST, PHONE, self.passkey):
            self.assertNotIn(secret.encode(), written)
            self.assertNotIn(secret, self.stderr.getvalue())

    async def test_unknown_access_keeps_the_bond_and_the_link(self):
        await self.listed_calls()
        self.linked.told(tell(ENDS))
        self.linked.told(tell(Moved(LinkState.DOWN)))
        self.radio.answers[DUMP] = devices(HOST)
        self.assertEqual(
            await self.reconcile(), [Finding("audioLink.access", Reason.COMMAND_FAILED)]
        )
        self.assertEqual(self.messages, [Want.DOWN, Want.UP])
        self.assertNotIn(SETTINGS, self.radio.reads)
        self.assertEqual(self.radio.reads.count(DUMP), 1)

    async def test_a_phone_that_lost_its_bond_while_the_link_was_up_is_paired(self):
        self.radio.answers[DUMP] = devices(HOST) + OFF
        self.linked.told(tell(ENDS))
        self.linked.told(tell(Moved(LinkState.DOWN)))
        await self.listed_calls()
        self.assertEqual(await self.reconcile(), [])
        self.assertIs(self.state(), LinkState.IDLE)
        self.messages.clear()
        self.radio.answers[DUMP] = devices()
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(
            self.messages, [Want.DOWN, Pair(120), Confirm("001234"), Want.UP]
        )
        self.assertTrue(self.linked.bonded())

    async def test_the_helper_alone_does_not_prove_the_bond(self):
        await self.listed_calls()
        self.phone_bonds = False
        findings = await self.reconcile()
        self.assertIn(Reason.DIFFERS, [f.reason for f in findings])
        self.assertFalse(self.linked.bonded())
        self.assertNotIn(Want.UP, self.messages)

    async def test_unreadable_bonds_or_a_call_or_an_unknown_list_start_no_pairing(self):
        await self.reconcile()
        await self.listed_calls("c7")
        await self.reconcile()
        self.radio.answers[ADDRESS] = "null"
        await self.listed_calls()
        await self.reconcile()
        self.radio.answers[ADDRESS] = PHONE
        self.linked.unplug()
        await self.reconcile()
        self.assertEqual(self.messages, [Want.DOWN])
        self.assertNotIn(SETTINGS, self.radio.reads)

    async def test_a_gap_before_the_host_address_starts_no_pairing(self):
        await self.listed_calls()
        self.linked.told(tell(ENDS))
        self.linked.told(tell(Moved(LinkState.DOWN)))
        self.radio.answers[DUMP] = f"Bonded devices:\n\n  {HOST} Desk\n\n"
        self.assertEqual(
            await self.reconcile(), [Finding("audioLink.bond", Reason.COMMAND_FAILED)]
        )
        self.assertEqual(self.messages, [Want.DOWN])
        self.assertNotIn(SETTINGS, self.radio.reads)
        self.assertEqual(self.taps(), [])

    async def test_locked(self):
        await self.listed_calls()
        self.radio.answers[WINDOW] = "isKeyguardShowing=true"
        self.assertIn("LOCKED", [f.reason for f in await self.reconcile()])
        self.assertEqual(self.messages, [Want.DOWN])
        self.assertNotIn(SETTINGS, self.radio.reads)
        self.written()
        self.assertEqual(self.recorded.records("pairing"), [])

    async def test_different_digits_refuse_on_both_sides(self):
        await self.listed_calls()
        self.passkey = "101234"
        await self.reconcile()
        self.assertEqual(self.messages, [Want.DOWN, Pair(120), Refuse("101234")])
        self.assertEqual(self.taps()[-1], [20, 90])
        self.written()
        self.assertEqual(
            self.recorded.records("pairing")[-1]["outcome"], "passkeys differ"
        )

    async def test_checked_contacts_never_allow_confirmation(self):
        await self.listed_calls()
        checked = [TITLE, KEY, replace(CONTACTS, checked=True), CANCEL, PAIR]
        self.screens.side_effect = [PAGE, checked, checked]
        await self.reconcile()
        self.assertIn(Refuse("001234"), self.messages)
        self.assertEqual(self.taps(), [[50, 90], [20, 90]])

    async def test_korean_settings_pair_the_named_host(self):
        await self.listed_calls()
        self.screens.side_effect = [
            [KO_CONNECTED, KO_NEW],
            KO_PAGE,
            KO_DIALOG,
            KO_DIALOG,
        ]
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 40], [50, 90], [80, 90]])
        self.assertIn(Confirm("001234"), self.messages)
        self.assertTrue(self.linked.bonded())

    async def test_different_digits_cancel_the_korean_dialog(self):
        await self.listed_calls()
        self.passkey = "101234"
        self.screens.side_effect = [KO_PAGE, KO_DIALOG, KO_DIALOG]
        await self.reconcile()
        self.assertEqual(self.messages, [Want.DOWN, Pair(120), Refuse("101234")])
        self.assertEqual(self.taps(), [[50, 90], [20, 90]])

    async def test_an_unreadable_checkbox_on_the_last_read_stops_confirmation(self):
        await self.listed_calls()

        def pages():
            yield PAGE
            yield DIALOG
            contacts = node(CONTACTS.res_id, "", checkable="true", checked="unknown")
            yield [TITLE, KEY, contacts, CANCEL, PAIR]

        self.screens.side_effect = pages()
        findings = await self.reconcile()
        self.assertEqual(self.messages, [Want.DOWN, Pair(120), Refuse(self.passkey)])
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(Reason.COMMAND_FAILED, [f.reason for f in findings])

    async def test_a_changed_dialog_is_refused_at_its_current_cancel_target(self):
        await self.listed_calls()
        moved = replace(CANCEL, bounds=(0, 40, 40, 60))
        self.screens.side_effect = [PAGE, DIALOG, [TITLE, KEY, CONTACTS, moved, PAIR]]
        await self.reconcile()
        self.assertIn(Refuse("001234"), self.messages)
        self.assertEqual(self.taps(), [[50, 90], [20, 50]])

    async def test_a_name_with_digits_or_a_missing_node_never_allows_a_tap(self):
        await self.listed_calls()
        title = replace(TITLE, text="Pair with Desk 001234?")
        self.shows(PAGE, DIALOG, [title, CONTACTS, CANCEL, PAIR])
        self.assertIn("UNKNOWN_SCREEN", [f.reason for f in await self.reconcile()])
        self.assertIn(Refuse("001234"), self.messages)
        self.assertEqual(self.taps(), [[50, 90]])

    async def test_a_page_that_is_not_drawn_yet_is_read_again(self):
        await self.listed_calls()
        self.screens.side_effect = [
            [],
            [CONNECTED],
            [CONNECTED, NEW],
            [SEARCH],
            PAGE,
            [TITLE],
            DIALOG,
            [],
            DIALOG,
        ]
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 40], [50, 90], [80, 90]])
        self.assertTrue(self.linked.bonded())

    async def test_an_unknown_screen_that_stays_is_given_up_after_ten_seconds(self):
        await self.listed_calls()
        loop = asyncio.get_running_loop()
        read = []

        def pages():
            while True:
                read.append(loop.time())
                yield []

        self.screens.side_effect = pages()
        self.assertIn("UNKNOWN_SCREEN", [f.reason for f in await self.reconcile()])
        self.assertAlmostEqual(read[-1] - read[0], 10, delta=0.5)
        self.assertEqual(self.taps(), [])

    async def test_an_unknown_screen_before_a_passkey_ends_the_window(self):
        await self.listed_calls()
        self.passkey = ""
        self.shows([*PAGE, ROW])
        self.assertIn("UNKNOWN_SCREEN", [f.reason for f in await self.reconcile()])
        self.assertEqual(self.messages, [Want.DOWN, Pair(120), CancelPairing()])
        self.assertEqual(self.taps(), [])
        self.assertEqual(self.server.log[-2:], ["home", "stop"])

    async def drop_old_bond_on_first_tap(self):
        await self.listed_calls()
        self.radio.answers[DUMP] = devices(HOST)
        self.passkey = ""
        original = self.server.call

        def click(method, args, timeout):
            if method == "click" and not self.taps():
                self.radio.answers[DUMP] = devices()
            return original(method, args, timeout)

        self.enterContext(mock.patch.object(self.server, "call", click))

    async def test_only_a_dropped_old_bond_allows_one_more_tap(self):
        await self.drop_old_bond_on_first_tap()
        loop = asyncio.get_running_loop()

        def pages():
            yield PAGE
            if self.radio.reads.count(SETTINGS) == 1:
                yield [replace(PAIR, text="OK")]
            yield [CONNECTED, NEW]
            yield [SEARCH, AVAILABLE, replace(ROW, enabled=False)]
            yield PAGE
            loop.call_soon_threadsafe(self.linked.told, tell(Asked("001234")))
            yield DIALOG
            yield DIALOG

        self.screens.side_effect = pages()
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 90], [50, 40], [50, 90], [80, 90]])
        self.assertEqual(self.radio.reads.count(SETTINGS), 2)
        self.assertEqual(self.messages.count(Pair(120)), 1)

    async def test_a_question_during_the_new_scan_prevents_a_second_host_tap(self):
        await self.drop_old_bond_on_first_tap()
        loop = asyncio.get_running_loop()

        def pages():
            yield PAGE
            yield [SEARCH, AVAILABLE]
            done = threading.Event()
            loop.call_soon_threadsafe(self.linked.told, tell(Asked("001234")))
            loop.call_soon_threadsafe(done.set)
            self.assertTrue(done.wait(WAIT))
            yield PAGE
            yield DIALOG
            yield DIALOG

        self.screens.side_effect = pages()
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 90], [80, 90]])

    async def test_a_restored_bond_during_the_new_scan_stops_selection(self):
        await self.drop_old_bond_on_first_tap()

        def pages():
            yield PAGE
            yield [SEARCH, AVAILABLE]
            self.radio.answers[DUMP] = devices(HOST)
            yield PAGE
            yield []

        self.screens.side_effect = pages()
        await self.reconcile()
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(CancelPairing(), self.messages)

    def during_second_read(self, change: Callable[[], object]):
        loop = asyncio.get_running_loop()

        def pages():
            yield PAGE
            yield DIALOG
            done = threading.Event()
            loop.call_soon_threadsafe(change)
            loop.call_soon_threadsafe(done.set)
            self.assertTrue(done.wait(WAIT))
            yield DIALOG

        self.screens.side_effect = pages()

    async def test_the_question_changes_during_the_second_read(self):
        await self.listed_calls()
        self.during_second_read(lambda: self.linked.told(tell(Asked("123456"))))
        await self.reconcile()
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(Refuse("123456"), self.messages)
        self.assertNotIn(Confirm("001234"), self.messages)

    async def test_a_call_interrupts_pairing_and_the_server_stops(self):
        await self.listed_calls()
        self.server.hold("click")
        run = asyncio.create_task(self.reconcile())
        try:
            async with asyncio.timeout(WAIT):
                while "click" not in self.server.log:
                    await asyncio.sleep(0.001)
                with self.assertRaises(LeaseError):
                    await self.owner.open_lease(
                        Lease("phone", AdapterUser("agent"), 5), 0
                    )
                await self.listed_calls("c7")
        finally:
            self.server.release()
        await run
        self.assertEqual(self.taps(), [[50, 40]])
        self.assertIn(Refuse("001234"), self.messages)
        self.assertEqual(self.server.log[-1], "stop")

    async def test_a_replacement_helper_gets_no_answer(self):
        await self.listed_calls()
        replacement = mock.Mock()

        def replace_helper():
            self.linked.unplug()
            self.linked.plug(replacement)
            self.linked.told(tell(Ends(HOST, None)))
            self.linked.told(tell(Moved(LinkState.PAIRING)))
            self.linked.told(tell(Asked(self.passkey)))

        self.during_second_read(replace_helper)
        await self.reconcile()
        replacement.send.assert_called_once_with(tell(Want.DOWN))
        self.assertEqual(self.taps(), [[50, 90]])

    async def test_an_unanswered_question_expires_and_releases_the_screen(self):
        await self.listed_calls()
        self.passkey = ""
        self.screens.side_effect = [PAGE, DIALOG]
        with mock.patch("puppetroid.pairing.WINDOW", 1):
            await self.reconcile()
        self.assertIn(CancelPairing(), self.messages)
        self.assertEqual(self.server.log[-2:], ["home", "stop"])
        self.written()
        self.assertEqual(self.recorded.records("pairing")[-1]["outcome"], "timeout")

    async def test_three_failed_runs_hold_pairing_until_a_forced_run(self):
        await self.listed_calls()
        self.passkey = ""
        self.shows([])
        for _ in range(4):
            self.linked.told(tell(Moved(LinkState.UNBONDED)))
            self.owner.request("phone", "interval")
            await self.owner.settle()
        self.assertEqual(self.messages.count(Pair(120)), 3)
        self.assertIn(
            Reason.REVERTED, [f.reason for f in self.owner.ran["phone"].findings]
        )
        await self.reconcile()
        self.assertEqual(self.messages.count(Pair(120)), 4)

    async def test_the_owner_closes_the_window_if_the_last_tap_fails(self):
        await self.listed_calls()
        original = self.server.call

        def click(method, args, timeout):
            if method == "click" and args[:2] == [80, 90]:
                return False
            return original(method, args, timeout)

        self.enterContext(mock.patch.object(self.server, "call", click))
        self.host_bonds = False
        findings = await self.reconcile()
        self.assertIn(Reason.COMMAND_FAILED, [f.reason for f in findings])
        self.assertEqual(self.messages[-2:], [Confirm("001234"), CancelPairing()])
        self.assertEqual(self.server.log[-2:], ["home", "stop"])

    async def test_a_different_code_does_not_allow_a_stale_cancel_tap(self):
        await self.listed_calls()
        self.passkey = "101234"
        self.shows(PAGE, DIALOG, [])
        self.assertIn("UNKNOWN_SCREEN", [f.reason for f in await self.reconcile()])
        self.assertIn(Refuse("101234"), self.messages)
        self.assertEqual(self.taps(), [[50, 90]])

    async def test_the_phone_locks_before_the_last_read(self):
        await self.listed_calls()

        def pages():
            yield PAGE
            self.radio.answers[WINDOW] = "isKeyguardShowing=true"
            yield DIALOG
            yield DIALOG

        self.screens.side_effect = pages()
        self.assertIn("LOCKED", [f.reason for f in await self.reconcile()])
        self.assertIn(Refuse(self.passkey), self.messages)
        self.assertEqual(self.taps(), [[50, 90]])

    async def test_a_refusal_counts_as_a_failed_attempt(self):
        await self.listed_calls()
        self.passkey = "999999"
        self.screens.side_effect = [PAGE, DIALOG, DIALOG] * 3
        for _ in range(4):
            self.linked.told(tell(Moved(LinkState.UNBONDED)))
            self.owner.request("phone", "interval")
            await self.owner.settle()
        self.assertEqual(self.messages.count(Refuse("999999")), 3)
        self.assertIn(
            Reason.REVERTED, [f.reason for f in self.owner.ran["phone"].findings]
        )

    async def test_old_page_and_disabled_row_during_navigation_are_not_tapped(self):
        await self.listed_calls()
        connected = [CONNECTED, NEW]
        waiting = [SEARCH, AVAILABLE, replace(ROW, enabled=False)]
        self.screens.side_effect = [connected, connected, PAGE, waiting, DIALOG, DIALOG]
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 40], [50, 90], [80, 90]])

    async def test_a_lock_during_server_start_blocks_discovery(self):
        await self.listed_calls()

        def start():
            self.radio.answers[WINDOW] = "isKeyguardShowing=true"

        with mock.patch.object(self.server, "start", start):
            findings = await self.reconcile()
        self.assertIn(Reason.LOCKED, [f.reason for f in findings])
        self.assertNotIn(Pair(120), self.messages)
        self.assertNotIn(SETTINGS, self.radio.reads)

    async def test_a_bond_restored_during_server_start_is_not_removed(self):
        await self.listed_calls()
        self.linked.told(tell(ENDS))
        self.linked.told(tell(Moved(LinkState.DOWN)))

        def start():
            self.radio.answers[DUMP] = devices(HOST)

        with mock.patch.object(self.server, "start", start):
            await self.reconcile()
        self.assertNotIn(Pair(120), self.messages)
        self.assertNotIn(SETTINGS, self.radio.reads)

    async def test_a_failed_launch_does_not_reuse_the_previous_page(self):
        await self.listed_calls()
        self.radio.answers[SETTINGS] = "Error: 001234"
        findings = await self.reconcile()
        self.assertIn(Reason.COMMAND_FAILED, [f.reason for f in findings])
        self.assertNotIn("001234", str(findings))
        self.assertEqual(self.taps(), [])
        self.assertIn(Refuse(self.passkey), self.messages)

    async def test_a_reload_invalidates_the_old_dialog(self):
        await self.listed_calls()
        self.during_second_read(self.owner.load)
        await self.reconcile()
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(Refuse("001234"), self.messages)
        self.assertEqual(self.server.log[-1], "stop")

    async def test_android_finishes_moving_the_buttons_before_the_first_read(self):
        await self.listed_calls()

        def pages():
            yield PAGE
            moving = replace(PAIR, bounds=(60, 60, 100, 80))
            if self.server.log[-1] == "waitForIdle":
                yield DIALOG
            else:
                yield [TITLE, KEY, CONTACTS, CANCEL, moving]
            yield DIALOG

        self.screens.side_effect = pages()
        self.assertEqual(await self.reconcile(), [])
        self.assertEqual(self.taps(), [[50, 90], [80, 90]])

    async def test_a_call_that_ends_before_the_read_returns_still_interrupts(self):
        await self.listed_calls()
        loop = asyncio.get_running_loop()

        async def ring():
            await self.listed_calls("c7")
            await self.listed_calls()

        def pages():
            yield PAGE
            yield DIALOG
            asyncio.run_coroutine_threadsafe(ring(), loop).result(WAIT)
            yield DIALOG

        self.screens.side_effect = pages()
        await self.reconcile()
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(Refuse(self.passkey), self.messages)
        self.assertEqual(self.server.log[-1], "stop")

    async def test_an_unknown_screen_does_not_hide_other_bonds(self):
        await self.listed_calls()

        def pages():
            self.radio.answers[DUMP] = devices(OTHER)
            yield from repeat([])

        self.screens.side_effect = pages()
        findings = await self.reconcile()
        self.assertCountEqual(
            [f.reason for f in findings], [Reason.UNKNOWN_SCREEN, Reason.OTHER_BOND]
        )
        self.assertFalse(self.linked.bonded())

    async def test_a_lock_during_the_last_read_blocks_the_tap(self):
        await self.listed_calls()

        def pages():
            yield PAGE
            yield DIALOG
            self.radio.answers[WINDOW] = "isKeyguardShowing=true"
            yield DIALOG

        self.screens.side_effect = pages()
        self.assertIn(Reason.LOCKED, [f.reason for f in await self.reconcile()])
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(Refuse(self.passkey), self.messages)

    async def test_a_lock_while_waiting_for_the_old_bond_stops_the_window(self):
        await self.listed_calls()
        self.radio.answers[DUMP] = devices(HOST)
        self.passkey = ""
        self.screens.side_effect = [PAGE, PAGE]
        original = self.server.call

        def click(method, args, timeout):
            if method == "click":
                self.radio.answers[WINDOW] = "isKeyguardShowing=true"
            return original(method, args, timeout)

        with (
            mock.patch.object(self.server, "call", click),
            mock.patch("puppetroid.pairing.WINDOW", 1),
        ):
            findings = await self.reconcile()
        self.assertIn(Reason.LOCKED, [f.reason for f in findings])
        self.assertEqual(self.taps(), [[50, 90]])
        self.assertIn(CancelPairing(), self.messages)
