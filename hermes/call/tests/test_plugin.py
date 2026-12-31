import ast
import copy
import sys
import unittest
from pathlib import Path

import yaml
from call import register
from fakehermes import Context
from support import NUMBER, PURPOSE, SETTINGS

CODE = Path(__file__).resolve().parent.parent
MANIFEST = yaml.safe_load((CODE.parent / "puppetroid-call/plugin.yaml").read_text())
HERMES = {
    "agent.secret_scope": {"get_secret"},
    "gateway.session_context": {"get_session_env"},
    "hermes_cli.chat_launch": {"hermes_command"},
    "hermes_constants": {"get_hermes_home"},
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
        args = {"number": NUMBER, "purpose": PURPOSE}
        first, second = (confirm(tool_name="call_place", args=args) for _ in range(2))
        self.assertEqual(first["action"], "approve")
        self.assertEqual(first["message"], f"Dial {NUMBER} for {PURPOSE}?")
        self.assertNotEqual(first["rule_key"], second["rule_key"])
        self.assertIsNone(confirm(tool_name="call_end", args={}))

    async def test_a_setting_that_is_missing_or_wrong_is_named(self):
        settings = copy.deepcopy(SETTINGS)
        del settings["texts"]["goodbye"]
        settings["texts"]["heard"] = "{herd}"
        with self.assertLogs("call", "ERROR") as logs:
            chat = self.registered(settings)
        self.assertEqual(chat.tools, {})
        [line] = logs.output
        self.assertTrue(line.endswith(": texts.heard, texts.goodbye"), line)

    async def test_the_example_of_the_readme_is_complete(self):
        readme = (CODE / "README.md").read_text()
        example = yaml.safe_load(readme.split("```yaml\n")[1].split("```")[0])
        entry = example["plugins"]["entries"][MANIFEST["name"]]
        self.assertTrue(entry["allow_gateway_injection"])
        chat = self.registered(entry["settings"])
        self.assertEqual(sorted(chat.tools), sorted(MANIFEST["provides_tools"]))
        self.assertEqual(list(chat.hooks), MANIFEST["provides_hooks"])

    def test_it_imports_only_public_names_of_hermes(self):
        found = {}
        for module, name in imports():
            if module.partition(".")[0] not in sys.stdlib_module_names | {"aiohttp"}:
                found.setdefault(module, set()).add(name)
        self.assertEqual(found, HERMES)


if __name__ == "__main__":
    unittest.main()
