import asyncio
import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from isolation import isolate_user_config
from test_sms_ops import OwnerSocket

from puppetroid import cli
from puppetroid.adapter import sms
from puppetroid.audit import kept

NUMBER = "+15550100123"
UNUSED = "+15550100999"
TEXT = "meet me at the north gate"


def setUpModule() -> None:
    isolate_user_config()


class Audited(OwnerSocket):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.written = self.recorded.to_real_sinks(self)

    async def command(
        self, *argv: str, stdin: str = "", socket: Path | None = None
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        self.users.peer = os.getuid()
        path = str(socket or self.socket)
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(stdin)),
        ):
            status = await asyncio.to_thread(
                cli.main, ["audit", *argv, "--socket", path]
            )
        await self.owner.settle()
        return status, out.getvalue(), err.getvalue()

    async def send(self, ref: str) -> None:
        texts = await self.adapter()
        phone = await self.up()
        sending = asyncio.create_task(sms.send(texts.connection, NUMBER, TEXT, ref))
        request = await self.asked(phone, "send")
        phone.send(type="sent", id=request["id"], outcome="executed")
        await sending

    def file(self) -> Path:
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        [(_, path)] = kept(ledger.directory)
        return path


class Find(Audited):
    async def test_it_prints_each_record_that_names_a_number(self):
        await self.send("outbox:57")
        status, out, err = await self.command("find", stdin=NUMBER + "\n")
        self.assertEqual(status, cli.NO_DIFF, err)
        [line] = out.splitlines()
        record = json.loads(line)
        self.assertEqual((record["op"], record["ref"]), ("sms.send", "outbox:57"))
        self.assertIn(line, self.file().read_text().splitlines())
        self.assertIn(self.recorded.audit.hash(NUMBER), err)

    async def test_the_value_reaches_neither_sink_in_clear(self):
        status, _, err = await self.command("find", stdin=UNUSED)
        self.assertEqual(status, cli.NO_DIFF, err)
        self.assertNotIn(UNUSED.encode(), self.written())
        [record] = [
            r for r in self.recorded.records("op") if r.get("op") == "audit.find"
        ]
        self.assertEqual(record["args"], {"value": self.recorded.audit.hash(UNUSED)})
        self.assertEqual(record["peer"], f"cli:{os.getuid()}")

    async def test_an_empty_input_is_refused_before_the_owner_is_asked(self):
        status, _, err = await self.command("find", stdin="\n")
        self.assertEqual(status, cli.ERROR)
        self.assertIn("standard input", err)
        self.assertEqual(self.recorded.records("op"), [])

    async def test_without_the_owner_it_says_so(self):
        gone = self.socket.with_name("gone.sock")
        status, _, err = await self.command("find", stdin=NUMBER, socket=gone)
        self.assertEqual(status, cli.ERROR)
        self.assertIn("owner is not running", err)


class Verify(Audited):
    async def test_an_untouched_chain_is_intact(self):
        await self.send("outbox:57")
        status, out, err = await self.command("verify")
        self.assertEqual(status, cli.NO_DIFF, err)
        self.assertIn("intact", out)

    async def test_a_removed_line_is_named_by_its_id_and_fails(self):
        await self.send("outbox:57")
        lines = self.file().read_bytes().splitlines(keepends=True)
        gone = json.loads(lines[1])["id"]
        self.file().write_bytes(b"".join(lines[:1] + lines[2:]))
        status, out, _ = await self.command("verify", "--json")
        self.assertEqual(status, cli.DIFFERS)
        result = json.loads(out)
        self.assertEqual((result["intact"], result["id"]), (False, gone))
        self.assertIn("missing", result["why"])
        [record] = [
            r for r in self.recorded.records("op") if r.get("op") == "audit.verify"
        ]
        self.assertEqual(record["result"], f"broken: id {gone}")


class Adapters(Audited):
    async def test_an_adapter_cannot_call_the_audit_ops(self):
        texts = await self.adapter()
        for op, args in (("audit.verify", {}), ("audit.find", {"value": NUMBER})):
            with self.subTest(op=op):
                response = await texts.request(op, **args)
                self.assertFalse(response["ok"])
                self.assertIn("CLI", response["error"])


if __name__ == "__main__":
    unittest.main()
