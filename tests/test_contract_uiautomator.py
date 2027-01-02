import contextlib
import json
import os
import socketserver
import threading
import unittest
from collections.abc import Generator
from pathlib import Path
from typing import IO, Any
from unittest import mock

from fakepicture import JPEG, front, shot

from puppetroid import phone, picture, uiautomator
from puppetroid.phone import Key, Point, Step
from puppetroid.uiautomator import Uiautomator

CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[1] / "contract/internal/uiautomator.json"
    ).read_text()
)
APP = "puppetroid.testapp"
SCREEN = f"""<hierarchy rotation="0">
<node text="" resource-id="" class="android.widget.FrameLayout" package="{APP}"
 content-desc="" bounds="[0,0][100,200]" clickable="false" long-clickable="false"
 enabled="true" checkable="false" checked="false" selected="false">
<node text="name" resource-id="{APP}:id/name" class="android.widget.EditText"
 package="{APP}" content-desc="name" bounds="[0,0][100,50]" clickable="true"
 long-clickable="false" enabled="true" checkable="false" checked="false"
 selected="false"/>
</node>
</hierarchy>"""
ANSWERS = {
    "string": SCREEN,
    "boolean": True,
    "integer": 1,
    "null": None,
    "array": [
        {
            "enabled": True,
            "visibleBounds": {"left": 0, "top": 0, "right": 100, "bottom": 50},
        }
    ],
}
FIELD = (
    Step(class_name="android.widget.FrameLayout", package=APP),
    Step(
        text="name",
        desc="name",
        res_id=f"{APP}:id/name",
        class_name="android.widget.EditText",
        package=APP,
    ),
)


def kind(value: Any) -> str:
    match value:
        case bool():
            return "boolean"
        case int():
            return "integer"
        case str():
            return "string"
        case list():
            return "array"
        case dict():
            return "selector"
        case None:
            return "string"
    return "null"


def selector_fields(value: Any) -> set[tuple[str, str]]:
    if not isinstance(value, dict):
        return set()
    fields = {(name, kind(inner)) for name, inner in value.items()}
    for inner in value.get("childOrSiblingSelector", []):
        fields |= selector_fields(inner)
    return fields


def answer(method: dict[str, Any]) -> Any:
    if "fields" in method:
        return {name: ANSWERS[kind] for name, kind in method["fields"].items()}
    return ANSWERS[method["result"]]


class Server(socketserver.ThreadingUnixStreamServer):
    def __init__(self, path: str) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.results = {m["method"]: answer(m) for m in CONTRACT["methods"]}
        self.results |= {"front": front(package=APP), "capture": shot()}
        super().__init__(path, Handler)


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        server = self.server
        assert isinstance(server, Server)
        path = self.rfile.readline().split()[1].decode()
        size = 0
        while line := self.rfile.readline().strip():
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                size = int(value)
        request = json.loads(self.rfile.read(size))
        server.requests.append((path, request))
        answer: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
        if request["method"] in server.results:
            answer["result"] = server.results[request["method"]]
        else:
            answer["error"] = {"code": -32601, "message": "Method not found"}
        body = json.dumps(answer).encode()
        self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body))
        self.wfile.write(body)


class Client:
    def poll(self) -> None:
        return None

    def kill(self) -> None:
        pass


class FakeDevice:
    def __init__(self) -> None:
        self.command = ""
        self.forwarded: tuple[str, str] | None = None
        self.server: Server | None = None

    def push(self, local: str, remote: str) -> None:
        pass

    def spawn(self, command: str, output: IO[bytes]) -> Client:
        self.command = command
        output.write(f"{CONTRACT['ready']}\n".encode())
        output.flush()
        return Client()

    def forward(self, path: str, remote: str) -> None:
        self.forwarded = (path, remote)
        self.server = Server(path)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Owner(unittest.TestCase):
    def setUp(self):
        self.device = FakeDevice()

        @contextlib.contextmanager
        def reached(name: str) -> Generator[FakeDevice]:
            yield self.device

        self.enterContext(mock.patch.object(uiautomator, "reached", reached))
        self.enterContext(
            mock.patch.dict(os.environ, {"PUPPETROID_UIAUTOMATOR_APK": "server.apk"})
        )
        self.uiautomator = Uiautomator("phone")
        self.uiautomator.start()
        assert self.device.server is not None
        self.server = self.device.server
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        directory = self.uiautomator.directory
        assert directory is not None
        self.addCleanup(directory.cleanup)

    def test_the_owner_starts_the_server_the_contract_names(self):
        words = self.device.command.split()
        self.assertEqual(words[-2], CONTRACT["main"])
        assert self.device.forwarded is not None
        self.assertEqual(self.device.forwarded[1], f"{CONTRACT['socket']}:{words[-1]}")

    def test_a_picture_and_its_window_have_the_fields_the_contract_lists(self):
        listed = {m["method"]: m.get("fields") for m in CONTRACT["methods"]}
        for method, example in (("front", front()), ("capture", shot())):
            fields = {name: kind(value) for name, value in example.items()}
            self.assertEqual(fields, listed[method])

    def test_the_owner_calls_what_the_contract_lists(self):
        call = self.uiautomator.call
        outcomes = [
            phone.tap(call, FIELD, long=False),
            phone.tap(call, Point(1, 2), long=True),
            phone.set_text(call, FIELD, "hi"),
            phone.press_key(call, Key.BACK),
            phone.swipe(call, Point(1, 2), Point(3, 4), 100),
        ]
        self.assertEqual(outcomes, [phone.Done()] * len(outcomes))
        self.assertEqual(
            phone.scroll(call, FIELD[:1], FIELD[1:], phone.Axis.VERTICAL),
            phone.Scrolled(True),
        )
        self.assertEqual(len(phone.read(call, None, every=True)), 2)
        self.assertEqual(phone.window(call), phone.Window(1, 1, 1, SCREEN))
        self.assertEqual(phone.last_toast(call), SCREEN)
        self.assertFalse(phone.rest(call, phone.QUIET_MS / 1000))
        self.assertTrue(phone.wait(call, FIELD, phone.Until.PRESENT, 1).met)
        captured = picture.capture(call, lambda package: package == APP)
        assert isinstance(captured, picture.Captured), captured
        self.assertEqual(captured.jpeg, JPEG)
        self.assertEqual({path for path, _ in self.server.requests}, {CONTRACT["path"]})
        self.assertEqual(
            {(r["jsonrpc"], r["id"]) for _, r in self.server.requests}, {("2.0", 1)}
        )
        called = {
            (r["method"], tuple(map(kind, r["params"])))
            for _, r in self.server.requests
        }
        listed = {(m["method"], tuple(m["params"])) for m in CONTRACT["methods"]}
        self.assertEqual(called, listed)
        sent = set().union(
            *(selector_fields(p) for _, r in self.server.requests for p in r["params"])
        )
        self.assertEqual(sent, set(CONTRACT["selector"]["fields"].items()))
