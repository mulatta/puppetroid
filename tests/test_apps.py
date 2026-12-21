import tempfile
import unittest
from pathlib import Path

from axml import write_apk
from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    COMPANION,
    Apk,
    AppPattern,
    AppSpec,
    AppState,
    Desired,
    Disable,
    Enable,
    Install,
    Observed,
    Package,
    Reason,
    Uninstall,
    diff,
)
from puppetroid.parse import parse_package_names, parse_package_versions
from puppetroid.reconcile import reconcile

APP = Package("org.example.app")
OTHER = Package("org.example.other")
APK = Apk(Path("/apk/app.apk"), 5)


def _observed(**apps: AppState) -> Observed:
    return Observed(apps={Package(k.replace("_", ".")): v for k, v in apps.items()})


class ParsePackageList(unittest.TestCase):
    def test_reads_versions(self):
        self.assertEqual(
            parse_package_versions(
                "package:org.example.app versionCode:12\npackage:a.b versionCode:3\n"
            ),
            {"org.example.app": 12, "a.b": 3},
        )

    def test_reads_names(self):
        self.assertEqual(
            parse_package_names("package:org.example.app\npackage:a.b\n"),
            {"org.example.app", "a.b"},
        )


class ParseConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_apk_version_at_load(self):
        apk = write_apk(self.dir / "app.apk", "org.example.app", 7)
        desired = self._device(
            {
                "unlistedApps": "remove",
                "apps": {
                    "org.example.app": {"state": "installed", "apk": str(apk)},
                    "org.example.other": {"state": "disabled", "apk": None},
                },
            }
        )
        self.assertEqual(desired.unlisted, "remove")
        self.assertEqual(
            desired.apps,
            {
                APP: AppSpec("installed", Apk(apk, 7)),
                OTHER: AppSpec("disabled"),
            },
        )

    def test_rejects_apk_of_another_package(self):
        apk = write_apk(self.dir / "app.apk", "org.example.other", 7)
        with self.assertRaises(ConfigError):
            self._device(
                {"apps": {"org.example.app": {"state": "installed", "apk": str(apk)}}}
            )

    def test_rejects_unreadable_apk(self):
        with self.assertRaises(ConfigError):
            self._device(
                {
                    "apps": {
                        "a.b": {"state": "installed", "apk": str(self.dir / "x.apk")}
                    }
                }
            )

    def test_rejects_unknown_state(self):
        with self.assertRaises(ConfigError):
            self._device({"apps": {"a.b": {"state": "frozen"}}})

    def test_rejects_unknown_app_field(self):
        with self.assertRaises(ConfigError):
            self._device({"apps": {"a.b": {"state": "installed", "installer": "x"}}})

    def test_an_app_without_a_state_is_listed_and_not_managed(self):
        desired = self._device({"apps": {"org.example.app": {}}})
        self.assertEqual(desired.apps, {APP: AppSpec(None)})

    def test_notifications_manage_a_companion_listed_without_a_state(self):
        desired = self._device(
            {"apps": {"puppetroid.companion": {}}, "notifications": ["a.b"]}
        )
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed"))

    def test_rejects_an_apk_without_a_state(self):
        apk = write_apk(self.dir / "app.apk", "org.example.app", 7)
        with self.assertRaises(ConfigError):
            self._device({"apps": {"org.example.app": {"apk": str(apk)}}})

    def test_rejects_unknown_unlisted_mode(self):
        with self.assertRaises(ConfigError):
            self._device({"unlistedApps": "report"})

    def test_reads_names_and_prefixes_to_keep(self):
        desired = self._device(
            {"unlistedApps": "remove", "keepApps": ["com.example.maps", "com.ex_1.*"]}
        )
        self.assertEqual(
            desired.keep_apps,
            {AppPattern("com.example.maps"), AppPattern("com.ex_1.*")},
        )
        self.assertEqual(self._device({}).keep_apps, frozenset())

    def test_rejects_a_pattern_other_than_a_name_or_a_prefix(self):
        for pattern in (
            "*",
            ".*",
            "com.example.shop*",
            "com.*.shop",
            "*.shop",
            "com.example.**",
            "com.example.",
            "com..shop",
            "1com.example",
            "com.example.[ab]",
            "",
            7,
        ):
            with (
                self.subTest(pattern=pattern),
                self.assertRaisesRegex(ConfigError, r"keepApps\[0\]"),
            ):
                self._device({"unlistedApps": "remove", "keepApps": [pattern]})
        with self.assertRaisesRegex(ConfigError, "keepApps: expected a list"):
            self._device({"unlistedApps": "remove", "keepApps": "com.example.*"})

    def test_rejects_patterns_that_keep_apps_unlisted_apps_keep_anyway(self):
        for device in (
            {"keepApps": ["com.example.maps"]},
            {"unlistedApps": "keep", "keepApps": ["com.example.maps"]},
        ):
            with (
                self.subTest(device=device),
                self.assertRaisesRegex(ConfigError, "unlistedApps"),
            ):
                self._device(device)
        self.assertEqual(self._device({"keepApps": []}).keep_apps, frozenset())

    def test_an_adapter_cannot_require_patterns_to_keep(self):
        with self.assertRaises(ConfigError):
            parse_config(
                {
                    "version": 1,
                    "devices": {"p": {"unlistedApps": "remove"}},
                    "adapters": {
                        "a": {
                            "device": "p",
                            "user": "a",
                            "requires": {"keepApps": ["com.example.maps"]},
                        }
                    },
                }
            )


class Diff(unittest.TestCase):
    def test_installs_absent_app_with_apk(self):
        desired = Desired(apps={APP: AppSpec("installed", APK)})
        self.assertEqual(diff(desired, Observed()), ([Install(APP, APK, None)], []))

    def test_reports_absent_app_without_apk(self):
        actions, findings = diff(Desired(apps={APP: AppSpec("installed")}), Observed())
        self.assertEqual(actions, [])
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [("apps.org.example.app", Reason.NOT_INSTALLABLE)],
        )

    def test_upgrades_older_version(self):
        desired = Desired(apps={APP: AppSpec("installed", APK)})
        observed = _observed(org_example_app=AppState(4, True, True))
        self.assertEqual(diff(desired, observed), ([Install(APP, APK, 4)], []))

    def test_equal_or_newer_version_satisfies_floor(self):
        desired = Desired(apps={APP: AppSpec("installed", APK)})
        for version in (5, 6):
            observed = _observed(org_example_app=AppState(version, True, True))
            self.assertEqual(diff(desired, observed), ([], []))

    def test_enables_and_disables(self):
        desired = Desired(apps={APP: AppSpec("installed"), OTHER: AppSpec("disabled")})
        observed = _observed(
            org_example_app=AppState(1, False, True),
            org_example_other=AppState(1, True, False),
        )
        self.assertEqual(diff(desired, observed), ([Enable(APP), Disable(OTHER)], []))

    def test_disabled_app_with_apk_is_installed_then_disabled(self):
        desired = Desired(apps={APP: AppSpec("disabled", APK)})
        self.assertEqual(
            diff(desired, Observed()), ([Install(APP, APK, None), Disable(APP)], [])
        )

    def test_disabled_app_absent_without_apk_needs_nothing(self):
        self.assertEqual(
            diff(Desired(apps={APP: AppSpec("disabled")}), Observed()), ([], [])
        )

    def test_uninstalls_app_declared_absent(self):
        desired = Desired(apps={APP: AppSpec("absent"), OTHER: AppSpec("absent")})
        observed = _observed(org_example_app=AppState(1, True, False))
        self.assertEqual(diff(desired, observed), ([Uninstall(APP)], []))

    def test_uninstall_reports_a_disabled_app_as_disabled(self):
        desired = Desired(apps={APP: AppSpec("absent")})
        observed = _observed(org_example_app=AppState(1, False, True))
        (action,), _ = diff(desired, observed)
        self.assertEqual(action.current, "disabled")

    def test_unlisted_remove_touches_third_party_apps_only(self):
        observed = _observed(
            org_example_app=AppState(1, True, True),
            org_example_other=AppState(1, True, True),
            android_system=AppState(1, True, False),
        )
        desired = Desired(apps={APP: AppSpec("installed")}, unlisted="remove")
        self.assertEqual(diff(desired, observed), ([Uninstall(OTHER)], []))
        self.assertEqual(
            diff(Desired(apps={APP: AppSpec("installed")}), observed), ([], [])
        )

    def test_an_app_without_a_state_is_neither_installed_nor_removed(self):
        desired = Desired(apps={APP: AppSpec(None)}, unlisted="remove")
        observed = _observed(org_example_app=AppState(3, False, True))
        self.assertEqual(diff(desired, observed), ([], []))
        self.assertEqual(diff(desired, Observed()), ([], []))

    def test_unlisted_remove_keeps_apps_that_a_pattern_matches(self):
        observed = _observed(
            com_example_maps=AppState(1, True, True),
            com_example_shop_app=AppState(1, True, True),
            com_example_shop=AppState(1, True, True),
            com_example_shopping=AppState(1, False, True),
        )
        desired = Desired(
            unlisted="remove",
            keep_apps=frozenset(
                {AppPattern("com.example.maps"), AppPattern("com.example.shop.*")}
            ),
        )
        self.assertEqual(
            diff(desired, observed),
            (
                [
                    Uninstall(Package("com.example.shop")),
                    Uninstall(Package("com.example.shopping"), False),
                ],
                [],
            ),
        )

    def test_a_pattern_leaves_a_listed_app_to_its_state(self):
        desired = Desired(
            apps={APP: AppSpec("absent")},
            unlisted="remove",
            keep_apps=frozenset({AppPattern("org.example.*")}),
        )
        observed = _observed(org_example_app=AppState(1, True, True))
        self.assertEqual(diff(desired, observed), ([Uninstall(APP)], []))


class Reconcile(unittest.TestCase):
    def test_converges_apps_and_second_run_does_nothing(self):
        new, old = Path("/apk/new.apk"), Path("/apk/old.apk")
        phone = FakePhone(
            apps={
                "org.example.old": FakeApp(1),
                "org.example.off": FakeApp(1, enabled=False, third_party=False),
                "org.example.extra": FakeApp(1),
                "android.system": FakeApp(1, third_party=False),
            },
            apks={
                new: ("org.example.new", FakeApp(3)),
                old: ("org.example.old", FakeApp(2)),
            },
        )
        desired = Desired(
            apps={
                Package("org.example.new"): AppSpec("installed", Apk(new, 3)),
                Package("org.example.old"): AppSpec("installed", Apk(old, 2)),
                Package("org.example.off"): AppSpec("installed"),
            },
            unlisted="remove",
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(
            {p: (a.version, a.enabled) for p, a in phone.apps.items()},
            {
                "org.example.new": (3, True),
                "org.example.old": (2, True),
                "org.example.off": (1, True),
                "android.system": (1, True),
            },
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_keeps_unlisted_apps_that_a_pattern_matches(self):
        phone = FakePhone(
            apps={
                "com.example.maps": FakeApp(1),
                "com.example.shop.app": FakeApp(1),
                "com.example.shopping": FakeApp(1),
                "org.example.extra": FakeApp(1),
            }
        )
        desired = Desired(
            unlisted="remove",
            keep_apps=frozenset(
                {AppPattern("com.example.maps"), AppPattern("com.example.shop.*")}
            ),
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(set(phone.apps), {"com.example.maps", "com.example.shop.app"})

    def test_never_downgrades(self):
        apk = Path("/apk/app.apk")
        phone = FakePhone(apps={APP: FakeApp(9)}, apks={apk: (APP, FakeApp(5))})
        desired = Desired(apps={APP: AppSpec("installed", Apk(apk, 5))})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_apps_change_before_settings(self):
        phone = FakePhone(
            apps={APP: FakeApp(1, enabled=False)}, settings={"global": {"k": "0"}}
        )
        desired = Desired(
            apps={APP: AppSpec("installed")}, settings={("global", "k"): "1"}
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual([w[0] for w in phone.writes], ["pm", "settings"])

    def test_reports_change_that_did_not_stick(self):
        phone = FakePhone(apps={APP: FakeApp(1, enabled=False)}, stuck={APP})
        findings = reconcile(phone, Desired(apps={APP: AppSpec("installed")}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("apps.org.example.app", Reason.DIFFERS, "disabled", "installed")],
        )

    def test_reports_failed_install_once(self):
        apk = Path("/apk/app.apk")
        phone = FakePhone(apks={apk: (APP, FakeApp(5))}, failing={APP})
        findings = reconcile(
            phone, Desired(apps={APP: AppSpec("installed", Apk(apk, 5))})
        )
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [("apps.org.example.app", Reason.COMMAND_FAILED)],
        )

    def test_failed_install_skips_the_disable_that_follows(self):
        apk = Path("/apk/app.apk")
        phone = FakePhone(apks={apk: (APP, FakeApp(5))}, failing={APP})
        findings = reconcile(
            phone, Desired(apps={APP: AppSpec("disabled", Apk(apk, 5))})
        )
        self.assertEqual(
            [(f.path, f.reason, f.current) for f in findings],
            [("apps.org.example.app", Reason.COMMAND_FAILED, "absent")],
        )
        self.assertEqual(phone.writes, [("install", str(apk))])


if __name__ == "__main__":
    unittest.main()
