import asyncio
import contextlib
import gc
import io
import json
import tempfile
import threading
import time
import unittest
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, Users
from fakeserver import FakeServer
from ownerclient import WithClient
from recorded import Recorded

from puppetroid import contract, phone
from puppetroid import owner as owner_module
from puppetroid import socket as socket_module
from puppetroid.adapter.access import Role
from puppetroid.adb import PhoneGone
from puppetroid.model import Desired, Finding, Reason
from puppetroid.owner import Owner
from puppetroid.peer import AdapterUser
from puppetroid.phone import Point, Unknown
from puppetroid.reconcile import CommandFailed, Outcome
from puppetroid.socket import listen
from puppetroid.turn import Lease, LeaseError
from puppetroid.uiautomator import Uiautomator

SERIAL = "TESTSERIAL01"
PLUGGED = {SERIAL: "device"}
ADAPTER = frozenset({Role.ADAPTER})
TEST = AdapterUser("test")


def config(**device: Any) -> str:
    return json.dumps(
        {
            "version": 1,
            "devices": {"phone": {"idleScreen": "home", **device}},
            "adapters": {
                "test": {
                    "device": "phone",
                    "user": "test",
                    "requires": {"screen": True},
                }
            },
        }
    )


def calls(*methods: str) -> Callable[[Uiautomator], list[Any]]:
    return lambda server: [server.call(method, [], 5) for method in methods]


async def call(connection: socket_module.Connection, args: dict[str, Any]) -> Any:
    result, _ = await connection.owner.op(
        connection.held(),
        lambda server: server.call(
            args["method"], args.get("params", []), args["timeout"]
        ),
    )
    return result


class OnePhone(WithClient):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(config())
        self.state = root / "state"
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.credentials = credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.dict(socket_module.OPS, {"test.call": call}))
        self.enterContext(mock.patch.dict(contract.PEERS, {"test.call": ADAPTER}))
        self.enterContext(mock.patch.object(owner_module, "RETRY", 0.01))
        self.users = Users("test")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.phone = FakeServer("phone")
        self.recorded = Recorded()
        self.reconciling = threading.Event()
        self.reconciling.set()
        self.owner = Owner(
            self.config,
            self.state,
            run=self.run_device,
            server=lambda name: self.phone,
            home=lambda name: self.phone.restore(),
            launch=lambda name, package: self.phone.launch(package),
            view=lambda name, url, package: self.phone.view(url, package),
            boot=lambda name: self.phone.boot(),
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        self.addAsyncCleanup(self.let_everything_end)
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()
        self.phone.log.clear()

    async def let_everything_end(self) -> None:
        self.phone.release()
        self.phone.booted.set()
        self.reconciling.set()

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.phone.write("reconcile")
        self.reconciling.wait(5)
        return Outcome([])

    def status(self) -> dict[str, Any]:
        return json.loads((self.state / "phone" / "status.json").read_text())

    async def adapter(self) -> Adapter:
        adapter = await Adapter.connect(self.socket, "test")
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def leased(self, **args: Any) -> Adapter:
        adapter = await self.adapter()
        await adapter.call("lease.open", **args)
        return adapter

    async def error(self, adapter: Adapter, op: str, **args: Any) -> str:
        response = await asyncio.wait_for(adapter.request(op, **args), 5)
        self.assertFalse(response["ok"], response)
        return response["error"]

    def start(
        self, adapter: Adapter, op: str, **args: Any
    ) -> asyncio.Task[dict[str, Any]]:
        task = asyncio.create_task(adapter.request(op, **args))
        self.addCleanup(task.cancel)
        return task

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    async def logged(self, *entries: str) -> None:
        await self.until(lambda: len(self.phone.log) >= len(entries))
        self.assertEqual(self.phone.log, list(entries))

    async def stays(self, *entries: str) -> None:
        await asyncio.sleep(0.1)
        self.assertEqual(self.phone.log, list(entries))


class Open(OnePhone):
    async def test_the_device_sets_the_default_and_the_longest_timeout(self):
        self.config.write_text(config(leaseTimeout=7))
        self.owner.load()
        adapter = await self.adapter()
        self.assertEqual(await adapter.call("lease.open"), {"timeout": 7})
        self.assertEqual(await adapter.call("lease.close"), {})
        self.assertEqual(await adapter.call("lease.open", timeout=3), {"timeout": 3})
        await adapter.call("lease.close")
        self.assertIn("7", await self.error(adapter, "lease.open", timeout=8))

    async def test_arguments_that_are_no_seconds_are_errors(self):
        adapter = await self.adapter()
        for args in (
            {"timeout": 0},
            {"timeout": "5"},
            {"timeout": True},
            {"wait": -1},
            {"wait": 0.5},
            {"wait": 10**400},
        ):
            with self.subTest(args=args):
                await self.error(adapter, "lease.open", **args)
        await adapter.call("lease.open", wait=0)

    async def test_it_needs_hello(self):
        stranger = await Adapter.connect(self.socket)
        self.addAsyncCleanup(stranger.close)
        self.assertIn("hello", await self.error(stranger, "lease.open"))

    async def test_a_connection_has_one_lease_at_a_time(self):
        adapter = await self.leased()
        await self.error(adapter, "lease.open")
        waiting = await self.adapter()
        self.start(waiting, "lease.open")
        await asyncio.sleep(0.05)
        await self.error(waiting, "lease.open")

    async def test_without_a_lease_an_op_and_a_close_are_errors(self):
        adapter = await self.adapter()
        await self.error(adapter, "lease.close")
        await self.error(adapter, "test.call", method="tap", timeout=5)
        await adapter.call("lease.open")
        await adapter.call("lease.close")
        await self.error(adapter, "lease.close")
        await self.error(adapter, "test.call", method="tap", timeout=5)
        self.assertNotIn("tap", self.phone.log)


class Reload(OnePhone):
    async def test_a_lease_that_waits_gets_at_most_the_new_longest_timeout(self):
        holder = await self.leased()
        waiting = await self.adapter()
        opened = self.start(waiting, "lease.open")
        await asyncio.sleep(0.05)
        self.config.write_text(config(leaseTimeout=2))
        self.owner.load()
        await holder.call("lease.close")
        self.assertEqual((await opened)["result"], {"timeout": 2})

    async def test_an_adapter_that_left_the_config_loses_its_lease(self):
        holder = await self.leased()
        waiting = await self.adapter()
        opened = self.start(waiting, "lease.open")
        await asyncio.sleep(0.05)
        without = json.loads(config())
        del without["adapters"]
        self.config.write_text(json.dumps(without))
        self.owner.load()
        self.assertIn("registered", (await asyncio.wait_for(opened, 5))["error"])
        await self.error(holder, "test.call", method="tap", timeout=5)
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home"])

    async def test_a_device_declared_again_while_plugged_in_is_connected(self):
        self.config.write_text(json.dumps({"version": 1}))
        self.owner.load()
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        self.config.write_text(config())
        self.owner.load()
        self.owner.request_all("reload")
        adapter = await self.adapter()
        await asyncio.wait_for(adapter.call("device.wait_ready"), 5)

    async def test_one_phone_under_two_names_is_a_config_error(self):
        (self.credentials / "serial-renamed").write_text(SERIAL)
        for devices in ({"renamed": {}}, {"phone": {}, "renamed": {}}):
            with self.subTest(devices=list(devices)):
                self.config.write_text(json.dumps({"version": 1, "devices": devices}))
                self.assertFalse(self.owner.load())
                self.assertEqual(list(self.owner.devices), ["phone"])
                self.assertNotIn(SERIAL, self.owner.config_error or "")

    async def test_a_selector_that_is_no_serial_is_a_config_error(self):
        (self.credentials / "serial-other").write_text("model:Example")
        self.config.write_text(json.dumps({"version": 1, "devices": {"other": {}}}))
        self.assertFalse(self.owner.load())

    async def test_a_restore_follows_the_config_of_its_time(self):
        for devices in ({}, {"phone": {"idleScreen": None}}):
            with self.subTest(devices=devices):
                self.config.write_text(config())
                self.owner.load()
                self.phone.log.clear()
                adapter = await self.leased()
                await adapter.call("test.call", method="tap", timeout=5)
                self.phone.hold("stop")
                await adapter.call("lease.close")
                await self.logged("start", "tap", "stop")
                self.config.write_text(json.dumps({"version": 1, "devices": devices}))
                self.owner.load()
                self.phone.release()
                await self.owner.settle()
                self.assertNotIn("home", self.phone.log)

    async def test_a_run_follows_the_config_after_the_stop(self):
        ran: list[Desired] = []
        self.owner.run = lambda name, desired, hold: ran.append(desired) or Outcome([])
        self.owner.turns["phone"].server_may_run()
        self.phone.hold("stop")
        self.owner.request_all("interval")
        await self.logged("stop")
        self.config.write_text(config(idleScreen=None))
        self.owner.load()
        self.phone.release()
        await self.owner.settle()
        self.assertEqual([desired.idle_screen for desired in ran], [None])

    async def test_a_run_whose_device_left_the_config_writes_nothing(self):
        self.owner.turns["phone"].server_may_run()
        self.phone.hold("stop")
        self.owner.request_all("interval")
        await self.logged("stop")
        self.config.write_text(json.dumps({"version": 1}))
        self.owner.load()
        self.phone.release()
        await self.owner.settle()
        self.assertNotIn("reconcile", self.phone.log)

    async def test_a_run_after_a_reboot_follows_the_config_of_its_time(self):
        ran: list[Desired] = []
        self.owner.run = lambda name, desired, hold: ran.append(desired) or Outcome([])
        self.phone.hold("stop")
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        await self.logged("stop")
        self.config.write_text(config(idleScreen=None))
        self.owner.load()
        self.phone.release()
        await self.owner.settle()
        self.assertEqual([desired.idle_screen for desired in ran], [None])

    async def test_a_phone_that_boots_gets_the_config_of_the_end_of_its_boot(self):
        ran: list[Desired] = []
        self.owner.run = lambda name, desired, hold: ran.append(desired) or Outcome([])
        self.config.write_text(json.dumps({"version": 1}))
        self.owner.load()
        self.owner.on_devices({})
        self.phone.booted.clear()
        self.owner.on_devices(PLUGGED)
        self.config.write_text(config())
        self.owner.load()
        self.owner.request_all("reload")
        await asyncio.sleep(0.05)
        self.config.write_text(config(idleScreen=None))
        self.owner.load()
        self.phone.booted.set()
        await self.owner.settle()
        self.assertEqual([desired.idle_screen for desired in ran], [None])

    async def test_a_drain_with_nothing_left_to_restore_stops_waiting(self):
        self.phone.plugged = False
        self.owner.on_devices({})
        adapter = await self.leased()
        await adapter.call("lease.close")
        await asyncio.sleep(0.05)
        self.config.write_text(config(idleScreen=None))
        self.owner.load()
        await asyncio.wait_for(self.owner.settle(), 1)

    async def lease_ends_unplugged(self) -> dict[str, Any]:
        adapter = await self.leased()
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        await self.until(lambda: self.status()["findings"] != [])
        return self.status()

    async def phone_comes_back(self) -> None:
        self.phone.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()

    async def test_a_bad_reload_is_in_the_status_while_a_drain_waits(self):
        before = await self.lease_ends_unplugged()
        self.config.write_text("{")
        self.assertFalse(self.owner.load())
        status = self.status()
        self.assertIn(str(self.config), status.pop("configError", ""))
        self.assertEqual(status, before)
        await self.phone_comes_back()

    async def test_a_good_reload_clears_the_error_while_a_drain_waits(self):
        self.config.write_text("{")
        self.assertFalse(self.owner.load())
        before = await self.lease_ends_unplugged()
        self.assertIn(str(self.config), before.pop("configError"))
        self.config.write_text(config(leaseTimeout=7))
        self.assertTrue(self.owner.load())
        self.assertEqual(self.status(), before)
        await self.phone_comes_back()


class Order(OnePhone):
    async def test_a_lease_waits_while_reconcile_runs(self):
        self.reconciling.clear()
        self.owner.request_all("interval")
        adapter = await self.adapter()
        self.assertIn("0", await self.error(adapter, "lease.open", wait=0))
        opened = self.start(adapter, "lease.open", wait=5)
        await asyncio.sleep(0.1)
        self.assertFalse(opened.done())
        self.reconciling.set()
        self.assertTrue((await opened)["ok"])

    async def test_wait_ready_answers_after_the_run_logs_and_records_its_end(self):
        self.owner.ran.clear()
        self.reconciling.clear()
        self.owner.request_all("interval")
        adapter = await self.adapter()
        ready = self.start(adapter, "device.wait_ready")
        await self.logged("reconcile")
        ended = self.stderr.getvalue().count("run ended")
        records = len(self.recorded.records("run"))
        self.reconciling.set()
        self.assertTrue((await asyncio.wait_for(ready, 5))["ok"])
        self.assertEqual(self.stderr.getvalue().count("run ended"), ended + 1)
        runs = self.recorded.records("run")[records:]
        self.assertEqual([r["event"] for r in runs], ["end"])

    async def test_reconcile_waits_for_the_lease_and_runs_once_after_it(self):
        adapter = await self.leased()
        self.owner.request_all("interval")
        self.owner.request_all("interval")
        await self.stays()
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "reconcile"])

    async def test_an_adapter_that_leases_again_at_once_lets_reconcile_run(self):
        adapter = await self.leased()
        self.owner.request_all("interval")
        await adapter.call("lease.close")
        await adapter.call("lease.open")
        self.assertEqual(self.phone.log, ["home", "reconcile"])

    async def test_a_lease_not_granted_in_time_does_not_keep_the_turn(self):
        holder = await self.leased()
        waiting = await self.adapter()
        await self.error(waiting, "lease.open", wait=0)
        await holder.call("lease.close")
        self.owner.request_all("interval")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "reconcile"])
        await waiting.call("lease.open")

    async def test_a_lit_panel_asks_once_during_a_lease(self):
        self.config.write_text(config(panel="off"))
        self.owner.load()
        checks = []
        self.owner.panel_lit = lambda name: checks.append(name) is None
        adapter = await self.leased()
        await self.owner.check_panels()
        await self.owner.check_panels()
        self.assertEqual(checks, ["phone"])
        await self.stays()
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "reconcile"])


class End(OnePhone):
    async def test_a_lease_without_an_op_starts_no_server(self):
        adapter = await self.leased()
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home"])

    async def test_the_first_op_starts_the_server_and_the_end_stops_it(self):
        adapter = await self.leased()
        for method in ("tap", "type"):
            answer = await adapter.call(
                "test.call", method=method, params=[1], timeout=5
            )
            self.assertEqual(answer, [1])
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "tap", "type", "stop", "home"])

    async def test_no_idle_screen_presses_nothing(self):
        self.config.write_text(config(idleScreen=None))
        self.owner.load()
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "tap", "stop"])

    async def test_a_lease_past_its_timeout_ends_and_says_so(self):
        adapter = await self.leased(timeout=1)
        started = time.monotonic()
        await self.logged("home")
        self.assertGreater(time.monotonic() - started, 0.9)
        self.assertIn(
            "timed out",
            await self.error(adapter, "test.call", method="tap", timeout=5),
        )
        self.assertIn("timed out", await self.error(adapter, "lease.close"))
        await adapter.call("lease.open")

    async def test_an_old_timeout_does_not_end_the_next_lease(self):
        adapter = await self.leased(timeout=1)
        await adapter.call("lease.close")
        await adapter.call("lease.open")
        await asyncio.sleep(1.2)
        await adapter.call("test.call", method="tap", timeout=5)

    async def test_a_closed_connection_ends_its_lease(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        await adapter.close()
        await self.logged("start", "tap", "stop", "home")
        await self.leased()

    async def test_a_request_that_waits_when_its_connection_closes_gets_no_lease(self):
        holder = await self.leased()
        waiting = await self.adapter()
        self.start(waiting, "lease.open")
        await asyncio.sleep(0.05)
        await waiting.close()
        await asyncio.sleep(0.05)
        await holder.call("lease.close")
        self.owner.request_all("interval")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "reconcile"])

    async def test_a_connection_that_breaks_its_handler_gets_no_lease(self):
        holder = await self.leased()
        waiting = await self.adapter()
        self.start(waiting, "lease.open")
        await asyncio.sleep(0.05)
        with mock.patch("puppetroid.socket._fault", side_effect=RuntimeError):
            waiting.writer.write(b"{}\n")
            await asyncio.sleep(0.2)
        await holder.call("lease.close")
        self.owner.request_all("interval")
        await asyncio.wait_for(self.owner.settle(), 5)
        self.assertEqual(self.phone.log, ["home", "reconcile"])

    async def test_a_log_that_cannot_be_written_holds_nothing(self):
        broken = mock.Mock()
        broken.write.side_effect = BrokenPipeError
        with mock.patch("sys.stderr", broken):
            adapter = await self.leased(timeout=1)
            await self.logged("home")
            await adapter.call("lease.open")
            await adapter.call("lease.close")
            await self.logged("home", "home")

    async def test_a_lease_that_did_nothing_waits_for_no_phone(self):
        self.config.write_text(config(idleScreen=None))
        self.phone.plugged = False
        owner = Owner(
            self.config,
            self.state,
            run=self.run_device,
            server=lambda name: self.phone,
            boot=lambda name: self.phone.boot(),
            uid_of=self.users.uid_of,
        )
        owner.load()
        lease = Lease("phone", TEST, 5)
        await owner.open_lease(lease, 0)
        owner.close_lease(lease)
        await asyncio.wait_for(owner.settle(), 1)

    async def test_an_op_past_the_timeout_is_not_sent_before_the_timer_runs(self):
        lease = Lease("phone", TEST, 1)
        await self.owner.open_lease(lease, 0)
        await self.owner.op(lease, calls("tap"))
        late = asyncio.create_task(self.owner.op(lease, calls("type")))
        await asyncio.sleep(0)
        threading.Event().wait(1.1)
        with self.assertRaisesRegex(LeaseError, "timed out"):
            await late
        await self.owner.settle()
        self.assertNotIn("type", self.phone.log)

    async def test_an_ended_lease_is_not_kept_until_its_timeout(self):
        lease = Lease("phone", TEST, 60)
        await self.owner.open_lease(lease, 0)
        self.owner.close_lease(lease)
        await self.owner.settle()
        kept = weakref.ref(lease)
        del lease
        gc.collect()
        self.assertIsNone(kept())


class Drain(OnePhone):
    async def test_the_end_waits_for_a_running_op(self):
        for end in ("close", "disconnect", "timeout"):
            with self.subTest(end=end):
                self.phone.log.clear()
                self.phone.hold("swipe")
                adapter = await self.leased(timeout=1)
                swipe = self.start(adapter, "test.call", method="swipe", timeout=5)
                await self.logged("start", "swipe")
                self.owner.request_all("interval")
                if end == "close":
                    await adapter.call("lease.close")
                elif end == "disconnect":
                    await adapter.close()
                else:
                    await asyncio.sleep(1)
                await self.stays("start", "swipe")
                self.phone.release()
                if end != "disconnect":
                    self.assertTrue((await swipe)["ok"])
                await self.owner.settle()
                self.assertEqual(
                    self.phone.log,
                    ["start", "swipe", "swipe ended", "stop", "home", "reconcile"],
                )

    async def test_ops_of_one_lease_run_one_at_a_time_and_none_after_the_end(self):
        self.phone.hold("swipe")
        adapter = await self.leased()
        self.start(adapter, "test.call", method="swipe", timeout=5)
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start", "swipe")
        await adapter.call("lease.close")
        await self.stays("start", "swipe")
        self.phone.release()
        self.assertFalse((await tap)["ok"])
        await self.owner.settle()
        self.assertNotIn("tap", self.phone.log)

    async def test_an_op_whose_lease_ends_while_the_server_starts_is_not_sent(self):
        self.phone.hold("start")
        adapter = await self.leased()
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start")
        await adapter.call("lease.close")
        self.phone.release()
        self.assertFalse((await tap)["ok"])
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "start ended", "stop", "home"])

    async def test_an_op_whose_lease_ends_before_the_server_starts_starts_none(self):
        self.phone.fails = {"swipe"}
        adapter = await self.leased()
        await self.error(adapter, "test.call", method="swipe", timeout=5)
        self.phone.hold("stop")
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start", "swipe", "stop")
        await adapter.call("lease.close")
        self.phone.release()
        self.assertFalse((await tap)["ok"])
        await self.owner.settle()
        self.assertEqual(self.phone.log[2:], ["stop", "stop ended", "home"])

    async def test_a_restore_that_a_reconnect_broke_is_tried_again(self):
        def home(name: str) -> None:
            self.phone.restore()
            if self.phone.log.count("home") == 1:
                self.loop.call_soon_threadsafe(self.owner.on_devices, {})
                self.loop.call_soon_threadsafe(self.owner.on_devices, PLUGGED)
                time.sleep(0.05)
                raise CommandFailed("device offline")

        self.loop = asyncio.get_running_loop()
        self.owner.home = home
        adapter = await self.leased()
        await adapter.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "stop", "home", "reconcile"])

    async def test_a_reconnect_during_the_restore_restores_again(self):
        self.phone.hold("home")
        adapter = await self.leased()
        await adapter.call("lease.close")
        await self.logged("home")
        self.owner.on_devices({})
        self.phone.release()
        await self.until(lambda: "home ended" in self.phone.log)
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()
        self.assertEqual(
            self.phone.log, ["home", "home ended", "stop", "home", "reconcile"]
        )

    async def test_status_says_that_a_phone_that_never_ran_is_gone(self):
        self.owner.ran.clear()
        (self.state / "phone" / "status.json").unlink()
        adapter = await self.leased()
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        await self.until((self.state / "phone" / "status.json").exists)
        [finding] = self.status()["findings"]
        self.assertEqual(finding["reason"], "DEVICE_GONE")
        self.phone.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()

    async def test_a_phone_without_a_serial_does_not_keep_the_turn(self):
        def home(name: str) -> None:
            raise PhoneGone(name, Finding("", Reason.NO_SERIAL))

        self.owner.home = home
        adapter = await self.leased()
        await adapter.call("lease.close")
        await asyncio.wait_for(self.owner.settle(), 1)

    async def test_a_status_that_cannot_be_written_does_not_skip_the_restore(self):
        adapter = await self.leased()
        self.phone.plugged = False
        self.owner.on_devices({})
        with mock.patch.object(owner_module, "write_status", side_effect=OSError):
            await adapter.call("lease.close")
            await asyncio.sleep(0.05)
        self.phone.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["stop", "home", "reconcile"])

    async def test_an_unplugged_phone_is_restored_before_anyone_else_writes(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        self.owner.request_all("interval")
        await self.stays("start", "tap")
        self.phone.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "tap", "stop", "home", "reconcile"])

    async def test_status_says_that_the_phone_is_gone_while_a_lease_ends(self):
        adapter = await self.leased()
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        await self.until(lambda: self.status()["findings"] != [])
        [finding] = self.status()["findings"]
        self.assertEqual((finding["path"], finding["reason"]), ("", "DEVICE_GONE"))
        self.phone.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.owner.settle()
        self.assertEqual(self.status()["findings"], [])

    async def test_a_phone_that_goes_before_the_owner_hears_of_it_is_restored(self):
        adapter = await self.leased()
        self.phone.plugged = False
        await adapter.call("lease.close")
        self.owner.request_all("interval")
        await self.stays()
        self.phone.plugged = True
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["home", "reconcile"])

    async def test_an_unplugged_phone_that_left_the_config_holds_nothing(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        self.config.write_text(json.dumps({"version": 1}))
        self.owner.load()
        await asyncio.wait_for(self.owner.settle(), 5)
        self.assertEqual(self.phone.log, ["start", "tap"])
        self.config.write_text(config())
        self.owner.load()
        self.phone.plugged = True
        self.owner.request_all("reload")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "tap", "stop", "reconcile"])

    async def test_a_restore_that_fails_is_logged_and_gives_the_turn_back(self):
        self.phone.fails = {"home"}
        adapter = await self.leased()
        await adapter.call("lease.close")
        await adapter.call("lease.open")
        self.assertIn("home failed", self.stderr.getvalue())


class SeveralCalls(OnePhone):
    async def test_the_calls_of_one_op_run_before_the_next_op(self):
        lease = Lease("phone", TEST, 5)
        await self.owner.open_lease(lease, 0)
        self.phone.hold("read")
        first = asyncio.create_task(self.owner.op(lease, calls("read", "tap")))
        await self.logged("start", "read")
        second = asyncio.create_task(self.owner.op(lease, calls("type")))
        await self.stays("start", "read")
        self.phone.release()
        await asyncio.gather(first, second)
        self.assertEqual(self.phone.log, ["start", "read", "read ended", "tap", "type"])

    async def test_a_write_with_an_unknown_outcome_stops_the_server_before_the_next_op(
        self,
    ):
        lease = Lease("phone", TEST, 5)
        await self.owner.open_lease(lease, 0)
        self.phone.fails = {"click"}
        outcome, _ = await self.owner.op(
            lease, lambda server: phone.tap(server.call, Point(1, 2), False)
        )
        self.assertEqual(outcome, Unknown())
        await self.owner.op(lease, calls("tap"))
        self.assertEqual(self.phone.log, ["start", "click", "stop", "start", "tap"])


class Unconfirmed(OnePhone):
    async def test_an_abandoned_op_stops_the_server_before_the_next_op(self):
        adapter = await self.leased()
        self.phone.fails = {"swipe"}
        await self.error(adapter, "test.call", method="swipe", timeout=5)
        await adapter.call("test.call", method="tap", timeout=5)
        self.assertEqual(self.phone.log, ["start", "swipe", "stop", "start", "tap"])

    async def test_an_op_that_breaks_stops_the_server_before_the_next_op(self):
        lease = Lease("phone", TEST, 5)
        await self.owner.open_lease(lease, 0)
        self.phone.breaks = {"swipe"}
        with self.assertRaises(RuntimeError):
            await self.owner.op(lease, calls("swipe"))
        await self.owner.op(lease, calls("tap"))
        self.assertEqual(self.phone.log, ["start", "swipe", "stop", "start", "tap"])

    async def test_a_reconnect_between_ops_starts_a_new_server(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        await adapter.call("test.call", method="type", timeout=5)
        self.assertEqual(self.phone.log, ["start", "tap", "stop", "start", "type"])

    async def test_a_reconnect_during_an_op_starts_a_new_server(self):
        self.phone.hold("tap")
        adapter = await self.leased()
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start", "tap")
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        await adapter.call("test.call", method="type", timeout=5)
        self.assertEqual(self.phone.log[3:], ["stop", "start", "type"])

    async def test_a_reconnect_while_the_server_starts_starts_it_again(self):
        self.phone.hold("start")
        adapter = await self.leased()
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start")
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        self.phone.release()
        self.assertTrue((await tap)["ok"])
        self.assertEqual(
            self.phone.log, ["start", "start ended", "stop", "start", "tap"]
        )

    async def test_a_reconnect_during_the_stop_stops_again_before_the_next_write(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.hold("stop")
        await adapter.call("lease.close")
        await self.logged("start", "tap", "stop")
        self.owner.on_devices({})
        self.owner.on_devices(PLUGGED)
        self.phone.release()
        await self.owner.settle()
        self.assertEqual(
            self.phone.log[2:], ["stop", "stop ended", "stop", "home", "reconcile"]
        )

    async def test_an_error_answer_keeps_the_server(self):
        adapter = await self.leased()
        self.phone.answers_error = {"tap"}
        self.assertIn(
            "not found", await self.error(adapter, "test.call", method="tap", timeout=5)
        )
        await adapter.call("test.call", method="type", timeout=5)
        self.assertEqual(self.phone.log, ["start", "tap", "type"])

    async def test_an_abandoned_op_lets_nobody_write_until_the_stop_is_confirmed(self):
        adapter = await self.leased()
        self.phone.fails = {"swipe", "stop"}
        await self.error(adapter, "test.call", method="swipe", timeout=5)
        await self.error(adapter, "test.call", method="tap", timeout=5)
        await adapter.call("lease.close")
        self.owner.request_all("interval")
        await self.owner.settle()
        self.assertEqual(self.phone.log, ["start", "swipe"])
        self.assertEqual(self.status()["findings"][0]["reason"], "COMMAND_FAILED")
        await adapter.call("lease.open")
        await self.error(adapter, "test.call", method="tap", timeout=5)
        self.assertEqual(self.phone.log, ["start", "swipe"])
        self.phone.fails = set()
        await adapter.call("test.call", method="tap", timeout=5)
        self.assertEqual(self.phone.log, ["start", "swipe", "stop", "start", "tap"])

    async def test_a_server_that_outlived_its_lease_takes_no_op_of_the_next(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.fails = {"stop"}
        await adapter.call("lease.close")
        await adapter.call("lease.open")
        self.phone.fails = set()
        await adapter.call("test.call", method="tap", timeout=5)
        self.assertEqual(self.phone.log, ["start", "tap", "stop", "start", "tap"])

    async def test_a_server_that_did_not_start_is_stopped_before_the_next(self):
        adapter = await self.leased()
        self.phone.fails = {"start"}
        await self.error(adapter, "test.call", method="tap", timeout=5)
        self.phone.fails = set()
        await adapter.call("test.call", method="tap", timeout=5)
        self.assertEqual(self.phone.log, ["stop", "start", "tap"])


class Status(OnePhone):
    async def test_a_status_that_cannot_be_written_still_tells_who_waits(self):
        self.owner.ran.clear()
        adapter = await self.adapter()
        ready = self.start(adapter, "device.wait_ready")
        await asyncio.sleep(0.05)
        with mock.patch.object(owner_module, "write_status", side_effect=OSError):
            self.owner.request_all("interval")
            self.assertTrue((await asyncio.wait_for(ready, 2))["ok"])


class OwnerStart(OnePhone):
    def other_owner(self) -> Owner:
        owner = Owner(
            self.config,
            self.state,
            run=self.run_device,
            server=lambda name: self.phone,
            home=lambda name: self.phone.restore(),
            boot=lambda name: self.phone.boot(),
            uid_of=self.users.uid_of,
        )
        owner.load()
        return owner

    async def test_the_first_run_stops_what_an_earlier_owner_left(self):
        owner = self.other_owner()
        for _ in range(2):
            owner.request_all("interval")
            await owner.settle()
        self.assertEqual(self.phone.log, ["stop", "reconcile", "reconcile"])

    async def test_a_run_that_cannot_confirm_the_stop_writes_nothing(self):
        self.phone.fails = {"stop"}
        owner = self.other_owner()
        owner.request_all("interval")
        await owner.settle()
        self.assertEqual(self.phone.log, [])
        self.assertEqual(self.status()["findings"][0]["reason"], "COMMAND_FAILED")
        self.phone.fails = set()
        owner.request_all("interval")
        await owner.settle()
        self.assertEqual(self.phone.log, ["stop", "reconcile"])
        self.assertEqual(self.status()["findings"], [])

    async def test_a_phone_that_is_gone_is_reported_as_gone(self):
        self.phone.plugged = False
        owner = self.other_owner()
        owner.request_all("interval")
        await owner.settle()
        self.assertEqual(self.phone.log, [])
        self.assertEqual(self.status()["findings"][0]["reason"], "DEVICE_GONE")


class OwnerStopping(OnePhone):
    async def stop_and_release(self) -> None:
        stopping = asyncio.create_task(self.owner.stop())
        await asyncio.sleep(0.05)
        self.phone.release()
        await stopping

    async def test_an_op_that_waits_for_the_server_is_not_sent(self):
        self.phone.hold("start")
        adapter = await self.leased()
        tap = self.start(adapter, "test.call", method="tap", timeout=5)
        await self.logged("start")
        await self.stop_and_release()
        self.assertFalse((await tap)["ok"])
        self.assertNotIn("tap", self.phone.log)

    async def test_an_op_that_finds_no_server_sends_the_phone_nothing(self):
        adapter = await self.leased()
        turn = self.owner.turns["phone"]
        turn.server_stopped(turn.connection)
        assert isinstance(turn.user, Lease)
        async with turn.user.ops:
            tap = self.start(adapter, "test.call", method="tap", timeout=5)
            await asyncio.sleep(0.05)
            stopping = asyncio.create_task(self.owner.stop())
            await asyncio.sleep(0.05)
        self.assertEqual((await tap)["error"], "the owner is stopping")
        await asyncio.wait_for(stopping, 2)
        self.assertEqual(self.phone.log, [])

    async def test_a_drain_that_waits_for_the_stop_presses_nothing(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.hold("stop")
        await adapter.call("lease.close")
        await self.logged("start", "tap", "stop")
        await self.stop_and_release()
        await self.owner.settle()
        self.assertNotIn("home", self.phone.log)

    async def test_a_lease_leaves_no_server_behind_and_presses_nothing(self):
        for closes in (False, True):
            with self.subTest(closes=closes):
                await self.asyncSetUp()
                adapter = await self.leased()
                self.phone.hold("tap")
                tap = self.start(adapter, "test.call", method="tap", timeout=5)
                await self.logged("start", "tap")
                if closes:
                    await adapter.call("lease.close")
                await asyncio.wait_for(self.owner.stop(), 2)
                self.assertEqual((await tap)["error"], "the owner is stopping")
                self.assertEqual(self.phone.log[2:], ["tap ended", "stop"])

    async def test_it_waits_for_a_stop_of_the_server_that_began(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.hold("stop")
        stopping = asyncio.create_task(self.owner.stop())
        await asyncio.sleep(0.1)
        self.assertFalse(stopping.done())
        self.phone.release()
        await stopping
        self.assertEqual(self.phone.log, ["start", "tap", "stop", "stop ended"])

    async def test_a_phone_that_is_away_does_not_hold_it_up(self):
        adapter = await self.leased()
        await adapter.call("test.call", method="tap", timeout=5)
        self.phone.plugged = False
        self.owner.on_devices({})
        await adapter.call("lease.close")
        await self.until(lambda: self.status()["findings"] != [])
        await asyncio.sleep(0.05)
        await asyncio.wait_for(self.owner.stop(), 2)
        self.assertFalse(self.owner.turns["phone"].running.locked())
        await asyncio.wait_for(self.owner.settle(), 2)
        self.assertEqual(self.phone.log, ["start", "tap"])

    async def test_it_waits_no_longer_than_a_limit_for_what_does_not_end(self):
        self.enterContext(mock.patch.object(owner_module, "STOP_WAIT", 0.1))
        self.phone.booted.clear()
        self.owner.request_all("interval")
        running = self.owner.turns["phone"].running
        await self.until(running.locked)
        await asyncio.wait_for(self.owner.stop(), 2)
        self.assertTrue(running.locked())
        self.phone.booted.set()
        await self.owner.settle()
        self.assertNotIn("reconcile", self.phone.log)

    async def test_a_run_that_waits_for_the_stop_does_not_start(self):
        self.owner.turns["phone"].server_may_run()
        self.phone.hold("stop")
        self.owner.request_all("interval")
        await self.logged("stop")
        before = self.status()
        await self.stop_and_release()
        await self.owner.settle()
        self.assertNotIn("reconcile", self.phone.log)
        self.assertEqual(self.status(), before)


class OwnerStop(unittest.TestCase):
    def test_an_owner_that_stops_during_a_lease_writes_nothing_more(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "config.json").write_text(config())
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.enterContext(mock.patch.dict(socket_module.OPS, {"test.call": call}))
        self.enterContext(mock.patch.dict(contract.PEERS, {"test.call": ADAPTER}))
        users = Users("test")
        self.enterContext(mock.patch.object(socket_module, "peer_uid", users.peer_uid))
        phone = FakeServer("phone")

        async def serve() -> None:
            owner = Owner(
                root / "config.json",
                root / "state",
                server=lambda name: phone,
                home=lambda name: phone.restore(),
                boot=lambda name: phone.boot(),
                uid_of=users.uid_of,
            )
            owner.load()
            await listen(owner, root / "owner.sock")
            adapter = await Adapter.connect(root / "owner.sock", "test")
            await adapter.call("lease.open")
            await owner.stop()
            response = await adapter.request(
                "test.call", method="tap", params=[], timeout=5
            )
            self.assertFalse(response["ok"])
            await adapter.call("lease.close")
            owner.request_all("interval")
            await owner.settle()

        asyncio.run(serve())
        self.assertEqual(phone.log, [])


if __name__ == "__main__":
    unittest.main()
