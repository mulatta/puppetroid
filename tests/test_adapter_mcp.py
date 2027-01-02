import email.message
import json
import unittest
from http import HTTPStatus
from typing import Any

from puppetroid.adapter.mcp import Call, Tool, answer, text


class Invented(unittest.TestCase):
    def setUp(self) -> None:
        self.greeted: list[Call] = []
        self.tool = Tool(
            "greet",
            "Greet a person.",
            {"name": {"type": "string"}},
            ("name",),
            self.greet,
        )

    def greet(self, call: Call) -> dict[str, Any]:
        self.greeted.append(call)
        return text(f"Hello, {call.arguments['name']}")

    def post(self, method: str, client: str | None = "alice", **params: Any) -> Any:
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
        status, said = answer(
            client,
            email.message.Message(),
            json.dumps(body).encode(),
            "Greet people.",
            [self.tool],
        )
        return status, None if said is None else said["result"]

    def test_it_gives_the_instructions_and_lists_the_tool(self):
        _, opened = self.post("initialize", protocolVersion="2025-11-25")
        self.assertEqual(opened["instructions"], "Greet people.")
        self.assertEqual(
            self.post("tools/list"),
            (
                HTTPStatus.OK,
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
                HTTPStatus.OK,
                {"content": [{"type": "text", "text": "Hello, Bob"}], "isError": False},
            ),
        )
        self.assertEqual(self.greeted, [Call("alice", 7, {"name": "Bob"})])

    def test_a_request_of_no_client_runs_nothing(self):
        refused = self.post(
            "tools/call", client=None, name="greet", arguments={"name": "Bob"}
        )
        self.assertEqual(refused, (HTTPStatus.UNAUTHORIZED, None))
        self.assertEqual(self.greeted, [])


if __name__ == "__main__":
    unittest.main()
