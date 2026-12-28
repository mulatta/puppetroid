import asyncio
import math
import selectors
from collections.abc import Callable
from concurrent.futures import Executor
from pathlib import Path
from typing import Any


class Stuck(AssertionError):
    pass


class Hands(selectors.DefaultSelector):
    def __init__(self) -> None:
        super().__init__()
        self.passed = 0.0
        self.until = math.inf
        self.threads = 0
        self.still: list[asyncio.Future[None]] = []

    def select(
        self, timeout: float | None = None
    ) -> list[tuple[selectors.SelectorKey, int]]:
        ready = super().select(0)
        if ready or timeout == 0:
            return ready
        if self.threads:
            return super().select(None)
        if timeout is not None and self.passed + timeout <= self.until + 1e-9:
            self.passed += timeout
            return []
        if not self.still:
            raise Stuck("nothing is under way, and the replay waits for something")
        for future in self.still:
            if not future.done():
                future.set_result(None)
        self.still.clear()
        return []


class Clock(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.hands = Hands()
        self.door: Path | None = None
        super().__init__(self.hands)

    def time(self) -> float:
        return self.hands.passed

    def run_in_executor[T](
        self, executor: Executor | None, func: Callable[..., T], *args: Any
    ) -> asyncio.Future[T]:
        self.hands.threads += 1
        future = super().run_in_executor(executor, func, *args)
        future.add_done_callback(self._returned)
        return future

    def _returned(self, future: asyncio.Future[Any]) -> None:
        self.hands.threads -= 1

    async def shutdown_default_executor(self, timeout: float | None = None) -> None:
        self.hands.threads += 1
        try:
            await super().shutdown_default_executor(timeout)
        finally:
            self.hands.threads -= 1

    async def create_server(
        self, protocol_factory: Callable[[], Any], *args: Any, **given: Any
    ) -> asyncio.Server:
        assert self.door is not None
        return await self.create_unix_server(protocol_factory, self.door)

    async def quiet(self) -> None:
        future = self.create_future()
        self.hands.still.append(future)
        await future

    async def turn(self, when: float) -> None:
        if when > self.time():
            self.hands.until = when
            self.call_at(when, lambda: None)
        await self.quiet()
