import asyncio
import contextlib
import hashlib
import io
import json
import subprocess
import tempfile
import threading
import unittest
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, Users
from fakepicture import front, shot
from fakescreen import DUMP, PACKAGE
from fakeserver import FakeServer
from recorded import Recorded
from test_screen_apps_owner import NOTES, OTHER, OUTSIDE, ROW, SETTINGS, SHOP

from puppetroid import socket as socket_module
from puppetroid.audit import Arg
from puppetroid.model import Desired
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import ClientConnection, listen

SERIALS = {"phone": "TESTSERIAL01", "tablet": "TESTSERIAL02"}
POWERS = ("take", "shell", "configure", "audit", "services")
ALL = {"apps": "all", "capture": "all", **dict.fromkeys(POWERS, True)}
BACK = {"key": "back"}
REFUSED = {
    "ok": False,
    "error": "no client has this token",
    "reason": "unknown_token",
}


def token(name: str) -> str:
    return f"canary-token-of-{name}"


def client(name: str, **given: Any) -> dict[str, Any]:
    digest = hashlib.sha256(token(name).encode()).hexdigest()
    return {"tokenHash": f"sha256:{digest}", "device": "phone", "apps": []} | given


CLIENTS = {
    "alice": client("alice", **ALL),
    "bob": client("bob", device="tablet", **ALL),
    "agent": client("agent", apps=[PACKAGE]),
    "looker": client("looker", apps="all", readOnly=True),
    "idler": client("idler"),
}
CONFIG: dict[str, Any] = {
    "version": 1,
    "devices": {"phone": {"holdIdle": 30}, "tablet": {"holdIdle": 30}},
    "adapters": {
        "test": {"device": "phone", "user": "test", "requires": {"screen": True}}
    },
    "operators": ["operator"],
    "door": "door",
    "clients": CLIENTS,
}


class Doored(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config.json"
        self.config.write_text(json.dumps(CONFIG))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {f"serial-{name}": s for name, s in SERIALS.items()})
        self.users = Users("test", "operator", "door")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.phones = {name: FakeServer(name) for name in SERIALS}
        self.phone = self.phones["phone"]
        for phone in self.phones.values():
            phone.answers = {
                DUMP: NOTES,
                "click": True,
                "pressKeyCode": True,
                "waitForWindowUpdate": False,
                "capture": shot(),
                "front": front(),
                "deviceInfo": {"currentPackageName": PACKAGE},
            }
        self.recorded = Recorded()
        self.written = self.recorded.to_real_sinks(self)
        self.reconciling = threading.Event()
        self.reconciling.set()
        self.ran: list[tuple[str, str]] = []
        self.owner = Owner(
            self.config,
            root / "state",
            run=self.run_device,
            server=self.phones.__getitem__,
            launch=lambda name, package: self.phones[name].launch(package),
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
            shell=self.shell,
        )
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.service = root / "owner.sock"
        self.door = root / "client.sock"
        for path, kind in (
            (self.service, socket_module.Connection),
            (self.door, ClientConnection),
        ):
            server = await listen(self.owner, path, kind)
            self.addAsyncCleanup(server.wait_closed)
            self.addCleanup(server.close)
        self.addCleanup(self.reconciling.set)
        self.owner.on_devices(dict.fromkeys(SERIALS.values(), "device"))
        await self.owner.settle()
        self.ran.clear()
        for phone in self.phones.values():
            phone.log.clear()

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.ran.append((name, "reconcile"))
        self.reconciling.wait(5)
        return Outcome([])

    def shell(
        self, name: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((name, "shell"))
        return subprocess.CompletedProcess(argv, 0, f"said by {name}\n", "")

    def declare(self, **clients: dict[str, Any]) -> None:
        self.config.write_text(json.dumps(CONFIG | {"clients": clients}))
        self.assertTrue(self.owner.load(), self.owner.config_error)

    async def knock(self, user: str = "door") -> Adapter:
        self.users.connect_as(user)
        connection = await Adapter.connect(self.door)
        self.addAsyncCleanup(connection.close)
        return connection

    async def come(self, name: str) -> Adapter:
        connection = await self.knock()
        await connection.call("hello", token=token(name), protocol=2)
        return connection

    async def ask(self, name: str, op: str, **args: Any) -> dict[str, Any]:
        connection = await self.come(name)
        response = await asyncio.wait_for(connection.request(op, **args), 5)
        await connection.close()
        return response

    async def get(self, name: str, op: str, **args: Any) -> Any:
        response = await self.ask(name, op, **args)
        self.assertTrue(response["ok"], response)
        return response["result"]

    async def adapter(self) -> Adapter:
        self.users.connect_as("test")
        adapter = await Adapter.connect(self.service, "test")
        self.addAsyncCleanup(adapter.close)
        return adapter

    async def operator(self) -> Adapter:
        self.users.connect_as("operator")
        operator = await Adapter.connect(self.service)
        self.addAsyncCleanup(operator.close)
        return operator

    def start(
        self, connection: Adapter, op: str, **args: Any
    ) -> asyncio.Task[dict[str, Any]]:
        task = asyncio.create_task(connection.request(op, **args))
        self.addCleanup(task.cancel)
        return task

    async def until(self, condition: Callable[[], bool]) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    async def busy(self) -> None:
        self.reconciling.clear()
        self.owner.request("phone", "interval")
        await self.until(lambda: bool(self.ran))
        self.ran.clear()

    async def free(self) -> None:
        self.reconciling.set()
        await self.owner.settle()

    def touched(self, name: str = "phone") -> list[str]:
        return [step for step in self.phones[name].log if step not in ("start", "stop")]

    def ops(self, op: str) -> list[dict[str, Any]]:
        return [r for r in self.recorded.records() if r.get("op") == op]


class Token(Doored):
    async def test_a_token_gives_its_client_its_phone_and_its_rights(self):
        for name, device in (("alice", "phone"), ("bob", "tablet")):
            with self.subTest(name=name):
                connection = await self.knock()
                self.assertEqual(
                    await connection.call("hello", token=token(name), protocol=2),
                    {"device": device, "protocol": 2},
                )
                self.assertTrue((await connection.call("screen.read"))["nodes"])
                self.assertIn(DUMP, self.touched(device))
                record = self.ops("screen.read")[-1]
                self.assertEqual(
                    (record["peer"], record["device"]), (f"client:{name}", device)
                )

    async def test_a_missing_a_wrong_and_a_revoked_token_open_nothing(self):
        self.declare(alice=CLIENTS["alice"])
        for given in (
            {},
            {"token": token("nobody")},
            {"token": CLIENTS["alice"]["tokenHash"]},
            {"token": token("agent")},
            {"token": ""},
            {"token": 7},
            {"adapter": "test"},
        ):
            with self.subTest(given=given):
                connection = await self.knock()
                refused = await connection.request("hello", protocol=2, **given)
                self.assertFalse(refused["ok"])
                if given.get("token", 7) != 7:
                    self.assertEqual(refused, REFUSED)
                self.assertEqual(
                    await connection.request("screen.read"),
                    {"ok": False, "error": "this op needs hello first"},
                )
        self.assertEqual(self.touched(), [])

    async def test_hello_of_another_protocol_is_refused(self):
        connection = await self.knock()
        refused = await connection.request("hello", token=token("alice"), protocol=3)
        self.assertEqual(
            refused["error"], "protocol 3 is not known, the owner speaks 2"
        )

    async def test_only_the_user_of_the_door_is_served(self):
        self.users.uids["root"] = 0
        for user in ("root", "operator", "test"):
            with self.subTest(user=user):
                self.users.connect_as(user)
                reader, writer = await asyncio.open_unix_connection(self.door)
                self.addCleanup(writer.close)
                self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")

    async def test_the_user_of_the_door_opens_no_service_socket(self):
        self.users.connect_as("door")
        reader, writer = await asyncio.open_unix_connection(self.service)
        self.addCleanup(writer.close)
        self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")

    async def test_the_user_of_the_door_is_nobody_else(self):
        for taken in (
            {"adapters": {"a": {"device": "phone", "user": "door"}}},
            {"operators": ["door"]},
            {"door": "ghost"},
        ):
            with self.subTest(taken=taken):
                self.config.write_text(json.dumps(CONFIG | taken))
                self.assertFalse(self.owner.load())
                self.assertIn("door", str(self.owner.config_error))

    async def test_a_token_is_in_no_record_no_file_no_journal_and_no_log(self):
        for name, op, args in (
            ("alice", "screen.read", {}),
            ("alice", "device.shell", {"argv": ["id"]}),
            ("idler", "screen.read", {}),
        ):
            await self.ask(name, op, **args)
        connection = await self.knock()
        refused = await connection.request("hello", token=token("nobody"), protocol=2)
        self.assertNotIn("canary", json.dumps(refused))
        adapter = await self.adapter()
        await adapter.request("hello", token=token("alice"), protocol=2)
        self.recorded.audit.flush(0)
        kept = self.written()
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        for path in ledger.directory.rglob("*"):
            kept += path.read_bytes() if path.is_file() else b""
        self.assertIn(b'"client:alice"', kept)
        self.assertNotIn(b"canary", kept)
        self.assertNotIn("canary", self.stderr.getvalue())
        self.assertIs(
            Arg(socket_module.OWNER["ops"]["hello"]["args"]["token"]["audit"]),
            Arg.SECRET,
        )

    async def test_requests_without_a_client_are_counted_and_not_recorded(self):
        before = len(self.recorded.lines)
        connection = await self.knock()
        for _ in range(20):
            await connection.request("hello", token=token("nobody"), protocol=2)
        await connection.request("screen.read")
        connection.connection._writer.write(b"no JSON\n")
        await self.until(
            lambda: (
                (refused := self.recorded.audit.refused) is not None
                and refused.count == 22
            )
        )
        self.assertEqual(len(self.recorded.lines), before)
        self.recorded.audit.flush(0)
        [record] = self.recorded.records()[before:]
        self.assertEqual((record["kind"], record["count"]), ("refused", 22))

    async def test_a_malformed_line_is_answered_and_ends_no_connection(self):
        self.users.connect_as("door")
        reader, writer = await asyncio.open_unix_connection(self.door)
        self.addCleanup(writer.close)
        greeting: dict[str, Any] = {
            "id": 2,
            "op": "hello",
            "args": {"token": token("alice")},
        }
        greeting["args"]["protocol"] = 2
        for line, error in (
            (b"[" * 100000, "not a JSON object"),
            (b'{"a":' * 35000 + b"1" + b"}" * 35000, "the request is nested too deep"),
            (b'{"op": ["hello"]}', "op is not a string"),
        ):
            with self.subTest(error=error):
                writer.write(line + b"\n")
                answer = await asyncio.wait_for(reader.readline(), 2)
                self.assertEqual(
                    json.loads(answer), {"id": None, "ok": False, "error": error}
                )
        refused = self.recorded.audit.refused
        self.assertEqual(None if refused is None else refused.count, 3)
        writer.write(json.dumps(greeting).encode() + b"\n")
        self.assertTrue(json.loads(await reader.readline())["ok"])


class Rights(Doored):
    async def test_a_client_without_the_right_reaches_no_phone(self):
        for name, op, args in (
            ("idler", "screen.read", {}),
            ("looker", "input.key", BACK | {"seen": 0}),
            ("looker", "app.start", {"package": PACKAGE, "seen": 0}),
            ("agent", "screen.capture", {}),
            ("agent", "device.shell", {"argv": ["id"]}),
            ("agent", "device.reconcile", {}),
            ("agent", "device.observe", {}),
            ("agent", "audit.find", {"value": "a"}),
            ("agent", "access.list", {}),
            ("alice", "lease.open", {}),
            ("alice", "sms.send", {"address": "1", "text": "a"}),
        ):
            with self.subTest(name=name, op=op):
                refused = await self.ask(name, op, **args)
                error = f"client '{name}' has no right to {op}"
                self.assertEqual(refused, {"ok": False, "error": error})
                record = self.ops(op)[-1]
                self.assertEqual(
                    (record["peer"], record["device"], record["result"]),
                    (f"client:{name}", "phone", f"error: {error}"),
                )
        self.assertEqual((self.touched(), self.ran), ([], []))

    async def test_a_client_with_a_list_sees_and_touches_its_apps_alone(self):
        read = await self.get("agent", "screen.read")
        seen = {"seen": read["version"]}
        self.assertIn(ROW["text"], [node["text"] for node in read["nodes"]])
        tapped = await self.get("agent", "input.tap", selector=ROW, **seen)
        self.assertEqual(tapped, {"outcome": "done"})
        self.phone.answers |= {
            DUMP: SETTINGS,
            "deviceInfo": {"currentPackageName": OTHER},
        }
        self.phone.log.clear()
        hidden = await self.get("agent", "screen.read")
        self.assertEqual(hidden, OUTSIDE | {"version": hidden["version"]})
        seen = {"seen": hidden["version"]}
        behind = await self.get("agent", "input.tap", selector=ROW, **seen)
        self.assertLessEqual(OUTSIDE.items(), behind.items())
        self.assertNotIn("click", self.touched())

    async def test_a_write_names_the_version_that_it_acts_on(self):
        refused = await self.ask("alice", "input.key", **BACK)
        self.assertEqual(
            refused["error"], "a client writes with seen, the version of a read"
        )
        self.assertEqual(self.touched(), [])

    async def test_each_power_runs_its_ops_on_the_phone_of_the_client(self):
        ran = await self.get("bob", "device.shell", argv=["id"])
        self.assertEqual(ran["stdout"], "said by tablet\n")
        planned = await self.get("bob", "device.reconcile")
        self.assertEqual(planned["device"], "tablet")
        self.assertEqual(self.ran, [("tablet", "shell"), ("tablet", "reconcile")])

    async def test_the_shell_of_a_client_passes_its_own_hold(self):
        await self.get("alice", "screen.read")
        ran = await asyncio.wait_for(self.get("alice", "device.shell", argv=["id"]), 2)
        self.assertEqual(ran["status"], 0)


class Revoked(Doored):
    async def closes(self, connection: Adapter) -> None:
        with self.assertRaises(ConnectionError):
            async with asyncio.timeout(2):
                await connection.connection.event()

    async def test_a_reload_without_the_client_closes_its_connections(self):
        gone, stays = await self.come("agent"), await self.come("alice")
        self.declare(alice=CLIENTS["alice"])
        await self.closes(gone)
        self.assertTrue((await stays.request("screen.read"))["ok"])

    async def test_another_token_or_another_phone_ends_the_connections_too(self):
        for change in (
            {"tokenHash": client("other")["tokenHash"]},
            {"device": "tablet"},
        ):
            with self.subTest(change=change):
                self.declare(**CLIENTS)
                connection = await self.come("agent")
                self.declare(agent=CLIENTS["agent"] | change)
                await self.closes(connection)

    async def test_an_op_that_waits_never_runs_after_a_revocation(self):
        for op, args in (
            ("screen.read", {}),
            ("input.key", BACK),
            ("device.shell", {"argv": ["id"]}),
        ):
            with self.subTest(op=op):
                self.declare(**CLIENTS)
                version = (await self.get("alice", "screen.read"))["version"]
                await self.get("alice", "screen.done")
                await self.owner.settle()
                self.phone.log.clear()
                self.ran.clear()
                await self.busy()
                seen = {"seen": version} if op == "input.key" else {}
                waiting = self.start(await self.come("alice"), op, **args, **seen)
                await asyncio.sleep(0.05)
                self.declare(agent=CLIENTS["agent"])
                await self.free()
                with self.assertRaises(ConnectionError):
                    await asyncio.wait_for(waiting, 2)
                self.assertEqual(
                    (self.touched(), [step for _, step in self.ran]), ([], [])
                )
                record = self.ops(op)[-1]
                self.assertEqual(
                    (record["peer"], record["device"]), ("client:alice", "phone")
                )
                self.assertIsNone(self.owner.turns["phone"].hold)

    async def test_an_op_that_waits_never_runs_after_its_right_is_gone(self):
        less = {"apps": [SHOP], "capture": []}
        for op, args, change in (
            ("screen.read", {}, {"apps": [], "capture": []}),
            ("screen.read", {}, less),
            ("input.key", BACK, {"readOnly": True}),
            ("screen.capture", {}, {"capture": []}),
            ("device.shell", {"argv": ["id"]}, {"shell": False}),
        ):
            with self.subTest(op=op, change=change):
                self.declare(**CLIENTS)
                version = (await self.get("alice", "screen.read"))["version"]
                await self.get("alice", "screen.done")
                await self.owner.settle()
                self.phone.log.clear()
                self.ran.clear()
                await self.busy()
                seen = {"seen": version} if op == "input.key" else {}
                waiting = self.start(await self.come("alice"), op, **args, **seen)
                await asyncio.sleep(0.05)
                self.declare(alice=CLIENTS["alice"] | change)
                await self.free()
                refused = await asyncio.wait_for(waiting, 2)
                self.assertEqual(
                    refused,
                    {
                        "ok": False,
                        "error": "the rights of client 'alice' changed while the op"
                        " waited, so ask again",
                    },
                )
                self.assertEqual(
                    (self.touched(), [step for _, step in self.ran]), ([], [])
                )

    async def test_a_client_that_lost_configure_gets_no_findings_of_its_run(self):
        await self.busy()
        waiting = self.start(await self.come("alice"), "device.reconcile")
        await asyncio.sleep(0.05)
        self.declare(alice=CLIENTS["alice"] | {"configure": False})
        await self.free()
        self.assertFalse((await asyncio.wait_for(waiting, 2))["ok"])

    async def test_a_change_of_another_client_lets_a_waiting_op_run(self):
        await self.busy()
        waiting = self.start(await self.come("alice"), "screen.read")
        await asyncio.sleep(0.05)
        self.declare(alice=CLIENTS["alice"])
        await self.free()
        self.assertTrue((await asyncio.wait_for(waiting, 2))["ok"])


class TwoPhones(Doored):
    async def test_a_token_runs_nothing_on_another_phone(self):
        for op, args in (
            ("screen.read", {}),
            ("input.key", BACK | {"seen": 0}),
            ("device.observe", {}),
            ("device.plan", {}),
            ("device.reconcile", {}),
            ("device.shell", {"argv": ["id"]}),
        ):
            with self.subTest(op=op):
                refused = await self.ask("alice", op, device="tablet", **args)
                self.assertEqual(
                    refused,
                    {"ok": False, "error": "client 'alice' works on phone only"},
                )
        self.assertEqual((self.touched("tablet"), self.ran), ([], []))

    async def test_a_token_reads_no_record_no_picture_and_no_output_of_another(self):
        for op, args, shown in (
            ("screen.read", {}, None),
            ("screen.capture", {}, "picture"),
            ("device.shell", {"argv": ["id"]}, "output"),
        ):
            await self.get("bob", op, **args)
            await self.get("bob", "screen.done")
            id = self.ops(op)[-1]["id"]
            with self.subTest(op=op):
                other = await self.come("alice")
                self.assertEqual(
                    await other.call("audit.content", record=id),
                    {"found": False, "why": "no record has this id"},
                )
                self.assertEqual(other.pending(), 0)
                own = await self.come("bob")
                held = await own.call("audit.content", record=id)
                self.assertTrue(held["found"])
                self.assertEqual((await own.event())["record"]["id"], id)
                if shown == "picture":
                    self.assertIn("picture", held)
                if shown == "output":
                    said = (await own.event())["output"]["stdout"]
                    self.assertEqual(said, "said by tablet\n")

    async def test_a_search_finds_the_records_of_its_phone_alone(self):
        for name in ("alice", "bob"):
            await self.get(name, "app.start", package=PACKAGE, **await self.seen(name))
            await self.get(name, "audit.find", value="a searched text")
        for name, device in (("alice", "phone"), ("bob", "tablet")):
            with self.subTest(name=name):
                connection = await self.come(name)
                found = await connection.call("audit.find", value="a searched text")
                lines = [
                    json.loads((await connection.event())["line"])
                    for _ in range(found["found"])
                ]
                self.assertTrue(lines)
                self.assertEqual({line["device"] for line in lines}, {device})

    async def seen(self, name: str) -> dict[str, int]:
        return {"seen": (await self.get(name, "screen.read"))["version"]}

    async def test_the_rights_that_a_client_sees_are_those_of_its_phone(self):
        listed = await self.get("bob", "access.list")
        self.assertEqual((listed["adapters"], list(listed["clients"])), ({}, ["bob"]))
        listed = await self.get("alice", "access.list")
        self.assertEqual(list(listed["adapters"]), ["test"])
        self.assertEqual(
            listed["clients"]["agent"],
            {
                "device": "phone",
                "screen": False,
                "apps": [PACKAGE],
                "capture": [],
                "readOnly": False,
                "powers": [],
            },
        )
        self.assertEqual(
            listed["clients"]["alice"],
            {
                "device": "phone",
                "screen": True,
                "apps": [],
                "capture": "all",
                "readOnly": False,
                "powers": sorted(POWERS),
            },
        )
        listed = await (await self.operator()).call("access.list")
        self.assertEqual(set(listed["clients"]), set(CLIENTS))


class Hold(Doored):
    def holds(self) -> list[tuple[Any, ...]]:
        return [
            (r["peer"], r["device"], r["event"], r.get("why"))
            for r in self.recorded.records("hold")
        ]

    async def waits(self, *tasks: asyncio.Task[Any]) -> None:
        await asyncio.sleep(0.1)
        self.assertFalse(any(task.done() for task in tasks))

    async def test_another_writer_waits_after_the_connection_that_read_is_closed(self):
        version = (await self.get("alice", "screen.read"))["version"]
        await self.until(lambda: not self.owner.client_connections)
        opens = self.start(await self.adapter(), "lease.open")
        other = self.start(await self.come("agent"), "screen.read")
        await self.waits(opens, other)
        tapped = await self.get("alice", "input.tap", selector=ROW, seen=version)
        self.assertEqual(tapped, {"outcome": "done"})
        await self.waits(opens, other)
        await self.get("alice", "screen.done")
        self.assertTrue((await asyncio.wait_for(opens, 2))["ok"])
        self.assertEqual(
            self.holds(),
            [
                ("client:alice", "phone", "began", None),
                ("client:alice", "phone", "ended", "done"),
            ],
        )

    async def test_the_hold_of_one_client_is_not_ended_by_another(self):
        await self.get("alice", "screen.read")
        opens = self.start(await self.adapter(), "lease.open")
        await self.get("agent", "screen.done")
        await self.get("bob", "screen.done")
        await self.waits(opens)

    async def test_the_end_of_its_time_lets_the_phone_go(self):
        devices = {"phone": {"holdIdle": 1}, "tablet": {}}
        self.config.write_text(json.dumps(CONFIG | {"devices": devices}))
        self.assertTrue(self.owner.load())
        await self.get("alice", "screen.read")
        opens = self.start(await self.adapter(), "lease.open")
        self.assertTrue((await asyncio.wait_for(opens, 3))["ok"])
        self.assertEqual(self.holds()[-1][3], "idle")

    async def test_it_ends_when_a_reload_takes_the_screen_from_its_client(self):
        for alice in ({}, {"alice": client("alice", shell=True)}):
            with self.subTest(alice=alice):
                self.declare(**CLIENTS)
                await self.get("alice", "screen.read")
                self.declare(**alice)
                self.assertIsNone(self.owner.turns["phone"].hold)
                self.assertEqual(self.holds()[-1][3], "unregistered")

    async def test_a_client_and_an_adapter_of_one_name_are_two_parties(self):
        self.declare(test=client("alice", **ALL))
        await self.get("alice", "screen.read")
        opens = self.start(await self.adapter(), "lease.open")
        await self.waits(opens)


class Screen(Doored):
    async def captured(self) -> dict[str, Any]:
        taken = await self.get("alice", "screen.capture")
        at = {"capture": taken["capture"], "x": 50, "y": 100}
        return {"at": at, "seen": taken["version"]}

    async def test_a_tap_by_picture_comes_over_another_connection(self):
        on_picture = await self.captured()
        self.assertEqual(
            await self.get("alice", "input.tap", **on_picture), {"outcome": "done"}
        )
        record = self.ops("input.tap")[-1]
        self.assertEqual(record["saw"], self.ops("screen.capture")[-1]["id"])

    async def test_the_picture_of_another_client_takes_no_tap(self):
        on_picture = await self.captured()
        await self.get("alice", "screen.done")
        tapped = await self.get("agent", "input.tap", **on_picture)
        self.assertEqual(tapped["reason"], "stale")
        self.assertNotIn("click", self.touched())

    async def test_what_a_client_got_goes_with_its_token_and_its_phone(self):
        alice = CLIENTS["alice"]
        for change in (
            None,
            {"device": "tablet"},
            {"tokenHash": client("other")["tokenHash"]},
        ):
            with self.subTest(change=change):
                self.declare(alice=alice)
                on_picture = await self.captured()
                got = self.ops("screen.capture")[-1]["id"]
                await self.get("alice", "screen.done")
                self.declare(**({} if change is None else {"alice": alice | change}))
                self.declare(alice=alice)
                self.phone.log.clear()
                tapped = await self.get("alice", "input.tap", **on_picture)
                self.assertEqual(tapped["reason"], "stale")
                self.assertNotIn("click", self.touched())
                seen = {"seen": tapped["version"], "saw": got}
                await self.get("alice", "input.key", **BACK, **seen)
                self.assertNotIn("saw", self.ops("input.key")[-1])
                await self.get("alice", "screen.done")

    async def test_what_a_client_got_stays_when_a_reload_changes_its_rights(self):
        on_picture = await self.captured()
        self.declare(alice=CLIENTS["alice"] | {"shell": False})
        tapped = await self.get("alice", "input.tap", **on_picture)
        self.assertEqual(tapped, {"outcome": "done"})

    async def test_a_write_names_the_record_of_a_screen_of_another_connection(self):
        first = await self.get("alice", "screen.read")
        await self.get("alice", "screen.read")
        await self.get(
            "alice", "input.key", **BACK, seen=first["version"], saw=first["record"]
        )
        self.assertEqual(self.ops("input.key")[-1]["saw"], first["record"])


if __name__ == "__main__":
    unittest.main()
