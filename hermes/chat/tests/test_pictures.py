import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path

from hermeshome import profile, run_gateway, settings
from stubmodel import StubModel
from support import ALLOWED, JPEG, TOKEN, WEBP, ListingApi, message_event

from puppetroid.adapter.chat.outbox import clock_ms

if importlib.util.find_spec("hermes_cli") is None:
    raise unittest.SkipTest("Hermes is not installed")

SENDER = "invented-sender"


class TwoPictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        pictures = [("image/jpeg", JPEG), ("image/webp", WEBP)]
        files = [
            {"state": "ready", "id": number, "name": None, "mime": mime, "size": len(b)}
            for number, (mime, b) in enumerate(pictures, 41)
        ]
        missing = {
            "state": "failed",
            "id": 43,
            "name": "invented.pdf",
            "mime": None,
            "size": None,
            "reason": "not_carried",
        }
        message = message_event(
            1,
            sender_key=SENDER,
            text="invented caption",
            time_ms=clock_ms(),
            files=[*files, missing],
        )
        api = ListingApi([message], {"41": JPEG, "42": WEBP})
        api.serve(cls.addClassCleanup)
        model = StubModel()
        cls.addClassCleanup(model.server_close)
        cls.addClassCleanup(model.shutdown)
        config = settings(model, "invented-model")
        config["model"]["supports_vision"] = True
        platform = {"enabled": True, "url": api.url, "allow_admin_from": ["nobody"]}
        config["gateway"] = {"platforms": {"puppetroid-invented": platform}}
        env = {
            "PUPPETROID_INVENTED_TOKEN": TOKEN,
            "PUPPETROID_INVENTED_ALLOWED_USERS": SENDER,
        }
        default = home / ".hermes"
        profile(default, config, env)
        run_gateway(home, default, lambda: api.outbox, cls.addClassCleanup)
        cls.outbox = api.outbox
        cls.asked = [call.text for call in model.calls if "caption" in call.text]

    def test_model_gets_both_pictures_in_their_order(self):
        jpeg, webp = (base64.b64encode(data).decode() for data in (JPEG, WEBP))
        self.assertTrue(self.asked)
        self.assertRegex(
            self.asked[0],
            rf"data:image/jpeg;base64,{jpeg}.+data:image/webp;base64,{webp}",
        )

    def test_model_reads_the_caption_and_the_line_of_the_missing_file(self):
        self.assertIn("invented caption", self.asked[0])
        self.assertIn('[File 3 of 3 "invented.pdf" did not arrive:', self.asked[0])

    def test_message_is_answered(self):
        self.assertEqual(self.outbox, [(ALLOWED, "answer by invented-model")])
