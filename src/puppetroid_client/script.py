import argparse
import code
import contextlib
import linecache
import traceback
from typing import Any

from .device import Device
from .failure import Exit, Failure
from .http import Api, Body
from .phone import Phone
from .typed import script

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
POPUPS = 5


class Chain:
    def __init__(self, phone: Phone) -> None:
        self.phone = phone
        self.screen: str | None = None

    def __call__(self, op: str, **args: Any) -> Body:
        if self.screen is None and op != "screen.read":
            self._ask("screen.read", {})
        if op not in WRITES:
            return self._ask(op, args)
        result = self._write(op, args)
        for _ in range(POPUPS):
            if "popup" not in result:
                break
            result = self._write(op, args)
        return result

    def _write(self, op: str, args: Body) -> Body:
        return self._ask(op, args | {"screen": self.screen, "then": "name"})

    def _ask(self, op: str, args: Body) -> Body:
        result = self.phone.ask(op, **args)
        self.screen = result.get("name", self.screen)
        return result


class _Interpreter(code.InteractiveInterpreter):
    failed = False

    def showtraceback(self) -> None:
        self.failed = True
        super().showtraceback()


def run(api: Api, args: argparse.Namespace) -> int:
    text = script(args)
    name = "<run>" if args.file is None else str(args.file)
    lines = text.splitlines(keepends=True)
    linecache.cache[name] = (len(text), None, lines, name)
    try:
        compiled = compile(text, name, "exec")
    except SyntaxError as e:
        traceback.print_exception(e, limit=0)
        return Exit.FAILED
    opened = Phone(api).ask("script.open", script=text)
    phone = Phone(api, f"run:{opened['record']}")
    interpreter = _Interpreter({"__name__": "__main__", "d": Device(Chain(phone))})
    try:
        interpreter.runcode(compiled)
    finally:
        with contextlib.suppress(Failure):
            phone.ask("screen.done")
    return Exit.FAILED if interpreter.failed else Exit.DONE
