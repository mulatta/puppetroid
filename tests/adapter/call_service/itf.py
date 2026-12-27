import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class Unread(Exception):
    pass


@dataclass(frozen=True)
class Step:
    did: str
    by: str
    state: dict[str, Any]


def plain(value: Any) -> Any:
    match value:
        case {"#bigint": str(digits)}:
            return int(digits)
        case {"tag": str(name), "value": {"#tup": []}}:
            return name
        case dict() if any(key.startswith("#") for key in value):
            raise Unread(f"the reader does not know the value {value}")
        case dict():
            return {key: plain(inner) for key, inner in value.items()}
        case str() | bool():
            return value
        case _:
            raise Unread(f"the reader does not know the value {value!r}")


def steps(trace: dict[str, Any], variable: str) -> list[Step]:
    read = []
    for state in trace["states"]:
        held = [name for name in state if name.split("::")[-1] == variable]
        if len(held) != 1 or "did" not in state or "by" not in state:
            raise Unread(f"a state has no {variable} or does not say what was done")
        read.append(Step(plain(state["did"]), state["by"], plain(state[held[0]])))
    return read


def read(path: Path, variable: str) -> list[Step]:
    return steps(json.loads(path.read_text()), variable)
