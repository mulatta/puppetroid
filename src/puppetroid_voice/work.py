import asyncio
from collections.abc import Coroutine
from contextvars import ContextVar, copy_context
from types import CoroutineType
from typing import Any

AGAIN_S = 0.1

_of: ContextVar["Work | None"] = ContextVar("work", default=None)


class Work:
    def __init__(self, doing: Coroutine[Any, Any, None], name: str) -> None:
        self.name = name
        context = copy_context()
        context.run(_of.set, self)
        self.main = asyncio.create_task(doing, context=context)

    @property
    def failure(self) -> BaseException | None:
        if not self.main.done() or self.main.cancelled():
            return None
        return self.main.exception()

    def left(self) -> set[asyncio.Task[Any]]:
        return {
            task for task in asyncio.all_tasks() if task.get_context().get(_of) is self
        }

    async def sweep(self, seconds: float) -> bool:
        for _ in range(round(seconds / AGAIN_S)):
            if not (left := self.left()):
                return True
            for task in left:
                task.cancel()
            await asyncio.wait(left, timeout=AGAIN_S)
        return not self.left()

    def __str__(self) -> str:
        return ", ".join(sorted(waits(task) for task in self.left()))


def waits(task: asyncio.Task[Any]) -> str:
    inner, names = task.get_coro(), []
    while isinstance(inner, CoroutineType):
        names.append(inner.__qualname__)
        inner = inner.cr_await
    return " > ".join(names)
