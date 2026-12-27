import json
import shutil
import subprocess
import sys
import unicodedata

from support import COMMAND, NOW_MS, WAIT, ClientCase, ServedCase, posted

FAMILY = "+82,1000000001"
DENIED = "9001"
OF_ANOTHER = "9002"
UNKNOWN = "9003"
LONG = "2002"
STEERING = "one\ttwo\nthree\\four\x1b[31m\x9b\u202egnirts\u2066\u2028\u200b\U000e0041"
SHOWN_STEERING = (
    r"one\ttwo\nthree\\four\x1b[31m\x9b\u202egnirts\u2066\u2028\u200b\U000e0041"
)
KEPT = "가족 \u3000 e\u0301 \U0001f469\u200d\U0001f467"
CHATS = 130
MESSAGES = 1203


def message(seq, **fields):
    return {
        "seq": seq,
        "chat_id": "1",
        "chat_alias": None,
        "sender": "Invented Sender",
        "text": "invented text",
        "time_ms": NOW_MS,
        "files": [],
    } | fields


class Read(ServedCase):
    @classmethod
    def fill(cls, service):
        many = [str(5000 + number) for number in range(CHATS - 2)]
        service.let_read(LONG, FAMILY, *many)
        service.let_read(OF_ANOTHER, client="second")
        seqs = iter(range(1, 1_000_000))

        def said(chat_id, **fields):
            seq = next(seqs)
            return posted(seq, 3000 + seq, chat_id, **fields)

        service.keep(
            *(
                said(LONG, text=f"invented {number}", time=NOW_MS + number)
                for number in range(MESSAGES)
            ),
            *(said(chat_id, time=NOW_MS) for chat_id in many),
            said(FAMILY, text=STEERING, time=NOW_MS, is_group=True),
            said(FAMILY, text=KEPT, time=NOW_MS + 1000, is_group=True),
            said(DENIED, text="invented denied"),
            said(OF_ANOTHER, text="invented other"),
        )
        service.operate("chats", "alias", FAMILY, "family")

    def lines(self, *words):
        return self.run_client("talk", *words)[0].splitlines()

    def test_chats_lists_every_chat_of_the_token_and_no_other(self):
        listed = [json.loads(line) for line in self.lines("chats", "--json")]
        self.assertEqual(len(listed), CHATS)
        self.assertEqual(len(self.lines("chats")), CHATS)
        ids = {chat["chat_id"] for chat in listed}
        self.assertTrue({LONG, FAMILY} <= ids)
        self.assertFalse({DENIED, OF_ANOTHER} & ids)

    def test_chats_tells_a_chat_by_its_id_alias_and_name(self):
        [family] = [line for line in self.lines("chats") if FAMILY in line]
        self.assertEqual(
            family.split("\t"),
            [
                FAMILY,
                "family",
                "group",
                "answers",
                "2027-01-15T08:00:01+00:00",
                f"Invented Chat {FAMILY}",
            ],
        )

    def test_show_takes_an_id_or_an_alias(self):
        by_id = self.run_client("talk", "show", FAMILY)
        self.assertEqual(self.run_client("talk", "show", "family"), by_id)
        self.assertIn(f"chat\t{FAMILY}\n", by_id[0])
        found = json.loads(self.run_client("talk", "show", "family", "--json")[0])
        self.assertEqual((found["chat_id"], found["alias"]), (FAMILY, "family"))

    def test_chat_that_is_not_allowed_answers_as_one_that_does_not_exist(self):
        for command in ("show", "messages", "watch"):
            said = set()
            for chat in (DENIED, OF_ANOTHER, UNKNOWN, "no-such-alias", "../health", ""):
                out, err = self.run_client("talk", command, chat, code=1)
                self.assertEqual(out, "")
                said.add(err)
            self.assertEqual(len(said), 1, said)
            self.assertIn("chats lists", said.pop())

    def test_messages_are_the_newest_ones_with_the_newest_last(self):
        texts = [line.split("\t")[3] for line in self.lines("messages", LONG)]
        self.assertEqual(
            texts, [f"invented {number}" for number in range(MESSAGES - 50, MESSAGES)]
        )

    def test_long_history_is_read_to_its_end(self):
        everything = [f"invented {number}" for number in range(MESSAGES)]
        for words, expected in (
            (("--all",), everything),
            (("--limit", "1100"), everything[-1100:]),
            (("--limit", "3"), everything[-3:]),
            (("--limit", "5000"), everything),
        ):
            with self.subTest(words=words):
                lines = self.lines("messages", LONG, "--json", *words)
                self.assertEqual([json.loads(line)["text"] for line in lines], expected)

    def test_messages_are_found_by_time_and_text(self):
        self.assertEqual(
            [
                line.split("\t")[3]
                for line in self.lines(
                    *("messages", LONG, "--since", "2027-01-15T08:00:01"),
                    *("--until", "2027-01-15T08:00:01.100", "-q", "ed 100"),
                )
            ],
            [f"invented {number}" for number in range(1000, 1010)],
        )
        self.assertEqual(self.lines("messages", LONG, "-q", "no such text"), [])

    def test_time_finer_than_a_millisecond_keeps_the_side_of_each_message(self):
        first, second = "2027-01-15T08:00:00.000Z", "2027-01-15T08:00:00.001Z"
        for between in (
            "2027-01-15T08:00:00.0005Z",
            "2027-01-15T08:00:00,000000500+00:00",
            "2027-01-15T08:00:00.0009999999Z",
        ):
            for words, expected in (
                (("--until", between), ["invented 0"]),
                (
                    ("--since", between, "--until", "2027-01-15T08:00:00.002Z"),
                    ["invented 1"],
                ),
                (("--until", first), []),
                (("--since", first, "--until", second), ["invented 0"]),
                (
                    ("--since", second, "--until", "2027-01-15T08:00:00.0011Z"),
                    ["invented 1"],
                ),
            ):
                with self.subTest(words=words):
                    lines = self.lines("messages", LONG, *words)
                    self.assertEqual([line.split("\t")[3] for line in lines], expected)

    def test_words_that_cannot_be_read_end_with_2(self):
        for words in (
            ("messages",),
            ("messages", LONG, "--limit", "0"),
            ("messages", LONG, "--limit", "many"),
            ("messages", LONG, "--since", "yesterday"),
            ("messages", LONG, "--since", "1969-12-31"),
            ("messages", LONG, "--until", "0001-01-01"),
            ("messages", LONG, "--all", "--limit", "2"),
            ("invented",),
            ("send",),
        ):
            with self.subTest(words=words):
                self.run_client("talk", *words, code=2)

    def test_time_before_1970_is_named_as_such(self):
        words = "talk", "messages", LONG, "--since", "1969-12-31"
        _, err = self.run_client(*words, code=2)
        self.assertIn("1970", err)
        self.assertEqual(
            len(self.lines("messages", LONG, "--since", "1970-01-01T00:00Z")), 50
        )

    def test_text_of_others_cannot_steer_the_terminal(self):
        steering, kept = self.lines("messages", "family")
        self.assertEqual(
            steering.split("\t"),
            [
                "2027-01-15T08:00:00+00:00",
                "family",
                "Invented Sender",
                SHOWN_STEERING,
                "",
            ],
        )
        self.assertEqual(kept.split("\t")[3], KEPT)

    def test_json_keeps_the_text_and_cannot_steer_the_terminal(self):
        out, _ = self.run_client("talk", "messages", "family", "--json")
        lines = out.split("\n")[:-1]
        self.assertEqual([json.loads(line)["text"] for line in lines], [STEERING, KEPT])
        self.assertIn("가족", out)
        for steering in "\x1b\x9b\u202e\u2066\u2028\u200b\U000e0041":
            self.assertNotIn(steering, out)

    def test_reader_that_stops_early_ends_the_command_quietly(self):
        words = shutil.which("head"), "-n", "1"
        with subprocess.Popen(
            [*COMMAND, "talk", "messages", LONG, "--all"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.environment,
        ) as reading:
            subprocess.run(
                words, check=True, stdin=reading.stdout, stdout=subprocess.DEVNULL
            )
            reading.stdout.close()
            self.assertEqual(reading.stderr.read(), b"")
            self.assertEqual(reading.wait(WAIT), 0)

    def test_output_is_utf_8_where_the_locale_is_not(self):
        self.environment |= {"PYTHONIOENCODING": "ascii"}
        self.assertIn(KEPT, self.run_client("talk", "messages", "family")[0])


class Strange(ClientCase):
    def shown(self, *messages):
        page = {"messages": list(reversed(messages)), "next": None}
        headers = {"Feed-Position": "1", "Store-Generation": "invented"}
        service = self.canned(
            {
                "/v1/chats/1": (200, {}, {"chat_id": "1", "added": {"later": True}}),
                "/v1/messages": (200, headers, page),
            }
        )
        self.configure(talk=self.chat_service(service.url))
        return self.run_client("talk", "messages", "1")[0].splitlines()

    def test_every_character_that_formats_or_controls_is_escaped(self):
        joiners = "\u200c\u200d"
        steering = [
            character
            for character in map(chr, range(sys.maxunicode + 1))
            if unicodedata.category(character) in ("Cc", "Cf", "Cs", "Zl", "Zp")
            and character not in joiners
        ]
        self.assertGreater(len(steering), 2000)
        [line] = self.shown(message(1, text="".join(steering), sender="\u202e"))
        shown = line.replace("\t", "")
        self.assertTrue(shown.isascii() and shown.isprintable(), shown[:200])

    def test_fields_of_a_later_service_change_nothing(self):
        [line] = self.shown(
            message(1, added="later", files=[{"state": "later", "id": 4}])
        )
        self.assertIn("later", line.split("\t")[4])

    def test_time_outside_the_calendar_is_shown_as_it_came(self):
        [line] = self.shown(message(1, time_ms=10**17))
        self.assertEqual(line.split("\t")[0], str(10**17))

    def test_store_that_changes_between_two_pages_is_no_short_history(self):
        page = {"messages": [message(1)], "next": "invented-cursor"}
        generations = iter(["one", "two"])

        def turning():
            headers = {"Feed-Position": "1", "Store-Generation": next(generations)}
            return 200, headers, page

        service = self.canned(
            {"/v1/chats/1": (200, {}, {"chat_id": "1"}), "/v1/messages": turning}
        )
        self.configure(talk=self.chat_service(service.url))
        out, err = self.run_client("talk", "messages", "1", "--all", code=1)
        self.assertEqual(out, "")
        self.assertIn("again", err)

    def test_error_that_this_version_does_not_know_is_told(self):
        for status, error in ((418, "invented_error"), (503, "unavailable")):
            service = self.canned({"/v1/chats": (status, {}, {"error": error})})
            self.configure(talk=self.chat_service(service.url))
            _, err = self.run_client("talk", "chats", code=1)
            self.assertIn(f"{status} {error}", err)

    def test_answer_that_was_cut_is_no_answer(self):
        cut = {"Content-Length": 1000}
        service = self.canned({"/v1/chats": (200, cut, {"chats": []})})
        self.configure(talk=self.chat_service(service.url))
        self.run_client("talk", "chats", code=1)
