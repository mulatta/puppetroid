import asyncio
import contextlib
import io
import json
import subprocess
import tempfile
import threading
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from credentials import credentials
from fakecompanion import Adapter, Users
from fakeserver import FakeServer
from isolation import isolate_user_config
from recorded import Recorded

from puppetroid import cli
from puppetroid import socket as socket_module
from puppetroid.owner import Owner
from puppetroid.reconcile import Outcome
from puppetroid.socket import MAX_STDIN, listen

SDK = ["getprop", "ro.build.version.sdk"]
SCRIPT = "getprop ro.build.version.sdk\necho \"$HOME\" 'done'\n"
CONFIG = {
    "version": 1,
    "devices": {"phone": {}},
    "adapters": {
        "texts": {"device": "phone", "user": "texts", "requires": {"screen": True}}
    },
    "operators": ["alice"],
}


def setUpModule() -> None:
    isolate_user_config()


class Operated(unittest.IsolatedAsyncioTestCase):
    config: ClassVar[dict[str, Any]] = CONFIG

    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(self.config))
        self.users = Users("texts", "alice")
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(
            self, {"serial-phone": "TESTSERIAL01", "serial-tablet": "TESTSERIAL02"}
        )
        self.recorded = Recorded()
        self.ran: list[tuple[str, Sequence[str], str | None]] = []
        self.answer = subprocess.CompletedProcess(SDK, 0, "35\n", "")
        self.owner = Owner(
            config,
            root / "state",
            run=lambda name, desired, hold: Outcome([]),
            server=FakeServer,
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
            shell=self.shell,
        )
        self.owner.load()
        self.socket = root / "owner.sock"
        server = await listen(self.owner, self.socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)

    def shell(
        self, device: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.ran.append((device, argv, stdin))
        return self.answer

    async def peer(self, user: str, adapter: str | None = None) -> Adapter:
        self.users.connect_as(user)
        connected = await Adapter.connect(self.socket, adapter)
        self.addAsyncCleanup(connected.close)
        return connected

    async def shell_as(self, user: str, **args: Any) -> dict[str, Any]:
        peer = await self.peer(user)
        return await peer.request("device.shell", **args)

    def maintenance(self) -> list[dict[str, Any]]:
        return self.recorded.records("maintenance")


class Shell(Operated):
    async def test_an_operator_gets_the_output_and_the_exit_status(self):
        self.answer = subprocess.CompletedProcess(SDK, 3, "35\n", "a warning\n")
        response = await self.shell_as("alice", device="phone", argv=SDK)
        self.assertEqual(
            response,
            {
                "ok": True,
                "result": {"status": 3, "stdout": "35\n", "stderr": "a warning\n"},
            },
        )
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_an_adapter_is_refused(self):
        texts = await self.peer("texts", "texts")
        response = await texts.request("device.shell", device="phone", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("CLI", response["error"])
        self.assertEqual(self.ran, [])

    async def test_a_user_who_is_no_operator_is_not_served(self):
        self.users.peer = self.users.stranger
        reader, writer = await asyncio.open_unix_connection(self.socket)
        self.addCleanup(writer.close)
        self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
        self.assertEqual(self.ran, [])

    async def test_the_record_holds_the_command_and_not_the_output(self):
        self.answer = subprocess.CompletedProcess(SDK, 0, "an output\n", "a warning\n")
        await self.shell_as("alice", device="phone", argv=SDK)
        await self.owner.settle()
        self.assertEqual(len(self.recorded.lines), 1)
        [record] = self.maintenance()
        self.assertEqual(
            {k: record[k] for k in ("peer", "device", "op", "args", "result")},
            {
                "peer": f"cli:{self.users.uids['alice']}",
                "device": "phone",
                "op": "device.shell",
                "args": self.recorded.args("device.shell", argv=SDK),
                "result": "exit 0",
            },
        )
        self.assertNotIn("an output", json.dumps(record))
        self.assertNotIn("a warning", json.dumps(record))

    async def test_a_refused_shell_is_a_maintenance_record_with_its_error(self):
        texts = await self.peer("texts", "texts")
        await texts.request("device.shell", device="phone", argv=SDK)
        await self.owner.settle()
        [record] = self.maintenance()
        self.assertEqual(record["peer"], "adapter:texts")
        self.assertTrue(record["result"].startswith("error: "), record)

    async def test_a_device_that_is_not_declared_or_a_bad_argv_is_refused(self):
        for args in (
            {"device": "other", "argv": SDK},
            {"device": "phone"},
            {"device": "phone", "argv": []},
            {"device": "phone", "argv": "getprop"},
            {"device": "phone", "argv": ["getprop", 5]},
        ):
            with self.subTest(args=args):
                response = await self.shell_as("alice", **args)
                self.assertFalse(response["ok"])
        self.assertEqual(self.ran, [])

    async def test_a_script_on_stdin_reaches_the_shell_and_its_record(self):
        response = await self.shell_as("alice", argv=["sh"], stdin=SCRIPT)
        self.assertTrue(response["ok"], response)
        await self.owner.settle()
        self.assertEqual(self.ran, [("phone", ["sh"], SCRIPT)])
        [record] = self.maintenance()
        self.assertEqual(
            record["args"],
            self.recorded.args("device.shell", argv=["sh"], stdin=SCRIPT),
        )

    async def test_stdin_that_is_no_text_or_too_long_is_refused(self):
        for stdin in (
            5,
            ["echo"],
            "x" * (MAX_STDIN + 1),
            "가" * (MAX_STDIN // 3 + 1),
        ):
            with self.subTest(length=len(stdin) if isinstance(stdin, str) else 0):
                response = await self.shell_as("alice", argv=["sh"], stdin=stdin)
                self.assertFalse(response["ok"])
        self.assertEqual(self.ran, [])

    async def test_without_a_device_the_owner_runs_it_on_its_only_device(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertTrue(response["ok"], response)
        await self.owner.settle()
        self.assertEqual(self.ran, [("phone", SDK, None)])
        [record] = self.maintenance()
        self.assertEqual(record["device"], "phone")


class Turn(Operated):
    async def leased(self) -> Adapter:
        texts = await self.peer("texts", "texts")
        await texts.call("lease.open")
        return texts

    async def test_a_shell_waits_for_a_lease_and_runs_when_it_ends(self):
        texts = await self.leased()
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.sleep(0.2)
        self.assertFalse(shell.done())
        self.assertEqual(self.ran, [])
        await texts.call("lease.close")
        self.assertTrue((await asyncio.wait_for(shell, 5))["ok"])
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_a_lease_waits_for_a_shell_that_runs(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow(
            device: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            entered.set()
            release.wait(5)
            return self.answer

        self.owner.shell = slow
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.to_thread(entered.wait, 5)
        texts = await self.peer("texts", "texts")
        self.assertFalse((await texts.request("lease.open", wait=0))["ok"])
        release.set()
        self.assertTrue((await asyncio.wait_for(shell, 5))["ok"])
        await texts.call("lease.open", wait=5)

    async def test_a_shell_stops_a_server_that_may_still_run_before_it_runs(self):
        server = self.owner.servers["phone"]
        assert isinstance(server, FakeServer)
        self.assertTrue((await self.shell_as("alice", argv=SDK))["ok"])
        self.assertEqual(server.log, ["stop"])
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_a_shell_that_breaks_the_owner_gets_an_error_and_frees_the_turn(self):
        def broken(
            device: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            raise ValueError("secret output")

        self.owner.shell = broken
        response = await asyncio.wait_for(self.shell_as("alice", argv=SDK), 5)
        self.assertEqual(
            response, {"ok": False, "error": "the owner failed: ValueError"}
        )
        self.assertEqual(
            self.maintenance()[-1]["result"], "error: the owner failed: ValueError"
        )
        texts = await self.peer("texts", "texts")
        await texts.call("lease.open", wait=5)

    async def test_a_shell_waiting_when_the_owner_stops_gets_an_error(self):
        await self.leased()
        shell = asyncio.create_task(self.shell_as("alice", argv=SDK))
        await asyncio.sleep(0.2)
        await self.owner.stop()
        response = await asyncio.wait_for(shell, 5)
        self.assertFalse(response["ok"])
        self.assertIn("stopping", response["error"])
        self.assertEqual(self.ran, [])

    async def test_a_shell_whose_cli_left_while_it_waited_never_runs(self):
        texts = await self.leased()
        alice = await self.peer("alice")
        waiting = asyncio.create_task(alice.request("device.shell", argv=SDK))
        await asyncio.sleep(0.2)
        await alice.close()
        with contextlib.suppress(ConnectionError):
            await asyncio.wait_for(waiting, 5)
        await texts.call("lease.close")
        await self.owner.settle()
        self.assertEqual(self.ran, [])
        self.assertTrue((await self.shell_as("alice", argv=SDK))["ok"])
        self.assertEqual(self.ran, [("phone", SDK, None)])


class SeveralDevices(Operated):
    config = CONFIG | {"devices": {"phone": {}, "tablet": {}}}

    async def test_without_a_device_the_owner_names_its_devices(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("phone, tablet", response["error"])
        self.assertEqual(self.ran, [])


class NoDevice(Operated):
    config = CONFIG | {"devices": {}, "adapters": {}}

    async def test_without_a_device_the_owner_says_it_has_none(self):
        response = await self.shell_as("alice", argv=SDK)
        self.assertFalse(response["ok"])
        self.assertIn("no device", response["error"])
        self.assertEqual(self.ran, [])


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True

    def read(self, size: int | None = -1) -> str:
        raise AssertionError("the terminal was read")


class Command(Operated):
    async def command(
        self, *argv: str, stdin: io.TextIOBase | bytes = b""
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        if isinstance(stdin, bytes):
            stdin = io.TextIOWrapper(io.BytesIO(stdin))
        self.users.connect_as("alice")
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", stdin),
        ):
            status = await asyncio.to_thread(cli.main, list(argv))
        return status, out.getvalue(), err.getvalue()

    async def test_a_script_on_stdin_runs_in_sh_on_the_phone(self):
        for rest in ([], ["--"], ["phone", "--"]):
            with self.subTest(rest=rest):
                self.ran.clear()
                ran = await self.command(
                    "shell", "--socket", str(self.socket), *rest, stdin=SCRIPT.encode()
                )
                self.assertEqual(ran, (0, "35\n", ""))
                self.assertEqual(self.ran, [("phone", ["sh"], SCRIPT)])

    async def test_a_command_gets_stdin_only_with_i(self):
        for flags in ([], ["-i"]):
            await self.command(
                "shell",
                "--socket",
                str(self.socket),
                *flags,
                "--",
                "sh",
                "-s",
                "arg1",
                stdin=SCRIPT.encode(),
            )
        self.assertEqual(
            self.ran,
            [
                ("phone", ["sh", "-s", "arg1"], None),
                ("phone", ["sh", "-s", "arg1"], SCRIPT),
            ],
        )

    async def test_a_command_on_a_terminal_reads_no_stdin(self):
        await self.command(
            "shell", "--socket", str(self.socket), "--", *SDK, stdin=Terminal()
        )
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_no_command_on_a_terminal_is_refused_with_a_hint(self):
        for rest in ([], ["--"]):
            with self.subTest(rest=rest), self.assertRaises(SystemExit) as exited:
                await self.command(
                    "shell", "--socket", str(self.socket), *rest, stdin=Terminal()
                )
            self.assertEqual(exited.exception.code, 2)
        self.assertEqual(self.ran, [])

    async def test_stdin_up_to_16_kib_is_sent_and_more_is_refused(self):
        script = b"#" * (MAX_STDIN - 1) + b"\n"
        status, _, _ = await self.command(
            "shell", "--socket", str(self.socket), stdin=script
        )
        self.assertEqual(status, 0)
        self.assertEqual(self.ran, [("phone", ["sh"], script.decode())])
        self.ran.clear()
        status, out, err = await self.command(
            "shell", "--socket", str(self.socket), stdin=script + b"x"
        )
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertIn(f"{MAX_STDIN} bytes", err)
        self.assertEqual(self.ran, [])

    async def test_stdin_that_is_not_utf8_is_refused(self):
        status, _, err = await self.command(
            "shell", "--socket", str(self.socket), stdin=b"echo \xff\n"
        )
        self.assertEqual(status, cli.ERROR)
        self.assertIn("UTF-8", err)
        self.assertEqual(self.ran, [])

    async def test_the_command_prints_the_output_and_exits_with_its_status(self):
        self.answer = subprocess.CompletedProcess(SDK, 3, "35\n", "a warning\n")
        ran = await self.command(
            "shell", "--socket", str(self.socket), "phone", "--", "ls", "-l", "/sdcard"
        )
        self.assertEqual(ran, (3, "35\n", "a warning\n"))
        self.assertEqual(self.ran, [("phone", ["ls", "-l", "/sdcard"], None)])

    async def test_without_a_device_the_command_runs_on_the_only_one(self):
        ran = await self.command("shell", "--socket", str(self.socket), "--", *SDK)
        self.assertEqual(ran, (0, "35\n", ""))
        self.assertEqual(self.ran, [("phone", SDK, None)])

    async def test_an_argv_that_starts_with_a_dash_is_the_command(self):
        await self.command("shell", "--socket", str(self.socket), "--", "-x", "y")
        self.assertEqual(self.ran, [("phone", ["-x", "y"], None)])

    async def test_a_refusal_is_one_line_and_exit_1(self):
        status, out, err = await self.command(
            "shell", "--socket", str(self.socket), "other", "--", *SDK
        )
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertIn("'other' is not declared", err)

    async def test_the_command_without_a_separator_or_under_phone_is_refused(self):
        for argv in (
            ["shell", "--socket", str(self.socket), "phone", *SDK],
            ["shell", "--socket", str(self.socket), "--"],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as exited:
                await self.command(*argv)
            self.assertEqual(exited.exception.code, 2)
        status, _, err = await self.command(
            "phone", "phone", "shell", "--socket", str(self.socket), "--", *SDK
        )
        self.assertEqual(status, cli.ERROR)
        self.assertIn("puppetroid-phone is not on PATH", err)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
