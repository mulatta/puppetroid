import contextlib
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from isolation import isolate_user_config

from puppetroid import cli
from puppetroid.adapter import COMMAND_FD

ECHO = (
    "import sys; print(' '.join(sys.argv[1:])); print('to stderr', file=sys.stderr);"
    " raise SystemExit(len(sys.argv) - 1)"
)


def setUpModule() -> None:
    isolate_user_config()


def reporting(command: str) -> str:
    return (
        f"import os; os.write(int(os.environ[{COMMAND_FD!r}]), {command.encode()!r});"
        " raise SystemExit(3)"
    )


class AdapterCli(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / "cli.sock"
        self.listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.path))
        self.listener.listen()
        self.listener.settimeout(5)

    def serve_once(self, *program: str) -> threading.Thread:
        self.log = io.StringIO()

        def serve() -> None:
            connection, _ = self.listener.accept()
            with connection, connection.makefile("rw") as stream:
                cli.relay(list(program), stream, stream, 1000, self.log)

        thread = threading.Thread(target=serve)
        thread.start()
        self.addCleanup(thread.join)
        return thread

    def call(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["adapter-cli", "call", str(self.path), "--", *argv])
        return status, out.getvalue(), err.getvalue()

    def test_the_program_runs_with_the_arguments_and_its_output_comes_back(self):
        self.serve_once(sys.executable, "-c", ECHO)
        self.assertEqual(
            self.call("chats", "allow", "--sender", "ab"),
            (4, "chats allow --sender ab\n", "to stderr\n"),
        )

    def test_arguments_that_are_no_list_of_strings_run_nothing(self):
        self.serve_once(sys.executable, "-c", ECHO)
        with socket.socket(socket.AF_UNIX) as raw:
            raw.connect(str(self.path))
            raw.sendall(b'["chats", 5]\n')
            answer = raw.makefile().readline()
        self.assertIn('"status": 1', answer)
        self.assertNotIn("chats", answer)

    def logged(self, thread: threading.Thread) -> list[dict]:
        thread.join()
        return [json.loads(line) for line in self.log.getvalue().splitlines()]

    def test_the_log_names_the_caller_the_command_and_the_status(self):
        thread = self.serve_once(sys.executable, "-c", reporting("chats allow"))
        self.call("chats", "allow", "5550100")
        self.assertEqual(
            self.logged(thread), [{"uid": 1000, "command": "chats allow", "status": 3}]
        )
        self.assertNotIn("5550100", self.log.getvalue())

    def test_a_program_that_reports_no_command_is_logged_without_one(self):
        thread = self.serve_once(sys.executable, "-c", ECHO)
        self.call("chats", "allow", "5550100")
        self.assertEqual(
            self.logged(thread), [{"uid": 1000, "command": None, "status": 3}]
        )

    def test_a_reported_command_that_is_no_names_is_not_logged(self):
        thread = self.serve_once(sys.executable, "-c", reporting("chats 5550100"))
        self.call("chats", "allow", "5550100")
        self.assertEqual(
            self.logged(thread), [{"uid": 1000, "command": None, "status": 3}]
        )

    def test_a_bad_request_is_logged_as_status_1(self):
        thread = self.serve_once(sys.executable, "-c", ECHO)
        with socket.socket(socket.AF_UNIX) as raw:
            raw.connect(str(self.path))
            raw.sendall(b'["chats", 5550100]\n')
            raw.makefile().readline()
        self.assertEqual(
            self.logged(thread), [{"uid": 1000, "command": None, "status": 1}]
        )

    def test_a_socket_that_refuses_is_one_line_and_exit_1(self):
        self.listener.close()
        self.path.unlink()
        status, out, err = self.call("chats", "list")
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertTrue(err.startswith("puppetroid-owner: "), err)


if __name__ == "__main__":
    unittest.main()
