import asyncio
import base64
import contextlib
import gc
import hashlib
import io
import json
import logging
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest import mock

from aiohttp import ClientConnectionError
from bench import CLIENTS, DIALS, NUMBER, TOKENS, WAIT, Service, error

from puppetroid import audio
from puppetroid.adapter import COMMAND_FD, calls
from puppetroid.adapter.call_service import cli, numbers, store
from puppetroid.adapter.call_service.holds import Holds, Past
from puppetroid.adapter.call_service.numbers import Home
from puppetroid.adapter.call_service.recordings import UNTOLD, Recording, Recordings
from puppetroid.adapter.state import alone

BLOCKED = ("--blocked",)
EXAMPLE = Path(__file__).parents[3] / "docs" / "guide" / "calls-client.py"


@contextlib.contextmanager
def recordings_in(state: str) -> Generator[Recordings]:
    files = Path(state) / "recordings"
    files.mkdir(exist_ok=True)
    with contextlib.closing(store.Store(Path(state) / store.NAME)) as opened:
        yield Recordings(opened, files)


class Commands(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.state = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(logging.getLogger(), "handlers", []))

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["--state-dir", self.state, *argv])
            except SystemExit as e:
                status = int(e.code or 0)
        return status, out.getvalue(), err.getvalue()


class Numbers(Commands):
    def setUp(self):
        super().setUp()
        self.run_cli("list")
        self.starts(None)

    def starts(self, home: Home | None) -> None:
        path = Path(self.state) / store.NAME
        with contextlib.closing(store.Store(path)) as opened:
            numbers.Numbers(opened).keep_home(home)

    def test_a_number_is_taken_off_as_the_list_prints_it(self):
        for put, off, flags in (("allow", "deny", ()), ("block", "unblock", BLOCKED)):
            with self.subTest(put=put):
                self.starts(None)
                self.assertEqual(self.run_cli(put, "1588-0000")[0], 0)
                self.starts(Home("+1", "1"))
                self.assertEqual(self.run_cli("list", *flags)[1], "15880000\n")
                self.assertEqual(self.run_cli(off, "15880000"), (0, "", ""))
                self.assertEqual(self.run_cli("list", *flags)[1], "")

    def test_a_number_is_taken_off_as_it_was_just_put_on(self):
        for put, off, other, flags in (
            ("allow", "deny", "block", ()),
            ("block", "unblock", "allow", BLOCKED),
        ):
            with self.subTest(put=put):
                self.starts(None)
                self.assertEqual(self.run_cli(other, "15880000")[0], 0)
                self.starts(Home("+1", "1"))
                self.assertEqual(self.run_cli(put, "15880000")[0], 0)
                self.assertEqual(self.run_cli("list", *flags)[1], "+15880000\n")
                self.assertEqual(self.run_cli(off, "15880000"), (0, "", ""))
                self.assertEqual(self.run_cli("list", *flags)[1], "")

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

    def test_serve_takes_the_start_that_the_host_says_its_numbers_have(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        status, _, error = self.run_cli(
            *serve,
            "--country=+82",
            "--national-prefix=",
            "--never-dial=+82060",
            "--record=b=off",
        )
        self.assertEqual(status, 2)
        self.assertIn("--record names no --client", error)

    def test_serve_refuses_what_is_no_national_prefix(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        for flags, named in (
            (("--country=+82", "--national-prefix=x"), "at most 3 digits"),
            (("--country=+82", "--national-prefix=+0"), "at most 3 digits"),
            (("--country=+82", "--national-prefix=0000"), "at most 3 digits"),
            (("--country=+82", "--national-prefix=\u0660"), "at most 3 digits"),
            (("--national-prefix=0",), "--national-prefix needs --country"),
            (("--national-prefix=",), "--national-prefix needs --country"),
        ):
            with self.subTest(flags=flags):
                status, _, error = self.run_cli(*serve, *flags)
                self.assertEqual(status, 2)
                self.assertIn(named, error)

    def test_serve_refuses_a_record_that_names_no_client_or_no_kind(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        for flag, named in (
            ("--record=b=both", "--record names no --client"),
            ("--record=a=all", "NAME=sent, NAME=both or NAME=off"),
            ("--keep-recordings=0", "no whole number of days"),
        ):
            with self.subTest(flag=flag):
                status, _, error = self.run_cli(*serve, flag)
                self.assertEqual(status, 2)
                self.assertIn(named, error)

    def test_serve_does_not_start_to_record_without_the_encoder(self):
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        with mock.patch.dict(os.environ, {"PATH": self.state}):
            status, _, error = self.run_cli(*serve, "--others=serve")
            self.assertEqual(status, 2)
            self.assertIn("flac, which is not on the PATH", error)
            status, _, error = self.run_cli(*serve, "--others=serve", "--record=a=off")
            self.assertEqual(status, 2)
            self.assertNotIn("flac", error)
            self.assertIn("--country", error)

    def test_serve_treats_no_stranger_otherwise_without_the_country(self):
        for others in ("serve", "decline"):
            with self.subTest(others=others):
                status, _, error = self.run_cli(
                    "serve",
                    "--listen=127.0.0.1:0",
                    f"--client=a=sha256:{'1' * 64}",
                    f"--others={others}",
                )
                self.assertEqual(status, 2)
                self.assertIn("--country", error)


class Stores(Commands):
    def test_each_command_makes_the_store_that_is_missing(self):
        for argv in (
            ("allow", NUMBER),
            ("list",),
            ("holds",),
            ("recordings", "list"),
        ):
            with self.subTest(argv=argv):
                status, _, error = self.run_cli(*argv)
                self.assertEqual(status, 0)
                self.assertIn("is a new store", error)
                self.assertEqual(error.count("\n"), 1)
                for file in Path(self.state).iterdir():
                    file.unlink()

    def test_the_file_of_another_program_is_refused(self):
        path = Path(self.state) / store.NAME
        with contextlib.closing(sqlite3.connect(path)) as other:
            other.execute("CREATE TABLE notes (words TEXT)")
        serve = ("serve", "--listen=127.0.0.1:0", f"--client=a=sha256:{'1' * 64}")
        for argv in (serve, ("allow", NUMBER), ("list",)):
            with self.subTest(argv=argv):
                status, out, error = self.run_cli(*argv)
                self.assertEqual((status, out), (1, ""))
                self.assertIn(f"{path} is no store of the call service", error)

    def test_a_command_on_a_locked_store_says_so_in_one_line(self):
        self.run_cli("allow", NUMBER)
        path = Path(self.state) / store.NAME
        with contextlib.closing(sqlite3.connect(path, autocommit=True)) as other:
            other.execute("BEGIN IMMEDIATE")
            with mock.patch.object(store, "BUSY_S", 0.1):
                self.assertEqual(
                    self.run_cli("block", NUMBER),
                    (1, "", f"{path}: database is locked\n"),
                )

    def test_holds_prints_each_hold_of_a_client_and_of_a_period(self):
        day = 86400.0
        with contextlib.closing(store.Store(Path(self.state) / store.NAME)) as opened:
            for past in (
                Past("c1", "a", "incoming", "answer", 5.0, 65.5, "taken", 80, 40),
                Past("c1", "b", "incoming", "take", 65.5, 70.0, "remote", 8, 0),
                Past("c2", "a", "outgoing", "dial", day, day + 1, "client", 0, 0),
            ):
                Holds(opened).add(past)
        first = (
            "c1 a incoming answer 1970-01-01T00:00:05+00:00"
            " 1970-01-01T00:01:05+00:00 taken 80 40\n"
        )
        second = (
            "c1 b incoming take 1970-01-01T00:01:05+00:00"
            " 1970-01-01T00:01:10+00:00 remote 8 0\n"
        )
        third = (
            "c2 a outgoing dial 1970-01-02T00:00:00+00:00"
            " 1970-01-02T00:00:01+00:00 client 0 0\n"
        )
        for flags, printed in (
            ((), first + second + third),
            (("--client=a",), first + third),
            (("--since=1970-01-02",), third),
            (("--until=1970-01-02",), first + second),
            (("--since=1970-01-01T00:01", "--until=1970-01-01T00:02Z"), second),
            (("--client=c",), ""),
        ):
            with self.subTest(flags=flags):
                self.assertEqual(self.run_cli("holds", *flags), (0, printed, ""))
        self.assertEqual(self.run_cli("holds", "--since=yesterday")[0], 2)

    def test_the_relay_learns_which_command_read_the_recordings(self):
        reading, writing = os.pipe()
        self.addCleanup(os.close, reading)
        with mock.patch.dict(os.environ, {COMMAND_FD: str(writing)}):
            self.assertEqual(self.run_cli("recordings", "export", "7")[0], 1)
        os.close(writing)
        self.assertEqual(os.read(reading, 100), b"recordings export")

    def test_recordings_of_an_empty_store(self):
        self.run_cli("list")
        self.assertEqual(self.run_cli("recordings", "list"), (0, "", ""))
        self.assertEqual(self.run_cli("recordings", "verify"), (0, "", ""))
        self.assertEqual(
            self.run_cli("recordings", "verify", "3"), (1, "3 unknown\n", "")
        )
        self.assertEqual(
            self.run_cli("recordings", "export", "3"),
            (1, "", "the service keeps no file of this recording\n"),
        )

    def test_verify_fails_for_a_recording_without_hashes_that_was_asked_for(self):
        self.run_cli("recordings", "list")
        with contextlib.closing(sqlite3.connect(Path(self.state) / store.NAME)) as db:
            db.execute(
                "INSERT INTO recordings (call, client, sides, rate, started, state)"
                " VALUES ('c7', 'first', 'sent', 8000, 1000.0, 'open')"
            )
            db.commit()
        self.assertEqual(self.run_cli("recordings", "verify"), (0, "1 open\n", ""))
        self.assertEqual(self.run_cli("recordings", "verify", "1"), (1, "1 open\n", ""))

    def test_the_list_gives_no_length_to_a_file_that_is_not_measured(self):
        self.run_cli("recordings", "list")
        with contextlib.closing(sqlite3.connect(Path(self.state) / store.NAME)) as db:
            db.executemany(
                "INSERT INTO recordings"
                " (call, client, sides, rate, started, state, told)"
                " VALUES ('c7', 'first', 'sent', 8000, 1000.0, ?, 8000)",
                [("open",), ("failed",)],
            )
            db.commit()
        row = "c7 first sent 1970-01-01T00:16:40+00:00"
        self.assertEqual(
            self.run_cli("recordings", "list"),
            (0, f"1 {row} ? 0.0 ? open -\n2 {row} 0.0 0.0 1.0 failed -\n", ""),
        )


LEAVES_A_CHILD = """
import signal, subprocess, sys
from pathlib import Path
from puppetroid.adapter.state import alone
with alone(Path(sys.argv[1])) as only:
    child = subprocess.Popen(["sleep", "60"], stdout=subprocess.DEVNULL, close_fds=False)
    print(only, child.pid, flush=True)
    signal.pause()
"""


class Lock(unittest.TestCase):
    def test_a_child_that_outlives_the_service_does_not_keep_the_lock(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with subprocess.Popen(
            [sys.executable, "-c", LEAVES_A_CHILD, state], stdout=subprocess.PIPE
        ) as service:
            assert service.stdout is not None
            only, child = service.stdout.readline().split()
            self.addCleanup(os.kill, int(child), signal.SIGKILL)
            with alone(state) as second:
                self.assertEqual((only, second), (b"True", False))
            service.kill()
        os.kill(int(child), 0)
        with alone(state) as third:
            self.assertTrue(third)


class Process(Service):
    def free_port(self) -> int:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            return free.getsockname()[1]

    async def launched(
        self, state: str, port: int, *flags: str, alone: bool = False
    ) -> asyncio.subprocess.Process:
        self.users.connect_as("agent")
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
            start_new_session=alone,
        )
        self.addAsyncCleanup(self.killed, process)
        return process

    async def serving(
        self, *flags: str, alone: bool = False
    ) -> asyncio.subprocess.Process:
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        cli.main(["--state-dir", self.home, "allow", NUMBER])
        port = self.free_port()
        process = await self.launched(self.home, port, *flags, alone=alone)
        self.url = f"http://127.0.0.1:{port}"
        await self.read(process, b"tells of calls")
        self.run = (await self.first.get("/v1/calls"))[1]["run"]
        return process

    async def stopped(self, process: asyncio.subprocess.Process) -> str:
        async with asyncio.timeout(WAIT * 5):
            _, told = await process.communicate()
        self.assertEqual(process.returncode, 1)
        return told.decode()

    async def test_a_second_service_on_the_same_store_stops_and_writes_nothing(self):
        phone = await self.up()
        await self.serving()
        self.assertAlmostEqual(self.run, time.time(), delta=60)
        with contextlib.closing(store.Store(Path(self.home) / store.NAME)) as opened:
            opened.db.execute(
                "INSERT INTO dials VALUES"
                " ('d1', 'first', 'k1', ?, '+1', 'sent', NULL, NULL, 1.0, '1')",
                (NUMBER,),
            )
            told = await self.stopped(await self.launched(self.home, self.free_port()))
            self.assertIn(f"another service runs on {self.home}", told)
            self.assertEqual(
                opened.db.execute("SELECT run FROM service").fetchall(), [(self.run,)]
            )
            self.assertEqual(
                opened.db.execute("SELECT state FROM dials").fetchall(), [("sent",)]
            )
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        self.assertEqual((await self.first.get("/v1/calls"))[1]["run"], self.run)

    async def test_a_service_starts_after_one_that_was_killed(self):
        await self.up()
        process = await self.serving()
        process.kill()
        await process.communicate()
        port = self.free_port()
        await self.launched(self.home, port)
        self.url = f"http://127.0.0.1:{port}"
        async with asyncio.timeout(WAIT * 5):
            while True:
                with contextlib.suppress(ClientConnectionError):
                    _, listing = await self.first.get("/v1/calls")
                    break
                await asyncio.sleep(0.05)
        self.assertGreater(listing["run"], self.run)

    async def test_the_commands_go_on_beside_a_service(self):
        phone = await self.up()
        await self.serving()
        for argv in (["deny", NUMBER], ["block", NUMBER], ["allow", NUMBER], ["list"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["--state-dir", self.home, *argv]), 0)
        phone.call("c7", "ringing", NUMBER)
        await self.rung()

    async def test_a_service_without_its_directory_says_so(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory())) / "none"
        told = await self.stopped(await self.launched(str(state), self.free_port()))
        self.assertEqual(told, f"{state} is no directory\n")
        self.assertFalse(state.exists())

    async def test_a_service_whose_port_is_taken_writes_nothing(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        with socket.create_server(("127.0.0.1", 0)) as taken:
            process = await self.launched(state, taken.getsockname()[1])
            await self.stopped(process)
        self.assertFalse((Path(state) / store.NAME).exists())

    async def test_a_service_that_ends_before_it_serves_fails_the_wait_for_it(self):
        with self.assertRaisesRegex(AssertionError, "ended before it wrote"):
            await self.serving("--no-such-flag")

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
        answering = asyncio.create_task(self.first.answer())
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
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        old = await self.first.talk()
        self.assertLessEqual(await self.starts(link, old), 200)
        new = await self.second.take()
        self.assertEqual(await self.closing(old), (4005, "taken"))
        self.assertGreater(await self.starts(link, new), 200)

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
            await self.first.dial(NUMBER), (403, error("dial_not_allowed"))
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
            await self.second.dial(NUMBER, "k2"), (429, error("dial_limit"))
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
                await self.first.dial(number), (403, error("number_not_allowed"))
            )
        placing = asyncio.create_task(self.first.dial("+12025550100"))
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual((asked["type"], asked["number"]), ("dial", "+12025550100"))
        placing.cancel()

    async def test_the_national_prefix_that_the_host_names_is_taken_off(self):
        self.path.write_text(json.dumps(DIALS))
        self.assertTrue(self.owner.load())
        phone = await self.up()
        await self.serving("--dial=first=any", "--country=+1", "--national-prefix=1")
        placing = asyncio.create_task(self.first.dial("1 (555) 010-0123"))
        asked = await phone.receive()
        assert asked is not None
        self.assertEqual((asked["type"], asked["number"]), ("dial", NUMBER))
        placing.cancel()
        block = ["--state-dir", str(self.home), "block", "1 (555) 010-0123"]
        self.assertEqual(cli.main(block), 0)
        self.assertEqual(
            await self.first.dial("1 555 010 0123", "blocked"),
            (403, error("number_not_allowed")),
        )

    async def read(self, process: asyncio.subprocess.Process, text: bytes) -> bytes:
        assert process.stderr is not None
        async with asyncio.timeout(WAIT * 5):
            while text not in (line := await process.stderr.readline()):
                assert line, f"the service ended before it wrote {text!r}"
        return line

    def kept(self) -> list[tuple[Recording, str]]:
        with recordings_in(self.home) as kept:
            return [(row, kept.verify(row)) for row in kept.all()]

    def notes(self) -> list[tuple[str, str, str]]:
        return [
            (record["args"]["event"], record["args"]["file"], record["ref"])
            for record in self.recorded.records("op")
            if record["op"] == "call.recording"
        ]

    def exports(self) -> list[tuple[str, str, str]]:
        return [note for note in self.notes() if note[0] == "exported"]

    def operator(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["--state-dir", self.home, "recordings", *argv])
        return status, out.getvalue(), err.getvalue()

    async def test_the_operator_lists_verifies_and_exports_a_recording(self):
        link = await self.sounding()
        phone = await self.up()
        process = await self.serving()
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        ws = await self.first.talk()
        await self.starts(link, ws)
        await ws.send_bytes(b"\x11\x22" * 800)
        for _ in range(10):
            await link.exchange(bytes(320))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=9)
        closed = await self.read(process, b"recording 1 of call c7: closed")
        self.assertIn(
            b"closed, 0.0 s dropped, 0.0 s missing, client first, sent, 0.2 s,", closed
        )
        async with asyncio.timeout(WAIT):
            while "noted" not in (listed := self.operator("list"))[1]:
                await asyncio.sleep(0.01)
        self.assertRegex(
            listed[1],
            r"^1 c7 first sent \d{4}-\d\d-\d\dT[\d:]+\+00:00 0\.2 0\.0 0\.0 closed noted\n$",
        )
        self.assertEqual(self.operator("list", "--call", "c8"), (0, "", ""))
        self.assertEqual(self.operator("verify"), (0, "1 ok\n", ""))
        file = Path(self.home) / "recordings" / "1.flac"
        flags = ("--adapter=agent", f"--socket={self.socket}")
        status, printed, error = await asyncio.to_thread(
            self.operator, "export", "1", *flags
        )
        self.assertEqual((status, error), (0, ""))
        self.assertEqual(base64.b64decode(printed), file.read_bytes())
        sha = "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
        self.assertEqual(
            self.notes(),
            [("closed", sha, "recording:1"), ("exported", sha, "recording:1")],
        )
        status, printed, error = await asyncio.to_thread(
            self.operator, "export", "1", "--adapter=agent", "--socket=/nowhere"
        )
        self.assertEqual((status, printed), (1, ""))
        self.assertIn("the owner did not record the export", error)
        whole = file.read_bytes()
        file.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
        self.assertEqual(self.operator("verify", "1"), (1, "1 file differs\n", ""))
        status, printed, error = await asyncio.to_thread(
            self.operator, "export", "1", *flags
        )
        self.assertEqual((status, printed), (1, ""))
        self.assertIn("file differs", error)
        self.assertEqual(len(self.exports()), 1)

    async def test_an_operator_sees_a_loss_wherever_they_meet_the_recording(self):
        self.users.connect_as("agent")
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        state = Path(self.home)
        unknown = f"cut short ({UNTOLD}), 0.0 s dropped, unknown missing"
        counted = "cut short (the owner exchanged {} samples, and the file holds 481)"
        longer = f"{counted.format(641)}, 0.0 s dropped, <0.1 s missing"
        shorter = f"{counted.format(321)}, 0.0 s dropped, unknown missing"
        silent = "closed, <0.1 s dropped, 0.0 s missing"
        cut = {"state": "cut", "dropped": 0}
        kept = {"state": "closed", "dropped": 160, "missing": 0}
        rows = (
            (None, [], "0.0 ? cut", unknown, cut),
            (641, [], "0.0 <0.1 cut", longer, cut | {"missing": 160}),
            (321, [], "0.0 ? cut", shorter, cut),
            (481, [[0, 160]], "<0.1 0.0 closed", silent, kept),
        )
        with recordings_in(self.home) as tapes:
            for told, gaps, *_ in rows:
                tape = tapes.start("c7", "first", "sent", 8000, 1000.0)
                tape.exchanged(b"\x11\x22" * 481, bytes(962))
                tape.gaps = gaps
                tapes.end(tape, 1001.0, told)
        listed = self.operator("list")[1].splitlines()
        for id, (_, _, shown, condition, noted) in enumerate(rows, 1):
            with self.subTest(id=id):
                self.assertTrue(
                    listed[id - 1].endswith(f" 0.1 {shown} waiting"), listed[id - 1]
                )
                self.assertEqual(
                    self.operator("verify", str(id)), (0, f"{id} ok, {condition}\n", "")
                )
                status, printed, error = await asyncio.to_thread(
                    self.operator,
                    "export",
                    str(id),
                    "--adapter=agent",
                    f"--socket={self.socket}",
                )
                self.assertEqual(
                    (status, error),
                    (0, f"recording {id} is not whole: {condition}\n"),
                )
                self.assertEqual(
                    base64.b64decode(printed),
                    (state / "recordings" / f"{id}.flac").read_bytes(),
                )
                args = self.recorded.records("op")[-1]["args"]
                said = {k: v for k, v in args.items() if k in kept}
                self.assertEqual(said, noted)
        file = state / "recordings" / "2.flac"
        for end, stop in (
            ("the owner did not record the export", lambda: None),
            ("the recording did not verify", file.unlink),
        ):
            with self.subTest(end=end):
                stop()
                status, printed, error = await asyncio.to_thread(
                    self.operator, "export", "2", "--adapter=agent", "--socket=/nowhere"
                )
                self.assertEqual((status, printed), (1, ""))
                self.assertIn(f"recording 2 is not whole: {longer}\n", error)
                self.assertIn(end, error)

    async def test_an_operator_does_not_name_the_owner_of_an_export(self):
        self.users.connect_as("agent")
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        with recordings_in(self.home) as tapes:
            tape = tapes.start("c7", "first", "sent", 8000, 1000.0)
            tape.exchanged(b"", bytes(320))
            tapes.end(tape, 1001.0, tape.frames)
        reading, writing = os.pipe()
        self.addCleanup(os.close, reading)
        self.addCleanup(os.close, writing)
        for flags in (
            ("--adapter=agent", f"--socket={self.socket}"),
            (f"--socket={self.socket}",),
            ("--adapter=agent",),
        ):
            with (
                self.subTest(flags=flags),
                mock.patch.dict(os.environ, {COMMAND_FD: str(writing)}),
            ):
                status, printed, error = await asyncio.to_thread(
                    self.operator, "export", "1", *flags
                )
                self.assertEqual((status, printed), (1, ""))
                self.assertIn("the owner of the service", error)
        self.assertEqual(self.notes(), [])

    async def test_an_export_that_the_audit_holds_prints_a_file_that_expired(self):
        self.users.connect_as("agent")
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        state = Path(self.home)
        with recordings_in(self.home) as tapes:
            tape = tapes.start("c7", "first", "sent", 8000, 1000.0)
            tape.exchanged(b"\x11\x22" * 160, bytes(320))
            tapes.end(tape, 1001.0, tape.frames)
        file = state / "recordings" / "1.flac"
        whole = file.read_bytes()
        note = calls.recording

        async def expires(*said: Any) -> None:
            file.unlink()
            await note(*said)

        with mock.patch.object(calls, "recording", expires):
            status, printed, error = await asyncio.to_thread(
                self.operator,
                "export",
                "1",
                "--adapter=agent",
                f"--socket={self.socket}",
            )
        self.assertEqual((status, error), (0, ""))
        self.assertEqual(base64.b64decode(printed), whole)
        self.assertEqual(len(self.exports()), 1)

    async def test_a_service_that_was_killed_closes_its_recording_at_the_next_start(
        self,
    ):
        link = await self.sounding()
        phone = await self.up()
        process = await self.serving()
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        ws = await self.first.talk()
        await self.starts(link, ws)
        await ws.send_bytes(b"\x11\x22" * 800)
        for _ in range(10):
            await link.exchange(bytes(320))
        await asyncio.sleep(0.2)
        process.kill()
        await process.wait()
        await asyncio.sleep(0.3)
        self.assertEqual([row.state for row, _ in self.kept()], ["open"])
        again = await self.launched(self.home, self.free_port())
        await self.read(again, b"1 recordings were open when the service stopped")
        async with asyncio.timeout(WAIT):
            while not (kept := self.kept())[0][0].noted:
                await asyncio.sleep(0.01)
        ((row, verdict),) = kept
        written = (Path(self.home) / "recordings" / "1.flac").stat().st_mtime
        self.assertEqual((row.state, row.frames, row.ended), ("cut", 1601, written))
        self.assertEqual(verdict, "ok")

    async def test_a_service_that_is_stopped_closes_its_recording_first(self):
        link = await self.sounding()
        phone = await self.up()
        late = Path(self.enterContext(tempfile.TemporaryDirectory())) / "flac"
        late.write_text(f'#!/bin/sh\n{shutil.which("flac")} "$@" && sleep 0.5\n')
        late.chmod(0o700)
        path = os.pathsep.join((str(late.parent), os.environ["PATH"]))
        with mock.patch.dict(os.environ, {"PATH": path}):
            process = await self.serving(alone=True)
        phone.call("c7", "ringing", NUMBER)
        await self.rung()
        answering = asyncio.create_task(self.first.answer())
        await self.settle(phone, "answer")
        self.assertEqual((await answering)[0], 200)
        phone.call("c7", "active", NUMBER)
        ws = await self.first.talk()
        await self.starts(link, ws)
        for _ in range(10):
            await link.exchange(bytes(320))
            self.assertEqual(await self.told(ws), bytes(320))
        async with asyncio.timeout(WAIT):
            while not (Path(self.home) / "recordings" / "1.flac").exists():
                await asyncio.sleep(0.01)
        os.killpg(process.pid, signal.SIGTERM)
        async with asyncio.timeout(WAIT * 4):
            self.assertEqual(await process.wait(), 0)
        ((row, verdict),) = self.kept()
        self.assertEqual((row.state, row.frames, row.noted), ("cut", 1601, None))
        self.assertEqual((row.told, row.reason), (None, UNTOLD))
        self.assertEqual(verdict, "ok")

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
                line = await example.stdout.readline()
                assert line, printed
                printed += line


del Commands, Service

if __name__ == "__main__":
    unittest.main()
