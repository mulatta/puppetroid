import unittest

from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    AppSpec,
    AppState,
    Desired,
    Observed,
    Package,
    SetInputMethod,
    Uninstall,
    diff,
)
from puppetroid.parse import parse_settings_get
from puppetroid.reconcile import reconcile

IME = "org.example.ime/.Keyboard"
OLD = "com.vendor.keyboard/.Service"


class ParseSettingsGet(unittest.TestCase):
    def test_null_is_none(self):
        self.assertIsNone(parse_settings_get("null\n"))

    def test_reads_value(self):
        self.assertEqual(parse_settings_get(f"{IME}\n"), IME)


class ParseConfig(unittest.TestCase):
    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_input_method(self):
        self.assertEqual(self._device({"inputMethod": IME}).input_method, IME)
        self.assertIsNone(self._device({"inputMethod": None}).input_method)

    def test_rejects_non_string(self):
        with self.assertRaises(ConfigError):
            self._device({"inputMethod": 1})


class Diff(unittest.TestCase):
    def test_sets_differing_input_method(self):
        self.assertEqual(
            diff(Desired(input_method=IME), Observed(input_method=OLD)),
            ([SetInputMethod(IME, OLD)], []),
        )

    def test_nothing_when_equal_or_undeclared(self):
        self.assertEqual(
            diff(Desired(input_method=IME), Observed(input_method=IME)), ([], [])
        )
        self.assertEqual(diff(Desired(), Observed(input_method=OLD)), ([], []))

    def test_unlisted_remove_keeps_input_method_package(self):
        observed = Observed(
            apps={
                Package("org.example.ime"): AppState(1, True, True),
                Package("org.example.extra"): AppState(1, True, True),
            },
            input_method=IME,
        )
        desired = Desired(unlisted="remove", input_method=IME)
        self.assertEqual(
            diff(desired, observed), ([Uninstall(Package("org.example.extra"))], [])
        )


class Reconcile(unittest.TestCase):
    def test_converges_after_apps_and_before_settings(self):
        phone = FakePhone(
            apps={"org.example.ime": FakeApp(1, enabled=False)},
            settings={"global": {"k": "0"}},
            imes={IME, OLD},
            input_method=OLD,
        )
        desired = Desired(
            apps={Package("org.example.ime"): AppSpec("installed")},
            input_method=IME,
            settings={("global", "k"): "1"},
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.input_method, IME)
        self.assertEqual(
            [w[:2] for w in phone.writes],
            [
                ("pm", "enable"),
                ("ime", "enable"),
                ("ime", "set"),
                ("settings", "--user"),
            ],
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_reports_unknown_input_method(self):
        phone = FakePhone(imes={OLD}, input_method=OLD)
        findings = reconcile(phone, Desired(input_method=IME))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("inputMethod", "COMMAND_FAILED", OLD, IME)],
        )


if __name__ == "__main__":
    unittest.main()
