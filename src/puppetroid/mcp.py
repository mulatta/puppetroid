import asyncio
import base64
import email.message
import hashlib
import hmac
import json
import math
import socket
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import phone
from .adapter import MAX_REQUEST, SOCKET, Connection, Refused, connect
from .audit import MAX_REF
from .script import WAIT, Device, Element, Failed, Selector, Unsupported, _write
from .script import _selector as step

MODERN = ("2026-07-28",)
HANDSHAKE = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
VERSION = "io.modelcontextprotocol/protocolVersion"
CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = "io.modelcontextprotocol/serverInfo"
SERVER = {"name": "puppetroid", "version": "0.1.0"}
CAPABILITIES = {"tools": {"listChanged": False}}
CACHE = {"ttlMs": 0, "cacheScope": "private"}
PATH = "/mcp"
WRITES = frozenset(
    {
        "app.start",
        "screen.scroll",
        "input.tap",
        "input.text",
        "input.key",
        "input.swipe",
    }
)
READS = frozenset({"screen.read", "screen.wait"})
HASH_PREFIX = "sha256:"
NAME = 80
BUDGET = 3000
REFS = 4096
INSTRUCTIONS = (
    "Drive one Android phone. Read the screen with nodes before the first"
    " write: a write acts only on a screen that you read after the last"
    " write. Each write shows the screen after it comes to rest, which counts"
    " as a read: only the lines that changed since the last screen you saw"
    " when they are few, or the whole screen. Name the node of a write by its"
    " ref, the number in brackets on a screen you read, or by a selector."
)
UNREAD = (
    "Read the screen with nodes first. A write acts only on a screen that you"
    " read after the last write."
)
STALE = (
    "The screen changed since your last read: another writer acted on the"
    " phone. Read it again with nodes, then act on what it shows."
)
UNKNOWN = (
    "unknown: the phone may still have done it. Read the screen with nodes"
    " before you act again."
)
CLOSED = "The owner closed the known popup {} before this write, which did not run."
UNREAD_AFTER = (
    "The screen after {} was not read. Read it with nodes before the next write."
)
NO_REF = (
    "No screen you read lately has a ref {}. Read the screen with nodes, and"
    " name a node by a ref that it shows."
)
SAME = "The screen after {}, {}, shows the same lines as your last screen."
CHANGED = (
    "The screen after {}, {}, as changes since your last screen (- gone, + new;"
    " {} other lines unchanged):"
)
LEFT_OUT = "{} lines left out here. Read them with nodes within a node that holds them."
TOO_LARGE = (
    "The screen after {} is too large for one answer. Read it with nodes within"
    " a node that holds a part of it before the next write."
)

type Message = dict[str, Any]
type Headers = email.message.Message
type Call = Callable[..., Any]


def read_token_hash(value: str) -> bytes:
    digest = value.removeprefix(HASH_PREFIX)
    if not value.startswith(HASH_PREFIX) or len(digest) != 64:
        raise ValueError("the token hash is not sha256: and 64 hex digits")
    return bytes.fromhex(digest)


class Unread(Exception):
    pass


class Invalid(Exception):
    pass


class Link:
    def __init__(self, adapter: str, path: Path):
        self.adapter = adapter
        self.path = path
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.lock = threading.Lock()
        self.connection: Connection | None = None

    def run[T](self, work: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(work, self.loop).result()

    def connected(self) -> Connection:
        with self.lock:
            if self.connection is None:
                self.connection = self.run(connect(self.adapter, self.path))
            return self.connection

    def call(self, op: str, ref: str, **args: Any) -> Any:
        connection = self.connected()
        try:
            return self.run(connection.call(op, ref=ref, **args))
        except ConnectionError:
            with self.lock:
                if self.connection is connection:
                    self.connection = None
            raise

    def close(self) -> None:
        with self.lock:
            if self.connection is not None:
                self.run(self.connection.close())
                self.connection = None
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()
        self.loop.close()


class Refs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.numbers: OrderedDict[str, int] = OrderedDict()
        self.selectors: dict[int, Selector] = {}
        self.last = 0

    def number(self, nodes: list[Message], scope: Selector | None) -> list[Message]:
        found = identities(nodes, scope)
        with self.lock:
            numbered = []
            for node, identity in zip(nodes, found, strict=True):
                if identity is None:
                    numbered.append(node)
                    continue
                key = json.dumps(identity, ensure_ascii=False, sort_keys=True)
                if key in self.numbers:
                    self.numbers.move_to_end(key)
                else:
                    self.last += 1
                    self.numbers[key] = self.last
                    self.selectors[self.last] = identity
                numbered.append(node | {"ref": self.numbers[key]})
            while len(self.numbers) > REFS:
                _, dropped = self.numbers.popitem(last=False)
                del self.selectors[dropped]
            return numbered

    def selector(self, ref: int) -> Selector:
        with self.lock:
            if ref not in self.selectors:
                raise Invalid(NO_REF.format(ref))
            return self.selectors[ref]


@dataclass(frozen=True)
class Shown:
    package: str
    within: Selector | None
    lines: list[str]


def _whole(package: str, within: Selector | None, lines: list[str]) -> Shown | None:
    return Shown(package, within, lines) if len("\n".join(lines)) <= BUDGET else None


@dataclass
class Agent:
    seen: int | None = None
    refs: Refs = field(default_factory=Refs)
    shown: Shown | None = None


@dataclass(frozen=True)
class Caller:
    link: Link
    agent: Agent
    record: str
    full: bool = False

    def __call__(self, op: str, **args: Any) -> Any:
        agent = self.agent
        before = agent.shown
        if op in WRITES:
            seen, agent.seen = agent.seen, None
            if seen is None:
                raise Unread(UNREAD)
            args |= {"seen": seen, "then": "read"}
        result = self.link.call(op, self.record, **args)
        if op in READS and args.get("until") != "idle":
            agent.seen = result["version"]
        if op == "screen.read":
            within = args.get("within")
            result["nodes"] = agent.refs.number(result["nodes"], within)
            agent.shown = _whole(result["package"], within, _lines(result["nodes"]))
        if op in WRITES:
            agent.shown = None
        if "screen" in result:
            screen = result["screen"]
            agent.seen = screen["version"]
            screen["nodes"] = agent.refs.number(screen["nodes"], None)
            agent.shown = _whole(screen["package"], None, _lines(screen["nodes"]))
            if (
                not self.full
                and result["outcome"] == "done"
                and before is not None
                and before.within is None
                and before.package == screen["package"]
            ):
                screen["before"] = before.lines
        return result

    def node(self, arguments: Message, own: frozenset[str]) -> Selector:
        if "ref" not in arguments:
            return selector(arguments, own)
        if arguments.keys() - own - {"ref"}:
            raise Invalid("give a ref or a selector, not both")
        ref = arguments["ref"]
        if not isinstance(ref, int) or isinstance(ref, bool):
            raise Invalid("ref is not a whole number")
        if self.agent.seen is None:
            raise Unread(UNREAD)
        return self.agent.refs.selector(ref)


def _name(node: Message) -> str:
    return " ".join(dict.fromkeys(v for v in (node["text"], node["desc"]) if v))


def _sized(node: Message) -> bool:
    left, top, right, bottom = node["bounds"]
    return right > left and bottom > top


def _acts(node: Message) -> bool:
    return _sized(node) and (
        node["clickable"]
        or node["long_clickable"]
        or node["checkable"]
        or node["class"].endswith("EditText")
    )


def _role(node: Message, acts: bool) -> str:
    kind = node["class"].rsplit(".", 1)[-1]
    if kind.endswith("EditText"):
        return "textbox"
    if "Switch" in kind:
        return "switch"
    if node["checkable"]:
        return "checkbox"
    if acts:
        return "button"
    return "image" if kind.endswith("ImageView") else "text"


def _line(node: Message, acts: bool, name: str, ref: int | None) -> str:
    parts = [_role(node, acts)]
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


def _step(node: phone.Node) -> Selector:
    values = {
        "text": node.text,
        "desc": node.desc,
        "res_id": node.res_id,
        "class": node.class_name,
    }
    return {key: value for key, value in values.items() if value}


def _identity(screen: list[phone.Node], place: int) -> Selector:
    node = screen[place]
    path: list[Selector] = []
    above = node.parent
    while above is not None:
        step = _step(screen[above])
        if step.keys() - {"class"}:
            path.append(step)
        above = screen[above].parent
    identity = _step(node)
    for step in path:
        identity = _under(identity, step)
    return identity


def _under(wanted: Selector, scope: Selector | None) -> Selector:
    if scope is None:
        return wanted
    inner = wanted.get("within")
    return wanted | {"within": scope if inner is None else _under(inner, scope)}


def _indexed(wanted: Selector | None) -> bool:
    return wanted is not None and ("index" in wanted or _indexed(wanted.get("within")))


def identities(nodes: list[Message], scope: Selector | None) -> list[Selector | None]:
    screen = [
        phone.Node(
            text=node["text"],
            desc=node["desc"],
            res_id=node["res_id"],
            class_name=node["class"],
            package="",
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
    found: list[Selector | None] = []
    for place, node in enumerate(nodes):
        if not _acts(node):
            found.append(None)
            continue
        identity: Selector | None = _identity(screen, place)
        if not (identity and _names_one(screen, identity)):
            identity = _inner(screen, place)
        found.append(None if identity is None else _under(identity, scope))
    return found


def _names_one(screen: list[phone.Node], wanted: Selector) -> bool:
    return len(phone.find(screen, phone.parse_selector(wanted, "ref"))) == 1


def _presses(node: phone.Node) -> bool:
    return (
        node.clickable
        or node.long_clickable
        or node.checkable
        or node.class_name.endswith("EditText")
    )


def _inner(screen: list[phone.Node], row: int) -> Selector | None:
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
            if _names_one(screen, identity):
                return identity
    return None


def _take(lines: list[str], room: int) -> list[str]:
    taken: list[str] = []
    used = -1
    for line in lines:
        used += len(line) + 1
        if used > room:
            break
        taken.append(line)
    return taken


def _fit(lines: list[str]) -> list[str]:
    if len("\n".join(lines)) <= BUDGET:
        return lines
    head = _take(lines, BUDGET * 4 // 5)
    tail = _take(lines[::-1], BUDGET // 5)[::-1]
    return [*head, LEFT_OUT.format(len(lines) - len(head) - len(tail)), *tail]


def _lines(nodes: list[Message]) -> list[str]:
    acts = [_acts(node) for node in nodes]
    names = [_name(node) if _sized(node) else "" for node in nodes]
    holders: list[int | None] = []
    for node in nodes:
        parent = node["parent"]
        holders.append(parent if parent is None or acts[parent] else holders[parent])
    inner: dict[int, list[str]] = defaultdict(list)
    for place, holder in enumerate(holders):
        if holder is not None and not acts[place] and names[place]:
            inner[holder].append(names[place])
    lines: list[str] = []
    for place, node in enumerate(nodes):
        name, holder = names[place], holders[place]
        if acts[place]:
            label = name or " ".join(inner[place])
            lines.append(_line(node, True, label, node.get("ref")))
        elif name and (holder is None or (names[holder] and name not in names[holder])):
            lines.append(_line(node, False, name, None))
    return lines


def show(nodes: list[Message]) -> str:
    found = _lines(nodes)
    return "\n".join(_fit(found)) if found else "no node"


def _changes(before: list[str], now: list[str]) -> list[str]:
    changed: list[str] = []
    matcher = SequenceMatcher(None, before, now, autojunk=False)
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag != "equal":
            changed += [f"- {line}" for line in before[start:end]]
            changed += [f"+ {line}" for line in now[new_start:new_end]]
    return changed


def _flag(arguments: Message, name: str, default: bool) -> bool:
    value = arguments.get(name, default)
    if not isinstance(value, bool):
        raise Invalid(f"{name} is not a boolean")
    return value


def _string(arguments: Message, name: str) -> str:
    value = arguments.get(name)
    if not isinstance(value, str):
        raise Invalid(f"{name} is not a string")
    return value


def selector(arguments: Message, own: frozenset[str]) -> Selector:
    keys = {key: value for key, value in arguments.items() if key not in own}
    within = keys.pop("within", None)
    if within is not None and not isinstance(within, dict):
        raise Invalid("within is not a selector")
    try:
        return step(keys, None if within is None else selector(within, frozenset()))
    except Unsupported as e:
        raise Invalid(str(e)) from None


def after(result: Message, event: str = "it") -> str:
    screen = result.get("screen")
    if screen is None:
        unread = TOO_LARGE if result.get("unread") == "too_large" else UNREAD_AFTER
        return unread.format(event)
    state = "at rest" if screen["rested"] else "still changing"
    now = _lines(screen["nodes"])
    whole = f"The screen after {event}, {state}:"
    before = screen.get("before")
    if before is not None:
        changed = _changes(before, now)
        if not changed:
            return SAME.format(event, state)
        added = sum(line.startswith("+") for line in changed)
        head = CHANGED.format(event, state, len(now) - added)
        if 2 * len("\n".join((head, *changed))) <= len("\n".join((whole, *now))):
            return "\n".join((head, *changed))
    return f"{whole}\n{show(screen['nodes'])}"


def nodes(call: Call, arguments: Message) -> str:
    within = arguments.get("within")
    if within is not None and not isinstance(within, dict):
        raise Invalid("within is not a selector")
    if within is None:
        found = Device(call).nodes(all=True)
    else:
        found = Element(call, selector(within, frozenset())).nodes(all=True)
    return show(found)


def click(call: Caller, arguments: Message) -> str:
    found = call.node(arguments, frozenset())
    return f"done. {after(_write(call, 'input.tap', selector=found))}"


def long_click(call: Caller, arguments: Message) -> str:
    found = call.node(arguments, frozenset())
    tapped = _write(call, "input.tap", selector=found, long=True)
    return f"done. {after(tapped)}"


def set_text(call: Caller, arguments: Message) -> str:
    text = _string(arguments, "text")
    found = call.node(arguments, frozenset({"text"}))
    return f"done. {after(_write(call, 'input.text', selector=found, text=text))}"


def _timeout(arguments: Message) -> float:
    timeout = arguments.get("timeout", WAIT)
    if not isinstance(timeout, int | float) or isinstance(timeout, bool) or timeout < 0:
        raise Invalid("timeout is not a number of seconds")
    return timeout


def wait(call: Call, arguments: Message) -> str:
    exists = _flag(arguments, "exists", True)
    timeout = _timeout(arguments)
    found = selector(arguments, frozenset({"exists", "timeout"}))
    met = Element(call, found).wait(exists=exists, timeout=math.ceil(timeout))
    return "present" if met == exists else "absent"


def wait_idle(call: Call, arguments: Message) -> str:
    rested = Device(call).wait_idle(timeout=_timeout(arguments))
    return "at rest" if rested else "still changing"


def scroll(call: Call, arguments: Message) -> str:
    container = arguments.get("container")
    if not isinstance(container, dict):
        raise Invalid("container is not a selector")
    scrolled = _write(
        call,
        "screen.scroll",
        container=selector(container, frozenset()),
        target=selector(arguments, frozenset({"container", "direction"})),
        direction=arguments.get("direction", "vertical"),
    )
    return f"{'in view' if scrolled['found'] else 'not in view'}. {after(scrolled)}"


def swipe(call: Caller, arguments: Message) -> str:
    found = call.node(arguments, frozenset({"direction"}))
    swiped = _write(
        call, "input.swipe", selector=found, direction=arguments.get("direction")
    )
    return f"done. {after(swiped)}"


def info(call: Call, arguments: Message) -> str:
    window = call("screen.info")
    return (
        f"{window['width']}x{window['height']}, rotation {window['rotation']},"
        f" {window['package']} in front"
    )


def press(call: Call, arguments: Message) -> str:
    pressed = _write(call, "input.key", key=_string(arguments, "key"))
    return f"done. {after(pressed)}"


def app_start(call: Call, arguments: Message) -> str:
    package, url = arguments.get("package_name"), arguments.get("url")
    if package is None and url is None:
        raise Invalid("give package_name, url, or both")
    for name, value in (("package_name", package), ("url", url)):
        if value is not None and not isinstance(value, str):
            raise Invalid(f"{name} is not a string")
    given = {"package": package, "url": url}
    started = _write(
        call,
        "app.start",
        **{name: value for name, value in given.items() if value is not None},
    )
    return f"done. {after(started)}"


SELECTOR: Message = {
    "text": {"type": "string", "description": "the node's text"},
    "description": {"type": "string", "description": "the node's content description"},
    "resourceId": {"type": "string", "description": "the node's resource ID"},
    "className": {"type": "string", "description": "the node's full class name"},
    "packageName": {"type": "string"},
    "instance": {
        "type": "integer",
        "minimum": 0,
        "description": "which of several matches, in the order of nodes, from 0",
    },
    "within": {
        "type": "object",
        "description": "a selector, with the same fields, of a node that holds this one",
    },
}


FULL: Message = {
    "type": "boolean",
    "default": False,
    "description": "show the whole screen after the write, not only the lines"
    " that changed",
}


REF: Message = {
    "type": "integer",
    "minimum": 1,
    "description": "the number in brackets of a node on a screen you read,"
    " in place of a selector",
}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: Message
    required: tuple[str, ...]
    run: Callable[[Caller, Message], str]
    writes: bool = False

    def listed(self) -> Message:
        schema: Message = {
            "type": "object",
            "properties": self.properties | ({"full": FULL} if self.writes else {}),
            "additionalProperties": False,
        }
        if self.required:
            schema["required"] = list(self.required)
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": schema,
        }


TOOLS = {
    tool.name: tool
    for tool in (
        Tool(
            "nodes",
            "Read the window in front, in document order: a line for each node"
            " that can be tapped, edited or checked, with its role (button,"
            " textbox, checkbox or switch), its name, a number in brackets and"
            " its states, and a line for each text or image outside such a"
            " node. A button without a name of its own is named by the texts"
            " inside it. hint names a node that has no name by its resource ID."
            " The number is the node's ref, which click, long_click and"
            " set_text take, and the node keeps it in later reads. A node that"
            " acts has no number when no selector names it or a text inside it"
            " alone: name it by a selector instead. Each write needs a"
            " read after the last write, and each write shows the screen after"
            " it in these lines: only the lines that changed since the last"
            " screen you saw, marked - and +, when they are fewer than half of"
            " it and the app in front is the same, or else the whole screen.",
            {"within": SELECTOR["within"]},
            (),
            nodes,
        ),
        Tool(
            "click",
            "Tap the node of ref, or the one node that the selector names.",
            {"ref": REF, **SELECTOR},
            (),
            click,
            writes=True,
        ),
        Tool(
            "long_click",
            "Press the node of ref, or the one node that the selector names, for"
            " a second.",
            {"ref": REF, **SELECTOR},
            (),
            long_click,
            writes=True,
        ),
        Tool(
            "set_text",
            "Replace the content of the field of ref, or of the one field that"
            " the selector names. A selector names the field by resourceId,"
            " description, className, instance or within, since text is what"
            " goes in.",
            {
                "ref": REF,
                **{key: value for key, value in SELECTOR.items() if key != "text"},
                "text": {"type": "string", "description": "the text to put in"},
            },
            ("text",),
            set_text,
            writes=True,
        ),
        Tool(
            "wait",
            "Wait until the node that the selector names is present, or absent"
            " with exists false, and say which it is at the end.",
            {
                **SELECTOR,
                "exists": {"type": "boolean", "default": True},
                "timeout": {"type": "number", "minimum": 0, "default": WAIT},
            },
            (),
            wait,
        ),
        Tool(
            "wait_idle",
            "Wait until the screen comes to rest, when no window has changed"
            " for a second, and say whether it did before the timeout. A list"
            " or a web page may draw for seconds after its screen opens. This"
            " is no read: read with nodes after it to see the screen.",
            {"timeout": {"type": "number", "minimum": 0, "default": WAIT}},
            (),
            wait_idle,
        ),
        Tool(
            "scroll",
            "Scroll the list that container names until the node that the"
            " selector names is in view, and say whether it is. A node out of"
            " view is not in nodes. The list first scrolls back to its"
            " beginning unless the node is in view already, and it goes at"
            " most 30 swipes each way. A list that scrolls sideways, such as a"
            " row of cards or a pager, needs direction horizontal.",
            {
                **SELECTOR,
                "container": {
                    "type": "object",
                    "description": "a selector, with the same fields, of the list",
                },
                "direction": {
                    "type": "string",
                    "enum": ["vertical", "horizontal"],
                    "default": "vertical",
                },
            },
            ("container",),
            scroll,
            writes=True,
        ),
        Tool(
            "swipe",
            "Swipe once across the node of ref, or the one node that the"
            " selector names, such as a pager, a row of cards or a list."
            " direction is the way the finger moves: left brings in what lies"
            " to the right, such as the next page, and up brings in what lies"
            " below. The swipe spans the node it names, so name the list by"
            " resourceId or className for a full swipe; a text inside it gets"
            " a swipe as short as the text. To bring a node you can name into"
            " view, use scroll.",
            {
                "ref": REF,
                **SELECTOR,
                "direction": {
                    "type": "string",
                    "enum": ["left", "right", "up", "down"],
                },
            },
            ("direction",),
            swipe,
            writes=True,
        ),
        Tool(
            "info",
            "Say the window's size in pixels, its rotation in quarter turns, and"
            " the package of the app in front. It is no read: a write still"
            " needs nodes first.",
            {},
            (),
            info,
        ),
        Tool(
            "press",
            "Press a key.",
            {"key": {"type": "string", "enum": ["home", "back", "enter"]}},
            ("key",),
            press,
            writes=True,
        ),
        Tool(
            "app_start",
            "Start an app on its first screen, or open a link with url, in the"
            " app of package_name when it is given.",
            {
                "package_name": {"type": "string"},
                "url": {
                    "type": "string",
                    "description": "a link with its scheme, such as https:",
                },
            },
            (),
            app_start,
            writes=True,
        ),
    )
}


def _failure(e: Failed) -> str:
    if e.reason == "stale":
        popup = e.result.get("popup")
        if popup is None:
            return STALE
        closed = CLOSED.format(json.dumps(popup, ensure_ascii=False))
        return f"{closed}\n{after(e.result, 'the popup closed')}"
    if e.reason == "unknown":
        return UNKNOWN
    said = str(e)
    if e.reason == "ambiguous":
        found = e.result.get("nodes", [])
        candidates = (
            f"instance={instance}: {_line(node, _acts(node), _name(node), None)}"
            for instance, node in enumerate(found)
        )
        head = (
            f"{e}: the selector names {len(found)} nodes. Add instance, or"
            " within a node that holds only one."
        )
        said = "\n".join((head, *candidates))
    return f"{said}\n{after(e.result)}"


@dataclass(frozen=True)
class Mcp:
    link: Link
    clients: Mapping[str, bytes]
    agents: Mapping[str, Agent]

    def client(self, header: str | None) -> str | None:
        if header is None or not header.startswith("Bearer "):
            return None
        given = hashlib.sha256(header.removeprefix("Bearer ").encode()).digest()
        found = None
        for name, digest in self.clients.items():
            if hmac.compare_digest(given, digest):
                found = name
        return found

    def answer(
        self, client: str, request: Message, headers: Headers
    ) -> tuple[HTTPStatus, Message]:
        id = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}
        if not isinstance(params, dict):
            return HTTPStatus.OK, _error(id, -32602, "params is not an object")
        modern = _modern(params, headers)
        if modern and (refused := _refused(method, params, headers)) is not None:
            return HTTPStatus.BAD_REQUEST, {
                "jsonrpc": "2.0",
                "id": id,
                "error": refused,
            }
        result: Message
        match method, modern:
            case "initialize", False:
                asked = params.get("protocolVersion")
                result = {
                    "protocolVersion": asked if asked in HANDSHAKE else HANDSHAKE[-1],
                    "capabilities": CAPABILITIES,
                    "serverInfo": SERVER,
                    "instructions": INSTRUCTIONS,
                }
            case "ping", False:
                result = {}
            case "server/discover", True:
                result = {
                    "supportedVersions": list(MODERN),
                    "capabilities": CAPABILITIES,
                    "instructions": INSTRUCTIONS,
                    **CACHE,
                }
            case "tools/list", _:
                result = {"tools": [t.listed() for t in TOOLS.values()]}
                if modern:
                    result |= CACHE
            case "tools/call", _:
                name = params.get("name")
                tool = TOOLS.get(name) if isinstance(name, str) else None
                if tool is None:
                    return HTTPStatus.OK, _error(id, -32602, f"no tool {name!r}")
                arguments = params.get("arguments") or {}
                if not isinstance(arguments, dict):
                    return HTTPStatus.OK, _error(
                        id, -32602, "arguments is not an object"
                    )
                ref = f"{client}:{json.dumps(id)}"[:MAX_REF]
                call = Caller(self.link, self.agents[client], ref)
                result = self.call(tool, call, arguments)
            case _:
                status = HTTPStatus.NOT_FOUND if modern else HTTPStatus.OK
                return status, _error(id, -32601, f"no method {method!r}")
        if modern:
            result |= {"resultType": "complete", "_meta": {SERVER_INFO: SERVER}}
        return HTTPStatus.OK, _result(id, result)

    def call(self, tool: Tool, call: Caller, arguments: Message) -> Message:
        try:
            if tool.writes:
                call = replace(call, full=_flag(arguments, "full", False))
                arguments = {k: v for k, v in arguments.items() if k != "full"}
            text, error = tool.run(call, arguments), False
        except Failed as e:
            text, error = _failure(e), True
        except (Unread, Invalid, Refused, ValueError) as e:
            text, error = str(e), True
        except ConnectionError as e:
            text, error = f"the owner is not reachable: {e}", True
        return {"content": [{"type": "text", "text": text}], "isError": error}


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


def _result(id: object, result: Message) -> Message:
    return {"jsonrpc": "2.0", "id": id, "result": result}


def _error(id: object, code: int, message: str) -> Message:
    return {"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], mcp: Mcp) -> None:
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)
        self.mcp = mcp

    def close(self) -> None:
        self.mcp.link.close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self._send(HTTPStatus.METHOD_NOT_ALLOWED, None, Allow="POST")

    def do_DELETE(self) -> None:
        self._send(HTTPStatus.METHOD_NOT_ALLOWED, None, Allow="POST")

    def do_POST(self) -> None:
        assert isinstance(self.server, Server)
        mcp = self.server.mcp
        length = self.headers.get("Content-Length") or "0"
        if not length.isascii() or not length.isdigit():
            self.close_connection = True
            self._send(HTTPStatus.BAD_REQUEST, None)
            return
        length = int(length)
        if length > MAX_REQUEST:
            self.close_connection = True
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, None)
            return
        body = self.rfile.read(length)
        if self.path != PATH:
            self._send(HTTPStatus.NOT_FOUND, None)
            return
        if self.headers.get("Origin") is not None:
            self._send(HTTPStatus.FORBIDDEN, None)
            return
        client = mcp.client(self.headers.get("Authorization"))
        if client is None:
            self._send(HTTPStatus.UNAUTHORIZED, None, **{"WWW-Authenticate": "Bearer"})
            return
        try:
            request = json.loads(body)
        except ValueError:
            self._send(HTTPStatus.BAD_REQUEST, _error(None, -32700, "not JSON"))
            return
        if not isinstance(request, dict):
            self._send(HTTPStatus.BAD_REQUEST, _error(None, -32600, "not one request"))
            return
        if "method" not in request or "id" not in request:
            self._send(HTTPStatus.ACCEPTED, None)
            return
        self._send(*mcp.answer(client, request, self.headers))

    def _send(self, status: HTTPStatus, body: Message | None, **headers: str) -> None:
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(
    adapter: str,
    address: tuple[str, int],
    clients: Mapping[str, bytes],
    path: Path = SOCKET,
) -> Server:
    link = Link(adapter, path)
    try:
        link.connected()
        agents = {name: Agent() for name in clients}
        server = Server(address, Mcp(link, clients, agents))
    except BaseException:
        link.close()
        raise
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
