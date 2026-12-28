import asyncio
import json
from collections import deque
from typing import Any
from uuid import uuid4

KEPT = 10_000


class Feed:
    def __init__(self, kept: int = KEPT) -> None:
        self.run = uuid4().hex
        self.last = 0
        self.closed = False
        self._events: deque[bytes] = deque(maxlen=kept)
        self._news = asyncio.Event()

    def tell(self, name: str, data: dict[str, Any]) -> int:
        self.last += 1
        told = json.dumps({**data, "seq": self.last}, ensure_ascii=False)
        event = f"event: {name}\nid: {self.last}\ndata: {told}\n\n"
        self._events.append(event.encode())
        self._wake()
        return self.last

    def close(self) -> None:
        self.closed = True
        self._wake()

    def knows(self, seq: int) -> bool:
        return self.last - len(self._events) <= seq <= self.last

    def after(self, seq: int) -> bytes:
        return b"".join(self._events[at] for at in range(seq - self.last, 0))

    async def news(self, seq: int, seconds: float) -> bool:
        if self.last == seq and not self.closed:
            try:
                await asyncio.wait_for(self._news.wait(), seconds)
            except TimeoutError:
                return False
        return True

    def _wake(self) -> None:
        self._news.set()
        self._news = asyncio.Event()
