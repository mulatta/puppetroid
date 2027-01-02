import asyncio
import contextlib
import io
import os
import pty
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fakescreen import INFO, PACKAGE, TOAST
from isolation import isolate_user_config
from test_hosts import HOSTS, Forwarded
from test_operator_lease import Operated

from puppetroid import cli
from puppetroid.socket import MAX_STDIN, PROTOCOL

SCRIPT = f"""\
d.app_start("{PACKAGE}")
d(text="우유").wait(timeout=1)
d(text="우유").click()
print(len(d.nodes()))
"""
ONE_LINE = f'd.app_start("{PACKAGE}"); d(text="우유").click(); print(len(d.nodes()))'
FAILING = """\
d(text="우유").click()
d(text="없는 줄").click()
d.press("home")
"""
CLOSED = "the lease was closed"


def setUpModule() -> None:
    isolate_user_config()


class Run(Operated):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers |= {"pressKeyCode": True}
        self.env = os.environ | {"PYTHONPATH": str(Path(cli.__file__).parents[1])}

    async def run_cli(
        self, *argv: str, stdin: bytes | int = b""
    ) -> subprocess.CompletedProcess[str]:
        self.users.connect_as("alice")
        given = isinstance(stdin, bytes)
        ran = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "puppetroid", "run", "--socket", self.socket, *argv],
            env=self.env,
            input=stdin if given else None,
            stdin=None if given else stdin,
            capture_output=True,
            check=False,
            timeout=30,
        )
        await self.owner.settle()
        return subprocess.CompletedProcess(
            ran.args, ran.returncode, ran.stdout.decode(), ran.stderr.decode()
        )

    def ops(self) -> list[tuple[str, str]]:
        return [(r["op"], r["result"]) for r in self.recorded.records("op")]

    def ended(self) -> list[str]:
        return [r["why"] for r in self.recorded.records("lease") if "why" in r]


class Sources(Run):
    async def ran(self, script: str, *argv: str, stdin: bytes = b"") -> None:
        ran = await self.run_cli(*argv, stdin=stdin)
        self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, "8\n", ""))
        [typed] = self.recorded.records("maintenance")
        self.assertEqual(
            (typed["op"], typed["device"], typed["args"]),
            ("lease.open", "phone", self.recorded.args("lease.open", script=script)),
        )
        ops = self.recorded.records("op")
        self.assertEqual(
            [r["op"] for r in ops if r["op"] != "screen.wait"],
            ["app.start", "input.tap", "screen.read", "lease.close"],
        )
        self.assertEqual({r.get("ref") for r in ops}, {f"run:{typed['id']}"})
        self.assertIn(("am start", [PACKAGE]), self.phone.calls)
        self.assertIn(("click", [120, 80, 100]), self.phone.calls)
        self.assertEqual(self.ended(), [CLOSED])

    async def test_one_line_runs_inside_one_lease_under_one_ref(self):
        await self.ran(ONE_LINE, "-c", ONE_LINE)

    async def test_a_script_on_stdin_runs_the_same_way(self):
        await self.ran(SCRIPT, stdin=SCRIPT.encode())

    async def test_a_script_in_a_file_runs_the_same_way(self):
        path = self.config.parent / "tap.py"
        path.write_text(SCRIPT)
        await self.ran(SCRIPT, "-f", str(path))

    async def test_a_device_may_be_named(self):
        ran = await self.run_cli("phone", "-c", "d.press('home')")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        ran = await self.run_cli("tablet", "-c", "d.press('home')")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertEqual(
            ran.stderr, "puppetroid-owner: device 'tablet' is not declared\n"
        )


class Length(Run):
    async def test_a_run_may_ask_for_a_longer_lease(self):
        ran = await self.run_cli("--lease", "300", "-c", "d.press('home')")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        [typed] = self.recorded.records("maintenance")
        self.assertEqual(typed["args"]["timeout"], 300)
        opened = [r for r in self.recorded.records("lease") if "why" not in r]
        self.assertEqual([r["timeout"] for r in opened], [300])

    async def test_a_run_without_it_gets_the_lease_timeout(self):
        ran = await self.run_cli("-c", "d.press('home')")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        opened = [r for r in self.recorded.records("lease") if "why" not in r]
        self.assertEqual([r["timeout"] for r in opened], [60])

    async def test_a_lease_past_the_devices_bound_opens_none(self):
        ran = await self.run_cli("--lease", "601", "-c", "d.press('home')")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("600 s", ran.stderr)
        self.assertEqual(self.ops(), [])


class Scroll(Run):
    async def test_scroll_to_says_whether_the_target_came_into_view(self):
        script = (
            'print(d(className="android.widget.FrameLayout").scroll.to(text="두부"))'
        )
        for answer in (True, False):
            with self.subTest(answer=answer):
                self.phone.answers["scrollTo"] = answer
                ran = await self.run_cli("-c", script)
                self.assertEqual(
                    (ran.returncode, ran.stdout, ran.stderr), (0, f"{answer}\n", "")
                )
        self.assertEqual(
            self.ops(),
            [
                ("screen.scroll", "found"),
                ("lease.close", "ok"),
                ("screen.scroll", "not found"),
                ("lease.close", "ok"),
            ],
        )

    async def test_scroll_horiz_and_vert_name_the_direction_as_in_uiautomator2(self):
        self.phone.answers["scrollTo"] = True
        page = 'd(className="android.widget.FrameLayout").scroll'
        ran = await self.run_cli(
            "-c",
            f'print({page}.horiz.to(text="두부"), {page}.vert.to(text="두부"))',
        )
        self.assertEqual((ran.returncode, ran.stdout), (0, "True True\n"), ran.stderr)
        sent = [
            params[2] for method, params in self.phone.calls if method == "scrollTo"
        ]
        self.assertEqual(sent, [False, True])

    async def test_a_scroll_in_a_container_that_is_missing_stops_the_run(self):
        ran = await self.run_cli(
            "-c", 'd(className="android.widget.ListView").scroll.to(text="두부")'
        )
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("screen.scroll failed: no_match", ran.stderr)


class Window(Run):
    async def test_the_window_and_the_last_toast_read_as_in_uiautomator2(self):
        self.phone.answers |= {"deviceInfo": INFO, "getLastToast": TOAST}
        script = (
            "print(d.window_size(), d.app_current()['package'],"
            " d.info['displayRotation'], d.last_toast)"
        )
        ran = await self.run_cli("-c", script)
        self.assertEqual(
            (ran.returncode, ran.stdout, ran.stderr),
            (0, f"(320, 640) {PACKAGE} 1 {TOAST}\n", ""),
        )
        self.assertEqual(
            [op for op, _ in self.ops()],
            [
                "screen.info",
                "screen.info",
                "screen.info",
                "screen.toast",
                "lease.close",
            ],
        )


class Failures(Run):
    async def test_a_function_that_fails_stops_the_run_and_closes_its_lease(self):
        ran = await self.run_cli(stdin=FAILING.encode())
        self.assertEqual((ran.returncode, ran.stdout), (cli.ERROR, ""))
        self.assertIn("line 2", ran.stderr)
        self.assertIn('d(text="없는 줄").click()', ran.stderr)
        self.assertIn("input.tap failed: no_match", ran.stderr)
        self.assertEqual(
            self.ops(),
            [
                ("input.tap", "done"),
                ("input.tap", "failed: no_match"),
                ("lease.close", "ok"),
            ],
        )
        self.assertEqual(self.ended(), [CLOSED])

    async def test_a_script_that_raises_closes_its_lease(self):
        ran = await self.run_cli("-c", "d.press('home'); raise ValueError('없다')")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("ValueError: 없다", ran.stderr)
        self.assertEqual(self.ops(), [("input.key", "done"), ("lease.close", "ok")])

    async def test_a_script_that_exits_gives_its_status_and_closes_its_lease(self):
        ran = await self.run_cli("-c", "import sys; d.press('home'); sys.exit(3)")
        self.assertEqual((ran.returncode, ran.stderr), (3, ""))
        self.assertEqual(self.ended(), [CLOSED])

    async def test_what_the_owner_refuses_stops_the_run(self):
        ran = await self.run_cli("-c", "d.press('menu'); d.press('home')")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("key is not one of", ran.stderr)
        self.assertEqual(self.phone.calls, [])
        self.assertEqual(self.ended(), [CLOSED])

    async def test_a_selector_key_the_ops_lack_stops_the_run_before_its_op(self):
        ran = await self.run_cli("-c", "d(textContains='우').click()")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("textContains", ran.stderr)
        self.assertEqual(self.ops(), [("lease.close", "ok")])

    async def test_a_script_that_does_not_parse_opens_no_lease(self):
        ran = await self.run_cli("-c", "d.press('home'")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("SyntaxError", ran.stderr)
        self.assertEqual(self.leases(), [])

    async def test_a_script_over_16_kib_or_not_utf8_opens_no_lease(self):
        for given, said in (
            (b"#" * (MAX_STDIN + 1), f"{MAX_STDIN} bytes"),
            (b"d.press('\xff')", "UTF-8"),
        ):
            with self.subTest(said=said):
                ran = await self.run_cli(stdin=given)
                self.assertEqual(ran.returncode, cli.ERROR)
                self.assertIn(said, ran.stderr)
        self.assertEqual(self.leases(), [])

    async def test_without_a_script_the_command_says_how_to_give_one(self):
        controller, terminal = pty.openpty()
        self.addCleanup(os.close, controller)
        self.addCleanup(os.close, terminal)
        ran = await self.run_cli(stdin=terminal)
        self.assertEqual(ran.returncode, 2)
        self.assertIn("-c", ran.stderr)
        self.assertIn("standard input", ran.stderr)
        ran = await self.run_cli("-c", "d.press('home')", "-f", "tap.py")
        self.assertEqual(ran.returncode, 2)
        self.assertEqual(self.leases(), [])

    async def test_no_owner_is_one_line_and_exit_1(self):
        self.socket = self.socket.with_name("none.sock")
        ran = await self.run_cli("-c", "d.press('home')")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertRegex(
            ran.stderr, r"^puppetroid-owner: the owner is not running at .*\n$"
        )


class Turn(Run):
    async def test_a_run_waits_behind_the_lease_of_an_adapter(self):
        adapter = await self.leased()
        running = asyncio.create_task(self.run_cli("-c", "d.press('home')"))
        self.addCleanup(running.cancel)
        await asyncio.sleep(0.5)
        self.assertFalse(running.done())
        self.assertEqual(self.phone.calls, [])
        await adapter.call("lease.close")
        ran = await asyncio.wait_for(running, 10)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(self.phone.calls[-1][0], "pressKeyCode")
        opened = [r["peer"] for r in self.recorded.records("lease") if "why" not in r]
        self.assertEqual(opened, ["adapter:test", f"cli:{self.users.uids['alice']}"])


class Version(Run):
    async def test_a_run_names_its_protocol_and_shows_the_refusal(self):
        err = io.StringIO()
        self.users.connect_as("alice")
        newer = PROTOCOL + 5
        with (
            contextlib.redirect_stderr(err),
            mock.patch.object(cli, "PROTOCOL", newer),
        ):
            status = await asyncio.to_thread(
                cli.main, ["run", "--socket", str(self.socket), "-c", "d.press('home')"]
            )
        refused = f"protocol {newer} is not known, the owner speaks {PROTOCOL}"
        self.assertEqual(
            (status, err.getvalue()), (cli.ERROR, f"puppetroid-owner: {refused}\n")
        )


class Hosted(Forwarded):
    def setUp(self):
        super().setUp()
        self.hosts(HOSTS)

    def forwarded(self, *argv: str, stdin: bytes = b"") -> list[dict[str, Any]]:
        ran = self.run_cli(*argv, stdin=stdin)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return self.remote()

    def test_the_script_travels_on_stdin_whichever_way_it_was_given(self):
        path = self.root / "tap.py"
        path.write_text(SCRIPT)
        for argv, stdin in (
            (["run", "-c", SCRIPT], b""),
            (["run", "-f", str(path)], b""),
            (["run"], SCRIPT.encode()),
        ):
            with self.subTest(argv=argv[:2]):
                (self.root / "remote.log").unlink(missing_ok=True)
                self.assertEqual(
                    self.forwarded(*argv, stdin=stdin),
                    [{"argv": ["--local", "run"], "stdin": SCRIPT}],
                )
        self.assertNotIn("우유", "".join(command for _, command in self.ssh()))

    def test_the_device_the_socket_and_the_lease_reach_the_host(self):
        [remote] = self.forwarded(
            "run", "--socket", "/tmp/o.sock", "--lease", "300", "phone", "-c", "1"
        )
        self.assertEqual(
            remote["argv"],
            ["--local", "run", "--socket", "/tmp/o.sock", "--lease", "300", "phone"],
        )

    def test_a_script_that_is_too_long_or_missing_stops_before_ssh(self):
        ran = self.run_cli("run", "-c", "#" * (MAX_STDIN + 1))
        self.assertEqual(ran.returncode, cli.ERROR)
        ran = self.run_cli("run", "-f", str(self.root / "none.py"))
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertEqual(self.ssh(), [])


if __name__ == "__main__":
    unittest.main()
