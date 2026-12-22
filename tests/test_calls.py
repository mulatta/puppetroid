import tempfile
import unittest
from pathlib import Path

from axml import write_apk
from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import COMPANION, Apk, AppSpec, Desired, Reason, paths
from puppetroid.reconcile import plan, reconcile

ROLE = "android.app.role.DIALER"
ITEM = f"roles.{ROLE}"
VENDOR = "com.android.dialer"
SMS = tuple(
    f"android.permission.{name}" for name in ("READ_SMS", "RECEIVE_SMS", "SEND_SMS")
)


def companion() -> FakeApp:
    return FakeApp(7, runtime=dict.fromkeys(SMS, False))


class ParseConfig(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _device(self, device: dict, companion: str | None = None) -> Desired:
        config = {"version": 1, "companion": companion, "devices": {"p": device}}
        return parse_config(config).devices["p"]

    def test_calls_installs_the_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 7)
        desired = self._device({"calls": True}, str(apk))
        self.assertTrue(desired.calls)
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed", Apk(apk, 7)))

    def test_off_by_default_and_needs_no_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 7)
        for device in ({}, {"calls": False}):
            desired = self._device(device, str(apk))
            self.assertEqual((desired.calls, desired.apps), (False, {}))

    def test_rejects_a_value_that_is_not_a_boolean(self):
        with self.assertRaises(ConfigError):
            self._device({"calls": "yes"})

    def test_an_adapter_requires_calls(self):
        config = {
            "version": 1,
            "devices": {"phone": {"calls": True}},
            "adapters": {
                "agent": {
                    "device": "phone",
                    "user": "agent",
                    "requires": {"calls": True},
                }
            },
        }
        self.assertTrue(parse_config(config).adapters["agent"].requires.calls)

    def test_the_audio_link_names_the_user_of_its_helper(self):
        config = {
            "version": 1,
            "devices": {"p": {"calls": True, "audioLink": "audio"}, "q": {}},
        }
        self.assertEqual(parse_config(config).audio_links, {"p": "audio"})

    def test_the_audio_link_needs_calls_and_is_a_user_name(self):
        for device in (
            {"audioLink": "audio"},
            {"calls": False, "audioLink": "audio"},
            {"calls": True, "audioLink": True},
        ):
            with self.subTest(device=device), self.assertRaises(ConfigError):
                self._device(device)

    def test_an_adapter_does_not_require_the_audio_link(self):
        adapter = {
            "device": "p",
            "user": "agent",
            "requires": {"calls": True, "audioLink": "agent"},
        }
        config = {
            "version": 1,
            "devices": {"p": {"calls": True}},
            "adapters": {"agent": adapter},
        }
        with self.assertRaises(ConfigError):
            parse_config(config)


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.apk = write_apk(self.dir / "companion.apk", COMPANION, 7)

    def desired(self, device: dict, apk: Path | None = None) -> Desired:
        config = {
            "version": 1,
            "companion": None if apk is None else str(apk),
            "devices": {"p": device},
        }
        return parse_config(config).devices["p"]

    def test_calls_gives_the_companion_the_dialer_role(self):
        phone = FakePhone(apps={COMPANION: companion()})
        desired = self.desired({"calls": True})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.dialer, COMPANION)
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_calls_gives_the_role_to_a_companion_it_installs(self):
        phone = FakePhone(apks={self.apk: (COMPANION, companion())})
        self.assertEqual(reconcile(phone, self.desired({"calls": True}, self.apk)), [])
        self.assertEqual(phone.dialer, COMPANION)

    def test_without_calls_the_role_is_taken_away(self):
        phone = FakePhone(apps={COMPANION: companion()}, dialer=COMPANION)
        for desired in (Desired(), self.desired({"calls": False, "sms": True})):
            with self.subTest(desired=desired):
                phone.dialer = COMPANION
                self.assertEqual(reconcile(phone, desired), [])
                self.assertEqual(phone.dialer, VENDOR)

    def test_without_calls_another_dialer_is_left_alone(self):
        phone = FakePhone(apps={COMPANION: companion()})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertEqual((phone.dialer, phone.writes), (VENDOR, []))

    def test_the_plan_names_the_role_and_its_holders(self):
        phone = FakePhone(apps={COMPANION: companion()})
        self.assertEqual(
            plan(phone, self.desired({"calls": True}))["actions"],
            [
                {
                    "action": "add_role_holder",
                    "path": ITEM,
                    "current": VENDOR,
                    "desired": COMPANION,
                }
            ],
        )
        phone.dialer = COMPANION
        self.assertEqual(
            plan(phone, Desired())["actions"],
            [
                {
                    "action": "remove_role_holder",
                    "path": ITEM,
                    "current": COMPANION,
                    "desired": "released",
                }
            ],
        )

    def test_the_sms_permissions_that_the_role_grants_are_left_with_calls(self):
        phone = FakePhone(apps={COMPANION: companion()})
        desired = self.desired({"calls": True})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.apps[COMPANION].runtime, dict.fromkeys(SMS, True))
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_taking_the_role_away_keeps_the_sms_permissions_that_sms_declares(self):
        phone = FakePhone(apps={COMPANION: companion()})
        both = self.desired({"calls": True, "sms": True})
        self.assertEqual(reconcile(phone, both), [])
        self.assertEqual(reconcile(phone, self.desired({"sms": True})), [])
        self.assertEqual(phone.apps[COMPANION].runtime, dict.fromkeys(SMS, True))
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertEqual(phone.apps[COMPANION].runtime, dict.fromkeys(SMS, False))

    def test_a_companion_that_does_not_qualify_is_reported(self):
        phone = FakePhone(apps={COMPANION: FakeApp(6)}, unqualified={COMPANION})
        findings = reconcile(phone, self.desired({"calls": True}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [(ITEM, Reason.COMMAND_FAILED, VENDOR, COMPANION)],
        )
        self.assertEqual(phone.dialer, VENDOR)

    def test_a_missing_companion_without_an_apk_is_reported(self):
        phone = FakePhone()
        findings = reconcile(phone, self.desired({"calls": True}))
        self.assertEqual(
            {(f.path, f.reason) for f in findings},
            {
                (f"apps.{COMPANION}", Reason.NOT_INSTALLABLE),
                (ITEM, Reason.NO_PACKAGE),
            },
        )
        self.assertEqual(phone.writes, [])

    def test_a_role_that_does_not_hold_is_reported(self):
        phone = FakePhone(apps={COMPANION: companion()}, stuck={ROLE})
        findings = reconcile(phone, self.desired({"calls": True}))
        self.assertEqual(
            [(f.path, f.reason) for f in findings], [(ITEM, Reason.DIFFERS)]
        )

    def test_the_role_is_an_item_of_a_declaration_with_calls(self):
        self.assertIn(ITEM, paths(self.desired({"calls": True})))
        self.assertNotIn(ITEM, paths(self.desired({})))


if __name__ == "__main__":
    unittest.main()
