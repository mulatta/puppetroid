import asyncio
import contextlib
import io
import json
import os
import signal
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bench import CLIENTS, DIALS, NUMBER, TOKENS, WAIT, Service

from puppetroid import audio
from puppetroid.adapter import COMMAND_FD
from puppetroid.adapter.call_service import cli

EXAMPLE = Path(__file__).parents[3] / "docs" / "guide" / "calls-client.py"


class Numbers(unittest.TestCase):
    def setUp(self):
        self.state = self.enterContext(tempfile.TemporaryDirectory())

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["--state-dir", self.state, *argv])
            except SystemExit as e:
                status = int(e.code or 0)
        return status, out.getvalue(), err.getvalue()

    def test_allow_deny_and_list(self):
        for number in ("+82 10-0000-0001", "1588-0000", "+821000000001"):
            self.assertEqual(self.run_cli("allow", number), (0, "", ""))
        self.assertEqual(self.run_cli("list"), (0, "+821000000001\n15880000\n", ""))
        self.assertEqual(self.run_cli("deny", "+82 (10) 0000.0001"), (0, "", ""))
        self.assertEqual(self.run_cli("list"), (0, "15880000\n", ""))
        self.assertEqual(
            self.run_cli("deny", "+821000000001"),
            (1, "", "this number was not allowed\n"),
        )

    def test_block_moves_a_number_off_the_list_and_unblock_does_not_move_it_back(self):
        self.run_cli("allow", "+82 10-0000-0001")
        self.assertEqual(self.run_cli("block", "+82 (10) 0000.0001"), (0, "", ""))
        self.assertEqual(self.run_cli("list"), (0, "", ""))
        self.assertEqual(self.run_cli("list", "--blocked"), (0, "+821000000001\n", ""))
        self.assertEqual(
            self.run_cli("deny", "+821000000001"),
            (1, "", "this number was not allowed\n"),
        )
        self.assertEqual(self.run_cli("unblock", "+821000000001"), (0, "", ""))
        self.assertEqual(self.run_cli("list", "--blocked"), (0, "", ""))
        self.assertEqual(self.run_cli("list"), (0, "", ""))
        self.assertEqual(
            self.run_cli("unblock", "+821000000001"),
            (1, "", "this number was not blocked\n"),
        )
        self.assertEqual(self.run_cli("block", "010-0000-0001")[0], 2)

    def test_a_number_that_could_be_two_is_refused_and_not_repeated(self):
        for number in ("010-0000-0001", "0082100000", "mine", "+0123456789", "12", ""):
            with self.subTest(number=number):
                status, _, error = self.run_cli("allow", number)
                self.assertEqual(status, 2)
                self.assertNotIn(number or "''", error)
        self.assertIn("country code", self.run_cli("allow", "010-0000-0001")[2])
        self.assertEqual(self.run_cli("list"), (0, "", ""))

    def test_the_relay_learns_the_command_and_not_the_number(self):
        reading, writing = os.pipe()
        self.addCleanup(os.close, reading)
        with mock.patch.dict(os.environ, {COMMAND_FD: str(writing)}):
            self.run_cli("allow", "+821000000001")
        os.close(writing)
        self.assertEqual(os.read(reading, 100), b"allow")

    def test_serve_refuses_a_client_twice_and_a_token_twice(self):
        listen = ("serve", "--listen", "127.0.0.1:0")
        one, two = (f"sha256:{digit * 64}" for digit in "12")
        for clients in ((f"a={one}", f"a={two}"), (f"a={one}", f"b={one}")):
            flags = [f"--client={client}" for client in clients]
            self.assertEqual(self.run_cli(*listen, *flags)[0], 2)

    def test_serve_refuses_a_right_for_an_unknown_client(self):
        status, _, error = self.run_cli(
            "serve",
            "--listen=127.0.0.1:0",
            f"--client=a=sha256:{'1' * 64}",
            "--take=b",
        )
        self.assertEqual(status, 2)
        self.assertIn("--take", error)

    def test_serve_refuses_a_dialer_that_is_no_client_or_has_no_country(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        for flags, named in (
            (("--dial=b=any", "--country=+82"), "--dial names no --client"),
            (("--dial=a=any",), "--dial needs --country"),
            (("--dial=a=all", "--country=+82"), "NAME=listed or NAME=any"),
            (("--dial=a=none", "--country=+82"), "NAME=listed or NAME=any"),
        ):
            with self.subTest(flags=flags):
                status, _, error = self.run_cli(*serve, *flags)
                self.assertEqual(status, 2)
                self.assertIn(named, error)

    def test_serve_refuses_what_is_no_start_of_numbers_with_a_country_code(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        for value, named in (
            ("8260", "a + and the first digits"),
            ("+", "a + and the first digits"),
            ("+0", "a + and the first digits"),
            ("+82 60", "a + and the first digits"),
            ("+82x", "a + and the first digits"),
            ("+" + "1" * 16, "a + and the first digits"),
            ("+82060", "leave out the 0"),
            ("+820", "leave out the 0"),
        ):
            with self.subTest(value=value):
                status, _, error = self.run_cli(*serve, f"--never-dial={value}")
                self.assertEqual(status, 2)
                self.assertIn(named, error)

    def test_serve_takes_no_strangers_without_the_country(self):
        status, _, error = self.run_cli(
            "serve",
            "--listen=127.0.0.1:0",
            f"--client=a=sha256:{'1' * 64}",
            "--others=serve",
        )
        self.assertEqual(status, 2)
        self.assertIn("--country", error)

    def test_serve_declines_no_strangers_without_the_country(self):
        with mock.patch.object(cli, "_serve", mock.AsyncMock()):
            status, _, error = self.run_cli(
                "serve",
                "--listen=127.0.0.1:0",
                f"--client=a=sha256:{'1' * 64}",
                "--others=decline",
            )
        self.assertEqual(status, 2)
        self.assertIn("--country", error)


class Process(Service):
    async def serving(self, *flags: str) -> asyncio.subprocess.Process:
        self.users.connect_as("agent")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        state = self.enterContext(tempfile.TemporaryDirectory())
        cli.main(["--state-dir", state, "allow", NUMBER])
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "puppetroid.adapter.call_service.cli",
            f"--state-dir={state}",
            "serve",
            f"--listen=127.0.0.1:{port}",
            f"--client=first=sha256:{CLIENTS['first'].hex()}",
            *flags,
            "--adapter=agent",
            f"--socket={self.socket}",
            stderr=asyncio.subprocess.PIPE,
        )
        self.addAsyncCleanup(self.killed, process)
        self.url = f"http://127.0.0.1:{port}"
        assert process.stderr is not None
        async with asyncio.timeout(WAIT * 5):
            while b"tells of calls" not in await process.stderr.readline():
                pass
        return process

    async def killed(self, process: asyncio.subprocess.Process) -> None:
        if process.returncode is None:
            process.kill()
        await process.communicate()

    async def test_a_service_that_dies_during_a_call_leaves_none(self):
        link = await self.sounding()
        phone = await self.up()
        process = await self.serving()
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        await self.starts(link, await self.first.talk())
        self.enterContext(mock.patch.object(audio, "UNATTENDED", 0.3))
        process.kill()
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        async with asyncio.timeout(WAIT):
            while self.calls()[-1]["event"] != "ended":
                await asyncio.sleep(0.005)
        self.assertEqual(self.calls()[-1]["why"], "unattended")

    async def test_a_client_with_the_right_takes_a_call_and_gets_its_time(self):
        link = await self.sounding()
        phone = await self.up()
        await self.serving(
            f"--client=second=sha256:{CLIENTS['second'].hex()}",
            "--take=second",
            "--longest-taken=300",
        )
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        answering = asyncio.create_task(self.first.post("/v1/calls/c7/answer"))
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        old = await self.first.talk()
        self.assertLessEqual(await self.starts(link, old), 180)
        new = await self.second.take()
        self.assertEqual(await self.closing(old), (4005, "taken"))
        self.assertGreater(await self.starts(link, new), 180)

    async def test_a_client_with_the_right_dials_and_the_others_do_not(self):
        self.path.write_text(json.dumps(DIALS))
        self.assertTrue(self.owner.load())
        phone = await self.up()
        await self.serving(
            f"--client=second=sha256:{CLIENTS['second'].hex()}",
            "--dial=second=listed",
            "--country=+1",
            "--dials-per-day=1",
        )
        self.assertEqual(
            await self.first.dial(NUMBER), (403, {"error": "dial_not_allowed"})
        )
        placing = asyncio.create_task(self.second.dial(NUMBER))
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual((asked["type"], asked["number"]), ("dial", NUMBER))
        phone.send(type="result", id=asked["id"], outcome="executed")
        phone.send(
            type="call",
            call="c9",
            state="dialing",
            number=NUMBER,
            dialed=True,
            app=False,
            request=asked["request"],
        )
        status, dial = await placing
        self.assertEqual((status, dial["state"]), (200, "placed"))
        phone.send(
            type="call",
            call="c9",
            state="ended",
            number=NUMBER,
            dialed=True,
            app=False,
            request=asked["request"],
            cause="remote",
            ms=None,
        )
        async with asyncio.timeout(WAIT):
            while await self.second.calls():
                await asyncio.sleep(0.01)
        self.assertEqual(
            await self.second.dial(NUMBER, "k2"), (429, {"error": "dial_limit"})
        )

    async def test_no_client_dials_what_the_host_says_is_never_dialed(self):
        self.path.write_text(json.dumps(DIALS))
        self.assertTrue(self.owner.load())
        phone = await self.up()
        await self.serving(
            "--dial=first=any",
            "--country=+1",
            "--never-dial=+1900",
            f"--never-dial={NUMBER[:6]}",
        )
        for number in (NUMBER, "+19005550100"):
            self.assertEqual(
                await self.first.dial(number), (403, {"error": "number_not_allowed"})
            )
        placing = asyncio.create_task(self.first.dial("+12025550100"))
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual((asked["type"], asked["number"]), ("dial", "+12025550100"))
        placing.cancel()

    async def rung(self) -> None:
        async with asyncio.timeout(WAIT):
            while not await self.first.calls():
                await asyncio.sleep(0.01)

    async def test_the_service_stops_at_once(self):
        await self.up()
        process = await self.serving()
        await self.follow(self.first)
        process.send_signal(signal.SIGTERM)
        async with asyncio.timeout(WAIT * 2):
            self.assertEqual(await process.wait(), 0)

    async def test_the_example_answers_and_stops_its_tone_when_spoken_to(self):
        link = await self.sounding()
        phone = await self.up()
        await self.serving()
        example = await asyncio.create_subprocess_exec(
            sys.executable,
            str(EXAMPLE),
            env=os.environ | {"CALLS_URL": self.url, "CALLS_TOKEN": TOKENS["first"]},
            stdout=asyncio.subprocess.PIPE,
        )
        self.addAsyncCleanup(self.killed, example)
        phone.call("c7", "ringing", NUMBER)
        async with asyncio.timeout(WAIT * 5):
            request = None
            while request is None:
                with contextlib.suppress(TimeoutError):
                    request = await phone.receive()
        self.assertEqual(request["type"], "answer")
        phone.send(type="result", id=request["id"], outcome="executed")
        phone.call("c7", "active", NUMBER)
        async with asyncio.timeout(WAIT):
            while await link.exchange(bytes(320)) == bytes(320):
                await asyncio.sleep(0.005)
        await link.exchange(b"\xff\x7f" * 160)
        await self.settle(phone, "end")
        self.assertEqual(await link.exchange(bytes(320)), bytes(320))
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        printed = b""
        assert example.stdout is not None
        async with asyncio.timeout(WAIT):
            while b"'why': 'client'" not in printed:
                printed += await example.stdout.readline()


del Service

if __name__ == "__main__":
    unittest.main()
