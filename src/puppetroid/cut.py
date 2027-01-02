import asyncio
import threading
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from .reconcile import CommandFailed

if TYPE_CHECKING:
    from .peer import Peer


class NotRun(CommandFailed):
    def __init__(self) -> None:
        super().__init__("the action was cut off before this")


class Action:
    def __init__(self, op: str | None, holder: "Peer | None"):
        self.op = op
        self.holder = holder
        self.cut: Exception | None = None
        self.may_go_on = False
        self._stops: list[Callable[[], object]] = []
        self._lock = threading.Lock()

    def stop(self, why: Exception) -> None:
        with self._lock:
            self.cut = why
            stops = list(self._stops)
        for stop in stops:
            stop()

    @contextmanager
    def stopped_by(self, stop: Callable[[], object]) -> Generator[None]:
        with self._lock:
            if self.cut:
                raise NotRun
            self._stops.append(stop)
        try:
            yield
        finally:
            with self._lock:
                self._stops.remove(stop)


ACTION: ContextVar[Action | None] = ContextVar("ACTION", default=None)


@contextmanager
def until_cut(stop: Callable[[], object] = lambda: None) -> Generator[None]:
    action = ACTION.get()
    if action is None:
        yield
        return
    with action.stopped_by(stop):
        yield


async def unless_cut[T](work: Awaitable[T]) -> T:
    task = asyncio.ensure_future(work)
    try:
        with until_cut(task.cancel):
            return await task
    except asyncio.CancelledError:
        action = ACTION.get()
        if action is not None and action.cut:
            raise NotRun from None
        raise
    finally:
        task.cancel()
