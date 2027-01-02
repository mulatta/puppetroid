import json
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Any

NAME = 80

type Node = dict[str, Any]


def sized(node: Node) -> bool:
    left, top, right, bottom = node["bounds"]
    return right > left and bottom > top


def acts(node: Node) -> bool:
    return sized(node) and (
        node["clickable"]
        or node["long_clickable"]
        or node["checkable"]
        or node["class"].endswith("EditText")
    )


def name_of(node: Node) -> str:
    return " ".join(dict.fromkeys(v for v in (node["text"], node["desc"]) if v))


def _role(node: Node, acting: bool) -> str:
    kind = node["class"].rsplit(".", 1)[-1]
    if kind.endswith("EditText"):
        return "textbox"
    if "Switch" in kind:
        return "switch"
    if node["checkable"]:
        return "checkbox"
    if acting:
        return "button"
    return "image" if kind.endswith("ImageView") else "text"


def line_of(node: Node, acting: bool, name: str, ref: int | None) -> str:
    parts = [_role(node, acting)]
    if name:
        cut = name if len(name) <= NAME else f"{name[: NAME - 1]}…"
        parts.append(json.dumps(cut, ensure_ascii=False))
    if ref is not None:
        parts.append(f"[{ref}]")
    if not name and node["res_id"]:
        parts.append(f"hint={node['res_id'].rsplit('/', 1)[-1]}")
    for state, on in (
        ("checked", node["checked"]),
        ("selected", node["selected"]),
        ("disabled", not node["enabled"]),
    ):
        if on:
            parts.append(state)
    return " ".join(parts)


def screen_lines(nodes: list[Node]) -> list[str]:
    acting = [acts(node) for node in nodes]
    names = [name_of(node) if sized(node) else "" for node in nodes]
    holders: list[int | None] = []
    for node in nodes:
        parent = node["parent"]
        holders.append(parent if parent is None or acting[parent] else holders[parent])
    inner: dict[int, list[str]] = defaultdict(list)
    for place, holder in enumerate(holders):
        if holder is not None and not acting[place] and names[place]:
            inner[holder].append(names[place])
    found: list[str] = []
    for place, node in enumerate(nodes):
        name, holder = names[place], holders[place]
        if acting[place]:
            label = name or " ".join(inner[place])
            found.append(line_of(node, True, label, node.get("element")))
        elif name and (holder is None or (names[holder] and name not in names[holder])):
            found.append(line_of(node, False, name, None))
    return found


def changes(before: list[str], now: list[str]) -> list[str]:
    changed: list[str] = []
    matcher = SequenceMatcher(None, before, now, autojunk=False)
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag != "equal":
            changed += [f"- {line}" for line in before[start:end]]
            changed += [f"+ {line}" for line in now[new_start:new_end]]
    return changed
