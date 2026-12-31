import asyncio
import base64
import contextlib
import hashlib
import itertools
import json
import secrets
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, BinaryIO

from .request import PIECE, PROTOCOL
from .screen import Device, SharedFile

SOCKET = Path("/run/puppetroid/owner.sock")
MAX_REQUEST = 262144
MAX_LINE = 524288
COMMAND_FD = "PUPPETROID_COMMAND_FD"

type Message = dict[str, Any]


class Refused(Exception):
    def __init__(self, error: str, reason: str | None = None):
        super().__init__(error)
        self.reason = reason


class UnknownProtocol(Exception):
    pass


class Mismatch(Exception):
    pass


class NotSent(ConnectionError):
    pass


class Connection:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        protocol: int | None = None,
        path: str | Path = SOCKET,
    ):
        self.device: str | None = None
        self._adapter: str | None = None
        self._protocol = protocol
        self._path = path
        self._reader = reader
        self._writer = writer
        self._ids = itertools.count(1)
        self._responses: dict[int, asyncio.Future[Message]] = {}
        self._events: asyncio.Queue[Message | None] = asyncio.Queue()
        self._ended: str | None = None
        self._leaving = False
        self._reading = asyncio.create_task(self._read(reader))

    async def _read(self, reader: asyncio.StreamReader) -> None:
        why = "the owner closed the connection"
        try:
            while line := await reader.readline():
                message = json.loads(line)
                if not isinstance(message, dict):
                    why = "the owner sent a line that is no JSON object"
                    break
                if "event" in message:
                    self._events.put_nowait(message)
                    continue
                waiting = self._responses.get(message.get("id"))
                if waiting is not None and not waiting.done():
                    waiting.set_result(message)
                if self._leaving:
                    why = "the connection left the line protocol"
                    break
        except asyncio.CancelledError:
            why = "the connection was closed"
            raise
        except (ValueError, OSError) as e:
            why = f"the connection to the owner broke: {e}"
        finally:
            self._ended = why
            for waiting in self._responses.values():
                if not waiting.done():
                    waiting.set_exception(ConnectionError(why))
            self._events.put_nowait(None)

    async def hello(self, adapter: str) -> None:
        result = await self.call("hello", adapter=adapter, protocol=PROTOCOL)
        if result.get("protocol") != PROTOCOL:
            raise UnknownProtocol(
                f"the owner speaks protocol {result.get('protocol')!r}, "
                f"and this module speaks {PROTOCOL}"
            )
        self.device = result["device"]
        self._adapter = adapter

    async def call(self, op: str, /, ref: str | None = None, **args: Any) -> Any:
        id = next(self._ids)
        request = {"id": id, "op": op, "args": args}
        if ref is not None:
            request["ref"] = ref
        if self._protocol is not None:
            request["protocol"] = self._protocol
        line = json.dumps(request, ensure_ascii=False).encode()
        if len(line) > MAX_REQUEST:
            raise ValueError(
                f"a request of {len(line)} bytes is over "
                f"the {MAX_REQUEST} that the owner reads"
            )
        if self._ended is not None:
            raise NotSent(self._ended)
        waiting = self._responses[id] = asyncio.get_running_loop().create_future()
        try:
            self._writer.write(line + b"\n")
            response = await waiting
        finally:
            del self._responses[id]
        if not response["ok"]:
            raise Refused(response["error"], response.get("reason"))
        return response["result"]

    async def another(self) -> "Connection":
        if self._adapter is None:
            raise ValueError("another connection needs hello first")
        return await connect(self._adapter, self._path)

    async def leave(
        self, op: str, /, ref: str | None = None, **args: Any
    ) -> tuple[Any, asyncio.StreamReader, asyncio.StreamWriter]:
        self._leaving = True
        return await self.call(op, ref, **args), self._reader, self._writer

    async def pieces(self, op: str, **args: Any) -> bytes:
        data = bytearray()
        last = False
        while not last:
            piece = await self.call(op, **args, offset=len(data))
            data += base64.b64decode(piece["data"])
            last = piece["last"]
        return bytes(data)

    async def media(self, session: str, seq: int, media: Message) -> bytes:
        data = await self.pieces(
            "notifications.media", session=session, seq=seq, media=media["id"]
        )
        if (
            len(data) != media["size"]
            or hashlib.sha256(data).hexdigest() != media["sha256"]
        ):
            raise Mismatch(
                f"media {media['id']!r} is not the {media['size']} bytes "
                "that its entry describes"
            )
        return data

    @contextlib.asynccontextmanager
    async def put_file(
        self, name: str, mime: str, file: BinaryIO
    ) -> AsyncGenerator[SharedFile]:
        id = secrets.token_hex(8)
        connection = await self.another()
        try:
            piece = file.read(PIECE)
            last = False
            while not last:
                following = file.read(PIECE)
                last = not following
                data = base64.b64encode(piece).decode()
                await connection.call("files.put", file=id, data=data, last=last)
                piece = following
            yield {"file": id, "name": name, "mime": mime}
        finally:
            await connection.close()

    async def fetched(self, file: SharedFile, timeout: int) -> bool:
        answer = await self.call("files.fetched", file=file["file"], timeout=timeout)
        return answer["fetched"]

    @contextlib.asynccontextmanager
    async def screen(
        self,
        macro: str,
        timeout: int | None = None,
        wait: int | None = None,
        unless_in_use: bool = False,
    ) -> AsyncGenerator[Device]:
        given: dict[str, Any] = {"timeout": timeout, "wait": wait}
        given = {name: value for name, value in given.items() if value is not None}
        connection = await self.another()
        try:
            opened = await connection.call(
                "lease.open", grant=macro, unless_in_use=unless_in_use, **given
            )
            try:
                yield Device(connection.call, opened["app"])
            finally:
                with contextlib.suppress(Refused, ConnectionError):
                    await connection.call("lease.close")
        finally:
            await connection.close()

    async def event(self) -> Message:
        event = await self._events.get()
        if event is None:
            self._events.put_nowait(None)
            raise ConnectionError(self._ended)
        return event

    async def close(self) -> None:
        self._reading.cancel()
        try:
            await asyncio.wait([self._reading])
        finally:
            self._writer.close()
        with contextlib.suppress(OSError):
            await self._writer.wait_closed()


async def connect(adapter: str, path: str | Path = SOCKET) -> Connection:
    reader, writer = await asyncio.open_unix_connection(path, limit=MAX_LINE)
    connection = Connection(reader, writer, path=path)
    try:
        await connection.hello(adapter)
    except BaseException:
        await connection.close()
        raise
    return connection
