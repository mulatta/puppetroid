import unittest

from fakephone import FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import ZEN_STATES, Desired, Observed, SetDnd, diff, paths
from puppetroid.parse import parse_zen_mode
from puppetroid.reconcile import reconcile

READ = ("settings", "--user", "0", "get", "global", "zen_mode")


class ParseZenMode(unittest.TestCase):
    def test_reads_each_zen_mode(self):
        for text, state in (
            ("0\n", "off"),
            ("1\n", "priority"),
            ("2\n", "none"),
            ("3\n", "alarms"),
        ):
            self.assertEqual(parse_zen_mode(text), state)

    def test_other_text_is_an_error(self):
        for text in ("null\n", "4\n", "-1\n", "", "off\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_zen_mode(text)


class ParseConfig(unittest.TestCase):
    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_each_state(self):
        for state in ZEN_STATES:
            self.assertEqual(self._device({"dnd": state}).dnd, state)

    def test_null_or_missing_is_unmanaged(self):
        self.assertIsNone(self._device({"dnd": None}).dnd)
        self.assertIsNone(self._device({}).dnd)

    def test_rejects_zen_mode_as_a_setting(self):
        for device in (
            {"settings": {"global": {"zen_mode": "0"}}},
            {"settings": {"global": {"zen_mode": "0"}}, "dnd": "none"},
        ):
            with self.subTest(device=device), self.assertRaises(ConfigError):
                self._device(device)

    def test_rejects_zen_mode_that_an_adapter_requires(self):
        with self.assertRaises(ConfigError):
            parse_config(
                {
                    "version": 1,
                    "devices": {"p": {"dnd": "none"}},
                    "adapters": {
                        "a": {
                            "device": "p",
                            "user": "a",
                            "requires": {"settings": {"global": {"zen_mode": "2"}}},
                        }
                    },
                }
            )

    def test_rejects_other_values(self):
        for value in ("on", "all", 2, True):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                self._device({"dnd": value})


class Diff(unittest.TestCase):
    def test_sets_only_a_differing_state(self):
        for desired in ZEN_STATES:
            for current in ZEN_STATES:
                with self.subTest(desired=desired, current=current):
                    expected = [] if desired == current else [SetDnd(desired, current)]
                    self.assertEqual(
                        diff(Desired(dnd=desired), Observed(dnd=current)),
                        (expected, []),
                    )

    def test_undeclared_needs_nothing(self):
        for current in ZEN_STATES:
            self.assertEqual(diff(Desired(), Observed(dnd=current)), ([], []))

    def test_dnd_is_an_item_only_when_declared(self):
        self.assertIn("dnd", paths(Desired(dnd="off")))
        self.assertNotIn("dnd", paths(Desired()))


class Reconcile(unittest.TestCase):
    def test_silences_the_phone_and_then_writes_nothing(self):
        phone = FakePhone(dnd="off")
        desired = Desired(dnd="none")
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.dnd, "none")
        self.assertEqual(phone.writes, [("cmd", "notification", "set_dnd", "none")])
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_a_dnd_turned_off_on_the_phone_returns(self):
        phone = FakePhone(dnd="priority")
        desired = Desired(dnd="priority")
        self.assertEqual(reconcile(phone, desired), [])
        phone.shell("cmd", "notification", "set_dnd", "off")
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.dnd, "priority")

    def test_a_dnd_that_stays_differs(self):
        phone = FakePhone(dnd="off", stuck={"dnd"})
        findings = reconcile(phone, Desired(dnd="alarms"))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("dnd", "DIFFERS", "off", "alarms")],
        )

    def test_an_undeclared_dnd_is_not_read(self):
        phone = FakePhone(dnd="none")
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertNotIn(READ, phone.reads)
        self.assertEqual(phone.dnd, "none")


if __name__ == "__main__":
    unittest.main()
