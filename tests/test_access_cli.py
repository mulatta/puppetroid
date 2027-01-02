import asyncio
import contextlib
import io
import json
from typing import Any, ClassVar
from unittest import mock

from isolation import isolate_user_config
from test_hosts import DEST, Forwarded
from test_maintenance import CONFIG, Operated

from puppetroid import cli
from puppetroid import socket as socket_module
from puppetroid.config import access_json

APP = "com.example.messenger"
RIGHTS: dict[str, Any] = CONFIG | {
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


def setUpModule() -> None:
    isolate_user_config()


class Running(Operated):
    config: ClassVar[dict[str, Any]] = RIGHTS

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids |= {
            name: self.users.stranger + n
            for n, name in enumerate(("agent", "messenger", "plain", "shopper"), 1)
        }
        self.assertTrue(self.owner.load(), self.owner.config_error)

    async def printed(self) -> str:
        self.users.connect_as("alice")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = await asyncio.to_thread(
                cli.main, ["access", "--socket", str(self.socket)]
            )
        self.assertEqual(status, cli.NO_DIFF)
        return out.getvalue()

    async def test_it_prints_each_right_of_each_adapter_and_client(self):
        self.assertEqual(await self.printed(), PRINTED)

    async def test_it_prints_what_the_owner_runs_with_and_not_what_its_file_says(self):
        self.owner.config.write_text("{}")
        self.assertFalse(self.owner.load())
        self.assertEqual(await self.printed(), PRINTED)

    async def test_an_owner_from_before_the_clients_has_none(self):
        before = access_json(self.owner.adapters, {})
        del before["clients"]
        with mock.patch.object(socket_module, "access_json", return_value=before):
            printed = await self.printed()
        self.assertEqual(printed, PRINTED[: PRINTED.index("client ")])

    async def test_an_adapter_does_not_see_the_rights_of_others(self):
        texts = await self.peer("texts", "texts")
        response = await texts.request("access.list")
        self.assertEqual(response["error"], "access.list is for the CLI only")


class Given(Forwarded):
    def config(self, value: object) -> str:
        path = self.root / "new.json"
        path.write_text(json.dumps(value))
        return str(path)

    def test_a_config_that_is_not_deployed_prints_the_same_lines(self):
        elsewhere = {"apps": {APP: {"state": "installed", "apk": "/missing.apk"}}}
        declared = json.loads(json.dumps(RIGHTS))
        declared["companion"] = "/missing/companion.apk"
        declared["devices"]["phone"] = elsewhere
        declared["adapters"]["messenger"]["requires"] |= elsewhere
        ran = self.run_cli("access", "--config", self.config(declared))
        self.assertEqual((ran.returncode, ran.stderr), (0, ""))
        self.assertEqual(ran.stdout, PRINTED)

    def test_a_config_of_this_machine_is_read_here(self):
        self.hosts({"default": "phone-host", "hosts": {"phone-host": {"ssh": DEST}}})
        ran = self.run_cli("access", "--config", self.config(RIGHTS))
        self.assertEqual(ran.stdout, PRINTED)
        self.assertEqual(self.ssh(), [])
        ran = self.run_cli(
            "--host", "phone-host", "access", "--config", self.config(RIGHTS)
        )
        self.assertNotEqual(ran.returncode, 0)
        self.assertIn("--config", ran.stderr)
        self.assertEqual(self.ssh(), [])

    def test_without_a_config_it_asks_the_owner_of_the_host(self):
        self.hosts({"default": "phone-host", "hosts": {"phone-host": {"ssh": DEST}}})
        self.run_cli("access")
        self.assertEqual([r["argv"] for r in self.remote()], [["--local", "access"]])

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
                ran = self.run_cli("access", "--config", self.config(config))
                self.assertEqual((ran.returncode, ran.stdout), (cli.ERROR, ""))
                self.assertIn(said, ran.stderr)
