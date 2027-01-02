import json
import shlex
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import COMMAND, TOKEN, WAIT, ClientCase

NODE = {
    "class": "android.widget.Button",
    "res_id": "",
    "text": "New",
    "desc": "",
    "bounds": [0, 0, 9, 9],
    "clickable": True,
    "long_clickable": False,
    "enabled": True,
    "checkable": False,
    "checked": False,
    "selected": False,
    "parent": None,
    "element": 1,
}
APP = "org.example.notes"
SPAWN = """\
import os, pty, sys
status = pty.spawn(["sh", "-c", sys.argv[1]])
sys.exit(os.waitstatus_to_exitcode(status))
"""


class Gateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Answer)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        self.asked = []
        self.answers = {}
        self.names = iter(("first", "secnd", "third", "forth", "fifth"))
        self.cut = None

    def answer(self, request):
        op, args = request["op"], request["args"]
        self.asked.append(request)
        if op in self.answers:
            return {"ok": True, "result": self.answers[op]}
        if op == "hello":
            return {"ok": False, "error": "hello was already said"}
        if op == "script.open":
            return {"ok": True, "result": {"record": 57}}
        if op == "screen.done":
            return {"ok": True, "result": {}}
        shown = {"name": next(self.names), "package": APP, "nodes": [NODE]}
        if op == "screen.read":
            return {"ok": True, "result": shown}
        if args.get("then") == "name":
            return {"ok": True, "result": {"outcome": "done", "name": shown["name"]}}
        screen = shown | {"rested": True}
        return {"ok": True, "result": {"outcome": "done", "screen": screen}}

    def ops(self):
        return [request["op"] for request in self.asked]


class Answer(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        assert isinstance(self.server, Gateway)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        status = 200 if self.headers["Authorization"] == f"Bearer {TOKEN}" else 401
        line = json.dumps(self.server.answer(json.loads(body))).encode() + b"\n"
        self.send_response(status)
        self.end_headers()
        self.wfile.write(line[: self.server.cut])


class PhoneCase(ClientCase):
    def setUp(self):
        super().setUp()
        self.token_file.chmod(0o600)
        self.gateway = Gateway()
        self.addCleanup(self.gateway.server_close)
        self.addCleanup(self.gateway.shutdown)
        threading.Thread(
            target=self.gateway.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.configure(phone=self.phone())

    def phone(self):
        token = {"file": str(self.token_file)}
        return {"kind": "screen", "url": self.gateway.url, "token": token}

    def in_a_terminal(self, *commands):
        line = "; ".join(
            f"{shlex.join([*COMMAND, *words])}{then}" for words, then in commands
        )
        done = subprocess.run(
            [sys.executable, "-c", SPAWN, f"{line}; exit $?"],
            check=False,
            capture_output=True,
            env=self.environment,
            stdin=subprocess.DEVNULL,
            timeout=WAIT,
        )
        return done.returncode, done.stdout.decode()

    def named(self):
        return [
            r["args"]["screen"] for r in self.gateway.asked if r["op"] == "input.tap"
        ]


class Terminal(PhoneCase):
    def test_a_terminal_remembers_the_last_screen_that_it_printed(self):
        code, said = self.in_a_terminal(
            (("read",), ""), (("tap", "1"), ""), (("tap", "1"), "")
        )
        self.assertEqual(code, 0, said)
        self.assertEqual(self.named(), ["first", "secnd"])

    def test_a_read_into_a_pipe_or_a_file_is_not_remembered(self):
        for then in (" | cat", f" > {self.home / 'read.txt'}"):
            with self.subTest(then=then):
                code, said = self.in_a_terminal(
                    (("read",), then),
                    (("tap", "1"), ""),
                )
                self.assertEqual(code, 2, said)
                self.assertIn("--screen", said)
        self.assertEqual(self.named(), [])

    def test_another_terminal_knows_nothing_of_it(self):
        self.in_a_terminal((("read",), ""))
        code, said = self.in_a_terminal((("tap", "1"), ""))
        self.assertEqual(code, 2, said)
        _, err = self.run_client("tap", "1", code=2)
        self.assertIn("--screen", err)
        self.assertEqual(self.named(), [])

    def test_what_is_kept_is_the_persons_alone_and_goes_with_the_terminal(self):
        self.in_a_terminal((("read",), ""))
        kept = self.home / ".local" / "state" / "puppetroid" / "terminals"
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o700)
        [first] = kept.iterdir()
        self.in_a_terminal((("read",), ""))
        [second] = kept.iterdir()
        self.assertNotEqual(first, second)


class Requests(PhoneCase):
    def test_an_answer_that_was_cut_leaves_it_unknown(self):
        for cut in (0, 10, -1):
            self.gateway.cut = cut
            with self.subTest(cut=cut):
                _, err = self.run_client("tap", "1", "--screen", "first", code=3)
                self.assertIn("Nobody knows whether it ran", err)

    def test_a_gateway_that_is_not_there_says_that_nothing_ran(self):
        self.configure(phone=self.phone() | {"url": "http://127.0.0.1:1"})
        _, err = self.run_client("read", code=1)
        self.assertIn("cannot reach the service", err)

    def test_a_script_that_loses_the_gateway_stops_and_says_so(self):
        script = "d.nodes()\nimport os\nprint('on', flush=True)\n"
        self.assertEqual(self.run_client("run", "-c", script)[0], "on\n")
        self.assertEqual(
            self.gateway.ops(), ["script.open", "screen.read", "screen.done"]
        )
        refs = [request.get("ref") for request in self.gateway.asked]
        self.assertEqual(refs, [None, "run:57", "run:57"])

    def test_the_name_of_a_package_stays_on_one_line(self):
        name = "org.example\u2028Screen other"
        size = {"package": name, "width": 1, "height": 2, "rotation": 0}
        self.gateway.answers = {
            "screen.info": size,
            "screen.read": {"package": name, "name": "first", "nodes": []},
            "screen.capture": size | {"name": "first", "picture": "aGkh"},
        }
        picture = str(self.token_file.with_name("a.jpg"))
        for words in (("info",), ("read",), ("capture", picture)):
            with self.subTest(words=words):
                out, _ = self.run_client(*words)
                self.assertIn("org.example\\u2028Screen other", out)
                self.assertNotIn("\u2028", out)

    def test_the_protocol_goes_with_each_request(self):
        self.run_client("read")
        self.assertEqual([r["protocol"] for r in self.gateway.asked], [2])


class Token(PhoneCase):
    def test_a_token_in_an_option_that_there_is_not_is_not_printed(self):
        for words in (
            ("read", "--token", TOKEN),
            ("read", f"--token={TOKEN}"),
            ("--token", TOKEN, "read"),
            (f"--token={TOKEN}", "read"),
            ("audit", "verify", "--token", TOKEN),
            ("shell", "--token", TOKEN, "--", "id"),
            ("services", "--token", TOKEN),
            ("read", "--token", f"-{TOKEN}"),
        ):
            with self.subTest(words=words):
                _, err = self.run_client(*words, code=2)
                self.assertIn("--token", err)
        self.assertEqual(self.gateway.asked, [])

    def test_a_token_file_that_others_can_read_is_refused(self):
        for mode in (0o640, 0o604, 0o644):
            self.token_file.chmod(mode)
            with self.subTest(mode=oct(mode)):
                _, err = self.run_client("read", code=1)
                self.assertIn("others can read the token file", err)
                self.assertIn("chmod 600", err)
        self.assertEqual(self.gateway.asked, [])
        self.token_file.chmod(0o400)
        self.run_client("read")

    def test_no_command_takes_a_token(self):
        out, _ = self.run_client("--help")
        commands = out.partition("commands of a phone:\n")[2].partition("\n\n")[0]
        names = [line.split()[0] for line in commands.splitlines()]
        self.assertIn("read", names)
        for name in names:
            said, _ = self.run_client(name, "--help")
            with self.subTest(command=name):
                self.assertNotIn("token", said.lower())
        self.run_client("read", "--token", "x", code=2)

    def test_a_script_and_a_command_get_no_token_in_their_environment(self):
        script = (
            "import os, subprocess, sys\n"
            "print(sorted(os.environ), sys.argv)\n"
            "print(subprocess.run(['env'], capture_output=True, text=True).stdout)\n"
            "raise ValueError('ended')"
        )
        done = subprocess.run(
            [*COMMAND, "run", "-c", script],
            check=False,
            capture_output=True,
            env=self.environment,
            text=True,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("ValueError: ended", done.stderr)
        self.assertNotIn(TOKEN, done.stdout + done.stderr)

    def test_a_token_that_the_gateway_repeats_is_not_printed(self):
        shown = {"name": "first", "package": APP, "nodes": [NODE | {"text": TOKEN}]}
        self.gateway.answer = lambda request: {"ok": True, "result": shown}
        out, _ = self.run_client("read")
        self.assertIn("[token]", out)
