import asyncio
import contextlib
import io
import json
import os
import shlex
import subprocess
import tempfile
import time
import traceback
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from fakepicture import JPEG
from test_audit import KEY, Clock, at
from test_maintenance import Operated

from puppetroid import adb, cli
from puppetroid import audit as audit_module
from puppetroid.adb import Adb, TimedOut
from puppetroid.audit import (
    SCOPE,
    Audit,
    Gone,
    Held,
    Ledger,
    OpRecord,
    Output,
    Picture,
    Scope,
)
from puppetroid.config import ConfigError, parse_config

ARGV = ["sh", "-c", "input text in-the-argv"]
STDIN = "input text in-the-stdin\n"
CODE = "d(text='x').set_text('in-the-script')"
SAID = subprocess.CompletedProcess(ARGV, 3, "제목 <&> \x01\n\n", "a warning\n")


class Code(Operated):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sinks = self.recorded.to_real_sinks(self)
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        self.ledger = ledger
        self.answer = SAID

    def held(self) -> Held:
        held = self.recorded.audit.content(self.maintenance()[-1]["id"])
        assert isinstance(held, Held), held
        return held

    async def command(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        self.users.connect_as("alice")
        named = ["--socket", str(self.socket)]
        verb, *rest = argv
        line = [verb, *rest, *named] if verb == "audit" else [verb, *named, *rest]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(cli.main, line)
        return status, out.getvalue(), err.getvalue()

    async def test_what_a_command_gave_is_kept_as_its_caller_got_it(self):
        answer = await self.shell_as("alice", argv=ARGV, stdin=STDIN)
        held = self.held()
        self.assertEqual(
            held.output, Output(answer["result"]["stdout"], answer["result"]["stderr"])
        )
        self.assertEqual(held.output, Output(SAID.stdout, SAID.stderr))
        self.assertEqual(len(self.ran), 1)
        for said in (b"a warning", "제목".encode(), b"\\uc81c"):
            self.assertNotIn(said, self.sinks())

    async def test_what_a_caller_runs_is_in_the_content_alone(self):
        await self.shell_as("alice", argv=ARGV, stdin=STDIN)
        self.assertEqual(self.held().content["args"], {"argv": ARGV, "stdin": STDIN})
        hashed, joined = self.recorded.audit.hash, shlex.join(ARGV)
        self.assertEqual(
            self.maintenance()[-1]["args"],
            {
                "argv": hashed(joined),
                "argv_len": len(joined),
                "stdin": hashed(STDIN),
                "stdin_len": len(STDIN),
            },
        )
        alice = await self.peer("alice")
        await alice.call("lease.open", script=CODE)
        self.assertEqual(self.held().content["args"], {"script": CODE})
        self.assertNotIn(b"in-the-", self.sinks())

    async def test_a_refused_command_and_script_are_in_the_content_too(self):
        texts = await self.peer("texts", "texts")
        await texts.request("device.shell", argv=ARGV, stdin=STDIN)
        self.assertEqual(self.held().content["args"], {"argv": ARGV, "stdin": STDIN})
        self.assertIsNone(self.held().output)
        await self.shell_as("alice", argv=["in-the-argv", 5], stdin=STDIN)
        await self.shell_as("alice", argv="in-the-argv")
        self.assertNotIn(b"in-the-", self.sinks())

    async def test_a_command_without_output_has_none_in_its_content(self):
        self.answer = subprocess.CompletedProcess(ARGV, 0, "", "")
        await self.shell_as("alice", argv=ARGV)
        self.assertIsNone(self.held().output)
        self.assertEqual(list(self.ledger.directory.glob("outputs-*")), [])

    async def test_output_too_long_to_give_is_not_kept(self):
        self.answer = subprocess.CompletedProcess(ARGV, 0, "x" * 600000, "")
        answer = await self.shell_as("alice", argv=ARGV)
        self.assertFalse(answer["ok"])
        self.assertIsNone(self.held().output)

    def fail_while_it_runs(self) -> None:
        def shell(
            device: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            self.ledger.directory.chmod(0o500)
            self.addCleanup(self.ledger.directory.chmod, 0o700)
            return SAID

        self.owner.shell = shell

    async def test_output_that_cannot_be_kept_is_not_given(self):
        self.fail_while_it_runs()
        answer = await self.shell_as("alice", argv=ARGV)
        self.assertEqual(
            answer, {"ok": True, "result": {"status": 3, "unread": "not_recorded"}}
        )

    async def test_the_cli_says_that_the_command_ran_when_its_output_is_not_given(self):
        self.fail_while_it_runs()
        status, out, err = await self.command("shell", "--", *ARGV)
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertIn("the command ran and gave status 3", err)

    async def test_a_script_that_cannot_be_kept_does_not_run(self):
        self.ledger.directory.chmod(0o500)
        self.addCleanup(self.ledger.directory.chmod, 0o700)
        alice = await self.peer("alice")
        answer = await alice.request("lease.open", script=CODE)
        self.assertIn("audit unavailable", answer["error"])
        self.ledger.directory.chmod(0o700)
        other = await self.peer("alice")
        await other.call("access.list")
        self.assertTrue((await other.request("lease.open", wait=0))["ok"])

    async def test_a_command_is_refused_while_the_audit_takes_nothing(self):
        self.fail_while_it_runs()
        await self.shell_as("alice", argv=ARGV)
        del self.owner.shell
        self.owner.shell = self.shell
        self.assertIn(
            "audit unavailable", (await self.shell_as("alice", argv=ARGV))["error"]
        )
        self.assertEqual(self.ran, [])

    async def test_audit_show_prints_the_command_and_its_output(self):
        await self.shell_as("alice", argv=ARGV, stdin=STDIN)
        id = self.maintenance()[-1]["id"]
        status, out, err = await self.command("audit", "show", str(id))
        self.assertEqual((status, err), (cli.NO_DIFF, ""))
        shown = json.loads(out)
        self.assertEqual(shown["content"]["args"]["argv"], ARGV)
        self.assertEqual(
            shown["output"], {"stdout": SAID.stdout, "stderr": SAID.stderr}
        )

    async def test_audit_show_reads_an_output_as_long_as_a_response(self):
        stdout = "가" * 170000
        self.answer = subprocess.CompletedProcess(ARGV, 0, stdout, "")
        argv = ["echo", "x" * 100000]
        ran = await self.command("shell", "--", *argv)
        self.assertEqual(ran, (0, stdout, ""))
        id = self.maintenance()[-1]["id"]
        _, out, _ = await self.command("audit", "show", str(id))
        self.assertEqual(json.loads(out)["output"]["stdout"], stdout)

    async def test_audit_show_still_prints_the_command_of_a_lost_output(self):
        await self.shell_as("alice", argv=ARGV)
        id = self.maintenance()[-1]["id"]
        [path] = self.ledger.directory.glob("outputs-*/*")
        for spoil, why in (
            (lambda: path.write_bytes(b"{}"), "the output was changed"),
            (lambda: path.chmod(0), "the output cannot be read: Permission denied"),
            (path.unlink, "the output is no longer kept"),
        ):
            with self.subTest(why=why):
                spoil()
                status, out, _ = await self.command("audit", "show", str(id))
                self.assertEqual(status, cli.NO_DIFF)
                shown = json.loads(out)
                self.assertEqual(shown["lost"], why)
                self.assertNotIn("output", shown)
                self.assertEqual(shown["content"]["args"]["argv"], ARGV)


class Command(unittest.TestCase):
    def test_the_adb_record_names_a_command_by_the_hash_of_its_op(self):
        lines: list[str] = []
        audit = Audit(KEY, [lambda line, _: lines.append(line)])
        token = SCOPE.set(Scope(audit, None, []))
        self.addCleanup(SCOPE.reset, token)
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(adb, "run", return_value=done) as run:
            Adb("phone", "SERIAL").run_shell(ARGV, STDIN)
        sent = f"export PUPPETROID_SHELL=1; {shlex.join(ARGV)}"
        self.assertEqual(run.call_args.args[0][3:], ["shell", sent])
        [record] = [json.loads(line) for line in lines]
        kept = audit.args("device.shell", {"argv": ARGV})
        self.assertEqual(record["argv"], ["shell", kept["argv"]])

    def test_a_command_past_its_timeout_is_in_no_traceback(self):
        late = subprocess.TimeoutExpired(["adb", "shell", *ARGV], 1)
        with (
            mock.patch.object(adb, "run", side_effect=late),
            mock.patch.object(time, "sleep"),
            self.assertRaises(TimedOut) as raised,
        ):
            Adb("phone", "SERIAL").run_shell(ARGV, STDIN)
        shown = "".join(traceback.format_exception(raised.exception))
        self.assertNotIn("in-the-argv", shown)
        self.assertNotIn("SERIAL", shown)


class Limits(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "a"
        self.clock = Clock(at(2026, 12, 1))
        self.lines: list[str] = []
        self.open()

    def open(self) -> None:
        ledger = Ledger(self.directory, log=lambda line: None)
        self.addCleanup(ledger.close)
        self.audit = Audit(
            KEY,
            [lambda line, _: self.lines.append(line)],
            last=ledger.last(),
            clock=self.clock,
            ledger=ledger,
        )

    def run_one(self, said: str) -> int:
        record = OpRecord("cli:1", "phone", "device.shell", {}, None, "exit 0", 1)
        id = self.audit.record(record, None, Output(said, ""))
        self.assertIsNone(self.audit.settled(id).result(5))
        return id

    def outputs(self, ids: Sequence[int]) -> list[bool]:
        kept: list[bool] = []
        for id in ids:
            held = self.audit.content(id)
            assert isinstance(held, Held), held
            kept.append(held.output is not None)
        return kept

    def test_the_oldest_outputs_go_as_soon_as_the_limit_is_passed(self):
        self.audit.keep(30, 10**9, 3 * 4096)
        ids = [self.run_one(f"{n}") for n in range(5)]
        self.assertEqual(self.outputs(ids), [False, False, True, True, True])
        self.audit.expire()
        record = json.loads(self.lines[-1])
        self.assertEqual(
            {name: record[name] for name in ("kind", "event", "count")},
            {"kind": "outputs", "event": "deleted", "count": 2},
        )

    def test_a_start_counts_what_is_there(self):
        ids = [self.run_one(f"{n}") for n in range(3)]
        self.audit.stop()
        self.open()
        self.audit.keep(30, 10**9, 3 * 4096)
        ids.append(self.run_one("new"))
        self.assertEqual(self.outputs(ids), [False, True, True, True])

    def spoiled(self) -> tuple[list[int], Path]:
        ids = [self.run_one(f"{n}") for n in range(3)]
        oldest = min(
            self.directory.glob("outputs-*/*"), key=lambda p: p.stat().st_mtime_ns
        )
        return ids, oldest

    def on_disk(self) -> int:
        return len(list(self.directory.glob("outputs-*/*")))

    def test_an_output_that_cannot_be_deleted_does_not_keep_the_next_ones(self):
        _, oldest = self.spoiled()
        unlink = Path.unlink

        def held(path: Path, missing_ok: bool = False) -> None:
            if path == oldest:
                raise OSError("held")
            unlink(path, missing_ok)

        self.audit.keep(30, 10**9, 2 * 4096)
        with mock.patch.object(Path, "unlink", held):
            self.audit.expire()
        self.assertTrue(oldest.exists())
        self.assertEqual(self.on_disk(), 2)

    def test_what_was_just_given_stays_when_nothing_older_can_go(self):
        self.spoiled()
        self.audit.keep(30, 10**9, 4096)
        with mock.patch.object(Path, "unlink", side_effect=OSError("held")):
            self.audit.expire()
        unlink, old = Path.unlink, set(self.directory.glob("outputs-*/*"))

        def held(path: Path, missing_ok: bool = False) -> None:
            if path in old:
                raise OSError("held")
            unlink(path, missing_ok)

        with mock.patch.object(Path, "unlink", held):
            given = self.run_one("new")
        self.assertEqual(self.outputs([given]), [True])

    def test_a_stop_records_what_was_deleted_before_it(self):
        self.audit.keep(30, 10**9, 4096)
        for n in range(3):
            self.run_one(f"{n}")
        self.audit.stop()
        record = json.loads(self.lines[-1])
        self.assertEqual((record["kind"], record["count"]), ("outputs", 2))
        last = next(iter(self.directory.glob("metadata-*"))).read_text().splitlines()
        self.assertEqual(json.loads(last[-1]), record)

    def test_a_file_that_the_disk_took_without_its_directory_counts(self):
        self.audit.keep(30, 10**9, 2 * 4096)
        self.run_one("0")
        fsync, calls = os.fsync, iter(range(9))

        def second_fails(fd: int) -> None:
            if next(calls) == 1:
                raise OSError("no directory")
            fsync(fd)

        record = OpRecord("cli:1", "phone", "device.shell", {}, None, "exit 0", 1)
        with mock.patch.object(audit_module.os, "fsync", second_fails):
            id = self.audit.record(record, None, Output("1", ""))
            self.assertIsNotNone(self.audit.settled(id).result(5))
        self.run_one("2")
        self.assertEqual(self.on_disk(), 2)

    def test_a_day_that_could_not_be_read_counts_once_it_can(self):
        day = self.directory / "outputs-2026-11-30"
        day.mkdir()
        (day / "old.json").write_bytes(b"old")
        day.chmod(0)
        self.addCleanup(lambda: day.exists() and day.chmod(0o700))
        self.audit.keep(30, 10**9, 4096)
        self.audit.expire()
        ids = [self.run_one(f"{n}") for n in range(3)]
        self.assertEqual(self.outputs(ids), [False, False, True])
        day.chmod(0o700)
        self.audit.expire()
        self.assertFalse((day / "old.json").exists())
        self.assertEqual(self.outputs(ids), [False, False, True])

    def test_a_part_that_becomes_a_file_counts_once(self):
        self.run_one("0")
        whole = self.run_one("1")
        path = max(
            self.directory.glob("outputs-*/*"), key=lambda p: p.stat().st_mtime_ns
        )
        path.rename(path.with_suffix(".part"))
        self.audit.stop()
        self.open()
        self.audit.keep(30, 10**9, 2 * 4096)
        self.audit.expire()
        again = self.run_one("1")
        self.assertEqual(self.outputs([whole, again]), [True, True])
        self.assertEqual(self.on_disk(), 2)

    def test_outputs_take_no_room_from_the_pictures(self):
        self.audit.keep(30, 4096, 4096)
        record = OpRecord("adapter:a", "phone", "screen.capture", {}, None, "ok", 1)
        taken = self.audit.record(record, None, Picture(JPEG))
        for n in range(5):
            self.run_one(f"{n}")
        held = self.audit.content(taken)
        assert isinstance(held, Held)
        self.assertEqual(held.picture, JPEG)

    def test_outputs_go_with_the_content_of_their_day(self):
        self.audit.keep(2, 10**9, 10**9)
        id = self.run_one("old")
        self.clock.now = at(2026, 12, 4)
        self.audit.expire()
        self.assertIsInstance(self.audit.content(id), Gone)
        self.assertEqual(list(self.directory.glob("outputs-*")), [])

    def test_the_bytes_of_the_outputs_are_a_setting(self):
        config: dict[str, Any] = {"version": 1, "devices": {}}
        self.assertEqual(parse_config(config).output_bytes, 500_000_000)
        kept = config | {"audit": {"outputBytes": 10_000_000}}
        self.assertEqual(parse_config(kept).output_bytes, 10_000_000)
        with self.assertRaises(ConfigError):
            parse_config(config | {"audit": {"outputBytes": 9_999_999}})


if __name__ == "__main__":
    unittest.main()
