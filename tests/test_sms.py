import tempfile
import unittest
from pathlib import Path

from axml import write_apk
from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import COMPANION, Apk, AppSpec, Desired, Reason, paths
from puppetroid.reconcile import reconcile

READ = "android.permission.READ_SMS"
RECEIVE = "android.permission.RECEIVE_SMS"
SEND = "android.permission.SEND_SMS"
SMS = (READ, RECEIVE, SEND)


def companion(granted: bool) -> FakeApp:
    return FakeApp(5, runtime=dict.fromkeys(SMS, granted))


class ParseConfig(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _device(self, device: dict, companion: str | None = None) -> Desired:
        config = {"version": 1, "companion": companion, "devices": {"p": device}}
        return parse_config(config).devices["p"]

    def test_sms_installs_the_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 5)
        desired = self._device({"sms": True}, str(apk))
        self.assertTrue(desired.sms)
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed", Apk(apk, 5)))

    def test_off_by_default_and_needs_no_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 5)
        for device in ({}, {"sms": False}):
            desired = self._device(device, str(apk))
            self.assertEqual((desired.sms, desired.apps), (False, {}))

    def test_rejects_a_value_that_is_not_a_boolean(self):
        with self.assertRaises(ConfigError):
            self._device({"sms": "yes"})

    def test_an_adapter_requires_sms(self):
        config = {
            "version": 1,
            "devices": {"phone": {"sms": True}},
            "adapters": {
                "texts": {"device": "phone", "user": "texts", "requires": {"sms": True}}
            },
        }
        self.assertTrue(parse_config(config).adapters["texts"].requires.sms)


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.apk = write_apk(self.dir / "companion.apk", COMPANION, 5)

    def desired(self, device: dict, apk: Path | None = None) -> Desired:
        config = {
            "version": 1,
            "companion": None if apk is None else str(apk),
            "devices": {"p": device},
        }
        return parse_config(config).devices["p"]

    def granted(self, phone: FakePhone) -> dict[str, bool]:
        return {p: phone.apps[COMPANION].runtime[p] for p in SMS}

    def test_sms_grants_the_companion_its_permissions(self):
        phone = FakePhone(apps={COMPANION: companion(False)})
        desired = self.desired({"sms": True})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(self.granted(phone), dict.fromkeys(SMS, True))
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_sms_grants_the_permissions_of_a_companion_it_installs(self):
        phone = FakePhone(apks={self.apk: (COMPANION, companion(False))})
        self.assertEqual(reconcile(phone, self.desired({"sms": True}, self.apk)), [])
        self.assertEqual(self.granted(phone), dict.fromkeys(SMS, True))

    def test_without_sms_the_permissions_are_revoked(self):
        phone = FakePhone(apps={COMPANION: companion(True)})
        desired = self.desired({"notifications": ["com.example.messenger"]})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(self.granted(phone), dict.fromkeys(SMS, False))

    def test_without_sms_they_are_revoked_when_nothing_else_is_declared(self):
        phone = FakePhone(apps={COMPANION: companion(True)})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertEqual(self.granted(phone), dict.fromkeys(SMS, False))

    def test_without_sms_a_companion_that_never_asked_needs_nothing(self):
        phone = FakePhone(apps={COMPANION: FakeApp(4)})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertEqual(phone.writes, [])

    def test_a_companion_that_does_not_request_them_is_reported(self):
        phone = FakePhone(apps={COMPANION: FakeApp(4)})
        findings = reconcile(phone, self.desired({"sms": True}))
        self.assertEqual(
            {(f.path, f.reason) for f in findings},
            {(f"permissions.{COMPANION}.{p}", Reason.NOT_RUNTIME) for p in SMS},
        )

    def test_a_missing_companion_without_an_apk_is_reported(self):
        phone = FakePhone()
        findings = reconcile(phone, self.desired({"sms": True}))
        self.assertEqual(
            {(f.path, f.reason) for f in findings},
            {(f"apps.{COMPANION}", Reason.NOT_INSTALLABLE)}
            | {(f"permissions.{COMPANION}.{p}", Reason.NO_PACKAGE) for p in SMS},
        )
        self.assertEqual(phone.writes, [])

    def test_a_grant_that_does_not_hold_is_reported(self):
        phone = FakePhone(apps={COMPANION: companion(False)}, stuck={SEND})
        findings = reconcile(phone, self.desired({"sms": True}))
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [(f"permissions.{COMPANION}.{SEND}", Reason.DIFFERS)],
        )

    def test_the_permissions_are_items_of_a_declaration_with_sms(self):
        items = {f"permissions.{COMPANION}.{p}" for p in SMS}
        self.assertLessEqual(items, paths(self.desired({"sms": True})))
        self.assertFalse(items & paths(self.desired({})))


if __name__ == "__main__":
    unittest.main()
