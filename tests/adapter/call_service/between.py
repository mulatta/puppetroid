import asyncio
import contextlib
import json
import re
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

LENGTH = re.compile(rb"(?i)\r\ncontent-length: (\d+)")
MOST_REQUESTS = 5000


@dataclass
class Fate:
    before: float = 0
    after: float = 0
    late: asyncio.Event | None = None
    held_back: asyncio.Event | None = None
    never_comes: bool = False
    reply_is_lost: bool = False
    forged: tuple[int, object] | None = None
    forged_after: tuple[int, object] | None = None
    chunk: Callable[[], float] | None = None


@dataclass(eq=False)
class Passed:
    kind: str
    at: float
    asked: dict[str, Any]
    fate: Fate
    program: asyncio.StreamWriter
    came: asyncio.Event = field(default_factory=asyncio.Event)
    status: asyncio.Future[int] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    service: asyncio.StreamWriter | None = None
    stranded: bool = False

    def cut(self) -> None:
        self.program.transport.abort()
        if self.service is not None:
            self.service.transport.abort()


def kind_of(method: str, path: str, query: dict[str, Any]) -> str:
    match method, path.removeprefix("/v1/").split("/"):
        case _, ["events"]:
            return "events"
        case "GET", ["calls", _]:
            return "read"
        case "GET", ["calls", _, "audio"]:
            return "take" if "take" in query else "audio"
        case "POST", ["calls", _, what]:
            return what
        case "GET", ["dials"]:
            return "read_dial"
        case "POST", ["dials"]:
            return "dial"
    raise AssertionError(f"no request of a program: {method} {path}")


class Between:
    def __init__(self, port: Callable[[], int]) -> None:
        self.port = port
        self.passed: list[Passed] = []
        self.next: defaultdict[str, deque[Fate]] = defaultdict(deque)
        self.fates: Callable[[str], Fate] = lambda kind: Fate()
        self.clear = asyncio.Event()
        self.clear.set()
        self.tasks: set[asyncio.Task[None]] = set()
        self.news = asyncio.Event()

    async def listen(self) -> None:
        self.server = await asyncio.start_server(self._enter, "127.0.0.1", 0)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def close(self) -> None:
        self.server.close()
        for passed in self.passed:
            passed.cut()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def of(self, *kinds: str) -> list[Passed]:
        return [passed for passed in self.passed if passed.kind in kinds]

    def count(self, *kinds: str) -> int:
        return len(self.of(*kinds))

    async def nth(self, number: int, *kinds: str) -> Passed:
        async with asyncio.timeout(60):
            while self.count(*kinds) < number:
                await self.news.wait()
        return self.of(*kinds)[number - 1]

    def give(self, kind: str, *fates: Fate) -> None:
        self.next[kind].extend(fates)

    def cut(self, *kinds: str) -> None:
        for passed in self.of(*kinds) if kinds else self.passed:
            passed.cut()

    def strand(self) -> None:
        for passed in self.passed:
            passed.stranded = True

    def _keep(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _enter(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
            await self._pass(reader, writer)
            return
        writer.transport.abort()

    async def _pass(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        length = LENGTH.search(head)
        body = await reader.readexactly(int(length[1])) if length else b""
        method, target, _ = head.decode().split(" ", 2)
        path, _, query = target.partition("?")
        asked = {name: values[0] for name, values in parse_qs(query).items()}
        kind = kind_of(method, path, asked)
        asked |= json.loads(body) if body else {}
        fate = self.next[kind].popleft() if self.next[kind] else self.fates(kind)
        now = asyncio.get_running_loop().time()
        passed = Passed(kind, now, asked, fate, writer)
        self.passed.append(passed)
        assert len(self.passed) <= MOST_REQUESTS, "a program asks without end"
        self.news.set()
        self.news = asyncio.Event()
        self._keep(self._carry(passed, head + body, reader))

    async def _carry(
        self, passed: Passed, request: bytes, reader: asyncio.StreamReader
    ) -> None:
        fate, writer = passed.fate, passed.program
        await asyncio.sleep(fate.before)
        if fate.late is not None:
            await fate.late.wait()
        await self.clear.wait()
        if fate.never_comes:
            writer.transport.abort()
            return
        if fate.forged is not None:
            await asyncio.sleep(fate.after)
            self._forge(writer, *fate.forged)
            return
        try:
            there, out = await asyncio.open_connection("127.0.0.1", self.port())
        except ConnectionError:
            writer.transport.abort()
            return
        passed.service = out
        out.write(request)
        passed.came.set()
        self._keep(self._pipe(passed, reader, out))
        with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
            head = await there.readuntil(b"\r\n\r\n")
            passed.status.set_result(int(head.split(b" ", 2)[1]))
            await asyncio.sleep(fate.after)
            if fate.held_back is not None:
                await fate.held_back.wait()
            await self.clear.wait()
            if fate.reply_is_lost:
                passed.cut()
                return
            if fate.forged_after is not None:
                self._forge(writer, *fate.forged_after)
                return
            writer.write(head)
            await self._pipe(passed, there, writer)
            return
        writer.transport.abort()

    def _forge(self, writer: asyncio.StreamWriter, status: int, said: object) -> None:
        body = said if isinstance(said, bytes) else json.dumps(said).encode()
        head = f"HTTP/1.1 {status} Forged\r\nContent-Length: {len(body)}\r\n\r\n"
        writer.write(head.encode() + body)
        writer.close()

    async def _pipe(
        self,
        passed: Passed,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        with contextlib.suppress(ConnectionError):
            while data := await reader.read(65536):
                if passed.fate.chunk is not None:
                    await asyncio.sleep(passed.fate.chunk())
                await self.clear.wait()
                if passed.stranded:
                    return
                writer.write(data)
        await self.clear.wait()
        if writer is passed.service:
            await asyncio.wait({passed.status})
        if not passed.stranded:
            writer.close()
