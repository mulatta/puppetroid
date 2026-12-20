import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fakeowner import ingest, posted

from puppetroid.adapter import COMMAND_FD
from puppetroid.adapter.chat.cli import database
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.store import Store

ADAPTER = Path(__file__).with_name("adapter.py")
WAIT = 30
AT = "1970-01-01T00:00:0{}+00:00"


def heed_interrupts():
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class CommandCase(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(database(self.state), SCHEMA)
        self.addCleanup(self.store.close)
        self.seq = 0

    def say(self, chat_id="2002", time=None, **fields):
        self.seq += 1
        at = self.seq * 1000 if time is None else time
        return ingest(
            self.store, posted(self.seq, 3000 + self.seq, chat_id, time=at, **fields)
        )

    def run_cli(self, *words):
        ran = subprocess.run(
            [sys.executable, str(ADAPTER), "--state-dir", str(self.state), *words],
            capture_output=True,
            text=True,
            timeout=WAIT,
            env=os.environ | {"TZ": "UTC"},
            check=False,
        )
        return ran.returncode, ran.stdout, ran.stderr

    def texts(self, *words):
        code, out, _ = self.run_cli("messages", *words)
        self.assertEqual(code, 0)
        return [line.split("\t")[3] for line in out.splitlines()]


class Messages(CommandCase):
    def test_operator_reads_every_chat_and_all_its_history(self):
        self.say("2002", text="invented before any client")
        self.store.allow("2002")
        self.store.assign("2002", "first")
        self.say("2002", text="invented served")
        self.say("2003", text="invented never allowed", is_group=True)
        code, out, _ = self.run_cli("messages")
        self.assertEqual(code, 0)
        self.assertEqual(
            [line.split("\t") for line in out.splitlines()],
            [
                [AT.format(1), "2002", "Invented Sender", "invented before any client"],
                [AT.format(2), "2002", "Invented Sender", "invented served"],
                [AT.format(3), "2003", "Invented Sender", "invented never allowed"],
            ],
        )

    def test_store_without_messages_prints_nothing(self):
        self.assertEqual(self.run_cli("messages")[:2], (0, ""))

    def test_messages_come_in_the_order_they_were_written(self):
        for time in (3000, 1000, 2000):
            self.say(text=f"invented {time}", time=time)
        self.assertEqual(
            self.texts(), ["invented 1000", "invented 2000", "invented 3000"]
        )

    def test_limit_keeps_the_newest_messages(self):
        for number in range(1, 5):
            self.say(text=f"invented {number}")
        self.assertEqual(self.texts("--limit", "2"), ["invented 3", "invented 4"])

    def test_chat_is_named_by_its_id_or_its_alias(self):
        self.say("2002", text="invented first")
        self.say("2003", text="invented second")
        self.store.set_alias("2003", "invented-alias")
        for chat in ("2003", "invented-alias"):
            with self.subTest(chat=chat):
                self.assertEqual(self.texts("--chat", chat), ["invented second"])

    def test_alias_that_no_chat_has_is_refused(self):
        self.say()
        code, out, err = self.run_cli("messages", "--chat", "invented-nothing")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("chats list", err)

    def test_sender_is_named_by_the_start_of_its_key(self):
        self.say(text="invented first", sender_key="aaaa-invented")
        self.say(text="invented second", sender_key="bbbb-invented")
        self.say("2003", text="invented third", sender_key="aaaa-invented")
        self.assertEqual(
            self.texts("--sender", "aaaa"), ["invented first", "invented third"]
        )
        self.assertEqual(
            self.texts("--sender", "aaaa", "--chat", "2003"), ["invented third"]
        )

    def test_start_that_names_no_single_sender_is_refused(self):
        self.say(sender_key="aaaa-invented")
        self.say(sender_key="aabb-invented")
        for start in ("aa", "cc"):
            with self.subTest(start=start):
                code, out, err = self.run_cli("messages", "--sender", start)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("chats senders", err)

    def test_since_and_until_take_a_date_or_a_date_and_a_time(self):
        day = 86_400_000
        for number in range(4):
            self.say(text=f"invented day {number}", time=number * day + 3_600_000)
        self.assertEqual(
            self.texts("--since", "1970-01-02", "--until", "1970-01-04"),
            ["invented day 1", "invented day 2"],
        )
        self.assertEqual(
            self.texts("--since", "1970-01-03T01:00:00"),
            ["invented day 2", "invented day 3"],
        )
        self.assertEqual(
            self.texts("--until", "1970-01-01T10:30+09:00"), ["invented day 0"]
        )

    def test_time_that_cannot_be_read_is_refused(self):
        for time in ("yesterday", "0001-01-01", "9999-12-31T23:59:59-23:00"):
            with self.subTest(time=time):
                code, _, err = self.run_cli("messages", "--since", time)
                self.assertEqual(code, 2)
                self.assertIn("--since", err)

    def test_limit_that_is_no_count_is_refused(self):
        for limit in ("0", "-1", "many", "9" * 30):
            with self.subTest(limit=limit):
                code, _, err = self.run_cli("messages", "--limit", limit)
                self.assertEqual(code, 2)
                self.assertIn("--limit", err)

    def test_reader_that_stops_early_ends_the_command_quietly(self):
        for number in range(2000):
            self.say(text=f"invented {number} " + "x" * 100)
        reading = subprocess.Popen(
            [sys.executable, str(ADAPTER), "--state-dir", str(self.state)]
            + ["messages", "--limit", "2000"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=os.environ | {"TZ": "UTC"},
        )
        assert reading.stdout is not None
        assert reading.stderr is not None
        self.assertIn(b"invented 0 ", reading.stdout.readline())
        reading.stdout.close()
        err = reading.stderr.read()
        reading.stderr.close()
        self.assertEqual(reading.wait(WAIT), 0)
        self.assertEqual(err, b"INFO: lookup by cli: every chat, 2000 message(s)\n")

    def test_q_finds_a_two_and_a_three_character_korean_word(self):
        self.say(text="내일 회의 일정 확인 부탁드립니다")
        self.say(text="점심 먹었어요")
        self.assertEqual(self.texts("-q", "회의"), ["내일 회의 일정 확인 부탁드립니다"])
        self.assertEqual(self.texts("-q", "먹었어"), ["점심 먹었어요"])
        self.assertEqual(self.texts("-q", "저녁"), [])

    def test_json_prints_each_message_as_the_api_sends_it(self):
        self.say(text="invented first\nsecond line")
        code, out, _ = self.run_cli("messages", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(
            [json.loads(line) for line in out.splitlines()],
            [
                {
                    "seq": 1,
                    "chat_id": "2002",
                    "chat_alias": None,
                    "chat_name": "Invented Chat 2002",
                    "chat_kind": "direct",
                    "message_id": "3001",
                    "sender": "Invented Sender",
                    "sender_key": "invented-sender",
                    "text": "invented first\nsecond line",
                    "message_kind": "text",
                    "truncated": False,
                    "time_ms": 1000,
                    "file": None,
                }
            ],
        )

    def test_message_stays_on_one_line_and_cannot_steer_the_terminal(self):
        self.say(text="invented\ttab\nline \x1b[31mred\x07 back\\slash \x9b2J")
        code, out, _ = self.run_cli("messages")
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(),
            [
                "\t".join(
                    (
                        AT.format(1),
                        "2002",
                        "Invented Sender",
                        r"invented\ttab\nline \x1b[31mred\x07 back\\slash \x9b2J",
                    )
                )
            ],
        )

    def test_lookup_is_logged_without_its_text(self):
        self.say(text="invented secret")
        self.say("2003", text="invented secret too")
        code, _, err = self.run_cli("messages", "--chat", "2002", "-q", "secret")
        self.assertEqual(code, 0)
        self.assertEqual(err, "INFO: lookup by cli: chat 2002, 1 message(s)\n")
        self.assertEqual(
            self.run_cli("messages")[2],
            "INFO: lookup by cli: every chat, 2 message(s)\n",
        )


class Relayed(CommandCase):
    def test_watch_refuses_to_run_where_its_output_waits_for_its_end(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as reported:
            try:
                ran = subprocess.run(
                    [sys.executable, str(ADAPTER), "--state-dir", str(self.state)]
                    + ["watch"],
                    capture_output=True,
                    text=True,
                    timeout=WAIT,
                    pass_fds=(write,),
                    env=os.environ | {COMMAND_FD: str(write)},
                    check=False,
                )
            finally:
                os.close(write)
            self.assertEqual(reported.read(), b"watch")
        self.assertEqual((ran.returncode, ran.stdout), (1, ""))
        self.assertIn("as root", ran.stderr)


class Watch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(database(self.state), SCHEMA)
        self.addCleanup(self.store.close)
        self.seq = 0

    def say(self, chat_id="2002", text=None):
        self.seq += 1
        said = f"invented {self.seq}" if text is None else text
        ingest(self.store, posted(self.seq, 3000 + self.seq, chat_id, text=said))

    async def watch(self, *words):
        watching = await asyncio.create_subprocess_exec(
            sys.executable,
            *(str(ADAPTER), "--state-dir", str(self.state), "watch", *words),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=os.environ | {"TZ": "UTC"},
            preexec_fn=heed_interrupts,
        )

        async def stop():
            if watching.returncode is None:
                watching.kill()
            await watching.communicate()

        self.addAsyncCleanup(stop)
        return watching

    async def first_line(self, watching, **fields):
        reading = asyncio.ensure_future(watching.stdout.readline())
        while not reading.done():
            self.say(**fields)
            await asyncio.wait([reading], timeout=0.05)
        return reading.result().decode().rstrip("\n")

    async def test_watch_prints_each_message_once_as_the_store_takes_it(self):
        self.say(text="invented from before")
        async with asyncio.timeout(WAIT):
            watching = await self.watch()
            first = (await self.first_line(watching)).split("\t")
            started = int(first[3].removeprefix("invented "))
            self.assertGreater(started, 1)
            self.say()
            self.say()
            lines = [first] + [
                (await watching.stdout.readline()).decode().rstrip("\n").split("\t")
                for _ in range(started, self.seq)
            ]
        self.assertEqual(
            [line[1:] for line in lines],
            [
                ["2002", "Invented Sender", f"invented {number}"]
                for number in range(started, self.seq + 1)
            ],
        )

    async def test_watch_of_a_chat_prints_that_chat_only(self):
        async with asyncio.timeout(WAIT):
            watching = await self.watch("--chat", "2003", "--json")
            first = json.loads(await self.first_line(watching, chat_id="2003"))
            self.say("2002", text="invented elsewhere")
            self.say("2003", text="invented here")
            lines = [first]
            while lines[-1]["text"] != "invented here":
                lines.append(json.loads(await watching.stdout.readline()))
        self.assertEqual({line["chat_id"] for line in lines}, {"2003"})
        self.assertEqual(
            [line["seq"] for line in lines], sorted({line["seq"] for line in lines})
        )

    async def test_watch_ends_quietly_when_its_reader_stops(self):
        async with asyncio.timeout(WAIT):
            watching = await self.watch()
            await self.first_line(watching)
            watching._transport.get_pipe_transport(1).close()
            while watching.returncode is None:
                self.say()
                await asyncio.sleep(0.05)
            err = await watching.stderr.read()
        self.assertEqual((watching.returncode, err), (0, b""))

    async def test_watch_ends_quietly_when_it_is_interrupted(self):
        async with asyncio.timeout(WAIT):
            watching = await self.watch()
            await self.first_line(watching)
            watching.send_signal(signal.SIGINT)
            _, err = await watching.communicate()
        self.assertEqual((watching.returncode, err), (130, b""))


if __name__ == "__main__":
    unittest.main()
