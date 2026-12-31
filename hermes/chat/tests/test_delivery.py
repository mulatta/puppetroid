import contextlib
import importlib.util
import json
import re
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from hermeshome import Gateway, handled, profile, settings
from stubmodel import StubModel
from support import ALLOWED, CLIENT, DENIED, JPEG, SHARING, TOKEN, Served

from puppetroid.adapter.chat.api import Api
from puppetroid.adapter.chat.channel import Ends, Executed, Failed, Unknown
from puppetroid.adapter.chat.model import Client

if importlib.util.find_spec("hermes_cli") is None:
    raise unittest.SkipTest("Hermes is not installed")

PLATFORM = "puppetroid-invented"
SENDER, OTHER = "invented-sender", "invented-other"
STRANGER = "invented-stranger"
FIRST, SECOND, THIRD = (
    f"{word} " * 10 + "end." for word in ("first", "second", "third")
)
ANSWER = [FIRST, SECOND, THIRD]
WORDS = ("first", "second", "third", "fourth", "fifth")
WAIT = 60


class Delivery(Served, unittest.TestCase):
    app = SHARING
    max_sent = 1000

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.serve(home, self.addCleanup)
        self.allow(DENIED)
        self.model = StubModel()
        self.model.answer = lambda model, asked: "\n\n".join(ANSWER)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        self.profile = home / ".hermes"
        platform = {
            "enabled": True,
            "url": self.url,
            "max_message_length": 100,
            "require_mention": False,
            "group_shared_session": False,
            "history_backfill": False,
            "allow_admin_from": ["nobody"],
            "group_allow_admin_from": ["nobody"],
            "unauthorized_dm_behavior": "ignore",
        }
        profile(
            self.profile,
            settings(self.model, "invented-model")
            | {"gateway": {"platforms": {PLATFORM: platform}}},
            {
                "PUPPETROID_INVENTED_TOKEN": TOKEN,
                "PUPPETROID_INVENTED_ALLOWED_USERS": f"{SENDER},{OTHER}",
            },
        )
        self.gateway = Gateway(home, self.profile)
        self.addCleanup(self.gateway.kill)
        self.gateway.start()

    def until(self, done):
        deadline = time.monotonic() + WAIT
        while not done():
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"{self.outbox()}\n{[call.text for call in self.model.calls]}\n"
                    + self.gateway.log()[-4000:]
                )
            time.sleep(0.05)

    def texts(self):
        return [text for _, text in self.outbox()]

    def noted(self):
        folder = self.profile / "plugin-data" / PLATFORM / "replies"
        return sorted(
            path.name for path in folder.iterdir() if path.suffix != ".partial"
        )

    def read(self):
        last = self.store.position(Client(CLIENT))
        self.feed.publish(last)
        seq = self.profile / "plugin-data" / PLATFORM / "seq"
        self.until(lambda: handled(seq, last, self.store.generation()))

    def replace_store_while_it_is_read(self):
        self.store.reset()
        self.posted = 0
        for chat_id in (ALLOWED, DENIED):
            self.allow(chat_id)
        with patch.object(self.feed, "wait_past", side_effect=OSError):
            self.feed.publish(self.feed.latest() + 1)
            self.until(lambda: "the adapter closed the stream" in self.gateway.log())

    def ask(self, text, stored):
        self.post(text=text, sender_key=SENDER)
        self.until(lambda: any(text in call.text for call in self.model.calls))
        call = next(call for call in self.model.calls if text in call.text)
        self.until(lambda: len(self.texts()) == stored)
        self.until(lambda: len(self.noted()) >= 1)
        return call.text

    def at(self, key):
        made = int(key.partition("-")[0])
        return time.strftime("%H:%M", time.localtime(made / 1000))

    def states(self):
        return [
            tuple(row)
            for row in self.store.db.execute(
                "SELECT state, reason FROM outbox ORDER BY id"
            )
        ]

    def obligations(self):
        with closing(sqlite3.connect(self.profile / "state.db")) as db:
            return [
                row[0] for row in db.execute("SELECT state FROM delivery_obligations")
            ]

    def test_model_reads_once_at_its_next_turn_where_a_reply_was_cut_off(self):
        self.assertNotIn("Your ", self.ask("first question", 3))
        [key] = self.noted()
        self.assertEqual(self.leave(Executed(), Failed("invented_reason")), ANSWER[:2])
        self.assertEqual(
            self.states()[1:],
            [("failed", "invented_reason"), ("failed", "predecessor_not_executed")],
        )
        asked = self.ask("second question", 6)
        notice = (
            f"Your {self.at(key)} reply was cut off after:"
            ' "first first first first first first end." (invented_reason).'
        )
        self.assertTrue(asked.endswith(f"second question\n\n{notice}"), asked)
        self.until(lambda: key not in self.noted())
        self.leave(Executed(), Executed(), Executed())
        self.assertNotIn("Your ", self.ask("third question", 9))
        self.until(lambda: len(self.noted()) == 1)

    def test_model_reads_that_a_reply_did_not_arrive_or_may_not_have(self):
        self.ask("first question", 3)
        [first] = self.noted()
        self.leave(Failed("invented_reason"))
        asked = self.ask("second question", 6)
        self.assertTrue(
            asked.endswith(
                f"\n\nYour {self.at(first)} reply did not arrive (invented_reason)."
            ),
            asked,
        )
        self.until(lambda: len(self.noted()) == 1)
        [second] = self.noted()
        self.leave(Executed(), Unknown())
        asked = self.ask("third question", 9)
        self.assertTrue(
            asked.endswith(
                f"\n\nYour {self.at(second)} reply may not have arrived in full."
                ' Last confirmed: "first first first first first first end."'
            ),
            asked,
        )

    def attach(self, **made):
        folder = self.home / "made"
        folder.mkdir(exist_ok=True)
        tags = []
        for stem, (extension, data) in made.items():
            path = folder / f"{stem}.{extension}"
            path.write_bytes(data)
            tags.append(f"MEDIA:{path}")
        return "\n".join(["Here you are.", *tags])

    def answer_first_and_then_plainly(self, answer):
        self.model.answer = lambda model, asked: (
            answer if "first question" in asked else "Plain answer."
        )

    def time_of(self, stem):
        folder = self.profile / "plugin-data" / PLATFORM / "replies"
        for key in self.noted():
            name = json.loads((folder / key).read_text()).get("name", "")
            if name.startswith(stem):
                return self.at(key)
        raise AssertionError(f"{stem} is not noted")

    def test_picture_and_document_of_an_answer_arrive_as_files(self):
        document = b"%PDF-1.7 invented"
        self.answer_first_and_then_plainly(
            self.attach(plot=("png", JPEG), report=("pdf", document))
        )
        self.ask("first question", 1)
        self.until(lambda: len(self.noted()) == 3)
        self.assertEqual(self.texts(), ["Here you are."])
        self.assertEqual(
            self.queued_files(),
            [(ALLOWED, "plot.png", JPEG), (ALLOWED, "report.pdf", document)],
        )
        self.leave(Executed())
        self.leave_files(Executed(), Executed())
        self.assertNotIn("The file ", self.ask("second question", 2))

    def test_model_reads_once_of_files_that_were_refused(self):
        self.answer_first_and_then_plainly(
            self.attach(plot=("png", bytes(2000)), report=("pdf", bytes(2000)))
        )
        self.ask("first question", 1)
        self.until(lambda: len(self.noted()) == 3)
        plot, report = self.time_of("plot"), self.time_of("report")
        self.leave(Executed())
        asked = self.ask("second question", 2)
        self.assertTrue(
            asked.endswith(
                "second question\n\n"
                f'The file "plot.png" of your {plot} reply did not arrive (too_large).\n'
                f'The file "report.pdf" of your {report} reply did not arrive'
                " (too_large)."
            ),
            asked,
        )
        self.assertNotIn("The file ", self.ask("third question", 3))
        self.assertEqual(self.texts(), ["Here you are.", *["Plain answer."] * 2])
        self.assertEqual(self.queued_files(), [])

    def test_model_reads_once_of_files_that_failed_later_or_are_not_known(self):
        self.answer_first_and_then_plainly(
            self.attach(plot=("png", JPEG), report=("pdf", JPEG))
        )
        self.ask("first question", 1)
        self.until(lambda: len(self.noted()) == 3)
        plot, report = self.time_of("plot"), self.time_of("report")
        self.leave(Executed())
        self.leave_files(Ends("screen_in_use"), Unknown())
        asked = self.ask("second question", 2)
        self.assertTrue(
            asked.endswith(
                "second question\n\n"
                f'The file "plot.png" of your {plot} reply did not arrive'
                " (screen_in_use).\n"
                f'The file "report.pdf" of your {report} reply may not have arrived.'
            ),
            asked,
        )
        self.assertNotIn("The file ", self.ask("third question", 3))
        self.assertEqual(self.texts(), ["Here you are.", *["Plain answer."] * 2])

    def test_time_of_a_notice_reads_like_the_time_of_a_message(self):
        self.gateway.kill()
        file = self.profile / "config.yaml"
        config = json.loads(file.read_text()) | {"timezone": "Pacific/Honolulu"}
        config["gateway"]["message_timestamps"] = {"enabled": True}
        file.write_text(json.dumps(config))
        self.gateway.start()
        self.ask("first question", 3)
        self.leave(Failed("invented_reason"))
        asked = self.ask("second question", 6)
        stamp = r"(\w{3} [\d-]{10} [\d:]{8}) HST"
        found = re.search(rf"^\[{stamp}\] second question\s+Your {stamp} reply", asked)
        assert found is not None, asked
        question, reply = (
            datetime.strptime(one, "%a %Y-%m-%d %H:%M:%S") for one in found.groups()
        )
        self.assertTrue(timedelta() <= question - reply < timedelta(seconds=WAIT))

    def test_nothing_is_told_while_pieces_wait_and_the_failure_is_told_later(self):
        self.ask("first question", 3)
        [key] = self.noted()
        self.leave(Executed())
        self.assertNotIn("Your ", self.ask("second question", 6))
        self.assertIn(key, self.noted())
        self.leave(Executed(), Failed("invented_reason"))
        asked = self.ask("third question", 9)
        self.assertEqual(asked.count("Your "), 1)
        self.assertIn(
            f"Your {self.at(key)} reply was cut off after:"
            ' "second second second second second end." (invented_reason).',
            asked,
        )

    def test_group_turn_after_an_answered_one_is_not_told_again(self):
        release = {"second": threading.Event(), "third": threading.Event()}
        for one in release.values():
            self.addCleanup(one.set)

        def hold(model, asked):
            word = next(word for word in WORDS if f"{word} question" in asked)
            if word in release:
                release[word].wait(WAIT)
            return f"{word} answer"

        def ask(word, sender_key):
            text = f"{word} question"
            self.post(text=text, sender_key=sender_key, is_group=True)
            self.until(lambda: any(text in call.text for call in self.model.calls))
            return next(call.text for call in self.model.calls if text in call.text)

        self.model.answer = hold
        ask("first", SENDER)
        self.until(lambda: len(self.noted()) == 1)
        self.leave(Failed("invented_reason"))
        self.assertIn("reply did not arrive (invented_reason).", ask("second", SENDER))
        self.assertIn("reply did not arrive (invented_reason).", ask("third", OTHER))
        release["second"].set()
        self.until(lambda: self.texts() == ["first answer", "second answer"])
        self.assertNotIn("Your ", ask("fourth", SENDER))
        release["third"].set()
        self.until(lambda: len(self.texts()) == 4)
        self.assertNotIn("Your ", ask("fifth", OTHER))

    def test_turn_after_one_without_an_answer_is_told_again(self):
        self.ask("first question", 3)
        [key] = self.noted()
        self.leave(Failed("invented_reason"))
        said = iter(["", None])
        self.model.answer = lambda model, asked: next(said, "answer")
        self.post(text="second question", sender_key=SENDER)
        self.until(lambda: "HTTP 400" in " ".join(self.texts()))
        self.post(text="third question", sender_key=SENDER)
        self.until(lambda: "third question" in self.model.calls[-1].text)
        self.assertEqual(
            self.model.calls[-1].text,
            f"third question\n\nYour {self.at(key)} reply did not arrive"
            " (invented_reason).",
        )
        self.until(lambda: key not in self.noted())

    def test_failure_waits_for_a_turn_that_reaches_the_model(self):
        self.ask("first question", 3)
        [key] = self.noted()
        self.leave(Executed(), Failed("invented_reason"))
        self.post(text="question of a stranger", sender_key=STRANGER)
        self.read()
        self.gateway.kill()
        self.gateway.start()
        asked = self.ask("question after the restart", 6)
        self.assertIn(f"Your {self.at(key)} reply was cut off after:", asked)
        self.assertNotIn("stranger", " ".join(call.text for call in self.model.calls))

    def name(self, *aliases):
        for chat_id in (ALLOWED, DENIED):
            self.record(chat_id, sender_key=None, sender="me")
        for chat_id, alias in aliases:
            self.assertTrue(self.store.set_alias(chat_id, alias))

    def chats(self):
        with closing(sqlite3.connect(self.profile / "state.db")) as db:
            return {row[0] for row in db.execute("SELECT chat_id FROM sessions")}

    def test_room_that_gets_the_alias_of_another_waits_for_no_answer_of_it(self):
        self.name((ALLOWED, "front"))
        first, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def hold(model, asked):
            if "first room" in asked:
                first.set()
                release.wait(WAIT)
                return "late answer"
            return "answer"

        self.model.answer = hold
        self.post(text="question in the first room", sender_key=SENDER)
        self.assertTrue(first.wait(WAIT))
        self.name((ALLOWED, None), (DENIED, "front"))
        self.post(DENIED, text="question in the second room", sender_key=SENDER)
        self.until(self.outbox)
        self.assertEqual(self.outbox(), [(DENIED, "answer")])
        release.set()
        self.until(lambda: len(self.outbox()) == 2)
        self.assertEqual(self.outbox()[-1], (ALLOWED, "late answer"))
        self.assertEqual(self.chats(), {"front", DENIED})

    def held(self, answers):
        asked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def hold(model, text):
            question = next(one for one in answers if one in text)
            if question == next(iter(answers)):
                asked.set()
                release.wait(WAIT)
            return answers[question]

        self.model.answer = hold
        return asked, release

    def test_answer_does_not_reach_a_store_that_replaced_the_one_of_its_question(self):
        asked, release = self.held(
            {
                "old question": "late ![invented](https://example.com/a.png) answer",
                "new question": "new answer",
            }
        )
        self.post(text="old question", sender_key=SENDER)
        self.assertTrue(asked.wait(WAIT))
        self.replace_store_while_it_is_read()
        self.post(DENIED, text="new question", sender_key=SENDER)
        self.until(self.outbox)
        release.set()
        self.until(lambda: "store_replaced" in self.gateway.log())
        self.until(lambda: "failed" in self.obligations())
        self.assertEqual(self.outbox(), [(DENIED, "new answer")])

    def test_upgrade_keeps_the_session_of_an_alias_with_its_chat(self):
        self.name((ALLOWED, "front"))
        self.ask("question", 3)
        self.gateway.kill()
        (self.profile / "plugin-data" / PLATFORM / "names").unlink()
        self.posted -= 1
        self.post(DENIED, text="question with an equal message id", sender_key=SENDER)
        self.gateway.start()
        self.ask("question after the upgrade", 9)
        self.assertEqual(
            sorted(self.outbox()[3:]),
            sorted((chat, text) for chat in (ALLOWED, DENIED) for text in ANSWER),
        )
        self.assertEqual(self.chats(), {"front", DENIED})

    @contextlib.contextmanager
    def stopped_before_the_answer(self):
        announce = Api.announce
        stored, stopped = threading.Event(), threading.Event()

        def hold(api, item):
            stored.set()
            stopped.wait(WAIT)
            announce(api, item)

        with patch.object(Api, "announce", hold):
            yield
            self.assertTrue(stored.wait(WAIT))
            self.gateway.kill()
            stopped.set()

    def test_gateway_that_stops_before_it_has_the_answer_sends_the_reply_again(self):
        with self.stopped_before_the_answer():
            self.post(text="question", sender_key=SENDER)
        self.assertEqual(self.texts(), ANSWER)
        self.assertEqual(self.noted(), [])
        self.gateway.start()
        self.until(lambda: len(self.texts()) == 7)
        marker, *again = self.texts()[3:]
        self.assertIn("may be a duplicate", marker)
        self.assertEqual(again, ANSWER)
        self.leave(*[Executed()] * 7)
        self.assertNotIn("Your ", self.ask("next question", 10))

    def test_reply_that_hermes_knows_as_delivered_is_not_sent_again(self):
        self.ask("question", 3)
        self.until(lambda: self.obligations() == ["delivered"])
        self.gateway.kill()
        self.gateway.start()
        self.ask("question after the restart", 6)
        self.until(lambda: self.obligations() == ["delivered"] * 2)
        self.assertEqual(self.texts(), ANSWER * 2)


class TwoProfiles(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.model = StubModel()
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        self.profiles = {}
        default = self.home / ".hermes"
        for name, chat_id, where in (
            ("default", ALLOWED, default),
            ("other", DENIED, default / "profiles" / "other"),
        ):
            served = Served()
            (self.home / name).mkdir()
            served.serve(self.home / name, self.addCleanup)
            served.allow(chat_id)
            served.record(chat_id, sender_key=None, sender="me")
            served.store.set_alias(chat_id, "front")
            platform = {
                "enabled": True,
                "url": served.url,
                "max_message_length": 100,
                "allow_admin_from": ["nobody"],
                "unauthorized_dm_behavior": "ignore",
            }
            profile(
                where,
                settings(self.model, f"model-of-{name}")
                | {
                    "gateway": {
                        "multiplex_profiles": name == "default",
                        "platforms": {PLATFORM: platform},
                    },
                    "display": {"busy_input_mode": "queue"},
                },
                {
                    "PUPPETROID_INVENTED_TOKEN": TOKEN,
                    "PUPPETROID_INVENTED_ALLOWED_USERS": SENDER,
                },
            )
            self.profiles[name] = served, chat_id, where / "plugin-data" / PLATFORM
        self.gateway = Gateway(self.home, default)
        self.addCleanup(self.gateway.kill)

    until = Delivery.until

    def outbox(self):
        return [served.outbox() for served, _, _ in self.profiles.values()]

    def post(self, name, text, sender_key=SENDER):
        served, chat_id, data = self.profiles[name]
        seq = served.post(chat_id, text=text, sender_key=sender_key)
        generation = served.store.generation()
        self.until(lambda: handled(data / "seq", seq, generation))

    def read(self, question):
        self.until(lambda: any(question in call.text for call in self.model.calls))
        return next(call.text for call in self.model.calls if question in call.text)

    def test_model_of_a_profile_reads_nothing_of_a_chat_of_another_profile(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def answer(model, asked):
            if "long question" in asked:
                release.wait(WAIT)
            return f"{FIRST} {model}.\n\n{SECOND}"

        self.model.answer = answer
        self.gateway.start()
        other, _, data = self.profiles["other"]
        self.post("other", "question to the other")
        self.until(lambda: len(list((data / "replies").glob("*[0-9a-f]"))) == 1)
        other.leave(Executed(), Failed("invented_reason"))
        self.post("default", "long question")
        self.read("long question")
        self.post("default", "queued question")
        self.post("other", "question of a stranger", STRANGER)
        release.set()
        self.assertNotIn("Your ", self.read("queued question"))
        self.post("other", "next question")
        self.assertIn(
            'first first end. model-of-other." (invented_reason).',
            self.read("next question"),
        )
