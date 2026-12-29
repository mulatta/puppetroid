import hashlib
import json
import re
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode

from invented import PICTURE, TEXTS_ONLY
from test_api import NOW_MS, TOKEN, ApiCase, read_kind

from puppetroid.adapter.chat.api import OPEN_ROUTES, ROUTES
from puppetroid.adapter.chat.model import Kept, Missing, NotKept
from puppetroid.adapter.chat.status import Down, Status, Up

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[3] / "contract/public/chat-api.json").read_text()
)
SHAPES = CONTRACT["shapes"]
PARAM = re.compile(r"\{(\w+)\}")
PARTS = ("params", "query", "headers", "body")
SAMPLES = {"integer": "7", "chat_or_alias": "invented-alias", "string": "invented"}
KINDS = (*SAMPLES, {"array": "string"})
JPEG = b"\xff\xd8\xff\xe0invented"
REFUSED = (400, {"error": "invalid_request"})


def fits(value, kind, shapes=SHAPES):
    match kind:
        case "string":
            return isinstance(value, str)
        case "integer":
            return type(value) is int
        case "boolean":
            return type(value) is bool
        case "null":
            return value is None
        case str():
            return fits(value, shapes[kind], shapes)
        case {"one_of": kinds}:
            return any(fits(value, one, shapes) for one in kinds)
        case {"array": each}:
            return isinstance(value, list) and all(
                fits(one, each, shapes) for one in value
            )
        case {"map": each}:
            return isinstance(value, dict) and all(
                isinstance(name, str) and fits(one, each, shapes)
                for name, one in value.items()
            )
        case dict():
            return (
                isinstance(value, dict)
                and value.keys() == kind.keys()
                and all(fits(value[name], kind[name], shapes) for name in kind)
            )
    raise AssertionError(f"the contract names no kind {kind!r}")


def sample(route):
    return PARAM.sub(
        lambda found: SAMPLES[route["params"][found[1]]["kind"]], route["path"]
    )


def fields(*parts):
    return [
        (route, part, name, field)
        for route in CONTRACT["routes"]
        for part in parts
        for name, field in route.get(part, {}).items()
    ]


class Routes(ApiCase):
    def test_the_api_serves_the_routes_the_contract_lists(self):
        served = [(method, path, False) for method, path, _ in ROUTES] + [
            (method, path, True) for method, path, _ in OPEN_ROUTES
        ]
        reached = []
        for route in CONTRACT["routes"]:
            with self.subTest(method=route["method"], path=route["path"]):
                found = [
                    (method, path, open_)
                    for method, path, open_ in served
                    if method == route["method"] and path.fullmatch(sample(route))
                ]
                self.assertEqual(len(found), 1, found)
                self.assertEqual(found[0][2], not route["token"])
                reached += found
        self.assertCountEqual(reached, served)

    def test_each_route_without_its_token_is_refused_or_answered_as_listed(self):
        for route in CONTRACT["routes"]:
            with self.subTest(method=route["method"], path=route["path"]):
                status, _ = self.request(route["method"], sample(route), token=None)
                self.assertEqual(status == 401, route["token"])


class Fields(unittest.TestCase):
    def test_each_field_of_a_request_has_a_kind_and_says_what_it_means(self):
        for route, part, name, field in fields(*PARTS):
            with self.subTest(path=route["path"], part=part, field=name):
                self.assertIn(field["kind"], KINDS)
                self.assertTrue(field.get("description"))


class Examples(unittest.TestCase):
    def test_each_example_has_the_shape_the_contract_lists(self):
        for route in CONTRACT["routes"]:
            response = route["response"]
            examples = response.get("examples", {})
            with self.subTest(method=route["method"], path=route["path"]):
                if "example" in response:
                    self.assertTrue(fits(response["example"], response["body"]))
                self.assertEqual(examples.keys(), response.get("events", {}).keys())
                for event, example in examples.items():
                    self.assertTrue(fits(example, response["events"][event]), event)


class Answers(ApiCase):
    def setUp(self):
        super().setUp()
        self.board.post(Status(Up(NOW_MS - 60_000, True)))
        kept = Kept(hashlib.sha256(JPEG).hexdigest(), "image/jpeg", len(JPEG))
        self.files.write(kept.sha256, (JPEG,))
        self.notify(text="invented text")
        self.file_id = self.notify(files=[kept], text=PICTURE)[0].files[0].id
        self.notify(files=[NotKept(Missing.NOT_CARRIED, name="report.pdf")])
        self.notify(files=[NotKept(Missing.TOO_LARGE, "image/", 99)], text=PICTURE)
        self.notify("2003")
        self.store.set_alias("2002", "invented-alias")
        self.body = {
            "chat_id": "invented-alias",
            "text": "invented answer",
            "texts": ["invented answer"],
            "client_key": "key-1",
        }
        self.item_id = self.request("POST", "/v1/outbox", self.body)[1]["id"]
        self.paths = {
            "/v1/outbox/{id}": f"/v1/outbox/{self.item_id}",
            "/v1/files/{id}": f"/v1/files/{self.file_id}",
        }

        self.query = {"chat_id": "2002", "client_key": "key-file", "name": "a.png"}

    def path(self, route):
        path = self.paths.get(route["path"]) or sample(route)
        needed = [n for n, f in route.get("query", {}).items() if f.get("required")]
        return f"{path}?{urlencode({name: self.query[name] for name in needed})}"

    def payload(self, route, body):
        if route.get("content_type") == "file":
            return JPEG
        return json.dumps(body).encode() if body else None

    def ask(self, route, **query):
        return self.request(route["method"], f"{self.path(route)}&{urlencode(query)}")

    def send_file(self, route, **query):
        given = {name: value for name, value in query.items() if value is not None}
        path = f"{route['path']}?{urlencode(given)}"
        return self.request(route["method"], path, raw=JPEG)

    def test_each_json_answer_has_the_shape_the_contract_lists(self):
        for route in CONTRACT["routes"]:
            response = route["response"]
            if "content_type" in response:
                continue
            with self.subTest(method=route["method"], path=route["path"]):
                body = {name: self.body[name] for name in route.get("body", {})}
                connection = self.connect()
                connection.request(
                    route["method"],
                    self.path(route),
                    body=self.payload(route, body),
                    headers={"Authorization": f"Bearer {TOKEN}"},
                )
                answer = connection.getresponse()
                data = json.loads(answer.read())
                self.assertEqual(answer.status, response["status"], data)
                self.assertTrue(fits(data, response["body"]), data)
                for header in response.get("headers", []):
                    self.assertIsNotNone(answer.getheader(header), header)

    def test_the_stream_sends_the_events_the_contract_lists(self):
        (route,) = (
            route for route in CONTRACT["routes"] if route["path"] == "/v1/events"
        )
        response = route["response"]
        stream = self.stream(0)
        self.assertEqual(stream.getheader("Content-Type"), response["content_type"])
        for header in response["headers"]:
            self.assertIsNotNone(stream.getheader(header), header)
        seen = set()
        while seen != response["events"].keys():
            event, seq, data = read_kind(stream)
            with self.subTest(event=event, seq=seq):
                self.assertIn(event, response["events"])
                self.assertTrue(fits(data, response["events"][event]), data)
                self.assertEqual(data["seq"], seq)
            seen.add(event)

    def test_a_file_comes_with_its_own_type(self):
        status, mime, data = self.fetch(f"/v1/files/{self.file_id}")
        self.assertEqual((status, mime, data), (200, "image/jpeg", JPEG))

    def test_a_body_without_a_field_is_refused_when_the_field_is_required(self):
        listed = fields("body")
        self.assertTrue(listed)
        for route, _, name, field in listed:
            with self.subTest(field=name):
                body = {
                    other: self.body[other] for other in route["body"] if other != name
                }
                status, data = self.request(route["method"], route["path"], body)
                if field.get("required"):
                    self.assertEqual((status, data), REFUSED)
                else:
                    self.assertEqual(status, route["response"]["status"])

    def test_a_file_without_a_field_is_refused_when_the_field_is_required(self):
        required = [
            (route, name, field)
            for route, _, name, field in fields("query")
            if field.get("required")
        ]
        self.assertTrue(required)
        for route, name, field in required:
            with self.subTest(field=name):
                self.assertEqual(
                    self.send_file(route, **self.query | {name: None}), REFUSED
                )
                least = field["minLength"]
                self.store.set_alias("2002", "a" * least)
                given = self.query | {"client_key": f"file-{name}"}
                status, _ = self.send_file(route, **given | {name: "a" * least})
                self.assertEqual(status, route["response"]["status"])
                self.assertEqual(
                    self.send_file(route, **given | {name: "a" * (least - 1)}), REFUSED
                )

    def test_a_query_integer_that_is_no_number_is_refused(self):
        for route, _, name, field in fields("query"):
            if field["kind"] != "integer":
                continue
            with self.subTest(path=route["path"], field=name):
                self.assertEqual(self.ask(route, **{name: "x"}), REFUSED)

    def test_a_query_integer_at_its_limit_is_taken_and_one_beyond_it_is_refused(self):
        limited = [
            (route, name, field[word], step)
            for route, _, name, field in fields("query")
            for word, step in (("minimum", -1), ("maximum", 1))
            if word in field
        ]
        self.assertTrue(limited)
        for route, name, limit, step in limited:
            with self.subTest(path=route["path"], field=name, limit=limit):
                status, _ = self.ask(route, **{name: limit})
                self.assertEqual(status, route["response"]["status"])
                self.assertEqual(self.ask(route, **{name: limit + step}), REFUSED)

    def test_a_body_string_of_its_least_length_is_taken_and_a_shorter_one_is_refused(
        self,
    ):
        limited = [found for found in fields("body") if "minLength" in found[3]]
        self.assertTrue(limited)
        for route, _, name, field in limited:
            least = field["minLength"]
            self.store.set_alias("2003", "a" * least)
            with self.subTest(field=name, least=least):
                body = self.body | {"client_key": f"key-{name}"}
                status, _ = self.request(
                    route["method"], route["path"], body | {name: "a" * least}
                )
                self.assertEqual(status, route["response"]["status"])
                self.assertEqual(
                    self.request(
                        route["method"], route["path"], body | {name: "a" * (least - 1)}
                    ),
                    REFUSED,
                )

    def test_a_request_without_a_field_answers_as_with_its_default(self):
        defaulted = [found for found in fields("query") if "default" in found[3]]
        self.assertTrue(defaulted)
        for route, _, name, field in defaulted:
            default = field["default"]
            for _ in range(default + 1):
                self.notify(text="invented text")
            with self.subTest(path=route["path"], field=name):
                without = self.ask(route)
                self.assertEqual(without[0], route["response"]["status"])
                self.assertEqual(self.ask(route, **{name: default}), without)
                self.assertNotEqual(self.ask(route, **{name: default + 1}), without)
                self.assertNotEqual(self.ask(route, **{name: default - 1}), without)

    def test_each_error_has_the_status_the_contract_lists(self):
        conflict = self.body | {"text": "invented other answer"}
        asked = {
            "invalid_request": ("GET", "/v1/messages?limit=0", None, TOKEN),
            "unauthorized": ("GET", "/v1/health", None, "invented-wrong-token"),
            "chat_not_allowed": (
                "POST",
                "/v1/outbox",
                self.body | {"chat_id": "2004"},
                TOKEN,
            ),
            "not_found": ("GET", "/v1/outbox/999", None, TOKEN),
            "method_not_allowed": ("POST", "/v1/health", None, TOKEN),
            "idempotency_conflict": ("POST", "/v1/outbox", conflict, TOKEN),
            "store_replaced": ("POST", "/v1/outbox", self.body, TOKEN, "invented"),
            "too_large": (
                "POST",
                "/v1/outbox",
                self.body | {"text": "x" * 70_000},
                TOKEN,
            ),
        }
        apart = {"unavailable", "no_files", "unsupported_type"}
        self.assertEqual(asked.keys() | apart, CONTRACT["errors"].keys())
        for error, (method, path, body, token, *generation) in asked.items():
            with self.subTest(error=error):
                status, data = self.request(
                    method, path, body, token, None, *generation
                )
                self.assertEqual(status, CONTRACT["errors"][error])
                self.assertEqual(data, {"error": error})
                self.assertTrue(fits(data, "error"))
        (route,) = (r for r in CONTRACT["routes"] if r.get("content_type") == "file")
        refused = self.send_file(route, **self.query | {"name": "a.exe"})
        self.server.api = replace(self.server.api, app=TEXTS_ONLY)
        for error, answer in (
            ("unsupported_type", refused),
            ("no_files", self.send_file(route, **self.query)),
        ):
            with self.subTest(error=error):
                self.assertEqual(answer, (CONTRACT["errors"][error], {"error": error}))
        self.board.post(Status(Down(NOW_MS)))
        status, data = self.request("GET", "/healthz", token=None)
        self.assertEqual(
            (status, data),
            (CONTRACT["errors"]["unavailable"], {"error": "unavailable"}),
        )
