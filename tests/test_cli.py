import contextlib
import io
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fakephone import FakeApp, FakePhone
from isolation import isolate_user_config

from puppetroid import cli
from puppetroid.config import parse_config
from puppetroid.model import Desired, Package
from puppetroid.reconcile import reconcile


def setUpModule() -> None:
    isolate_user_config()
    directory = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory()))
    unittest.enterModuleContext(
        mock.patch.object(cli, "OWNER_SOCKET", directory / "owner.sock")
    )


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
    def setUp(self):
        self.enterContext(mock.patch.object(os, "geteuid", return_value=0))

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
    def setUp(self):
        self.enterContext(mock.patch.object(os, "geteuid", return_value=0))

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
                self.assertRegex(
                    err.getvalue(), r"\Apuppetroid-owner: .*zen_mode.*\n\Z"
                )


class DefaultDevice(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(os, "geteuid", return_value=0))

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


class Direct(unittest.TestCase):
    def setUp(self):
        self.socket = Path(self.enterContext(tempfile.TemporaryDirectory())) / "o"
        self.enterContext(mock.patch.object(cli, "OWNER_SOCKET", self.socket))
        self.uid = self.enterContext(mock.patch.object(os, "geteuid", return_value=0))

    def owner(self, listening: bool = True) -> socket.socket:
        server = self.enterContext(socket.socket(socket.AF_UNIX))
        server.bind(str(self.socket))
        if listening:
            server.listen()
        return server

    def observe(self) -> tuple[int, str, mock.MagicMock]:
        phone = FakePhone(settings={"global": {}, "secure": {}, "system": {}})
        err = io.StringIO()
        with (
            mock.patch.object(cli, "connect", return_value=phone) as connect,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            status = cli.main(["observe", "--direct", "p"])
        return status, err.getvalue(), connect

    def test_is_refused_while_the_owner_accepts_connections(self):
        self.owner()
        status, err, connect = self.observe()
        self.assertEqual(status, cli.ERROR)
        self.assertIn("the owner runs", err)
        connect.assert_not_called()

    def test_is_refused_while_an_owner_accepts_on_the_socket_given(self):
        other = self.socket.with_name("other")
        server = self.enterContext(socket.socket(socket.AF_UNIX))
        server.bind(str(other))
        server.listen()
        err = io.StringIO()
        with (
            mock.patch.object(cli, "connect") as connect,
            contextlib.redirect_stderr(err),
        ):
            status = cli.main(["observe", "--direct", "--socket", str(other), "p"])
        self.assertEqual(status, cli.ERROR)
        self.assertIn(f"the owner runs at {other}", err.getvalue())
        connect.assert_not_called()

    def test_is_refused_before_a_config_it_cannot_read(self):
        self.owner()
        for command in ("observe", "plan", "apply"):
            err = io.StringIO()
            with self.subTest(command=command), contextlib.redirect_stderr(err):
                missing = str(self.socket.parent / "missing.json")
                status = cli.main([command, "--direct", "--config", missing])
                self.assertEqual(status, cli.ERROR)
                self.assertIn("the owner runs", err.getvalue())

    def test_is_refused_when_the_socket_cannot_be_opened(self):
        self.owner()
        self.socket.chmod(0)
        status, err, connect = self.observe()
        self.assertEqual(status, cli.ERROR)
        self.assertIn("Permission denied", err)
        connect.assert_not_called()

    def test_only_root_runs_it_and_only_around_the_owner(self):
        for uid, direct in ((1000, ["--direct"]), (1000, []), (0, [])):
            for command in ("observe", "plan", "apply"):
                self.uid.return_value = uid
                err = io.StringIO()
                with (
                    self.subTest(uid=uid, direct=direct, command=command),
                    mock.patch.object(cli, "connect") as connect,
                    contextlib.redirect_stderr(err),
                ):
                    self.assertEqual(cli.main([command, *direct, "p"]), cli.ERROR)
                    self.assertIn(f"run puppetroid {command}", err.getvalue())
                    connect.assert_not_called()

    def test_runs_when_no_owner_listens(self):
        for case in ("no socket", "a socket left behind"):
            with self.subTest(case=case):
                if case == "a socket left behind":
                    self.owner(listening=False)
                status, _, connect = self.observe()
                self.assertEqual(status, cli.NO_DIFF)
                connect.assert_called_once_with("p")


if __name__ == "__main__":
    unittest.main()
