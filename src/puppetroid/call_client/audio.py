import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
from typing import Any, Self

from aiohttp import ClientWebSocketResponse

UNREAD_FRAMES = 2500
PIECE = 65536


class Mark(asyncio.Future[bool]):
    __bool__ = None


class Audio:
    def __init__(
        self,
        ws: ClientWebSocketResponse,
        hold: str,
        rate: int,
        seconds_left: int,
        resumed: bool,
    ) -> None:
        self.hold = hold
        self.rate = rate
        self.seconds_left = seconds_left
        self.resumed = resumed
        self.dropped = 0
        self._ws = ws
        self._frames: deque[bytes] = deque(maxlen=UNREAD_FRAMES)
        self._ready = asyncio.Event()
        self._broken = False
        self._marks: dict[str, Mark] = {}
        self._marked = 0
        self._clears = 0

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> bytes:
        while not self._frames:
            if self._broken:
                raise StopAsyncIteration
            self._ready.clear()
            await self._ready.wait()
        return self._frames.popleft()

    async def send(self, samples: bytes) -> bool:
        if len(samples) % 2:
            raise ValueError("audio holds whole samples of two bytes")
        clears = self._clears
        for at in range(0, len(samples), PIECE):
            if self._clears != clears:
                return not self._broken
            if not await self._write(self._ws.send_bytes, samples[at : at + PIECE]):
                return False
        return True

    async def mark(self) -> Mark:
        self._marked += 1
        name = str(self._marked)
        left = self._marks[name] = Mark()
        if not await self._write(self._ws.send_json, {"type": "mark", "name": name}):
            self.came_back(name, False)
        return left

    async def clear(self) -> bool:
        self._clears += 1
        return await self._write(self._ws.send_json, {"type": "clear"})

    async def _write[T](
        self, send: Callable[[T], Coroutine[Any, Any, None]], message: T
    ) -> bool:
        if self._broken:
            return False
        try:
            await send(message)
        except ConnectionError:
            return False
        return True

    def put(self, samples: bytes) -> None:
        self.dropped += len(self._frames) == UNREAD_FRAMES
        self._frames.append(samples)
        self._ready.set()

    def came_back(self, name: str, left: bool) -> None:
        mark = self._marks.pop(name, None)
        if mark is not None and not mark.done():
            mark.set_result(left)

    def break_off(self) -> None:
        self._broken = True
        self._ready.set()
        for name in list(self._marks):
            self.came_back(name, False)
