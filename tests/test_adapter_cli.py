import contextlib
import io
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from puppetroid import cli

ECHO = (
    "import sys; print(' '.join(sys.argv[1:])); print('to stderr', file=sys.stderr);"
    " raise SystemExit(len(sys.argv) - 1)"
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
        def serve() -> None:
            connection, _ = self.listener.accept()
            with connection, connection.makefile("rw") as stream:
                cli.relay(list(program), stream, stream)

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

    def test_a_socket_that_refuses_is_one_line_and_exit_1(self):
        self.listener.close()
        self.path.unlink()
        status, out, err = self.call("chats", "list")
        self.assertEqual((status, out), (cli.ERROR, ""))
        self.assertTrue(err.startswith("puppetroid: "), err)


if __name__ == "__main__":
    unittest.main()
