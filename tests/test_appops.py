import unittest
from pathlib import Path

from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    Apk,
    AppSpec,
    AppState,
    Desired,
    Observed,
    Package,
    Reason,
    SetAppOp,
    Uninstall,
    diff,
)
from puppetroid.parse import AppOpModes, parse_appop
from puppetroid.reconcile import reconcile

APP = Package("org.example.app")
BG = "RUN_IN_BACKGROUND"


class ParseAppOp(unittest.TestCase):
    def test_uid_line(self):
        self.assertEqual(
            parse_appop("CAMERA", "Uid mode: CAMERA: ignore\n"),
            AppOpModes(uid="ignore", package=None, default=None),
        )

    def test_package_line_with_access_record(self):
        self.assertEqual(
            parse_appop("WAKE_LOCK", "WAKE_LOCK: allow; time=+1h2m3s456ms ago\n"),
            AppOpModes(uid=None, package="allow", default=None),
        )

    def test_both_scopes(self):
        text = f"Uid mode: {BG}: deny\n{BG}: ignore; time=+5m ago; rejectTime=+1m ago\n"
        self.assertEqual(
            parse_appop(BG, text),
            AppOpModes(uid="deny", package="ignore", default=None),
        )

    def test_no_operations_gives_default(self):
        self.assertEqual(
            parse_appop(BG, "No operations.\nDefault mode: allow\n"),
            AppOpModes(uid=None, package=None, default="allow"),
        )


class ParseConfig(unittest.TestCase):
    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_both_scopes(self):
        desired = self._device(
            {"appops": {APP: {"uid": {BG: "ignore"}, "package": {"CAMERA": "deny"}}}}
        )
        self.assertEqual(
            desired.appops,
            {(APP, "uid", BG): "ignore", (APP, "package", "CAMERA"): "deny"},
        )

    def test_rejects_unknown_scope(self):
        with self.assertRaises(ConfigError):
            self._device({"appops": {APP: {"user": {BG: "ignore"}}}})

    def test_rejects_op_not_in_the_form_appops_prints(self):
        for op in ("android:run_in_background", "run_in_background"):
            with self.subTest(op=op), self.assertRaises(ConfigError):
                self._device({"appops": {APP: {"package": {op: "ignore"}}}})

    def test_rejects_unknown_mode(self):
        with self.assertRaises(ConfigError):
            self._device({"appops": {APP: {"package": {BG: "block"}}}})


class Diff(unittest.TestCase):
    def test_sets_differing_modes(self):
        desired = Desired(
            appops={(APP, "uid", BG): "ignore", (APP, "package", BG): "allow"}
        )
        observed = Observed(
            apps={APP: AppState(1, True, True)},
            appops={(APP, "uid", BG): "allow", (APP, "package", BG): "allow"},
        )
        self.assertEqual(
            diff(desired, observed), ([SetAppOp(APP, "uid", BG, "ignore", "allow")], [])
        )

    def test_absent_package_needs_nothing_to_restrict(self):
        for mode in ("ignore", "deny", "default"):
            with self.subTest(mode=mode):
                desired = Desired(appops={(APP, "package", BG): mode})
                self.assertEqual(diff(desired, Observed()), ([], []))

    def test_absent_package_cannot_be_allowed(self):
        desired = Desired(appops={(APP, "package", BG): "allow"})
        actions, findings = diff(desired, Observed())
        self.assertEqual(actions, [])
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [(f"appops.{APP}.package.{BG}", Reason.NO_PACKAGE)],
        )

    def test_unlisted_remove_keeps_app_op_package(self):
        observed = Observed(
            apps={
                APP: AppState(1, True, True),
                Package("x.y"): AppState(1, True, True),
            },
            appops={(APP, "package", BG): "ignore"},
        )
        desired = Desired(unlisted="remove", appops={(APP, "package", BG): "ignore"})
        self.assertEqual(diff(desired, observed), ([Uninstall(Package("x.y"))], []))


class Reconcile(unittest.TestCase):
    def test_converges_and_second_run_does_nothing(self):
        phone = FakePhone(apps={APP: FakeApp(1)}, op_defaults={BG: "allow"})
        desired = Desired(
            appops={(APP, "uid", BG): "ignore", (APP, "package", BG): "deny"}
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(
            phone.apps[APP].appops, {("uid", BG): "ignore", ("package", BG): "deny"}
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_declared_default_mode_converges_beside_the_other_scope(self):
        app = FakeApp(1, appops={("uid", BG): "ignore", ("package", BG): "ignore"})
        phone = FakePhone(apps={APP: app}, op_defaults={BG: "allow"})
        desired = Desired(
            appops={(APP, "uid", BG): "ignore", (APP, "package", BG): "allow"}
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.apps[APP].appops, {("uid", BG): "ignore"})
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_sets_modes_after_installing_the_app_in_the_same_run(self):
        apk = Path("/apk/app.apk")
        phone = FakePhone(apks={apk: (APP, FakeApp(2))}, op_defaults={BG: "allow"})
        desired = Desired(
            apps={APP: AppSpec("installed", Apk(apk, 2))},
            appops={(APP, "package", BG): "ignore"},
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.apps[APP].appops, {("package", BG): "ignore"})

    def test_reports_mode_that_did_not_stick(self):
        phone = FakePhone(apps={APP: FakeApp(1)}, op_defaults={BG: "allow"}, stuck={BG})
        findings = reconcile(phone, Desired(appops={(APP, "package", BG): "ignore"}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [(f"appops.{APP}.package.{BG}", Reason.DIFFERS, "allow", "ignore")],
        )

    def test_op_that_cannot_be_read_does_not_stop_the_rest(self):
        phone = FakePhone(
            apps={APP: FakeApp(1)},
            settings={"system": {"k": "0"}},
            op_defaults={BG: "allow"},
        )
        desired = Desired(
            appops={(APP, "package", "NO_SUCH_OP"): "ignore"},
            settings={("system", "k"): "1"},
        )
        findings = reconcile(phone, desired)
        self.assertEqual(
            [(f.path, f.reason) for f in findings],
            [(f"appops.{APP}.package.NO_SUCH_OP", Reason.COMMAND_FAILED)],
        )
        self.assertEqual(phone.settings["system"]["k"], "1")


if __name__ == "__main__":
    unittest.main()
