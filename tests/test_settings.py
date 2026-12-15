import unittest
from collections.abc import Set as AbstractSet

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import Desired, Observed, PutSetting, Reason, diff
from puppetroid.parse import parse_settings_list
from puppetroid.reconcile import reconcile


class FakePhone:
    def __init__(
        self, settings: dict[str, dict[str, str]], stuck: AbstractSet[str] = frozenset()
    ):
        self.settings = settings
        self.stuck = stuck
        self.calls: list[tuple[str, ...]] = []

    def shell(self, *args: str) -> str:
        self.calls.append(args)
        match args:
            case ("settings", "list", ns):
                return "".join(f"{k}={v}\n" for k, v in self.settings[ns].items())
            case ("settings", "put", ns, key, value):
                if key not in self.stuck:
                    self.settings[ns][key] = value
                return ""
        raise AssertionError(args)


class ParseSettingsList(unittest.TestCase):
    def test_splits_at_first_equals(self):
        self.assertEqual(
            parse_settings_list("global", "a=1\nb=x=y\nc=\n"),
            {("global", "a"): "1", ("global", "b"): "x=y", ("global", "c"): ""},
        )

    def test_line_without_equals_continues_previous_value(self):
        self.assertEqual(
            parse_settings_list("secure", "a=one\ntwo\nb=3\n"),
            {("secure", "a"): "one\ntwo", ("secure", "b"): "3"},
        )


class ParseConfig(unittest.TestCase):
    def test_reads_settings(self):
        config = parse_config(
            {"version": 1, "devices": {"phone1": {"settings": {"global": {"k": "3"}}}}}
        )
        self.assertEqual(config, {"phone1": Desired(settings={("global", "k"): "3"})})

    def test_rejects_unknown_version(self):
        with self.assertRaises(ConfigError):
            parse_config({"version": 2, "devices": {}})

    def test_rejects_bad_device_name(self):
        with self.assertRaises(ConfigError):
            parse_config({"version": 1, "devices": {"phone-1": {}}})

    def test_rejects_unknown_namespace(self):
        with self.assertRaises(ConfigError):
            parse_config(
                {"version": 1, "devices": {"p": {"settings": {"vendor": {"k": "1"}}}}}
            )

    def test_rejects_non_string_value(self):
        with self.assertRaises(ConfigError):
            parse_config(
                {"version": 1, "devices": {"p": {"settings": {"global": {"k": 3}}}}}
            )

    def test_rejects_undeclared_resource(self):
        with self.assertRaises(ConfigError):
            parse_config({"version": 1, "devices": {"p": {"apps": {}}}})


class Diff(unittest.TestCase):
    def test_puts_differing_and_missing_settings(self):
        desired = Desired(settings={("global", "a"): "1", ("system", "b"): "2"})
        observed = Observed(settings={("global", "a"): "0"})
        self.assertEqual(
            diff(desired, observed),
            [
                PutSetting("global", "a", "1", current="0"),
                PutSetting("system", "b", "2", current=None),
            ],
        )

    def test_nothing_when_equal(self):
        desired = Desired(settings={("global", "a"): "1"})
        self.assertEqual(diff(desired, Observed(settings={("global", "a"): "1"})), [])


class Reconcile(unittest.TestCase):
    def test_converges_and_second_run_does_nothing(self):
        phone = FakePhone({"global": {"a": "0", "other": "x"}, "secure": {}})
        desired = Desired(settings={("global", "a"): "1", ("secure", "b"): "on"})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(
            phone.settings, {"global": {"a": "1", "other": "x"}, "secure": {"b": "on"}}
        )
        phone.calls.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertFalse([c for c in phone.calls if c[1] == "put"])

    def test_reports_value_that_did_not_stick(self):
        phone = FakePhone({"global": {"a": "0"}}, stuck={"a"})
        findings = reconcile(phone, Desired(settings={("global", "a"): "1"}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("settings.global.a", Reason.DIFFERS, "0", "1")],
        )


if __name__ == "__main__":
    unittest.main()
