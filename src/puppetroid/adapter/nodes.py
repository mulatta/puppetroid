from collections.abc import Container, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from .selector import FIELDS, Selector, Step

type Bounds = tuple[int, int, int, int]


@dataclass(frozen=True)
class Node:
    text: str
    desc: str
    res_id: str
    class_name: str
    package: str
    bounds: Bounds
    clickable: bool
    long_clickable: bool
    enabled: bool
    checkable: bool
    checked: bool
    selected: bool
    parent: int | None
    password: bool = False


class Failure(StrEnum):
    NO_MATCH = "no_match"
    AMBIGUOUS = "ambiguous"
    DISABLED = "disabled"
    NO_LAUNCHER = "no_launcher"
    NO_HANDLER = "no_handler"
    UNKNOWN_SHORTCUT = "unknown_shortcut"
    REJECTED = "rejected"
    OUTSIDE_GRANT = "outside_grant"
    STALE = "stale"
    CAPTURE_NOT_ALLOWED = "capture_not_allowed"
    CAPTURE_BLOCKED = "capture_blocked"
    MOVED = "moved"
    ERROR = "error"


@dataclass(frozen=True)
class Failed:
    reason: Failure
    nodes: tuple[Node, ...] = ()
    detail: str | None = None


def find(screen: Sequence[Node], selector: Selector) -> list[Node]:
    inside = [True] * len(screen)
    found: list[int] = []
    for step in selector:
        wanted = [
            (field, value)
            for field in FIELDS.values()
            if (value := getattr(step, field)) is not None
        ]
        found = [
            place
            for place, node in enumerate(screen)
            if inside[place]
            and all(getattr(node, field) == value for field, value in wanted)
        ]
        if step.index is not None:
            found = found[step.index : step.index + 1]
        chosen = set(found)
        inside = []
        for node in screen:
            under = node.parent is not None and (
                node.parent in chosen or inside[node.parent]
            )
            inside.append(under)
    return [screen[place] for place in found]


def forest(screen: Sequence[Node], picked: Sequence[Node]) -> list[Node]:
    places = {id(node): place for place, node in enumerate(picked)}

    def nearest(node: Node) -> int | None:
        above = node.parent
        while above is not None and id(screen[above]) not in places:
            above = screen[above].parent
        return None if above is None else places[id(screen[above])]

    return [replace(node, parent=nearest(node)) for node in picked]


def of_apps(screen: Sequence[Node], apps: Container[str]) -> list[Node]:
    return forest(screen, [node for node in screen if node.package in apps])


def readable(
    screen: Sequence[Node], within: Selector | None, every: bool
) -> list[Node]:
    nodes = screen if within is None else find(screen, (*within, Step()))
    if not every:
        nodes = [node for node in nodes if node.text or node.desc or node.res_id]
    return forest(screen, nodes)


def pick(screen: Sequence[Node], selector: Selector) -> Node | Failed:
    found = forest(screen, find(screen, selector))
    if not found:
        return Failed(Failure.NO_MATCH)
    if len(found) > 1:
        return Failed(Failure.AMBIGUOUS, nodes=tuple(found))
    return found[0]


def pick_enabled(screen: Sequence[Node], selector: Selector) -> Node | Failed:
    node = pick(screen, selector)
    if isinstance(node, Node) and not node.enabled:
        return Failed(Failure.DISABLED, nodes=(node,))
    return node


def node_json(node: Node) -> dict[str, Any]:
    return {
        "class": node.class_name,
        "res_id": node.res_id,
        "text": node.text,
        "desc": node.desc,
        "bounds": list(node.bounds),
        "clickable": node.clickable,
        "long_clickable": node.long_clickable,
        "enabled": node.enabled,
        "checkable": node.checkable,
        "checked": node.checked,
        "selected": node.selected,
        "parent": node.parent,
    }


def sized(node: dict[str, Any]) -> bool:
    left, top, right, bottom = node["bounds"]
    return right > left and bottom > top


def acts(node: dict[str, Any]) -> bool:
    return sized(node) and (
        node["clickable"]
        or node["long_clickable"]
        or node["checkable"]
        or node["class"].endswith("EditText")
    )


def screen_json(nodes: Sequence[Node]) -> dict[str, Any]:
    return {
        "nodes": [node_json(node) for node in nodes],
        "package": nodes[0].package if nodes else "",
    }


def kept_json(nodes: Sequence[Node]) -> dict[str, Any]:
    app = nodes[0].package if nodes else ""
    kept = [
        node_json(node)
        | {
            "text": "" if node.password else node.text,
            "package": "" if node.package == app else node.package,
            "password": node.password,
        }
        for node in nodes
    ]
    shown = [
        {
            name: value
            for name, value in node.items()
            if value is not None and value is not False and value != ""
        }
        for node in kept
    ]
    return {"app": app, "nodes": shown}


def failed_json(failed: Failed) -> dict[str, Any]:
    message: dict[str, Any] = {"outcome": "failed", "reason": failed.reason}
    if failed.nodes:
        message["nodes"] = [node_json(node) for node in failed.nodes]
    if failed.detail is not None:
        message["detail"] = failed.detail
    return message
