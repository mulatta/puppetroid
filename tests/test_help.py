import argparse
import json
import re
import stat
import unittest
from pathlib import Path

from test_hosts import Forwarded

from puppetroid import cli

SHOWN = (
    "observe",
    "plan",
    "apply",
    "access",
    "serve",
    "gateway",
    "shell",
    "run",
    "audit",
)


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction:
    [commands] = [
        a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
    ]
    return commands


def _options(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    found: list[argparse.Action] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                found += _options(sub)
        elif not isinstance(action, argparse._HelpAction):
            found.append(action)
    return found


class Help(Forwarded):
    def test_help_works_with_a_hosts_file_that_does_not_parse(self):
        self.hosts("{")
        for argv in (["--help"], ["shell", "--help"], ["--host", "x", "plan", "-h"]):
            with self.subTest(argv=argv):
                ran = self.run_cli(*argv)
                self.assertEqual(ran.returncode, 0, ran.stderr)
                self.assertTrue(
                    ran.stdout.startswith("usage: puppetroid-owner"), ran.stdout
                )
        self.assertEqual(self.ssh(), [])

    def test_help_says_what_the_cli_is_for_and_lists_each_command(self):
        ran = self.run_cli("--help")
        self.assertIn("audit", ran.stdout.split("\n\n")[1])
        for name in SHOWN:
            with self.subTest(name=name):
                self.assertRegex(ran.stdout, rf"\n {{2,}}{name} {{2,}}\S")
        self.assertNotIn("adapter-cli", ran.stdout)

    def test_help_lists_the_adapter_wrappers_on_path(self):
        bin_dir = self.root / "bin"
        idle = bin_dir / "puppetroid-idle"
        idle.write_text("")
        idle.chmod(stat.S_IRUSR)
        ran = self.run_cli("--help")
        self.assertRegex(ran.stdout, r"\n {2,}example\n")
        self.assertNotIn("idle", ran.stdout)
        self.assertNotRegex(ran.stdout, r"\n {2,}owner\n")

    def test_shell_usage_shows_argv_script_and_both(self):
        usage = self.run_cli("shell", "--help").stdout.split("\n\n")[0]
        self.assertRegex(usage, r"-- argv \.\.\.\n")
        self.assertRegex(usage, r"< script\n")
        self.assertRegex(usage, r"-i -- argv \.\.\. < input")

    def test_run_usage_shows_one_line_a_file_and_a_script(self):
        ran = self.run_cli("run", "--help")
        usage = ran.stdout.split("\n\n")[0]
        self.assertRegex(usage, r"-c CODE\n")
        self.assertRegex(usage, r"-f FILE\n")
        self.assertRegex(usage, r"< script")
        for function in ("d.app_start", "d.press", "d.nodes", ".click()", ".wait("):
            with self.subTest(function=function):
                self.assertIn(function, ran.stdout)

    def test_a_name_that_is_no_command_lists_the_commands(self):
        ran = self.run_cli("missing")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn(", ".join(SHOWN), ran.stderr)


class Options(unittest.TestCase):
    def test_every_command_and_option_has_a_line_of_help(self):
        parser, _, _ = cli._parser()
        for name, sub in _subparsers(parser).choices.items():
            if name == "adapter-cli":
                continue
            for action in _options(sub):
                with self.subTest(command=name, option=action.dest):
                    self.assertTrue(action.help, action)
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                self.assertTrue(action.help, action)

    def test_the_modules_list_of_commands_is_the_parsers(self):
        listed = Path(__file__).parents[1] / "nix" / "modules" / "commands.json"
        _, builtins, _ = cli._parser()
        self.assertEqual(sorted(builtins), json.loads(listed.read_text()))

    def test_direct_says_it_bypasses_the_audit_and_needs_the_owner_stopped(self):
        parser, _, _ = cli._parser()
        for name in ("observe", "plan", "apply"):
            [direct] = [
                a
                for a in _options(_subparsers(parser).choices[name])
                if a.dest == "direct"
            ]
            self.assertRegex(direct.help or "", r"audit.*stopped")

    def test_the_device_argument_says_when_it_may_be_left_out(self):
        parser, _, _ = cli._parser()
        for name in ("observe", "plan", "apply", "shell", "run"):
            [device] = [
                a
                for a in _options(_subparsers(parser).choices[name])
                if a.dest == "device"
            ]
            self.assertTrue(
                re.search(r"left out when only one is declared", device.help or "")
            )


if __name__ == "__main__":
    unittest.main()
