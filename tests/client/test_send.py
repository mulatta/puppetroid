import asyncio
import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from support import (
    COMMAND,
    STORE,
    ClientCase,
    Losing,
    Service,
    free_port,
    until,
)

from puppetroid.adapter.testing import Screen, View

TEXT = "invented words"
REJECTED = {"outcome": "failed", "reason": "rejected", "detail": "invented"}
SHARED = ("share.send", "invented.app")
FAST = "import time\nreal = time.monotonic\ntime.monotonic = lambda: real() * 40\n"


@contextlib.contextmanager
def full_pipe():
    reader, writer = os.pipe()
    try:
        os.set_blocking(writer, False)
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(writer, b"x")
        os.set_blocking(writer, True)
        yield writer
    finally:
        os.close(reader)
        os.close(writer)


@contextlib.contextmanager
def typing():
    near, terminal = os.openpty()
    try:
        yield near, terminal
    finally:
        os.close(near)
        os.close(terminal)


class SendCase(ClientCase):
    def send(self, *words, code=0, typed=b""):
        out, err = self.run_client("talk", "send", *words, code=code, typed=typed)
        self.assertNotIn(TEXT, out + err)
        return out, err

    def sending(self, *words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE):
        started = subprocess.Popen(
            [*COMMAND, "talk", "send", *words],
            env=self.environment,
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
        )

        def stop():
            started.kill()
            started.communicate()

        self.addCleanup(stop)
        return started

    def ends(self, started, code):
        out, err = ((said or b"").decode() for said in started.communicate(timeout=90))
        self.assertNotIn("Traceback", err)
        self.assertNotIn(TEXT, out + err)
        self.assertEqual(started.returncode, code, err)
        return out, err


class Send(SendCase):
    def setUp(self):
        super().setUp()
        self.service = self.started()
        self.configure(talk=self.chat_service(self.service.url))

    def started(self):
        service = Service(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.addCleanup(service.close)
        service.let_read("2002", "2003")
        service.let_read("9002", client="second")
        service.start()
        service.post("one")
        until(lambda: service.kept() == 1, "the message")
        return service

    def relayed(self):
        relay = Losing(self.service.port)
        self.addCleanup(relay.server.close)
        self.configure(talk=self.chat_service(relay.url))
        return relay

    def phone_got(self):
        return [reply["text"] for reply in self.service.owner.replies]

    def queued(self):
        found = self.service.ask("GET", "/v1/health")["outbox"]
        return sum(found[state] for state in ("queued", "sending"))

    def hold(self):
        held = asyncio.Event()
        self.service.owner.answers = [held]
        self.addCleanup(self.service.loop.call_soon_threadsafe, held.set)
        return lambda: self.service.loop.call_soon_threadsafe(held.set)

    def test_help_gives_each_exit_code_a_line(self):
        out, _ = self.run_client("talk", "send", "--help")
        for code in (0, 1, 2, 3, 4, 130, 143):
            self.assertRegex(out, rf"(?m)^  {code} +\S")

    def test_signal_before_the_text_ends_sent_nothing(self):
        for how, code in ((signal.SIGINT, 130), (signal.SIGTERM, -signal.SIGTERM)):
            with self.subTest(how=how), typing() as (_, terminal):
                started = self.sending("2002", stdin=terminal)
                self.assertIn(b"Type the text", started.stderr.readline())
                started.send_signal(how)
                self.ends(started, code)
        self.assertEqual((self.phone_got(), self.queued()), ([], 0))

    def test_store_replaced_while_the_text_is_typed_gets_no_message(self):
        relay, another = self.relayed(), self.started()
        with typing() as (near, terminal):
            started = self.sending("2002", stdin=terminal)
            self.assertIn(b"Type the text", started.stderr.readline())
            relay.port = another.port
            os.write(near, f"{TEXT}\n\x04".encode())
            _, err = self.ends(started, 1)
        self.assertIn("nothing was sent", err)
        self.assertIn("new store", err)
        self.assertEqual((self.phone_got(), another.owner.replies), ([], []))

    def test_text_reaches_the_phone_once(self):
        out, err = self.send("2002", TEXT)
        self.assertEqual((self.phone_got(), err), ([TEXT], ""))
        self.assertIn("state\texecuted\n", out)
        out, _ = self.send("2002", TEXT, "--json")
        self.assertEqual(json.loads(out)["state"], "executed")
        self.assertEqual(self.phone_got(), [TEXT] * 2)

    def test_text_comes_from_the_standard_input(self):
        for typed, text in (
            ("one\n  two\n", "one\n  two"),
            ("한글 \U0001f469\r\n", "한글 \U0001f469"),
            ("one\n\n", "one\n"),
        ):
            self.send("2002", typed=typed.encode())
            self.assertEqual(self.phone_got()[-1], text)

    def test_text_may_look_like_an_option(self):
        self.send("2002", "--", "--no-wait")
        self.assertEqual(self.phone_got(), ["--no-wait"])

    def test_what_is_no_text_is_refused(self):
        for words, typed in (
            (("",), b""),
            ((" \n\t　",), b""),
            ((), b""),
            ((), b" \n\n"),
            ((), b"\xff"),
            ((os.fsdecode(b"\xff"),), b""),
            (("one", "two"), b""),
            ((TEXT, "--key", ""), b""),
        ):
            with self.subTest(words=words, typed=typed):
                self.send("2002", *words, code=2, typed=typed)
        self.send(code=2)
        self.assertEqual((self.phone_got(), self.queued()), ([], 0))

    def test_no_wait_prints_the_id(self):
        let_go = self.hold()
        out, err = self.send("2002", TEXT, "--no-wait", code=4)
        self.assertEqual(err, "")
        until(lambda: self.phone_got() == [TEXT], "the reply")
        self.run_client("talk", "outbox", out.strip(), code=4)
        let_go()
        until(lambda: self.queued() == 0, "the end")
        self.run_client("talk", "outbox", out.strip())

    def test_store_replaced_after_a_lost_answer_gets_no_second_message(self):
        relay, another = self.relayed(), self.started()
        relay.lose["POST"] = 1
        started = self.sending("2002", TEXT)
        until(lambda: relay.lost == 1 and self.phone_got() == [TEXT], "the loss")
        relay.port = another.port
        _, err = self.ends(started, 3)
        self.assertIn("new store", err)
        self.assertIn("An earlier request of this send may have", err)
        self.assertNotIn("This send sent nothing", err)
        self.assertNotIn("Nothing was written to the new store", err)
        self.assertNotIn("--key", err)
        self.assertEqual((self.phone_got(), another.owner.replies), ([TEXT], []))

    def test_service_that_does_not_read_the_named_store_gets_no_second_message(self):
        relay, another = self.relayed(), self.started()
        relay.drops_store = True
        for sent, words in enumerate(((), ("--no-wait",)), 1):
            with self.subTest(words=words):
                relay.port = self.service.port
                relay.lose["POST"] = 1
                started = self.sending("2002", TEXT, *words)
                until(lambda sent=sent: relay.lost == sent, "the loss")
                until(lambda sent=sent: self.phone_got() == [TEXT] * sent, "the text")
                relay.port = another.port
                out, err = self.ends(started, 3)
                self.assertEqual(out, "")
                self.assertIn("new store", err)
                self.assertEqual(another.owner.replies, [])

    def test_send_for_a_store_that_the_service_replaced_sends_nothing(self):
        relay, another = self.relayed(), self.started()
        before = self.service.item(1).partition("@")[2]
        relay.port = another.port
        _, err = self.send("2002", TEXT, "--store", before, code=1)
        self.assertIn("nothing was sent", err)
        self.assertIn("new store", err)
        _, err = self.send("2002", TEXT, "--key", "key", "--store", before, code=3)
        self.assertIn("new store", err)
        self.assertIn("sent nothing", err)
        self.assertNotIn("--key", err)
        waiting = another.ask("GET", "/v1/health")["outbox"]
        self.assertEqual((waiting["queued"], another.owner.replies), (0, []))
        relay.port = self.service.port
        self.send("2002", TEXT, "--key", "key", "--store", before)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_item_is_not_looked_up_in_the_next_store(self):
        relay, another = self.relayed(), self.started()
        item = self.send("2003", TEXT, "--no-wait", code=4)[0].strip()
        relay.port = another.port
        self.send("2002", "another")
        out, err = self.run_client("talk", "outbox", item, code=3)
        self.assertEqual(out, "")
        self.assertIn("another store", err)
        relay.port = self.service.port
        self.run_client("talk", "outbox", item, code=4)

    def test_token_that_cannot_be_read_hides_no_earlier_send(self):
        self.send("2002", TEXT, "--key", "invented-key")
        self.token_file.rename(self.home / "away")
        _, err = self.send("2002", TEXT, "--key", "invented-key", code=3)
        self.assertIn("cannot read the token file", err)
        self.assertIn("--key invented-key", err)
        _, err = self.send("2002", TEXT, code=1)
        self.assertIn("nothing was sent", err)
        (self.home / "away").rename(self.token_file)
        self.send("2002", TEXT, "--key", "invented-key")
        self.assertEqual(self.phone_got(), [TEXT])

    def test_interrupt_before_the_request_sent_nothing(self):
        begun = self.home / "begun"
        command = "sh", "-c", 'touch "$0"; exec sleep 30', str(begun)
        token = {"command": command}
        self.configure(talk=self.chat_service(self.service.url, token))
        for words, code in ((), 1), (("--key", "invented-key"), 3):
            started = self.sending("2002", TEXT, *words)
            until(begun.exists, "the token command")
            started.send_signal(signal.SIGINT)
            _, err = self.ends(started, code)
            self.assertIn("interrupted", err)
            begun.unlink()

    def test_interrupt_while_the_result_is_printed_keeps_its_code(self):
        for how in (signal.SIGINT, signal.SIGTERM):
            with full_pipe() as unread:
                started = self.sending("2002", how.name, stdout=unread)
                until(lambda how=how: how.name in self.phone_got(), "the reply")
                until(lambda: self.queued() == 0, "the end")
                time.sleep(1)
                self.assertIsNone(started.poll())
                started.send_signal(how)
                _, err = self.ends(started, 0)
            self.assertIn("executed", err)
            self.assertIn("outbox " + self.service.item(len(self.phone_got())), err)

    def test_chat_where_another_client_answers_says_why(self):
        self.service.let_read("9002", client="first")
        self.service.let_read("9002", client="second")
        self.service.post("two", "9002")
        until(lambda: self.service.kept() == 2, "the message")
        _, err = self.send("9002", TEXT, code=1)
        self.assertIn("nothing was sent", err)
        self.assertIn("only reads that chat", err)

    def test_chat_that_the_token_does_not_read_answers_as_one_that_does_not_exist(self):
        said = {self.send(chat, TEXT, code=1) for chat in ("9002", "9009", "nobody")}
        self.assertEqual(len(said), 1, said)
        self.assertIn("no such chat", said.pop()[1])

    def test_reply_that_failed_ends_with_1_and_its_reason(self):
        self.service.owner.answers = [REJECTED]
        out, _ = self.send("2002", TEXT, code=1)
        self.assertIn("reason\trejected\n", out)

    def file(self, name, data=b"invented" * 20_000):
        path = self.home / name
        path.write_bytes(data)
        return str(path)

    def shared(self):
        return [
            (file["name"], file["data"])
            for share in self.service.owner.shares
            for file in share["files"]
        ]

    def shows(self, name):
        self.service.owner.after[SHARED] = Screen(SHARED[1], View("shown", text=name))

    def test_file_reaches_the_phone_once_also_when_the_answer_is_lost(self):
        relay = self.relayed()
        relay.lose["POST"] = 1
        self.shows("사진 1.png")
        out, _ = self.send("2002", "--file", self.file("사진 1.png"))
        self.assertIn("state\texecuted\n", out)
        self.assertEqual(self.shared(), [("사진 1.png", b"invented" * 20_000)])

    def test_file_that_the_service_refuses_says_why(self):
        _, err = self.send("2002", "--file", self.file("a.exe"), code=1)
        self.assertIn("never takes a file of this kind", err)
        self.assertEqual((self.shared(), self.queued()), ([], 0))

    def test_what_is_no_file_to_send_is_refused(self):
        for words in (
            ("--file", str(self.home / "gone.png")),
            ("--file", str(self.home)),
            ("--file", self.file("empty.png", b"")),
            ("--file", self.file("a.png"), TEXT),
        ):
            with self.subTest(words=words):
                self.send("2002", *words, code=2)
        self.assertEqual((self.shared(), self.phone_got()), ([], []))

    def test_file_that_changed_under_its_key_is_refused(self):
        self.shows("a.png")
        self.send("2002", "--file", self.file("a.png"), "--key", "one")
        changed = self.file("a.png", b"another")
        _, err = self.send("2002", "--file", changed, "--key", "one", code=3)
        self.assertIn("has this key already", err)
        self.assertEqual(len(self.shared()), 1)

    def test_text_that_is_too_long_is_not_sent(self):
        for size in (70_000, 8_000_000):
            _, err = self.send("2002", code=1, typed=b"x" * size)
            self.assertIn("too long", err)

    def test_lost_answers_send_nothing_twice(self):
        relay = self.relayed()
        relay.lose["POST"] = 2
        let_go = self.hold()
        started = self.sending("2002", TEXT)
        until(lambda: "POST" in relay.passed, "the answer")
        relay.lose["GET"] = 2
        until(lambda: relay.lost == 4, "the lost answers")
        let_go()
        _, err = self.ends(started, 0)
        self.assertEqual(err.count("Asking again"), 2)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_service_that_is_down_is_told_at_once(self):
        self.service.end()
        _, err = self.send("2002", TEXT, code=1)
        self.assertIn("nothing was sent", err)
        self.service.start()
        self.assertEqual((self.phone_got(), self.queued()), ([], 0))

    def test_service_killed_before_its_answer_arrives_sends_once(self):
        relay = self.relayed()
        relay.lose["POST"] = 1
        started = self.sending("2003", TEXT)
        until(lambda: relay.lost == 1, "the lost answer")
        self.service.end(signal.SIGKILL)
        self.service.start()
        self.service.post("two", "2003")
        self.ends(started, 0)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_service_killed_while_a_message_is_queued_sends_once(self):
        started = self.sending("2003", TEXT)
        until(lambda: self.queued() == 1, "the item")
        self.service.end(signal.SIGKILL)
        self.service.start()
        self.service.post("two", "2003")
        self.ends(started, 0)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_service_killed_while_the_phone_sends_leaves_it_unknown(self):
        self.hold()
        started = self.sending("2002", TEXT)
        until(lambda: self.phone_got() == [TEXT], "the reply")
        self.service.end(signal.SIGKILL)
        self.service.start()
        out, err = self.ends(started, 3)
        self.assertIn("state\tunknown\n", out)
        self.assertIn("before you send it again", err)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_killed_client_goes_on_with_its_key(self):
        started = self.sending("2003", TEXT, "--key", "invented-key")
        until(lambda: self.queued() == 1, "the item")
        started.kill()
        started.wait()
        again = self.sending("2003", TEXT, "--key", "invented-key")
        self.service.post("two", "2003")
        self.ends(again, 0)
        self.send("2003", TEXT, "--key", "invented-key")
        self.assertEqual(self.phone_got(), [TEXT])

    def test_key_is_one_word_that_a_shell_leaves_whole(self):
        for key in ("order 17", "a;b", "$HOME", "it's", "=sh", "-draft", "~a", "a=b"):
            with self.subTest(key=key):
                _, err = self.send("2002", TEXT, f"--key={key}", code=2)
                self.assertIn("a key is one word", err)
        self.assertEqual(self.phone_got(), [])

    def test_key_of_another_text_is_refused(self):
        self.send("2002", TEXT, "--key", "invented-key")
        _, err = self.send("2002", "another", "--key", "invented-key", code=3)
        self.assertNotIn("nothing was sent", err)
        self.assertIn("has this key already", err)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_key_of_an_alias_that_moved_hides_no_earlier_send(self):
        self.service.operate("chats", "alias", "2002", "family")
        self.send("family", TEXT, "--key", "invented-key")
        self.service.operate("chats", "alias", "2002", "--clear")
        self.service.post("two", "2003")
        until(lambda: self.service.kept() == 2, "the message")
        self.service.operate("chats", "alias", "2003", "family")
        _, err = self.send("family", TEXT, "--key", "invented-key", code=3)
        self.assertNotIn("nothing was sent", err)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_chat_may_be_named_by_its_alias(self):
        self.service.operate("chats", "alias", "2002", "family")
        out, _ = self.send("family", TEXT, "--json")
        self.assertEqual(json.loads(out)["chat_id"], "2002")
        relay = self.relayed()
        relay.lose["POST"] = 1
        self.send("family", "another")
        self.assertEqual(self.phone_got(), [TEXT, "another"])

    def test_key_of_a_chat_that_was_taken_away_still_tells_of_its_message(self):
        self.send("2002", TEXT, "--key", "invented-key")
        self.service.operate("chats", "deny", "2002")
        out, _ = self.send("2002", TEXT, "--key", "invented-key")
        self.assertIn("state\texecuted\n", out)
        _, err = self.send("2002", "another", "--key", "invented-key", code=3)
        self.assertIn("no such chat", err)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_two_sends_at_once(self):
        texts = ["first text", "second text"]
        both = [self.sending("2002", text) for text in texts]
        for started in both:
            self.ends(started, 0)
        self.assertEqual(sorted(self.phone_got()), texts)
        words = "2002", TEXT, "--key", "invented-key"
        for started in [self.sending(*words) for _ in range(2)]:
            self.ends(started, 0)
        self.assertEqual(self.phone_got()[2:], [TEXT])

    def interrupted(self, how):
        relay, let_go = self.relayed(), self.hold()
        started = self.sending("2002", TEXT, "--json")
        until(lambda: relay.passed[-1:] == ["GET"] and "POST" in relay.passed, "a look")
        started.send_signal(how)
        out, err = self.ends(started, 4)
        item = json.loads(out)["item"]
        self.assertIn(f"outbox {item}", err)
        let_go()
        until(lambda: self.queued() == 0, "the end")
        self.run_client("talk", "outbox", item)
        self.assertEqual(self.phone_got(), [TEXT])

    def test_interrupt_does_not_take_the_message_back(self):
        self.interrupted(signal.SIGINT)

    def test_termination_does_not_take_the_message_back(self):
        self.interrupted(signal.SIGTERM)

    def test_replaced_store_leaves_it_unknown(self):
        started = self.sending("2003", TEXT)
        until(lambda: self.queued() == 1, "the item")
        self.service.end()
        self.service.operate("account", "reset")
        self.service.start()
        _, err = self.ends(started, 3)
        self.assertIn("another store", err)

    def test_long_wait_says_what_it_waits_for(self):
        started = self.sending("2003", TEXT)
        self.assertIn(b"no_reply_target", started.stderr.readline())
        self.service.post("two", "2003")
        self.ends(started, 0)


class Answered(SendCase):
    def item(self, **fields):
        item = {"id": 4, "chat_id": "1", "client_key": "key", "reason": None}
        return item | {"state": "queued"} | fields

    def serve(self, posted, shown=None):
        shown = shown or (200, {}, self.item())
        service = self.canned({"/v1/outbox": posted, "/v1/outbox/4": shown})
        self.configure(talk=self.chat_service(service.url))
        return service

    def posts(self, service):
        return [path for path, _ in service.seen if path == "/v1/outbox"]

    def stores(self, service):
        return [
            headers.get("Store-Generation")
            for path, headers in service.seen
            if path == "/v1/outbox"
        ]

    def test_every_state_has_its_code(self):
        for code, fields in (
            (0, {"state": "executed"}),
            (1, {"state": "failed"}),
            (3, {"state": "unknown"}),
            (3, {"state": "later"}),
        ):
            with self.subTest(fields=fields):
                self.serve((202, {}, self.item()), (200, {}, self.item(**fields)))
                out, _ = self.send("1", TEXT, "--key", "key", code=code)
                self.assertIn(f"item\t4@{STORE}\n", out)
                self.assertIn(f"state\t{fields['state']}\n", out)

    def test_send_names_the_store_that_it_read(self):
        service = self.serve((202, {}, self.item(state="executed")))
        self.send("1", TEXT, "--key", "key")
        self.assertEqual(self.stores(service), [STORE])

    def test_send_names_the_store_that_it_is_told(self):
        service = self.serve((202, {}, self.item(state="executed")))
        named = {"Store-Generation": "another-store"}
        service.answers["/v1/messages"] = 200, named, {}
        out, _ = self.send("1", TEXT, "--key", "key", "--store", "another-store")
        self.assertEqual(self.stores(service), ["another-store"])
        self.assertIn("item\t4@another-store\n", out)

    def test_store_is_one_word_that_names_a_store(self):
        service = self.serve((202, {}, self.item(state="executed")))
        for store in ("two words", "a@b", "", "x" * 129):
            with self.subTest(store=store):
                _, err = self.send("1", TEXT, f"--store={store}", code=2)
                self.assertIn("a store is", err)
        self.assertEqual(self.posts(service), [])

    def test_store_replaced_before_the_request_arrived_sent_nothing(self):
        service = self.serve((412, {}, {"error": "store_replaced"}))
        _, err = self.send("1", TEXT, code=1)
        self.assertIn("nothing was sent", err)
        self.assertIn("new store", err)
        self.assertNotIn("--key", err)
        self.assertEqual(len(self.posts(service)), 1)

    def test_store_replaced_under_a_given_key_hides_no_earlier_send(self):
        service = self.serve((412, {}, {"error": "store_replaced"}))
        _, err = self.send("1", TEXT, "--key", "key", code=3)
        self.assertNotIn("nothing was sent", err)
        self.assertIn("new store", err)
        self.assertIn("sent nothing", err)
        self.assertNotIn("--key", err)
        self.assertEqual(len(self.posts(service)), 1)

    def test_store_replaced_after_a_lost_answer_leaves_it_unknown(self):
        answers = iter([(503, {}, {}), (412, {}, {"error": "store_replaced"})])
        service = self.serve(lambda: next(answers))
        _, err = self.send("1", TEXT, code=3)
        self.assertIn("new store", err)
        self.assertIn("An earlier request of this send may have", err)
        self.assertNotIn("This send sent nothing", err)
        self.assertNotIn("--key", err)
        self.assertEqual(self.stores(service), [STORE, STORE])

    def test_refusal_says_nothing_about_an_earlier_send_with_the_key(self):
        for status in (400, 409, 413, 422):
            with self.subTest(status=status):
                self.serve((status, {}, {"error": "invented"}))
                _, err = self.send("1", TEXT, "--key", "key", code=3)
                self.assertNotIn("nothing was sent", err)
                self.assertIn("not known", err)
        self.serve((413, {}, {}))
        _, err = self.send("1", TEXT, code=1)
        self.assertIn("nothing was sent", err)

    def test_item_of_another_chat_is_no_success(self):
        another = self.item(state="executed", chat_id="2")
        for posted, shown in (
            ((202, {}, another), None),
            ((202, {}, self.item()), another),
        ):
            with self.subTest(shown=shown):
                service = self.serve(posted, shown and (200, {}, shown))
                service.answers["/v1/chats/1"] = 200, {}, {"chat_id": "1"}
                out, _ = self.send("1", TEXT, "--key", "key", code=3)
                self.assertEqual(out, "")

    def test_alias_that_cannot_be_looked_up_leaves_it_unknown(self):
        service = self.serve((202, {}, self.item(state="executed")))
        service.answers["/v1/chats/family"] = 404, {}, {"error": "not_found"}
        _, err = self.send("family", TEXT, "--key", "key", code=3)
        self.assertNotIn("nothing was sent", err)
        answers = iter([(503, {}, {}), (200, {}, {"chat_id": "1"})])
        service.answers["/v1/chats/family"] = lambda: next(answers)
        self.send("family", TEXT, "--key", "key")

    def test_answer_about_another_message_is_no_success(self):
        nameless = self.item(state="executed")
        del nameless["client_key"]
        for answer in (self.item(state="executed", client_key="another"), nameless):
            for words in ((), ("--key", "key")):
                with self.subTest(answer=answer, words=words):
                    self.serve((202, {}, answer))
                    out, err = self.send("1", TEXT, *words, code=3)
                    self.assertEqual(out, "")
                    self.assertIn("--key", err)

    def test_item_of_another_message_under_the_same_id_is_not_taken(self):
        another = self.item(client_key="another", state="executed")
        self.serve((202, {}, self.item()), (200, {}, another))
        out, err = self.send("1", TEXT, "--key", "key", code=3)
        self.assertEqual(out, "")
        self.assertIn("no longer has it", err)

    def test_reason_cannot_steer_the_terminal(self):
        self.patch_python(FAST)
        waiting = self.item(reason="\x1b[31m")
        answers = iter([waiting, waiting, self.item(state="executed")])
        self.serve((202, {}, waiting), lambda: (200, {}, next(answers)))
        _, err = self.send("1", TEXT, "--key", "key")
        self.assertIn(r"\x1b[31m", err)
        self.assertNotIn("\x1b", err)

    def test_answer_that_never_comes_ends_with_the_key(self):
        self.patch_python(FAST)
        cut = {"Content-Length": 1000}
        service = self.serve((202, cut, self.item()))
        _, err = self.send("1", TEXT, code=3)
        key, store = err.split("--key ")[1].strip().split(" --store ")
        self.assertEqual(store, STORE)
        self.assertGreater(len(self.posts(service)), 1)
        self.assertNotIn("nothing was sent", err)
        service = self.serve((202, {}, self.item(state="executed", client_key=key)))
        self.send("1", TEXT, "--key", key, "--store", store)
        self.assertEqual(self.stores(service), [STORE])

    def test_given_key_leaves_the_outcome_open_when_nobody_answers(self):
        self.patch_python(FAST)
        self.configure(talk=self.chat_service(f"http://127.0.0.1:{free_port()}"))
        for words, typed in ((TEXT,), b""), ((), TEXT.encode()):
            with self.subTest(words=words):
                given = *words, "--key", "invented-key"
                _, err = self.send("1", *given, code=3, typed=typed)
                self.assertIn("--key invented-key", err)
        _, err = self.send("1", code=1, typed=TEXT.encode())
        self.assertIn("nothing was sent", err)

    def test_service_that_stays_away_during_the_wait_leaves_it_unknown(self):
        self.patch_python(FAST)
        self.serve((202, {}, self.item()), (503, {}, {"error": "unavailable"}))
        _, err = self.send("1", TEXT, "--key", "key", code=3)
        self.assertIn(f"outbox 4@{STORE}", err)

    def test_answer_that_cannot_be_read_leaves_it_unknown(self):
        for answer in (
            (202, {}, b"<html>"),
            (202, {}, {}),
            (202, {}, {"id": "4", "state": "executed"}),
            (200, {}, {}),
        ):
            with self.subTest(answer=answer):
                service = self.serve(answer)
                _, err = self.send("1", TEXT, code=3)
                self.assertIn("--key", err)
                self.assertEqual(len(self.posts(service)), 1)

    def test_refusal_is_sure_only_when_nothing_was_lost(self):
        later = 422, {}, {"error": "later_error"}
        self.serve(later)
        _, err = self.send("1", TEXT, code=1)
        self.assertIn("nothing was sent: the service answered 422 later_error", err)
        self.serve((401, {}, {"error": "unauthorized"}))
        self.send("1", TEXT, code=1)
        answers = iter([(503, {}, {}), later])
        self.serve(lambda: next(answers))
        self.send("1", TEXT, code=3)

    def test_interrupt_before_the_answer_ends_with_the_key(self):
        cut = {"Content-Length": 1000}
        service = self.serve((202, cut, self.item()))
        started = self.sending("1", TEXT)
        until(lambda: self.posts(service), "the request")
        started.send_signal(signal.SIGINT)
        _, err = self.ends(started, 3)
        self.assertIn("--key", err)
