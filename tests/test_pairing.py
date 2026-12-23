import unittest
from dataclasses import replace
from unittest import mock

from fakescreen import element, hierarchy

from puppetroid import pairing
from puppetroid.adapter.nodes import Node
from puppetroid.phone import Point, parse_screen
from puppetroid.reconcile import CommandFailed


def node(resource: str, text: str, **attributes: str) -> Node:
    widget = element(
        "TextView",
        resource_id=resource,
        text=text,
        package="com.android.settings",
        **attributes,
    )
    return parse_screen(hierarchy(widget))[0]


CONNECTED = node("com.android.settings:id/collapsing_toolbar", "Connected devices")
NEW = node("android:id/title", "Pair new device", bounds="[10,20][90,60]")
SEARCH = replace(CONNECTED, text="", desc="Pair new device")
AVAILABLE = node("android:id/title", "Available devices")
HOST = node("android:id/title", "Desk", bounds="[10,80][90,100]")

TITLE = node("com.android.settings:id/alertTitle", "Pair with Desk?")
KEY = node("com.android.settings:id/pairing_subhead", "001234")
CONTACTS = node(
    "com.android.settings:id/phonebook_sharing_message_confirm_pin",
    "Allow access to your contacts and call history",
    checkable="true",
)
CANCEL = node("android:id/button2", "CANCEL", clickable="true", bounds="[0,80][40,100]")
PAIR = node("android:id/button1", "PAIR", clickable="true", bounds="[60,80][100,100]")
DIALOG = [TITLE, KEY, CONTACTS, CANCEL, PAIR]

KO_CONNECTED = replace(CONNECTED, text="", desc="연결된 기기")
KO_NEW = replace(NEW, text="새 기기와 페어링")
KO_SEARCH = replace(SEARCH, desc="새 기기와 페어링")
KO_AVAILABLE = replace(AVAILABLE, text="사용할 수 있는 기기")
KO_TITLE = replace(TITLE, text="Desk과(와) 페어링하시겠습니까?")
KO_CONTACTS = replace(CONTACTS, text="연락처 및 통화 기록 액세스 허용")
KO_CANCEL = replace(CANCEL, text="취소")
KO_PAIR = replace(PAIR, text="페어링")
KO_DIALOG = [KO_TITLE, KEY, KO_CONTACTS, KO_CANCEL, KO_PAIR]


class LockTests(unittest.TestCase):
    def test_only_consistent_unlocked_displays_allow_pairing(self):
        with mock.patch.object(pairing, "reached") as reached:
            device = reached.return_value.__enter__.return_value
            device.shell.return_value = (
                "  isKeyguardShowing=false\n  isKeyguardShowing=false"
            )
            pairing.require_unlocked("phone")
            for dump in (
                "",
                "previous_isKeyguardShowing=false",
                "isKeyguardShowing=falseish",
                "isKeyguardShowing=false\nisKeyguardShowing=unknown",
                "isKeyguardShowing=false\nisKeyguardShowing=true",
                "isKeyguardShowing=false\nDisplay 1: isKeyguardShowing=true",
            ):
                with self.subTest(dump=dump), self.assertRaises(CommandFailed):
                    device.shell.return_value = dump
                    pairing.require_unlocked("phone")


class SettingsTests(unittest.TestCase):
    def test_only_matching_page_and_row_labels_allow_selection(self):
        for screen in (
            [KO_CONNECTED, NEW],
            [CONNECTED, KO_NEW],
            [KO_SEARCH, AVAILABLE, HOST],
            [SEARCH, KO_AVAILABLE, HOST],
            [KO_SEARCH, KO_AVAILABLE, HOST, HOST],
            [KO_SEARCH, KO_AVAILABLE, replace(HOST, package="other")],
        ):
            with self.subTest(screen=screen):
                self.assertIsNone(pairing.view(screen, "Desk"))

    def test_the_connected_devices_page_has_one_link_to_pair_a_new_device(self):
        self.assertEqual(
            pairing.view([CONNECTED, NEW], "Desk"), pairing.NewDevice(Point(50, 40))
        )
        for screen in ([NEW], [CONNECTED, NEW, NEW], [CONNECTED, HOST]):
            self.assertIsNone(pairing.view(screen, "Desk"))

    def test_wait_for_the_whole_name_under_available_devices(self):
        nearby = replace(HOST, text="Desk 001234")
        screen = [SEARCH, AVAILABLE, nearby]
        self.assertEqual(pairing.view(screen, "Desk"), pairing.Devices(None))
        self.assertEqual(
            pairing.view([*screen, HOST], "Desk"), pairing.Devices(Point(50, 90))
        )

    def test_a_disabled_row_is_still_waiting(self):
        page = [SEARCH, AVAILABLE, replace(HOST, enabled=False)]
        self.assertEqual(pairing.view(page, "Desk"), pairing.Devices(None))

    def test_no_tap_on_an_ambiguous_or_unusable_row(self):
        for screen in (
            [SEARCH, AVAILABLE, HOST, HOST],
            [SEARCH, AVAILABLE, replace(HOST, bounds=(0, 0, 0, 0))],
            [SEARCH, AVAILABLE, replace(HOST, package="other")],
            [SEARCH, HOST, AVAILABLE],
            [SEARCH, HOST],
            [SEARCH, CONNECTED, AVAILABLE, HOST],
        ):
            with self.subTest(screen=screen):
                self.assertIsNone(pairing.view(screen, "Desk"))


class DialogTests(unittest.TestCase):
    def test_only_the_exact_korean_pairing_question_matches(self):
        for text in (
            "기기를 지우시겠습니까?",
            "Desk와 연결할까요?",
            "Desk 2과(와) 페어링하시겠습니까?",
        ):
            with self.subTest(text=text):
                screen = [replace(KO_TITLE, text=text), *KO_DIALOG[1:]]
                self.assertIsNone(pairing.view(screen, "Desk"))

    def test_checked_contacts_only_allow_cancellation_in_korean(self):
        checked = replace(KO_CONTACTS, checked=True)
        screen = [KO_TITLE, KEY, checked, KO_CANCEL, KO_PAIR]
        self.assertEqual(
            pairing.view(screen, "Desk"), pairing.CancelOnly(Point(20, 90))
        )

    def test_fresh_reads_compare_the_passkey_and_both_targets(self):
        dialog = pairing.view(DIALOG, "Desk")
        self.assertEqual(dialog, pairing.Dialog("001234", Point(80, 90), Point(20, 90)))
        self.assertNotIn("001234", repr(dialog))
        self.assertEqual(dialog, pairing.view([replace(n) for n in DIALOG], "Desk"))
        for changed in (
            replace(KEY, text="101234"),
            replace(PAIR, bounds=(60, 60, 100, 80)),
            replace(CANCEL, bounds=(0, 60, 40, 80)),
        ):
            screen = [changed if n.res_id == changed.res_id else n for n in DIALOG]
            other = pairing.view(screen, "Desk")
            self.assertIsInstance(other, pairing.Dialog)
            self.assertNotEqual(dialog, other)

    def test_a_name_is_never_the_source_of_the_passkey(self):
        title = replace(TITLE, text="Pair with Desk 001234?")
        screen = [title, CONTACTS, CANCEL, PAIR]
        self.assertIsNone(pairing.view(screen, "Desk"))
        self.assertIsNone(pairing.view(screen, "Desk 001234"))
        self.assertIsNone(pairing.view([*screen, KEY], "Desk"))

    def test_the_dedicated_node_must_hold_exactly_six_ascii_digits(self):
        for text in ("", "01234", "0123456", "001234 ", "PIN 001234", "００１２３４"):
            with self.subTest(text=text):
                screen = [TITLE, replace(KEY, text=text), CONTACTS, CANCEL, PAIR]
                self.assertIsNone(pairing.view(screen, "Desk"))

    def test_an_unknown_or_ambiguous_dialog_allows_no_tap(self):
        for part in DIALOG:
            with self.subTest(part=part.res_id):
                self.assertIsNone(pairing.view([*DIALOG, part], "Desk"))
                rest = [n for n in DIALOG if n != part]
                self.assertIsNone(pairing.view(rest, "Desk"))
                for wrong in (replace(part, package="other"), replace(part, res_id="")):
                    self.assertIsNone(pairing.view([*rest, wrong], "Desk"))

    def test_neither_a_mixed_screen_nor_overlapping_targets_allow_a_tap(self):
        mixed = [CONNECTED, NEW, *DIALOG]
        self.assertIsNone(pairing.view(mixed, "Desk"))
        for bounds in (CANCEL.bounds, (10, 80, 50, 100)):
            screen = [TITLE, KEY, CONTACTS, CANCEL, replace(PAIR, bounds=bounds)]
            self.assertIsNone(pairing.view(screen, "Desk"))

    def test_an_unusable_button_is_no_target(self):
        for button in (CANCEL, PAIR):
            for wrong in (
                replace(button, enabled=False),
                replace(button, clickable=False),
                replace(button, bounds=(-1, 0, 10, 10)),
            ):
                screen = [wrong if n == button else n for n in DIALOG]
                self.assertIsNone(pairing.view(screen, "Desk"))

    def test_contact_sharing_allows_only_cancellation(self):
        screen = [TITLE, KEY, replace(CONTACTS, checked=True), CANCEL, PAIR]
        self.assertEqual(
            pairing.view(screen, "Desk"), pairing.CancelOnly(Point(20, 90))
        )
        screen = [TITLE, KEY, replace(CONTACTS, checkable=False), CANCEL, PAIR]
        self.assertIsNone(pairing.view(screen, "Desk"))
