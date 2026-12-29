import base64
import inspect
import math
import secrets
from collections.abc import Awaitable, Callable, Generator, Sequence
from typing import Any, BinaryIO

from .access import resource_id
from .request import PIECE

KEYS = {
    "text": "text",
    "description": "desc",
    "resourceId": "res_id",
    "className": "class",
    "packageName": "package",
    "instance": "index",
}
WAIT = 10
SWIPE = 0.275

type Call = Callable[..., Any]
type Selector = dict[str, Any]
type SharedFile = dict[str, str]


class Unsupported(Exception):
    pass


class Failed(Exception):
    def __init__(self, op: str, result: dict[str, Any]):
        self.op = op
        self.result = result
        self.reason: str = result.get("reason") or result["outcome"]
        detail = f": {result['detail']}" if result.get("detail") else ""
        super().__init__(f"{op} failed: {self.reason}{detail}")


def selector(
    keys: dict[str, Any], within: Selector | None, app: str | None = None
) -> Selector:
    unknown = sorted(keys.keys() - KEYS.keys())
    if unknown:
        raise Unsupported(
            f"a selector takes {', '.join(KEYS)}, and the ops match by no {unknown[0]}"
        )
    step = {KEYS[key]: value for key, value in keys.items()}
    name = step.get("res_id")
    if app is not None and isinstance(name, str) and ":" not in name:
        step["res_id"] = resource_id(app, name)
    return step if within is None else step | {"within": within}


async def _later(answer: Awaitable[Any], read: Callable[[Any], Any]) -> Any:
    return read(await answer)


def ask(call: Call, op: str, read: Callable[[Any], Any], /, **args: Any) -> Any:
    def done(result: dict[str, Any]) -> Any:
        if result.get("outcome", "done") != "done":
            raise Failed(op, result)
        return read(result)

    answer = call(op, **args)
    return _later(answer, done) if inspect.isawaitable(answer) else done(answer)


def write(call: Call, op: str, /, **args: Any) -> Any:
    return ask(call, op, lambda result: result, **args)


def _act(call: Call, op: str, /, **args: Any) -> Any:
    return ask(call, op, lambda result: None, **args)


class Exists:
    def __init__(self, element: "Element"):
        self._element = element

    def __bool__(self) -> bool:
        return self()

    def __await__(self) -> Generator[Any, None, bool]:
        return self().__await__()

    def __repr__(self) -> str:
        return str(self())

    def __call__(self, timeout: float = 0) -> Any:
        return self._element.wait(timeout=timeout)


class Scroll:
    def __init__(
        self,
        call: Call,
        container: Selector,
        app: str | None = None,
        direction: str = "vertical",
    ):
        self._call = call
        self._container = container
        self._app = app
        self._direction = direction

    @property
    def horiz(self) -> "Scroll":
        return Scroll(self._call, self._container, self._app, "horizontal")

    @property
    def vert(self) -> "Scroll":
        return Scroll(self._call, self._container, self._app, "vertical")

    def to(self, **keys: Any) -> Any:
        return ask(
            self._call,
            "screen.scroll",
            lambda result: result["found"],
            container=self._container,
            target=selector(keys, None, self._app),
            direction=self._direction,
        )


def _first_text(result: dict[str, Any]) -> str:
    if not result["nodes"]:
        raise Failed("screen.wait", {"outcome": "failed", "reason": "no_match"})
    return result["nodes"][0]["text"]


class Element:
    def __init__(self, call: Call, selector: Selector, app: str | None = None):
        self._call = call
        self._selector = selector
        self._app = app

    def child(self, **keys: Any) -> "Element":
        inner = selector(keys, self._selector, self._app)
        return Element(self._call, inner, self._app)

    def click(self) -> Any:
        return _act(self._call, "input.tap", selector=self._selector)

    def long_click(self) -> Any:
        return _act(self._call, "input.tap", selector=self._selector, long=True)

    def set_text(self, text: str) -> Any:
        return _act(self._call, "input.text", selector=self._selector, text=text)

    def wait(self, exists: bool = True, timeout: float = WAIT) -> Any:
        return ask(
            self._call,
            "screen.wait",
            lambda result: result["met"],
            selector=self._selector,
            until="present" if exists else "absent",
            timeout=math.ceil(timeout),
        )

    def wait_gone(self, timeout: float = WAIT) -> Any:
        return self.wait(exists=False, timeout=timeout)

    @property
    def exists(self) -> Exists:
        return Exists(self)

    @property
    def scroll(self) -> Scroll:
        return Scroll(self._call, self._selector, self._app)

    def _matches(self, read: Callable[[dict[str, Any]], Any]) -> Any:
        return ask(
            self._call,
            "screen.wait",
            read,
            selector=self._selector,
            until="present",
            timeout=0,
        )

    @property
    def count(self) -> Any:
        return self._matches(lambda result: len(result["nodes"]))

    def get_text(self) -> Any:
        return self._matches(_first_text)

    def nodes(self, all: bool = False) -> Any:
        return ask(
            self._call,
            "screen.read",
            lambda result: result["nodes"],
            within=self._selector,
            all=all,
        )


class Device:
    def __init__(self, call: Call, app: str | None = None):
        self._call = call
        self._app = app

    def __call__(self, **keys: Any) -> Element:
        return Element(self._call, selector(keys, None, self._app), self._app)

    def app_start(self, package_name: str | None = None, url: str | None = None) -> Any:
        given = {"package": package_name, "url": url}
        return _act(
            self._call,
            "app.start",
            **{name: value for name, value in given.items() if value is not None},
        )

    async def put_file(self, name: str, mime: str, file: BinaryIO) -> SharedFile:
        id = secrets.token_hex(8)
        piece = file.read(PIECE)
        last = False
        while not last:
            following = file.read(PIECE)
            last = not following
            data = base64.b64encode(piece).decode()
            await self._call("files.put", file=id, data=data, last=last)
            piece = following
        return {"file": id, "name": name, "mime": mime}

    def share(self, shortcut: str, files: Sequence[SharedFile]) -> Any:
        return self._call(
            "share.send", package=self._app, shortcut=shortcut, files=list(files)
        )

    def press(self, key: str) -> Any:
        return _act(self._call, "input.key", key=key)

    def click(self, x: int, y: int) -> Any:
        return _act(self._call, "input.tap", x=x, y=y)

    def long_click(self, x: int, y: int) -> Any:
        return _act(self._call, "input.tap", x=x, y=y, long=True)

    def swipe(self, fx: int, fy: int, tx: int, ty: int, duration: float = SWIPE) -> Any:
        return _act(
            self._call,
            "input.swipe",
            **{"from": {"x": fx, "y": fy}, "to": {"x": tx, "y": ty}},
            ms=round(duration * 1000),
        )

    def nodes(self, all: bool = False) -> Any:
        return ask(self._call, "screen.read", lambda result: result["nodes"], all=all)

    def _window(self, read: Callable[[dict[str, Any]], Any]) -> Any:
        return ask(self._call, "screen.info", read)

    @property
    def info(self) -> Any:
        return self._window(
            lambda window: {
                "displayWidth": window["width"],
                "displayHeight": window["height"],
                "displayRotation": window["rotation"],
                "currentPackageName": window["package"],
            }
        )

    def window_size(self) -> Any:
        return self._window(lambda window: (window["width"], window["height"]))

    def app_current(self) -> Any:
        return self._window(lambda window: {"package": window["package"]})

    @property
    def last_toast(self) -> Any:
        return ask(self._call, "screen.toast", lambda result: result["text"])

    def wait_idle(self, timeout: float = WAIT) -> Any:
        return ask(
            self._call,
            "screen.wait",
            lambda result: result["met"],
            until="idle",
            timeout=math.ceil(timeout),
        )
