import unittest

from fakephone import FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import Desired, Observed, SetPanel, diff
from puppetroid.parse import parse_panel
from puppetroid.reconcile import reconcile


def displays(*modes: str) -> str:
    return "".join(
        f'Display {i}\n    name=""\n    powerMode={mode}\n'
        for i, mode in enumerate(modes)
    )


class ParsePanel(unittest.TestCase):
    def test_off_only_when_every_display_is_off(self):
        self.assertEqual(parse_panel(displays("OFF")), "off")
        self.assertEqual(parse_panel(displays("OFF", "OFF")), "off")
        self.assertEqual(parse_panel(displays("ON")), "on")
        self.assertEqual(parse_panel(displays("OFF", "ON")), "on")
        self.assertEqual(parse_panel(displays("DOZE")), "on")

    def test_mode_case_varies_by_build(self):
        self.assertEqual(parse_panel(displays("Off")), "off")
        self.assertEqual(parse_panel(displays("On")), "on")

    def test_no_display_is_an_error(self):
        with self.assertRaises(ValueError):
            parse_panel("")


class ParseConfig(unittest.TestCase):
    def _device(self, device: dict) -> Desired:
        return parse_config({"version": 1, "devices": {"p": device}}).devices["p"]

    def test_reads_panel(self):
        self.assertEqual(self._device({"panel": "off"}).panel, "off")
        self.assertEqual(self._device({"panel": "on"}).panel, "on")
        self.assertIsNone(self._device({"panel": None}).panel)
        self.assertIsNone(self._device({}).panel)

    def test_rejects_other_values(self):
        with self.assertRaises(ConfigError):
            self._device({"panel": "dim"})


class Diff(unittest.TestCase):
    def test_sets_a_differing_panel(self):
        self.assertEqual(
            diff(Desired(panel="off"), Observed(panel="on")),
            ([SetPanel("off", "on")], []),
        )

    def test_nothing_when_equal_or_undeclared(self):
        self.assertEqual(diff(Desired(panel="off"), Observed(panel="off")), ([], []))
        self.assertEqual(diff(Desired(), Observed(panel="on")), ([], []))


class Reconcile(unittest.TestCase):
    def test_turns_the_panel_off_after_settings(self):
        phone = FakePhone(settings={"global": {"k": "0"}}, panel="on")
        desired = Desired(settings={("global", "k"): "1"}, panel="off")
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.panel, "off")
        self.assertEqual(
            [w[:2] for w in phone.writes],
            [("settings", "--user"), ("set_panel", "off")],
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_a_panel_that_stays_on_differs(self):
        phone = FakePhone(panel="on", stuck={"panel"})
        findings = reconcile(phone, Desired(panel="off"))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("panel", "DIFFERS", "on", "off")],
        )

    def test_an_undeclared_panel_is_not_read(self):
        phone = FakePhone(panel="on")
        self.assertEqual(reconcile(phone, Desired()), [])
        self.assertNotIn(("dumpsys", "SurfaceFlinger", "--displays"), phone.reads)


if __name__ == "__main__":
    unittest.main()
