from collections import defaultdict

from .adapter.nodes import Node, acts
from .adapter.request import Message
from .adapter.selector import FIELDS, parse_selector

type Nodes = list[Message]
type Named = list[tuple[str, str]]
type Having = defaultdict[tuple[str, str], list[int]]


def _step(node: Node) -> Message:
    values = {
        "text": node.text,
        "desc": node.desc,
        "res_id": node.res_id,
        "class": node.class_name,
        "package": node.package,
    }
    return {key: value for key, value in values.items() if value}


def _identity(screen: list[Node], place: int) -> Message:
    node = screen[place]
    path: Nodes = []
    above = node.parent
    while above is not None:
        step = _step(screen[above])
        if step.keys() - {"class", "package"}:
            path.append(step)
        above = screen[above].parent
    identity = _step(node)
    for step in path:
        identity = _under(identity, step)
    return identity


def _under(wanted: Message, scope: Message | None) -> Message:
    if scope is None:
        return wanted
    inner = wanted.get("within")
    return wanted | {"within": scope if inner is None else _under(inner, scope)}


def _indexed(wanted: Message | None) -> bool:
    return wanted is not None and ("index" in wanted or _indexed(wanted.get("within")))


def identities(nodes: Nodes, scope: Message | None) -> list[Message | None]:
    screen = [
        Node(
            text=node["text"],
            desc=node["desc"],
            res_id=node["res_id"],
            class_name=node["class"],
            package=node.get("package", ""),
            bounds=tuple(node["bounds"]),
            clickable=node["clickable"],
            long_clickable=node["long_clickable"],
            enabled=node["enabled"],
            checkable=node["checkable"],
            checked=node["checked"],
            selected=node["selected"],
            parent=node["parent"],
        )
        for node in nodes
    ]
    if _indexed(scope):
        return [None] * len(nodes)
    having = _having(screen)
    found: list[Message | None] = []
    for place, node in enumerate(nodes):
        if not acts(node):
            found.append(None)
            continue
        identity: Message | None = _identity(screen, place)
        if not (identity.keys() - {"package"} and _names_one(screen, having, identity)):
            identity = _inner(screen, having, place)
        found.append(None if identity is None else _under(identity, scope))
    return found


def _having(screen: list[Node]) -> Having:
    having: Having = defaultdict(list)
    for place, node in enumerate(screen):
        for name in FIELDS.values():
            having[name, getattr(node, name)].append(place)
    return having


def _names_one(screen: list[Node], having: Having, wanted: Message) -> bool:
    *around, own = (
        [(name, v) for name in FIELDS.values() if (v := getattr(step, name))]
        for step in parse_selector(wanted, "ref")
    )
    rarest = min((having[named] for named in own), key=len, default=range(len(screen)))
    found = (place for place in rarest if _matches(screen, place, own, around[::-1]))
    return next(found, None) is not None and next(found, None) is None


def _matches(screen: list[Node], place: int, own: Named, around: list[Named]) -> bool:
    def has(place: int, named: Named) -> bool:
        return all(getattr(screen[place], name) == value for name, value in named)

    if not has(place, own):
        return False
    above = screen[place].parent
    for named in around:
        while above is not None and not has(above, named):
            above = screen[above].parent
        if above is None:
            return False
        above = screen[above].parent
    return True


def _presses(node: Node) -> bool:
    return (
        node.clickable
        or node.long_clickable
        or node.checkable
        or node.class_name.endswith("EditText")
    )


def _inner(screen: list[Node], having: Having, row: int) -> Message | None:
    if screen[row].class_name.endswith("EditText") or not screen[row].enabled:
        return None
    left, top, right, bottom = screen[row].bounds
    covered = {row: False}
    for place in range(row + 1, len(screen)):
        node = screen[place]
        if node.parent not in covered:
            return None
        covered[place] = covered[node.parent] or _presses(node)
        x0, y0, x1, y1 = node.bounds
        x, y = (x0 + x1) // 2, (y0 + y1) // 2
        if (
            not covered[place]
            and (node.text or node.desc)
            and x1 > x0
            and y1 > y0
            and left <= x < right
            and top <= y < bottom
        ):
            identity = _identity(screen, place)
            if _names_one(screen, having, identity):
                return identity
    return None
