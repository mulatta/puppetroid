import json
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from support import (
    COMMAND,
    NOW_MS,
    TOKEN,
    WAIT,
    ClientCase,
    Service,
    free_port,
    until,
)

MESSAGES = 300
CUT_AFTER = 30_000


class Cutting:
    def __init__(self, port):
        self.port = port
        self.cuts = 0
        self.server = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                near, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.relay, args=(near,), daemon=True).start()

    def relay(self, near):
        with near, socket.create_connection(("127.0.0.1", self.port)) as far:
            far.sendall(near.recv(65536))
            left = CUT_AFTER
            while left and (data := far.recv(left)):
                near.sendall(data)
                left -= len(data)
            self.cuts += not left


class WatchCase(ClientCase):
    def watch(self, *words, service="talk"):
        out, err = self.home / "out", self.home / "err"
        with out.open("wb") as to_out, err.open("wb") as to_err:
            watching = subprocess.Popen(
                [*COMMAND, service, "watch", *words],
                stdin=subprocess.DEVNULL,
                stdout=to_out,
                stderr=to_err,
                env=self.environment,
            )

        def stop():
            watching.kill()
            watching.wait()

        self.addCleanup(stop)
        until(lambda: watching.poll() is not None or err.read_text(), "the start")
        return watching

    def printed(self):
        return (self.home / "out").read_text().split("\n")[:-1]

    def said(self):
        return (self.home / "err").read_text()

    def ends(self, watching, code):
        self.assertEqual(watching.wait(WAIT), code, self.said())
        self.assertNotIn("Traceback", self.said())
        self.assertNotIn(TOKEN, self.said() + "\n".join(self.printed()))


class Watch(WatchCase):
    def setUp(self):
        super().setUp()
        self.service = Service(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(self.service.close)
        self.service.let_read("2002", "2003")
        self.service.let_read("9002", client="second")
        self.service.start()
        self.configure(talk=self.chat_service(self.service.url))

    def post(self, *texts, chat_id="2002"):
        for text in texts:
            self.service.post(text, chat_id)

    def post_kept(self, *texts, chat_id="2002"):
        before = self.service.kept()
        self.post(*texts, chat_id=chat_id)
        until(lambda: self.service.kept() == before + len(texts), "the messages")

    def texts(self, count):
        until(lambda: len(self.printed()) >= count, f"{count} messages")
        return [json.loads(line)["text"] for line in self.printed()]

    def test_watch_starts_with_the_next_message(self):
        self.post_kept("invented old")
        self.watch("--json")
        self.post("invented new")
        self.assertEqual(self.texts(1), ["invented new"])

    def places(self):
        return [json.loads(line)["place"] for line in self.printed()]

    def again(self, watching, *words):
        watching.kill()
        watching.wait()
        for name in ("out", "err"):
            (self.home / name).unlink()
        return self.watch(*words)

    def replace_the_store(self):
        self.service.end()
        self.service.operate("account", "reset")
        self.service.let_read("2002")
        self.service.start()

    def test_watch_goes_on_from_each_place_that_it_gave(self):
        self.post_kept("invented old")
        watching = self.watch("--json")
        start = self.said().split()[-1]
        self.post_kept("one", "two", "three")
        self.texts(3)
        first, second, third = self.places()
        for place, texts in (
            (start, ["one", "two", "three"]),
            (first, ["two", "three"]),
            (second, ["three"]),
        ):
            with self.subTest(place=place):
                watching = self.again(watching, "--json", "--after", place)
                self.assertEqual(self.texts(len(texts)), texts)
        out, _ = self.run_client("talk", "messages", "2002", "--json")
        self.assertEqual(json.loads(out.splitlines()[-1])["place"], third)

    def test_place_of_another_store_passes_over_nothing(self):
        watching = self.watch("--json")
        self.post_kept("one", "two")
        self.texts(2)
        place = self.places()[1]
        self.replace_the_store()
        self.post_kept("three", "four", "five")
        self.again(watching, "--json", "--after", place)
        self.assertEqual(self.texts(3), ["three", "four", "five"])
        self.assertIn("new store", self.said())
        self.assertNotIn(place, self.places())

    def test_watch_of_a_chat_leaves_out_the_others(self):
        self.post_kept("one")
        self.watch("2002", "--json")
        self.post("invented other", chat_id="2003")
        self.post("invented hidden", chat_id="9002")
        self.post("two")
        self.assertEqual(self.texts(1), ["two"])

    def test_person_sees_the_line_of_messages(self):
        self.watch()
        self.post("one\n two\u0085")
        until(self.printed, "a message")
        self.assertEqual(
            self.printed(),
            [
                "2027-01-15T08:00:00+00:00\t2002\tInvented Sender\tone\\n\\u2028two\\x85\t"
            ],
        )

    def test_own_replies_are_no_messages(self):
        self.post_kept("one")
        self.watch("--json")
        reply = {"chat_id": "2002", "text": "invented reply", "client_key": "key-1"}
        item = self.service.ask("POST", "/v1/outbox", reply)
        path = f"/v1/outbox/{item['id']}"
        until(lambda: self.service.ask("GET", path)["state"] == "executed", "the reply")
        self.post("two")
        self.assertEqual(self.texts(1), ["two"])

    def test_watch_that_starts_before_the_service_loses_nothing(self):
        self.post_kept("one")
        watching = self.watch("--json")
        self.post_kept("two")
        self.texts(1)
        [place] = self.places()
        watching.kill()
        self.service.end()
        self.watch("2002", "--json", "--after", place)
        until(lambda: "Trying again" in self.said(), "the first try")
        self.service.start()
        self.post("three")
        self.assertEqual(self.texts(1), ["three"])

    def test_killed_service_loses_and_repeats_nothing(self):
        self.watch("--json")
        expected = [f"invented {number}" for number in range(MESSAGES)]
        self.post(*expected[:100])
        self.texts(30)
        self.service.end(signal.SIGKILL)
        self.post(*expected[100:200])
        until(lambda: "Trying again" in self.said(), "the note")
        self.service.start()
        self.post(*expected[200:])
        self.assertEqual(self.texts(MESSAGES), expected)
        until(lambda: "\nconnected\n" in self.said(), "the second note")
        self.assertEqual(self.said().count("Trying again"), 1)

    def test_cut_connection_loses_and_repeats_nothing(self):
        relay = Cutting(self.service.port)
        self.addCleanup(relay.server.close)
        self.configure(talk=self.chat_service(relay.url))
        expected = [f"invented {number}" for number in range(MESSAGES)]
        self.post(*expected[:150])
        self.watch("--json", "--after", "0")
        self.post(*expected[150:])
        self.assertEqual(self.texts(MESSAGES), expected)
        self.assertGreater(relay.cuts, 1)

    def test_new_store_is_read_from_its_first_message(self):
        self.post_kept("one", "two")
        self.watch("--json")
        self.replace_the_store()
        self.post("three", "four")
        self.assertEqual(self.texts(2), ["three", "four"])
        self.assertIn("new store", self.said())

    def test_chat_that_was_taken_away_ends_the_watch_of_it(self):
        self.post_kept("one")
        watching = self.watch("2002")
        self.service.end()
        self.service.operate("chats", "deny", "2002")
        self.service.start()
        self.ends(watching, 1)
        self.assertIn("no such chat", self.said())

    def test_interrupt_ends_the_watch_quietly(self):
        watching = self.watch()
        watching.send_signal(signal.SIGINT)
        self.ends(watching, 130)

    @unittest.skipUnless(Path("/proc/self/cmdline").exists(), "it reads /proc")
    def test_token_is_in_the_arguments_of_no_process(self):
        self.configure(
            talk=self.chat_service(
                self.service.url,
                {"command": [shutil.which("cat"), str(self.token_file)]},
            )
        )
        watching = self.watch()
        line = Path(f"/proc/{watching.pid}/cmdline").read_bytes()
        self.assertIn(b"watch", line)
        self.assertNotIn(TOKEN.encode(), line)


class Follow(WatchCase):
    def follow(self, *streams, after="0"):
        headers = {"Feed-Position": "9", "Store-Generation": "invented"}
        answers = iter(streams)

        def stream():
            answer = next(answers)
            return answer if isinstance(answer, tuple) else (200, headers, answer)

        self.server = self.canned(
            {
                "/v1/messages": (200, headers, {"messages": [], "next": None}),
                "/v1/events": stream,
            }
        )
        self.configure(talk=self.chat_service(self.server.url))
        watching = self.watch("--after", after)
        self.ends(watching, 1)
        return [
            path.partition("?")[2]
            for path, _ in self.server.seen
            if path.startswith("/v1/events")
        ]

    def test_event_of_a_later_service_is_passed_over(self):
        message = {
            "seq": 8,
            "chat_id": "1",
            "sender": "Invented Sender",
            "text": f"invented {TOKEN} text",
            "time_ms": NOW_MS,
            "files": [],
            "later": {},
        }
        asked = self.follow(
            b"retry: 5\n\nevent: later\nid: 7\ndata: later\n\n: keep-alive\n\n",
            f"id: 8\ndata: {json.dumps(message)}\n\nid: 9\ndata: {{".encode(),
            (401, {}, {"error": "unauthorized"}),
        )
        self.assertEqual(asked, ["after=0", "after=7", "after=8"])
        [line] = self.printed()
        self.assertIn("invented [token] text", line)
        self.assertIn("refused the token", self.said())

    def test_service_that_is_unavailable_for_a_while_is_asked_again(self):
        unavailable = 503, {}, {"error": "unavailable"}
        asked = self.follow(unavailable, unavailable, (401, {}, {}), after="3@invented")
        self.assertEqual(asked, ["after=3"] * 3)
        self.assertIn("503 unavailable", self.said())

    def test_service_that_does_not_answer_at_the_start_ends_the_watch(self):
        self.configure(talk=self.chat_service("http://127.0.0.1:1"))
        self.ends(self.watch(), 1)
        self.assertIn("cannot reach", self.said())

    def test_watch_with_a_place_waits_for_a_service_that_is_down(self):
        port = free_port()
        self.configure(talk=self.chat_service(f"http://127.0.0.1:{port}"))
        for chat in ((), ("1",)):
            with self.subTest(chat=chat):
                watching = self.watch(*chat, "--after", "3@invented")
                until(lambda: "Trying again" in self.said(), "the first try")
                self.assertIsNone(watching.poll())
                self.assertIn("Connection refused", self.said())

    def test_place_names_its_store(self):
        self.configure(talk=self.chat_service("http://127.0.0.1:1"))
        for after in ("7", "-1", "last", "7@", "@invented", "7@a b", "1" * 19 + "@a"):
            with self.subTest(after=after):
                self.ends(self.watch(f"--after={after}"), 2)
                self.assertIn("place", self.said())

    def test_store_whose_name_cannot_be_typed_gives_no_place(self):
        headers = {"Feed-Position": "9", "Store-Generation": "$(invented)"}
        answer = 200, headers, {"messages": [], "next": None}
        service = self.canned({"/v1/messages": answer})
        self.configure(talk=self.chat_service(service.url))
        self.ends(self.watch(), 1)
        self.assertIn("not as a service of this kind", self.said())
