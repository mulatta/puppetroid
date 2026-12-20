import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fakephone import FakeApp, FakePhone

from puppetroid import cli
from puppetroid.config import parse_config
from puppetroid.model import Desired, Package
from puppetroid.reconcile import reconcile


def _observe(phone: FakePhone) -> dict[str, Any]:
    out = io.StringIO()
    with (
        mock.patch.object(cli, "connect", return_value=phone),
        contextlib.redirect_stdout(out),
    ):
        status = cli.main(["observe", "--direct", "p"])
    assert status == cli.NO_DIFF
    return json.loads(out.getvalue())


def _desired(declaration: dict[str, Any]) -> Desired:
    return parse_config({"version": 1, "devices": {"p": declaration}}).devices["p"]


class Observe(unittest.TestCase):
    def test_output_is_a_declaration(self):
        phone = FakePhone(
            apps={"org.example.app": FakeApp(3, enabled=False)},
            settings={"global": {"k": "1"}, "secure": {}, "system": {}},
            panel="off",
            dnd="alarms",
        )
        desired = _desired(_observe(phone))
        self.assertEqual(desired.apps[Package("org.example.app")].state, "disabled")
        self.assertEqual(desired.settings, {("global", "k"): "1"})
        self.assertEqual(desired.panel, "off")
        self.assertEqual(desired.dnd, "alarms")

    def test_output_with_another_dnd_converges(self):
        phone = FakePhone(
            settings={
                "global": {"zen_mode_config_etag": "etag-off"},
                "secure": {},
                "system": {},
            }
        )
        declaration = _observe(phone)
        declaration["dnd"] = "none"
        desired = _desired(declaration)
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(reconcile(phone, desired), [])
        self.assertEqual(phone.dnd, "none")


class UnreadableOutput(unittest.TestCase):
    def test_ends_in_a_diagnostic_and_exit_1(self):
        for command in ("observe", "plan", "apply"):
            phone = FakePhone(
                settings={"global": {}, "secure": {}, "system": {}}, dnd="null"
            )
            err = io.StringIO()
            with (
                self.subTest(command=command),
                tempfile.TemporaryDirectory() as directory,
                mock.patch.object(cli, "connect", return_value=phone),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
            ):
                config = Path(directory) / "config.json"
                config.write_text(
                    json.dumps({"version": 1, "devices": {"p": {"dnd": "none"}}})
                )
                status = cli.main([command, "--direct", "--config", str(config), "p"])
                self.assertEqual(status, cli.ERROR)
                self.assertRegex(err.getvalue(), r"\Apuppetroid: .*zen_mode.*\n\Z")


class DefaultDevice(unittest.TestCase):
    def run_without_device(
        self, command: str, devices: dict[str, Any]
    ) -> tuple[int, str, mock.MagicMock]:
        phone = FakePhone(settings={"global": {}, "secure": {}, "system": {}})
        err = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(cli, "connect", return_value=phone) as connect,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            config = Path(directory) / "config.json"
            config.write_text(json.dumps({"version": 1, "devices": devices}))
            status = cli.main([command, "--direct", "--config", str(config)])
        return status, err.getvalue(), connect

    def test_the_only_declared_device_is_the_one(self):
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command):
                status, _, connect = self.run_without_device(command, {"p": {}})
                self.assertNotEqual(status, cli.ERROR)
                connect.assert_called_once_with("p")

    def test_several_devices_are_named_and_none_is_reached(self):
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command):
                status, err, connect = self.run_without_device(
                    command, {"b": {}, "a": {}}
                )
                self.assertEqual(status, cli.ERROR)
                self.assertIn("a, b", err)
                connect.assert_not_called()

    def test_no_device_is_said_so(self):
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command):
                status, err, connect = self.run_without_device(command, {})
                self.assertEqual(status, cli.ERROR)
                self.assertIn("no device", err)
                connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
