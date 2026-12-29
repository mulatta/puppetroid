import asyncio
import base64
import contextlib
import hashlib
import json
import os
import socket
from pathlib import Path
from typing import Any

from puppetroid import adapter
from puppetroid.adapter import Connection, Refused
from puppetroid.adapter.request import PIECE
from puppetroid.companion import Start

WAIT = 2
MAX_LINE = 262144
PING = {"type": "ping"}
URI = "content://com.example.messenger.files/pictures/7"


def line(message: dict[str, Any]) -> bytes:
    return json.dumps(message, ensure_ascii=False).encode() + b"\n"


def key(package: str, seq: int) -> str:
    return f"0|{package}|{seq}|null|10001"


def ready(
    stream: str, data: bytes, mime: str | None = "image/jpeg", uri: str = URI
) -> dict[str, Any]:
    return {
        "state": "ready",
        "id": stream,
        "uri": uri,
        "mime": mime,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def entry(media: dict[str, Any] | None, text: str = "사진") -> dict[str, Any]:
    return {
        "text": text,
        "time": 1000,
        "sender": "친구",
        "sender_key": "person-7",
        "extras": {},
        "media": media,
    }


def described(
    call: str, state: str, number: str | None = None, **said: Any
) -> dict[str, Any]:
    marks = {"dialed": False, "app": False}
    return {"call": call, "state": state, "number": number} | marks | said


class Phone:
    def __init__(
        self, token: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ):
        self.token = token
        self.reader = reader
        self.writer = writer
        self.seq = 0
        self.limits: dict[str, Any] | None = None

    def send(self, **message: Any) -> None:
        self.writer.write(line(message))

    def send_raw(self, data: bytes) -> None:
        self.writer.write(data)

    def hello(
        self,
        session: str = "s1",
        token: str | None = None,
        dropped: int = 0,
        version: int = 13,
        keys: dict[str, str] | None = None,
    ) -> None:
        self.send(
            type="hello",
            token=self.token if token is None else token,
            session=session,
            version=version,
            dropped=dropped,
        )
        self.state_keys(keys or {})

    def state_keys(self, keys: dict[str, str], last: bool = True) -> None:
        stated = [{"key": key, "package": package} for key, package in keys.items()]
        self.send(type="keys", keys=stated, last=last)

    def post(
        self,
        package: str,
        text: str = "안녕",
        seq: int | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> int:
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
            messages=messages or [],
            is_group=False,
            shortcut_label=None,
            extras={},
            actions=[{"index": 0, "title": "Reply", "inputs": ["reply"]}],
        )
        return seq

    def stream(self, name: str, data: bytes, whole: bool = True) -> None:
        cuts = [data[at : at + PIECE] for at in range(0, len(data), PIECE)] or [b""]
        for n, cut in enumerate(cuts, 1):
            piece: dict[str, Any] = {
                "stream": name,
                "data": base64.b64encode(cut).decode(),
            }
            if whole and n == len(cuts):
                piece |= {"last": True, "sha256": hashlib.sha256(data).hexdigest()}
            self.send(type="piece", **piece)

    def picture(self, package: str, stream: str, data: bytes, **media: Any) -> int:
        self.stream(stream, data)
        return self.post(package, messages=[entry(ready(stream, data, **media))])

    def call(
        self, call: str, state: str, number: str | None = None, **said: Any
    ) -> None:
        self.send(type="call", **described(call, state, number, **said))

    def calls(self, *calls: dict[str, Any]) -> None:
        self.send(type="calls", calls=[{"answered": False} | call for call in calls])

    def remove(self, package: str, seq: int, reason: str = "app") -> None:
        self.send(type="removed", package=package, key=key(package, seq), reason=reason)

    async def _line(self) -> dict[str, Any] | None:
        data = await asyncio.wait_for(self.reader.readline(), WAIT)
        return json.loads(data) if data else None

    async def receive(self) -> dict[str, Any] | None:
        while (message := await self._line()) == PING:
            pass
        return message

    async def ping(self) -> dict[str, Any] | None:
        while (message := await self._line()) not in (PING, None):
            pass
        return message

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
        self.writers: list[asyncio.StreamWriter] = []
        self.starts: list[Start] = []

    async def open(self, device: str, token: str, start: Start) -> socket.socket:
        self.starts.append(start)
        ours, theirs = socket.socketpair()
        reader, writer = await asyncio.open_connection(
            sock=theirs, limit=adapter.MAX_LINE
        )
        self.writers.append(writer)
        await self.phones.put(Phone(token, reader, writer))
        return ours

    async def close(self) -> None:
        for writer in self.writers:
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()

    async def phone(self) -> Phone:
        return await asyncio.wait_for(self.phones.get(), WAIT)


class Users:
    def __init__(self, *names: str):
        self.uids = {name: os.getuid() + n for n, name in enumerate(names, 1)}
        self.stranger = os.getuid() + len(names) + 1
        self.peer = self.uids[names[0]]
        self.identified = 0

    def uid_of(self, user: str) -> int:
        return self.uids[user]

    def peer_uid(self, sock: socket.socket) -> int:
        self.identified += 1
        return self.peer

    def connect_as(self, user: str) -> None:
        self.peer = self.uids[user]


class Adapter:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        protocol: int | None = None,
    ):
        self.writer = writer
        self.connection = Connection(reader, writer, protocol)
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.collecting = asyncio.create_task(self._collect())

    @classmethod
    async def connect(cls, path: Path, name: str | None = None) -> "Adapter":
        streams = await asyncio.open_unix_connection(path, limit=adapter.MAX_LINE)
        opened = cls(*streams, None if name else adapter.PROTOCOL)
        if name is not None:
            await asyncio.wait_for(opened.connection.hello(name), WAIT)
        return opened

    async def _collect(self) -> None:
        with contextlib.suppress(ConnectionError):
            while True:
                self.events.put_nowait(await self.connection.event())

    async def request(self, op: str, **args: Any) -> dict[str, Any]:
        try:
            return {"ok": True, "result": await self.connection.call(op, **args)}
        except Refused as e:
            named = {} if e.reason is None else {"reason": e.reason}
            return {"ok": False, "error": str(e)} | named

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
        self.collecting.cancel()
        await self.connection.close()
