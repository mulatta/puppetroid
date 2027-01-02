import base64
import email.errors
import email.message
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

MODERN = ("2026-07-28",)
HANDSHAKE = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
VERSION = "io.modelcontextprotocol/protocolVersion"
CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = "io.modelcontextprotocol/serverInfo"
SERVER = {"name": "puppetroid", "version": "0.1.0"}
CAPABILITIES = {"tools": {"listChanged": False}}
CACHE = {"ttlMs": 0, "cacheScope": "private"}
PATH = "/mcp"

type Message = dict[str, Any]
type Headers = email.message.Message


@dataclass(frozen=True)
class Call:
    client: str
    id: object
    arguments: Message


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: Message
    required: Sequence[str]
    run: Callable[[Call], Message]

    def listed(self) -> Message:
        schema: Message = {
            "type": "object",
            "properties": self.properties,
            "additionalProperties": False,
        }
        if self.required:
            schema["required"] = list(self.required)
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": schema,
        }


def text(said: str, error: bool = False) -> Message:
    return {"content": [{"type": "text", "text": said}], "isError": error}


def image(said: str, data: str, mime: str) -> Message:
    picture = {"type": "image", "data": data, "mimeType": mime}
    return {"content": [*text(said)["content"], picture], "isError": False}


def answer(
    client: str | None,
    headers: Headers,
    body: bytes,
    instructions: str,
    tools: Sequence[Tool],
) -> tuple[HTTPStatus, Message | None]:
    if headers.get("Origin") is not None:
        return HTTPStatus.FORBIDDEN, None
    if client is None:
        return HTTPStatus.UNAUTHORIZED, None
    try:
        request = json.loads(body)
    except ValueError:
        return HTTPStatus.BAD_REQUEST, _error(None, -32700, "not JSON")
    if not isinstance(request, dict):
        return HTTPStatus.BAD_REQUEST, _error(None, -32600, "not one request")
    if "method" not in request or "id" not in request:
        return HTTPStatus.ACCEPTED, None
    id = request["id"]
    method = request["method"]
    params = request.get("params") or {}
    if not isinstance(params, dict):
        return HTTPStatus.OK, _error(id, -32602, "params is not an object")
    modern = _modern(params, headers)
    if modern and (refused := _refused(method, params, headers)) is not None:
        return HTTPStatus.BAD_REQUEST, {"jsonrpc": "2.0", "id": id, "error": refused}
    result: Message
    match method, modern:
        case "initialize", False:
            asked = params.get("protocolVersion")
            result = {
                "protocolVersion": asked if asked in HANDSHAKE else HANDSHAKE[-1],
                "capabilities": CAPABILITIES,
                "serverInfo": SERVER,
                "instructions": instructions,
            }
        case "ping", False:
            result = {}
        case "server/discover", True:
            result = {
                "supportedVersions": list(MODERN),
                "capabilities": CAPABILITIES,
                "instructions": instructions,
                **CACHE,
            }
        case "tools/list", _:
            result = {"tools": [tool.listed() for tool in tools]}
            if modern:
                result |= CACHE
        case "tools/call", _:
            name = params.get("name")
            tool = next((tool for tool in tools if tool.name == name), None)
            if tool is None:
                return HTTPStatus.OK, _error(id, -32602, f"no tool {name!r}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return HTTPStatus.OK, _error(id, -32602, "arguments is not an object")
            result = tool.run(Call(client, id, arguments))
        case _:
            status = HTTPStatus.NOT_FOUND if modern else HTTPStatus.OK
            return status, _error(id, -32601, f"no method {method!r}")
    if modern:
        result = {
            **result,
            "resultType": "complete",
            "_meta": {SERVER_INFO: SERVER},
        }
    return HTTPStatus.OK, {"jsonrpc": "2.0", "id": id, "result": result}


def _modern(params: Message, headers: Headers) -> bool:
    meta = params.get("_meta")
    if isinstance(meta, dict) and VERSION in meta:
        return True
    return headers.get("MCP-Protocol-Version", HANDSHAKE[0]) not in HANDSHAKE


def _decoded(value: str) -> str | None:
    if not (value.startswith("=?base64?") and value.endswith("?=")):
        return value
    try:
        return base64.b64decode(value[9:-2], validate=True).decode()
    except ValueError:
        return None


def _refused(method: object, params: Message, headers: Headers) -> Message | None:
    meta = params.get("_meta")
    if not isinstance(meta, dict) or not {VERSION, CLIENT_CAPABILITIES} <= meta.keys():
        return {
            "code": -32602,
            "message": f"params._meta needs {VERSION} and {CLIENT_CAPABILITIES}",
        }
    mirrored = {"MCP-Protocol-Version": meta[VERSION], "Mcp-Method": method}
    if method == "tools/call":
        mirrored["Mcp-Name"] = params.get("name")
    for header, value in mirrored.items():
        given = headers.get_all(header) or []
        if len(given) != 1:
            return {"code": -32020, "message": f"give the header {header} once"}
        if (_decoded(given[0]) if header == "Mcp-Name" else given[0]) != value:
            return {"code": -32020, "message": f"the header {header} is not the body's"}
    if meta[VERSION] not in MODERN:
        return {
            "code": -32022,
            "message": "Unsupported protocol version",
            "data": {"supported": [*MODERN, *HANDSHAKE], "requested": meta[VERSION]},
        }
    return None


def _error(id: object, code: int, message: str) -> Message:
    return {"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}


def body_length(headers: Headers) -> int | None:
    lengths = headers.get_all("Content-Length") or ["0"]
    length = lengths[0]
    if (
        "Transfer-Encoding" in headers
        or any(
            isinstance(defect, email.errors.MissingHeaderBodySeparatorDefect)
            for defect in headers.defects
        )
        or len(lengths) > 1
        or not length.isascii()
        or not length.isdigit()
    ):
        return None
    return int(length)
