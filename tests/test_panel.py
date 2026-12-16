import unittest

from fakephone import FakeApp, FakePhone

from puppetroid.config import ConfigError, parse_config
from puppetroid.model import (
    AppSpec,
    Desired,
    Observed,
    Package,
    SetPanel,
    SettingKey,
    diff,
)
from puppetroid.parse import parse_panel
from puppetroid.reconcile import CommandFailed, reconcile

PANEL_READ = ("dumpsys", "SurfaceFlinger", "--displays")
SETTINGS: dict[SettingKey, str] = {("global", "k"): "1"}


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


class Recording(FakePhone):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.read_before_panel: list[tuple[str, ...]] | None = None

    def set_panel(self, on: bool) -> None:
        if self.read_before_panel is None:
            self.read_before_panel = list(self.reads)
        super().set_panel(on)


class Waking(FakePhone):
    def shell(self, *args: str) -> str:
        if args[:2] == ("settings", "--user") and "put" in args:
            self.panel = "on"
        return super().shell(*args)


class Broken(FakePhone):
    def set_panel(self, on: bool) -> None:
        self.writes.append(("set_panel", "on" if on else "off"))
        raise CommandFailed("the panel server did not answer")


class Reconcile(unittest.TestCase):
    def test_turns_a_lit_panel_off_before_anything_else(self):
        phone = Recording(
            apps={"a.b": FakeApp(1)}, settings={"global": {"k": "0"}}, panel="on"
        )
        desired = Desired(
            apps={Package("a.b"): AppSpec("installed")}, settings=SETTINGS, panel="off"
        )
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.panel, "off")
        self.assertEqual(phone.read_before_panel, [PANEL_READ])
        self.assertEqual(
            [w[:2] for w in phone.writes],
            [("set_panel", "off"), ("settings", "--user")],
        )
        phone.writes.clear()
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.writes, [])

    def test_a_panel_woken_by_an_earlier_action_ends_off(self):
        phone = Waking(settings={"global": {"k": "0"}}, panel="on")
        self.assertEqual(reconcile(phone, Desired(settings=SETTINGS, panel="off")), [])
        self.assertEqual(phone.panel, "off")
        self.assertEqual(
            [w[:2] for w in phone.writes],
            [("set_panel", "off"), ("settings", "--user"), ("set_panel", "off")],
        )

    def test_a_panel_that_fails_is_tried_once_and_the_run_goes_on(self):
        phone = Broken(settings={"global": {"k": "0"}}, panel="on")
        findings = reconcile(phone, Desired(settings=SETTINGS, panel="off"))
        self.assertEqual(
            [(f.path, f.reason) for f in findings], [("panel", "COMMAND_FAILED")]
        )
        self.assertEqual(phone.writes.count(("set_panel", "off")), 1)
        self.assertEqual(phone.settings["global"]["k"], "1")

    def test_a_panel_that_stays_on_differs(self):
        phone = FakePhone(panel="on", stuck={"panel"})
        findings = reconcile(phone, Desired(panel="off"))
        self.assertEqual(
            [(f.path, f.reason, f.current, f.desired) for f in findings],
            [("panel", "DIFFERS", "on", "off")],
        )

    def test_an_undeclared_panel_is_not_read(self):
        phone = FakePhone(settings={"global": {"k": "0"}}, panel="on")
        self.assertEqual(reconcile(phone, Desired(settings=SETTINGS)), [])
        self.assertNotIn(PANEL_READ, phone.reads)
        self.assertEqual([w[:2] for w in phone.writes], [("settings", "--user")])
        self.assertEqual(phone.panel, "on")


if __name__ == "__main__":
    unittest.main()
