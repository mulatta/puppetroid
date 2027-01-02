import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import render

ITEM = {"id": 5, "reason": None}
API: dict[str, Any] = {
    "errors": {"not_found": 404},
    "shapes": {
        "item": {"id": "integer", "reason": {"one_of": ["string", "null"]}},
        "health": {
            "owner": {"connected": "boolean"},
            "failed": {"map": "integer"},
            "files": {"array": {"one_of": ["item", "null"]}},
            "items": {"array": "item"},
        },
    },
    "routes": [
        {
            "method": "GET",
            "path": "/healthz",
            "token": False,
            "response": {"status": 200, "body": {}, "example": {}},
        },
        {
            "method": "POST",
            "path": "/v1/outbox",
            "description": "Queues a reply.",
            "token": True,
            "body": {
                "chat_id": {
                    "kind": "chat_or_alias",
                    "required": True,
                    "minLength": 1,
                    "description": "The chat of the reply.",
                },
                "note": {"kind": "string"},
            },
            "response": {"status": 202, "body": "item", "example": ITEM},
        },
        {
            "method": "GET",
            "path": "/v1/outbox/{id}",
            "token": True,
            "params": {"id": {"kind": "integer", "description": "The `id` of it."}},
            "query": {
                "limit": {
                    "kind": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Keeps this many items at most.",
                }
            },
            "headers": {"Last-Event-ID": {"kind": "integer"}},
            "response": {
                "status": 200,
                "headers": ["Feed-Position", "Store-Generation"],
                "body": {
                    "items": {"array": "item"},
                    "next": {"one_of": ["string", "null"]},
                },
            },
        },
        {
            "method": "GET",
            "path": "/v1/events",
            "token": True,
            "response": {
                "status": 200,
                "content_type": "text/event-stream",
                "events": {"item": "item"},
                "examples": {"item": ITEM},
            },
        },
        {
            "method": "POST",
            "path": "/v1/outbox/files",
            "token": True,
            "content_type": "file",
            "query": {"name": {"kind": "string", "required": True}},
            "response": {"status": 202, "body": "item"},
        },
        {
            "method": "GET",
            "path": "/v1/files/{id}",
            "token": True,
            "params": {"id": {"kind": "integer"}},
            "response": {"status": 200, "content_type": "file", "body": "bytes"},
        },
    ],
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "chat": {"type": "string", "description": "a chat's chat_id"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        "after": {"type": "integer", "minimum": 0},
        "text": {"type": "string", "minLength": 1},
        "key": {"type": "string", "enum": ["home", "back"]},
        "full": {"type": "boolean", "default": False},
    },
    "additionalProperties": False,
    "required": ["chat"],
}
RING = {"id": "c7", "held_by": None}
GATEWAY: dict[str, Any] = {
    "steps": ["Send one op."],
    "outcomes": ["It ran or it did not."],
    "rules": ["Ignore what you do not know."],
    "routes": [
        {
            "method": "POST",
            "path": "/v1/ops",
            "token": True,
            "body": {"args": {"kind": "object", "description": "The arguments."}},
            "response": {
                "status": 200,
                "content_type": "application/x-ndjson",
                "lines": {"said": "Any number."},
                "example_lines": [{"said": "one"}, {"said": "two"}],
            },
        }
    ],
    "shapes": {
        "said": {"said": {"kind": "string", "description": "A word."}},
        "error": {"error": {"kind": "string", "description": "Its name."}},
    },
    "values": {},
    "errors": {"unavailable": {"status": 503, "description": "Nobody is there."}},
    "limits": {"body_bytes": {"value": 9, "description": "The longest body."}},
}
VOICE: dict[str, Any] = {
    "version": 3,
    "steps": ["Open the socket."],
    "rules": ["Ignore what you do not know."],
    "places": ["A place is a number."],
    "answers": ["An answer is one text."],
    "absence": ["One agent at a time."],
    "routes": [
        {
            "method": "PUT",
            "path": "/v1/agent",
            "body": {
                "keys": {
                    "kind": {"map": "string"},
                    "required": True,
                    "description": "The keys.",
                }
            },
            "response": {"status": 200, "body": "welcome"},
        }
    ],
    "shapes": {
        "welcome": {
            "state": {"kind": "state", "required": True, "description": "How it is."}
        },
        "error": {"error": {"kind": "string", "required": True}},
    },
    "values": {"state": {"on": "It goes on."}},
    "errors": {"busy": {"status": 409, "description": "A call is on."}},
    "limits": {"kept_calls": {"value": 100, "description": "The calls it knows."}},
}
CALLS: dict[str, Any] = {
    "steps": ["Open the stream.", "Answer the call."],
    "rules": ["Ignore a field that you do not know."],
    "revisions": ["Keep the larger pair."],
    "holds": ["A hold is yours when its key is."],
    "restart": ["The dials outlive a restart."],
    "ends": {
        "give_up": {
            "rule": "Name the key.",
            "answers": [{"answer": "`not_held`", "meaning": "You are done."}],
        },
        "meet": {
            "rule": "The first one counts:",
            "cases": [{"end": "Is on its way", "take": "Gets `ending`"}],
        },
    },
    "checks": {
        "rule": "The first row that fits gives the answer.",
        "order": [
            {"requests": "every", "when": "No token", "answer": "`unauthorized`"},
            {"requests": "`answer`", "when": "The call is over", "answer": "`ended`"},
        ],
        "notes": ["Two requests are two."],
    },
    "errors": {"ended": {"status": 409, "description": "The call is over."}},
    "values": {"held_by": {"you": "You hold it.", "another": "Another client does."}},
    "shapes": {
        "call": {
            "id": {"kind": "string", "required": True, "description": "Its name."},
            "held_by": {
                "kind": {"one_of": ["held_by", "null"]},
                "required": True,
                "description": "Who holds it.",
            },
        }
    },
    "routes": [
        {
            "method": "GET",
            "path": "/v1/calls/{id}",
            "token": True,
            "response": {"status": 200, "body": "call", "example": RING},
        },
        {
            "method": "GET",
            "path": "/v1/calls/{id}/audio",
            "token": True,
            "response": {"status": 101, "content_type": "websocket"},
        },
    ],
    "websocket": {
        "handshake": ["The service speaks no subprotocol."],
        "again": ["After 4001, stop."],
        "audio": ["A binary message is audio."],
        "messages": {
            "to_client": {
                "start": {
                    "description": "The first message.",
                    "fields": {
                        "seconds_left": {
                            "kind": "integer",
                            "required": True,
                            "minimum": 0,
                            "description": "The time left.",
                        }
                    },
                    "example": {"type": "start", "seconds_left": 178},
                }
            },
            "to_service": {
                "end": {
                    "description": "Hangs up.",
                    "fields": {},
                    "example": {"type": "end"},
                }
            },
        },
        "closes": {
            "1009": {"description": "The message was too long."},
            "4001": {"reason": "replaced", "description": "A newer one came."},
        },
    },
    "limits": {"reopen_seconds": {"value": 5, "description": "The time to return."}},
}
NO_ARGUMENTS = {"type": "object", "properties": {}, "additionalProperties": False}
CHAT_MCP: dict[str, Any] = {
    "instructions": {"read": "Read the {app} chats.", "send": " To answer, call send."},
    "needs_send": ["send"],
    "shapes": {"not_sent": {"state": "string", "messages": {"array": "item"}}},
    "answers": {
        "chats": [{"kind": "not_sent"}],
        "send": [
            {"kind": "item", "description": "The item of the text."},
            {"kind": "not_sent", "description": "Nothing was sent."},
        ],
    },
    "examples": {"item": ITEM, "not_sent": {"state": "not_sent", "messages": []}},
    "tools": [
        {
            "name": "chats",
            "description": "List the chats.",
            "inputSchema": NO_ARGUMENTS,
        },
        {"name": "send", "description": "Send a text.", "inputSchema": SCHEMA},
    ],
}
MCP: dict[str, Any] = {
    "versions": {"modern": ["2026-07-28"], "handshake": ["2024-11-05", "2025-03-26"]},
    "instructions": "Drive one Android phone.",
    "tools": [
        {"name": "info", "description": "Say the size.", "inputSchema": NO_ARGUMENTS},
        {"name": "press", "description": "Press a key.", "inputSchema": NO_ARGUMENTS},
    ],
    "answers": {
        "info": {"text": "{width} wide, {state}"},
        "press": {"text": "done. {after}", "description": "The key went down."},
    },
    "parts": {
        "width": {"kind": "integer", "description": "The width in pixels."},
        "state": {"kind": "string", "enum": ["at rest", "still changing"]},
        "after": {
            "kind": {"one_of": ["same", "shown"]},
            "description": "The screen after the write.",
        },
        "same": {"text": "Screen {name} is the same.", "description": "No change."},
        "shown": {"text": "Screen {name}:\n{rows}"},
        "name": {"kind": "string"},
        "rows": {"kind": "lines"},
    },
}
OWNER: dict[str, Any] = {
    "version": 1,
    "frames": {"start": 1, "audio": 2},
    "ops": {
        "sms.send": {
            "description": "Sends an SMS.",
            "peers": ["sms"],
            "claim": "sms",
            "turn": "none",
            "args": {"address": {"kind": "string", "audit": "private"}},
        },
        "lease.close": {
            "peers": ["screen", "client.apps"],
            "turn": "lease",
            "args": {},
        },
        "sms.read": {
            "peers": ["sms"],
            "turn": "none",
            "args": {
                "after": {
                    "kind": "object",
                    "audit": "plain",
                    "required": True,
                    "description": "The last row that the adapter holds.",
                },
                "limit": {
                    "kind": "integer",
                    "audit": "plain",
                    "minimum": 1,
                    "maximum": 1000,
                    "default": 1000,
                },
                "order": {"kind": "string", "audit": "plain", "enum": ["up", "down"]},
            },
            "result": {
                "rows": {
                    "kind": "array",
                    "required": True,
                    "description": "The rows, oldest first.",
                },
                "next": {"kind": {"one_of": ["integer", "null"]}},
            },
            "refusals": [
                {"reason": "not_connected", "description": "The link is down."},
                {"description": "The companion gave no answer."},
            ],
        },
        "sms.subscribe": {"peers": ["sms"], "turn": "none", "args": {}, "result": {}},
    },
}


ADDRESS = OWNER["ops"]["sms.send"]["args"]["address"]


def lines(*each: str) -> str:
    return "\n".join(each)


def section(page: str, heading: str) -> str:
    _, found, rest = page.partition(f"\n{heading}\n")
    if not found:
        raise AssertionError(f"the page has no heading {heading!r}")
    level = heading.split(" ", 1)[0]
    ends = [
        at
        for at in (rest.find(f"\n{'#' * n} ") for n in range(1, len(level) + 1))
        if at >= 0
    ]
    return rest[: min(ends)] if ends else rest


class ChatApi(unittest.TestCase):
    def setUp(self):
        self.page = render.chat_api(API)

    def test_the_page_names_its_contract_and_the_command_that_writes_it(self):
        self.assertIn(
            "[`contract/public/chat-api.json`](../../contract/public/chat-api.json)",
            self.page,
        )
        self.assertIn("`nix run .#reference`", self.page)

    def test_the_routes_are_listed_with_their_token_and_their_status(self):
        self.assertIn(
            lines(
                "| Route | Needs a token | Answers |",
                "| --- | --- | --- |",
                "| [`GET /healthz`](#get-healthz) | no | 200 |",
                "| [`POST /v1/outbox`](#post-v1outbox) | yes | 202 |",
                "| [`GET /v1/outbox/{id}`](#get-v1outboxid) | yes | 200 |",
            ),
            self.page,
        )

    def test_a_route_heading_keeps_a_path_that_ends_in_braces_in_code_font(self):
        self.assertIn("\n### `GET /v1/outbox/{id}`\n", self.page)

    def test_a_route_says_what_it_does_and_whether_it_needs_a_token(self):
        open_route = section(self.page, "### `GET /healthz`")
        self.assertIn("The request needs no token.", open_route)
        closed = section(self.page, "### `POST /v1/outbox`")
        self.assertIn("Queues a reply.", closed)
        self.assertIn("The request needs `Authorization: Bearer <token>`.", closed)

    def test_a_route_lists_each_field_of_its_request_and_where_it_goes(self):
        self.assertIn(
            lines(
                "| Field | In | Kind | Required | Limits | Description |",
                "| --- | --- | --- | --- | --- | --- |",
                "| `id` | path | `integer` | yes |  | The `id` of it. |",
                "| `limit` | query | `integer` | no | from 1 to 500, 50 by default"
                " | Keeps this many items at most. |",
                "| `Last-Event-ID` | header | `integer` | no |  |  |",
            ),
            section(self.page, "### `GET /v1/outbox/{id}`"),
        )
        self.assertNotIn("| Field |", section(self.page, "### `GET /healthz`"))

    def test_a_field_of_a_body_is_required_when_the_contract_says_so(self):
        self.assertIn(
            lines(
                "| `chat_id` | body | `chat_or_alias` | yes | at least 1 character"
                " | The chat of the reply. |",
                "| `note` | body | `string` | no |  |  |",
            ),
            section(self.page, "### `POST /v1/outbox`"),
        )

    def test_a_word_of_a_field_that_the_generator_does_not_render_fails(self):
        route = {
            "method": "GET",
            "path": "/v1/chats",
            "token": True,
            "query": {"limit": {"kind": "integer", "least": 1}},
            "response": {"status": 200, "body": {}},
        }
        with self.assertRaisesRegex(ValueError, "least.*GET /v1/chats limit"):
            render.chat_api(API | {"routes": [route]})

    def test_an_answer_of_a_named_shape_links_to_it_and_shows_its_example(self):
        self.assertIn(
            lines(
                "Answers 202 with [`item`](#shape-item).",
                "",
                "For example:",
                "",
                "```json",
                "{",
                '  "id": 5,',
                '  "reason": null',
                "}",
                "```",
            ),
            section(self.page, "### `POST /v1/outbox`"),
        )

    def test_an_answer_of_unnamed_fields_lists_them_and_its_headers(self):
        route = section(self.page, "### `GET /v1/outbox/{id}`")
        self.assertIn(
            lines(
                "Answers 200 with a JSON object of these fields:",
                "",
                "| Field | Kind |",
                "| --- | --- |",
                "| `items` | list of [`item`](#shape-item) |",
                "| `next` | `string` or `null` |",
                "",
                "The answer carries the headers `Feed-Position` and `Store-Generation`.",
            ),
            route,
        )
        self.assertIn(
            "Answers 200 with a JSON object that has no fields.",
            section(self.page, "### `GET /healthz`"),
        )

    def test_a_stream_lists_its_events_with_the_data_of_each(self):
        route = section(self.page, "### `GET /v1/events`")
        self.assertIn(
            lines(
                "Answers 200 with server-sent events, as `text/event-stream`:",
                "",
                "| Event | `data` |",
                "| --- | --- |",
                "| `item` | [`item`](#shape-item) |",
                "",
                "The `data` of the event `item`, for example:",
                "",
                "```json",
            ),
            route,
        )

    def test_a_file_route_answers_bytes(self):
        self.assertIn(
            "Answers 200 with the bytes of a file, under the file's own content type.",
            section(self.page, "### `GET /v1/files/{id}`"),
        )

    def test_a_route_that_takes_a_file_says_so_beside_its_fields(self):
        shown = section(self.page, "### `POST /v1/outbox/files`")
        self.assertIn("The body of the request is the bytes of a file.", shown)
        self.assertIn("| `name` | query | `string` | yes |  |  |", shown)
        path = render.openapi(API)["paths"]["/v1/outbox/files"]
        self.assertEqual(
            path["post"]["requestBody"], {"required": True, "content": {"*/*": {}}}
        )

    def test_a_shape_lists_its_fields_and_those_of_the_objects_inside_it(self):
        self.assertEqual(
            section(self.page, "### Shape `health`").strip(),
            lines(
                "| Field | Kind |",
                "| --- | --- |",
                "| `owner` | object |",
                "| `owner.connected` | `boolean` |",
                "| `failed` | object with any names, whose values are each `integer` |",
                "| `files` | list whose entries are each [`item`](#shape-item) or `null` |",
                "| `items` | list of [`item`](#shape-item) |",
            ),
        )

    def test_each_error_is_listed_with_its_status(self):
        self.assertIn(
            lines("| Error | Status |", "| --- | --- |", "| `not_found` | 404 |"),
            section(self.page, "## Errors"),
        )

    def test_a_kind_that_is_no_shape_fails(self):
        broken = API | {"shapes": {"item": {"id": "number"}}}
        with self.assertRaisesRegex(ValueError, "number"):
            render.chat_api(broken)

    def test_an_object_inside_a_list_fails_for_want_of_a_name(self):
        broken = API | {"shapes": {"item": {"rows": {"array": {"id": "integer"}}}}}
        with self.assertRaisesRegex(ValueError, "rows"):
            render.chat_api(broken)

    def test_a_content_type_the_generator_does_not_know_fails(self):
        route = {
            "method": "GET",
            "path": "/v1/page",
            "token": True,
            "response": {"status": 200, "content_type": "text/html"},
        }
        with self.assertRaisesRegex(ValueError, "text/html"):
            render.chat_api(API | {"routes": [route]})
        route |= {"content_type": "text/html", "response": {"status": 200, "body": {}}}
        with self.assertRaisesRegex(ValueError, "text/html"):
            render.chat_api(API | {"routes": [route]})


class CallsApi(unittest.TestCase):
    def setUp(self):
        self.page = render.calls_api(CALLS)

    def test_the_steps_are_numbered_and_the_rules_are_listed(self):
        self.assertIn(
            lines("1. Open the stream.", "2. Answer the call."),
            section(self.page, "## What a client does"),
        )
        self.assertIn(
            "- Ignore a field that you do not know.",
            section(self.page, "## How the API may grow"),
        )

    def test_the_order_the_holds_and_the_restart_have_a_section_each(self):
        for heading, sentence in (
            ("## Revisions", "- Keep the larger pair."),
            ("## Holds and keys", "- A hold is yours when its key is."),
            ("## What outlives a restart", "- The dials outlive a restart."),
        ):
            with self.subTest(heading=heading):
                self.assertIn(sentence, section(self.page, heading))

    def test_the_checks_are_one_numbered_table_with_its_notes(self):
        self.assertIn(
            lines(
                "The first row that fits gives the answer.",
                "",
                "|  | Requests | When | Answer |",
                "| --- | --- | --- | --- |",
                "| 1 | every | No token | `unauthorized` |",
                "| 2 | `answer` | The call is over | `ended` |",
                "",
                "- Two requests are two.",
            ),
            section(self.page, "## The order of the checks"),
        )

    def test_a_word_of_a_check_that_the_generator_does_not_know_fails(self):
        row = {"requests": "every", "when": "No token", "answer": "x", "status": 401}
        checks = CALLS["checks"] | {"order": [row]}
        with self.assertRaisesRegex(ValueError, "status"):
            render.calls_api(CALLS | {"checks": checks})

    def test_the_ends_have_a_table_for_each_question(self):
        self.assertIn(
            lines(
                "Name the key.",
                "",
                "| Answer | What it says |",
                "| --- | --- |",
                "| `not_held` | You are done. |",
            ),
            section(self.page, "### To give up a request"),
        )
        self.assertIn(
            lines(
                "The first one counts:",
                "",
                "| The `end` | An `answer` or a take |",
                "| --- | --- |",
                "| Is on its way | Gets `ending` |",
            ),
            section(self.page, "### When a take and an end meet"),
        )

    def test_a_message_without_an_example_shows_its_fields_alone(self):
        start = CALLS["websocket"]["messages"]["to_client"]["start"]
        bare = {name: said for name, said in start.items() if name != "example"}
        messages = CALLS["websocket"]["messages"] | {"to_client": {"start": bare}}
        websocket = CALLS["websocket"] | {"messages": messages}
        page = render.calls_api(CALLS | {"websocket": websocket})
        shown = section(page, "#### Message `start` to the client")
        self.assertIn("| `seconds_left` | `integer` | yes |", shown)
        self.assertNotIn("```", shown)

    def test_a_route_that_upgrades_links_to_the_websocket(self):
        self.assertIn(
            "Answers 101 with [the WebSocket](#the-websocket).",
            section(self.page, "### `GET /v1/calls/{id}/audio`"),
        )

    def test_a_field_of_a_shape_links_to_its_values_and_says_what_it_means(self):
        self.assertIn(
            lines(
                "| Field | Kind | Always | Limits | Description |",
                "| --- | --- | --- | --- | --- |",
                "| `id` | `string` | yes |  | Its name. |",
                "| `held_by` | [`held_by`](#values-of-held_by) or `null` | yes |  |"
                " Who holds it. |",
            ),
            section(self.page, "### Shape `call`"),
        )
        self.assertIn(
            lines(
                "| Value | Meaning |",
                "| --- | --- |",
                "| `you` | You hold it. |",
                "| `another` | Another client does. |",
            ),
            section(self.page, "### Values of `held_by`"),
        )

    def test_a_message_has_its_fields_and_an_example(self):
        self.assertEqual(
            section(self.page, "#### Message `start` to the client").strip(),
            lines(
                "The first message.",
                "",
                "| Field | Kind | Always | Limits | Description |",
                "| --- | --- | --- | --- | --- |",
                "| `seconds_left` | `integer` | yes | at least 0 | The time left. |",
                "",
                "```json",
                "{",
                '  "type": "start",',
                '  "seconds_left": 178',
                "}",
                "```",
            ),
        )
        self.assertEqual(
            section(self.page, "#### Message `end` to the service").strip(),
            lines("Hangs up.", "", "```json", "{", '  "type": "end"', "}", "```"),
        )

    def test_the_rules_of_the_websocket_are_listed(self):
        self.assertIn(
            "- The service speaks no subprotocol.",
            section(self.page, "## The WebSocket"),
        )
        self.assertIn(
            "- After 4001, stop.", section(self.page, "### When to open it again")
        )
        self.assertIn("- A binary message is audio.", section(self.page, "### Audio"))

    def test_a_close_code_has_its_reason_when_it_has_a_fixed_one(self):
        self.assertIn(
            lines(
                "| 1009 |  | The message was too long. |",
                "| 4001 | `replaced` | A newer one came. |",
            ),
            section(self.page, "### Close codes"),
        )

    def test_a_failure_may_come_without_a_body_of_the_api(self):
        for page, body in (
            (self.page, "an object of [the shape `error`](#shape-error)"),
            (render.chat_api(API), '`{"error": "<name>"}`'),
        ):
            self.assertIn(
                f"A request that fails has a status of 400 or more. Its body is {body}"
                " with one of these errors. A malformed request and other failures of"
                " HTTP itself can have another status and no such body.",
                section(page, "## Errors"),
            )

    def test_an_error_and_a_limit_say_what_they_mean(self):
        self.assertIn(
            "| `ended` | 409 | The call is over. |", section(self.page, "## Errors")
        )
        self.assertIn(
            "| `reopen_seconds` | 5 | The time to return. |",
            section(self.page, "## Limits"),
        )

    def test_a_word_or_a_kind_that_the_generator_does_not_render_fails(self):
        websocket = CALLS["websocket"]
        for broken, named in (
            ({"shapes": {"call": {"id": {"kind": "number"}}}}, "number"),
            ({"shapes": {"call": {"id": {"kind": "string", "most": 1}}}}, "most"),
            (
                {"websocket": websocket | {"closes": {"1009": {"then": "x"}}}},
                "then.*1009",
            ),
            (
                {"errors": {"busy": {"status": 409, "description": "", "retry": 1}}},
                "retry.*busy",
            ),
            (
                {"limits": {"ahead": {"value": 5, "description": "", "most": 9}}},
                "most.*ahead",
            ),
        ):
            with self.subTest(named=named), self.assertRaisesRegex(ValueError, named):
                render.calls_api(CALLS | broken)


class GatewayApi(unittest.TestCase):
    def setUp(self):
        self.page = render.gateway_api(GATEWAY)

    def test_each_group_of_sentences_has_a_section(self):
        for heading, sentence in (
            ("## What a client does", "1. Send one op."),
            ("## What became of an op", "- It ran or it did not."),
            ("## How the API may grow", "- Ignore what you do not know."),
        ):
            with self.subTest(heading=heading):
                self.assertIn(sentence, section(self.page, heading))

    def test_an_answer_of_lines_lists_each_line_and_shows_them_as_they_come(self):
        self.assertIn(
            lines(
                "Answers 200 with a JSON object on each line, as"
                " `application/x-ndjson`:",
                "",
                "| Line | When |",
                "| --- | --- |",
                "| [`said`](#shape-said) | Any number. |",
                "",
                "For example:",
                "",
                "```json",
                '{"said": "one"}',
                '{"said": "two"}',
                "```",
            ),
            section(self.page, "### `POST /v1/ops`"),
        )

    def test_an_error_and_a_limit_say_what_they_mean(self):
        for heading, line in (
            ("## Errors", "| `unavailable` | 503 | Nobody is there. |"),
            ("## Limits", "| `body_bytes` | 9 | The longest body. |"),
        ):
            with self.subTest(heading=heading):
                self.assertIn(line, section(self.page, heading))


class VoiceApi(unittest.TestCase):
    def setUp(self):
        self.page = render.voice_api(VOICE)

    def test_the_page_names_its_contract_and_the_version_of_the_api(self):
        self.assertIn("(../../contract/public/voice-api.json)", self.page)
        self.assertIn("This page is version 3 of the API.", self.page)

    def test_each_group_of_rules_has_a_section(self):
        for heading, sentence in (
            ("## What an agent does", "1. Open the socket."),
            ("## How the API may grow", "- Ignore what you do not know."),
            ("## Places", "- A place is a number."),
            ("## Answers", "- An answer is one text."),
            ("## Who is there", "- One agent at a time."),
        ):
            with self.subTest(heading=heading):
                self.assertIn(sentence, section(self.page, heading))

    def test_an_api_without_tokens_says_nothing_of_them(self):
        self.assertIn(
            lines(
                "| Route | Answers |",
                "| --- | --- |",
                "| [`PUT /v1/agent`](#put-v1agent) | 200 |",
            ),
            section(self.page, "## Routes"),
        )
        self.assertNotIn("oken", self.page)

    def test_a_route_a_shape_a_value_an_error_and_a_limit_say_what_they_mean(self):
        for heading, line in (
            (
                "### `PUT /v1/agent`",
                (
                    "| `keys` | body | object with any names, whose values are each"
                    " `string` | yes |  | The keys. |"
                ),
            ),
            (
                "### Shape `welcome`",
                "| `state` | [`state`](#values-of-state) | yes |  | How it is. |",
            ),
            ("### Values of `state`", "| `on` | It goes on. |"),
            ("## Errors", "| `busy` | 409 | A call is on. |"),
            ("## Limits", "| `kept_calls` | 100 | The calls it knows. |"),
        ):
            with self.subTest(heading=heading):
                self.assertIn(line, section(self.page, heading))


class Tools(unittest.TestCase):
    def test_a_tool_lists_each_argument_with_its_type_and_its_limits(self):
        self.assertIn(
            lines(
                "Send a text.",
                "",
                "| Argument | Type | Required | Limits | Description |",
                "| --- | --- | --- | --- | --- |",
                "| `chat` | string | yes |  | a chat's chat_id |",
                "| `limit` | integer | no | from 1 to 200, 50 by default |  |",
                "| `after` | integer | no | at least 0 |  |",
                "| `text` | string | no | at least 1 character |  |",
                "| `key` | string | no | one of `home`, `back` |  |",
                "| `full` | boolean | no | false by default |  |",
            ),
            section(render.chat_mcp(CHAT_MCP, API), "### `send`"),
        )

    def test_a_tool_without_arguments_says_so(self):
        self.assertIn(
            lines("Say the size.", "", "It takes no arguments."),
            section(render.mcp(MCP), "### `info`"),
        )

    def test_a_schema_keyword_the_generator_does_not_render_fails(self):
        schema = SCHEMA | {"properties": {"chat": {"type": "string", "pattern": "x"}}}
        tool = {"name": "send", "description": "Send.", "inputSchema": schema}
        with self.assertRaisesRegex(ValueError, "pattern"):
            render.mcp(MCP | {"tools": [tool]})

    def test_a_schema_that_takes_unlisted_arguments_fails(self):
        tool = {
            "name": "send",
            "description": "Send.",
            "inputSchema": {"type": "object"},
        }
        with self.assertRaisesRegex(ValueError, "send"):
            render.mcp(MCP | {"tools": [tool]})


class ChatMcp(unittest.TestCase):
    def setUp(self):
        self.page = render.chat_mcp(CHAT_MCP, API)

    def test_the_instructions_of_both_kinds_of_client_are_quoted(self):
        instructions = section(self.page, "## Instructions")
        self.assertIn("> Read the {app} chats.", instructions)
        self.assertIn("> To answer, call send.", instructions)

    def test_a_tool_that_needs_the_right_to_send_says_so(self):
        offered = "Only a client that may send is offered this tool."
        self.assertIn(offered, section(self.page, "### `send`"))
        self.assertNotIn(offered, section(self.page, "### `chats`"))

    def test_a_tool_links_each_shape_of_its_answer_and_says_what_it_means(self):
        self.assertIn(
            lines(
                "An answer has one of these shapes:",
                "",
                "| Shape | The answer |",
                "| --- | --- |",
                "| [`item`](chat-api.md#shape-item) | The item of the text. |",
                "| [`not_sent`](#shape-not_sent) | Nothing was sent. |",
            ),
            section(self.page, "### `send`"),
        )
        self.assertIn(
            lines(
                "An answer has this shape:",
                "",
                "| Shape | The answer |",
                "| --- | --- |",
                "| [`not_sent`](#shape-not_sent) |  |",
            ),
            section(self.page, "### `chats`"),
        )

    def test_a_tool_shows_an_example_of_each_shape_of_its_answer(self):
        tool = section(self.page, "### `send`")
        self.assertIn(
            lines("An answer of the shape `item`:", "", "```json", "{", '  "id": 5,'),
            tool,
        )
        self.assertIn("An answer of the shape `not_sent`:", tool)

    def test_a_shape_of_this_contract_is_listed_with_links_to_the_api(self):
        self.assertEqual(
            section(self.page, "### Shape `not_sent`").strip(),
            lines(
                "| Field | Kind |",
                "| --- | --- |",
                "| `state` | `string` |",
                "| `messages` | list of [`item`](chat-api.md#shape-item) |",
            ),
        )

    def test_a_shape_that_neither_contract_holds_fails(self):
        broken = CHAT_MCP | {"answers": {"chats": [{"kind": "unheard"}]}}
        with self.assertRaisesRegex(ValueError, "unheard"):
            render.chat_mcp(broken, API)

    def test_a_word_of_an_answer_that_the_generator_does_not_render_fails(self):
        answer = {"kind": "item", "when": "always"}
        broken = CHAT_MCP | {"answers": {"chats": [answer]}}
        with self.assertRaisesRegex(ValueError, "when.*an answer of chats"):
            render.chat_mcp(broken, API)


class Mcp(unittest.TestCase):
    def setUp(self):
        self.page = render.mcp(MCP)

    def test_the_versions_are_listed_by_how_a_client_opens(self):
        versions = section(self.page, "## Protocol versions")
        self.assertIn("| `modern` | `2026-07-28` |", versions)
        self.assertIn("| `handshake` | `2024-11-05`, `2025-03-26` |", versions)

    def test_a_kind_of_version_without_an_explanation_fails(self):
        with self.assertRaisesRegex(ValueError, "streamed"):
            render.mcp(MCP | {"versions": {"streamed": ["2030-01-01"]}})

    def test_the_instructions_are_quoted(self):
        self.assertIn(
            "> Drive one Android phone.", section(self.page, "## Instructions")
        )

    def test_a_tool_shows_the_text_of_its_answer(self):
        self.assertIn(
            lines(
                "A call that worked answers this text, with the"
                " [parts](#answers) in braces:",
                "",
                "```text",
                "{width} wide, {state}",
                "```",
            ),
            section(self.page, "### `info`"),
        )
        self.assertIn(
            lines("```text", "done. {after}", "```", "", "The key went down."),
            section(self.page, "### `press`"),
        )

    def test_a_part_of_an_answer_says_what_it_is_and_which_values_it_takes(self):
        self.assertIn(
            lines(
                "| Part | Kind | Limits | Description |",
                "| --- | --- | --- | --- |",
                "| `width` | `integer` |  | The width in pixels. |",
                "| `state` | `string` | one of `at rest`, `still changing` |  |",
                "| `after` | [`same`](#part-same) or [`shown`](#part-shown) |"
                "  | The screen after the write. |",
                "| `name` | `string` |  |  |",
                "| `rows` | `lines` |  |  |",
            ),
            section(self.page, "## Answers"),
        )

    def test_a_part_that_is_a_text_of_other_parts_shows_that_text(self):
        self.assertEqual(
            section(self.page, "### Part `same`").strip(),
            lines("```text", "Screen {name} is the same.", "```", "", "No change."),
        )
        self.assertEqual(
            section(self.page, "### Part `shown`").strip(),
            lines("```text", "Screen {name}:", "{rows}", "```"),
        )

    def test_each_kind_of_part_is_explained(self):
        answers = section(self.page, "## Answers")
        for kind in ("string", "integer", "lines"):
            with self.subTest(kind=kind):
                self.assertRegex(answers, rf"\| `{kind}` \| \w")

    def test_a_tool_without_an_answer_fails(self):
        with self.assertRaisesRegex(ValueError, "no answer of press"):
            render.mcp(MCP | {"answers": {"info": MCP["answers"]["info"]}})

    def test_a_text_that_names_a_part_the_contract_does_not_hold_fails(self):
        for where in ("answers", "parts"):
            broken = MCP | {where: MCP[where] | {"info": {"text": "{depth} deep"}}}
            with self.subTest(where=where), self.assertRaisesRegex(ValueError, "depth"):
                render.mcp(broken)

    def test_a_part_that_is_one_of_parts_without_a_text_fails(self):
        after = {"kind": {"one_of": ["same", "width"]}}
        with self.assertRaisesRegex(ValueError, "width"):
            render.mcp(MCP | {"parts": MCP["parts"] | {"after": after}})

    def test_a_kind_or_a_word_of_a_part_that_the_generator_does_not_know_fails(self):
        for part, said in (
            ({"kind": "number"}, "number"),
            ({"kind": "string", "pattern": "a"}, "pattern"),
            ({"text": "x", "enum": ["x"]}, "enum"),
        ):
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, said):
                render.mcp(MCP | {"parts": MCP["parts"] | {"name": part}})


class Owner(unittest.TestCase):
    def setUp(self):
        self.page = render.owner(OWNER)

    def test_the_page_names_the_protocol_version(self):
        self.assertIn("The protocol version is 1.", self.page)

    def test_the_ops_are_listed_with_peers_claim_and_turn(self):
        self.assertIn(
            lines(
                "| Op | Peers | Claim | Turn |",
                "| --- | --- | --- | --- |",
                "| [`sms.send`](#smssend) | `sms` | `sms` | `none` |",
                "| [`lease.close`](#leaseclose) | `screen`, `client.apps` |  | `lease` |",
                "| [`sms.read`](#smsread) | `sms` |  | `none` |",
                "| [`sms.subscribe`](#smssubscribe) | `sms` |  | `none` |",
            ),
            section(self.page, "## Ops"),
        )

    def test_an_op_says_what_it_does_and_lists_its_arguments(self):
        self.assertEqual(
            section(self.page, "### `sms.send`").strip(),
            lines(
                "Sends an SMS.",
                "",
                "- Peers: `sms`",
                "- Claim: `sms`",
                "- Turn: `none`",
                "",
                "| Argument | Kind | Required | Limits | Audit | Description |",
                "| --- | --- | --- | --- | --- | --- |",
                "| `address` | `string` | no |  | `private` |  |",
            ),
        )

    def test_an_argument_says_what_it_means_and_which_values_it_takes(self):
        self.assertIn(
            lines(
                "| Argument | Kind | Required | Limits | Audit | Description |",
                "| --- | --- | --- | --- | --- | --- |",
                "| `after` | `object` | yes |  | `plain` |"
                " The last row that the adapter holds. |",
                "| `limit` | `integer` | no | from 1 to 1000, 1000 by default |"
                " `plain` |  |",
                "| `order` | `string` | no | one of `up`, `down` | `plain` |  |",
            ),
            section(self.page, "### `sms.read`"),
        )

    def test_an_op_lists_the_fields_of_its_result(self):
        self.assertIn(
            lines(
                "The result is a JSON object of these fields:",
                "",
                "| Field | Kind | Always | Limits | Description |",
                "| --- | --- | --- | --- | --- |",
                "| `rows` | `array` | yes |  | The rows, oldest first. |",
                "| `next` | `integer` or `null` | no |  |  |",
            ),
            section(self.page, "### `sms.read`"),
        )

    def test_a_result_without_fields_says_so(self):
        self.assertIn("The result is `{}`.", section(self.page, "### `sms.subscribe`"))

    def test_an_op_lists_the_refusals_of_its_own_with_their_reasons(self):
        self.assertIn(
            lines(
                "The owner refuses the request with an error in these cases of"
                " its own:",
                "",
                "| `reason` | When |",
                "| --- | --- |",
                "| `not_connected` | The link is down. |",
                "| none | The companion gave no answer. |",
            ),
            section(self.page, "### `sms.read`"),
        )

    def test_an_op_that_names_no_result_and_no_refusal_lists_neither(self):
        op = section(self.page, "### `sms.send`")
        self.assertNotIn("The result", op)
        self.assertNotIn("refuses", op)

    def test_the_page_says_how_the_owner_answers_and_refuses(self):
        answers = section(self.page, "## Answers")
        self.assertIn('`{"id", "ok": true, "result"}`', answers)
        self.assertIn('`{"id", "ok": false, "error"}`', answers)
        self.assertIn("`reason`", answers)

    def test_an_op_without_a_description_a_claim_or_arguments_says_so(self):
        self.assertEqual(
            section(self.page, "### `lease.close`").strip(),
            lines(
                "- Peers: `screen`, `client.apps`",
                "- Claim: none",
                "- Turn: `lease`",
                "",
                "It takes no arguments.",
            ),
        )

    def test_each_word_of_the_contract_is_explained(self):
        self.assertIn("| `client.apps` |", section(self.page, "## Peers"))
        self.assertIn("| `sms` |", section(self.page, "## Claims"))
        self.assertIn("| `lease or seen` |", section(self.page, "## The write turn"))
        self.assertIn("| `selector` |", section(self.page, "## Kinds"))
        self.assertIn("| `null` |", section(self.page, "## Kinds"))
        self.assertIn("| `private` |", section(self.page, "## Audit rules"))

    def test_a_word_that_the_generator_does_not_explain_or_render_fails(self):
        op = OWNER["ops"]["sms.send"]
        for change, word in (
            ({"peers": ["guest"]}, "guest"),
            ({"claim": "screen"}, "screen"),
            ({"turn": "borrows"}, "borrows"),
            ({"args": {"address": {"kind": "number", "audit": "plain"}}}, "number"),
            ({"args": {"address": {"kind": "string", "audit": "unheard"}}}, "unheard"),
            ({"result": {"rows": {"kind": "list"}}}, "list"),
            ({"result": {"rows": {"kind": {"either": ["array"]}}}}, "either"),
            ({"result": {"rows": {"kind": "array", "audit": "plain"}}}, "audit"),
            ({"result": {"rows": {"kind": "array", "pattern": "x"}}}, "pattern"),
            ({"args": {"address": ADDRESS | {"maxLength": 5}}}, "maxLength"),
            ({"refusals": [{"description": "Busy.", "status": 5}]}, "status"),
            ({"answers": {}}, "answers"),
        ):
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, word):
                render.owner(OWNER | {"ops": {"sms.send": op | change}})

    def test_the_frames_are_listed_with_their_bytes(self):
        self.assertIn(
            lines(
                "| Frame | Byte |",
                "| --- | --- |",
                "| `start` | 1 |",
                "| `audio` | 2 |",
            ),
            section(self.page, "## Frames"),
        )


class OpenApi(unittest.TestCase):
    def setUp(self):
        self.document = render.openapi(API)
        self.paths = self.document["paths"]

    def test_a_route_is_an_operation_that_says_whether_it_needs_a_token(self):
        closed = self.paths["/v1/outbox"]["post"]
        self.assertEqual(closed["description"], "Queues a reply.")
        self.assertEqual(closed["security"], [{"token": []}])
        self.assertEqual(self.paths["/healthz"]["get"]["security"], [])
        self.assertEqual(
            self.document["components"]["securitySchemes"]["token"],
            {"type": "http", "scheme": "bearer"},
        )

    def test_a_field_of_a_request_is_a_parameter_or_a_property_of_the_body(self):
        self.assertEqual(
            self.paths["/v1/outbox/{id}"]["get"]["parameters"],
            [
                {
                    "name": "id",
                    "in": "path",
                    "description": "The `id` of it.",
                    "required": True,
                    "schema": {"type": "integer"},
                },
                {
                    "name": "limit",
                    "in": "query",
                    "description": "Keeps this many items at most.",
                    "schema": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                        "default": 50,
                    },
                },
                {
                    "name": "Last-Event-ID",
                    "in": "header",
                    "schema": {"type": "integer"},
                },
            ],
        )
        self.assertEqual(
            self.paths["/v1/outbox"]["post"]["requestBody"],
            {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "chat_id": {
                                    "type": "string",
                                    "minLength": 1,
                                    "description": "The chat of the reply.",
                                },
                                "note": {"type": "string"},
                            },
                            "required": ["chat_id"],
                            "additionalProperties": False,
                        }
                    }
                },
            },
        )

    def test_an_answer_refers_to_its_shape_and_carries_its_example_and_headers(self):
        self.assertEqual(
            self.paths["/v1/outbox"]["post"]["responses"]["202"]["content"],
            {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/item"},
                    "example": ITEM,
                }
            },
        )
        self.assertEqual(
            self.paths["/v1/outbox/{id}"]["get"]["responses"]["200"]["headers"],
            {
                "Feed-Position": {"schema": {"type": "string"}},
                "Store-Generation": {"schema": {"type": "string"}},
            },
        )

    def test_a_shape_is_a_schema_that_takes_no_other_field(self):
        schemas = self.document["components"]["schemas"]
        self.assertEqual(
            schemas["item"],
            {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "reason": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                },
                "required": ["id", "reason"],
                "additionalProperties": False,
            },
        )
        health = schemas["health"]["properties"]
        self.assertEqual(
            health["failed"],
            {"type": "object", "additionalProperties": {"type": "integer"}},
        )
        self.assertEqual(
            health["items"],
            {"type": "array", "items": {"$ref": "#/components/schemas/item"}},
        )
        self.assertEqual(
            health["owner"]["properties"], {"connected": {"type": "boolean"}}
        )

    def test_a_stream_names_the_data_of_each_event_and_a_file_is_any_type(self):
        stream = self.paths["/v1/events"]["get"]["responses"]["200"]["content"]
        self.assertEqual(
            stream["text/event-stream"]["x-events"],
            {"item": {"$ref": "#/components/schemas/item"}},
        )
        self.assertEqual(
            self.paths["/v1/files/{id}"]["get"]["responses"]["200"]["content"],
            {"*/*": {}},
        )

    def test_every_route_may_answer_one_of_the_errors(self):
        for methods in self.paths.values():
            for operation in methods.values():
                self.assertEqual(
                    operation["responses"]["default"],
                    {"$ref": "#/components/responses/error"},
                )
        error = self.document["components"]["responses"]["error"]
        self.assertIn("`not_found` (404)", error["description"])
        self.assertEqual(
            error["content"]["application/json"]["schema"]["properties"]["error"],
            {"type": "string", "enum": ["not_found"]},
        )

    def test_a_kind_that_is_no_shape_fails(self):
        with self.assertRaisesRegex(ValueError, "number"):
            render.openapi(API | {"shapes": {"item": {"id": "number"}}})

    def test_the_command_prints_the_document_of_a_repository(self):
        with tempfile.TemporaryDirectory() as root:
            contracts = Path(root, "contract", "public")
            contracts.mkdir(parents=True)
            (contracts / "chat-api.json").write_text(json.dumps(API))
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                render.main(["openapi", root])
        self.assertEqual(json.loads(printed.getvalue()), self.document)


class Pages(unittest.TestCase):
    def test_an_anchor_is_the_one_that_github_gives_the_heading(self):
        self.assertEqual(render.slug("`GET /v1/outbox/{id}`"), "get-v1outboxid")
        self.assertEqual(render.slug("Shape `health`"), "shape-health")

    def test_two_headings_with_one_anchor_fail(self):
        twice = MCP | {"tools": MCP["tools"] * 2}
        with self.assertRaisesRegex(ValueError, "info"):
            render.mcp(twice)

    def test_the_pages_come_from_the_public_contracts_of_a_repository(self):
        with tempfile.TemporaryDirectory() as root:
            contracts = Path(root, "contract", "public")
            contracts.mkdir(parents=True)
            for name, contract in (
                ("calls-api", CALLS),
                ("chat-api", API),
                ("chat-mcp", CHAT_MCP),
                ("gateway-api", GATEWAY),
                ("mcp", MCP),
                ("owner", OWNER),
                ("voice-api", VOICE),
            ):
                (contracts / f"{name}.json").write_text(json.dumps(contract))
            out = Path(root, "out")
            render.main(["pages", root, str(out)])
            written = {page.name: page.read_text() for page in out.iterdir()}
        self.assertEqual(
            written,
            {
                "calls-api.md": render.calls_api(CALLS),
                "chat-api.md": render.chat_api(API),
                "chat-mcp.md": render.chat_mcp(CHAT_MCP, API),
                "gateway-api.md": render.gateway_api(GATEWAY),
                "mcp.md": render.mcp(MCP),
                "owner.md": render.owner(OWNER),
                "voice-api.md": render.voice_api(VOICE),
            },
        )


if __name__ == "__main__":
    unittest.main()
