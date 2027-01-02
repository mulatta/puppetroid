import json
import os
import pty
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from puppetroid import cli
from puppetroid.socket import MAX_STDIN

DEST = "operator@phone-host.example"
ENTRIES = {"phone-host": {"ssh": DEST}}
HOSTS = {"default": "phone-host", "hosts": ENTRIES}

FAKE_SSH = """\
import json
import os
import subprocess
import sys
with open(os.environ["FAKE_SSH_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
destination, command = sys.argv[1:]
sys.exit(subprocess.run(["sh", "-c", command]).returncode)
"""

FAKE_REMOTE = """\
import json
import os
import sys
given = sys.stdin.buffer.read()
with open(os.environ["FAKE_REMOTE_LOG"], "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "stdin": given.decode()}) + "\\n")
sys.stdout.write("the phone's output\\n")
sys.stderr.write("the phone's warning\\n")
sys.exit(int(os.environ.get("FAKE_STATUS", "0")))
"""


class Forwarded(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, source in (
            ("ssh", FAKE_SSH),
            ("puppetroid-owner", FAKE_REMOTE),
            ("puppetroid-example", FAKE_REMOTE),
        ):
            program = bin_dir / name
            program.write_text(f"#!{sys.executable}\n{source}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(Path(cli.__file__).parents[1]),
            "HOME": str(self.root / "home"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "FAKE_SSH_LOG": str(self.root / "ssh.log"),
            "FAKE_REMOTE_LOG": str(self.root / "remote.log"),
        }
        self.socket = str(self.root / "owner.sock")

    def hosts(self, content: object, home: str = "config") -> None:
        path = self.root / home / "puppetroid" / "hosts.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))

    def run_cli(
        self, *argv: str, stdin: bytes | int = b"", **env: str
    ) -> subprocess.CompletedProcess[str]:
        given = isinstance(stdin, bytes)
        ran = subprocess.run(
            [sys.executable, "-m", "puppetroid", *argv],
            env=self.env | env,
            input=stdin if given else None,
            stdin=None if given else stdin,
            capture_output=True,
            check=False,
            timeout=30,
        )
        return subprocess.CompletedProcess(
            ran.args, ran.returncode, ran.stdout.decode(), ran.stderr.decode()
        )

    def logged(self, name: str) -> list[Any]:
        path = self.root / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def remote(self) -> list[dict[str, Any]]:
        return self.logged("remote.log")

    def ssh(self) -> list[list[str]]:
        return self.logged("ssh.log")


class Resolution(Forwarded):
    def test_host_names_the_host_and_the_command_runs_there_as_given(self):
        self.hosts({"hosts": {"phone-host": {"ssh": DEST}, "other": {"ssh": "x"}}})
        ran = self.run_cli("--host", "phone-host", "shell", "--", "getprop", "a.b")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual([argv[0] for argv in self.ssh()], [DEST])
        self.assertEqual(
            [r["argv"] for r in self.remote()],
            [["--local", "shell", "--", "getprop", "a.b"]],
        )

    def test_host_given_with_an_equals_sign_is_the_same(self):
        self.hosts({"hosts": ENTRIES})
        self.run_cli("--host=phone-host", "audit", "verify")
        self.assertEqual(
            [r["argv"] for r in self.remote()], [["--local", "audit", "verify"]]
        )

    def test_without_host_the_default_is_the_host(self):
        self.hosts(HOSTS)
        self.run_cli("audit", "verify")
        self.assertEqual([argv[0] for argv in self.ssh()], [DEST])

    def test_host_wins_over_the_default(self):
        self.hosts({"default": "phone-host", "hosts": ENTRIES | {"b": {"ssh": "b"}}})
        self.run_cli("--host", "b", "audit", "verify")
        self.assertEqual([argv[0] for argv in self.ssh()], ["b"])

    def test_the_file_is_under_dot_config_without_xdg_config_home(self):
        self.hosts(HOSTS, home="home/.config")
        self.run_cli("audit", "verify", XDG_CONFIG_HOME="")
        self.assertEqual([argv[0] for argv in self.ssh()], [DEST])

    def test_without_a_default_or_a_file_or_with_local_the_owner_is_here(self):
        for case in ("no file", "no default", "--local"):
            with self.subTest(case=case):
                if case == "no default":
                    self.hosts({"hosts": ENTRIES})
                if case == "--local":
                    self.hosts(HOSTS)
                local = ["--local"] if case == "--local" else []
                ran = self.run_cli(*local, "audit", "verify", "--socket", self.socket)
                self.assertEqual(ran.returncode, cli.ERROR)
                self.assertIn("the owner is not running", ran.stderr)
                self.assertEqual(self.ssh(), [])

    def test_the_host_side_commands_never_go_to_a_host(self):
        self.hosts(HOSTS)
        for argv in (
            ["adapter-cli", "call", self.socket, "--", "chats", "list"],
            ["serve", "--config", str(self.root / "missing.json")],
        ):
            with self.subTest(argv=argv):
                self.run_cli(*argv)
                self.assertEqual(self.ssh(), [])

    def test_an_unknown_host_is_refused_with_the_names(self):
        self.hosts({"hosts": {"b": {"ssh": "b"}, "a": {"ssh": "a"}}})
        ran = self.run_cli("--host", "c", "audit", "verify")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("'c'", ran.stderr)
        self.assertIn("a, b", ran.stderr)
        self.assertEqual(self.ssh(), [])

    def test_a_host_without_a_file_is_refused(self):
        ran = self.run_cli("--host", "phone-host", "audit", "verify")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("hosts.json", ran.stderr)
        self.assertEqual(self.ssh(), [])

    def test_host_and_local_together_are_refused(self):
        self.hosts(HOSTS)
        ran = self.run_cli("--local", "--host", "phone-host", "audit", "verify")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertEqual(self.ssh(), [])


class BadFile(Forwarded):
    def test_a_file_of_the_wrong_shape_is_refused_and_named(self):
        for content in (
            "{",
            [],
            {"hosts": [], "default": None},
            {"hosts": {"a": "user@a"}},
            {"hosts": {"a": {}}},
            {"hosts": {"a": {"ssh": 5}}},
            {"hosts": {"a": {"ssh": ""}}},
            {"hosts": {"a": {"ssh": "-oProxyCommand=x"}}},
            {"hosts": {"a": {"ssh": "a", "port": 22}}},
            {"hosts": {"a": {"ssh": "a"}}, "default": "b"},
            {"hosts": {"a": {"ssh": "a"}}, "default": 1},
            {"hosts": {"a": {"ssh": "a"}}, "colour": "red"},
        ):
            with self.subTest(content=content):
                self.hosts(content)
                ran = self.run_cli("audit", "verify", "--socket", self.socket)
                self.assertEqual(ran.returncode, cli.ERROR)
                self.assertRegex(
                    ran.stderr, r"\Apuppetroid-owner: .*hosts\.json: .+\n\Z"
                )
                self.assertEqual(self.ssh(), [])


class Passthrough(Forwarded):
    def setUp(self):
        super().setUp()
        self.hosts(HOSTS)

    def test_each_argument_reaches_the_host_unchanged(self):
        argv = [
            "shell",
            "--",
            "sh",
            "-c",
            'echo "$HOME" $PATH; exit 3',
            "two words",
            "it's",
            '"quoted"',
            "-x",
            "--",
            "",
            "*",
            "back\\slash",
            "가나",
        ]
        self.run_cli(*argv)
        self.assertEqual([r["argv"] for r in self.remote()], [["--local", *argv]])
        [[_, command]] = self.ssh()
        self.assertTrue(command.startswith("puppetroid-owner --local shell -- sh -c "))

    def test_output_and_exit_status_pass_through(self):
        ran = self.run_cli("shell", "--", "getprop", FAKE_STATUS="3")
        self.assertEqual(
            (ran.returncode, ran.stdout, ran.stderr),
            (3, "the phone's output\n", "the phone's warning\n"),
        )

    def test_a_script_on_stdin_reaches_the_host(self):
        script = "getprop ro.build.version.sdk\necho \"$HOME\" 'done'\n"
        for argv in (["shell"], ["shell", "-i", "--", "sh", "-s", "arg1"]):
            with self.subTest(argv=argv):
                (self.root / "remote.log").unlink(missing_ok=True)
                self.run_cli(*argv, stdin=script.encode())
                self.assertEqual(
                    self.remote(), [{"argv": ["--local", *argv], "stdin": script}]
                )

    def test_a_command_without_input_sends_none(self):
        self.run_cli("shell", "--", "getprop", stdin=subprocess.DEVNULL)
        self.assertEqual(self.remote()[0]["stdin"], "")

    def test_a_command_without_i_leaves_a_pipe_that_stays_open_unread(self):
        reading, writing = os.pipe()
        self.addCleanup(os.close, reading)
        self.addCleanup(os.close, writing)
        os.write(writing, b"not the command's input\n")
        ran = self.run_cli("shell", "--", "getprop", stdin=reading)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(self.remote()[0]["stdin"], "")

    def test_input_over_the_limit_is_refused_before_ssh(self):
        ran = self.run_cli("shell", stdin=b"#" * (MAX_STDIN + 1))
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn(f"{MAX_STDIN} bytes", ran.stderr)
        self.assertEqual(self.ssh(), [])

    def test_the_value_to_find_goes_on_stdin_and_never_in_an_argument(self):
        value = "+15550100123"
        self.run_cli("audit", "find", stdin=f"{value}\n".encode())
        self.assertEqual(
            self.remote(),
            [{"argv": ["--local", "audit", "find"], "stdin": value + "\n"}],
        )
        self.assertNotIn(value, json.dumps(self.ssh()))

    def test_on_a_terminal_a_command_sends_no_input_and_none_is_refused(self):
        controller, terminal = pty.openpty()
        self.addCleanup(os.close, controller)
        self.addCleanup(os.close, terminal)
        ran = self.run_cli("shell", "--", "getprop", stdin=terminal)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(self.remote()[0]["stdin"], "")
        ran = self.run_cli("shell", stdin=terminal)
        self.assertEqual(ran.returncode, 2)
        self.assertIn("standard input", ran.stderr)
        self.assertEqual(len(self.ssh()), 1)

    def test_a_usage_error_stops_before_ssh(self):
        ran = self.run_cli("shell", "phone", "getprop")
        self.assertEqual(ran.returncode, 2)
        self.assertEqual(self.ssh(), [])


class Adapter(Forwarded):
    def test_an_adapter_name_runs_its_wrapper_here(self):
        ran = self.run_cli("example", "chats", "list", "--all", FAKE_STATUS="4")
        self.assertEqual((ran.returncode, ran.stdout), (4, "the phone's output\n"))
        self.assertEqual(
            self.remote(), [{"argv": ["chats", "list", "--all"], "stdin": ""}]
        )
        self.assertEqual(self.ssh(), [])

    def test_an_adapter_name_runs_on_the_host(self):
        self.hosts(HOSTS)
        self.run_cli("example", "chats", "allow", "5550100")
        self.assertEqual(
            [r["argv"] for r in self.remote()],
            [["--local", "example", "chats", "allow", "5550100"]],
        )

    def test_a_name_with_no_wrapper_is_refused(self):
        ran = self.run_cli("missing", "chats", "list")
        self.assertEqual(ran.returncode, cli.ERROR)
        self.assertIn("puppetroid-missing", ran.stderr)


if __name__ == "__main__":
    unittest.main()
