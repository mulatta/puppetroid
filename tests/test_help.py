import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path

from puppetroid import cli

SHOWN = ("observe", "plan", "apply", "access", "serve", "gateway")


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction:
    [commands] = [
        a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
    ]
    return commands


def _options(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [a for a in parser._actions if not isinstance(a, argparse._HelpAction)]


class Help(unittest.TestCase):
    def test_help_lists_each_command_and_names_the_client(self):
        shown = cli._parser().format_help()
        self.assertIn("with a token", shown)
        for name in SHOWN:
            with self.subTest(name=name):
                self.assertRegex(shown, rf"\n {{2,}}{name} {{2,}}\S")
        self.assertNotIn("adapter-cli", shown)

    def test_the_commands_of_a_client_are_gone(self):
        for argv in (
            ["shell", "--", "true"],
            ["run", "-c", "d.press('home')"],
            ["audit", "verify"],
            ["--host", "phone-host", "plan"],
            ["--local", "plan"],
            ["adapter-cli", "call", "cli.sock", "--", "chats"],
            ["sms", "chats"],
        ):
            with (
                self.subTest(argv=argv),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as stopped,
            ):
                cli.main(argv)
            self.assertEqual(stopped.exception.code, 2)


class Options(unittest.TestCase):
    def test_every_command_and_option_has_a_line_of_help(self):
        for name, sub in _subparsers(cli._parser()).choices.items():
            if name == "adapter-cli":
                continue
            for action in _options(sub):
                with self.subTest(command=name, option=action.dest):
                    self.assertTrue(action.help, action)

    def test_the_modules_list_of_commands_is_the_parsers(self):
        listed = Path(__file__).parents[1] / "nix" / "modules" / "commands.json"
        commands = _subparsers(cli._parser()).choices
        self.assertEqual(sorted(commands), json.loads(listed.read_text()))

    def test_direct_says_it_bypasses_the_audit_and_needs_the_owner_stopped(self):
        commands = _subparsers(cli._parser()).choices
        for name in ("observe", "plan", "apply"):
            [direct] = [a for a in _options(commands[name]) if a.dest == "direct"]
            self.assertRegex(direct.help or "", r"audit.*root.*stopped")


if __name__ == "__main__":
    unittest.main()
