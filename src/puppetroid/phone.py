import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from typing import Any, NamedTuple

from .adapter.selector import Selector, Step
from .adb import Adb, TimedOut, reached
from .reconcile import USER, CommandFailed
from .uiautomator import CALL_TIMEOUT, SCROLL_TIMEOUT, MethodFailed, Unanswered

type Call = Callable[[str, list[Any], float], Any]
type Bounds = tuple[int, int, int, int]


class Attribute(NamedTuple):
    name: str
    server: str
    mask: int


PACKAGE = Attribute("package", "packageName", 0x080000)
ATTRIBUTES = (
    Attribute("text", "text", 0x01),
    Attribute("desc", "description", 0x40),
    Attribute("res_id", "resourceId", 0x200000),
    Attribute("class_name", "className", 0x10),
    PACKAGE,
)
INSTANCE = 0x01000000
NOT_FOUND = "UiObjectNotFoundException"

MAX_DEPTH = 1000
TAP_MS = 100
LONG_TAP_MS = 1000
SWIPE_MS = 300
STEP_MS = 5
SETTLE_MS = 2000
QUIET_MS = 1000
POLL = 0.5
CLOSE_TIMEOUT = 5
CLOSE_POLL = 0.1


@dataclass(frozen=True)
class Popup:
    app: str
    name: str
    when: Selector
    tap: Selector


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


@dataclass(frozen=True)
class Point:
    x: int
    y: int


class Key(IntEnum):
    HOME = 3
    BACK = 4
    ENTER = 66


class Until(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    IDLE = "idle"


class Axis(StrEnum):
    VERTICAL = "vertical"
    HORIZONTAL = "horizontal"


class Direction(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    UP = "up"
    DOWN = "down"


ACROSS: dict[Direction, tuple[tuple[float, float], tuple[float, float]]] = {
    Direction.LEFT: ((0.8, 0.5), (0.2, 0.5)),
    Direction.RIGHT: ((0.2, 0.5), (0.8, 0.5)),
    Direction.UP: ((0.5, 0.8), (0.5, 0.2)),
    Direction.DOWN: ((0.5, 0.2), (0.5, 0.8)),
}


class Failure(StrEnum):
    NO_MATCH = "no_match"
    AMBIGUOUS = "ambiguous"
    DISABLED = "disabled"
    NO_LAUNCHER = "no_launcher"
    NO_HANDLER = "no_handler"
    REJECTED = "rejected"
    OUTSIDE_GRANT = "outside_grant"
    ERROR = "error"


@dataclass(frozen=True)
class Done:
    pass


@dataclass(frozen=True)
class Failed:
    reason: Failure
    nodes: tuple[Node, ...] = ()
    detail: str | None = None


@dataclass(frozen=True)
class Unknown:
    pass


@dataclass(frozen=True)
class Scrolled:
    found: bool


@dataclass(frozen=True)
class Window:
    width: int
    height: int
    rotation: int
    package: str


type Outcome = Done | Failed | Unknown
type Launch = Callable[[str, str], Outcome]
type View = Callable[[str, str, str | None], Outcome]


@dataclass(frozen=True)
class Waited:
    met: bool
    nodes: list[Node] | None


class OutsideGrant(Exception):
    pass


class Confined:
    def __init__(self, call: Call, app: str, front: bool):
        self.app = app
        self._call = call
        self._front = front

    def __call__(self, method: str, params: list[Any], timeout: float) -> Any:
        if method == "deviceInfo":
            return self._look()
        if self._front:
            try:
                self._look()
            except Unanswered as e:
                raise CommandFailed(str(e)) from e
        return self._ask(
            method,
            [
                self._own(param) if isinstance(param, dict) else param
                for param in params
            ],
            timeout,
        )

    def _look(self) -> Any:
        match info := self._ask("deviceInfo", [], CALL_TIMEOUT):
            case {"currentPackageName": front} if front == self.app:
                return info
        raise OutsideGrant

    def _ask(self, method: str, params: list[Any], timeout: float) -> Any:
        try:
            return self._call(method, params, timeout)
        except MethodFailed as e:
            shown = NOT_FOUND if NOT_FOUND in str(e) else "it failed on the phone"
            raise MethodFailed(f"{method}: {shown}") from e

    def _own(self, selector: dict[str, Any]) -> dict[str, Any]:
        inner = [self._own(step) for step in selector["childOrSiblingSelector"]]
        return {
            **selector,
            "mask": selector["mask"] | PACKAGE.mask,
            PACKAGE.server: self.app,
            "childOrSiblingSelector": inner,
        }


def _node(element: ET.Element, parent: int | None) -> Node:
    left, top, right, bottom = map(int, re.findall(r"-?\d+", element.attrib["bounds"]))
    return Node(
        text=element.get("text", ""),
        desc=element.get("content-desc", ""),
        res_id=element.get("resource-id", ""),
        class_name=element.get("class", ""),
        package=element.get("package", ""),
        bounds=(left, top, right, bottom),
        clickable=element.attrib["clickable"] == "true",
        long_clickable=element.attrib["long-clickable"] == "true",
        enabled=element.attrib["enabled"] == "true",
        checkable=element.attrib["checkable"] == "true",
        checked=element.attrib["checked"] == "true",
        selected=element.attrib["selected"] == "true",
        parent=parent,
    )


def parse_screen(dump: object) -> list[Node]:
    try:
        if not isinstance(dump, str):
            raise TypeError("it is no string")
        root = ET.fromstring(dump)
        parents = {child: parent for parent in root.iter() for child in parent}
        places: dict[ET.Element, int] = {}
        screen: list[Node] = []
        for element in root.iter("node"):
            places[element] = len(screen)
            screen.append(_node(element, places.get(parents[element])))
    except (ET.ParseError, KeyError, TypeError, ValueError) as e:
        raise CommandFailed(f"the server's dump is no hierarchy: {e!r}") from e
    return screen


def read_screen(call: Call) -> list[Node]:
    screen = parse_screen(
        call("dumpWindowHierarchy", [False, MAX_DEPTH, True], CALL_TIMEOUT)
    )
    if isinstance(call, Confined):
        return _forest(screen, [node for node in screen if node.package == call.app])
    return screen


def _wanted(step: Step) -> list[tuple[Attribute, str]]:
    return [
        (attribute, value)
        for attribute in ATTRIBUTES
        if (value := getattr(step, attribute.name)) is not None
    ]


def find(screen: Sequence[Node], selector: Selector) -> list[Node]:
    inside = [True] * len(screen)
    found: list[int] = []
    for step in selector:
        wanted = _wanted(step)
        found = [
            place
            for place, node in enumerate(screen)
            if inside[place]
            and all(getattr(node, a.name) == value for a, value in wanted)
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


def _forest(screen: Sequence[Node], picked: Sequence[Node]) -> list[Node]:
    places = {id(node): place for place, node in enumerate(picked)}

    def nearest(node: Node) -> int | None:
        above = node.parent
        while above is not None and id(screen[above]) not in places:
            above = screen[above].parent
        return None if above is None else places[id(screen[above])]

    return [replace(node, parent=nearest(node)) for node in picked]


def _server_step(step: Step, instance: int | None) -> dict[str, Any]:
    wanted = _wanted(step)
    selector: dict[str, Any] = {
        "mask": sum(attribute.mask for attribute, _ in wanted),
        **{attribute.server: value for attribute, value in wanted},
        "childOrSibling": [],
        "childOrSiblingSelector": [],
    }
    if instance is not None:
        selector["mask"] |= INSTANCE
        selector["instance"] = instance
    return selector


def server_selector(selector: Selector, every: bool = False) -> dict[str, Any]:
    *containers, node = selector
    first, *rest = [
        *(_server_step(step, step.index) for step in containers),
        _server_step(node, node.index if every else node.index or 0),
    ]
    return {
        **first,
        "childOrSibling": ["child"] * len(rest),
        "childOrSiblingSelector": rest,
    }


def _resolve(call: Call, selector: Selector) -> Node | Failed:
    screen = read_screen(call)
    found = _forest(screen, find(screen, selector))
    if not found:
        return Failed(Failure.NO_MATCH)
    if len(found) > 1:
        return Failed(Failure.AMBIGUOUS, nodes=tuple(found))
    return found[0]


def _centre(left: int, top: int, right: int, bottom: int) -> Point:
    return Point((left + right) // 2, (top + bottom) // 2)


def _target(call: Call, selector: Selector) -> Point | Failed:
    bounds = _bounds(call, selector)
    return bounds if isinstance(bounds, Failed) else _centre(*bounds)


def _bounds(call: Call, selector: Selector) -> Bounds | Failed:
    match call(
        "objInfoOfAllInstances", [server_selector(selector, True)], CALL_TIMEOUT
    ):
        case []:
            return Failed(Failure.NO_MATCH)
        case [
            {
                "enabled": True,
                "visibleBounds": {
                    "left": int(left),
                    "top": int(top),
                    "right": int(right),
                    "bottom": int(bottom),
                },
            }
        ]:
            return left, top, right, bottom
    node = _resolve(call, selector)
    if isinstance(node, Failed):
        return node
    if not node.enabled:
        return Failed(Failure.DISABLED, nodes=(node,))
    return node.bounds


def _write(
    call: Call, method: str, *params: Any, timeout: float = CALL_TIMEOUT
) -> Outcome:
    try:
        ran = call(method, list(params), timeout)
    except MethodFailed as e:
        if NOT_FOUND in str(e):
            return Failed(Failure.NO_MATCH)
        return Failed(Failure.ERROR, detail=str(e))
    except Unanswered:
        return Unknown()
    return Done() if ran is True else Failed(Failure.REJECTED)


def start_app(name: str, package: str) -> Outcome:
    launcher = ("-c", "android.intent.category.LAUNCHER")
    with reached(name) as phone:
        resolved = phone.shell(
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "--user",
            USER,
            *launcher,
            package,
        ).split()
        if not resolved or not resolved[-1].startswith(f"{package}/"):
            return Failed(Failure.NO_LAUNCHER)
        return _started(
            phone,
            "-a",
            "android.intent.action.MAIN",
            *launcher,
            "--activity-clear-task",
            "-n",
            resolved[-1],
        )


def open_url(name: str, url: str, package: str | None) -> Outcome:
    intent = (
        "-a",
        "android.intent.action.VIEW",
        "-c",
        "android.intent.category.BROWSABLE",
        "-d",
        url,
        *(() if package is None else ("-p", package)),
    )
    with reached(name) as phone:
        resolved = phone.shell(
            "cmd", "package", "resolve-activity", "--brief", "--user", USER, *intent
        ).split()
        if not resolved or "/" not in resolved[-1]:
            return Failed(Failure.NO_HANDLER)
        return _started(phone, *intent)


def _started(phone: Adb, *intent: str) -> Outcome:
    try:
        started = phone.shell("am", "start", "-W", "--user", USER, *intent)
    except TimedOut:
        return Unknown()
    except CommandFailed as e:
        if phone.problem() is not None:
            return Unknown()
        return Failed(Failure.ERROR, detail=str(e))
    if "Status: ok" in started.splitlines():
        return Done()
    return Failed(Failure.ERROR, detail=started.strip())


def read(call: Call, within: Selector | None, every: bool) -> list[Node]:
    screen = read_screen(call)
    nodes = screen if within is None else find(screen, (*within, Step()))
    if not every:
        nodes = [node for node in nodes if node.text or node.desc or node.res_id]
    return _forest(screen, nodes)


def window(call: Call) -> Window:
    match call("deviceInfo", [], CALL_TIMEOUT):
        case {
            "displayWidth": int(width),
            "displayHeight": int(height),
            "displayRotation": int(rotation),
            "currentPackageName": str(package),
        }:
            return Window(width, height, rotation, package)
        case other:
            raise CommandFailed(f"deviceInfo answered no window: {other!r}")


def last_toast(call: Call) -> str | None:
    match call("getLastToast", [], CALL_TIMEOUT):
        case str() | None as text:
            return text
        case other:
            raise CommandFailed(f"getLastToast answered no text: {other!r}")


def wait(call: Call, selector: Selector, until: Until, timeout: float) -> Waited:
    deadline = time.monotonic() + timeout
    while True:
        found = call("exist", [server_selector(selector)], CALL_TIMEOUT) is True
        met = found if until is Until.PRESENT else not found
        left = deadline - time.monotonic()
        if met or left <= 0:
            break
        time.sleep(min(POLL, left))
    if until is Until.ABSENT:
        return Waited(met, None)
    screen = read_screen(call) if met else []
    nodes = _forest(screen, find(screen, selector))
    return Waited(bool(nodes), nodes)


def rest(call: Call, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    left = timeout
    while left >= QUIET_MS / 1000:
        if not call("waitForWindowUpdate", [None, QUIET_MS], CALL_TIMEOUT):
            return True
        left = deadline - time.monotonic()
    return False


def shown(call: Call, popups: Sequence[Popup]) -> Popup | None:
    for popup in popups:
        if call("exist", [server_selector(popup.when)], CALL_TIMEOUT) is True:
            return popup
    return None


def close_popup(call: Call, popup: Popup) -> Outcome:
    outcome = tap(call, popup.tap, False)
    if isinstance(outcome, Done) and _gone(call, popup):
        call("waitForIdle", [SETTLE_MS], CALL_TIMEOUT)
    return outcome


def _gone(call: Call, popup: Popup) -> bool:
    deadline = time.monotonic() + CLOSE_TIMEOUT
    absent = 0
    while absent < 2:
        if shown(call, [popup]) is None:
            absent += 1
            continue
        if time.monotonic() >= deadline:
            return False
        absent = 0
        time.sleep(CLOSE_POLL)
    return True


def tap(call: Call, target: Selector | Point, long: bool) -> Outcome:
    if not isinstance(target, Point):
        call("waitForIdle", [SETTLE_MS], CALL_TIMEOUT)
        point = _target(call, target)
        if isinstance(point, Failed):
            return point
        target = point
    return _write(call, "click", target.x, target.y, LONG_TAP_MS if long else TAP_MS)


def set_text(call: Call, selector: Selector, text: str) -> Outcome:
    point = _target(call, selector)
    if isinstance(point, Failed):
        return point
    return _write(call, "setText", server_selector(selector), text)


def scroll(
    call: Call, container: Selector, target: Selector, axis: Axis
) -> Scrolled | Failed | Unknown:
    node = _resolve(call, container)
    if isinstance(node, Failed):
        return node
    match _write(
        call,
        "scrollTo",
        server_selector(container),
        server_selector(target),
        axis is Axis.VERTICAL,
        timeout=SCROLL_TIMEOUT,
    ):
        case Done():
            return Scrolled(True)
        case Failed(Failure.REJECTED):
            return Scrolled(False)
        case other:
            return other


def press_key(call: Call, key: Key) -> Outcome:
    return _write(call, "pressKeyCode", int(key))


def swipe_across(call: Call, selector: Selector, direction: Direction) -> Outcome:
    call("waitForIdle", [SETTLE_MS], CALL_TIMEOUT)
    bounds = _bounds(call, selector)
    if isinstance(bounds, Failed):
        return bounds
    left, top, right, bottom = bounds
    start, end = (
        Point(left + round((right - left) * x), top + round((bottom - top) * y))
        for x, y in ACROSS[direction]
    )
    return swipe(call, start, end, SWIPE_MS)


def swipe(call: Call, start: Point, end: Point, ms: int) -> Outcome:
    steps = max(1, round(ms / STEP_MS))
    return _write(call, "swipe", start.x, start.y, end.x, end.y, steps)
