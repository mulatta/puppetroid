import json
import re
from pathlib import Path
from typing import Any

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[3] / "contract/public/voice-api.json").read_text()
)
SHAPES = CONTRACT["shapes"]
VALUES = CONTRACT["values"]
ERRORS = {name: error["status"] for name, error in CONTRACT["errors"].items()}
LIMITS = {name: limit["value"] for name, limit in CONTRACT["limits"].items()}
ROUTES = {(route["method"], route["path"]): route for route in CONTRACT["routes"]}
EVENTS = ROUTES["GET", "/v1/events"]["response"]["events"]


def fits(value: Any, kind: Any) -> bool:
    match kind:
        case "string":
            return isinstance(value, str)
        case "integer":
            return type(value) is int
        case "boolean":
            return isinstance(value, bool)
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
        case {"map": each}:
            return isinstance(value, dict) and all(
                fits(one, each) for one in value.values()
            )
    raise AssertionError(f"the contract names no kind {kind!r}")


def holds(value: Any, fields: dict[str, Any]) -> bool:
    needed = {name for name, field in fields.items() if field.get("required")}
    return (
        isinstance(value, dict)
        and needed <= value.keys() <= fields.keys()
        and all(
            fits(one, fields[name]["kind"])
            and ("enum" not in fields[name] or one in fields[name]["enum"])
            and ("minimum" not in fields[name] or one >= fields[name]["minimum"])
            and ("minLength" not in fields[name] or len(one) >= 1)
            for name, one in value.items()
        )
    )


def misfit(method: str, path: str, status: int, data: Any) -> str | None:
    if status < 400:
        for (known, form), route in ROUTES.items():
            pattern = re.sub(r"\{\w+\}", "[^/]+", form)
            if known == method and re.fullmatch(pattern, path):
                right = status == route["response"]["status"]
                if right and fits(data, route["response"]["body"]):
                    return None
        return f"{method} {path} does not answer {status} with {data}"
    if not fits(data, "error") or ERRORS.get(data["error"]) != status:
        return f"{status} with {data} is no error of the contract"
    return None
