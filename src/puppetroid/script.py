import asyncio
import contextlib
import math
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

from .adapter import MAX_LINE, Connection, Refused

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


class Unsupported(Exception):
    pass


class Failed(Exception):
    def __init__(self, op: str, result: dict[str, Any]):
        self.op = op
        self.result = result
        self.reason: str = result.get("reason") or result["outcome"]
        detail = f": {result['detail']}" if result.get("detail") else ""
        super().__init__(f"{op} failed: {self.reason}{detail}")


def _selector(keys: dict[str, Any], within: Selector | None) -> Selector:
    unknown = sorted(keys.keys() - KEYS.keys())
    if unknown:
        raise Unsupported(
            f"a selector takes {', '.join(KEYS)}, and the ops match by no {unknown[0]}"
        )
    step = {KEYS[key]: value for key, value in keys.items()}
    return step if within is None else step | {"within": within}


def _write(call: Call, op: str, **args: Any) -> dict[str, Any]:
    result = call(op, **args)
    if result["outcome"] != "done":
        raise Failed(op, result)
    return result


class Exists:
    def __init__(self, element: "Element"):
        self._element = element

    def __bool__(self) -> bool:
        return self()

    def __repr__(self) -> str:
        return str(self())

    def __call__(self, timeout: float = 0) -> bool:
        return self._element.wait(timeout=timeout)


class Scroll:
    def __init__(self, call: Call, container: Selector, direction: str = "vertical"):
        self._call = call
        self._container = container
        self._direction = direction

    @property
    def horiz(self) -> "Scroll":
        return Scroll(self._call, self._container, "horizontal")

    @property
    def vert(self) -> "Scroll":
        return Scroll(self._call, self._container, "vertical")

    def to(self, **keys: Any) -> bool:
        return _write(
            self._call,
            "screen.scroll",
            container=self._container,
            target=_selector(keys, None),
            direction=self._direction,
        )["found"]


class Element:
    def __init__(self, call: Call, selector: Selector):
        self._call = call
        self._selector = selector

    def child(self, **keys: Any) -> "Element":
        return Element(self._call, _selector(keys, self._selector))

    def click(self) -> None:
        _write(self._call, "input.tap", selector=self._selector)

    def long_click(self) -> None:
        _write(self._call, "input.tap", selector=self._selector, long=True)

    def set_text(self, text: str) -> None:
        _write(self._call, "input.text", selector=self._selector, text=text)

    def wait(self, exists: bool = True, timeout: float = WAIT) -> bool:
        return self._call(
            "screen.wait",
            selector=self._selector,
            until="present" if exists else "absent",
            timeout=math.ceil(timeout),
        )["met"]

    def wait_gone(self, timeout: float = WAIT) -> bool:
        return self.wait(exists=False, timeout=timeout)

    @property
    def exists(self) -> Exists:
        return Exists(self)

    @property
    def scroll(self) -> Scroll:
        return Scroll(self._call, self._selector)

    def _matches(self) -> list[dict[str, Any]]:
        return self._call(
            "screen.wait", selector=self._selector, until="present", timeout=0
        )["nodes"]

    @property
    def count(self) -> int:
        return len(self._matches())

    def get_text(self) -> str:
        matches = self._matches()
        if not matches:
            raise Failed("screen.wait", {"outcome": "failed", "reason": "no_match"})
        return matches[0]["text"]

    def nodes(self, all: bool = False) -> list[dict[str, Any]]:
        return self._call("screen.read", within=self._selector, all=all)["nodes"]


class Device:
    def __init__(self, call: Call):
        self._call = call

    def __call__(self, **keys: Any) -> Element:
        return Element(self._call, _selector(keys, None))

    def app_start(
        self, package_name: str | None = None, url: str | None = None
    ) -> None:
        given = {"package": package_name, "url": url}
        _write(
            self._call,
            "app.start",
            **{name: value for name, value in given.items() if value is not None},
        )

    def press(self, key: str) -> None:
        _write(self._call, "input.key", key=key)

    def click(self, x: int, y: int) -> None:
        _write(self._call, "input.tap", x=x, y=y)

    def long_click(self, x: int, y: int) -> None:
        _write(self._call, "input.tap", x=x, y=y, long=True)

    def swipe(
        self, fx: int, fy: int, tx: int, ty: int, duration: float = SWIPE
    ) -> None:
        _write(
            self._call,
            "input.swipe",
            **{"from": {"x": fx, "y": fy}, "to": {"x": tx, "y": ty}},
            ms=round(duration * 1000),
        )

    def nodes(self, all: bool = False) -> list[dict[str, Any]]:
        return self._call("screen.read", all=all)["nodes"]

    @property
    def info(self) -> dict[str, Any]:
        window = self._call("screen.info")
        return {
            "displayWidth": window["width"],
            "displayHeight": window["height"],
            "displayRotation": window["rotation"],
            "currentPackageName": window["package"],
        }

    def window_size(self) -> tuple[int, int]:
        window = self._call("screen.info")
        return window["width"], window["height"]

    def app_current(self) -> dict[str, str]:
        return {"package": self._call("screen.info")["package"]}

    @property
    def last_toast(self) -> str | None:
        return self._call("screen.toast")["text"]

    def wait_idle(self, timeout: float = WAIT) -> bool:
        waited = self._call("screen.wait", until="idle", timeout=math.ceil(timeout))
        return waited["met"]


async def _open(path: Path, protocol: int) -> Connection:
    try:
        reader, writer = await asyncio.open_unix_connection(path, limit=MAX_LINE)
    except (FileNotFoundError, ConnectionRefusedError) as e:
        raise OSError(f"the owner is not running at {path}: {e.strerror}") from None
    return Connection(reader, writer, protocol)


@contextlib.contextmanager
def leased(
    path: Path, protocol: int, device: str | None, script: str, timeout: int | None
) -> Generator[Device]:
    named: dict[str, Any] = {} if device is None else {"device": device}
    if timeout is not None:
        named["timeout"] = timeout
    with asyncio.Runner() as runner:
        connection = runner.run(_open(path, protocol))
        try:
            opened = runner.run(connection.call("lease.open", script=script, **named))
            ref = f"run:{opened['record']}"

            def call(op: str, **args: Any) -> Any:
                return runner.run(connection.call(op, ref=ref, **args))

            try:
                yield Device(call)
            finally:
                with contextlib.suppress(Refused, ConnectionError):
                    call("lease.close")
        finally:
            runner.run(connection.close())
