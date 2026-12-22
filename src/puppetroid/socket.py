import asyncio
import base64
import json
import re
import socket
import struct
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import phone
from .adapter import access, frames
from .adapter.access import Channel, Grants, Macro, Role, Rules, Whole
from .adapter.frames import Frame, FrameError
from .adapter.selector import Selector, SelectorError, parse_selector
from .adapter.stderr import log
from .audio import Lost, Talk
from .audit import (
    MAX_REF,
    SCOPE,
    Intact,
    MaintenanceRecord,
    OpRecord,
    Scope,
    summary,
)
from .companion import (
    MAX_LINE,
    Companion,
    Message,
    Unanswered,
    encode,
)
from .config import DAY, ConfigError, only_device
from .contract import OWNER
from .model import Finding, Reason
from .peer import AdapterUser, Cli, Peer, label
from .phone import (
    Axis,
    Call,
    Confined,
    Direction,
    Done,
    Failed,
    Failure,
    Key,
    Node,
    Outcome,
    OutsideGrant,
    Point,
    Scrolled,
    Unknown,
    Until,
)
from .reconcile import CommandFailed
from .stream import PIECE
from .turn import Lease, LeaseError, Stale
from .uiautomator import Uiautomator

if TYPE_CHECKING:
    from .owner import Owner


PROTOCOL: int = OWNER["version"]
FIRST = 1
MAX_RESPONSE = 2 * MAX_LINE
MAX_SWIPE_MS = 10000
REST = 5
MAX_ROWS = 1000
MAX_ID = (1 << 63) - 1
TABLES = ("sms", "mms")
MAINTENANCE = frozenset({"device.shell"})
MAX_STDIN = 16384
MAX_UNREAD = 160000
NOT_ALLOWED = "it may no longer have the audio of a call"
SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")
LOCAL_SCHEMES = frozenset(
    {"file", "content", "intent", "android-app", "javascript", "data"}
)


PEERS: dict[object, frozenset[Role]] = {
    op: frozenset(Role(peer) for peer in entry["peers"])
    for op, entry in OWNER["ops"].items()
}
CLAIMS: dict[object, Channel] = {
    op: Channel(entry["claim"])
    for op, entry in OWNER["ops"].items()
    if "claim" in entry
}
RULES = Rules(PEERS, CLAIMS)
LEASED = frozenset(
    op
    for op, entry in OWNER["ops"].items()
    if entry["turn"] in ("lease", "lease or alone", "lease or seen")
)
WRITES = frozenset(
    op
    for op, entry in OWNER["ops"].items()
    if entry["turn"] in ("takes", "lease or seen") or "claim" in entry
)


class RequestError(Exception):
    def __init__(self, error: str, reason: str | None = None):
        super().__init__(error)
        self.reason = reason


class Untrusted(Exception):
    def __init__(self, outcome: Outcome | Scrolled):
        self.outcome = outcome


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


def _flag(args: dict[str, Any], name: str) -> bool:
    value = args.get(name, False)
    if not isinstance(value, bool):
        raise RequestError(f"{name} is not a boolean")
    return value


def _named(args: dict[str, Any], name: str) -> str:
    value = _arg(args, name, str)
    if not value:
        raise RequestError(f"{name} is empty")
    return value


def _whole(args: dict[str, Any], name: str, most: int) -> int:
    value = _arg(args, name, int)
    if not 0 <= value <= most:
        raise RequestError(f"{name} is not between 0 and {most}")
    return value


def _choice[T](args: dict[str, Any], name: str, choices: dict[str, T]) -> T:
    value = args.get(name)
    if not isinstance(value, str) or value not in choices:
        raise RequestError(f"{name} is not one of {', '.join(choices)}")
    return choices[value]


def _url(args: dict[str, Any]) -> str:
    url = _named(args, "url")
    scheme, colon, _ = url.partition(":")
    scheme = scheme.lower()
    if not colon or not SCHEME.fullmatch(scheme):
        raise RequestError("url has no scheme")
    if scheme in LOCAL_SCHEMES:
        raise RequestError(f"url of the scheme {scheme} is not opened")
    if any(c.isspace() or not c.isprintable() for c in url):
        raise RequestError("url holds a space or a control character")
    return url


def _typed(args: dict[str, Any], name: str) -> str | None:
    value = args.get(name)
    if value is not None and (
        not isinstance(value, str) or len(value.encode()) > MAX_STDIN
    ):
        raise RequestError(f"{name} is not a text of at most {MAX_STDIN} bytes")
    return value


def _scripted(request: Message) -> bool:
    args = request.get("args")
    return (
        request.get("op") == "lease.open"
        and isinstance(args, dict)
        and args.get("script") is not None
    )


def _unknown_protocol(protocol: object) -> str:
    return f"protocol {protocol!r} is not known, the owner speaks {PROTOCOL}"


def _ref(request: Message) -> str | None:
    ref = request.get("ref")
    return ref if isinstance(ref, str) and 0 < len(ref) <= MAX_REF else None


def _point(value: object, name: str) -> Point:
    if not isinstance(value, dict):
        raise RequestError(f"{name} is not a point")
    return Point(_arg(value, "x", int), _arg(value, "y", int))


def _selector(value: object, name: str) -> Selector:
    try:
        return parse_selector(value, name)
    except SelectorError as e:
        raise RequestError(str(e)) from None


def _reach(server: Uiautomator, macro: Macro | None, front: bool) -> Call:
    if macro is None:
        return server.call
    return Confined(server.call, macro.grant.app, front)


def _look(rest: int, macro: Macro | None, server: Uiautomator) -> Message:
    call = _reach(server, macro, front=False)
    rested = phone.rest(call, rest)
    nodes = phone.read(call, None, True)
    return _screen(nodes) | {"rested": rested}


def _screen(nodes: list[Node]) -> Message:
    return {
        "nodes": [_node(node) for node in nodes],
        "package": nodes[0].package if nodes else "",
    }


def _node(node: Node) -> Message:
    return {
        "class": node.class_name,
        "res_id": node.res_id,
        "text": node.text,
        "desc": node.desc,
        "bounds": list(node.bounds),
        "clickable": node.clickable,
        "long_clickable": node.long_clickable,
        "enabled": node.enabled,
        "checkable": node.checkable,
        "checked": node.checked,
        "selected": node.selected,
        "parent": node.parent,
    }


def _outcome(outcome: Outcome | Scrolled) -> Message:
    match outcome:
        case Done():
            return {"outcome": "done"}
        case Scrolled(found):
            return {"outcome": "done", "found": found}
        case Unknown():
            return {"outcome": "unknown"}
        case Failed(reason, nodes, detail):
            message: Message = {"outcome": "failed", "reason": reason}
            if nodes:
                message["nodes"] = [_node(node) for node in nodes]
            if detail is not None:
                message["detail"] = detail
            return message


class Connection:
    def __init__(self, owner: "Owner", writer: asyncio.StreamWriter, uid: int):
        self.owner = owner
        self.writer = writer
        self.uid = uid
        self.adapter: str | None = None
        self.subscribed = False
        self.watching = False
        self.following = False
        self.lease: Lease | None = None
        self.talk: Talk | None = None
        self.tasks: set[asyncio.Task[None]] = set()

    def send(self, message: Message) -> None:
        self.writer.write(encode(message))

    def spawn(self, work: Awaitable[None]) -> asyncio.Task[None]:
        task = asyncio.ensure_future(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def handle(self, request: Message) -> None:
        started = time.monotonic()
        ran: list[int] = []
        needed: list[str] = []
        SCOPE.set(Scope(self.owner.audit, ids=ran))
        try:
            response = await self.answer(request, needed)
            line = encode(response)
        except BaseException as e:
            if not isinstance(e, Exception):
                gone = isinstance(e, asyncio.CancelledError)
                ended = "cancelled" if gone else f"error: {type(e).__name__}"
                self.record(request, ended, None, started, ran, needed=needed)
                raise
            asyncio.get_running_loop().call_exception_handler(
                {"message": "a request broke the owner", "exception": e}
            )
            error = f"the owner failed: {type(e).__name__}"
            response = {"id": request.get("id"), "ok": False, "error": error}
            line = encode(response)
        result = response.get("result")
        if len(line) > MAX_RESPONSE and isinstance(result, dict) and "screen" in result:
            del result["screen"]
            result["unread"] = "too_large"
            line = encode(response)
        if len(line) > MAX_RESPONSE:
            error = f"the result is over the {MAX_RESPONSE} bytes of a line"
            response = {"id": response["id"], "ok": False, "error": error}
            line = encode(response)
        result = response.get("result")
        run = result.get("run") if isinstance(result, dict) else None
        written = self.record(request, *summary(response), started, ran, run, needed)
        if isinstance(result, dict) and _scripted(request):
            result["record"] = written
            line = encode(response)
        await asyncio.wrap_future(self.owner.audit.settled(written))
        self.writer.write(line)

    async def answer(self, request: Message, needed: list[str]) -> Message:
        id = request.get("id")
        try:
            first = FIRST if isinstance(self.peer(), Cli) else PROTOCOL
            spoken = request.get("protocol", first)
            if type(spoken) is not int or spoken != PROTOCOL:
                raise RequestError(_unknown_protocol(spoken))
            op = OPS.get(request.get("op"))
            if op is None:
                raise RequestError(f"unknown op {request.get('op')!r}")
            if request.get("ref") is not None and _ref(request) is None:
                raise RequestError(f"ref is not a string of 1 to {MAX_REF} characters")
            args = request.get("args", {})
            if not isinstance(args, dict):
                raise RequestError("args is not an object")
            macro = None if self.lease is None else self.lease.macro
            state = access.State(self.posted, macro)
            decision = access.decide(RULES, self.who(), request["op"], args, state)
            if decision.claim is not None:
                needed.append(decision.claim)
            if isinstance(decision, access.Refused):
                raise RequestError(decision.error)
            unavailable = self.owner.audit.unavailable()
            if unavailable is not None and request["op"] in WRITES:
                raise RequestError(f"audit unavailable: {unavailable}")
            result = await op(self, args)
        except OutsideGrant:
            result = _outcome(Failed(Failure.OUTSIDE_GRANT))
        except RequestError as e:
            named = {} if e.reason is None else {"reason": e.reason}
            return {"id": id, "ok": False, "error": str(e)} | named
        except (LeaseError, CommandFailed, OSError) as e:
            return {"id": id, "ok": False, "error": str(e)}
        return {"id": id, "ok": True, "result": result}

    def record(
        self,
        request: Message,
        result: str,
        count: int | None,
        started: float,
        ran: list[int] | None = None,
        run: int | None = None,
        needed: Sequence[str] = (),
    ) -> int:
        name = request.get("op")
        known = isinstance(name, str) and name in OPS
        args = request.get("args")
        typed = name in MAINTENANCE or _scripted(request)
        kind = MaintenanceRecord if typed else OpRecord
        return self.owner.audit.record(
            kind(
                peer=self.peer_name(),
                device=self.device(name, args),
                op=name if known else None,
                args=self.owner.audit.args(name, args)
                if known and isinstance(args, dict)
                else {},
                ref=_ref(request),
                result=result if known or name is None else "error: unknown op",
                ms=round((time.monotonic() - started) * 1000),
                count=count,
                adb=tuple(ran) if ran else None,
                run=run,
                claim=needed[0] if needed else None,
            )
        )

    async def refuse(self, id: object, error: str) -> None:
        written = self.record({}, f"error: {error}", None, time.monotonic())
        await asyncio.wrap_future(self.owner.audit.settled(written))
        self.send({"id": id, "ok": False, "error": error})

    def peer_name(self) -> str:
        peer = self.peer()
        return f"uid:{self.uid}" if peer is None else label(peer)

    def device(self, op: object, args: object) -> str | None:
        peer = self.peer()
        if isinstance(peer, AdapterUser) and peer.adapter in self.owner.adapters:
            return self.owner.adapters[peer.adapter].device
        if isinstance(peer, Cli) and op in LEASED and self.lease is not None:
            return self.lease.device
        if isinstance(peer, Cli) and isinstance(args, dict):
            device = args.get("device")
            return device if isinstance(device, str) else None
        return None

    def peer(self) -> Peer | None:
        return self.owner.peers.identify(self.uid)

    def who(self) -> access.Who:
        match self.peer():
            case Cli():
                return access.Cli(self.adapter)
            case AdapterUser() if self.adapter is None:
                return access.Unnamed()
            case AdapterUser(name) if name == self.adapter:
                spec = self.owner.adapters[name]
                channels = {
                    Channel.NOTIFICATIONS: spec.requires.notifications,
                    Channel.SMS: spec.requires.sms,
                    Channel.CALLS: spec.requires.calls,
                }
                linked = spec.device in self.owner.companions
                return access.Adapter(
                    name,
                    frozenset(c for c, read in channels.items() if linked and read),
                    spec.claims,
                    spec.screen,
                )
            case _:
                return access.Unregistered(self.adapter)

    def posted(self, session: str) -> Mapping[str, str] | None:
        _, companion = self.companion()
        return companion.posted(session)

    def may(self, op: str) -> bool:
        state = access.State(self.posted)
        decision = access.decide(RULES, self.who(), op, {}, state)
        return isinstance(decision, access.Allowed)

    def bound(self) -> str:
        if self.adapter is None:
            raise RequestError("this op needs hello first")
        return self.adapter

    def held(self) -> Lease:
        if self.lease is None:
            raise LeaseError("this op needs lease.open first")
        return self.lease

    def alone(self) -> bool:
        live = self.lease is not None and self.lease.ended is None
        return not live and self.whole()

    def whole(self) -> bool:
        who = self.who()
        return isinstance(who, access.Adapter) and isinstance(who.screen, Whole)

    def screen(self) -> str:
        if self.alone():
            return self.owner.adapters[self.bound()].device
        return self.held().device

    def longest(self) -> int:
        if self.alone():
            return self.owner.lease_timeouts[self.screen()]
        return self.held().timeout

    def macro(self) -> Macro | None:
        return None if self.lease is None or self.alone() else self.lease.macro

    async def look[T](self, work: Callable[[Call], T], front: bool) -> tuple[T, int]:
        macro = self.macro()

        def looked(server: Uiautomator) -> T | OutsideGrant:
            try:
                return work(_reach(server, macro, front))
            except OutsideGrant as e:
                return e

        if self.alone():
            found, version = await self.owner.alone(self.screen(), looked, None)
        else:
            found, version = await self.owner.op(self.held(), looked)
        if isinstance(found, OutsideGrant):
            raise found
        return found, version

    def rest(self, args: dict[str, Any]) -> int | None:
        if args.get("then") is None:
            if args.get("rest") is not None:
                raise RequestError("rest goes with then")
            return None
        _choice(args, "then", {"read": None})
        if args.get("rest") is None:
            return min(REST, self.longest())
        return _whole(args, "rest", self.longest())

    async def act(
        self,
        args: dict[str, Any],
        work: Callable[[Call], Outcome | Scrolled],
        front: bool,
    ) -> Message:
        rest = self.rest(args)
        macro = self.macro()
        look = None if rest is None else partial(_look, rest, macro)

        def then(server: Uiautomator) -> tuple[Outcome | Scrolled, Message | None]:
            try:
                outcome = work(_reach(server, macro, front))
            except OutsideGrant:
                outcome = Failed(Failure.OUTSIDE_GRANT)
            if isinstance(outcome, Unknown):
                raise Untrusted(outcome)
            if macro is not None and isinstance(outcome, Failed):
                outcome = replace(outcome, detail=None)
            if look is None:
                return outcome, None
            try:
                return outcome, look(server)
            except CommandFailed as e:
                raise Untrusted(outcome) from e

        try:
            if args.get("seen") is None:
                (outcome, screen), version = await self.owner.op(
                    self.held(), then, writes=True
                )
            else:
                seen = _arg(args, "seen", int)
                if not self.whole():
                    raise RequestError("seen is for an adapter with the screen")
                if not self.alone():
                    raise RequestError("an op inside a lease takes no seen")
                (outcome, screen), version = await self.owner.alone(
                    self.screen(), then, seen, look
                )
        except Stale as e:
            if e.__cause__ is not None:
                log(f"{self.screen()}: no read after a popup: {e.__cause__}")
            stale = {"outcome": "failed", "reason": "stale", "version": e.version}
            if e.popup is not None:
                stale["popup"] = e.popup
            if e.screen is not None:
                stale["screen"] = e.screen | {"version": e.version}
            return stale
        except Untrusted as e:
            if e.__cause__ is not None:
                log(f"{self.screen()}: no read after a write: {e.__cause__}")
            return _outcome(e.outcome)
        if screen is None:
            return _outcome(outcome)
        return _outcome(outcome) | {"screen": screen | {"version": version}}

    def companion(self) -> tuple[str, Companion]:
        name = self.bound()
        return name, self.owner.companions[self.owner.adapters[name].device]

    async def stream(
        self, name: str, queue: asyncio.Queue[Message], stop: Callable[[], None]
    ) -> None:
        try:
            while True:
                message = await queue.get()
                if self.peer() != AdapterUser(name):
                    return
                self.send(message)
                await self.writer.drain()
        finally:
            stop()


async def hello(connection: Connection, args: dict[str, Any]) -> Message:
    name = _arg(args, "adapter", str)
    protocol = _arg(args, "protocol", int)
    if protocol != PROTOCOL:
        raise RequestError(_unknown_protocol(protocol))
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
    stop = partial(companion.feed.unsubscribe, name, queue)
    connection.spawn(connection.stream(name, queue, stop))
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
    name, companion = connection.companion()
    session, key = _arg(args, "session", str), _arg(args, "key", str)
    action = _arg(args, "action", int)
    refused = companion.refusal(session, key)
    if refused is not None:
        return refused
    return await connection.owner.act(
        connection.owner.adapters[name].device,
        connection.peer(),
        partial(companion.act, session, key, action),
    )


async def media(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    session, seq = _arg(args, "session", str), _arg(args, "seq", int)
    wanted = _arg(args, "media", str)
    data = companion.feed.media(name, session, seq, wanted)
    if data is None:
        raise RequestError(
            f"notification {seq} of session {session!r} keeps no media {wanted!r}"
        )
    offset = _whole(args, "offset", len(data))
    return _piece(data[offset : offset + PIECE], offset, len(data))


def _piece(data: bytes, offset: int, size: int) -> Message:
    return {
        "data": base64.b64encode(data).decode(),
        "last": offset + len(data) == size,
    }


async def sms_read(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    after = args.get("after")
    if not isinstance(after, dict):
        raise RequestError("after is not an object")
    ids = {table: _whole(after, table, MAX_ID) for table in TABLES}
    limit = MAX_ROWS if args.get("limit") is None else _arg(args, "limit", int)
    if not 1 <= limit <= MAX_ROWS:
        raise RequestError(f"limit is not between 1 and {MAX_ROWS}")
    try:
        return {"rows": await companion.read_sms(ids, limit)}
    except Unanswered as e:
        raise RequestError(str(e), e.reason) from None


async def sms_media(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    part, offset = _whole(args, "part", MAX_ID), _whole(args, "offset", MAX_ID)
    try:
        data, size = await companion.read_part(part, offset)
    except Unanswered as e:
        raise RequestError(str(e), e.reason) from None
    return _piece(data, _whole(args, "offset", size), size)


async def sms_subscribe(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    if connection.watching:
        raise RequestError("this connection already subscribed to sms")
    connection.watching = True
    queue = companion.watch(name)
    stop = partial(companion.unwatch, name, queue)
    connection.spawn(connection.stream(name, queue, stop))
    return {}


async def sms_send(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    return await companion.send_sms(_named(args, "address"), _named(args, "text"))


async def call_subscribe(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    if connection.following:
        raise RequestError("this connection already subscribed to calls")
    connection.following = True
    queue = companion.follow(name)
    stop = partial(companion.unfollow, name, queue)
    connection.spawn(connection.stream(name, queue, stop))
    return {}


async def call_answer(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    return await companion.answer_call(name, _named(args, "call"))


async def call_end(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    return await companion.end_call(_named(args, "call"))


async def call_audio(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    if connection.lease is not None or len(connection.tasks) > 1:
        raise RequestError("call.audio needs a connection of its own")
    opened = companion.open_audio(name, _named(args, "call"))
    if not isinstance(opened, Talk):
        return opened
    connection.talk = opened
    return {"outcome": "executed"}


def _macro(connection: Connection, args: dict[str, Any]) -> Macro | None:
    who = connection.who()
    if not isinstance(who, access.Adapter) or not isinstance(who.screen, Grants):
        return None
    name = _arg(args, "grant", str)
    return Macro(name, who.screen.macros[name])


async def lease_open(connection: Connection, args: dict[str, Any]) -> Message:
    owner = connection.owner
    holder = connection.peer()
    if isinstance(holder, Cli):
        device = _device(connection, args)
        _typed(args, "script")
    else:
        holder = AdapterUser(connection.bound())
        for name in ("device", "script"):
            if args.get(name) is not None:
                raise RequestError(f"{name} is for the CLI only")
        device = owner.adapters[holder.adapter].device
    longest = owner.longest_leases(holder)[device]
    timeout = _seconds(args, "timeout", 1) or owner.lease_timeouts[device]
    if timeout > longest:
        raise RequestError(f"timeout is more than the device's {longest} s")
    wait = _seconds(args, "wait", 0)
    if connection.lease is not None and connection.lease.ended is None:
        raise RequestError("this connection already holds or awaits a lease")
    macro = _macro(connection, args)
    connection.lease = Lease(device, holder, timeout, macro)
    await owner.open_lease(connection.lease, wait)
    app = {} if macro is None else {"app": macro.grant.app}
    return {"timeout": connection.lease.timeout} | app


async def lease_close(connection: Connection, args: dict[str, Any]) -> Message:
    connection.owner.close_lease(connection.held())
    return {}


async def app_start(connection: Connection, args: dict[str, Any]) -> Message:
    owner = connection.owner
    if args.get("url") is None:
        package = _named(args, "package")
        device = connection.screen()
        return await connection.act(
            args, lambda call: owner.launch(device, package), front=False
        )
    url = _url(args)
    app = None if args.get("package") is None else _named(args, "package")
    device = connection.screen()
    return await connection.act(
        args, lambda call: owner.view(device, url, app), front=False
    )


async def screen_read(connection: Connection, args: dict[str, Any]) -> Message:
    within = args.get("within")
    scope = None if within is None else _selector(within, "within")
    every = _flag(args, "all")
    nodes, version = await connection.look(
        lambda call: phone.read(call, scope, every), front=False
    )
    return _screen(nodes) | {"version": version}


async def screen_wait(connection: Connection, args: dict[str, Any]) -> Message:
    until = _choice(args, "until", {until.value: until for until in Until})
    timeout = _whole(args, "timeout", connection.longest())
    if until is Until.IDLE:
        if args.get("selector") is not None:
            raise RequestError("a wait until idle takes no selector")
        rested, version = await connection.look(
            lambda call: phone.rest(call, timeout), front=False
        )
        return {"met": rested, "version": version}
    selector = _selector(args.get("selector"), "selector")
    waited, version = await connection.look(
        lambda call: phone.wait(call, selector, until, timeout), front=False
    )
    if waited.nodes is None:
        return {"met": waited.met, "version": version}
    return {
        "met": waited.met,
        "nodes": [_node(node) for node in waited.nodes],
        "version": version,
    }


async def screen_info(connection: Connection, args: dict[str, Any]) -> Message:
    window, version = await connection.look(phone.window, front=True)
    return asdict(window) | {"version": version}


async def screen_toast(connection: Connection, args: dict[str, Any]) -> Message:
    text, version = await connection.look(phone.last_toast, front=True)
    return {"text": text, "version": version}


async def screen_scroll(connection: Connection, args: dict[str, Any]) -> Message:
    container = _selector(args.get("container"), "container")
    target = _selector(args.get("target"), "target")
    axis = (
        Axis.VERTICAL
        if args.get("direction") is None
        else _choice(args, "direction", {axis.value: axis for axis in Axis})
    )
    return await connection.act(
        args,
        lambda call: phone.scroll(call, container, target, axis),
        front=True,
    )


async def input_tap(connection: Connection, args: dict[str, Any]) -> Message:
    by_selector = args.get("selector") is not None
    by_point = args.get("x") is not None or args.get("y") is not None
    if by_selector == by_point:
        raise RequestError("a tap takes either a selector or x and y")
    target = (
        _selector(args["selector"], "selector")
        if by_selector
        else _point(args, "a tap")
    )
    long = _flag(args, "long")
    return await connection.act(
        args, lambda call: phone.tap(call, target, long), front=False
    )


async def input_text(connection: Connection, args: dict[str, Any]) -> Message:
    selector = _selector(args.get("selector"), "selector")
    text = _arg(args, "text", str)
    return await connection.act(
        args, lambda call: phone.set_text(call, selector, text), front=False
    )


async def input_key(connection: Connection, args: dict[str, Any]) -> Message:
    key = _choice(args, "key", {key.name.lower(): key for key in Key})
    return await connection.act(
        args, lambda call: phone.press_key(call, key), front=key is not Key.HOME
    )


async def input_swipe(connection: Connection, args: dict[str, Any]) -> Message:
    by_selector = args.get("selector") is not None
    by_points = args.get("from") is not None or args.get("to") is not None
    if by_selector == by_points:
        raise RequestError(
            "a swipe takes either a selector and a direction or from and to"
        )
    if by_selector:
        selector = _selector(args["selector"], "selector")
        direction = _choice(args, "direction", {d.value: d for d in Direction})
        return await connection.act(
            args,
            lambda call: phone.swipe_across(call, selector, direction),
            front=True,
        )
    start = _point(args.get("from"), "from")
    end = _point(args.get("to"), "to")
    ms = _whole(args, "ms", MAX_SWIPE_MS)
    return await connection.act(
        args, lambda call: phone.swipe(call, start, end, ms), front=True
    )


def _device(connection: Connection, args: dict[str, Any]) -> str:
    if "device" not in args:
        try:
            args["device"] = only_device(connection.owner.devices)
        except ConfigError as e:
            raise RequestError(str(e)) from None
    device = _named(args, "device")
    if device not in connection.owner.devices:
        raise RequestError(f"device {device!r} is not declared")
    return device


async def device_observe(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    packages = args.get("packages", [])
    if not isinstance(packages, list) or not all(
        isinstance(package, str) and package for package in packages
    ):
        raise RequestError("packages is not a list of package names")
    return await connection.owner.observe(device, packages)


async def device_plan(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    return {"device": device} | await connection.owner.plan(device)


async def device_reconcile(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    run, findings = await connection.owner.reconcile_now(device)
    return {
        "device": device,
        "run": run,
        "findings": [asdict(finding) for finding in findings],
    }


async def device_shell(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    argv = args.get("argv")
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(arg, str) for arg in argv)
    ):
        raise RequestError("argv is not a list of strings")
    return await connection.owner.run_shell(device, argv, _typed(args, "stdin"))


async def audit_verify(connection: Connection, args: dict[str, Any]) -> Message:
    verdict = await asyncio.to_thread(connection.owner.audit.verify)
    return {"intact": isinstance(verdict, Intact)} | asdict(verdict)


async def audit_find(connection: Connection, args: dict[str, Any]) -> Message:
    value = _named(args, "value")
    hashed, lines = await asyncio.to_thread(connection.owner.audit.find, value)
    for line in lines:
        connection.send({"event": "record", "line": line})
        await connection.writer.drain()
    return {"hash": hashed, "found": len(lines)}


type Op = Callable[[Connection, dict[str, Any]], Awaitable[Message]]

OPS: dict[object, Op] = {
    "hello": hello,
    "device.wait_ready": wait_ready,
    "health.report": health_report,
    "notifications.subscribe": subscribe,
    "notifications.ack": ack,
    "notifications.reply": reply,
    "notifications.act": act,
    "notifications.media": media,
    "sms.read": sms_read,
    "sms.media": sms_media,
    "sms.subscribe": sms_subscribe,
    "sms.send": sms_send,
    "call.subscribe": call_subscribe,
    "call.answer": call_answer,
    "call.end": call_end,
    "call.audio": call_audio,
    "lease.open": lease_open,
    "lease.close": lease_close,
    "app.start": app_start,
    "screen.read": screen_read,
    "screen.wait": screen_wait,
    "screen.info": screen_info,
    "screen.toast": screen_toast,
    "screen.scroll": screen_scroll,
    "input.tap": input_tap,
    "input.text": input_text,
    "input.key": input_key,
    "input.swipe": input_swipe,
    "device.observe": device_observe,
    "device.plan": device_plan,
    "device.reconcile": device_reconcile,
    "device.shell": device_shell,
    "audit.verify": audit_verify,
    "audit.find": audit_find,
}


class Wire:
    def __init__(
        self, writer: asyncio.StreamWriter, allowed: Callable[[], bool] = lambda: True
    ):
        self.writer = writer
        self.allowed = allowed
        self.lost: str | None = None

    def send(self, frame: Frame) -> None:
        if not self.allowed():
            self.lost = NOT_ALLOWED
            self.writer.close()
        if self.writer.is_closing():
            return
        self.writer.write(frames.encode(frame))
        if self.writer.transport.get_write_buffer_size() > MAX_UNREAD:
            self.lost = f"it left more than {MAX_UNREAD} bytes of frames unread"
            self.writer.transport.abort()

    def close(self) -> None:
        self.writer.close()


async def carried(
    reader: asyncio.StreamReader, wire: Wire, told: Callable[[Frame], None]
) -> str | None:
    try:
        while (frame := await frames.read(reader)) is not None:
            if not wire.allowed():
                return NOT_ALLOWED
            told(frame)
    except (FrameError, Lost) as e:
        return wire.lost or str(e)
    except OSError:
        pass
    return wire.lost


async def _talk(
    connection: Connection, talk: Talk, reader: asyncio.StreamReader
) -> None:
    wire = Wire(connection.writer, partial(connection.may, "call.audio"))
    talk.begin(wire)
    lost = await carried(reader, wire, talk.told)
    if lost is not None:
        log(f"{connection.peer_name()} lost its audio connection: {lost}")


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
                connection.spawn(connection.refuse(None, "not a JSON object"))
                continue
            try:
                encode(request)
            except UnicodeEncodeError:
                id = request.get("id")
                refused = connection.refuse(
                    id if isinstance(id, int) else None,
                    "a string is not valid Unicode",
                )
                connection.spawn(refused)
                continue
            handling = connection.spawn(connection.handle(request))
            if request.get("op") == "call.audio":
                await asyncio.wait({handling})
                if connection.talk is not None:
                    await _talk(connection, connection.talk, reader)
                    return
    except (ValueError, OSError):
        pass
    finally:
        for task in connection.tasks:
            task.cancel()
        if connection.lease is not None:
            owner.end_lease(connection.lease, "the connection closed")
        if connection.talk is not None:
            connection.talk.close()
        writer.close()


async def listen(owner: "Owner", path: Path) -> asyncio.Server:
    path.unlink(missing_ok=True)
    return await asyncio.start_unix_server(
        lambda reader, writer: _serve(owner, reader, writer), path, limit=MAX_LINE
    )
