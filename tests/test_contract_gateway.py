import json
import unittest
from http import HTTPStatus
from pathlib import Path
from typing import Any

from test_clients import CLIENTS
from test_gateway import READ, Opened, bearer

from puppetroid import gateway
from puppetroid.adapter import MAX_REQUEST
from puppetroid.socket import MAX_RESPONSE

CONTRACT = json.loads(
    (
        Path(__file__).resolve().parents[1] / "contract/public/gateway-api.json"
    ).read_text()
)
[ROUTE] = CONTRACT["routes"]
KINDS: dict[str, type] = {
    "string": str,
    "integer": int,
    "boolean": bool,
    "object": dict,
    "null": type(None),
}


class Contract(Opened):
    def check(self, shape: str, given: dict[str, Any], whole: bool = True) -> None:
        fields = CONTRACT["shapes"][shape]
        if whole:
            self.assertLessEqual(given.keys(), fields.keys())
        for name, field in fields.items():
            self.assertTrue(name in given or not field.get("required"), (shape, given))
            if name in given:
                kind = field["kind"]
                kinds = kind["one_of"] if isinstance(kind, dict) else [kind]
                self.assertIn(type(given[name]), [KINDS[one] for one in kinds])

    async def answer(
        self, body: dict[str, Any], name: str = "alice"
    ) -> list[dict[str, Any]]:
        answer = await self.post(body, bearer(name), ROUTE["path"], ROUTE["method"])
        response = ROUTE["response"]
        self.assertEqual(
            (answer.status, answer.headers["Content-Type"]),
            (response["status"], response["content_type"]),
        )
        return answer.lines()

    async def test_each_line_has_the_shape_listed(self):
        find = {"op": "audit.find", "args": {"value": "invented"}, "id": 3}
        await self.answer(find)
        event, worked = await self.answer(find)
        [refused] = await self.answer({"op": "screen.read"}, "idler")
        [coded] = await self.answer(
            {"op": "input.key", "args": {"key": "back", "screen": "none"}}
        )
        self.check("event", event, whole=False)
        self.check("worked", worked)
        self.check("refused", refused)
        self.check("refused", coded)
        self.assertEqual((worked["ok"], refused["ok"]), (True, False))
        self.assertEqual(coded["reason"], "unknown_screen")
        for line in ROUTE["response"]["example_lines"]:
            self.check("worked" if "ok" in line else "event", line, "ok" in line)

    async def test_a_request_takes_each_field_listed(self):
        given = READ | {"id": 3, "ref": "a", "protocol": 2}
        self.assertEqual(given.keys(), ROUTE["body"].keys())
        [line] = await self.answer(given)
        self.assertEqual((line["id"], line["ok"]), (3, True))
        for name, field in ROUTE["body"].items():
            left = {key: value for key, value in given.items() if key != name}
            with self.subTest(left_out=name):
                [line] = await self.answer(left)
                self.assertEqual(line["ok"], not field.get("required"))
        for ref, taken in (("", False), ("a" * 128, True), ("a" * 129, False)):
            [line] = await self.answer(given | {"ref": ref})
            self.assertEqual(line["ok"], taken)

    async def test_each_error_comes_with_its_status(self):
        listed = {name: error["status"] for name, error in CONTRACT["errors"].items()}
        given: dict[str, dict[str, Any]] = {
            "invalid_request": {"body": b"[]"},
            "unauthorized": {"headers": {}},
            "origin_not_allowed": {"headers": bearer("alice") | {"Origin": "null"}},
            "not_found": {"path": "/v1/ops?op=screen.read"},
            "method_not_allowed": {"method": "GET", "body": b""},
            "too_large": {"body": b" " * (MAX_REQUEST + 1)},
            "unavailable": {},
        }
        self.assertEqual(given.keys(), listed.keys())
        for name, request in given.items():
            with self.subTest(error=name):
                if name == "unavailable":
                    self.gateway.unlink()
                sent: dict[str, Any] = {"body": READ} | request
                answer = await self.post(**sent)
                status, said = answer.refusal()
                self.check("error", said)
                self.assertEqual((status, said["error"]), (listed[name], name))
        self.assertEqual(
            listed, {name: status for status, name in gateway.ERRORS.items()}
        )

    async def test_the_limits_are_those_of_the_code(self):
        self.assertEqual(
            {name: limit["value"] for name, limit in CONTRACT["limits"].items()},
            {
                "body_bytes": MAX_REQUEST,
                "line_bytes": MAX_RESPONSE,
                "idle_seconds": gateway.Handler.timeout,
            },
        )

    async def test_no_other_method_and_no_hello_of_a_client_works(self):
        self.declare(alice=CLIENTS["alice"])
        for method in ("PUT", "PATCH", "OPTIONS"):
            with self.subTest(method=method):
                answer = await self.post(b"", method=method)
                self.assertEqual(answer.status, HTTPStatus.NOT_IMPLEMENTED)
        [line] = await self.answer({"op": "hello", "args": {"protocol": 2}})
        self.assertEqual(line["error"], "hello was already said")


if __name__ == "__main__":
    unittest.main()
