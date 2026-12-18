import asyncio
import json
import socket
import struct
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .companion import MAX_LINE, Companion, Message, encode
from .config import DAY
from .model import Finding, Reason
from .peer import AdapterUser, Cli, Peer
from .reconcile import CommandFailed
from .turn import Lease, LeaseError

if TYPE_CHECKING:
    from .owner import Owner


PROTOCOL = 1


class RequestError(Exception):
    pass


def peer_uid(sock: socket.socket) -> int:
    if sys.platform == "linux":
        credentials = sock.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        return struct.unpack("3i", credentials)[1]
    credentials = sock.getsockopt(0, socket.LOCAL_PEERCRED, struct.calcsize("IIh16I"))
    return struct.unpack_from("II", credentials)[1]


def _arg[T](args: dict[str, Any], name: str, kind: type[T]) -> T:
    value = args.get(name)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise RequestError(f"{name} is not a {kind.__name__}")
    return value


def _seconds(args: dict[str, Any], name: str, least: int) -> int | None:
    if args.get(name) is None:
        return None
    value = _arg(args, name, int)
    if not least <= value <= DAY:
        raise RequestError(f"{name} is not between {least} and {DAY}")
    return value


class Connection:
    def __init__(self, owner: "Owner", writer: asyncio.StreamWriter, uid: int):
        self.owner = owner
        self.writer = writer
        self.uid = uid
        self.adapter: str | None = None
        self.subscribed = False
        self.lease: Lease | None = None
        self.tasks: set[asyncio.Task[None]] = set()

    def send(self, message: Message) -> None:
        self.writer.write(encode(message))

    def spawn(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def handle(self, request: Message) -> None:
        id = request.get("id")
        try:
            op = OPS.get(request.get("op"))
            if op is None:
                raise RequestError(f"unknown op {request.get('op')!r}")
            if op is not hello and self.peer() != Cli():
                self.bound()
            args = request.get("args", {})
            if not isinstance(args, dict):
                raise RequestError("args is not an object")
            result = await op(self, args)
        except (RequestError, LeaseError, CommandFailed, OSError) as e:
            self.send({"id": id, "ok": False, "error": str(e)})
            return
        self.send({"id": id, "ok": True, "result": result})

    def peer(self) -> Peer | None:
        return self.owner.peers.identify(self.uid)

    def bound(self) -> str:
        if self.adapter is None:
            raise RequestError("this op needs hello first")
        if self.peer() != AdapterUser(self.adapter):
            raise RequestError(
                f"adapter {self.adapter!r} is no longer registered to this user"
            )
        return self.adapter

    def held(self) -> Lease:
        if self.lease is None:
            raise LeaseError("this op needs lease.open first")
        return self.lease

    def companion(self) -> tuple[str, Companion]:
        name = self.bound()
        adapter = self.owner.adapters[name]
        companion = self.owner.companions.get(adapter.device)
        if not adapter.requires.notifications or companion is None:
            raise RequestError(f"adapter {name!r} requires no notifications")
        return name, companion

    async def stream(
        self, name: str, companion: Companion, queue: asyncio.Queue[Message]
    ) -> None:
        try:
            while True:
                message = await queue.get()
                if self.peer() != AdapterUser(name):
                    return
                self.send(message)
                await self.writer.drain()
        finally:
            companion.feed.unsubscribe(name, queue)


async def hello(connection: Connection, args: dict[str, Any]) -> Message:
    if connection.adapter is not None:
        raise RequestError("hello was already said")
    name = _arg(args, "adapter", str)
    protocol = _arg(args, "protocol", int)
    if protocol != PROTOCOL:
        raise RequestError(
            f"protocol {protocol} is not known, the owner speaks {PROTOCOL}"
        )
    adapter = connection.owner.adapters.get(name)
    if adapter is None:
        raise RequestError(f"no adapter {name!r} is registered")
    if connection.peer() != AdapterUser(name):
        raise RequestError(f"adapter {name!r} is registered to another user")
    connection.adapter = name
    return {"device": adapter.device, "protocol": PROTOCOL}


async def wait_ready(connection: Connection, args: dict[str, Any]) -> Message:
    await connection.owner.wait_ready(connection.bound())
    return {}


async def health_report(connection: Connection, args: dict[str, Any]) -> Message:
    name = connection.bound()
    findings: list[Finding] = []
    for entry in _arg(args, "findings", list):
        if not isinstance(entry, dict):
            raise RequestError("a finding is not an object")
        path = _arg(entry, "path", str)
        detail = entry.get("detail")
        if detail is not None and not isinstance(detail, str):
            raise RequestError("detail is not a string")
        findings.append(
            Finding(f"adapters.{name}.{path}", Reason.UNHEALTHY, detail=detail)
        )
    connection.owner.report_health(name, findings)
    return {}


async def subscribe(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    if connection.subscribed:
        raise RequestError("this connection already subscribed")
    connection.subscribed = True
    queue = companion.feed.subscribe(name)
    connection.spawn(connection.stream(name, companion, queue))
    return {}


async def ack(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    companion.ack(name, _arg(args, "session", str), _arg(args, "seq", int))
    return {}


async def reply(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    return await companion.reply(
        _arg(args, "session", str),
        _arg(args, "key", str),
        _arg(args, "action", int),
        _arg(args, "text", str),
    )


async def act(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    return await companion.act(
        _arg(args, "session", str), _arg(args, "key", str), _arg(args, "action", int)
    )


async def lease_open(connection: Connection, args: dict[str, Any]) -> Message:
    name = connection.bound()
    owner = connection.owner
    device = owner.adapters[name].device
    longest = owner.lease_timeouts[device]
    timeout = _seconds(args, "timeout", 1) or longest
    if timeout > longest:
        raise RequestError(f"timeout is more than the device's {longest} s")
    wait = _seconds(args, "wait", 0)
    if connection.lease is not None and connection.lease.ended is None:
        raise RequestError("this connection already holds or awaits a lease")
    connection.lease = Lease(device, name, timeout)
    await owner.open_lease(connection.lease, wait)
    return {"timeout": connection.lease.timeout}


async def lease_close(connection: Connection, args: dict[str, Any]) -> Message:
    connection.owner.close_lease(connection.held())
    return {}


type Op = Callable[[Connection, dict[str, Any]], Awaitable[Message]]

OPS: dict[object, Op] = {
    "hello": hello,
    "device.wait_ready": wait_ready,
    "health.report": health_report,
    "notifications.subscribe": subscribe,
    "notifications.ack": ack,
    "notifications.reply": reply,
    "notifications.act": act,
    "lease.open": lease_open,
    "lease.close": lease_close,
}


async def _serve(
    owner: "Owner", reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    connection = Connection(owner, writer, peer_uid(writer.get_extra_info("socket")))
    if connection.peer() is None:
        writer.close()
        return
    try:
        while line := await reader.readline():
            try:
                request = json.loads(line)
            except ValueError:
                request = None
            if not isinstance(request, dict):
                connection.send({"id": None, "ok": False, "error": "not a JSON object"})
                continue
            try:
                encode(request)
            except UnicodeEncodeError:
                id = request.get("id")
                connection.send(
                    {
                        "id": id if isinstance(id, int) else None,
                        "ok": False,
                        "error": "a string is not valid Unicode",
                    }
                )
                continue
            connection.spawn(connection.handle(request))
    except (ValueError, OSError):
        pass
    finally:
        for task in connection.tasks:
            task.cancel()
        if connection.lease is not None:
            owner.end_lease(connection.lease, "the connection closed")
        writer.close()


async def listen(owner: "Owner", path: Path) -> asyncio.Server:
    path.unlink(missing_ok=True)
    return await asyncio.start_unix_server(
        lambda reader, writer: _serve(owner, reader, writer), path, limit=MAX_LINE
    )
