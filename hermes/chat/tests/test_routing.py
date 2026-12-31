import importlib.util
import re
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from client import Client, Ended, Replies, SentFile
from hermeshome import handled, profile, run_gateway, sessions, settings
from stubmodel import Call, StubModel
from support import ALLOWED, TOKEN, Served

from puppetroid.adapter.chat.outbox import clock_ms

if importlib.util.find_spec("hermes_cli") is None:
    raise unittest.SkipTest("Hermes is not installed")

ROUTED, OTHER = ALLOWED, "2004"
ALIAS = "invented-alias"
SENDER, STRANGER = "invented-sender", "invented-stranger"
ASKED = "question in the routed chat @bot"
ASKED_ELSEWHERE = "question in another chat"
NOT_CALLED = "question without a call"
BY_A_STRANGER = "question of a stranger @bot"
ROUTE = {
    "name": "invented-route",
    "platform": "puppetroid-invented",
    "chat_id": ALIAS,
    "profile": "default",
    "bot_profile": "other",
}
FOOTER = {"runtime_footer": {"enabled": True, "fields": ["model"]}}


@dataclass(frozen=True, slots=True)
class Seen:
    answers: list[tuple[str, str]]
    calls: list[Call]
    sessions: dict[str, list[str]]


def setUpModule():
    Routed.seen = gateway_run()


def gateway_run():
    home = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory()))
    served = Served()
    served.serve(home, unittest.addModuleCleanup)
    served.allow(OTHER)
    model = StubModel()
    unittest.addModuleCleanup(model.server_close)
    unittest.addModuleCleanup(model.shutdown)
    default = home / ".hermes"
    other = default / "profiles" / "other"
    platform = {
        "enabled": True,
        "url": served.url,
        "require_mention": True,
        "mention_patterns": ["@bot"],
        "allow_admin_from": ["nobody"],
        "group_allow_admin_from": ["nobody"],
    }
    profile(
        default,
        settings(model, "model-of-default")
        | {
            "gateway": {
                "multiplex_profiles": True,
                "unauthorized_dm_behavior": "ignore",
                "profile_routes": [ROUTE],
            },
            "display": {"platforms": {"puppetroid-invented": FOOTER}},
        },
        {"PUPPETROID_INVENTED_ALLOWED_USERS": STRANGER},
    )
    profile(
        other,
        settings(model, "model-of-other")
        | {
            "gateway": {"platforms": {"puppetroid-invented": platform}},
            "platform_toolsets": {"puppetroid-invented": []},
        },
        {
            "PUPPETROID_INVENTED_TOKEN": TOKEN,
            "PUPPETROID_INVENTED_ALLOWED_USERS": SENDER,
        },
    )
    served.post(ROUTED, text=BY_A_STRANGER, is_group=True, sender_key=STRANGER)
    served.post(OTHER, text=BY_A_STRANGER, sender_key=STRANGER)
    served.post(ROUTED, text=NOT_CALLED, is_group=True)
    served.post(ROUTED, text=ASKED, is_group=True)
    last = served.post(OTHER, text=ASKED_ELSEWHERE)
    served.store.set_alias(ROUTED, ALIAS)
    generation = served.store.generation()
    data = other / "plugin-data" / "puppetroid-invented"
    Routed.lost_at = served.lose(ROUTED, data / "replies")
    unsent = SentFile(
        f"{clock_ms():013}-{1:032x}",
        ROUTED,
        generation,
        "plot.png",
        Ended("failed", "no_files"),
    )
    Replies(data / "replies", Client(served.url, TOKEN)).note(unsent)
    seq = data / "seq"
    run_gateway(
        home,
        default,
        lambda: len(served.outbox()) >= 2 and handled(seq, last, generation),
        unittest.addModuleCleanup,
    )
    return Seen(
        sorted(served.outbox()),
        list(model.calls),
        {"default": sessions(default), "other": sessions(other)},
    )


class Routed(unittest.TestCase):
    seen: Seen
    lost_at: str

    def answers(self, chat_id):
        return [text for chat, text in self.seen.answers if chat == chat_id]

    def asked(self, model):
        return {call.text for call in self.seen.calls if call.model == model}

    def test_routed_chat_is_answered_by_the_profile_of_its_route(self):
        (answer,) = self.answers(ROUTED)
        self.assertEqual(answer.splitlines()[0], "answer by model-of-default")
        self.assertIn(ASKED, " ".join(self.asked("model-of-default")))

    def test_another_chat_is_answered_by_the_profile_of_the_platform(self):
        self.assertEqual(self.answers(OTHER), ["answer by model-of-other"])
        self.assertIn(ASKED_ELSEWHERE, " ".join(self.asked("model-of-other")))

    def test_each_profile_keeps_its_own_sessions(self):
        self.assertEqual(
            self.seen.sessions,
            {"default": ["model-of-default"], "other": ["model-of-other"]},
        )

    def test_each_profile_gives_its_own_toolsets(self):
        tools = {call.model: call.tools for call in self.seen.calls if call.tools}
        self.assertEqual(list(tools), ["model-of-default"])

    def test_display_settings_of_the_route_s_profile_shape_its_answer(self):
        (routed,), (other,) = self.answers(ROUTED), self.answers(OTHER)
        self.assertEqual(routed.splitlines()[-1], "model-of-default")
        self.assertEqual(other.splitlines()[-1], "answer by model-of-other")

    def test_allowed_users_of_the_platform_s_profile_decide_in_a_routed_chat(self):
        self.assertEqual(len(self.seen.answers), 2)
        self.assertNotIn(BY_A_STRANGER, " ".join(self.asked("model-of-other")))
        room, called = " ".join(self.asked("model-of-default")).split("[New message]")
        self.assertRegex(room, rf"- \[unverified\] \[[^]]+\] {BY_A_STRANGER}")
        self.assertNotIn(BY_A_STRANGER, called)

    def test_mention_gate_of_the_platform_s_profile_holds_in_a_routed_chat(self):
        asked = " ".join(self.asked("model-of-default"))
        self.assertNotIn(NOT_CALLED, asked.partition("[New message]")[2])

    def test_model_of_the_route_reads_once_what_became_of_a_reply(self):
        notice = f"Your {self.lost_at} reply did not arrive (expired)."
        asked = " ".join(call.text for call in self.seen.calls)
        self.assertEqual(asked.count(notice), 1)
        self.assertIn(notice, " ".join(self.asked("model-of-default")))

    def test_model_of_the_route_reads_once_of_a_file_that_was_not_sent(self):
        asked = " ".join(call.text for call in self.seen.calls)
        notice = (
            r'The file "plot\.png" of your [0-9:]{5} reply did not arrive \(no_files\)'
        )
        self.assertEqual(len(re.findall(notice, asked)), 1)
        self.assertRegex(" ".join(self.asked("model-of-default")), notice)
