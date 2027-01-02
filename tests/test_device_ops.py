import asyncio
import contextlib
import io
import json
import subprocess
import threading
import unittest
from typing import Any
from unittest import mock

from fakeadb import FakeAdb
from fakephone import FakeApp, FakePhone
from isolation import isolate_user_config
from test_maintenance import CONFIG, Operated

from puppetroid import cli
from puppetroid.model import Desired, Finding, Reason
from puppetroid.owner import Reverts, run_device
from puppetroid.reconcile import Outcome

APP = "org.example.app"
CAMERA = "android.permission.CAMERA"
DEVICE_OPS: dict[str, dict[str, Any]] = {
    "device.observe": {"packages": [APP]},
    "device.plan": {},
    "device.reconcile": {},
}
NAMESPACES: dict[str, dict[str, str]] = {"global": {}, "secure": {}, "system": {}}
LEFT = Finding("apps.org.example.gone", Reason.NOT_INSTALLABLE)


def setUpModule() -> None:
    isolate_user_config()


class Declared(Operated):
    config = CONFIG | {"devices": {"phone": {"settings": {"global": {"k": "1"}}}}}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone = FakePhone(
            apps={APP: FakeApp(3, runtime={CAMERA: False})},
            settings={"global": {"k": "0"}, "secure": {}, "system": {}},
        )
        self.adb = FakeAdb(self.phone)
        self.enterContext(mock.patch.object(subprocess, "run", self.adb))

    async def ask(self, op: str, **args: Any) -> dict[str, Any]:
        alice = await self.peer("alice")
        response = await alice.request(op, **args)
        await self.owner.settle()
        return response

    def ops(self) -> list[dict[str, Any]]:
        return [r for r in self.recorded.records("op") if r["peer"].startswith("cli:")]


class Refused(Declared):
    async def test_an_adapter_is_refused_and_reaches_no_phone(self):
        texts = await self.peer("texts", "texts")
        for op, args in DEVICE_OPS.items():
            with self.subTest(op=op):
                response = await texts.request(op, device="phone", **args)
                self.assertFalse(response["ok"])
                self.assertIn("CLI", response["error"])
        await self.owner.settle()
        self.assertEqual(self.adb.ran, [])
        self.assertEqual(self.recorded.records("run"), [])

    async def test_a_device_that_is_not_declared_is_refused(self):
        for op, args in DEVICE_OPS.items():
            with self.subTest(op=op):
                response = await self.ask(op, device="other", **args)
                self.assertFalse(response["ok"])
                self.assertIn("'other' is not declared", response["error"])
                self.assertEqual(
                    self.recorded.records("op")[-1]["result"],
                    "error: the device is not declared",
                )
                self.assertEqual(
                    self.recorded.records("op")[-1]["device"],
                    self.recorded.audit.hash("other"),
                )
        self.assertEqual(self.adb.ran, [])

    async def test_packages_that_are_not_a_list_of_names_are_refused(self):
        for packages in ("org.example.app", [5], [""], None):
            with self.subTest(packages=packages):
                response = await self.ask("device.observe", packages=packages)
                self.assertFalse(response["ok"])
        self.assertEqual(self.adb.ran, [])


class Observe(Declared):
    async def test_returns_the_state_and_the_permissions_of_the_packages_named(self):
        response = await self.ask("device.observe", packages=[APP, "org.example.no"])
        self.assertTrue(response["ok"], response)
        state = response["result"]
        self.assertEqual(state["settings"]["global"], {"k": "0"})
        self.assertEqual(state["apps"], {APP: {"state": "installed"}})
        self.assertEqual(state["permissions"], {APP: {CAMERA: "deny"}})

    async def test_its_record_names_the_device_and_lists_its_commands(self):
        await self.ask("device.observe", packages=[APP])
        [record] = self.ops()
        self.assertEqual(
            {k: record[k] for k in ("device", "op", "args", "result")},
            {
                "device": "phone",
                "op": "device.observe",
                "args": {"packages": [APP]},
                "result": "ok",
            },
        )
        commands = {r["id"]: r for r in self.recorded.records("adb")}
        self.assertEqual(sorted(commands), sorted(record["adb"]))
        self.assertIn(
            ["shell", "dumpsys", "package", APP], [r["argv"] for r in commands.values()]
        )
        self.assertTrue(all("parent" not in r for r in commands.values()))


class Plan(Declared):
    async def test_returns_the_actions_and_findings_and_changes_nothing(self):
        response = await self.ask("device.plan")
        self.assertEqual(
            response,
            {
                "ok": True,
                "result": {
                    "device": "phone",
                    "actions": [
                        {
                            "action": "put_setting",
                            "path": "settings.global.k",
                            "current": "0",
                            "desired": "1",
                        }
                    ],
                    "findings": [],
                },
            },
        )
        self.assertEqual(self.phone.settings["global"]["k"], "0")
        [record] = self.ops()
        self.assertEqual((record["device"], record["op"]), ("phone", "device.plan"))
        self.assertTrue(record["adb"])


class Reconcile(Declared):
    async def test_runs_once_and_returns_its_findings(self):
        self.owner.run = run_device
        response = await self.ask("device.reconcile")
        self.assertTrue(response["ok"], response)
        self.assertEqual(response["result"]["findings"], [])
        self.assertEqual(self.phone.settings["global"]["k"], "1")

    async def test_the_run_is_recorded_as_a_scheduled_one_and_the_op_names_it(self):
        self.owner.run = run_device
        response = await self.ask("device.reconcile")
        start, end = self.recorded.records("run")
        [op] = self.ops()
        self.assertEqual(response["result"]["run"], start["id"])
        self.assertEqual(
            {k: op[k] for k in ("device", "op", "run")},
            {"device": "phone", "op": "device.reconcile", "run": start["id"]},
        )
        self.assertNotIn("adb", op)
        commands = self.recorded.records("adb")
        self.assertTrue(commands)
        self.assertEqual({r["parent"] for r in commands}, {start["id"]})
        self.assertTrue(start["id"] < end["id"] < op["id"])

    async def test_findings_reach_the_cli_and_status_json(self):
        self.owner.run = lambda name, desired, hold: Outcome([LEFT])
        response = await self.ask("device.reconcile")
        self.assertEqual(
            response["result"]["findings"],
            [
                {
                    "path": LEFT.path,
                    "reason": "NOT_INSTALLABLE",
                    "current": None,
                    "desired": None,
                    "detail": None,
                }
            ],
        )
        self.assertEqual(self.owner.ran["phone"].findings, [LEFT])
        [op] = self.ops()
        self.assertEqual(op["count"], 1)

    async def test_a_requested_run_retries_the_paths_that_reverts_hold(self):
        holds: list[frozenset[str]] = []

        def run(name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
            holds.append(hold)
            return Outcome([])

        self.owner.run = run
        self.owner.reverts["phone"] = Reverts({"settings.global.k": 3})
        await self.ask("device.reconcile")
        self.assertEqual(holds, [frozenset()])


class Serialized(Declared):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.running = 0
        self.most = 0
        self.runs: list[str] = []
        self.owner.run = self.blocking_run
        self.addCleanup(self.release.set)

    def blocking_run(
        self, name: str, desired: Desired, hold: frozenset[str]
    ) -> Outcome:
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            self.runs.append(name)
        self.entered.set()
        self.release.wait(5)
        with self.lock:
            self.running -= 1
        return Outcome([LEFT] if len(self.runs) > 1 else [])

    async def test_a_requested_run_waits_for_the_periodic_run_and_follows_it(self):
        self.owner.request("phone", "interval")
        await asyncio.to_thread(self.entered.wait, 5)
        alice = await self.peer("alice")
        asked = asyncio.create_task(alice.request("device.reconcile"))
        await asyncio.sleep(0.2)
        self.assertEqual(self.runs, ["phone"])
        self.assertFalse(asked.done())
        self.release.set()
        response = await asyncio.wait_for(asked, 5)
        await self.owner.settle()
        self.assertEqual(self.runs, ["phone", "phone"])
        self.assertEqual(self.most, 1)
        first, second = self.recorded.records("run")[::2]
        self.assertEqual(response["result"]["run"], second["id"])
        self.assertEqual(len(response["result"]["findings"]), 1)
        self.assertGreater(second["id"], first["id"])

    async def test_requests_that_wait_together_share_one_run(self):
        self.owner.request("phone", "interval")
        await asyncio.to_thread(self.entered.wait, 5)
        alice = await self.peer("alice")
        asked = [
            asyncio.create_task(alice.request("device.reconcile")) for _ in range(2)
        ]
        self.owner.request("phone", "interval")
        await asyncio.sleep(0.2)
        self.release.set()
        responses = await asyncio.wait_for(asyncio.gather(*asked), 5)
        await self.owner.settle()
        self.assertEqual(len(self.runs), 2)
        self.assertEqual(self.most, 1)
        self.assertEqual(
            {r["result"]["run"] for r in responses},
            {self.recorded.records("run")[2]["id"]},
        )

    async def test_a_request_waiting_when_the_owner_stops_gets_an_error(self):
        self.owner.request("phone", "interval")
        await asyncio.to_thread(self.entered.wait, 5)
        alice = await self.peer("alice")
        asked = asyncio.create_task(alice.request("device.reconcile"))
        await asyncio.sleep(0.2)
        await self.owner.stop()
        response = await asyncio.wait_for(asked, 5)
        self.release.set()
        self.assertFalse(response["ok"])
        self.assertIn("stopping", response["error"])
        await self.owner.settle()
        self.assertEqual(self.runs, ["phone"])


class Defaults(Operated):
    async def test_without_a_device_each_op_takes_the_only_one(self):
        self.enterContext(
            mock.patch.object(
                subprocess, "run", FakeAdb(FakePhone(settings=NAMESPACES))
            )
        )
        alice = await self.peer("alice")
        for op, args in DEVICE_OPS.items():
            with self.subTest(op=op):
                response = await alice.request(op, **args)
                self.assertTrue(response["ok"], response)
        await self.owner.settle()
        records = [r for r in self.recorded.records("op") if r["op"] in DEVICE_OPS]
        self.assertEqual([r["device"] for r in records], ["phone"] * 3)

    async def test_with_several_devices_each_op_names_them(self):
        self.owner.devices = {
            **self.owner.devices,
            "tablet": self.owner.devices["phone"],
        }
        alice = await self.peer("alice")
        for op, args in DEVICE_OPS.items():
            with self.subTest(op=op):
                response = await alice.request(op, **args)
                self.assertFalse(response["ok"])
                self.assertIn("phone, tablet", response["error"])


class Command(Declared):
    async def command(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        self.users.connect_as("alice")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(
                cli.main, [*argv, "--socket", str(self.socket)]
            )
        await self.owner.settle()
        return status, out.getvalue(), err.getvalue()

    async def test_observe_prints_the_state_that_the_owner_read(self):
        status, out, _ = await self.command("observe", "--package", APP)
        self.assertEqual(status, cli.NO_DIFF)
        state = json.loads(out)
        self.assertEqual(state["settings"]["global"], {"k": "0"})
        self.assertEqual(state["permissions"], {APP: {CAMERA: "deny"}})
        [record] = self.ops()
        self.assertEqual(
            (record["op"], record["args"]), ("device.observe", {"packages": [APP]})
        )

    async def test_plan_prints_the_owners_plan_and_exits_2_when_it_differs(self):
        status, out, _ = await self.command("plan", "phone")
        self.assertEqual(
            (status, out),
            (cli.DIFFERS, "phone: put_setting settings.global.k '0' -> '1'\n"),
        )
        status, out, _ = await self.command("plan", "--json")
        self.assertEqual(status, cli.DIFFERS)
        self.assertEqual(json.loads(out)["actions"][0]["path"], "settings.global.k")
        self.assertEqual(self.phone.settings["global"]["k"], "0")

    async def test_apply_runs_reconcile_in_the_owner_and_leaves_its_records(self):
        self.owner.run = run_device
        status, out, _ = await self.command("apply")
        self.assertEqual((status, out), (cli.NO_DIFF, "phone: converged\n"))
        self.assertEqual(self.phone.settings["global"]["k"], "1")
        start, _ = self.recorded.records("run")
        [record] = self.ops()
        self.assertEqual(
            (record["op"], record["run"]), ("device.reconcile", start["id"])
        )
        status, out, _ = await self.command("plan")
        self.assertEqual((status, out), (cli.NO_DIFF, "phone: no changes\n"))

    async def test_apply_prints_the_findings_and_exits_2(self):
        self.owner.run = lambda name, desired, hold: Outcome([LEFT])
        status, out, _ = await self.command("apply")
        self.assertEqual(
            (status, out), (cli.DIFFERS, f"phone: NOT_INSTALLABLE {LEFT.path}\n")
        )

    async def test_a_refusal_is_one_line_and_exit_1(self):
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command):
                status, out, err = await self.command(command, "other")
                self.assertEqual((status, out), (cli.ERROR, ""))
                self.assertRegex(
                    err, r"\Apuppetroid-owner: .*'other' is not declared\n\Z"
                )
        self.assertEqual(self.adb.ran, [])

    async def test_config_goes_only_with_direct(self):
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command), self.assertRaises(SystemExit) as exited:
                await self.command(command, "--config", "/etc/puppetroid/config.json")
            self.assertEqual(exited.exception.code, 2)
        self.assertEqual(self.ops(), [])

    async def test_without_an_owner_it_says_so(self):
        self.socket = self.socket.with_name("missing.sock")
        for command in ("observe", "plan", "apply"):
            with self.subTest(command=command):
                status, _, err = await self.command(command)
                self.assertEqual(status, cli.ERROR)
                self.assertIn("the owner is not running", err)


if __name__ == "__main__":
    unittest.main()
