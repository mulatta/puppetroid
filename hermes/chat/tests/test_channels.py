import importlib.util
import tempfile
import unittest
from pathlib import Path

from hermeshome import handled, profile, run_gateway, settings
from stubmodel import StubModel
from support import ALLOWED, SMS, TOKEN, Served

if importlib.util.find_spec("hermes_cli") is None:
    raise unittest.SkipTest("Hermes is not installed")

NUMBER = "+821000000001"
SENDER = "invented-sender"
CHANNELS = ("puppetroid-invented", "puppetroid-sms")
NO_ADMIN = {"allow_admin_from": ["nobody"], "group_allow_admin_from": ["nobody"]}


class BothChannels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.invented, cls.sms = Served(), Served()
        cls.sms.app = SMS
        for served, where in (
            (cls.invented, home / "invented"),
            (cls.sms, home / "sms"),
        ):
            where.mkdir()
            served.serve(where, cls.addClassCleanup)
        cls.sms.allow(NUMBER)
        model = StubModel()
        cls.addClassCleanup(model.server_close)
        cls.addClassCleanup(model.shutdown)
        default = home / ".hermes"
        profile(
            default,
            settings(model, "invented-model", CHANNELS)
            | {
                "gateway": {
                    "platforms": {
                        "puppetroid-invented": {
                            "enabled": True,
                            "url": cls.invented.url,
                        }
                        | NO_ADMIN,
                        "puppetroid-sms": {"enabled": True, "url": cls.sms.url}
                        | NO_ADMIN,
                    }
                }
            },
            {
                "PUPPETROID_INVENTED_TOKEN": TOKEN,
                "PUPPETROID_INVENTED_ALLOWED_USERS": SENDER,
                "PUPPETROID_SMS_TOKEN": TOKEN,
                "PUPPETROID_SMS_ALLOWED_USERS": NUMBER,
            },
            CHANNELS,
        )
        asked = cls.invented.post(
            text="question by the invented channel", sender_key=SENDER
        )
        texted = cls.sms.post(
            NUMBER, text="question by sms", sender_key=NUMBER, sender=NUMBER
        )
        positions = [
            (default / "plugin-data" / channel / "seq", last, served.store.generation())
            for channel, last, served in (
                ("puppetroid-invented", asked, cls.invented),
                ("puppetroid-sms", texted, cls.sms),
            )
        ]
        cls.lost_at = cls.sms.lose(
            NUMBER, default / "plugin-data" / "puppetroid-sms" / "replies"
        )
        run_gateway(
            home,
            default,
            lambda: (
                all(handled(*position) for position in positions)
                and cls.invented.outbox()
                and cls.sms.outbox()
            ),
            cls.addClassCleanup,
        )
        cls.asked = [call.text for call in model.calls]

    def test_each_channel_answers_through_its_own_adapter(self):
        self.assertEqual(
            (self.invented.outbox(), self.sms.outbox()),
            (
                [(ALLOWED, "answer by invented-model")],
                [(NUMBER, "answer by invented-model")],
            ),
        )

    def test_model_reads_the_message_of_each_channel(self):
        asked = " ".join(self.asked)
        self.assertIn("question by the invented channel", asked)
        self.assertIn("question by sms", asked)

    def test_model_reads_what_became_of_an_earlier_reply_in_its_own_chat(self):
        notice = f"\n\nYour {self.lost_at} reply did not arrive (expired)."
        [told] = [text for text in self.asked if "Your " in text]
        self.assertTrue(told.endswith(f"question by sms{notice}"), told)
