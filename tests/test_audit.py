import calendar
import contextlib
import errno
import hashlib
import io
import json
import os
import socket
import tempfile
import threading
import time
import types
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from credentials import credentials

from puppetroid import audit
from puppetroid import socket as socket_module
from puppetroid.adb import Adb
from puppetroid.audit import (
    Audit,
    Broken,
    Gone,
    Held,
    Intact,
    Journal,
    LeaseRecord,
    Ledger,
    LinkRecord,
    OpRecord,
    RunRecord,
    verify,
)
from puppetroid.owner import open_audit

KEY = b"a host secret"
NUMBER = "+15550100123"
TEXT = "meet me at the north gate"
TOKEN = "a-token-made-for-this-test"
ADDRESS = "localabstract:puppetroid-0123456789abcdef0123456789abcdef"
RECEIVER = "org.example.companion/.Receiver"


def at(year: int, month: int, day: int = 1) -> float:
    return float(calendar.timegm((year, month, day, 12, 0, 0)))


class Clock:
    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Records(unittest.TestCase):
    def setUp(self):
        self.lines: list[str] = []
        self.audit = Audit(KEY, [lambda line, time: self.lines.append(line)])

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.lines]

    def test_an_op_record_names_who_did_what_to_which_phone_with_which_result(self):
        self.audit.clock = Clock(1797750116.6534)
        self.audit.record(
            OpRecord(
                peer="adapter:sms",
                device="phone",
                op="sms.send",
                args=self.audit.args("sms.send", {"address": NUMBER, "text": TEXT}),
                ref="outbox:57",
                result="executed",
                ms=812,
            )
        )
        [record] = self.records()
        self.assertEqual(
            {k: v for k, v in record.items() if k != "args"},
            {
                "id": 1,
                "time": 1797750116.653,
                "prev": None,
                "kind": "op",
                "peer": "adapter:sms",
                "device": "phone",
                "op": "sms.send",
                "ref": "outbox:57",
                "result": "executed",
                "ms": 812,
            },
        )
        self.assertEqual(set(record["args"]), {"address", "text", "text_len"})
        self.assertEqual(record["args"]["text_len"], len(TEXT))

    def test_an_op_record_names_the_claim_that_the_op_needed(self):
        refused = "error: adapter 'summary' holds no claim sms"
        self.audit.record(
            OpRecord("adapter:summary", "phone", "sms.send", {}, None, refused, 0)
        )
        self.audit.record(
            OpRecord(
                "adapter:summary",
                "phone",
                "sms.send",
                {},
                None,
                refused,
                0,
                claim="sms",
            )
        )
        without, named = self.records()
        self.assertNotIn("claim", without)
        self.assertEqual((named["result"], named["claim"]), (refused, "sms"))
        self.assertEqual(list(named)[-1], "claim")

    def test_each_kind_has_its_name_and_fields(self):
        self.audit.record(LeaseRecord("adapter:test", "phone", "opened", timeout=30))
        self.audit.record(
            LeaseRecord("adapter:test", "phone", "ended", why="the lease was closed")
        )
        self.audit.record(LinkRecord("phone", "up", session="s1"))
        self.audit.record(LinkRecord("phone", "closed", why="the companion closed"))
        self.audit.record(RunRecord("phone", "start"))
        self.audit.record(RunRecord("phone", "end", findings=2, ms=40))
        kept = [
            {k: v for k, v in r.items() if k not in ("id", "time", "prev")}
            for r in self.records()
        ]
        self.assertEqual(
            kept,
            [
                {
                    "kind": "lease",
                    "peer": "adapter:test",
                    "device": "phone",
                    "event": "opened",
                    "timeout": 30,
                },
                {
                    "kind": "lease",
                    "peer": "adapter:test",
                    "device": "phone",
                    "event": "ended",
                    "why": "the lease was closed",
                },
                {"kind": "link", "device": "phone", "event": "up", "session": "s1"},
                {
                    "kind": "link",
                    "device": "phone",
                    "event": "closed",
                    "why": "the companion closed",
                },
                {"kind": "run", "device": "phone", "event": "start"},
                {
                    "kind": "run",
                    "device": "phone",
                    "event": "end",
                    "findings": 2,
                    "ms": 40,
                },
            ],
        )

    def test_ids_count_up_and_each_record_names_the_hash_of_the_line_before(self):
        for _ in range(3):
            self.audit.record(RunRecord("phone", "start"))
        self.assertEqual([r["id"] for r in self.records()], [1, 2, 3])
        lines = [line.encode() for line in self.lines]
        self.assertEqual(verify([("2026-12", lines)]), Intact(1, 3, False))
        self.assertEqual(
            self.records()[2]["prev"],
            "sha256:" + hashlib.sha256(self.lines[1].encode()).hexdigest(),
        )

    def test_a_sink_that_fails_does_not_stop_the_others(self):
        logged: list[str] = []

        def broken(line: str, time: float) -> None:
            raise OSError("no space left on device")

        lines: list[str] = []
        both = Audit(
            KEY, [broken, lambda line, time: lines.append(line)], log=logged.append
        )
        both.record(RunRecord("phone", "start"))
        self.assertEqual(len(lines), 1)
        self.assertIn("no space left on device", logged[0])


class Chain(unittest.TestCase):
    def lines(self, count: int) -> list[bytes]:
        lines: list[str] = []
        recorder = Audit(KEY, [lambda line, time: lines.append(line)])
        for _ in range(count):
            recorder.record(RunRecord("phone", "start"))
        return [line.encode() for line in lines]

    def test_records_from_many_threads_keep_one_chain(self):
        lines: list[bytes] = []

        def sink(line: str, at: float) -> None:
            time.sleep(0.0001)
            lines.append(line.encode())

        recording = Audit(KEY, [sink])
        together = threading.Barrier(8)

        def record() -> None:
            together.wait()
            for _ in range(50):
                recording.record(RunRecord("phone", "start"))

        threads = [threading.Thread(target=record) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(
            [json.loads(line)["id"] for line in lines], list(range(1, 401))
        )
        self.assertIsInstance(verify([("2026-12", lines)]), Intact)

    def test_an_unchanged_chain_verifies(self):
        self.assertEqual(verify([("2026-12", self.lines(5))]), Intact(1, 5, False))

    def test_a_removed_line_is_named_as_the_missing_id(self):
        lines = self.lines(5)
        del lines[2]
        self.assertEqual(verify([("2026-12", lines)]).id, 3)

    def test_a_changed_line_is_named_by_its_id(self):
        lines = self.lines(3)
        lines[0] = lines[0].replace(b'"phone"', b'"other"')
        self.assertEqual(verify([("2026-12", lines)]).id, 1)


GET_STATE = ("get-state",)
DUMPSYS = ("shell", "dumpsys", "SurfaceFlinger", "--displays")
PS = ("shell", "ps", "-A", "-o", "PID,ARGS")
START = 1797750000.0


class Folds(unittest.TestCase):
    def setUp(self):
        self.lines: list[str] = []
        self.clock = Clock(START)
        self.audit = Audit(
            KEY, [lambda line, time: self.lines.append(line)], clock=self.clock
        )

    def ran(
        self,
        argv: tuple[str, ...],
        status: int | str = 0,
        ms: int = 5,
        device: str = "phone",
        parent: int | None = None,
        ids: list[int] | None = None,
    ) -> None:
        token = audit.SCOPE.set(audit.Scope(self.audit, parent, ids))
        try:
            audit.ran(device, "shell", argv, status, ms)
        finally:
            audit.SCOPE.reset(token)
        self.clock.now += 10

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.lines]

    def counted(self) -> dict[tuple[str, ...], int]:
        counts: dict[tuple[str, ...], int] = {}
        for record in self.records():
            argv = tuple(record["argv"])
            counts[argv] = counts.get(argv, 0) + record.get("count", 1)
        return counts

    def test_a_thousand_polls_leave_few_records_that_count_each_command(self):
        for poll, most in (((PS,), 2), ((GET_STATE, DUMPSYS), 4)):
            with self.subTest(poll=poll):
                self.setUp()
                for _ in range(1000):
                    for argv in poll:
                        self.ran(argv)
                self.audit.stop()
                self.assertLessEqual(len(self.lines), most)
                self.assertEqual(self.counted(), dict.fromkeys(poll, 1000))
                ids = [record["id"] for record in self.records()]
                self.assertEqual(ids, list(range(1, len(ids) + 1)))
                lines = [line.encode() for line in self.lines]
                self.assertIsInstance(verify([("2026-12", lines)]), Intact)

    def test_the_first_command_is_written_at_once_and_its_repeats_folded(self):
        self.ran(PS, ms=5)
        self.assertEqual(len(self.lines), 1)
        self.ran(PS, ms=9)
        self.ran(PS, ms=7)
        self.assertEqual(len(self.lines), 1)
        self.audit.stop()
        first, folded = self.records()
        self.assertNotIn("count", first)
        self.assertEqual(
            {k: folded[k] for k in ("argv", "status", "ms", "count", "first", "last")},
            {
                "argv": list(PS),
                "status": 0,
                "ms": 9,
                "count": 2,
                "first": START + 10,
                "last": START + 20,
            },
        )

    def test_a_changed_status_is_written_at_once_after_the_folded_repeats(self):
        for _ in range(3):
            self.ran(GET_STATE)
        self.ran(GET_STATE, status=1)
        self.assertEqual(
            [(r["status"], r.get("count")) for r in self.records()],
            [(0, None), (0, 2), (1, None)],
        )

    def test_folded_repeats_are_written_once_the_first_is_an_hour_old(self):
        self.ran(PS)
        self.ran(PS)
        self.clock.now = START + 10 + 3599
        self.audit.flush(3600)
        self.assertEqual(len(self.lines), 1)
        self.clock.now = START + 10 + 3600
        self.audit.flush(3600)
        self.assertEqual(self.records()[1]["count"], 1)
        self.ran(PS)
        self.assertEqual(len(self.lines), 2)
        self.audit.stop()
        self.assertEqual(self.counted(), {PS: 3})

    def test_ten_thousand_requests_without_a_client_are_one_record_a_minute(self):
        for minute in range(2):
            for _ in range(10000):
                self.audit.turn_away()
            self.clock.now += 59
            self.assertEqual(len(self.lines), minute)
            self.audit.flush(3600)
        self.audit.flush(3600)
        self.audit.turn_away()
        self.audit.stop()
        self.assertEqual(
            [
                {k: r[k] for k in ("kind", "count", "first", "last")}
                for r in self.records()
            ],
            [
                {"kind": "refused", "count": count, "first": at, "last": at}
                for count, at in (
                    (10000, START),
                    (10000, START + 59),
                    (1, START + 118),
                )
            ],
        )

    def test_after_the_stop_each_command_is_written_at_once(self):
        self.audit.stop()
        for _ in range(3):
            self.ran(PS)
        self.assertEqual(len(self.lines), 3)

    def test_the_commands_of_an_op_are_never_folded(self):
        ids: list[int] = []
        for _ in range(3):
            self.ran(PS, parent=7, ids=ids)
        self.assertEqual(ids, [r["id"] for r in self.records()])
        self.assertEqual([r["argv"] for r in self.records()], [list(PS)] * 3)

    def test_another_parent_ends_the_folds_of_its_device_alone(self):
        for _ in range(3):
            self.ran(PS, parent=7)
        for _ in range(2):
            self.ran(PS, device="tablet")
        self.ran(PS, parent=8)
        self.audit.stop()
        self.assertEqual(
            [(r["device"], r.get("parent"), r.get("count")) for r in self.records()],
            [
                ("phone", 7, None),
                ("tablet", None, None),
                ("phone", 7, 2),
                ("phone", 8, None),
                ("tablet", None, 1),
            ],
        )

    def test_repeats_are_written_before_the_next_run_or_lease_record_of_their_device(
        self,
    ):
        start = self.audit.record(RunRecord("phone", "start"))
        for _ in range(3):
            self.ran(GET_STATE, parent=start)
            self.ran(GET_STATE, device="tablet")
        self.audit.record(RunRecord("phone", "end", 0, 50))
        self.ran(PS)
        self.ran(PS)
        self.audit.record(LeaseRecord("adapter:test", "phone", "opened", timeout=60))
        self.assertEqual(
            [(r["kind"], r["device"], r.get("count")) for r in self.records()],
            [
                ("run", "phone", None),
                ("adb", "phone", None),
                ("adb", "tablet", None),
                ("adb", "phone", 2),
                ("run", "phone", None),
                ("adb", "phone", None),
                ("adb", "phone", 1),
                ("lease", "phone", None),
            ],
        )

    def test_polls_from_many_threads_keep_their_counts_and_one_chain(self):
        together = threading.Barrier(8)

        def poll(device: str) -> None:
            together.wait()
            for _ in range(250):
                for argv in (GET_STATE, DUMPSYS):
                    token = audit.SCOPE.set(audit.Scope(self.audit))
                    audit.ran(device, "shell", argv, 0, 5)
                    audit.SCOPE.reset(token)

        devices = [f"phone{n}" for n in range(8)]
        threads = [threading.Thread(target=poll, args=(d,)) for d in devices]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.audit.stop()
        counts = {
            device: sum(
                r.get("count", 1) for r in self.records() if r["device"] == device
            )
            for device in devices
        }
        self.assertEqual(counts, dict.fromkeys(devices, 500))
        lines = [line.encode() for line in self.lines]
        self.assertIsInstance(verify([("2026-12", lines)]), Intact)


class PrivateArgs(unittest.TestCase):
    def setUp(self):
        self.audit = Audit(KEY)

    def test_every_socket_op_has_a_row(self):
        missing = set(socket_module.OPS) - set(audit.ARGS)
        self.assertEqual(missing, set())

    def test_every_adb_entry_point_has_a_row(self):
        entries = {
            name
            for name, value in vars(Adb).items()
            if callable(value) and not name.startswith("_")
        }
        self.assertEqual(entries, set(audit.ADB))

    def test_a_broadcast_hides_its_token_and_address_in_any_order(self):
        hidden = self.audit.command(
            "shell_stdin",
            [
                "shell",
                "am",
                "broadcast",
                "--es",
                "address",
                ADDRESS,
                "-n",
                RECEIVER,
                "--es",
                "note",
                "token",
                "--es",
                "token",
                TOKEN,
            ],
        )
        self.assertEqual(
            hidden,
            [
                "shell",
                "am",
                "broadcast",
                "--es",
                "address",
                self.audit.hash(ADDRESS),
                "-n",
                RECEIVER,
                "--es",
                "note",
                "token",
                "--es",
                "token",
                self.audit.hash(TOKEN),
            ],
        )

    def test_the_reverse_of_a_link_hides_its_address(self):
        local = "localfilesystem:/run/companion/0123.sock"
        hidden = self.audit.hash(ADDRESS)
        self.assertEqual(
            self.audit.command("reverse", ["reverse", ADDRESS, local]),
            ["reverse", hidden, local],
        )
        self.assertEqual(
            self.audit.command("unreverse", ["reverse", "--remove", ADDRESS]),
            ["reverse", "--remove", hidden],
        )

    def test_a_private_value_is_a_keyed_hash_that_names_it_alone(self):
        args = self.audit.args("sms.send", {"address": NUMBER, "text": TEXT})
        again = self.audit.args("sms.send", {"address": NUMBER, "text": TEXT})
        other = Audit(b"another host").args("sms.send", {"address": NUMBER})
        self.assertTrue(args["address"].startswith("h:"))
        self.assertEqual(args["address"], again["address"])
        self.assertNotEqual(args["address"], other["address"])
        self.assertNotEqual(args["address"], args["text"])
        self.assertNotIn(NUMBER, json.dumps(args))
        self.assertNotIn(TEXT, json.dumps(args))

    def test_typed_text_and_a_reply_keep_only_a_hash_and_a_length(self):
        typed = self.audit.args(
            "input.text", {"selector": {"res_id": "body"}, "text": TEXT}
        )
        replied = self.audit.args(
            "notifications.reply",
            {"session": "s1", "key": f"0|sms|{NUMBER}", "action": 0, "text": TEXT},
        )
        for args in (typed, replied):
            self.assertEqual(args["text_len"], len(TEXT))
            self.assertNotIn(TEXT, json.dumps(args))
        self.assertNotIn(NUMBER, json.dumps(replied))
        self.assertEqual((replied["session"], replied["action"]), ("s1", 0))
        self.assertEqual(typed["selector"], {"res_id": "body"})

    def test_a_selector_hides_its_texts_at_every_depth(self):
        args = self.audit.args(
            "input.tap",
            {
                "selector": {
                    "desc": NUMBER,
                    "index": 1,
                    "within": {"text": TEXT, "class": "android.widget.ListView"},
                },
                "long": True,
            },
        )
        selector = args["selector"]
        self.assertEqual(selector["index"], 1)
        self.assertEqual(selector["within"]["class"], "android.widget.ListView")
        self.assertTrue(selector["desc"].startswith("h:"))
        self.assertTrue(selector["within"]["text"].startswith("h:"))
        self.assertIs(args["long"], True)
        self.assertNotIn(NUMBER, json.dumps(args))
        self.assertNotIn(TEXT, json.dumps(args))

    def test_an_argument_that_the_row_does_not_name_is_left_out(self):
        args = self.audit.args("input.key", {"key": "back", "note": TEXT})
        self.assertEqual(args, {"key": "back"})

    def test_a_health_report_keeps_only_the_number_of_findings(self):
        args = self.audit.args(
            "health.report", {"findings": [{"path": "login", "detail": TEXT}]}
        )
        self.assertEqual(args, {"findings": 1})


class Results(unittest.TestCase):
    def test_a_result_is_its_outcome_or_its_error(self):
        cases = [
            ({"ok": True, "result": {"outcome": "executed"}}, ("executed", None)),
            (
                {"ok": True, "result": {"outcome": "failed", "reason": "no_match"}},
                ("failed: no_match", None),
            ),
            ({"ok": True, "result": {}}, ("ok", None)),
            (
                {"ok": False, "error": "this op needs hello first"},
                (
                    "error: this op needs hello first",
                    None,
                ),
            ),
        ]
        for response, expected in cases:
            with self.subTest(response=response):
                self.assertEqual(audit.summary(response), expected)

    def test_what_was_read_is_only_counted(self):
        nodes = {"ok": True, "result": {"nodes": [{"text": TEXT}, {"text": NUMBER}]}}
        rows = {"ok": True, "result": {"rows": [{"body": TEXT}]}}
        waited = {"ok": True, "result": {"met": True, "nodes": [{"text": TEXT}]}}
        self.assertEqual(audit.summary(nodes), ("ok", 2))
        self.assertEqual(audit.summary(rows), ("ok", 1))
        self.assertEqual(audit.summary(waited), ("met", 1))
        self.assertEqual(
            audit.summary({"ok": True, "result": {"met": False}}), ("not met", None)
        )

    def test_a_scroll_says_whether_the_target_came_into_view(self):
        for found, expected in ((True, "found"), (False, "not found")):
            with self.subTest(found=found):
                scrolled = {"ok": True, "result": {"outcome": "done", "found": found}}
                self.assertEqual(audit.summary(scrolled), (expected, None))


class Files(unittest.TestCase):
    def setUp(self):
        self.directory = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "audit"
        )

    def audit(self, now: float) -> tuple[Audit, Ledger]:
        ledger = Ledger(self.directory)
        self.addCleanup(ledger.close)
        clock = Clock(now)
        return Audit(KEY, (), ledger.last(), clock=clock, ledger=ledger), ledger

    def file(self, month: str) -> Path:
        return self.directory / f"metadata-{month}.jsonl"

    def written(self, recorder: Audit) -> None:
        recorder.settled(recorder.last()[0]).result(5)

    def test_records_go_to_the_file_of_their_month(self):
        recorder, _ = self.audit(at(2026, 11, 30))
        recorder.record(RunRecord("phone", "start"))
        recorder.clock = Clock(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "end"))
        self.written(recorder)
        self.assertEqual(len(self.file("2026-11").read_text().splitlines()), 1)
        self.assertEqual(len(self.file("2026-12").read_text().splitlines()), 1)
        self.assertEqual(recorder.verify(), Intact(1, 2, False))

    def test_the_id_and_the_chain_continue_after_a_restart(self):
        first, ledger = self.audit(at(2026, 12, 3))
        first.record(RunRecord("phone", "start"))
        first.record(RunRecord("phone", "end"))
        ledger.close()
        second, _ = self.audit(at(2026, 12, 4))
        second.record(RunRecord("phone", "start"))
        self.written(second)
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], [1, 2, 3])
        self.assertEqual(second.verify(), Intact(1, 3, False))

    def test_a_record_cut_by_a_power_loss_is_dropped_and_the_chain_goes_on(self):
        first, ledger = self.audit(at(2026, 12, 3))
        first.record(RunRecord("phone", "start"))
        first.record(RunRecord("phone", "end"))
        ledger.close()
        whole = self.file("2026-12").read_bytes()
        self.file("2026-12").write_bytes(whole + b'{"id": 3, "ti')
        said: list[str] = []
        ledger = Ledger(self.directory, log=said.append)
        self.addCleanup(ledger.close)
        second = Audit(
            KEY, (), ledger.last(), clock=Clock(at(2026, 12, 4)), ledger=ledger
        )
        self.assertEqual(len(said), 1)
        self.assertIn("13 bytes", said[0])
        second.record(RunRecord("phone", "start"))
        self.written(second)
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], [1, 2, 3])
        self.assertEqual(second.verify(), Intact(1, 3, False))

    def test_the_id_continues_from_last_month_when_this_month_has_no_file(self):
        first, ledger = self.audit(at(2026, 11, 20))
        first.record(RunRecord("phone", "start"))
        ledger.close()
        second, _ = self.audit(at(2026, 12, 2))
        second.record(RunRecord("phone", "start"))
        self.written(second)
        [line] = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual(json.loads(line)["id"], 2)

    def test_the_first_write_of_a_month_deletes_files_older_than_three_months(self):
        self.directory.mkdir()
        for month in ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11"):
            self.file(month).write_text("")
        (self.directory / "notes.txt").write_text("kept")
        recorder, _ = self.audit(at(2026, 12, 1))
        self.assertTrue(self.file("2026-07").exists())
        recorder.record(RunRecord("phone", "start"))
        self.written(recorder)
        self.assertEqual(
            sorted(path.name for path in self.directory.iterdir()),
            [
                "metadata-2026-09.jsonl",
                "metadata-2026-10.jsonl",
                "metadata-2026-11.jsonl",
                "metadata-2026-12.jsonl",
                "notes.txt",
            ],
        )

    def test_a_later_write_of_the_month_deletes_nothing(self):
        recorder, ledger = self.audit(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "start"))
        ledger.close()
        self.file("2026-01").write_text("")
        again, _ = self.audit(at(2026, 12, 9))
        again.record(RunRecord("phone", "start"))
        self.written(again)
        self.assertTrue(self.file("2026-01").exists())

    def test_the_file_is_readable_by_the_owner_alone(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "start"))
        self.written(recorder)
        self.assertEqual(self.file("2026-12").stat().st_mode & 0o777, 0o600)

    def test_a_record_that_the_disk_took_in_part_is_cut_off(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "start"))
        self.written(recorder)
        write = os.write
        calls: list[int] = []

        def full(fd: int, data: bytes) -> int:
            calls.append(fd)
            if len(calls) == 1:
                return write(fd, bytes(data[: len(data) // 2]))
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        with mock.patch.object(audit.os, "write", full):
            recorder.record(RunRecord("phone", "end"))
            self.written(recorder)
        recorder.record(RunRecord("phone", "start"))
        self.written(recorder)
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], [1, 3])
        verdict = recorder.verify()
        self.assertIsInstance(verdict, Broken)
        self.assertEqual(verdict.id, 2)

    def test_a_record_that_was_not_written_stays_unwritten(self):
        recorder, _ = self.audit(at(2026, 12, 3))
        answers: list[int] = []

        def record() -> str | None:
            answers.append(recorder.record(RunRecord("phone", "start")))
            return recorder.settled(answers[-1]).result(5)

        full = types.SimpleNamespace(f_bavail=0)
        room = os.fstatvfs
        self.assertIsNone(record())
        with (
            mock.patch.object(audit.os, "fstatvfs", lambda fd: full),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            lost = [record(), record()]
            with mock.patch.object(audit.os, "fstatvfs", room):
                self.assertIsNone(record())
            lost.append(record())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(record())
        self.assertTrue(all("No space left" in (error or "") for error in lost))
        self.assertEqual(
            [recorder.settled(id).result(5) for id in answers],
            [None, *lost[:2], None, lost[2], None],
        )

    def test_records_from_many_threads_keep_one_chain_in_the_file(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        together = threading.Barrier(8)

        def record() -> None:
            together.wait()
            for _ in range(50):
                recorder.record(RunRecord("phone", "start"))

        threads = [threading.Thread(target=record) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.written(recorder)
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual(
            [json.loads(line)["id"] for line in lines], list(range(1, 401))
        )
        self.assertEqual(recorder.verify(), Intact(1, 400, False))

    def test_a_record_that_arrives_during_the_stop_is_written(self):
        recorder, ledger = self.audit(at(2026, 12, 1))
        writing, go_on, stopped = (threading.Event() for _ in range(3))
        write = os.write

        def slow(fd: int, data: bytes) -> int:
            if threading.current_thread() is late:
                stopped.wait(0.5)
            else:
                writing.set()
                go_on.wait()
            return write(fd, data)

        def stop() -> None:
            recorder.stop()
            stopped.set()

        stopping = threading.Thread(target=stop)
        late = threading.Thread(
            target=lambda: recorder.record(RunRecord("phone", "end"))
        )
        with mock.patch.object(audit.os, "write", slow):
            recorder.record(RunRecord("phone", "start"))
            writing.wait()
            stopping.start()
            while not ledger.closed:
                time.sleep(0.001)
            late.start()
            time.sleep(0.05)
            go_on.set()
            stopping.join()
            late.join()
        self.assertEqual(recorder.verify(), Intact(1, 2, False))


class Verify(Files):
    def months(self, *months: tuple[int, int], count: int = 2) -> Audit:
        recorder: Audit | None = None
        for year, month in months:
            recorder, ledger = self.audit(at(year, month))
            for _ in range(count):
                recorder.record(RunRecord("phone", "start"))
            ledger.close()
        assert recorder is not None
        return recorder

    def edit(self, month: str, change: Callable[[list[bytes]], None]) -> None:
        lines = self.file(month).read_bytes().splitlines()
        change(lines)
        self.file(month).write_bytes(b"".join(line + b"\n" for line in lines))

    def test_a_chain_across_months_and_restarts_is_intact(self):
        recorder = self.months((2026, 10), (2026, 11), (2026, 11), (2026, 12))
        self.assertEqual(recorder.verify(), Intact(1, 8, False))

    def test_a_removed_line_is_named_as_the_missing_id(self):
        recorder = self.months((2026, 11), (2026, 12), count=3)
        self.edit("2026-11", lambda lines: lines.pop(2))
        verdict = recorder.verify()
        self.assertIsInstance(verdict, Broken)
        self.assertEqual(verdict.id, 3)
        self.assertIn("missing", verdict.why)

    def test_a_changed_line_is_named_by_its_id(self):
        recorder = self.months((2026, 11), (2026, 12), count=3)

        def change(lines: list[bytes]) -> None:
            lines[1] = lines[1].replace(b'"start"', b'"end"')

        self.edit("2026-12", change)
        verdict = recorder.verify()
        self.assertIsInstance(verdict, Broken)
        self.assertEqual(verdict.id, 5)
        self.assertIn("changed", verdict.why)

    def test_the_last_line_removed_while_the_owner_runs_is_named(self):
        recorder = self.months((2026, 12), count=3)
        self.edit("2026-12", lambda lines: lines.pop())
        self.assertEqual(recorder.verify().id, 3)

    def test_a_line_that_is_no_record_is_named_by_the_id_after_the_last_good_one(
        self,
    ):
        recorder = self.months((2026, 12), count=3)

        def change(lines: list[bytes]) -> None:
            lines[1] = b"not a record"

        self.edit("2026-12", change)
        verdict = recorder.verify()
        self.assertEqual(verdict.id, 2)
        self.assertIn("not a record", verdict.why)

    def test_the_months_that_the_retention_deleted_are_no_break(self):
        recorder = self.months((2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12))
        self.assertFalse(self.file("2026-08").exists())
        self.assertEqual(recorder.verify(), Intact(3, 10, True))

    def test_a_deleted_month_that_the_retention_keeps_is_a_break(self):
        recorder = self.months((2026, 9), (2026, 10), (2026, 11), (2026, 12))
        self.file("2026-09").unlink()
        verdict = recorder.verify()
        self.assertIsInstance(verdict, Broken)
        self.assertEqual(verdict.id, 3)
        self.assertIn("2026-09", verdict.why)

    def test_records_written_after_the_check_began_are_left_out(self):
        recorder = self.months((2026, 12), count=3)
        until = recorder.last()
        recorder.record(RunRecord("phone", "end"))
        kept = [("2026-12", self.file("2026-12").read_bytes().splitlines())]
        self.assertEqual(verify(kept, until), Intact(1, 3, False))


class Find(Files):
    def test_it_finds_the_records_that_name_a_number_by_its_keyed_hash(self):
        recorder, _ = self.audit(at(2026, 11, 30))
        sent = recorder.args("sms.send", {"address": NUMBER, "text": TEXT})
        other = recorder.args("sms.send", {"address": "+15550100999", "text": TEXT})
        recorder.record(
            OpRecord("adapter:texts", "phone", "sms.send", sent, None, "executed", 5)
        )
        recorder.record(
            OpRecord("adapter:texts", "phone", "sms.send", other, None, "executed", 5)
        )
        recorder.clock = Clock(at(2026, 12, 1))
        recorder.record(
            OpRecord(
                "adapter:texts", "phone", "sms.send", sent, "outbox:9", "executed", 5
            )
        )
        hashed, found = recorder.find(NUMBER)
        self.assertEqual(hashed, recorder.hash(NUMBER))
        self.assertEqual([json.loads(line)["id"] for line in found], [1, 3])
        self.assertEqual(json.loads(found[1])["ref"], "outbox:9")
        self.assertEqual(found[1], self.file("2026-12").read_text().rstrip("\n"))

    def test_a_text_is_found_wherever_it_is_hashed(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        typed = recorder.args("input.text", {"selector": {"text": TEXT}, "text": TEXT})
        recorder.record(
            OpRecord("adapter:texts", "phone", "input.text", typed, None, "done", 5)
        )
        _, found = recorder.find(TEXT)
        self.assertEqual(len(found), 1)

    def test_who_asks_for_one_phone_gets_the_records_of_no_other(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        given = recorder.args("sms.send", {"address": NUMBER})
        ids = {
            device: recorder.record(
                OpRecord("client:a", device, "sms.send", given, None, "executed", 5),
                {"args": {"address": NUMBER}},
            )
            for device in ("phone", "tablet", None)
        }
        _, found = recorder.find(NUMBER, "phone")
        self.assertEqual([json.loads(line)["id"] for line in found], [ids["phone"]])
        self.assertIsInstance(recorder.content(ids["phone"], "phone"), Held)
        for other in ("tablet", None):
            with self.subTest(other=other):
                self.assertEqual(
                    recorder.content(ids[other], "phone"),
                    Gone("no record has this id"),
                )
                self.assertIsInstance(recorder.content(ids[other]), Held)

    def test_an_audit_without_files_finds_nothing_and_verifies_nothing(self):
        bare = Audit(KEY)
        with self.assertRaises(FileNotFoundError):
            bare.find(NUMBER)
        with self.assertRaises(FileNotFoundError):
            bare.verify()


class HostKey(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_the_owner_hashes_with_the_key_of_the_host(self):
        credentials(self, {"audit-hash-key": "a host secret\n"})
        opened = open_audit(self.state)
        self.assertEqual(opened.hash(NUMBER), Audit(KEY).hash(NUMBER))
        self.assertEqual(self.stderr.getvalue(), "")

    def test_without_a_key_each_start_hashes_differently_and_says_so(self):
        credentials(self, {})
        first, second = open_audit(self.state), open_audit(self.state)
        self.assertNotEqual(first.hash(NUMBER), second.hash(NUMBER))
        self.assertIn("no hash key", self.stderr.getvalue())


class JournalSink(unittest.TestCase):
    def test_a_record_is_one_message_under_its_own_identifier(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "journal"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(listener.close)
        listener.bind(str(path))
        journal = Journal(path)
        self.addCleanup(journal.close)
        Audit(KEY, [journal.send]).record(RunRecord("phone", "start"))
        fields = dict(
            line.split("=", 1) for line in listener.recv(65536).decode().splitlines()
        )
        self.assertEqual(fields["SYSLOG_IDENTIFIER"], "puppetroid-audit")
        self.assertEqual(json.loads(fields["MESSAGE"])["kind"], "run")

    def test_a_journal_that_reads_nothing_does_not_stop_the_owner(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "journal"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(listener.close)
        listener.bind(str(path))
        journal = Journal(path)
        self.addCleanup(journal.close)
        lines: list[str] = []
        logged: list[str] = []
        both = Audit(
            KEY,
            [journal.send, lambda line, time: lines.append(line)],
            log=logged.append,
        )

        def record() -> None:
            while not logged:
                both.record(RunRecord("phone", "start"))

        recording = threading.Thread(target=record, daemon=True)
        recording.start()
        recording.join(10)
        self.assertFalse(recording.is_alive())
        self.assertIn("was not written", logged[0])
        self.assertEqual(len(lines), both.id)


if __name__ == "__main__":
    unittest.main()
