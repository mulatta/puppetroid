import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

CONTRACTS = "contract/public"
REFERENCE = "docs/reference"
REGENERATE = "nix run .#reference"

type Contract = dict[str, Any]
type Kind = Any
type Link = Callable[[str], str]

KINDS = {
    "string": "a JSON string",
    "integer": "a JSON integer",
    "boolean": "a JSON boolean",
    "null": "the JSON null",
    "chat_or_alias": "a string that names a chat by its chat ID or its alias",
    "object": "a JSON object",
}
CHAT_KINDS = {name: says for name, says in KINDS.items() if name != "object"}
CALL_KINDS = ("string", "integer", "null")
VOICE_KINDS = ("string", "integer", "boolean", "null")
GATEWAY_KINDS = ("string", "integer", "boolean", "null", "object")
SIDES = {"to_client": "to the client", "to_service": "to the service"}
MESSAGE_WORDS = {"description", "fields", "example"}
CLOSE_WORDS = {"reason", "description"}
ERROR_WORDS = {"status", "description"}
LIMIT_WORDS = {"value", "description"}
CHECK_WORDS = {"requests", "when", "answer"}
GIVE_UP_WORDS = {"answer", "meaning"}
MEET_WORDS = {"end", "take"}
NAMED = '`{"error": "<name>"}`'
SHAPED = "an object of [the shape `error`](#shape-error)"
PARAMETERS = (("params", "path"), ("query", "query"), ("headers", "header"))
REQUEST_PARTS = (*PARAMETERS, ("body", "body"))
SCHEMA_KEYWORDS = {
    "type",
    "description",
    "minimum",
    "maximum",
    "minLength",
    "default",
    "enum",
}
VERSIONS = {
    "modern": (
        "sends the version and its capabilities in the `_meta` of each request,"
        " with no `initialize` and no session"
    ),
    "handshake": "opens with `initialize`, which answers the version it asked for",
}
PEERS = {
    "hello": (
        "a connection from an adapter's user on `owner.sock`, or from the gateway's user"
        " on `client.sock`, before its `hello`"
    ),
    "adapter": "an adapter after its `hello`",
    "notifications": "an adapter whose `requires` names an app with `notifications`",
    "sms": "an adapter whose `requires` sets `sms`",
    "calls": "an adapter whose `requires` sets `calls`",
    "screen": "an adapter whose `requires` sets `screen`, or one with `grants`",
    "cli": (
        "a connection from root, the owner's user, or an operator,"
        " which says no `hello`"
    ),
    "client.apps": "a client with `apps`",
    "client.touch": "a client with `apps` and without `readOnly`",
    "client.capture": "a client with `apps` and `capture`",
    "client.shell": "a client with `shell`",
    "client.configure": "a client with `configure`",
    "client.audit": "a client with `audit`",
    "client.services": "a client with `services`",
    "client.take": "a client with `take`",
}
CLAIMS = {
    "sms": "`sms`",
    "calls": "`calls`",
    "notifications": (
        "`notifications/<package>`, where the package is that of the notification"
        " that `session` and `key` name, as the companion posted it"
    ),
}
TURNS = {
    "lease": "needs a lease of its connection, and runs inside that lease's turn",
    "lease or alone": (
        "runs inside a lease of its connection. A client, and an adapter with"
        " `screen` and no lease, may run it alone, and it then waits for the turn and holds it for"
        " this op"
    ),
    "lease or seen": (
        "runs inside a lease of its connection. A client, and an adapter with"
        " `screen` and no lease, may run it alone with `seen`, and the owner refuses it with `stale`"
        " when another write ran since that version"
    ),
    "takes": (
        "waits for the turn and holds it. `lease.open` holds it until the lease"
        " ends, `device.reconcile` for one run, `device.shell` for one command,"
        " and `notifications.act` for one action. When the adapter that calls"
        " `notifications.act` holds the lease, the action is an op of that lease"
    ),
    "cuts": (
        "cuts off what another party does, and takes the turn from whoever has it"
    ),
    "none": "neither waits for the turn nor holds it",
}
VALUE_KINDS = {
    "string": "a JSON string",
    "integer": "a JSON integer",
    "boolean": "a JSON boolean",
    "array": "a JSON array",
    "object": "a JSON object",
    "null": "the JSON null",
    "point": 'an object `{"x", "y"}`',
    "selector": "an object that names a node on the screen",
}
OP_WORDS = {"description", "peers", "claim", "turn", "args", "result", "refusals"}
FIELD_WORDS = {
    "kind",
    "description",
    "required",
    "minimum",
    "maximum",
    "minLength",
    "enum",
    "default",
}
LIMITS = ("minimum", "maximum", "minLength", "enum", "default")
REFUSAL_WORDS = {"reason", "description"}
ANSWER_WORDS = {"kind", "description"}
PART_KINDS = {
    "string": "a text within one line",
    "integer": "a whole number in digits",
    "lines": "one or more lines of text",
}
PART_WORDS = {"kind", "description", "enum"}
TEXT_WORDS = {"text", "description"}
PLACE = re.compile(r"\{(\w+)\}")
AUDITS = {
    "plain": (
        "the value as given, and a keyed hash of a value of another kind or one that"
        " `enum` does not list"
    ),
    "private": "a keyed hash of the value",
    "text": "a keyed hash of the value, and its length in `<name>_len`",
    "code": (
        "a keyed hash, and the length in `<name>_len`, both of the line that a shell"
        " would read when the value is a list. The value is in"
        " [the content](../design/audit.md#the-content-of-an-op)"
    ),
    "selector": (
        "`res_id`, `class`, `package` and `index` as given, and a keyed hash of"
        " `text` and `desc`"
    ),
    "place": (
        "nothing, because the places on a keypad give a password away. The place is"
        " in [the content](../design/audit.md#the-content-of-an-op)"
    ),
    "count": "the number of entries of the list",
    "digest": (
        "the value as given when it is `sha256:` and 64 hex digits in lower case,"
        " and a keyed hash of any other value"
    ),
    "call": (
        "the value as given when it is the ID of a call that this run of the owner"
        " recorded, and a keyed hash of any other value"
    ),
    "request": (
        "the value as given when it is 32 hex digits in lower case, and a keyed hash"
        " of any other value"
    ),
    "device": "nothing in `args`, because the record's `device` holds it",
    "secret": "nothing, and neither does any other file or log",
}


def code(name: object) -> str:
    return f"`{name}`"


def codes(names: Iterable[object]) -> str:
    return ", ".join(code(name) for name in names)


def known(word: str, words: dict[str, str], what: str) -> str:
    if word not in words:
        raise ValueError(f"the generator explains no {what} {word!r}")
    return code(word)


def bullets(sentences: Iterable[str]) -> str:
    return "\n".join(f"- {sentence}" for sentence in sentences)


def numbered(sentences: Iterable[str]) -> str:
    return "\n".join(f"{n}. {sentence}" for n, sentence in enumerate(sentences, 1))


def table(head: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    def row(cells: Sequence[object]) -> str:
        escaped = (str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells)
        return f"| {' | '.join(escaped)} |"

    return "\n".join([row(head), row(["---"] * len(head)), *map(row, rows)])


def legend(head: tuple[str, str], words: dict[str, str]) -> str:
    return table(head, ((code(word), says) for word, says in words.items()))


def fenced(value: object) -> str:
    return f"```json\n{json.dumps(value, indent=2, ensure_ascii=False)}\n```"


def quoted(text: str) -> str:
    return f"> {text.strip()}"


def slug(heading: str) -> str:
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def notice(contract: str) -> str:
    source = f"{CONTRACTS}/{contract}"
    return (
        f"This page is generated from [`{source}`]"
        f"({os.path.relpath(source, REFERENCE)}). Tests check the code against"
        " that file, so do not edit the page. Change the file, then run"
        f" `{REGENERATE}` to write the page again."
    )


def page(blocks: Iterable[str]) -> str:
    text = "\n\n".join(blocks) + "\n"
    seen = set()
    for heading in re.findall(r"^#+ (.+)$", text, re.MULTILINE):
        if slug(heading) in seen:
            raise ValueError(f"two headings share the anchor of {heading!r}")
        seen.add(slug(heading))
    return text


def kind_text(kind: Kind, link: Link) -> str:
    match kind:
        case str() if kind in KINDS:
            return code(kind)
        case str():
            return link(kind)
        case {"one_of": kinds}:
            return " or ".join(kind_text(one, link) for one in kinds)
        case {"array": {"one_of": _} as each}:
            return f"list whose entries are each {kind_text(each, link)}"
        case {"array": each}:
            return f"list of {kind_text(each, link)}"
        case {"map": each}:
            return (
                f"object with any names, whose values are each {kind_text(each, link)}"
            )
        case dict():
            return "object"
    raise ValueError(f"{kind!r} is no kind")


def holds_fields(kind: Kind) -> bool:
    return isinstance(kind, dict) and not kind.keys() & {"one_of", "array", "map"}


def nested(kind: Kind) -> Iterator[Kind]:
    match kind:
        case {"one_of": kinds}:
            yield from kinds
        case {"array": each} | {"map": each}:
            yield each


def fields(shape: dict[str, Any], link: Link, prefix: str = "") -> Iterator[list[str]]:
    for name, kind in shape.items():
        path = prefix + name
        yield [code(path), kind_text(kind, link)]
        if holds_fields(kind):
            yield from fields(kind, link, f"{path}.")
        elif any(map(holds_fields, nested(kind))):
            raise ValueError(f"the object inside {path} needs a name in shapes")


def shape_blocks(shapes: dict[str, Any], link: Link) -> Iterator[str]:
    yield "## Shapes"
    yield (
        "A shape is a JSON object with exactly the fields listed. A name with a"
        " dot is a field of the object that the part before the dot names."
    )
    for name, shape in shapes.items():
        yield f"### Shape {code(name)}"
        yield table(["Field", "Kind"], fields(shape, link))


def local(shapes: dict[str, Any]) -> Link:
    def link(name: str) -> str:
        if name not in shapes:
            raise ValueError(f"{name!r} is no kind and no shape")
        return f"[{code(name)}](#{slug(f'Shape {name}')})"

    return link


def request_rows(route: Contract, link: Link) -> Iterator[list[str]]:
    for part, where in REQUEST_PARTS:
        for name, given in route.get(part, {}).items():
            field = rendered(
                given, FIELD_WORDS, f"{route['method']} {route['path']} {name}"
            )
            yield [
                code(name),
                where,
                kind_text(field["kind"], link),
                "yes" if where == "path" or field.get("required") else "no",
                limits(field),
                field.get("description", ""),
            ]


def takes_file(route: Contract) -> bool:
    match route.get("content_type"):
        case None:
            return False
        case "file":
            return True
        case other:
            raise ValueError(f"the generator renders no request of {other!r}")


def answer_blocks(response: Contract, link: Link) -> Iterator[str]:
    answers = f"Answers {response['status']} with"
    match response:
        case {"content_type": "text/event-stream", "events": events}:
            yield f"{answers} server-sent events, as `text/event-stream`:"
            yield table(
                ["Event", "`data`"],
                (
                    [code(event), kind_text(kind, link)]
                    for event, kind in events.items()
                ),
            )
        case {
            "content_type": "application/x-ndjson",
            "lines": lines,
            "example_lines": example,
        }:
            yield f"{answers} a JSON object on each line, as `application/x-ndjson`:"
            yield table(
                ["Line", "When"],
                ([kind_text(shape, link), when] for shape, when in lines.items()),
            )
            yield "For example:"
            said = "\n".join(json.dumps(line, ensure_ascii=False) for line in example)
            yield f"```json\n{said}\n```"
        case {"content_type": "websocket"}:
            yield f"{answers} [the WebSocket](#the-websocket)."
        case {"content_type": "file"}:
            yield f"{answers} the bytes of a file, under the file's own content type."
        case {"content_type": other}:
            raise ValueError(f"the generator renders no answer of {other!r}")
        case {"body": {**named}} if not named:
            yield f"{answers} a JSON object that has no fields."
        case {"body": {**named}}:
            yield f"{answers} a JSON object of these fields:"
            yield table(["Field", "Kind"], fields(named, link))
        case {"body": shape}:
            yield f"{answers} {kind_text(shape, link)}."
    match response.get("headers", []):
        case [one]:
            yield f"The answer carries the header {code(one)}."
        case [*some, last] if some:
            yield f"The answer carries the headers {codes(some)} and {code(last)}."
    if response.get("example"):
        yield "For example:"
        yield fenced(response["example"])
    for event, data in response.get("examples", {}).items():
        yield f"The `data` of the event {code(event)}, for example:"
        yield fenced(data)


def route_blocks(route: Contract, link: Link) -> Iterator[str]:
    yield f"### `{route['method']} {route['path']}`"
    if "description" in route:
        yield route["description"]
    if "token" in route:
        yield (
            "The request needs `Authorization: Bearer <token>`."
            if route["token"]
            else "The request needs no token."
        )
    if takes_file(route):
        yield "The body of the request is the bytes of a file."
    rows = list(request_rows(route, link))
    if rows:
        yield table(["Field", "In", "Kind", "Required", "Limits", "Description"], rows)
    yield from answer_blocks(route["response"], link)


def failures(body: str) -> str:
    return (
        f"A request that fails has a status of 400 or more. Its body is {body}"
        " with one of these errors. A malformed request and other failures of HTTP"
        " itself can have another status and no such body."
    )


def routes_blocks(routes: Sequence[Contract], link: Link) -> Iterator[str]:
    yield "## Routes"
    tokens = any("token" in route for route in routes)
    yield table(
        ["Route", *(["Needs a token"] if tokens else []), "Answers"],
        (
            [
                f"[{code(name)}](#{slug(name)})",
                *(["yes" if route["token"] else "no"] if tokens else []),
                route["response"]["status"],
            ]
            for route in routes
            for name in [f"{route['method']} {route['path']}"]
        ),
    )
    for route in routes:
        yield from route_blocks(route, link)


def chat_api(contract: Contract) -> str:
    link = local(contract["shapes"])

    def blocks() -> Iterator[str]:
        yield "# The HTTP API of a chat adapter"
        yield notice("chat-api.json")
        yield from routes_blocks(contract["routes"], link)
        yield "## Kinds"
        yield legend(("Kind", "A value that is"), CHAT_KINDS)
        yield "A linked name is a [shape](#shapes)."
        yield from shape_blocks(contract["shapes"], link)
        yield "## Errors"
        yield failures(NAMED)
        yield table(
            ["Error", "Status"],
            ([code(name), status] for name, status in contract["errors"].items()),
        )

    return page(blocks())


def schema(kind: Kind, shapes: dict[str, Any]) -> dict[str, Any]:
    match kind:
        case "chat_or_alias":
            return {"type": "string"}
        case str() if kind in KINDS:
            return {"type": kind}
        case str() if kind in shapes:
            return {"$ref": f"#/components/schemas/{kind}"}
        case {"one_of": kinds}:
            return {"anyOf": [schema(one, shapes) for one in kinds]}
        case {"array": each}:
            return {"type": "array", "items": schema(each, shapes)}
        case {"map": each}:
            return {"type": "object", "additionalProperties": schema(each, shapes)}
        case dict():
            return {
                "type": "object",
                "properties": {
                    name: schema(each, shapes) for name, each in kind.items()
                },
                "required": list(kind),
                "additionalProperties": False,
            }
    raise ValueError(f"{kind!r} is no kind and no shape")


def limited(field: Contract, shapes: dict[str, Any]) -> dict[str, Any]:
    return schema(field["kind"], shapes) | {
        word: field[word] for word in LIMITS if word in field
    }


def described(field: Contract) -> dict[str, Any]:
    return {"description": field["description"]} if "description" in field else {}


def operation(route: Contract, shapes: dict[str, Any]) -> dict[str, Any]:
    response = route["response"]
    match response:
        case {"content_type": "text/event-stream", "events": events}:
            content: dict[str, Any] = {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "x-events": {
                        event: schema(kind, shapes) for event, kind in events.items()
                    },
                }
            }
        case {"content_type": "file"}:
            content = {"*/*": {}}
        case {"content_type": other}:
            raise ValueError(f"the generator renders no answer of {other!r}")
        case _:
            content = {"application/json": {"schema": schema(response["body"], shapes)}}
            if "example" in response:
                content["application/json"]["example"] = response["example"]
    answer = {"description": "The answer to a request that worked.", "content": content}
    if "headers" in response:
        answer["headers"] = {
            name: {"schema": {"type": "string"}} for name in response["headers"]
        }
    built: dict[str, Any] = {
        "security": [{"token": []}] if route["token"] else [],
        "parameters": [
            {"name": name, "in": where}
            | described(field)
            | ({"required": True} if where == "path" or field.get("required") else {})
            | {"schema": limited(field, shapes)}
            for part, where in PARAMETERS
            for name, field in route.get(part, {}).items()
        ],
        "responses": {
            str(response["status"]): answer,
            "default": {"$ref": "#/components/responses/error"},
        },
    }
    if "description" in route:
        built["description"] = route["description"]
    if takes_file(route):
        built["requestBody"] = {"required": True, "content": {"*/*": {}}}
    if "body" in route:
        body = route["body"]
        built["requestBody"] = {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            name: limited(field, shapes) | described(field)
                            for name, field in body.items()
                        },
                        "required": [
                            name
                            for name, field in body.items()
                            if field.get("required")
                        ],
                        "additionalProperties": False,
                    }
                }
            },
        }
    return built


def openapi(contract: Contract) -> dict[str, Any]:
    shapes = contract["shapes"]
    errors = contract["errors"]
    paths: dict[str, Any] = {}
    for route in contract["routes"]:
        paths.setdefault(route["path"], {})[route["method"].lower()] = operation(
            route, shapes
        )
    return {
        "openapi": "3.1.0",
        "info": {"title": "The HTTP API of a chat adapter", "version": "1"},
        "paths": paths,
        "components": {
            "securitySchemes": {"token": {"type": "http", "scheme": "bearer"}},
            "schemas": {name: schema(shape, shapes) for name, shape in shapes.items()},
            "responses": {
                "error": {
                    "description": "A request that failed: "
                    + ", ".join(
                        f"{code(name)} ({status})" for name, status in errors.items()
                    )
                    + ".",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "error": {"type": "string", "enum": list(errors)}
                                },
                                "required": ["error"],
                                "additionalProperties": False,
                            }
                        }
                    },
                }
            },
        },
    }


def limits(argument: Contract) -> str:
    said = []
    match argument:
        case {"minimum": least, "maximum": most}:
            said.append(f"from {least} to {most}")
        case {"minimum": least}:
            said.append(f"at least {least}")
        case {"maximum": most}:
            said.append(f"at most {most}")
    match argument:
        case {"minLength": 1}:
            said.append("at least 1 character")
        case {"minLength": least}:
            said.append(f"at least {least} characters")
    if "enum" in argument:
        said.append(f"one of {codes(argument['enum'])}")
    if "default" in argument:
        said.append(f"{json.dumps(argument['default'])} by default")
    return ", ".join(said)


def argument_block(tool: Contract) -> str:
    schema = tool["inputSchema"]
    if (
        schema.get("type") != "object"
        or schema.get("additionalProperties") is not False
        or schema.keys() - {"type", "properties", "required", "additionalProperties"}
    ):
        raise ValueError(
            f"the input schema of {tool['name']} is no closed object of properties"
        )
    rows = []
    for name, argument in schema.get("properties", {}).items():
        unknown = argument.keys() - SCHEMA_KEYWORDS
        if unknown:
            raise ValueError(
                f"the generator renders no {sorted(unknown)} of {tool['name']}.{name}"
            )
        rows.append(
            [
                code(name),
                argument["type"],
                "yes" if name in schema.get("required", []) else "no",
                limits(argument),
                argument.get("description", ""),
            ]
        )
    if not rows:
        return "It takes no arguments."
    return table(["Argument", "Type", "Required", "Limits", "Description"], rows)


def tool_blocks(tool: Contract) -> Iterator[str]:
    yield f"### {code(tool['name'])}"
    yield tool["description"]
    yield argument_block(tool)


def chat_mcp(contract: Contract, api: Contract) -> str:
    here = local(contract["shapes"])

    def link(name: str) -> str:
        if name in contract["shapes"]:
            return here(name)
        if name in api["shapes"]:
            return f"[{code(name)}](chat-api.md#{slug(f'Shape {name}')})"
        raise ValueError(f"{name!r} is a shape of neither contract")

    def blocks() -> Iterator[str]:
        yield "# The MCP tools of a chat adapter"
        yield notice("chat-mcp.json")
        yield "## Instructions"
        yield "Every client gets this text, with the app's name in place of `{app}`:"
        yield quoted(contract["instructions"]["read"])
        yield "A client that may send gets this text after it:"
        yield quoted(contract["instructions"]["send"])
        yield "## Tools"
        yield (
            "An answer is one JSON object in the first text of the result. Each"
            " tool names the shapes that its answer can have, and says what an"
            " answer of each shape means."
        )
        for tool in contract["tools"]:
            name, *rest = tool_blocks(tool)
            yield name
            if tool["name"] in contract["needs_send"]:
                yield "Only a client that may send is offered this tool."
            yield from rest
            answers = [
                rendered(answer, ANSWER_WORDS, f"an answer of {tool['name']}")
                for answer in contract["answers"][tool["name"]]
            ]
            yield (
                "An answer has this shape:"
                if len(answers) == 1
                else "An answer has one of these shapes:"
            )
            yield table(
                ["Shape", "The answer"],
                (
                    [link(answer["kind"]), answer.get("description", "")]
                    for answer in answers
                ),
            )
            for answer in answers:
                yield f"An answer of the shape {code(answer['kind'])}:"
                yield fenced(contract["examples"][answer["kind"]])
        yield "## Kinds"
        yield legend(("Kind", "A value that is"), CHAT_KINDS)
        yield (
            "A linked name is a [shape](#shapes) of this page or of"
            " [the HTTP API](chat-api.md#shapes)."
        )
        yield from shape_blocks(contract["shapes"], link)

    return page(blocks())


def text_blocks(given: Contract, where: str, parts: dict[str, Any]) -> Iterator[str]:
    said = rendered(given, TEXT_WORDS, where)
    unknown = set(PLACE.findall(said["text"])) - parts.keys()
    if unknown:
        raise ValueError(f"{where} names {sorted(unknown)}, which are no parts")
    yield f"```text\n{said['text']}\n```"
    if "description" in said:
        yield said["description"]


def part_kind(kind: Kind, parts: dict[str, Any]) -> str:
    match kind:
        case str():
            return known(kind, PART_KINDS, "kind of part")
        case {"one_of": names} if len(kind) == 1:
            other = [name for name in names if "text" not in parts.get(name, {})]
            if other:
                raise ValueError(f"{other} are no parts that are a text")
            return " or ".join(
                f"[{code(name)}](#{slug(f'Part {name}')})" for name in names
            )
    raise ValueError(f"{kind!r} is no kind of part")


def part_blocks(parts: dict[str, Any]) -> Iterator[str]:
    yield "## Answers"
    yield (
        "The result of a call that worked holds one text, and what the tool"
        " says it holds after it. A name in braces in"
        " that text stands for a part of it. A call that failed sets `isError`,"
        " and its text says why."
    )
    yield table(
        ["Part", "Kind", "Limits", "Description"],
        (
            [
                code(name),
                part_kind(part["kind"], parts),
                limits(part),
                part.get("description", ""),
            ]
            for name, given in parts.items()
            if "text" not in given
            for part in [rendered(given, PART_WORDS, f"the part {name}")]
        ),
    )
    yield legend(("Kind", "A part that is"), PART_KINDS)
    for name, given in parts.items():
        if "text" in given:
            yield f"### Part {code(name)}"
            yield from text_blocks(given, f"the part {name}", parts)


def mcp(contract: Contract) -> str:
    parts = contract["parts"]

    def blocks() -> Iterator[str]:
        yield "# The screen tools over MCP"
        yield notice("mcp.json")
        yield "## Protocol versions"
        yield table(
            ["Kind", "Versions", "A client of such a version"],
            (
                [
                    known(kind, VERSIONS, "kind of version"),
                    codes(versions),
                    VERSIONS[kind],
                ]
                for kind, versions in contract["versions"].items()
            ),
        )
        yield "## Instructions"
        yield "`server/discover` and `initialize` both carry this text for the agent:"
        yield quoted(contract["instructions"])
        yield "## Tools"
        yield "`tools/list` answers these tools."
        for tool in contract["tools"]:
            yield from tool_blocks(tool)
            if tool["name"] not in contract["answers"]:
                raise ValueError(f"the contract lists no answer of {tool['name']}")
            yield (
                "A call that worked answers this text, with the [parts](#answers)"
                " in braces:"
            )
            yield from text_blocks(
                contract["answers"][tool["name"]],
                f"the answer of {tool['name']}",
                parts,
            )
        yield from part_blocks(parts)

    return page(blocks())


def rendered(given: Contract, words: set[str], where: str) -> Contract:
    unknown = given.keys() - words
    if unknown:
        raise ValueError(f"the generator renders no {sorted(unknown)} of {where}")
    return given


def value_kind(kind: Kind) -> str:
    match kind:
        case str():
            return known(kind, VALUE_KINDS, "kind of value")
        case {"one_of": kinds} if len(kind) == 1:
            return " or ".join(map(value_kind, kinds))
    raise ValueError(f"{kind!r} is no kind of value")


def field_rows(
    fields: dict[str, Contract],
    where: str,
    audited: bool,
    kind: Callable[[Kind], str] = value_kind,
) -> Iterator[list[str]]:
    words = FIELD_WORDS | ({"audit"} if audited else set())
    for name, given in fields.items():
        field = rendered(given, words, f"{where}.{name}")
        yield [
            code(name),
            kind(field["kind"]),
            "yes" if field.get("required") else "no",
            limits(field),
            *([known(field["audit"], AUDITS, "audit rule")] if audited else []),
            field.get("description", ""),
        ]


def websocket_blocks(websocket: Contract, link: Link) -> Iterator[str]:
    yield "## The WebSocket"
    yield bullets(websocket["handshake"])
    yield "### When to open it again"
    yield bullets(websocket["again"])
    yield "### Audio"
    yield bullets(websocket["audio"])
    yield "### Messages"
    yield (
        "A text message is a JSON object. Its `type` is the name of the message,"
        " and the fields listed stand beside it."
    )
    for side, to in SIDES.items():
        for name, given in websocket["messages"][side].items():
            where = f"the message {name} {to}"
            message = rendered(given, MESSAGE_WORDS, where)
            yield f"#### Message {code(name)} {to}"
            yield message["description"]
            if message["fields"]:
                yield field_table(message["fields"], where, link)
            if "example" in message:
                yield fenced(message["example"])
    yield "### Close codes"
    yield table(
        ["Code", "Reason", "What happened, and what you do"],
        (
            [
                number,
                code(close["reason"]) if "reason" in close else "",
                close["description"],
            ]
            for number, given in websocket["closes"].items()
            for close in [rendered(given, CLOSE_WORDS, f"the close code {number}")]
        ),
    )


def field_table(fields: dict[str, Contract], where: str, link: Link) -> str:
    return table(
        ["Field", "Kind", "Always", "Limits", "Description"],
        field_rows(
            fields, where, audited=False, kind=lambda kind: kind_text(kind, link)
        ),
    )


def check_blocks(checks: Contract) -> Iterator[str]:
    yield "## The order of the checks"
    yield checks["rule"]
    yield table(
        ["", "Requests", "When", "Answer"],
        (
            [n, check["requests"], check["when"], check["answer"]]
            for n, given in enumerate(checks["order"], 1)
            for check in [rendered(given, CHECK_WORDS, f"the check {n}")]
        ),
    )
    yield bullets(checks["notes"])


def end_blocks(ends: Contract) -> Iterator[str]:
    give_up, meet = ends["give_up"], ends["meet"]
    yield "## Ends"
    yield "### To give up a request"
    yield give_up["rule"]
    yield table(
        ["Answer", "What it says"],
        (
            [said["answer"], said["meaning"]]
            for given in give_up["answers"]
            for said in [rendered(given, GIVE_UP_WORDS, "an answer to an end")]
        ),
    )
    yield "### When a take and an end meet"
    yield meet["rule"]
    yield table(
        ["The `end`", "An `answer` or a take"],
        (
            [case["end"], case["take"]]
            for given in meet["cases"]
            for case in [rendered(given, MEET_WORDS, "a case of a take and an end")]
        ),
    )


def linked(contract: Contract) -> Link:
    shape = local(contract["shapes"])

    def link(name: str) -> str:
        if name in contract["values"]:
            return f"[{code(name)}](#{slug(f'Values of {name}')})"
        return shape(name)

    return link


def kind_blocks(contract: Contract, link: Link, kinds: Sequence[str]) -> Iterator[str]:
    yield "## Kinds"
    yield legend(("Kind", "A value that is"), {kind: KINDS[kind] for kind in kinds})
    yield (
        "A linked name is a [shape](#shapes) or a string with one of the listed values."
    )
    yield "## Shapes"
    for name, fields in contract["shapes"].items():
        yield f"### Shape {code(name)}"
        yield field_table(fields, f"the shape {name}", link)
    for name, words in contract["values"].items():
        yield f"### Values of {code(name)}"
        yield legend(("Value", "Meaning"), words)


def error_blocks(errors: Contract) -> Iterator[str]:
    yield "## Errors"
    yield failures(SHAPED)
    yield table(
        ["Error", "Status", "What it means"],
        (
            [code(name), error["status"], error["description"]]
            for name, given in errors.items()
            for error in [rendered(given, ERROR_WORDS, f"the error {name}")]
        ),
    )


def limit_blocks(limits: Contract) -> Iterator[str]:
    yield "## Limits"
    yield "The name of a limit ends with its unit, or says what the limit counts."
    yield table(
        ["Limit", "Value", "Meaning"],
        (
            [code(name), limit["value"], limit["description"]]
            for name, given in limits.items()
            for limit in [rendered(given, LIMIT_WORDS, f"the limit {name}")]
        ),
    )


def calls_api(contract: Contract) -> str:
    link = linked(contract)

    def blocks() -> Iterator[str]:
        yield "# The API of the call service"
        yield notice("calls-api.json")
        yield "## What a client does"
        yield numbered(contract["steps"])
        yield "## How the API may grow"
        yield bullets(contract["rules"])
        yield "## Revisions"
        yield bullets(contract["revisions"])
        yield "## Holds and keys"
        yield bullets(contract["holds"])
        yield from end_blocks(contract["ends"])
        yield "## What outlives a restart"
        yield bullets(contract["restart"])
        yield from check_blocks(contract["checks"])
        yield from routes_blocks(contract["routes"], link)
        yield from kind_blocks(contract, link, CALL_KINDS)
        yield from websocket_blocks(contract["websocket"], link)
        yield from error_blocks(contract["errors"])
        yield from limit_blocks(contract["limits"])

    return page(blocks())


def gateway_api(contract: Contract) -> str:
    link = linked(contract)

    def blocks() -> Iterator[str]:
        yield "# The API of the gateway"
        yield notice("gateway-api.json")
        yield "## What a client does"
        yield numbered(contract["steps"])
        yield "## What became of an op"
        yield bullets(contract["outcomes"])
        yield "## How the API may grow"
        yield bullets(contract["rules"])
        yield from routes_blocks(contract["routes"], link)
        yield from kind_blocks(contract, link, GATEWAY_KINDS)
        yield from error_blocks(contract["errors"])
        yield from limit_blocks(contract["limits"])

    return page(blocks())


def voice_api(contract: Contract) -> str:
    link = linked(contract)

    def blocks() -> Iterator[str]:
        yield "# The API of the voice program"
        yield notice("voice-api.json")
        yield f"This page is version {contract['version']} of the API."
        yield "## What an agent does"
        yield numbered(contract["steps"])
        yield "## How the API may grow"
        yield bullets(contract["rules"])
        yield "## Places"
        yield bullets(contract["places"])
        yield "## Answers"
        yield bullets(contract["answers"])
        yield "## Who is there"
        yield bullets(contract["absence"])
        yield from routes_blocks(contract["routes"], link)
        yield from kind_blocks(contract, link, VOICE_KINDS)
        yield from error_blocks(contract["errors"])
        yield from limit_blocks(contract["limits"])

    return page(blocks())


def op_blocks(name: str, given: Contract) -> Iterator[str]:
    op = rendered(given, OP_WORDS, name)
    yield f"### {code(name)}"
    if "description" in op:
        yield op["description"]
    yield "\n".join(
        [
            f"- Peers: {codes(op['peers'])}",
            f"- Claim: {code(op['claim']) if 'claim' in op else 'none'}",
            f"- Turn: {code(op['turn'])}",
        ]
    )
    if op["args"]:
        yield table(
            ["Argument", "Kind", "Required", "Limits", "Audit", "Description"],
            field_rows(op["args"], name, audited=True),
        )
    else:
        yield "It takes no arguments."
    match op.get("result"):
        case None:
            pass
        case {**fields} if not fields:
            yield "The result is `{}`."
        case fields:
            yield "The result is a JSON object of these fields:"
            yield table(
                ["Field", "Kind", "Always", "Limits", "Description"],
                field_rows(fields, f"the result of {name}", audited=False),
            )
    if op.get("refusals"):
        yield "The owner refuses the request with an error in these cases of its own:"
        yield table(
            ["`reason`", "When"],
            (
                [
                    code(refusal["reason"]) if "reason" in refusal else "none",
                    refusal["description"],
                ]
                for each in op["refusals"]
                for refusal in [rendered(each, REFUSAL_WORDS, f"a refusal of {name}")]
            ),
        )


def owner(contract: Contract) -> str:
    ops = contract["ops"]

    def index() -> Iterator[list[str]]:
        for name, op in ops.items():
            yield [
                f"[{code(name)}](#{slug(code(name))})",
                ", ".join(known(peer, PEERS, "peer") for peer in op["peers"]),
                known(op["claim"], CLAIMS, "claim") if "claim" in op else "",
                known(op["turn"], TURNS, "turn"),
            ]

    def blocks() -> Iterator[str]:
        yield "# The ops of the owner's socket"
        yield notice("owner.json")
        yield (
            f"The protocol version is {contract['version']}. An adapter names it in"
            " `hello`, as a client does, and the CLI sends it as `protocol` with each request."
        )
        yield "## Peers"
        yield (
            "The peers of an op are the callers that the owner answers. An adapter"
            " with `notifications`, `sms`, `calls` or `screen` is an `adapter` too."
        )
        yield legend(("Peer", "Who"), PEERS)
        yield "## Claims"
        yield (
            "An op with a claim acts on a channel. The owner refuses it to an"
            " adapter whose `claims` in the owner's config lack the key. The owner"
            " does not check a `cli` peer against claims, and no client may call"
            " such an op."
        )
        yield legend(("Claim", "The key"), CLAIMS)
        yield "## The write turn"
        yield "The turn of an op says how it meets the write turn of its device."
        yield legend(("Turn", "The op"), TURNS)
        yield "## Answers"
        yield (
            "The owner answers a request that worked with"
            ' `{"id", "ok": true, "result"}`. It refuses a request with'
            ' `{"id", "ok": false, "error"}`, where `error` is a sentence for a'
            " person. Some refusals also carry `reason`, a code that a caller can"
            " branch on. Each op lists the fields of its result and the refusals"
            " of its own. Every op is also refused to a caller that is none of its"
            " peers, to an adapter without its claim, without the lease that its"
            " turn needs, and for an argument of another kind or outside its"
            " limits."
        )
        yield "## Kinds"
        yield "An argument and a field of a result each have a kind."
        yield legend(("Kind", "A value that is"), VALUE_KINDS)
        yield "## Audit rules"
        yield "The audit rule of an argument says what the op's record keeps of it."
        yield legend(("Rule", "The record keeps"), AUDITS)
        yield "## Ops"
        yield table(["Op", "Peers", "Claim", "Turn"], index())
        for name, op in ops.items():
            yield from op_blocks(name, op)
        yield "## Frames"
        yield (
            "After `call.audio` the connection carries frames. A frame is the byte"
            " of its kind, two bytes of the payload's length in network order, and"
            " the payload."
        )
        yield table(
            ["Frame", "Byte"],
            ([code(name), byte] for name, byte in contract["frames"].items()),
        )

    return page(blocks())


def read(root: Path, name: str) -> Contract:
    return json.loads((root / CONTRACTS / name).read_text())


def pages(root: Path) -> dict[str, str]:
    api = read(root, "chat-api.json")
    return {
        "calls-api.md": calls_api(read(root, "calls-api.json")),
        "chat-api.md": chat_api(api),
        "chat-mcp.md": chat_mcp(read(root, "chat-mcp.json"), api),
        "gateway-api.md": gateway_api(read(root, "gateway-api.json")),
        "mcp.md": mcp(read(root, "mcp.json")),
        "owner.md": owner(read(root, "owner.json")),
        "voice-api.md": voice_api(read(root, "voice-api.json")),
    }


def main(argv: Sequence[str]) -> None:
    parser = argparse.ArgumentParser(
        description=f"Render the reference from {CONTRACTS}."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("pages", help="write the Markdown pages")
    write.add_argument("root", type=Path, help="the root of the repository")
    write.add_argument("out", type=Path, help=f"where to write, such as {REFERENCE}")
    document = commands.add_parser(
        "openapi", help="print the HTTP API of a chat adapter as OpenAPI 3.1"
    )
    document.add_argument("root", type=Path, help="the root of the repository")
    args = parser.parse_args(argv)
    if args.command == "openapi":
        print(json.dumps(openapi(read(args.root, "chat-api.json")), indent=2))
        return
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in pages(args.root).items():
        (args.out / name).write_text(text)


if __name__ == "__main__":
    main(sys.argv[1:])
