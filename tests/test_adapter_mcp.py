import hashlib
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from typing import Any

from puppetroid.adapter.mcp import Call, Server, Tool, text

TOKEN = "a" * 64
CLIENTS = {"alice": hashlib.sha256(TOKEN.encode()).digest()}


class Invented(unittest.TestCase):
    def setUp(self) -> None:
        self.greeted: list[Call] = []
        greet = Tool(
            "greet",
            "Greet a person.",
            {"name": {"type": "string"}},
            ("name",),
            self.greet,
        )
        self.server = Server(("127.0.0.1", 0), CLIENTS, "Greet people.", [greet])
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def greet(self, call: Call) -> dict[str, Any]:
        self.greeted.append(call)
        return text(f"Hello, {call.arguments['name']}")

    def post(self, method: str, token: str = TOKEN, **params: Any) -> tuple[int, Any]:
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.server_address[1]}/mcp",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)["result"]
        except urllib.error.HTTPError as e:
            with e:
                return e.code, None

    def test_a_server_gives_the_instructions_and_lists_the_tool(self):
        _, opened = self.post("initialize", protocolVersion="2025-11-25")
        self.assertEqual(opened["instructions"], "Greet people.")
        self.assertEqual(
            self.post("tools/list"),
            (
                200,
                {
                    "tools": [
                        {
                            "name": "greet",
                            "description": "Greet a person.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"name": {"type": "string"}},
                                "additionalProperties": False,
                                "required": ["name"],
                            },
                        }
                    ]
                },
            ),
        )

    def test_a_call_runs_the_tool_for_its_client(self):
        self.assertEqual(
            self.post("tools/call", name="greet", arguments={"name": "Bob"}),
            (
                200,
                {"content": [{"type": "text", "text": "Hello, Bob"}], "isError": False},
            ),
        )
        self.assertEqual(self.greeted, [Call("alice", 7, {"name": "Bob"})])

    def test_a_body_whose_end_is_unclear_is_not_read_as_a_request(self):
        call = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "greet", "arguments": {"name": "Bob"}},
            }
        )
        inner = (
            f"POST /mcp HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n"
            f"Content-Length: {len(call)}\r\n\r\n{call}"
        )
        for method, header in (
            ("POST", "Transfer-Encoding: chunked"),
            ("POST", "Transfer-Encoding: chunked\r\nContent-Length: 0"),
            ("POST", f"Content-Length: 0\r\nContent-Length: {len(inner)}"),
            ("POST", f"Content-Length : {len(inner)}"),
            ("GET", f"Content-Length: {len(inner)}"),
            ("DELETE", f"Content-Length: {len(inner)}"),
        ):
            with (
                self.subTest(method=method, header=header),
                socket.create_connection(
                    ("127.0.0.1", self.server.server_address[1]), timeout=10
                ) as client,
            ):
                client.sendall(
                    f"{method} /mcp HTTP/1.1\r\n{header}\r\n\r\n{inner}".encode()
                )
                said = b"".join(iter(lambda: client.recv(65536), b""))
                self.assertEqual(said.count(b"HTTP/1.1 "), 1)
                self.assertTrue(said.startswith(b"HTTP/1.1 40"))
        self.assertEqual(self.greeted, [])

    def test_an_unknown_token_runs_nothing(self):
        refused = self.post(
            "tools/call", token="b" * 64, name="greet", arguments={"name": "Bob"}
        )
        self.assertEqual(refused, (401, None))
        self.assertEqual(self.greeted, [])
