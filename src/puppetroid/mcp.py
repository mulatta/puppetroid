import json
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from .adapter import Refused, mcp
from .adapter.nodes import acts, sized
from .adapter.request import MAX_REF
from .adapter.screen import WAIT, Device, Element, Failed, Selector, Unsupported, ask
from .adapter.screen import selector as step
from .adapter.screen import write as _write

NAME = 80
BUDGET = 3000
READS = frozenset({"screen.read", "screen.wait", "screen.info", "screen.capture"})
INSTRUCTIONS = (
    "Drive one Android phone. Read the screen with nodes first. An answer that"
    " shows a screen names it with five letters after the word Screen. Each"
    " write has the argument screen: give it the name of the newest screen you"
    " got. The write runs only when no other write ran on the phone after that"
    " screen. Its answer shows the screen after it comes to rest under a new"
    " name, for your next write: only the lines that changed since the screen"
    " you named when they are few, or the whole screen. When the answer to a"
    " write never came, repeat it with the same screen: two writes never run"
    " on one screen. Name the node of a write by its ref, the number in"
    " brackets on a screen you read, or by a selector. The host may let you use"
    " some apps only, and may let you take pictures of some of these with capture,"
    " for what no node names, such as a place on a map. While another app is in front, an answer names a screen"
    " and shows nothing of the app: press home or start an app that you may use."
    " Between two of your calls the screen is kept for you for a while, and other"
    " programs wait for it. Call done when your task on the phone ends."
)
NO_SCREEN = (
    "Nothing was done: the argument screen is missing, mistyped or too old. It"
    " takes the five letters after Screen in the newest answer that shows one."
    " Read the screen with nodes and give the name in its first line."
)
STALE = (
    "Nothing was done: the screen changed after the one you named. Another"
    " write ran on the phone, maybe an earlier one of yours whose answer you"
    " did not get, or the phone was unplugged. Read the screen with nodes,"
    " then act on what it shows."
)
NO_PICTURE = (
    "Nothing was done: the screen you named is no picture. Take one with capture and"
    " give the name in its answer with a point of that picture."
)
OLD_PICTURE = (
    "Nothing was tapped: something ran on the phone, a window opened or closed, or the"
    " phone turned after your picture, or a newer picture was taken. Take a new one"
    " with capture, and give a point of that one."
)
CAPTURE = {
    "capture_not_allowed": "The host lets you use the app in front and not take"
    " pictures of it. Go on with nodes.",
    "capture_blocked": "The app in front, or a window over it, forbids pictures of"
    " the screen. Another try gives none either while it shows this. Go on with"
    " nodes.",
    "moved": "No picture was taken: another window came or went, or the phone turned"
    " meanwhile. Wait with wait_idle, then capture again.",
}
PICTURE = "Screen {} as a picture of {}x{} pixels, without the status bar."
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
REFUSED = {
    "unknown_screen": NO_SCREEN,
    "unknown_element": NO_REF,
    "no_picture": NO_PICTURE,
}
HIDDEN = (
    "an app is in front that you may not use, so nothing of it is shown. Go on"
    " from this screen with press and home, or with app_start and an app that you"
    " may use."
)
FREE = "Others may use the phone now."
HIDDEN_AFTER = "Screen {} after {}: {}"
SHOWN = "Screen {} after {}, {}:"
SAME = "Screen {} after {}, {}, shows the same lines as screen {}."
CHANGED = (
    "Screen {} after {}, {}, as changes since screen {} (- gone, + new; {}"
    " other lines unchanged):"
)
LEFT_OUT = "{} lines left out here. Read them with nodes within a node that holds them."
TOO_LARGE = (
    "The screen after {} is too large for one answer. Read it with nodes within"
    " a node that holds a part of it before the next write."
)

type Message = dict[str, Any]
type Call = Callable[..., Any]
type Ask = Callable[[str, str, Message], Message]


class Invalid(Exception):
    pass


@dataclass(frozen=True)
class Before:
    screen: str
    lines: list[str]


@dataclass(frozen=True)
class Caller:
    ask: Ask
    ref: str
    on: Message = field(default_factory=dict)
    full: bool = False

    def __call__(self, op: str, **args: Any) -> Any:
        result = self.ask(op, self.ref, args | self.on)
        screen = result.get("screen")
        if screen is not None:
            named = screen.pop("before", None)
            if (
                not self.full
                and result["outcome"] == "done"
                and named is not None
                and named["package"] == screen["package"]
                and _fits(lines := _lines(named["nodes"]))
            ):
                screen["before"] = Before(self.on["screen"], lines)
        return result


def _node(arguments: Message, own: frozenset[str]) -> Message:
    if "ref" not in arguments:
        return {"selector": selector(arguments, own)}
    if arguments.keys() - own - {"ref"}:
        raise Invalid("give a ref or a selector, not both")
    ref = arguments["ref"]
    if not isinstance(ref, int) or isinstance(ref, bool):
        raise Invalid("ref is not a whole number")
    return {"element": ref}


def _hidden(result: Message) -> bool:
    return "name" in result and "outside_grant" in (
        result.get("unread"),
        result.get("reason"),
    )


def _name(node: Message) -> str:
    return " ".join(dict.fromkeys(v for v in (node["text"], node["desc"]) if v))


def _role(node: Message, acting: bool) -> str:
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


def _line(node: Message, acting: bool, name: str, ref: int | None) -> str:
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


def _take(lines: list[str], room: int) -> list[str]:
    taken: list[str] = []
    used = -1
    for line in lines:
        used += len(line) + 1
        if used > room:
            break
        taken.append(line)
    return taken


def _fits(lines: list[str]) -> bool:
    return len("\n".join(lines)) <= BUDGET


def _fit(lines: list[str]) -> list[str]:
    if _fits(lines):
        return lines
    head = _take(lines, BUDGET * 4 // 5)
    tail = _take(lines[::-1], BUDGET // 5)[::-1]
    return [*head, LEFT_OUT.format(len(lines) - len(head) - len(tail)), *tail]


def _lines(nodes: list[Message]) -> list[str]:
    acting = [acts(node) for node in nodes]
    names = [_name(node) if sized(node) else "" for node in nodes]
    holders: list[int | None] = []
    for node in nodes:
        parent = node["parent"]
        holders.append(parent if parent is None or acting[parent] else holders[parent])
    inner: dict[int, list[str]] = defaultdict(list)
    for place, holder in enumerate(holders):
        if holder is not None and not acting[place] and names[place]:
            inner[holder].append(names[place])
    lines: list[str] = []
    for place, node in enumerate(nodes):
        name, holder = names[place], holders[place]
        if acting[place]:
            label = name or " ".join(inner[place])
            lines.append(_line(node, True, label, node.get("element")))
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
    if _hidden(result):
        return HIDDEN_AFTER.format(result["name"], event, HIDDEN)
    if screen is None:
        unread = TOO_LARGE if result.get("unread") == "too_large" else UNREAD_AFTER
        return unread.format(event)
    state = "at rest" if screen["rested"] else "still changing"
    name = screen["name"]
    now = _lines(screen["nodes"])
    whole = SHOWN.format(name, event, state)
    before = screen.get("before")
    if before is not None:
        changed = _changes(before.lines, now)
        if not changed:
            return SAME.format(name, event, state, before.screen)
        added = sum(line.startswith("+") for line in changed)
        head = CHANGED.format(name, event, state, before.screen, len(now) - added)
        if 2 * len("\n".join((head, *changed))) <= len("\n".join((whole, *now))):
            return "\n".join((head, *changed))
    return f"{whole}\n{show(screen['nodes'])}"


def nodes(call: Call, arguments: Message) -> str:
    within = arguments.get("within")
    if within is not None and not isinstance(within, dict):
        raise Invalid("within is not a selector")
    under = {} if within is None else {"within": selector(within, frozenset())}
    read = ask(call, "screen.read", lambda result: result, all=True, **under)
    return f"Screen {read['name']}:\n{show(read['nodes'])}"


def click(call: Call, arguments: Message) -> str:
    found = _node(arguments, frozenset())
    return f"done. {after(_write(call, 'input.tap', **found))}"


def long_click(call: Call, arguments: Message) -> str:
    found = _node(arguments, frozenset())
    tapped = _write(call, "input.tap", **found, long=True)
    return f"done. {after(tapped)}"


def _pixels(arguments: Message, name: str) -> int:
    value = arguments.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise Invalid(f"{name} is not a whole number of pixels")
    return value


@dataclass(frozen=True)
class Picture:
    said: str
    data: str


def capture(call: Call, arguments: Message) -> Picture:
    taken = ask(call, "screen.capture", lambda result: result)
    said = PICTURE.format(taken["name"], taken["width"], taken["height"])
    return Picture(said, taken["picture"])


def click_at(call: Call, arguments: Message) -> str:
    at = {axis: _pixels(arguments, axis) for axis in ("x", "y")}
    try:
        return f"done. {after(_write(call, 'input.tap', at=at))}"
    except Failed as e:
        if e.reason == "stale" and "popup" not in e.result:
            raise Invalid(OLD_PICTURE) from None
        raise


def set_text(call: Call, arguments: Message) -> str:
    text = _string(arguments, "text")
    found = _node(arguments, frozenset({"text"}))
    return f"done. {after(_write(call, 'input.text', **found, text=text))}"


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


def swipe(call: Call, arguments: Message) -> str:
    found = _node(arguments, frozenset({"direction"}))
    direction = arguments.get("direction")
    swiped = _write(call, "input.swipe", **found, direction=direction)
    return f"done. {after(swiped)}"


def info(call: Call, arguments: Message) -> str:
    window = ask(call, "screen.info", lambda result: result)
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


def done(call: Call, arguments: Message) -> str:
    call("screen.done")
    return FREE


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


SCREEN: Message = {
    "type": "string",
    "description": "the newest screen you got: the five letters after Screen in"
    " the answer that showed it",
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
    run: Callable[[Call, Message], str | Picture]
    writes: bool = False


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
            " The number is the node's ref, which click, long_click,"
            " set_text and swipe take, and the node keeps it in later reads. A node that"
            " acts has no number when no selector names it or a text inside it"
            " alone: name it by a selector instead. The first line names the"
            " screen, and a write takes that name as screen. Each write shows"
            " the screen after it in these lines under a new name: only the"
            " lines that changed since the screen you named, marked - and +,"
            " when they are fewer than half of it and the app in front is the"
            " same, or else the whole screen. A name lasts until the next"
            " write.",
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
            "capture",
            "Take a picture of the screen, for content that nodes does not name,"
            " such as a place on a map. For anything that nodes names, use nodes and"
            " click: a ref finds its node wherever it is, and a point does not."
            " The picture leaves out the status bar. The answer names the screen, for"
            " click_at with a point of the picture. The host allows this for some"
            " apps only, and an app can forbid it.",
            {},
            (),
            capture,
        ),
        Tool(
            "click_at",
            "Tap a point of the picture that capture gave you. Use click for"
            " anything that nodes names. x and y count the pixels of that picture"
            " from its upper left corner, and screen is the name in the answer of"
            " capture. Nothing is tapped when another write ran, a window opened or"
            " closed, or the phone turned after the picture. A change inside the same"
            " window is not noticed, such as a popup that the app draws itself, so"
            " take a new picture when the screen may have changed. Each tap needs a"
            " new picture too.",
            {
                "x": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "pixels from the left edge of the picture",
                },
                "y": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "pixels from the upper edge of the picture",
                },
            },
            ("x", "y"),
            click_at,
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
            " with exists false, and say which it is at the end. It shows no"
            " screen: the next write takes the name of the last one you got.",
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
            " or a web page may draw for seconds after its screen opens. It"
            " shows no screen: read with nodes after it to see one.",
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
            " the package of the app in front. It shows no screen: a write still"
            " needs the name of one.",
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
        Tool(
            "done",
            "Say that you are done with the phone, so that others can use its"
            " screen. Call it after the last step of your task, and before you ask a"
            " person or work for a while without the phone. Between two of your"
            " calls the screen is kept for you: other programs wait, and a file"
            " that one of them wants to send to a chat fails. That ends by"
            " itself some time after your last call. It also ends after some"
            " minutes of work in a row, so that others get their turn. You may"
            " go on after done: read the screen with nodes first. Calling it"
            " twice does no harm.",
            {},
            (),
            done,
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
    if e.reason == "outside_grant" and e.op in READS:
        return f"Screen {e.result['name']}: {HIDDEN}"
    if e.reason == "unknown":
        return UNKNOWN
    said = CAPTURE.get(e.reason, str(e))
    if e.op == "screen.capture":
        return said
    if e.reason == "ambiguous":
        found = e.result.get("nodes", [])
        candidates = (
            f"instance={instance}: {_line(node, acts(node), _name(node), None)}"
            for instance, node in enumerate(found)
        )
        head = (
            f"{e}: the selector names {len(found)} nodes. Add instance, or"
            " within a node that holds only one."
        )
        said = "\n".join((head, *candidates))
    return f"{said}\n{after(e.result)}"


def _run(tool: Tool, ask: Ask, ref: str, arguments: Message) -> Message:
    try:
        call = Caller(ask, ref)
        if tool.writes:
            if not isinstance(screen := arguments.get("screen"), str):
                raise Invalid(NO_SCREEN)
            on = {"screen": screen, "then": "read"}
            call = Caller(ask, ref, on, _flag(arguments, "full", False))
            arguments = {
                key: value
                for key, value in arguments.items()
                if key not in ("screen", "full")
            }
        said = tool.run(call, arguments)
        if isinstance(said, Picture):
            return mcp.image(said.said, said.data, "image/jpeg")
        return mcp.text(said)
    except Failed as e:
        return mcp.text(_failure(e), error=True)
    except Refused as e:
        known = REFUSED.get(e.reason or "")
        why = str(e) if known is None else known.format(arguments.get("ref"))
        return mcp.text(why, error=True)
    except (Invalid, ValueError) as e:
        return mcp.text(str(e), error=True)
    except ConnectionError as e:
        return mcp.text(f"the owner is not reachable: {e}", error=True)


def _served(tool: Tool, ask: Ask) -> mcp.Tool:
    properties, required = tool.properties, tool.required
    if tool.writes:
        properties = {"screen": SCREEN, **properties, "full": FULL}
        required = ("screen", *required)

    def run(call: mcp.Call) -> Message:
        ref = f"mcp:{json.dumps(call.id)}"[:MAX_REF]
        return _run(tool, ask, ref, call.arguments)

    return mcp.Tool(tool.name, tool.description, properties, required, run)


def tools(ask: Ask) -> list[mcp.Tool]:
    return [_served(tool, ask) for tool in TOOLS.values()]
