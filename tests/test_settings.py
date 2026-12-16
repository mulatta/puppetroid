import errno
import unittest

from fakephone import FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import Desired, Observed, PutSetting, Reason, diff
from puppetroid.parse import parse_settings_list
from puppetroid.reconcile import CommandFailed, reconcile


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
        self.assertEqual(
            config.devices, {"phone1": Desired(settings={("global", "k"): "3"})}
        )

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
            parse_config({"version": 1, "devices": {"p": {"notAResource": 1}}})


class Diff(unittest.TestCase):
    def test_puts_differing_and_missing_settings(self):
        desired = Desired(settings={("global", "a"): "1", ("system", "b"): "2"})
        observed = Observed(settings={("global", "a"): "0"})
        self.assertEqual(
            diff(desired, observed),
            (
                [
                    PutSetting("global", "a", "1", current="0"),
                    PutSetting("system", "b", "2", current=None),
                ],
                [],
            ),
        )

    def test_nothing_when_equal(self):
        desired = Desired(settings={("global", "a"): "1"})
        self.assertEqual(
            diff(desired, Observed(settings={("global", "a"): "1"})), ([], [])
        )


class Reconcile(unittest.TestCase):
    def test_converges_and_second_run_does_nothing(self):
        phone = FakePhone(settings={"global": {"a": "0", "other": "x"}, "secure": {}})
        desired = Desired(settings={("global", "a"): "1", ("secure", "b"): "on"})
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(
            phone.settings, {"global": {"a": "1", "other": "x"}, "secure": {"b": "on"}}
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_reads_the_phone_once_when_nothing_differs(self):
        phone = FakePhone(settings={"global": {"a": "1"}})
        self.assertEqual(reconcile(phone, Desired(settings={("global", "a"): "1"})), [])
        self.assertEqual(
            phone.reads.count(("settings", "--user", "0", "list", "global")), 1
        )

    def test_reports_value_that_did_not_stick(self):
        phone = FakePhone(settings={"global": {"a": "0"}}, stuck={"a"})
        findings = reconcile(phone, Desired(settings={("global", "a"): "1"}))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("settings.global.a", Reason.DIFFERS, "0", "1")],
        )

    def test_no_kind_of_failure_stops_the_other_actions(self):
        errors = {
            "a": CommandFailed("refused"),
            "b": OSError(errno.ENOSPC, "no space left"),
            "c": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        }

        class Failing(FakePhone):
            def shell(self, *args: str) -> str:
                if "put" in args and args[-2] in errors:
                    raise errors[args[-2]]
                return super().shell(*args)

        phone = Failing(settings={"global": {}})
        desired = Desired(settings={("global", k): "1" for k in "abcd"})
        self.assertEqual(
            [(f.path, f.reason) for f in reconcile(phone, desired)],
            [(f"settings.global.{k}", Reason.COMMAND_FAILED) for k in "abc"],
        )
        self.assertEqual(phone.settings["global"], {"d": "1"})


if __name__ == "__main__":
    unittest.main()
