import calendar
import contextlib
import hashlib
import io
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from credentials import credentials

from puppetroid import audit
from puppetroid import socket as socket_module
from puppetroid.adb import Adb
from puppetroid.audit import (
    Audit,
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
        self.assertIsNone(verify(line.encode() for line in self.lines))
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
        self.assertIsNone(verify(lines))

    def test_an_unchanged_chain_verifies(self):
        self.assertIsNone(verify(self.lines(5)))

    def test_a_removed_line_breaks_the_chain_at_the_record_after_it(self):
        lines = self.lines(5)
        del lines[2]
        self.assertEqual(verify(lines), 4)

    def test_a_changed_line_breaks_the_chain_at_the_record_after_it(self):
        lines = self.lines(3)
        lines[0] = lines[0].replace(b'"phone"', b'"other"')
        self.assertEqual(verify(lines), 2)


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


class Files(unittest.TestCase):
    def setUp(self):
        self.directory = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "audit"
        )

    def audit(self, now: float) -> tuple[Audit, Ledger]:
        ledger = Ledger(self.directory)
        self.addCleanup(ledger.close)
        clock = Clock(now)
        return Audit(KEY, [ledger.append], ledger.last(), clock=clock), ledger

    def file(self, month: str) -> Path:
        return self.directory / f"metadata-{month}.jsonl"

    def test_records_go_to_the_file_of_their_month(self):
        recorder, _ = self.audit(at(2026, 11, 30))
        recorder.record(RunRecord("phone", "start"))
        recorder.clock = Clock(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "end"))
        self.assertEqual(len(self.file("2026-11").read_text().splitlines()), 1)
        self.assertEqual(len(self.file("2026-12").read_text().splitlines()), 1)
        lines = [
            *self.file("2026-11").read_bytes().splitlines(),
            *self.file("2026-12").read_bytes().splitlines(),
        ]
        self.assertIsNone(verify(lines))

    def test_the_id_and_the_chain_continue_after_a_restart(self):
        first, ledger = self.audit(at(2026, 12, 3))
        first.record(RunRecord("phone", "start"))
        first.record(RunRecord("phone", "end"))
        ledger.close()
        second, _ = self.audit(at(2026, 12, 4))
        second.record(RunRecord("phone", "start"))
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], [1, 2, 3])
        self.assertIsNone(verify(lines))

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
            KEY, [ledger.append], ledger.last(), clock=Clock(at(2026, 12, 4))
        )
        self.assertEqual(len(said), 1)
        self.assertIn("13 bytes", said[0])
        second.record(RunRecord("phone", "start"))
        lines = self.file("2026-12").read_bytes().splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], [1, 2, 3])
        self.assertIsNone(verify(lines))

    def test_the_id_continues_from_last_month_when_this_month_has_no_file(self):
        first, ledger = self.audit(at(2026, 11, 20))
        first.record(RunRecord("phone", "start"))
        ledger.close()
        second, _ = self.audit(at(2026, 12, 2))
        second.record(RunRecord("phone", "start"))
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
        self.assertTrue(self.file("2026-01").exists())

    def test_the_file_is_readable_by_the_owner_alone(self):
        recorder, _ = self.audit(at(2026, 12, 1))
        recorder.record(RunRecord("phone", "start"))
        self.assertEqual(self.file("2026-12").stat().st_mode & 0o777, 0o600)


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


if __name__ == "__main__":
    unittest.main()
