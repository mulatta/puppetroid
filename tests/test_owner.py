import asyncio
import contextlib
import grp
import io
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from credentials import credentials
from fakephone import FakePhone
from fakeserver import FakeServer

from puppetroid.config import ConfigError
from puppetroid.model import Desired, Finding, Reason
from puppetroid.owner import (
    LIMIT,
    Owner,
    adb_server_environment,
    admit,
    parse_devices,
    read_frames,
)
from puppetroid.reconcile import CommandFailed, Outcome, reconcile_run

SERIAL = "TESTSERIAL01"
K = "settings.global.k"
CONFIG = {"version": 1, "devices": {"phone": {"settings": {"global": {"k": "1"}}}}}


def frame(payload: str) -> bytes:
    data = payload.encode()
    return f"{len(data):04x}".encode() + data


class Admit(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.socket = root / "owner.sock"
        self.socket.touch(mode=0o755)

    def test_the_group_and_nobody_else_may_open_the_socket(self):
        admit(self.socket, grp.getgrgid(os.getgid()).gr_name)
        status = self.socket.stat()
        self.assertEqual(stat.S_IMODE(status.st_mode), 0o660)
        self.assertEqual(status.st_gid, os.getgid())

    def test_a_group_that_the_host_does_not_have_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            admit(self.socket, "puppetroid-test-no-such-group")
        self.assertEqual(stat.S_IMODE(self.socket.stat().st_mode), 0o755)


class AdbServerEnvironment(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.environ = {"CREDENTIALS_DIRECTORY": str(self.directory), "HOME": "/h"}

    def test_the_server_alone_gets_the_key_credential_as_its_vendor_key(self):
        (self.directory / "adb-key").write_text("key")
        environment = adb_server_environment(self.environ)
        self.assertEqual(
            environment["ADB_VENDOR_KEYS"], str(self.directory / "adb-key")
        )
        self.assertNotIn("ADB_VENDOR_KEYS", self.environ)

    def test_without_the_credential_the_server_gets_no_vendor_key(self):
        self.assertEqual(adb_server_environment(self.environ), self.environ)


class TrackDevices(unittest.TestCase):
    def test_payload_maps_serials_to_states(self):
        self.assertEqual(
            parse_devices("A1\tdevice\nemulator-5554\toffline\n"),
            {"A1": "device", "emulator-5554": "offline"},
        )

    def test_empty_payload_is_no_device(self):
        self.assertEqual(parse_devices(""), {})

    def test_frames_split_by_length(self):
        async def collect() -> list[dict[str, str]]:
            reader = asyncio.StreamReader()
            reader.feed_data(frame("A1\toffline\n") + frame("A1\tdevice\n"))
            reader.feed_data(frame(""))
            reader.feed_eof()
            return [states async for states in read_frames(reader)]

        self.assertEqual(
            asyncio.run(collect()), [{"A1": "offline"}, {"A1": "device"}, {}]
        )


class OwnerRuns(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(json.dumps(CONFIG))
        self.state = root / "state"
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.credentials = credentials(self, {"serial-phone": SERIAL})
        self.runs: list[str] = []
        self.release = threading.Event()
        self.release.set()

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.release.wait()
        self.runs.append(name)
        return Outcome([Finding("settings.global.k", Reason.DIFFERS, "0", "1")])

    def owner(self) -> Owner:
        owner = Owner(
            self.config,
            self.state,
            run=self.run_device,
            server=FakeServer,
            boot=lambda name: None,
        )
        owner.load()
        return owner

    def status(self) -> dict:
        return json.loads((self.state / "phone" / "status.json").read_text())

    def test_first_device_list_runs_every_declared_device(self):
        async def go():
            owner = self.owner()
            owner.on_devices({})
            await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.runs, ["phone"])

    def test_a_phone_that_becomes_ready_runs_once(self):
        async def go():
            owner = self.owner()
            owner.on_devices({})
            await owner.settle()
            owner.on_devices({SERIAL: "offline"})
            owner.on_devices({SERIAL: "device"})
            owner.on_devices({SERIAL: "device"})
            await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.runs, ["phone", "phone"])

    def test_a_phone_that_no_device_declares_only_gets_a_log_line(self):
        async def go():
            owner = self.owner()
            owner.on_devices({})
            await owner.settle()
            self.log.seek(0)
            self.log.truncate()
            owner.on_devices({"STRANGER01": "device"})
            await owner.settle()
            return owner.connected

        self.assertEqual(asyncio.run(go()), set())
        self.assertEqual(self.runs, ["phone"])
        self.assertEqual(
            self.log.getvalue().strip(),
            "1 connected phone(s) match no declared device",
        )

    def test_requests_during_a_run_add_one_run(self):
        async def go():
            owner = self.owner()
            self.release.clear()
            owner.request_all("interval")
            await asyncio.sleep(0.05)
            owner.request_all("interval")
            owner.request_all("interval")
            self.release.set()
            await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.runs, ["phone", "phone"])

    def test_status_names_the_findings_and_never_the_serial(self):
        async def go():
            owner = self.owner()
            owner.request_all("interval")
            await owner.settle()

        asyncio.run(go())
        status = self.status()
        self.assertEqual(status["findings"][0]["reason"], "DIFFERS")
        self.assertEqual(len(status["configHash"]), 64)
        self.assertIn("time", status)
        self.assertNotIn(SERIAL, json.dumps(status))
        self.assertEqual(
            list((self.state / "phone").iterdir()),
            [self.state / "phone" / "status.json"],
        )

    def test_a_bad_reload_keeps_the_last_config_and_says_so(self):
        async def go():
            owner = self.owner()
            self.config.write_text("{")
            owner.load()
            owner.request_all("reload")
            await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.runs, ["phone"])
        self.assertIn("configError", self.status())

    def test_a_status_that_cannot_be_written_does_not_stop_the_next_device(self):
        two = json.dumps({"version": 1, "devices": {"phone": {}, "tablet": {}}})
        self.config.write_text(two)

        async def go():
            owner = self.owner()
            owner.request_all("interval")
            await owner.settle()
            first, second = owner.devices
            shutil.rmtree(self.state / first)
            (self.state / first).write_text("not a directory")
            status = self.state / second / "status.json"
            self.config.write_text("{")
            self.assertFalse(owner.load())
            self.assertIn("configError", json.loads(status.read_text()))
            self.config.write_text(two)
            self.assertTrue(owner.load())
            self.assertNotIn("configError", json.loads(status.read_text()))

        asyncio.run(go())

    def test_a_device_that_left_the_config_gets_no_status_after_a_bad_reload(self):
        async def go():
            owner = self.owner()
            owner.request_all("interval")
            await owner.settle()
            self.config.write_text(json.dumps({"version": 1}))
            owner.load()
            (self.state / "phone" / "status.json").unlink()
            self.config.write_text("{")
            owner.load()

        asyncio.run(go())
        self.assertFalse((self.state / "phone" / "status.json").exists())

    def test_the_first_load_writes_no_status(self):
        self.owner()
        self.assertFalse(self.state.exists())

    def test_a_failing_run_is_recorded_and_the_owner_goes_on(self):
        def broken(name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
            raise CommandFailed("phone: boom")

        async def go():
            owner = Owner(
                self.config,
                self.state,
                run=broken,
                server=FakeServer,
                boot=lambda name: None,
            )
            owner.load()
            owner.request_all("interval")
            await owner.settle()
            owner.request_all("interval")
            await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.status()["findings"][0]["reason"], "COMMAND_FAILED")

    def test_a_run_whose_status_cannot_be_written_gives_the_turn_back(self):
        self.state.write_text("not a directory")

        async def go():
            owner = self.owner()
            for _ in range(2):
                owner.request_all("interval")
                with self.assertRaises(OSError):
                    await owner.settle()

        asyncio.run(go())
        self.assertEqual(self.runs, ["phone", "phone"])


class PanelChecks(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.state = root / "state"
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.runs: list[str] = []
        self.checked: list[str] = []
        self.lit = True
        self.findings: list[Finding] = []

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.runs.append(name)
        return Outcome(self.findings)

    def panel_lit(self, name: str) -> bool:
        self.checked.append(name)
        return self.lit

    def check(self, panel: str | None, times: int = 1) -> None:
        device = {} if panel is None else {"panel": panel}
        self.config.write_text(json.dumps({"version": 1, "devices": {"phone": device}}))

        async def go():
            owner = Owner(
                self.config,
                self.state,
                run=self.run_device,
                panel_lit=self.panel_lit,
                server=FakeServer,
                boot=lambda name: None,
            )
            owner.load()
            for _ in range(times):
                await owner.check_panels()
                await owner.settle()

        asyncio.run(go())

    def test_a_lit_panel_declared_off_runs_reconcile(self):
        self.check("off")
        self.assertEqual(self.runs, ["phone"])

    def test_a_dark_panel_runs_nothing(self):
        self.lit = False
        self.check("off")
        self.assertEqual((self.checked, self.runs), (["phone"], []))

    def test_only_a_panel_declared_off_is_checked(self):
        self.check("on")
        self.check(None)
        self.assertEqual((self.checked, self.runs), ([], []))

    def test_a_panel_that_failed_to_turn_off_waits_for_a_scheduled_run(self):
        self.findings = [Finding("panel", Reason.DIFFERS, "on", "off")]
        self.check("off", times=3)
        self.assertEqual(self.runs, ["phone"])

    def test_a_panel_that_failed_waits_when_the_rest_of_the_run_fails_too(self):
        class Failing(FakePhone):
            def set_panel(self, on: bool) -> None:
                raise CommandFailed("no panel")

            def shell(self, *args: str) -> str:
                if args == ("dumpsys", "device_policy"):
                    raise CommandFailed("no policy")
                return super().shell(*args)

        def run(name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
            self.runs.append(name)
            return reconcile_run(Failing(panel="on"), desired, hold)

        self.enterContext(mock.patch.object(self, "run_device", run))
        self.check("off", times=3)
        self.assertEqual(self.runs, ["phone"])
        status = json.loads((self.state / "phone" / "status.json").read_text())
        self.assertEqual(
            [(f["path"], f["detail"]) for f in status["findings"]],
            [("", "no policy"), ("panel", "no panel")],
        )


class Holding(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(json.dumps(CONFIG))
        self.state = root / "state"
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.holds: list[frozenset[str]] = []

    def fighting(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.holds.append(hold)
        if K in hold:
            return Outcome([Finding(K, Reason.REVERTED, "0", "1")], frozenset({K}))
        return Outcome([], frozenset({K}), frozenset({K}))

    def runs(self, *causes: str, reload: bool = False) -> dict:
        async def go():
            owner = Owner(
                self.config,
                self.state,
                run=self.fighting,
                server=FakeServer,
                boot=lambda name: None,
            )
            owner.load()
            for cause in causes:
                owner.request("phone", cause)
                await owner.settle()
            if reload:
                owner.load()
                owner.request("phone", "interval")
                await owner.settle()

        asyncio.run(go())
        return json.loads((self.state / "phone" / "status.json").read_text())

    def test_a_scheduled_run_holds_an_item_past_the_limit(self):
        status = self.runs(*["interval"] * (LIMIT + 2))
        self.assertEqual(self.holds[-1], {K})
        self.assertEqual(self.holds[:-1], [frozenset()] * (LIMIT + 1))
        self.assertEqual(status["findings"][0]["reason"], "REVERTED")
        self.assertEqual(status["reverts"], {K: LIMIT + 1})

    def test_a_connected_phone_gets_every_item_applied(self):
        self.runs(*["interval"] * (LIMIT + 1), "connected")
        self.assertEqual(self.holds[-1], frozenset())

    def test_a_reload_starts_the_counts_again(self):
        status = self.runs(*["interval"] * (LIMIT + 1), reload=True)
        self.assertEqual(self.holds[-1], frozenset())
        self.assertNotIn("reverts", status)


if __name__ == "__main__":
    unittest.main()
