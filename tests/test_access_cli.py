import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from puppetroid import cli

APP = "com.example.messenger"
RIGHTS: dict[str, Any] = {
    "version": 1,
    "devices": {"phone": {}, "tablet": {}},
    "adapters": {
        "texts": {
            "device": "tablet",
            "user": "texts",
            "requires": {"sms": True, "calls": True},
            "claims": ["sms"],
        },
        "agent": {
            "device": "phone",
            "user": "agent",
            "requires": {"screen": True},
            "capture": "all",
        },
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [APP, "com.example.other"]},
            "claims": [f"notifications/{APP}"],
            "grants": {
                "send": {"app": APP, "tap": ["submit", "open"], "text": ["message"]},
                "fetch": {"app": APP},
            },
        },
        "plain": {"device": "phone", "user": "plain"},
        "shopper": {
            "device": "phone",
            "user": "shopper",
            "apps": [APP, "com.example.cafe"],
            "capture": ["com.example.cafe"],
        },
    },
    "clients": {
        "alice": {
            "tokenHash": "sha256:" + "0" * 64,
            "device": "phone",
            "apps": "all",
            "capture": "all",
            "audit": True,
            "shell": True,
        },
        "agent": {
            "tokenHash": "sha256:" + "1" * 64,
            "device": "tablet",
            "apps": [APP],
            "readOnly": True,
        },
        "idler": {"tokenHash": "sha256:" + "2" * 64, "device": "phone", "apps": []},
    },
}
PRINTED = """\
agent on phone: the whole screen
agent on phone: pictures of every app
messenger on phone: reads notifications/com.example.messenger
messenger on phone: reads notifications/com.example.other
messenger on phone: acts on notifications/com.example.messenger
messenger on phone: macro fetch works in com.example.messenger
messenger on phone: macro send works in com.example.messenger
messenger on phone: macro send taps open
messenger on phone: macro send taps submit
messenger on phone: macro send fills message
plain on phone: no rights
shopper on phone: the screen of com.example.cafe
shopper on phone: the screen of com.example.messenger
shopper on phone: pictures of com.example.cafe
texts on tablet: reads calls
texts on tablet: reads sms
texts on tablet: acts on sms
client agent on tablet: the screen of com.example.messenger
client agent on tablet: touches nothing
client alice on phone: the whole screen
client alice on phone: pictures of every app
client alice on phone: audit
client alice on phone: shell
client idler on phone: no rights
"""


class Given(unittest.TestCase):
    def access(self, value: object) -> tuple[int, str, str]:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new.json"
        path.write_text(json.dumps(value))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["access", "--config", str(path)])
        return status, out.getvalue(), err.getvalue()

    def test_a_config_that_is_not_deployed_prints_the_same_lines(self):
        elsewhere = {"apps": {APP: {"state": "installed", "apk": "/missing.apk"}}}
        declared = json.loads(json.dumps(RIGHTS))
        declared["companion"] = "/missing/companion.apk"
        declared["devices"]["phone"] = elsewhere
        declared["adapters"]["messenger"]["requires"] |= elsewhere
        self.assertEqual(self.access(declared), (0, PRINTED, ""))

    def test_rights_that_the_owner_would_refuse_are_an_error(self):
        for adapter, said in (
            ({"claims": ["sms"]}, "adapters.plain.claims"),
            ({"grants": {"send": {}}}, "adapters.plain.grants.send.app"),
            ({"apps": []}, "adapters.plain.apps"),
            ({"device": "gone"}, "adapters.plain.device"),
        ):
            with self.subTest(adapter=adapter):
                config = json.loads(json.dumps(RIGHTS))
                config["adapters"]["plain"] |= adapter
                status, out, err = self.access(config)
                self.assertEqual((status, out), (cli.ERROR, ""))
                self.assertIn(said, err)
