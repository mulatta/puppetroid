import asyncio
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADAPTER_TESTS = ROOT / "tests" / "adapter" / "chat"
sys.path[:0] = [str(ROOT / "src"), str(ADAPTER_TESTS)]

from invented import (
    APP,
    RIGHTS,
    SCHEMA,
    SHOWN,
    ingest,
    picture,
    posted,
    ready,
    rights,
    unready,
)

from puppetroid.adapter.chat.cli import database
from puppetroid.adapter.chat.cli import main as operate
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.testing import FakeOwner

__all__ = ["picture", "posted", "ready", "unready"]

TOKEN = "invented-token-4711"
STORE = "invented-store"
WAIT = 30
NOW_MS = 1_800_000_000_000
BUILT = os.environ.get("PUPPETROID_CLIENT")
COMMAND = [BUILT] if BUILT else [sys.executable, "-m", "puppetroid_client"]


def token_hash(token):
    return "sha256:" + hashlib.sha256(token.encode()).hexdigest()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def until(found, what):
    ends = time.monotonic() + WAIT
    while not (result := found()):
        if time.monotonic() > ends:
            raise AssertionError(f"{what} did not happen within {WAIT} s")
        time.sleep(0.01)
    return result


class Service:
    def __init__(self, directory):
        self.state = directory
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.owner = FakeOwner("invented", RIGHTS, directory / "owner.sock")
        self.on_loop(self.owner.start())
        self.process = None
        self.posts = 0

    def on_loop(self, work):
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(WAIT)

    def store(self, change):
        store = Store(database(self.state), SCHEMA)
        try:
            return change(store)
        finally:
            store.close()

    def operate(self, *words):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = operate(APP, ["--state-dir", str(self.state), *words])
        assert code == 0, said.getvalue()

    def let_read(self, *chat_ids, client="first"):
        def change(store):
            store.declare(rights("first", "second"))
            for chat_id in chat_ids:
                store.allow(chat_id)
                store.assign(chat_id, client)

        self.store(change)

    def keep(self, *events):
        def change(store):
            for event in events:
                ingest(store, event)

        self.store(change)
        self.posts = max(self.posts, *(event["seq"] for event in events))

    def post(self, text, chat_id="2002", media=None, data=b""):
        self.posts += 1
        event = posted(
            *(self.posts, 3000 + self.posts, chat_id),
            text=text,
            time=NOW_MS,
            media=media,
        )

        async def post():
            if data:
                self.owner.hold(event, {media["id"]: data})
            self.owner.post(event)

        self.on_loop(post())

    def start(self):
        self.process = subprocess.Popen(
            [
                *(sys.executable, str(ADAPTER_TESTS / "adapter.py")),
                *("--state-dir", str(self.state), "serve"),
                *("--listen", f"127.0.0.1:{self.port}"),
                *("--client", f"first={token_hash(TOKEN)}", "--send", "first=listed"),
                *("--client", f"second={token_hash('invented-second-token')}"),
                *("--send", "second=listed"),
                *("--sent-file-shown", json.dumps(SHOWN)),
                *("--socket", str(self.owner.path)),
            ],
            env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
            stderr=subprocess.DEVNULL,
        )
        until(self.ready, "the start of the service")

    def ready(self):
        assert self.process is not None and self.process.poll() is None
        try:
            return self.ask("GET", "/healthz") == {}
        except OSError:
            return False

    def ask(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request(
                *(method, path, None if body is None else json.dumps(body)),
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            return json.loads(connection.getresponse().read())
        finally:
            connection.close()

    def item(self, number):
        store = self.ask("GET", "/v1/health")["store"]["generation"]
        return f"{number}@{store}"

    def kept(self):
        return len(self.ask("GET", "/v1/messages?limit=500")["messages"])

    def end(self, how=signal.SIGTERM):
        if self.process is not None:
            self.process.send_signal(how)
            self.process.wait(WAIT)
            self.process = None

    def close(self):
        self.end()
        self.on_loop(self.owner.stop())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(WAIT)
        self.loop.close()


class Canned(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, answers):
        super().__init__(("127.0.0.1", 0), CannedAnswer)
        self.answers = answers
        self.seen = []
        self.url = f"http://127.0.0.1:{self.server_address[1]}"


class CannedAnswer(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.do_GET()

    def do_GET(self):
        assert isinstance(self.server, Canned)
        self.server.seen.append((self.path, dict(self.headers)))
        answer = self.server.answers[self.path.partition("?")[0]]
        status, headers, body = answer() if callable(answer) else answer
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in ({"Content-Length": len(body)} | headers).items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)


class Losing:
    def __init__(self, port):
        self.port = port
        self.lose = {"POST": 0, "GET": 0}
        self.drops_store = False
        self.lost = 0
        self.passed = []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                near, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.relay, args=(near,), daemon=True).start()

    def relay(self, near):
        with near, contextlib.suppress(OSError):
            asked = b""
            while not self.whole(asked):
                asked += near.recv(65536)
            method = asked.split()[0].decode()
            if self.drops_store:
                asked = re.sub(rb"\r\nStore-Generation:[^\r]*", b"", asked)
            with socket.create_connection(("127.0.0.1", self.port)) as far:
                far.sendall(asked.replace(b"\r\n", b"\r\nConnection: close\r\n", 1))
                answer = b"".join(iter(lambda: far.recv(65536), b""))
            if self.lose[method]:
                self.lose[method] -= 1
                self.lost += 1
            else:
                near.sendall(answer)
                self.passed.append(method)

    @staticmethod
    def whole(asked):
        head, end, body = asked.partition(b"\r\n\r\n")
        length = head.partition(b"Content-Length: ")[2].partition(b"\r\n")[0]
        return bool(end) and len(body) >= int(length or 0)


class ClientCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token_file = self.home / "token"
        self.token_file.write_text(TOKEN + "\n")
        self.environment = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "TZ": "UTC",
        }
        if not BUILT:
            self.environment |= {
                "PYTHONPATH": str(ROOT / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
            }

    def configure(self, **services):
        self.write({"services": services})

    def write(self, config):
        path = self.home / ".config" / "puppetroid" / "services.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(config if isinstance(config, str) else json.dumps(config))
        return path

    def chat_service(self, url, token=None):
        return {
            "kind": "chat",
            "url": url,
            "token": token or {"file": str(self.token_file)},
        }

    def canned(self, answers):
        store = 200, {"Store-Generation": STORE}, {}
        server = Canned({"/v1/messages": store} | answers)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server

    def patch_python(self, source):
        directory = self.home / "patched"
        directory.mkdir()
        (directory / "sitecustomize.py").write_text(source)
        paths = [str(directory), self.environment.get("PYTHONPATH", "")]
        self.environment["PYTHONPATH"] = os.pathsep.join(filter(None, paths))

    def run_client(self, *words, code=0, typed=b""):
        done = subprocess.run(
            [*COMMAND, *words],
            check=False,
            capture_output=True,
            env=self.environment,
            input=typed,
            timeout=WAIT,
        )
        out, err = done.stdout.decode(), done.stderr.decode()
        self.assertNotIn(TOKEN, out + err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(done.returncode, code, shlex.join(words) + "\n" + err)
        return out, err


class ServedCase(ClientCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.service = Service(directory)
        cls.addClassCleanup(cls.service.close)
        cls.fill(cls.service)
        cls.service.start()

    @classmethod
    def fill(cls, service):
        raise NotImplementedError

    def setUp(self):
        super().setUp()
        self.configure(talk=self.chat_service(self.service.url))
