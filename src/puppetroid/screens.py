import asyncio
import json
import secrets
import zlib
from collections import OrderedDict, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from .adapter.nodes import Node
from .adapter.request import Message, RequestError, arg
from .adapter.selector import FIELDS, parse_selector
from .audit import Witness
from .lines import acts
from .picture import Kept, Taken

SCREENS = 64
LETTERS = "bcdfghjkmnpqrstvwxz"

type Nodes = list[Message]
type Keys = list[str | None]
type Named = list[tuple[str, str]]
type Having = defaultdict[tuple[str, str], list[int]]


@dataclass(frozen=True)
class Shown:
    version: int
    package: str = ""
    record: int | None = None
    nodes: bytes | None = None
    elements: Mapping[str, int] = field(default_factory=dict)
    taken: Taken | None = None

    def before(self) -> Message | None:
        if self.nodes is None:
            return None
        nodes = json.loads(zlib.decompress(self.nodes))
        return {"package": self.package, "nodes": nodes}


def _packed(nodes: Nodes) -> bytes:
    return zlib.compress(json.dumps(nodes, ensure_ascii=False).encode())


class Screens:
    def __init__(self) -> None:
        self.shown: OrderedDict[str, Shown] = OrderedDict()
        self.last = 0

    def add(self, shown: Shown) -> str:
        name = _letters()
        while name in self.shown:
            name = _letters()
        self.shown[name] = shown
        while len(self.shown) > SCREENS:
            self.shown.popitem(last=False)
        return name

    def named(self, name: object) -> Shown:
        found = self.shown.get(name) if isinstance(name, str) else None
        if found is None:
            raise RequestError(
                "no screen that this client got lately has this name, so read again",
                "unknown_screen",
            )
        return found

    def number(self, nodes: Nodes, keys: Keys) -> dict[str, int]:
        known: dict[str, int] = {}
        for shown in self.shown.values():
            known.update(shown.elements)
        elements: dict[str, int] = {}
        for node, key in zip(nodes, keys, strict=True):
            if key is None:
                continue
            if key not in known:
                self.last += 1
                known[key] = self.last
            node["element"] = elements[key] = known[key]
        return elements

    def selector(self, element: int) -> Message:
        for shown in reversed(self.shown.values()):
            for key, number in shown.elements.items():
                if number == element:
                    return json.loads(key)
        raise RequestError(
            f"no screen that this client got lately has the element {element}, so read again",
            "unknown_element",
        )


@dataclass
class Naming(Witness):
    screens: Screens = field(default_factory=Screens)
    given: Shown | None = None
    taken: Taken | None = None
    read: Message | None = None
    got: Shown | None = None
    chained: bool = False
    left: int | None = None

    def adapted(self, args: Message) -> Message:
        given = self.given = self.screens.named(args.get("screen"))
        self.saw = given.record
        if args.get("element") is not None:
            if args.get("selector") is not None:
                raise RequestError("give an element or a selector, not both")
            args["selector"] = self.screens.selector(arg(args, "element", int))
        named = {k: v for k, v in args.items() if k not in ("screen", "element", "saw")}
        named["seen"] = given.version
        if named.get("then") == "name":
            self.chained = True
            del named["then"]
        if isinstance(named.get("at"), dict):
            if given.taken is None:
                raise RequestError("the screen is no picture", "no_picture")
            named["at"] = named["at"] | {"capture": args["screen"]}
        return named

    def refused(self, args: Message) -> None:
        named = args.get("screen")
        shown = self.screens.shown.get(named) if isinstance(named, str) else None
        self.saw = None if shown is None else shown.record

    def settled(self, result: object, record: int | None) -> bool:
        if self.got is None or self.read is None:
            return False
        after = result.get("screen") if isinstance(result, dict) else None
        if self.read is not result and self.read is not after:
            return False
        if self.showed_screen():
            if record is None:
                return False
            self.got = replace(self.got, record=record)
        self.read["name"] = self.screens.add(self.got)
        return True

    def picture(self, name: str) -> Kept | None:
        given = self.given
        if given is None or given.taken is None:
            return None
        return Kept(name, given.version, given.taken, given.record)

    async def answered(self, op: str, args: Message, result: Message) -> None:
        version = result.pop("version", self.left)
        if "screen" in result:
            screen = result["screen"]
            await self._named(screen, screen.pop("version"), None, True)
            before = None if self.given is None else self.given.before()
            if before is not None:
                screen["before"] = before
        elif version is None:
            return
        elif "outside_grant" in (result.get("unread"), result.get("reason")):
            self.read, self.got = result, Shown(version)
        elif op == "screen.read":
            within = args.get("within")
            whole = within is None and args.get("all") is True
            await self._named(result, version, within, whole)
        elif self.taken is not None:
            del result["capture"]
            self.read = result
            self.got = Shown(version, result["package"], taken=self.taken)
        elif self.chained and (result.get("reason") != "stale" or "popup" in result):
            self.read, self.got = result, Shown(version)

    async def _named(
        self, read: Message, version: int, within: Message | None, whole: bool
    ) -> None:
        nodes, package = read["nodes"], read["package"]
        packages = self.shown["read"]["nodes"]
        keys = await asyncio.to_thread(_keys, nodes, package, packages, within)
        elements = self.screens.number(nodes, keys)
        self.read = read
        self.got = Shown(
            version,
            package=package,
            nodes=_packed(nodes) if whole else None,
            elements=elements,
        )


def _keys(nodes: Nodes, app: str, packages: Nodes, within: Message | None) -> Keys:
    named = [
        node | {"package": kept.get("package", app)}
        for node, kept in zip(nodes, packages, strict=True)
    ]
    return [
        json.dumps(identity, ensure_ascii=False, sort_keys=True)
        if identity and "package" in identity
        else None
        for identity in identities(named, within)
    ]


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


def _letters() -> str:
    return "".join(secrets.choice(LETTERS) for _ in range(5))
