import asyncio
import base64
import contextlib
import http.client
import io
import json
import socket
import subprocess
import threading
import unittest
from collections.abc import Generator, Sequence
from typing import Any
from unittest import mock

from fakepicture import JPEG
from fakescreen import PACKAGE
from test_clients import CLIENTS, Gatewayed, token
from test_screen_apps_owner import ROW

from puppetroid import cli, gateway
from puppetroid.adapter import MAX_REQUEST
from puppetroid.gateway import OPS, Server

READ = {"op": "screen.read", "args": {"all": True}}
SHELL = {"op": "device.shell", "args": {"argv": ["id"]}}
TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
NODES = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "nodes", "arguments": {}},
}


def bearer(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(name)}"}


class Answer:
    def __init__(self, response: http.client.HTTPResponse) -> None:
        self.status = response.status
        self.headers = response.headers
        self.body = response.read()

    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.body.splitlines()]

    def refusal(self) -> tuple[int, Any]:
        return self.status, json.loads(self.body)


class Opened(Gatewayed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server = Server(("127.0.0.1", 0), self.gateway)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.address = ("127.0.0.1", self.server.server_address[1])
        self.users.connect_as("gateway")

    def connect(self) -> http.client.HTTPConnection:
        connection = http.client.HTTPConnection(*self.address, timeout=10)
        self.addCleanup(connection.close)
        return connection

    async def post(
        self,
        body: Any,
        headers: dict[str, str] | None = None,
        path: str = OPS,
        method: str = "POST",
        connection: http.client.HTTPConnection | None = None,
    ) -> Answer:
        opened = connection or self.connect()
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        given = bearer("alice") if headers is None else headers

        def sent() -> Answer:
            opened.request(method, path, data, given)
            return Answer(opened.getresponse())

        return await asyncio.to_thread(sent)

    async def last(self, body: Any, name: str = "alice") -> dict[str, Any]:
        answer = await self.post(body, bearer(name))
        self.assertEqual(answer.status, 200, answer.body)
        return answer.lines()[-1]

    def raw(self, text: str) -> socket.socket:
        client = socket.create_connection(self.address, timeout=10)
        self.addCleanup(client.close)
        client.sendall(text.encode())
        return client

    def request(self, body: Any, version: str = "HTTP/1.1") -> str:
        data = json.dumps(body)
        head = f"POST {OPS} {version}\r\nAuthorization: Bearer {token('alice')}\r\n"
        return f"{head}Content-Length: {len(data)}\r\n\r\n{data}"

    async def received(self, client: socket.socket, until: bytes = b"") -> bytes:
        def read() -> bytes:
            data = b""
            while not (until and until in data) and (piece := client.recv(65536)):
                data += piece
            return data

        return await asyncio.to_thread(read)

    def asked(self) -> int:
        refused = self.recorded.audit.refused
        return len(self.ops("hello")) + (0 if refused is None else refused.count)

    async def ended(self, op: str) -> dict[str, Any]:
        await self.until(lambda: bool(self.ops(op)))
        return self.ops(op)[-1]


class Ops(Opened):
    async def test_an_op_answers_the_line_of_the_owner(self):
        answer = await self.post(READ | {"id": 7, "ref": "step:1", "protocol": 2})
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.headers["Content-Type"], "application/x-ndjson")
        [line] = answer.lines()
        self.assertEqual((line["id"], line["ok"]), (7, True))
        self.assertEqual(line["result"]["package"], PACKAGE)
        record = self.ops("screen.read")[-1]
        self.assertEqual((record["peer"], record["ref"]), ("client:alice", "step:1"))

    async def test_a_write_names_the_screen_that_another_request_got(self):
        name = (await self.last(READ))["result"]["name"]
        tap = {"op": "input.tap", "args": {"screen": name, "selector": ROW}}
        self.assertEqual((await self.last(tap))["result"], {"outcome": "done"})
        self.assertEqual((await self.last(tap))["result"]["reason"], "stale")

    async def test_the_events_of_an_op_come_before_its_answer(self):
        for _ in range(3):
            await self.last({"op": "audit.find", "args": {"value": "invented"}})
        answer = await self.post({"op": "audit.find", "args": {"value": "invented"}})
        *events, last = answer.lines()
        self.assertEqual([event["event"] for event in events], ["record"] * 3)
        self.assertEqual(last["result"]["found"], 3)

    async def test_a_picture_and_an_output_that_fills_a_line_come_whole(self):
        said = "é" * 225000

        def shell(
            name: str, argv: Sequence[str], stdin: str | None
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(argv, 0, said, "")

        self.owner.shell = shell
        ran = await self.last(SHELL)
        self.assertEqual(ran["result"], {"status": 0, "stdout": said, "stderr": ""})
        taken = await self.last({"op": "screen.capture"})
        self.assertEqual(base64.b64decode(taken["result"]["picture"]), JPEG)
        kept = self.ops("device.shell")[-1]["id"]
        shown = await self.post({"op": "audit.content", "args": {"record": kept}})
        record, output, last = shown.lines()
        self.assertEqual(record["record"]["id"], kept)
        self.assertEqual(output["output"]["stdout"], said)
        self.assertTrue(last["result"]["found"])

    async def test_the_owner_refuses_an_op_in_its_own_words(self):
        for name, body, error in (
            ("looker", SHELL, "client 'looker' has no right to device.shell"),
            ("alice", {"op": "lease.open"}, "client 'alice' has no right to"),
            ("alice", {"op": "nothing"}, "unknown op 'nothing'"),
            ("alice", {}, "unknown op None"),
            ("alice", READ | {"protocol": 3}, "protocol 3 is not known"),
        ):
            with self.subTest(body=body):
                last = await self.last(body, name)
                self.assertFalse(last["ok"])
                self.assertIn(error, last["error"])

    async def test_a_body_over_several_lines_is_one_request(self):
        pretty = json.dumps(READ, indent=2).replace("\n", "\r\n").encode()
        [line] = (await self.post(pretty)).lines()
        self.assertTrue(line["ok"])
        two = f"{json.dumps(READ)}\n{json.dumps(SHELL)}".encode()
        self.assertEqual((await self.post(two)).status, 400)
        self.assertEqual(self.ops("device.shell"), [])

    async def test_each_request_has_its_own_connection_to_the_owner(self):
        kept = self.connect()
        for _ in range(2):
            self.assertEqual((await self.post(READ, connection=kept)).status, 200)
        self.assertEqual(len(self.ops("hello")), 2)
        await self.until(lambda: not self.owner.client_connections)

    async def test_an_answer_in_pieces_waits_for_no_acknowledgement(self):
        with mock.patch.object(gateway, "Asked", wraps=gateway.Asked) as asked:
            await self.last(READ)
            client = asked.call_args.args[2]
            at_once = client.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
        self.assertTrue(at_once)

    async def test_a_client_of_http_1_0_gets_the_lines_without_chunks(self):
        said = await self.received(self.raw(self.request(READ, "HTTP/1.0")))
        head, _, body = said.partition(b"\r\n\r\n")
        self.assertNotIn(b"Transfer-Encoding", head)
        self.assertTrue(json.loads(body)["ok"])


class Form(Opened):
    async def test_a_token_opens_the_gateway_in_its_header_only(self):
        name = token("alice")
        for path in (OPS, "/mcp"):
            for headers in (
                {},
                {"Authorization": "Bearer"},
                {"Authorization": "Bearer "},
                {"Authorization": f"Basic {name}"},
                {"Authorization": name},
                {"Authorization": f"Bearer {name}x"},
                {"Cookie": f"token={name}"},
                {"X-Token": name},
            ):
                with self.subTest(path=path, headers=headers):
                    body = {**READ, **NODES, "token": name, "args": {"token": name}}
                    answer = await self.post(body, headers, path)
                    self.assertEqual(answer.status, 401)
                    self.assertEqual(answer.headers["WWW-Authenticate"], "Bearer")
                    said = b"" if path == "/mcp" else b'{"error": "unauthorized"}'
                    self.assertEqual(answer.body, said)
            self.assertEqual(
                (await self.post(READ, {}, f"{path}?token={name}")).status, 404
            )
        self.assertEqual(self.touched(), [])

    async def test_a_revoked_token_is_refused_at_the_next_request(self):
        kept = self.connect()
        self.assertEqual((await self.post(READ, connection=kept)).status, 200)
        self.declare(agent=CLIENTS["agent"])
        for path, body in ((OPS, READ), ("/mcp", TOOLS)):
            answer = await self.post(body, path=path, connection=kept)
            self.assertEqual(answer.status, 401)

    async def test_a_page_reaches_nothing_and_is_not_asked_for_its_token(self):
        for path, body in ((OPS, READ), ("/mcp", NODES)):
            for origin in ("http://example.com", "null", ""):
                with self.subTest(path=path, origin=origin):
                    given = bearer("alice") | {"Origin": origin}
                    self.assertEqual((await self.post(body, given, path)).status, 403)
        self.assertEqual(self.asked(), 0)

    async def test_a_body_that_is_no_object_does_not_reach_the_owner(self):
        for body in (
            b"",
            b"no JSON",
            b"[]",
            b"7",
            b"\xff{}",
            json.dumps(READ).encode("utf-16"),
        ):
            with self.subTest(body=body[:20]):
                answer = await self.post(body)
                self.assertEqual(answer.refusal(), (400, {"error": "invalid_request"}))
        self.assertEqual(self.asked(), 0)

    async def test_a_selector_that_is_nested_too_deep_gets_an_answer(self):
        deep = b'{"a":' * 40000 + b"1" + b"}" * 40000
        self.assertIn("nested too deep", (await self.last(deep))["error"])
        within = '{"within":' * 5000 + "{}" + "}" * 5000
        called = json.dumps(NODES).replace('"arguments": {}', f'"arguments": {within}')
        answer = await self.post(called.encode(), path="/mcp")
        self.assertEqual((answer.status, answer.body), (400, b""))
        self.assertNotIn("the gateway broke", self.stderr.getvalue())

    async def test_the_largest_body_passes_and_one_byte_more_does_not(self):
        body = json.dumps(READ).encode().ljust(MAX_REQUEST)
        self.assertEqual((await self.post(body)).status, 200)
        answer = await self.post(body + b" ")
        self.assertEqual(answer.refusal(), (413, {"error": "too_large"}))
        self.assertEqual(len(self.ops("screen.read")), 1)

    async def test_another_path_and_another_method_are_refused(self):
        for path in ("/", "/v1/ops/", "/v1/ops/screen.read", "/v1"):
            with self.subTest(path=path):
                answer = await self.post(READ, path=path)
                self.assertEqual(answer.refusal(), (404, {"error": "not_found"}))
        for method in ("GET", "DELETE"):
            with self.subTest(method=method):
                answer = await self.post(b"", method=method)
                self.assertEqual(answer.headers["Allow"], "POST")
                self.assertEqual(
                    answer.refusal(), (405, {"error": "method_not_allowed"})
                )

    async def test_a_body_whose_end_is_unclear_is_not_read_as_a_request(self):
        inner = self.request(READ)
        for method, header in (
            ("POST", "Transfer-Encoding: chunked"),
            ("POST", "Transfer-Encoding: chunked\r\nContent-Length: 0"),
            ("POST", f"Content-Length: 0\r\nContent-Length: {len(inner)}"),
            ("POST", f"Content-Length : {len(inner)}"),
            ("GET", f"Content-Length: {len(inner)}"),
            ("DELETE", f"Content-Length: {len(inner)}"),
        ):
            for path in (OPS, "/mcp"):
                with self.subTest(method=method, header=header, path=path):
                    sent = f"{method} {path} HTTP/1.1\r\n{header}\r\n\r\n{inner}"
                    said = await self.received(self.raw(sent))
                    self.assertEqual(said.count(b"HTTP/1.1 "), 1)
                    self.assertTrue(said.startswith(b"HTTP/1.1 40"), said)
        self.assertEqual(self.asked(), 0)

    async def test_a_token_is_in_no_log_and_in_no_refusal_of_the_library(self):
        name = token("alice")
        for text in (
            f"{name}\r\n\r\n",
            f"GET /{name} HTTP/9.9\r\n\r\n",
            f"{name} / HTTP/1.1\r\n\r\n",
            f"POST {OPS} HTTP/1.1\r\n{name * 5000}\r\n\r\n",
            f"POST {OPS} HTTP/1.1\r\n" + f"X: {name}\r\n" * 200 + "\r\n",
        ):
            with self.subTest(text=text[:60]):
                said = await self.received(self.raw(text))
                self.assertRegex(said, rb"HTTP/1.1 [45]")
                self.assertNotIn(b"canary", said)
        with (
            mock.patch.object(gateway.mcp, "answer", side_effect=KeyError(name)),
            self.assertRaises(http.client.RemoteDisconnected),
        ):
            await self.post(NODES, path="/mcp")
        self.assertIn("KeyError", self.stderr.getvalue())
        self.assertNotIn("canary", self.stderr.getvalue())


class Waiting(Opened):
    @contextlib.asynccontextmanager
    async def waits(self, body: Any) -> Any:
        await self.busy()
        client = self.raw(self.request(body))
        head = await self.received(client, b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 200"), head)
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        yield client
        await self.free()

    async def test_the_status_comes_before_an_op_that_waits_ends(self):
        self.enterContext(mock.patch.object(gateway.Handler, "timeout", 0.2))
        async with self.waits(SHELL) as client:
            await asyncio.sleep(0.5)
            self.assertEqual(self.ran, [])
            await self.free()
            self.assertIn(b"said by phone", await self.received(client, b"0\r\n\r\n"))
        self.assertEqual(self.ran, [("phone", "shell")])

    async def test_an_op_that_waits_never_runs_after_its_client_went_away(self):
        for path, body in ((OPS, SHELL), (OPS, READ), ("/mcp", NODES)):
            with self.subTest(path=path, body=body):
                await self.busy()
                client = self.raw(self.request(body).replace(OPS, path))
                turn = self.owner.turns["phone"]
                await self.until(lambda turn=turn: bool(turn.waiting))
                client.close()
                await self.until(lambda turn=turn: not turn.waiting)
                await self.free()
                op = "device.shell" if body is SHELL else "screen.read"
                self.assertEqual((await self.ended(op))["result"], "cancelled")
                self.assertEqual((self.ran, self.touched()), ([], []))

    async def test_an_op_on_the_phone_goes_on_after_its_client_went_away(self):
        name = (await self.last(READ))["result"]["name"]
        tap = {"op": "input.tap", "args": {"screen": name, "selector": ROW}}
        self.phone.hold("click")
        client = self.raw(self.request(tap))
        await self.until(lambda: "click" in self.phone.log)
        client.close()
        self.assertEqual((await self.ended("input.tap"))["result"], "cancelled")
        self.phone.release()
        self.assertEqual((await self.last(tap))["result"]["reason"], "stale")
        self.assertEqual(self.phone.log.count("click"), 1)

    async def test_a_client_that_vanishes_is_looked_for(self):
        with mock.patch.object(gateway, "Asked", wraps=gateway.Asked) as asked:
            await self.last(READ)
            client = asked.call_args.args[2]
            kept = client.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            idle, every, times = (
                client.getsockopt(socket.IPPROTO_TCP, option)
                for option in (
                    socket.TCP_KEEPIDLE,
                    socket.TCP_KEEPINTVL,
                    socket.TCP_KEEPCNT,
                )
            )
        self.assertTrue(kept)
        self.assertLessEqual(idle + every * times, 60)

    async def test_a_second_request_behind_one_that_waits_gets_its_answer(self):
        async with self.waits(SHELL) as client:
            client.sendall(self.request(READ).encode())
            await asyncio.sleep(0.1)
            await self.free()
            both = await self.received(client, PACKAGE.encode())
            first, _, second = both.partition(b"0\r\n\r\n")
            self.assertIn(b"said by phone", first)
            self.assertIn(PACKAGE.encode(), second)


class Owner(Opened):
    @contextlib.contextmanager
    def without(self) -> Generator[None]:
        away = self.gateway.with_name("away.sock")
        self.gateway.rename(away)
        yield
        away.rename(self.gateway)

    async def test_without_an_owner_nothing_runs_and_the_next_request_works(self):
        with self.without():
            answer = await self.post(READ)
            self.assertEqual(answer.refusal(), (503, {"error": "unavailable"}))
            for body in (TOOLS, NODES):
                answer = await self.post(body, path="/mcp")
                self.assertEqual((answer.status, answer.body), (503, b""))
        self.assertTrue((await self.last(READ))["ok"])

    async def test_an_owner_that_serves_another_user_is_no_owner(self):
        self.users.connect_as("operator")
        self.assertEqual((await self.post(READ)).status, 503)

    async def test_an_answer_that_was_cut_has_no_last_line(self):
        await self.busy()
        reading = asyncio.create_task(self.post(SHELL))
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        self.declare(agent=CLIENTS["agent"])
        with self.assertRaises(http.client.IncompleteRead) as cut:
            await reading
        self.assertEqual(cut.exception.partial, b"")
        self.declare(**CLIENTS)
        calling = asyncio.create_task(self.post(NODES, path="/mcp"))
        await self.until(lambda: bool(self.owner.turns["phone"].waiting))
        self.declare(agent=CLIENTS["agent"])
        [said] = json.loads((await calling).body)["result"]["content"]
        self.assertIn("the owner is not reachable", said["text"])
        await self.free()
        self.assertEqual(self.ran, [])


class Command(unittest.TestCase):
    def test_the_command_takes_an_address_and_no_token(self):
        parser, _, _ = cli._parser()
        args = parser.parse_args(["gateway", "--listen", "[::1]:7442"])
        self.assertEqual(args.listen, ("::1", 7442))
        for argv in (["gateway"], ["gateway", "--listen", "7442"]):
            with (
                self.subTest(argv=argv),
                self.assertRaises(SystemExit),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                parser.parse_args(argv)


if __name__ == "__main__":
    unittest.main()
