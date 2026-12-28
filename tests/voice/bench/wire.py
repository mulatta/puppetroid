import asyncio
import random
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import asynccontextmanager, suppress

TEXT = 1
BINARY = 2

type Seen = Callable[[int, bytes], None]


class Frames:
    def __init__(self) -> None:
        self.data = bytearray()
        self.opened: bool | None = None

    def feed(self, data: bytes) -> Iterator[tuple[int, bytes]]:
        if self.opened is False:
            return
        self.data += data
        if self.opened is None:
            head, end, rest = bytes(self.data).partition(b"\r\n\r\n")
            if not end:
                return
            self.opened = b"upgrade: websocket" in head.lower()
            self.data = bytearray(rest)
        while self.opened and (frame := self._frame()) is not None:
            if frame[0] in (TEXT, BINARY):
                yield frame

    def _frame(self) -> tuple[int, bytes] | None:
        data = self.data
        if len(data) < 2:
            return None
        if not data[0] & 0x80:
            raise ValueError("a message of the call came in more than one frame")
        size, at = data[1] & 0x7F, 2
        if size > 125:
            wide = 2 if size == 126 else 8
            size, at = int.from_bytes(data[at : at + wide]), at + wide
        mask = bytes(data[at : at + 4])
        masked = data[1] & 0x80
        at += 4 if masked else 0
        if len(data) < at + size:
            return None
        payload = bytes(data[at : at + size])
        kind = data[0] & 0x0F
        del data[: at + size]
        if masked:
            key = int.from_bytes((mask * (size // 4 + 1))[:size])
            payload = (int.from_bytes(payload) ^ key).to_bytes(size)
        return kind, payload


class Hop:
    def __init__(
        self,
        port: int,
        delay_ms: float,
        jitter_ms: float,
        seed: int,
        sent: Seen,
        given: Seen,
    ) -> None:
        self.port = port
        self.delay = delay_ms / 1000
        self.jitter = jitter_ms / 1000
        self.random = random.Random(seed)
        self.sent = sent
        self.given = given

    @asynccontextmanager
    async def open(self) -> AsyncGenerator[int]:
        server = await asyncio.start_server(self._carry, "127.0.0.1", 0)
        try:
            yield server.sockets[0].getsockname()[1]
        finally:
            server.close()

    async def _carry(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        there, out = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            async with asyncio.TaskGroup() as ways:
                ways.create_task(self._way(reader, out, self.sent, None))
                ways.create_task(self._way(there, writer, None, self.given))
        finally:
            out.close()
            writer.close()

    async def _way(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        entering: Seen | None,
        leaving: Seen | None,
    ) -> None:
        loop = asyncio.get_running_loop()
        due: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()

        async def read() -> None:
            frames = Frames()
            with suppress(ConnectionError):
                while data := await reader.read(65536):
                    if entering is not None:
                        for kind, payload in frames.feed(data):
                            entering(kind, payload)
                    late = self.delay + self.random.uniform(0, self.jitter)
                    due.put_nowait((loop.time() + late, data))
            due.put_nowait((loop.time() + self.delay, b""))

        async with asyncio.TaskGroup() as both:
            both.create_task(read())
            frames = Frames()
            while (item := await due.get())[1]:
                at, data = item
                if (wait := at - loop.time()) > 0:
                    await asyncio.sleep(wait)
                if leaving is not None:
                    for kind, payload in frames.feed(data):
                        leaving(kind, payload)
                writer.write(data)
            writer.close()
