import tempfile
import unittest
from pathlib import Path

from axml import write_apk
from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import COMPANION, LISTENER, Apk, AppSpec, Desired, Package
from puppetroid.parse import parse_listeners
from puppetroid.reconcile import reconcile

APP = Package("com.example.messenger")
OTHER_LISTENER = "com.example.watch/com.example.watch.Listener"


class ParseListeners(unittest.TestCase):
    def test_null_is_none(self):
        self.assertEqual(parse_listeners("null\n"), frozenset())

    def test_splits_components(self):
        self.assertEqual(
            parse_listeners(f"{OTHER_LISTENER}:{LISTENER}\n"),
            {OTHER_LISTENER, LISTENER},
        )


class ParseConfig(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _device(self, device: dict, companion: str | None = None) -> Desired:
        config = {"version": 1, "companion": companion, "devices": {"p": device}}
        return parse_config(config).devices["p"]

    def test_notifications_install_the_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 3)
        desired = self._device({"notifications": [APP]}, str(apk))
        self.assertEqual(desired.notifications, {APP})
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed", Apk(apk, 3)))

    def test_without_an_apk_the_companion_must_be_present(self):
        desired = self._device({"notifications": [APP]})
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed"))

    def test_no_notifications_need_no_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 3)
        desired = self._device({"notifications": []}, str(apk))
        self.assertEqual((desired.notifications, desired.apps), (frozenset(), {}))

    def test_rejects_another_package_as_the_companion(self):
        apk = write_apk(self.dir / "companion.apk", "com.example.other", 3)
        with self.assertRaises(ConfigError):
            self._device({"notifications": [APP]}, str(apk))

    def test_rejects_a_package_that_is_not_a_string(self):
        with self.assertRaises(ConfigError):
            self._device({"notifications": [1]})


class ParseAdapters(unittest.TestCase):
    def config(self, adapters: dict) -> dict:
        return {
            "version": 1,
            "devices": {"phone": {"notifications": [APP]}},
            "adapters": adapters,
        }

    def test_an_adapter_names_its_device_its_user_and_requires(self):
        adapters = parse_config(
            self.config(
                {
                    "messenger": {
                        "device": "phone",
                        "user": "messenger",
                        "requires": {"notifications": [APP]},
                    }
                }
            )
        ).adapters
        self.assertEqual(adapters["messenger"].device, "phone")
        self.assertEqual(adapters["messenger"].user, "messenger")
        self.assertEqual(adapters["messenger"].requires.notifications, {APP})

    def test_rejects_an_adapter_of_an_undeclared_device(self):
        with self.assertRaises(ConfigError):
            parse_config(
                self.config({"messenger": {"device": "other", "user": "messenger"}})
            )

    def test_rejects_an_adapter_without_a_user(self):
        for adapter in ({"device": "phone"}, {"device": "phone", "user": 1000}):
            with self.subTest(adapter=adapter), self.assertRaises(ConfigError):
                parse_config(self.config({"messenger": adapter}))

    def test_no_adapters_is_none(self):
        config = {"version": 1, "devices": {}}
        self.assertEqual(parse_config(config).adapters, {})


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.apk = write_apk(self.dir / "companion.apk", COMPANION, 3)

    def desired(self, apk: Path | None = None) -> Desired:
        config = {
            "version": 1,
            "companion": None if apk is None else str(apk),
            "devices": {"p": {"notifications": [APP]}},
        }
        return parse_config(config).devices["p"]

    def test_installs_the_companion_and_allows_its_listener(self):
        phone = FakePhone(
            apks={self.apk: (COMPANION, FakeApp(3))}, listeners={OTHER_LISTENER}
        )
        self.assertEqual(reconcile(phone, self.desired(self.apk)), [])
        self.assertIn(COMPANION, phone.apps)
        self.assertEqual(phone.listeners, {OTHER_LISTENER, LISTENER})
        phone.writes.clear()
        self.assertEqual(reconcile(phone, self.desired(self.apk)), [])
        self.assertEqual(phone.writes, [])

    def test_a_listener_that_someone_removed_is_allowed_again(self):
        phone = FakePhone(apps={COMPANION: FakeApp(3)})
        self.assertEqual(reconcile(phone, self.desired(self.apk)), [])
        self.assertEqual(phone.listeners, {LISTENER})

    def test_a_missing_companion_without_an_apk_is_reported(self):
        phone = FakePhone()
        findings = reconcile(phone, self.desired())
        self.assertEqual(
            {(f.path, f.reason) for f in findings},
            {
                (f"apps.{COMPANION}", "NOT_INSTALLABLE"),
                ("notifications", "NO_PACKAGE"),
            },
        )
        self.assertEqual(phone.writes, [])

    def test_no_notifications_read_no_listener(self):
        phone = FakePhone(listeners={OTHER_LISTENER})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertNotIn(
            (
                "settings",
                "--user",
                "0",
                "get",
                "secure",
                "enabled_notification_listeners",
            ),
            phone.reads,
        )


if __name__ == "__main__":
    unittest.main()
