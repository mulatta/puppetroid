import ast
import sys
import unittest
from pathlib import Path

import yaml
from call import register
from call.settings import Unset, read
from fakehermes import Context
from support import FIRST, INCOMING, NUMBER, PURPOSE, SETTINGS

CODE = Path(__file__).resolve().parent.parent
MANIFEST = yaml.safe_load((CODE.parent / "puppetroid-call/plugin.yaml").read_text())
HERMES = {
    "agent.context_references": {"inert_references"},
    "gateway.config": {"Platform", "PlatformConfig", "load_gateway_config"},
    "gateway.platform_registry": {"PlatformEntry", "platform_registry"},
    "gateway.platforms._shared": {"get_scoped_secret"},
    "gateway.platforms.base": {"BasePlatformAdapter", "SendResult"},
    "gateway.session_context": {"get_session_env"},
    "hermes_cli.chat_launch": {"hermes_command"},
    "hermes_cli.profiles": {"get_profile_dir"},
    "hermes_constants": {"get_hermes_home"},
    "hermes_time": {"get_timezone"},
}


def imports():
    for path in CODE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                yield from ((alias.name, None) for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                yield from ((node.module, alias.name) for alias in node.names)


class Plugin(unittest.IsolatedAsyncioTestCase):
    def registered(self, settings):
        chat = Context(settings)
        register(chat)
        return chat

    async def test_each_dial_asks_the_chat(self):
        chat = self.registered(SETTINGS)
        confirm = chat.hooks["pre_tool_call"]
        args = {"number": NUMBER, "purpose": PURPOSE, "first": FIRST}
        first, second = (confirm(tool_name="call_place", args=args) for _ in range(2))
        self.assertEqual(first["action"], "approve")
        self.assertEqual(first["message"], f"Dial +1555 0100 for {PURPOSE}? {FIRST}")
        self.assertNotEqual(first["rule_key"], second["rule_key"])
        self.assertIsNone(confirm(tool_name="call_end", args={}))

    async def test_the_number_is_shown_in_groups_and_any_other_text_as_it_is(self):
        confirm = self.registered(SETTINGS).hooks["pre_tool_call"]
        for number, shown in (
            ("+821000000001", "+8210 0000 0001"),
            ("+82 10-0000-0001", "+8210 0000 0001"),
            ("010.0000.0001", "010 0000 0001"),
            ("112", "112"),
            ("the shop", "the shop"),
        ):
            args = {"number": number, "purpose": PURPOSE, "first": FIRST}
            asked = confirm(tool_name="call_place", args=args)["message"]
            self.assertEqual(asked, f"Dial {shown} for {PURPOSE}? {FIRST}")

    async def test_a_setting_that_is_missing_or_wrong_is_named(self):
        texts = {"heard": "{herd}", "herd": "Heard."}
        settings = SETTINGS | {"goodbye": " ", "profile": 1, "texts": texts}
        del settings["confirm"]
        with self.assertLogs("call", "ERROR") as logs:
            chat = self.registered(settings)
        self.assertEqual(chat.tools, {})
        [line] = logs.output
        self.assertTrue(
            line.endswith(": confirm, goodbye, profile, texts.heard, texts.herd"), line
        )

    async def test_what_is_wrong_with_incoming_is_named(self):
        chat = INCOMING["chat"]
        for wrong, named in (
            ("yes", "incoming"),
            ({}, "incoming.first, incoming.purpose, incoming.chat"),
            (INCOMING | {"first": " "}, "incoming.first"),
            (INCOMING | {"goodbye": ""}, "incoming.goodbye"),
            (INCOMING | {"toolsets": ["web"]}, "incoming.toolsets"),
            (INCOMING | {"chat": "me"}, "incoming.chat"),
            (INCOMING | {"chat": {"chat_id": 1}}, "incoming.chat.chat_id, .*platform"),
            (INCOMING | {"chat": chat | {"thread": "1"}}, "incoming.chat.thread"),
        ):
            settings = SETTINGS | {"profile": "phone", "incoming": wrong}
            with (
                self.subTest(named=named, wrong=wrong),
                self.assertRaisesRegex(Unset, f"^{named}$"),
            ):
                read(settings.get)

    async def test_answering_needs_a_profile_named(self):
        with self.assertLogs("call", "ERROR") as logs:
            chat = self.registered(SETTINGS | {"incoming": INCOMING, "profile": None})
        self.assertTrue(logs.output[0].endswith(": profile"), logs.output[0])
        self.assertEqual((chat.tools, chat.platforms), ({}, {}))

    async def test_the_profile_that_answers_may_be_the_one_of_the_chat(self):
        settings = {"incoming": INCOMING, "profile": Context.profile_name}
        chat = self.registered(SETTINGS | settings)
        self.assertEqual(list(chat.platforms), ["puppetroid-call"])

    async def test_without_incoming_nothing_starts_with_the_gateway(self):
        self.assertEqual(self.registered(SETTINGS).platforms, {})

    async def test_incoming_has_a_goodbye_of_its_own_or_the_common_one(self):
        for more, goodbye in (
            ({}, SETTINGS["goodbye"]),
            ({"goodbye": "Until later."}, "Until later."),
        ):
            settings = SETTINGS | {"profile": "phone", "incoming": INCOMING | more}
            self.assertEqual(read(settings.get).incoming.goodbye, goodbye)

    async def test_a_text_of_the_settings_replaces_the_one_of_the_plugin(self):
        chat = self.registered(SETTINGS)
        other = self.registered(SETTINGS | {"texts": {"call_end": "Hangs up."}})
        self.assertEqual(other.schemas["call_end"]["description"], "Hangs up.")
        self.assertEqual(other.schemas["call_place"], chat.schemas["call_place"])
        self.assertNotEqual(other.schemas["call_end"], chat.schemas["call_end"])

    async def test_the_wait_for_a_greeting_is_a_number_with_its_unit(self):
        for after, first_ms in (("800ms", 800), ("1.5s", 1500), ("0s", 0)):
            with self.subTest(after=after):
                settings = read((SETTINGS | {"opening": {"after": after}}).get)
                patience = settings.brief(FIRST)["patience"]
                self.assertEqual(patience["first_ms"], first_ms)
        for after in ("1", "1 minute", "-1s", "s", 1):
            with (
                self.subTest(after=after),
                self.assertRaisesRegex(Unset, r"^opening\.after$"),
            ):
                read((SETTINGS | {"opening": {"after": after}}).get)

    async def test_the_examples_of_the_readme_are_complete(self):
        readme = (CODE / "README.md").read_text()
        placing, answering, phone = (
            yaml.safe_load(one.split("```")[0])["plugins"]["entries"][MANIFEST["name"]]
            for one in readme.split("```yaml\n")[1:]
        )
        for entry, platforms in (
            (placing, []),
            (answering, [MANIFEST["name"]]),
            (phone, []),
        ):
            chat = self.registered(entry["settings"])
            self.assertLessEqual(chat.tools.keys(), set(MANIFEST["provides_tools"]))
            self.assertEqual("call_list" in chat.tools, platforms != [])
            self.assertEqual(list(chat.hooks), MANIFEST["provides_hooks"])
            self.assertEqual(list(chat.platforms), platforms)
        self.assertTrue(placing["allow_gateway_injection"])
        self.assertTrue(answering["allow_gateway_injection"])

    def test_it_imports_only_public_names_of_hermes(self):
        found = {}
        for module, name in imports():
            if module.partition(".")[0] not in sys.stdlib_module_names | {"aiohttp"}:
                found.setdefault(module, set()).add(name)
        self.assertEqual(found, HERMES)


if __name__ == "__main__":
    unittest.main()
