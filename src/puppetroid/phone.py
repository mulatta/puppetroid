import json
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from enum import IntEnum
from typing import Any, NamedTuple

from .adapter.nodes import (
    Bounds,
    Failed,
    Failure,
    Node,
    find,
    forest,
    of_apps,
    pick,
    pick_enabled,
    readable,
)
from .adapter.request import QUIET_MS, Axis, Direction, Until
from .adapter.selector import Selector, Step
from .adb import Adb, TimedOut, reached
from .audit import WITNESS, is_field
from .model import COMPANION
from .reconcile import USER, CommandFailed
from .uiautomator import CALL_TIMEOUT, SCROLL_TIMEOUT, MethodFailed, Unanswered

type Call = Callable[[str, list[Any], float], Any]


class Attribute(NamedTuple):
    name: str
    server: str
    mask: int


HIDDEN_SHORTCUT = "***"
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
POLL = 0.5
CLOSE_TIMEOUT = 5
CLOSE_POLL = 0.1
FRONT_TIMEOUT = 5


@dataclass(frozen=True)
class Popup:
    app: str
    name: str
    when: Selector
    tap: Selector


@dataclass(frozen=True)
class Point:
    x: int
    y: int


class Key(IntEnum):
    HOME = 3
    BACK = 4
    ENTER = 66


ACROSS: dict[Direction, tuple[tuple[float, float], tuple[float, float]]] = {
    Direction.LEFT: ((0.8, 0.5), (0.2, 0.5)),
    Direction.RIGHT: ((0.2, 0.5), (0.8, 0.5)),
    Direction.UP: ((0.5, 0.8), (0.5, 0.2)),
    Direction.DOWN: ((0.5, 0.2), (0.5, 0.8)),
}


@dataclass(frozen=True)
class Done:
    pass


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


def quiet(call: Call) -> Call:
    def asked(method: str, params: list[Any], timeout: float) -> Any:
        try:
            return call(method, params, timeout)
        except MethodFailed as e:
            shown = NOT_FOUND if NOT_FOUND in str(e) else "it failed on the phone"
            raise MethodFailed(f"{method}: {shown}") from e

    return asked


class Confined:
    def __init__(self, call: Call, apps: Callable[[], frozenset[str]], front: bool):
        self._call = quiet(call)
        self._apps = apps
        self._front = front
        self._app: str | None = None
        if not front and len(listed := apps()) == 1:
            [self._app] = listed

    def __call__(self, method: str, params: list[Any], timeout: float) -> Any:
        if method == "deviceInfo":
            return self._look()
        if self._front and method != "dumpWindowHierarchy":
            try:
                self._look()
            except Unanswered as e:
                raise CommandFailed(str(e)) from e
        return self._call(
            method,
            [
                self._own(param) if isinstance(param, dict) else param
                for param in params
            ],
            timeout,
        )

    def admit(self, app: object) -> str:
        if not isinstance(app, str) or app not in self._apps():
            raise OutsideGrant
        return app

    def shown(self, screen: list[Node]) -> list[Node]:
        if self._front:
            self._app = self.admit(screen[0].package if screen else None)
        return of_apps(screen, self._apps())

    def bound(self, selector: Selector) -> Selector:
        return tuple(
            replace(step, package=self.admit(step.package or self._app))
            for step in selector
        )

    def _look(self) -> Any:
        info = self._call("deviceInfo", [], CALL_TIMEOUT)
        front = info.get("currentPackageName") if isinstance(info, dict) else None
        in_front(front)
        self._app = self.admit(front)
        return info

    def _own(self, selector: dict[str, Any]) -> dict[str, Any]:
        inner = [self._own(step) for step in selector["childOrSiblingSelector"]]
        return {
            **selector,
            "mask": selector["mask"] | PACKAGE.mask,
            PACKAGE.server: self.admit(selector.get(PACKAGE.server, self._app)),
            "childOrSiblingSelector": inner,
        }


def in_front(app: object) -> None:
    witness = WITNESS.get()
    if witness is not None and isinstance(app, str) and app:
        witness.app = app


def ask_front(call: Call) -> None:
    try:
        info = call("deviceInfo", [], FRONT_TIMEOUT)
    except (CommandFailed, OSError):
        return
    if isinstance(info, dict):
        in_front(info.get("currentPackageName"))


def _node(element: ET.Element, parent: int | None) -> Node:
    def flag(name: str) -> bool:
        value = element.attrib[name]
        if value not in ("true", "false"):
            raise ValueError(f"{name} must be true or false")
        return value == "true"

    left, top, right, bottom = map(int, re.findall(r"-?\d+", element.attrib["bounds"]))
    return Node(
        text=element.get("text", ""),
        desc=element.get("content-desc", ""),
        res_id=element.get("resource-id", ""),
        class_name=element.get("class", ""),
        package=element.get("package", ""),
        bounds=(left, top, right, bottom),
        clickable=flag("clickable"),
        long_clickable=flag("long-clickable"),
        enabled=flag("enabled"),
        checkable=flag("checkable"),
        checked=flag("checked"),
        selected=flag("selected"),
        parent=parent,
        password=element.get("password") == "true",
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
        raise CommandFailed(
            f"the server's dump is no hierarchy: {type(e).__name__}"
        ) from e
    return screen


def read_screen(call: Call) -> list[Node]:
    screen = parse_screen(
        call("dumpWindowHierarchy", [False, MAX_DEPTH, True], CALL_TIMEOUT)
    )
    if screen:
        in_front(screen[0].package)
    return call.shown(screen) if isinstance(call, Confined) else screen


def _matching(call: Call, selector: Selector) -> tuple[list[Node], Selector]:
    screen = read_screen(call)
    return screen, call.bound(selector) if isinstance(call, Confined) else selector


def _wanted(step: Step) -> list[tuple[Attribute, str]]:
    return [
        (attribute, value)
        for attribute in ATTRIBUTES
        if (value := getattr(step, attribute.name)) is not None
    ]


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


def _centre(left: int, top: int, right: int, bottom: int) -> Point:
    return Point((left + right) // 2, (top + bottom) // 2)


def _target(call: Call, selector: Selector) -> Point | Failed:
    bounds = _bounds(call, selector)
    return bounds if isinstance(bounds, Failed) else _centre(*bounds)


def _touched(kind: object, text: object, desc: object, bounds: Bounds) -> None:
    witness = WITNESS.get()
    if witness is not None:
        named = {"text": None if is_field(kind, text) else text, "desc": desc}
        witness.touched = {
            name: value
            for name, value in named.items()
            if isinstance(value, str) and value
        } | {"bounds": list(bounds)}


def _types(call: Call, selector: Selector) -> None:
    witness = WITNESS.get()
    if witness is not None:
        node = pick(*_matching(call, selector))
        if isinstance(node, Node):
            witness.typed_secretly = node.password
            witness.typed_openly = not node.password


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
            } as info
        ]:
            _touched(
                info.get("className"),
                info.get("text"),
                info.get("contentDescription"),
                (left, top, right, bottom),
            )
            return left, top, right, bottom
    node = pick_enabled(*_matching(call, selector))
    if isinstance(node, Failed):
        return node
    _touched(
        node.class_name, None if node.password else node.text, node.desc, node.bounds
    )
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


@dataclass(frozen=True)
class Offered:
    stream: str
    name: str
    mime: str


type OpenShare = Callable[[str, str, str, str, Sequence[Offered]], Outcome]


def _common(mimes: Sequence[str]) -> str:
    kinds = {mime.partition("/")[0] for mime in mimes}
    if len(set(mimes)) == 1:
        return mimes[0]
    return f"{kinds.pop()}/*" if len(kinds) == 1 else "*/*"


def open_share(
    name: str, id: str, package: str, shortcut: str, files: Sequence[Offered]
) -> Outcome:
    mime = _common([file.mime for file in files])
    action = "SEND" if len(files) == 1 else "SEND_MULTIPLE"
    with reached(name) as phone:
        resolved = phone.shell(
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "--user",
            USER,
            "-a",
            f"android.intent.action.{action}",
            "-t",
            mime,
            "-p",
            package,
        ).split()
        if not resolved or not resolved[-1].startswith(f"{package}/"):
            return Failed(Failure.NO_HANDLER)
        shortcuts = phone.shell(
            "cmd", "shortcut", "get-shortcuts", "--user", USER, "--flags", "15", package
        )
        ids = (shortcut, HIDDEN_SHORTCUT)
        if not any(f"ShortcutInfo {{id={one}, flags=" in shortcuts for one in ids):
            return Failed(Failure.UNKNOWN_SHORTCUT)
        share = {
            "component": resolved[-1],
            "shortcut": shortcut,
            "mime": mime,
            "files": [asdict(file) for file in files],
        }
        try:
            phone.shell_stdin(
                "am",
                "start",
                "--user",
                USER,
                "-n",
                f"{COMPANION}/.Share",
                "--es",
                "id",
                id,
                "--es",
                "share",
                json.dumps(share),
            )
        except TimedOut:
            return Unknown()
        except CommandFailed as e:
            if phone.problem() is not None:
                return Unknown()
            return Failed(Failure.ERROR, detail=str(e))
        return Done()


def open_bluetooth(name: str) -> Outcome:
    with reached(name) as phone:
        return _started(
            phone,
            "-a",
            "android.settings.BLUETOOTH_SETTINGS",
            "--activity-clear-task",
            "-p",
            "com.android.settings",
        )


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
    if within is None:
        return readable(read_screen(call), None, every)
    return readable(*_matching(call, within), every)


def window(call: Call) -> Window:
    match call("deviceInfo", [], CALL_TIMEOUT):
        case {
            "displayWidth": int(width),
            "displayHeight": int(height),
            "displayRotation": int(rotation),
            "currentPackageName": str(package),
        }:
            in_front(package)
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
    if not met:
        return Waited(False, [])
    screen, named = _matching(call, selector)
    nodes = forest(screen, find(screen, named))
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


def tap_popup(call: Call, popup: Popup) -> Outcome:
    return tap(call, popup.tap, False)


def await_closed(call: Call, popup: Popup) -> None:
    if _gone(call, popup):
        call("waitForIdle", [SETTLE_MS], CALL_TIMEOUT)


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
    _types(call, selector)
    point = _target(call, selector)
    if isinstance(point, Failed):
        return point
    return _write(call, "setText", server_selector(selector), text)


def scroll(
    call: Call, container: Selector, target: Selector, axis: Axis
) -> Scrolled | Failed | Unknown:
    node = pick(*_matching(call, container))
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
