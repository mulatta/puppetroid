from dataclasses import dataclass
from typing import Any

FIELDS = {
    "text": "text",
    "desc": "desc",
    "res_id": "res_id",
    "class": "class_name",
    "package": "package",
}


@dataclass(frozen=True)
class Step:
    text: str | None = None
    desc: str | None = None
    res_id: str | None = None
    class_name: str | None = None
    package: str | None = None
    index: int | None = None


type Selector = tuple[Step, ...]


class SelectorError(Exception):
    def __init__(self, error: str, kept: str | None = None):
        super().__init__(error)
        self.kept = error if kept is None else kept


def _named(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise SelectorError(f"{field} is not a str")
    if not value:
        raise SelectorError(f"{field} is empty")
    return value


def parse_selector(value: object, name: str) -> Selector:
    steps: list[Step] = []
    while value is not None:
        if not isinstance(value, dict):
            raise SelectorError(f"{name} is not a selector")
        given = {field: v for field, v in value.items() if v is not None}
        unknown = given.keys() - FIELDS.keys() - {"within", "index"}
        if unknown:
            raise SelectorError(
                f"{name} has no field {min(unknown)!r}",
                kept=f"{name} names a field that no selector has",
            )
        if not given:
            raise SelectorError(f"{name} names no field")
        wanted: dict[str, Any] = {
            FIELDS[field]: _named(given[field], field)
            for field in given.keys() & FIELDS
        }
        if "index" in given:
            index = given["index"]
            if not isinstance(index, int) or isinstance(index, bool):
                raise SelectorError("index is not a int")
            if index < 0:
                raise SelectorError("index is below 0")
            wanted["index"] = index
        steps.append(Step(**wanted))
        value = given.get("within")
    if not steps:
        raise SelectorError(f"{name} is not a selector")
    return tuple(reversed(steps))
