import json
import re
from pathlib import Path
from typing import Any

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[3] / "contract/public/calls-api.json").read_text()
)
SHAPES = CONTRACT["shapes"]
VALUES = CONTRACT["values"]
ERRORS = {name: error["status"] for name, error in CONTRACT["errors"].items()}
CLOSES = CONTRACT["websocket"]["closes"]
MESSAGES = CONTRACT["websocket"]["messages"]
LIMITS = {name: limit["value"] for name, limit in CONTRACT["limits"].items()}
ROUTES = {(route["method"], route["path"]): route for route in CONTRACT["routes"]}


def fits(value: Any, kind: Any) -> bool:
    match kind:
        case "string":
            return isinstance(value, str)
        case "integer":
            return type(value) is int
        case "null":
            return value is None
        case str() if kind in VALUES:
            return value in VALUES[kind]
        case str():
            return holds(value, SHAPES[kind])
        case {"one_of": kinds}:
            return any(fits(value, one) for one in kinds)
        case {"array": each}:
            return isinstance(value, list) and all(fits(one, each) for one in value)
    raise AssertionError(f"the contract names no kind {kind!r}")


def holds(value: Any, fields: dict[str, Any]) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == fields.keys()
        and all(
            fits(value[name], field["kind"])
            and ("minimum" not in field or value[name] >= field["minimum"])
            for name, field in fields.items()
        )
    )


def listed(message: dict[str, Any], side: str) -> bool:
    fields = MESSAGES[side][message["type"]]["fields"]
    return holds(message, {"type": {"kind": "string"}} | fields)


def route(method: str, path: str) -> Any:
    plain = path.partition("?")[0]
    for (known, form), found in ROUTES.items():
        if known == method and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", form), plain):
            return found
    return None


def misfit(method: str, path: str, status: int, data: Any) -> str | None:
    if status < 400:
        found = route(method, path)
        if found is None or status != found["response"]["status"]:
            return f"{method} {path} answers no {status}"
        return None if fits(data, found["response"]["body"]) else f"no answer: {data}"
    if not fits(data, "error"):
        return f"no error of the contract: {data}"
    if ERRORS.get(data["error"]) != status:
        return f"{data['error']} has not the status {status}"
    return None
