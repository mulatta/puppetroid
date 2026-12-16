import unittest
from pathlib import Path

from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    Apk,
    AppSpec,
    AppState,
    Desired,
    Grant,
    Observed,
    Package,
    Permission,
    Reason,
    Revoke,
    Uninstall,
    diff,
)
from puppetroid.parse import PackagePermissions, parse_permissions
from puppetroid.reconcile import reconcile

APP = Package("org.example.app")
CAMERA = Permission("android.permission.CAMERA")
AUDIO = Permission("android.permission.RECORD_AUDIO")
INTERNET = Permission("android.permission.INTERNET")

DUMP = """\
Activity Resolver Table:
  Non-Data Actions:
      android.intent.action.MAIN:
        1a2b org.example.app/.Main filter 3c4d
Packages:
  Package [org.example.app] (5e6f):
    versionCode=3 minSdk=26 targetSdk=34
    requested permissions:
      android.permission.CAMERA
      android.permission.RECORD_AUDIO
      android.permission.INTERNET
    install permissions:
      android.permission.INTERNET: granted=true
    User 0: ceDataInode=1 installed=true hidden=false suspended=false enabled=0
      gids=[3003]
    Suspend params:
      runtime permissions:
        android.permission.CAMERA: granted=true, flags=[ USER_SET ]
        android.permission.RECORD_AUDIO: granted=false, flags=[ USER_SENSITIVE_WHEN_GRANTED|USER_SENSITIVE_WHEN_DENIED]

    User 10: ceDataInode=2 installed=true hidden=false suspended=false enabled=0
      runtime permissions:
        android.permission.RECORD_AUDIO: granted=true, flags=[ ]
Hidden system packages:
  Package [org.example.app] (7a8b):
    versionCode=1 minSdk=26 targetSdk=30
    User 0: ceDataInode=1 installed=true hidden=false suspended=false enabled=0
      runtime permissions:
        android.permission.CAMERA: granted=false, flags=[ ]
        android.permission.READ_CONTACTS: granted=true, flags=[ ]
Queries:
  system apps queryable: false
"""

SHARED_DUMP = """\
Packages:
  Package [org.example.app] (5e6f):
    sharedUser=SharedUserSetting{9c0d org.example.shared/10100}
    User 0: ceDataInode=1 installed=true hidden=false suspended=false enabled=0
      gids=[3003]
Shared users:
  SharedUser [org.example.shared] (9c0d):
    userId=10100
    install permissions:
      android.permission.INTERNET: granted=true
    User 0:
      gids=[3003]
      runtime permissions:
        android.permission.CAMERA: granted=true, flags=[ ]
"""


class ParsePermissions(unittest.TestCase):
    def test_reads_user_0_of_the_package_entry_only(self):
        self.assertEqual(
            parse_permissions(APP, DUMP),
            PackagePermissions({CAMERA: True, AUDIO: False}, frozenset({INTERNET})),
        )

    def test_reads_shared_user_block(self):
        self.assertEqual(
            parse_permissions(APP, SHARED_DUMP),
            PackagePermissions({CAMERA: True}, frozenset({INTERNET})),
        )


class ParseConfig(unittest.TestCase):
    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_permissions(self):
        desired = self._device({"permissions": {APP: {CAMERA: "grant", AUDIO: "deny"}}})
        self.assertEqual(
            desired.permissions, {(APP, CAMERA): "grant", (APP, AUDIO): "deny"}
        )

    def test_rejects_unknown_value(self):
        with self.assertRaises(ConfigError):
            self._device({"permissions": {APP: {CAMERA: True}}})


class Diff(unittest.TestCase):
    def _observed(self, **granted: bool) -> Observed:
        return Observed(
            apps={APP: AppState(1, True, True)},
            permissions={(APP, Permission(k)): v for k, v in granted.items()},
        )

    def test_grants_and_revokes_differing_permissions(self):
        desired = Desired(permissions={(APP, CAMERA): "grant", (APP, AUDIO): "deny"})
        observed = self._observed(**{CAMERA: False, AUDIO: True})
        self.assertEqual(
            diff(desired, observed),
            ([Grant(APP, CAMERA, "deny"), Revoke(APP, AUDIO, "grant")], []),
        )

    def test_nothing_when_equal(self):
        desired = Desired(permissions={(APP, CAMERA): "grant", (APP, AUDIO): "deny"})
        observed = self._observed(**{CAMERA: True, AUDIO: False})
        self.assertEqual(diff(desired, observed), ([], []))

    def test_permission_that_is_not_runtime_is_a_finding(self):
        desired = Desired(permissions={(APP, INTERNET): "deny"})
        actions, findings = diff(desired, self._observed(**{CAMERA: True}))
        self.assertEqual(actions, [])
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [(f"permissions.{APP}.{INTERNET}", Reason.NOT_RUNTIME)],
        )

    def test_granted_install_permission_satisfies_grant(self):
        desired = Desired(permissions={(APP, INTERNET): "grant"})
        observed = Observed(
            apps={APP: AppState(1, True, True)}, install_permissions={(APP, INTERNET)}
        )
        self.assertEqual(diff(desired, observed), ([], []))

    def test_denying_install_permission_is_a_finding(self):
        desired = Desired(permissions={(APP, INTERNET): "deny"})
        observed = Observed(
            apps={APP: AppState(1, True, True)}, install_permissions={(APP, INTERNET)}
        )
        actions, findings = diff(desired, observed)
        self.assertEqual(actions, [])
        self.assertEqual(
            [(f.reason, f.current) for f in findings], [(Reason.NOT_RUNTIME, "grant")]
        )

    def test_package_being_installed_gets_the_action(self):
        apk = Apk(Path("/apk/app.apk"), 2)
        desired = Desired(
            apps={APP: AppSpec("installed", apk)}, permissions={(APP, CAMERA): "grant"}
        )
        actions, _ = diff(desired, Observed())
        self.assertIn(Grant(APP, CAMERA, None), actions)

    def test_absent_package_needs_nothing_to_deny(self):
        desired = Desired(
            apps={APP: AppSpec("disabled")}, permissions={(APP, CAMERA): "deny"}
        )
        self.assertEqual(diff(desired, Observed()), ([], []))

    def test_absent_package_cannot_be_granted(self):
        desired = Desired(permissions={(APP, CAMERA): "grant"})
        actions, findings = diff(desired, Observed())
        self.assertEqual(actions, [])
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [(f"permissions.{APP}.{CAMERA}", Reason.NO_PACKAGE)],
        )

    def test_unlisted_remove_keeps_permission_package(self):
        observed = Observed(
            apps={
                APP: AppState(1, True, True),
                Package("x.y"): AppState(1, True, True),
            },
            permissions={(APP, CAMERA): True},
        )
        desired = Desired(unlisted="remove", permissions={(APP, CAMERA): "grant"})
        self.assertEqual(diff(desired, observed), ([Uninstall(Package("x.y"))], []))


class Reconcile(unittest.TestCase):
    def test_converges_and_second_run_does_nothing(self):
        phone = FakePhone(apps={APP: FakeApp(1, runtime={CAMERA: False, AUDIO: True})})
        desired = Desired(permissions={(APP, CAMERA): "grant", (APP, AUDIO): "deny"})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.apps[APP].runtime, {CAMERA: True, AUDIO: False})
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_grants_after_installing_the_app_in_the_same_run(self):
        apk = Path("/apk/app.apk")
        phone = FakePhone(apks={apk: (APP, FakeApp(2, runtime={CAMERA: False}))})
        desired = Desired(
            apps={APP: AppSpec("installed", Apk(apk, 2))},
            permissions={(APP, CAMERA): "grant"},
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.apps[APP].runtime, {CAMERA: True})

    def test_reports_permission_that_did_not_stick(self):
        phone = FakePhone(
            apps={APP: FakeApp(1, runtime={CAMERA: False})}, stuck={CAMERA}
        )
        findings = reconcile(phone, Desired(permissions={(APP, CAMERA): "grant"}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [(f"permissions.{APP}.{CAMERA}", Reason.DIFFERS, "deny", "grant")],
        )


if __name__ == "__main__":
    unittest.main()
