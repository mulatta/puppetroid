import tempfile
import unittest
from pathlib import Path
from unittest import mock

from axml import write_apk
from fakephone import FakeApp, FakePhone

from puppetroid import reconcile as reconcile_module
from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    ADMIN,
    COMPANION,
    LISTENER,
    ActivateAdmin,
    AllowListener,
    Apk,
    AppSpec,
    AppState,
    DeactivateAdmin,
    Desired,
    Install,
    Observed,
    Reason,
    Uninstall,
    diff,
    paths,
)
from puppetroid.parse import parse_admins
from puppetroid.reconcile import CommandFailed, reconcile

APK = Apk(Path("/apk/companion.apk"), 2)
OTHER_ADMIN = "com.example.mdm/.Receiver"
HEADER = "Enabled Device Admins (User 0, provisioningState: 0):"
REMOVING = (
    "  Removing Device Admins (User 0): "
    "[ComponentInfo{puppetroid.companion/puppetroid.companion.Admin}]"
)

ACTIVE = f"""\
Current Device Policy Manager state:
  {HEADER}
    {OTHER_ADMIN}:
      uid=10001
      policies:
        wipe-data
    {ADMIN}:
      uid=10002
      policies:
        force-lock

    mPasswordOwner=-1
"""

INACTIVE = f"""\
Current Device Policy Manager state:
  {HEADER}
    {OTHER_ADMIN}:
      uid=10001

  Enabled Device Admins (User 10, provisioningState: 0):
    {ADMIN}:
      uid=1010002

"""

COMPANION_STATE = AppState(2, enabled=True, third_party=True)


class ParseAdmins(unittest.TestCase):
    def test_lists_the_admins_of_user_0(self):
        self.assertEqual(parse_admins(ACTIVE), {OTHER_ADMIN, ADMIN})

    def test_an_admin_of_another_user_is_not_active(self):
        self.assertEqual(parse_admins(INACTIVE), {OTHER_ADMIN})

    def test_no_admins(self):
        self.assertEqual(
            parse_admins(f"{HEADER}\n\n  mPasswordOwner=-1\n"), frozenset()
        )

    def test_an_admin_being_removed_is_still_active(self):
        dump = f"{HEADER}\n  {ADMIN}:\n{REMOVING}\n\n"
        self.assertEqual(parse_admins(dump), {ADMIN})

    def test_rejects_incomplete_or_ambiguous_admin_lists(self):
        for dump in (
            f"Enabled Device Admins (User 10, provisioningState: 0):\n  {ADMIN}:\n\n",
            f"{HEADER}\n{REMOVING}\n\n",
            f"{HEADER}\n",
            f"{HEADER}\n  {ADMIN}:\n",
            f"{HEADER}\n\n  {ADMIN}:\n\n",
            f"{HEADER}\n  {OTHER_ADMIN}:\n\n  {ADMIN}:\n\n",
            f"{HEADER}\n    {ADMIN}:\n\n",
            f"{HEADER}\n  {OTHER_ADMIN}:\n    {ADMIN}:\n\n",
            f"{HEADER}\n  {ADMIN}\n\n",
        ):
            with self.subTest(dump=dump), self.assertRaises(ValueError):
                parse_admins(dump)


class ParseConfig(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _device(self, device: dict, companion: str | None = None) -> Desired:
        config = {"version": 1, "companion": companion, "devices": {"p": device}}
        return parse_config(config).devices["p"]

    def test_lock_on_unplug_installs_the_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 2)
        desired = self._device({"lockOnUnplug": True}, str(apk))
        self.assertTrue(desired.lock_on_unplug)
        self.assertEqual(desired.apps[COMPANION], AppSpec("installed", Apk(apk, 2)))

    def test_off_by_default_and_needs_no_companion(self):
        apk = write_apk(self.dir / "companion.apk", COMPANION, 2)
        for device in ({}, {"lockOnUnplug": False}):
            desired = self._device(device, str(apk))
            self.assertEqual((desired.lock_on_unplug, desired.apps), (False, {}))

    def test_rejects_a_value_that_is_not_a_boolean(self):
        with self.assertRaises(ConfigError):
            self._device({"lockOnUnplug": "yes"})


class Diff(unittest.TestCase):
    def test_on_activates_an_inactive_admin_and_allows_the_listener(self):
        self.assertEqual(
            diff(
                Desired(lock_on_unplug=True),
                Observed(apps={COMPANION: COMPANION_STATE}),
            ),
            ([AllowListener(LISTENER), ActivateAdmin()], []),
        )

    def test_on_with_an_active_admin_needs_nothing(self):
        observed = Observed(
            apps={COMPANION: COMPANION_STATE},
            listeners={LISTENER},
            admin_active=True,
        )
        self.assertEqual(diff(Desired(lock_on_unplug=True), observed), ([], []))

    def test_off_deactivates_an_active_admin(self):
        observed = Observed(apps={COMPANION: COMPANION_STATE}, admin_active=True)
        self.assertEqual(diff(Desired(), observed), ([DeactivateAdmin()], []))

    def test_off_with_an_inactive_admin_needs_nothing(self):
        observed = Observed(apps={COMPANION: COMPANION_STATE})
        self.assertEqual(diff(Desired(), observed), ([], []))

    def test_on_activates_after_the_companion_installs(self):
        desired = Desired(
            apps={COMPANION: AppSpec("installed", APK)}, lock_on_unplug=True
        )
        actions, findings = diff(desired, Observed())
        self.assertEqual(
            actions,
            [Install(COMPANION, APK, None), AllowListener(LISTENER), ActivateAdmin()],
        )
        self.assertEqual(findings, [])

    def test_on_without_a_companion_to_install_is_reported(self):
        desired = Desired(apps={COMPANION: AppSpec("installed")}, lock_on_unplug=True)
        actions, findings = diff(desired, Observed())
        self.assertEqual(actions, [])
        self.assertIn(
            ("admin", Reason.NO_PACKAGE), {(f.path, f.reason) for f in findings}
        )

    def test_off_deactivates_before_the_companion_is_uninstalled(self):
        observed = Observed(apps={COMPANION: COMPANION_STATE}, admin_active=True)
        actions, _ = diff(Desired(unlisted="remove"), observed)
        self.assertEqual(actions, [DeactivateAdmin(), Uninstall(COMPANION)])

    def test_the_admin_is_an_item_only_when_on(self):
        self.assertIn("admin", paths(Desired(lock_on_unplug=True)))
        self.assertNotIn("admin", paths(Desired()))


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.apk = write_apk(self.dir / "companion.apk", COMPANION, 2)

    def desired(self, device: dict) -> Desired:
        config = {"version": 1, "companion": str(self.apk), "devices": {"p": device}}
        return parse_config(config).devices["p"]

    def test_on_installs_the_companion_and_activates_its_admin(self):
        phone = FakePhone(apks={self.apk: (COMPANION, FakeApp(2))})
        desired = self.desired({"lockOnUnplug": True})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertIn(COMPANION, phone.apps)
        self.assertEqual(phone.listeners, {LISTENER})
        self.assertEqual(phone.admins, {ADMIN})
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_off_removes_the_admin_and_then_the_companion(self):
        phone = FakePhone(
            apps={COMPANION: FakeApp(2)}, listeners={LISTENER}, admins={ADMIN}
        )
        desired = self.desired({"unlistedApps": "remove"})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual((phone.admins, phone.apps), (set(), {}))
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_off_keeps_a_companion_that_notifications_need(self):
        phone = FakePhone(
            apps={COMPANION: FakeApp(2)}, listeners={LISTENER}, admins={ADMIN}
        )
        desired = self.desired({"notifications": ["com.example.messenger"]})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.admins, set())
        self.assertIn(COMPANION, phone.apps)

    def test_off_reads_the_admin_even_when_nothing_else_is_declared(self):
        phone = FakePhone(apps={COMPANION: FakeApp(2)}, admins={ADMIN})
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertEqual(phone.admins, set())

    def test_a_renamed_admin_section_stops_the_run_before_admin_changes(self):
        class Renamed(FakePhone):
            def shell(self, *args: str) -> str:
                dump = super().shell(*args)
                return dump.replace("Enabled Device Admins", "Active admins")

        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                phone = Renamed(
                    apps={COMPANION: FakeApp(2)}, listeners={LISTENER}, admins={ADMIN}
                )
                with self.assertRaises(CommandFailed):
                    reconcile(phone, Desired(lock_on_unplug=enabled))
                self.assertEqual(phone.writes, [])

    def test_an_admin_that_stays_active_fails_and_keeps_the_companion(self):
        phone = FakePhone(apps={COMPANION: FakeApp(2)}, admins={ADMIN}, stuck={"admin"})
        with mock.patch.object(reconcile_module, "ADMIN_REMOVAL", 0.0):
            findings = reconcile(phone, self.desired({"unlistedApps": "remove"}))
        self.assertEqual(
            {(f.path, f.reason) for f in findings},
            {
                ("admin", Reason.COMMAND_FAILED),
                (f"apps.{COMPANION}", Reason.COMMAND_FAILED),
            },
        )
        self.assertIn(COMPANION, phone.apps)

    def test_an_admin_that_someone_removed_is_activated_again(self):
        phone = FakePhone(apps={COMPANION: FakeApp(2)}, listeners={LISTENER})
        self.assertEqual(reconcile(phone, self.desired({"lockOnUnplug": True})), [])
        self.assertEqual(phone.admins, {ADMIN})


if __name__ == "__main__":
    unittest.main()
