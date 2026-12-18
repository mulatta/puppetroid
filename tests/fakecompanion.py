import asyncio
import itertools
import json
import socket
from pathlib import Path
from typing import Any

WAIT = 2
MAX_LINE = 262144


def line(message: dict[str, Any]) -> bytes:
    return json.dumps(message, ensure_ascii=False).encode() + b"\n"


def key(package: str, seq: int) -> str:
    return f"0|{package}|{seq}|null|10001"


class Phone:
    def __init__(
        self, token: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ):
        self.token = token
        self.reader = reader
        self.writer = writer
        self.seq = 0

    def send(self, **message: Any) -> None:
        self.writer.write(line(message))

    def send_raw(self, data: bytes) -> None:
        self.writer.write(data)

    def hello(
        self,
        session: str = "s1",
        token: str | None = None,
        dropped: int = 0,
        version: int = 2,
    ) -> None:
        self.send(
            type="hello",
            token=self.token if token is None else token,
            session=session,
            version=version,
            dropped=dropped,
        )

    def post(self, package: str, text: str = "안녕", seq: int | None = None) -> int:
        if seq is None:
            self.seq += 1
            seq = self.seq
        self.send(
            type="posted",
            seq=seq,
            package=package,
            key=key(package, seq),
            tag=None,
            post_time=1000 + seq,
            title="title",
            text=text,
            messages=[],
            is_group=False,
            shortcut_label=None,
            extras={},
            actions=[{"index": 0, "title": "Reply", "inputs": ["reply"]}],
        )
        return seq

    def remove(self, package: str, seq: int, reason: str = "app") -> None:
        self.send(type="removed", package=package, key=key(package, seq), reason=reason)

    async def receive(self) -> dict[str, Any] | None:
        data = await asyncio.wait_for(self.reader.readline(), WAIT)
        return json.loads(data) if data else None

    async def closed(self) -> bool:
        while True:
            data = await asyncio.wait_for(self.reader.readline(), WAIT)
            if not data:
                return True

    def close(self) -> None:
        self.writer.close()


class FakeCompanion:
    def __init__(self) -> None:
        self.phones: asyncio.Queue[Phone] = asyncio.Queue()

    async def open(self, device: str, token: str) -> socket.socket:
        ours, theirs = socket.socketpair()
        reader, writer = await asyncio.open_connection(sock=theirs)
        await self.phones.put(Phone(token, reader, writer))
        return ours

    async def phone(self) -> Phone:
        return await asyncio.wait_for(self.phones.get(), WAIT)


class Adapter:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.writer = writer
        self.ids = itertools.count(1)
        self.responses: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.reading = asyncio.create_task(self._read(reader))

    @classmethod
    async def connect(cls, path: Path, name: str | None = None) -> "Adapter":
        adapter = cls(*await asyncio.open_unix_connection(path, limit=2 * MAX_LINE))
        if name is not None:
            await adapter.call("hello", adapter=name, protocol=1)
        return adapter

    async def _read(self, reader: asyncio.StreamReader) -> None:
        while data := await reader.readline():
            message = json.loads(data)
            if "event" in message:
                self.events.put_nowait(message)
            else:
                self.responses.pop(message["id"]).set_result(message)

    async def request(self, op: str, **args: Any) -> dict[str, Any]:
        id = next(self.ids)
        future = asyncio.get_running_loop().create_future()
        self.responses[id] = future
        self.writer.write(
            json.dumps({"id": id, "op": op, "args": args}).encode() + b"\n"
        )
        return await future

    async def call(self, op: str, **args: Any) -> Any:
        response = await asyncio.wait_for(self.request(op, **args), WAIT)
        if not response["ok"]:
            raise AssertionError(response["error"])
        return response["result"]

    async def event(self) -> dict[str, Any]:
        return await asyncio.wait_for(self.events.get(), WAIT)

    def pending(self) -> int:
        return self.events.qsize()

    async def close(self) -> None:
        self.writer.close()
        self.reading.cancel()
