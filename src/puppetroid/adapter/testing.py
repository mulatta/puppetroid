import asyncio
import base64
import contextlib
import json
import tempfile
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field, replace
from pathlib import Path
from typing import Self

from ..contract import OWNER, RULES
from . import MAX_LINE
from .access import Grants, Macro, State, Unnamed, decide
from .access import Refused as Denied
from .nodes import (
    Bounds,
    Failed,
    Failure,
    Node,
    failed_json,
    find,
    forest,
    node_json,
    of_apps,
    pick,
    pick_enabled,
    readable,
    screen_json,
)
from .request import (
    CLOSED,
    IN_USE,
    LEASE_TIMEOUT,
    NO_LEASE,
    PIECE,
    PROTOCOL,
    QUIET_MS,
    SCREEN_IN_USE,
    SECOND_LEASE,
    TIMED_OUT,
    Message,
    RequestError,
    Until,
    arg,
    awaited,
    axis,
    direction,
    flag,
    hello_name,
    lease_times,
    named,
    not_free,
    piece,
    request_args,
    rest_time,
    selector,
)
from .rights import read_rights
from .screen import resource_id

DEVICE = "phone"
LAUNCHER = "com.android.launcher"
WIDTH, HEIGHT = 1080, 2400
POLL = 0.01
EXECUTED: Message = {"outcome": "executed"}
SILENT = None

type Act = tuple[str, ...]


@dataclass(frozen=True)
class View:
    res_id: str = ""
    text: str = ""
    _: KW_ONLY
    desc: str = ""
    class_name: str = "android.view.View"
    package: str | None = None
    bounds: Bounds = (0, 0, 0, 0)
    clickable: bool = False
    long_clickable: bool = False
    enabled: bool = True
    checkable: bool = False
    checked: bool = False
    selected: bool = False
    children: Sequence["View"] = ()


class Screen:
    def __init__(self, app: str, *views: View):
        self.app = app
        nodes: list[Node] = []
        self._add(nodes, views, None)
        self.nodes = tuple(nodes)

    def _add(
        self, nodes: list[Node], views: Sequence[View], parent: int | None
    ) -> None:
        for view in views:
            package = view.package or self.app
            short = view.res_id and ":" not in view.res_id
            place = len(nodes)
            nodes.append(
                Node(
                    text=view.text,
                    desc=view.desc,
                    res_id=resource_id(package, view.res_id) if short else view.res_id,
                    class_name=view.class_name,
                    package=package,
                    bounds=view.bounds,
                    clickable=view.clickable,
                    long_clickable=view.long_clickable,
                    enabled=view.enabled,
                    checkable=view.checkable,
                    checked=view.checked,
                    selected=view.selected,
                    parent=parent,
                )
            )
            self._add(nodes, view.children, place)


@dataclass(eq=False)
class _Lease:
    macro: Macro
    timeout: int
    ended: str | None = None
    timer: asyncio.TimerHandle | None = None


@dataclass
class _File:
    data: bytes = b""
    whole: bool = False
    shared: asyncio.Event = field(default_factory=asyncio.Event)


class _Peer:
    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.greeted = False
        self.lease: _Lease | None = None
        self.files: dict[str, _File] = {}
        self.tasks: set[asyncio.Task[None]] = set()

    def send(self, message: Message) -> None:
        if self.writer.is_closing():
            return
        self.writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")

    def held(self) -> _Lease:
        if self.lease is None:
            raise RequestError(NO_LEASE)
        if self.lease.ended is not None:
            raise RequestError(self.lease.ended)
        return self.lease


class FakeOwner:
    def __init__(
        self,
        adapter: str,
        rights: str | Path,
        path: Path | None = None,
        *,
        shown: Screen | None = None,
        after: Mapping[Act, Screen] | None = None,
        delay: float = 0,
    ) -> None:
        self.adapter = adapter
        self.rights = read_rights(adapter, Path(rights))
        self._directory = None
        if path is None:
            self._directory = tempfile.TemporaryDirectory()
            path = Path(self._directory.name, "owner.sock")
        self.path = path
        self.shown = shown or Screen(LAUNCHER)
        self.after = dict(after or {})
        self.delay = delay
        self.done: list[Act] = []
        self.toast: str | None = None
        self.version = 0
        self.ready = asyncio.Event()
        self.ready.set()
        self.unacknowledged: list[Message] = []
        self.acks: list[tuple[str, int]] = []
        self.replies: list[Message] = []
        self.refs: list[str | None] = []
        self.acts: list[Message] = []
        self.answers: list[Message | asyncio.Event | None] = []
        self.health: list[Message] | None = None
        self.reports = 0
        self.ops: list[str] = []
        self.subscriptions = 0
        self.refuse: dict[str, str] = {}
        self.on_ack: Callable[[str, int], None] = lambda session, seq: None
        self.held: dict[tuple[str, int, str], bytes] = {}
        self.reads: list[tuple[str, int]] = []
        self.on_read: Callable[[str, int], None] = lambda media, offset: None
        self.answers_reads = True
        self.rows: list[Message] = []
        self.sms_reads: list[Message] = []
        self.parts: dict[int, bytes | str] = {}
        self.part_reads: list[tuple[int, int]] = []
        self.on_part: Callable[[int, int], None] = lambda part, offset: None
        self.unlinked = False
        self.sends: list[Message] = []
        self.send_answers: list[Message | None] = []
        self.on_put: Callable[[bytes, bool], None] = lambda data, last: None
        self.shares: list[Message] = []
        self.share_answers: list[Message | None] = []
        self.app_fetches = asyncio.Event()
        self.app_fetches.set()
        self._server: asyncio.Server | None = None
        self._turn = asyncio.Lock()
        self._in_use = False
        self._packages: dict[str, dict[str, str]] = {}
        self._peers: set[_Peer] = set()
        self._subscribers: set[_Peer] = set()
        self._texters: set[_Peer] = set()

    @property
    def connections(self) -> int:
        return len(self._peers)

    @property
    def files(self) -> dict[str, bytes]:
        return {
            id: file.data for peer in self._peers for id, file in peer.files.items()
        }

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(self, *raised: object) -> None:
        await self.stop()
        if self._directory is not None:
            self._directory.cleanup()

    async def start(self) -> None:
        self._server = await asyncio.start_unix_server(
            self._serve, self.path, limit=MAX_LINE
        )

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()
        self.hang_up()
        await self._server.wait_closed()
        self.path.unlink(missing_ok=True)
        self._server = None

    def hang_up(self) -> None:
        for peer in self._peers:
            for task in peer.tasks:
                task.cancel()
            peer.writer.close()

    def show(self, screen: Screen) -> None:
        self.shown = screen

    @contextlib.asynccontextmanager
    async def using(self) -> AsyncGenerator[None]:
        async with self._turn:
            self._in_use = True
            try:
                yield
            finally:
                self._in_use = False

    def post(self, event: Message) -> None:
        self.unacknowledged.append(event)
        self.tell(event)

    def hold(self, event: Message, files: dict[str, bytes]) -> None:
        for media, data in files.items():
            self.held[event["session"], event["seq"], media] = data

    def add_row(self, row: Message) -> None:
        self.rows.append(row)
        for peer in self._texters:
            peer.send({"event": "row", "table": row["table"], "id": row["id"]})

    def link(self) -> None:
        self.unlinked = False
        for table in {row["table"] for row in self.rows}:
            newest = max(row["id"] for row in self.rows if row["table"] == table)
            for peer in self._texters:
                peer.send({"event": "row", "table": table, "id": newest})

    def tell(self, event: Message) -> None:
        for peer in self._subscribers:
            self._tell(peer, event)

    def _tell(self, peer: _Peer, event: Message) -> None:
        if event.get("event") == "posted":
            packages = self._packages.setdefault(event["session"], {})
            packages[event["key"]] = event["package"]
        peer.send(event)

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = _Peer(writer)
        self._peers.add(peer)
        try:
            while line := await reader.readline():
                request = json.loads(line)
                self.ops.append(request["op"])
                task = asyncio.create_task(self._answer(peer, request))
                peer.tasks.add(task)
                task.add_done_callback(peer.tasks.discard)
        except OSError:
            pass
        finally:
            for task in peer.tasks:
                task.cancel()
            for peers in (self._peers, self._subscribers, self._texters):
                peers.discard(peer)
            if peer.lease is not None:
                self._end(peer.lease, "the connection closed")
            writer.close()

    async def _answer(self, peer: _Peer, request: Message) -> None:
        id = request.get("id")
        try:
            result = await self._run(peer, request)
        except RequestError as e:
            why = {} if e.reason is None else {"reason": e.reason}
            peer.send({"id": id, "ok": False, "error": str(e)} | why)
        except Exception as e:
            error = f"the fake owner broke: {type(e).__name__}: {e}"
            peer.send({"id": id, "ok": False, "error": error})
            raise
        else:
            if result is not SILENT:
                peer.send({"id": id, "ok": True, "result": result})
            if request["op"] == "notifications.subscribe":
                self._subscribe(peer)

    async def _run(self, peer: _Peer, request: Message) -> Message | None:
        args = request_args(request, OWNER["ops"], PROTOCOL, PROTOCOL)
        op = request["op"]
        who = self.rights if peer.greeted else Unnamed()
        state = State(
            self._packages.get, None if peer.lease is None else peer.lease.macro
        )
        decision = decide(RULES, who, op, args, state)
        if isinstance(decision, Denied):
            raise RequestError(decision.error)
        if op in self.refuse:
            raise RequestError(self.refuse[op])
        if op == "hello":
            hello_name(args, {self.adapter}, PROTOCOL)
            peer.greeted = True
            return {"device": DEVICE, "protocol": PROTOCOL}
        if op == "lease.open":
            return await self._open(peer, args)
        if op == "lease.close":
            self._end(peer.held(), CLOSED)
            return {}
        if op == "screen.done":
            return {}
        if op.startswith(("app.", "screen.", "input.")):
            return await self._on_screen(peer.held(), op, args)
        if op == "files.put":
            return self._put(peer, args)
        if op == "files.fetched":
            return await self._fetched(args)
        if op == "share.send":
            return self._share(peer.held(), args, request.get("ref"))
        return await self._on_channel(peer, op, args, request.get("ref"))

    def _put(self, peer: _Peer, args: Message) -> Message:
        id, last = named(args, "file"), flag(args, "last")
        data = base64.b64decode(arg(args, "data", str))
        file = peer.files.setdefault(id, _File())
        if file.whole:
            raise RequestError("the file ended with its last piece", "ended")
        self.on_put(data, last)
        file.data += data
        file.whole = last
        return {}

    def _held(self, id: str) -> _File:
        held = {id: file for peer in self._peers for id, file in peer.files.items()}
        file = held.get(id)
        if file is None:
            raise RequestError("the adapter put no file of this ID", "unknown_file")
        if not file.whole:
            raise RequestError("the file has no last piece yet", "incomplete")
        return file

    async def _fetched(self, args: Message) -> Message:
        file, timeout = self._held(named(args, "file")), arg(args, "timeout", int)
        try:
            async with asyncio.timeout(timeout or POLL):
                await file.shared.wait()
                await self.app_fetches.wait()
        except TimeoutError:
            return {"fetched": False}
        return {"fetched": True}

    def _share(self, lease: _Lease, args: Message, ref: str | None) -> Message | None:
        held, files = [], []
        for given in arg(args, "files", list):
            file = self._held(named(given, "file"))
            held.append(file)
            files.append(
                {
                    "name": named(given, "name"),
                    "mime": named(given, "mime"),
                    "data": file.data,
                }
            )
        app = lease.macro.grant.app
        self.shares.append(
            {
                "package": app,
                "shortcut": named(args, "shortcut"),
                "ref": ref,
                "files": files,
            }
        )
        answer = self.share_answers.pop(0) if self.share_answers else EXECUTED
        if answer is None or answer["outcome"] != "failed":
            for file in held:
                file.shared.set()
            self._did("share.send", app)
        return answer

    async def _open(self, peer: _Peer, args: Message) -> Message:
        timeout, wait = lease_times(args, LEASE_TIMEOUT, LEASE_TIMEOUT)
        if peer.lease is not None and peer.lease.ended is None:
            raise RequestError(SECOND_LEASE)
        assert isinstance(self.rights.screen, Grants)
        name = args["grant"]
        macro = Macro(name, self.rights.screen.macros[name])
        unless_in_use = flag(args, "unless_in_use")
        lease = peer.lease = _Lease(macro, timeout)
        try:
            async with asyncio.timeout(wait):
                await self._take(unless_in_use)
        except TimeoutError:
            lease.ended = not_free(wait)
            raise RequestError(lease.ended) from None
        except RequestError as e:
            lease.ended = str(e)
            raise
        lease.timer = asyncio.get_running_loop().call_later(
            timeout, self._end, lease, TIMED_OUT
        )
        return {"timeout": timeout, "app": macro.grant.app}

    async def _take(self, unless_in_use: bool) -> None:
        while unless_in_use:
            if self._in_use:
                raise RequestError(IN_USE, SCREEN_IN_USE)
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(POLL):
                    await self._turn.acquire()
                    return
        await self._turn.acquire()

    def _end(self, lease: _Lease, why: str) -> None:
        if lease.ended is not None:
            return
        lease.ended = why
        if lease.timer is not None:
            lease.timer.cancel()
            self._turn.release()

    async def _on_screen(self, lease: _Lease, op: str, args: Message) -> Message:
        app = lease.macro.grant.app
        version = {"version": self.version}
        match op:
            case "screen.read":
                given = args.get("within")
                within = None if given is None else selector(given, "within")
                nodes = readable(self._nodes(app), within, flag(args, "all"))
                return screen_json(nodes) | version
            case "screen.wait":
                return await self._wait(lease, args) | {"version": self.version}
            case "screen.info" | "screen.toast" if self.shown.app != app:
                return self._outside()
            case "screen.info":
                size = {"width": WIDTH, "height": HEIGHT, "rotation": 0}
                return size | {"package": app} | version
            case "screen.toast":
                return {"text": self.toast} | version
        rest = rest_time(args, lambda: lease.timeout)
        outcome = self._act(app, op, args)
        if rest is None:
            return outcome
        seen = screen_json(readable(self._nodes(app), None, True))
        return outcome | {
            "screen": seen | {"rested": _rests(rest), "version": self.version}
        }

    def _outside(self) -> Message:
        return failed_json(Failed(Failure.OUTSIDE_GRANT)) | {"version": self.version}

    def _nodes(self, app: str) -> list[Node]:
        return of_apps(self.shown.nodes, {app})

    async def _wait(self, lease: _Lease, args: Message) -> Message:
        until, wanted, timeout = awaited(args, lambda: lease.timeout)
        if wanted is None:
            return {"met": _rests(timeout)}
        app = lease.macro.grant.app
        ends = asyncio.get_running_loop().time() + timeout
        while True:
            nodes = self._nodes(app)
            found = forest(nodes, find(nodes, wanted))
            met = bool(found) is (until is Until.PRESENT)
            if met or asyncio.get_running_loop().time() >= ends:
                break
            await asyncio.sleep(POLL)
            if lease.ended is not None:
                raise RequestError(lease.ended)
        if until is Until.ABSENT:
            return {"met": met}
        return {"met": met, "nodes": [node_json(node) for node in found]}

    def _act(self, app: str, op: str, args: Message) -> Message:
        nodes = self._nodes(app)
        behind = self.shown.app != app
        match op:
            case "app.start":
                self._did(op, app)
                return {"outcome": "done"}
            case "input.key":
                if behind and args["key"] != "home":
                    return self._outside()
                self._did(op, args["key"])
                return {"outcome": "done"}
            case "screen.scroll":
                container = selector(args.get("container"), "container")
                target = selector(args.get("target"), "target")
                along = axis(args)
                if behind:
                    return self._outside()
                node = pick(nodes, container)
                if isinstance(node, Failed):
                    return failed_json(node)
                self._did(op, _name(node), along)
                return {
                    "outcome": "done",
                    "found": bool(find(self._nodes(app), target)),
                }
        wanted = selector(args.get("selector"), "selector")
        match op:
            case "input.text":
                more = (arg(args, "text", str),)
            case "input.swipe":
                more = (direction(args).value,)
                if behind:
                    return self._outside()
            case _:
                more = ()
        node = pick_enabled(nodes, wanted)
        if isinstance(node, Failed):
            return failed_json(node)
        if op == "input.text":
            [typed] = find(nodes, wanted)
            place = next(i for i, node in enumerate(nodes) if node is typed)
            self._type(app, place, args["text"])
        self._did(op, _name(node), *more)
        return {"outcome": "done"}

    def _type(self, app: str, place: int, text: str) -> None:
        nodes = list(self.shown.nodes)
        at = [i for i, node in enumerate(nodes) if node.package == app][place]
        nodes[at] = replace(nodes[at], text=text)
        typed = Screen(self.shown.app)
        typed.nodes = tuple(nodes)
        self.shown = typed

    def _did(self, *act: str) -> None:
        self.done.append(act)
        self.version += 1
        match self.after.get(act), act:
            case Screen() as screen, _ if self.delay:
                asyncio.get_running_loop().call_later(self.delay, self.show, screen)
            case Screen() as screen, _:
                self.show(screen)
            case None, ("app.start", app) if app != self.shown.app:
                self.shown = Screen(app)
            case None, ("input.key", "home"):
                self.shown = Screen(LAUNCHER)

    async def _on_channel(
        self, peer: _Peer, op: str, args: Message, ref: str | None
    ) -> Message | None:
        match op:
            case "device.wait_ready":
                await self.ready.wait()
                return {}
            case "health.report":
                self.health = arg(args, "findings", list)
                self.reports += 1
                return {}
            case "notifications.subscribe":
                return {}
            case "notifications.ack":
                self._ack(arg(args, "session", str), arg(args, "seq", int))
                return {}
            case "notifications.media":
                offset = args["offset"]
                self.on_read(args["media"], offset)
                self.reads.append((args["media"], offset))
                data = self.held.get((args["session"], args["seq"], args["media"]))
                if data is None:
                    raise RequestError(f"no file {args['media']!r}")
                return _piece(data, offset) if self.answers_reads else SILENT
            case "notifications.reply":
                arg(args, "action", int)
                arg(args, "text", str)
                self.replies.append(args)
                self.refs.append(ref)
                answer = self.answers.pop(0) if self.answers else EXECUTED
                if isinstance(answer, asyncio.Event):
                    await answer.wait()
                    return EXECUTED
                return answer
            case "notifications.act":
                arg(args, "action", int)
                self.acts.append(args)
                return EXECUTED
            case "sms.subscribe":
                self._texters.add(peer)
                return {}
            case "sms.read":
                after = arg(args, "after", dict)
                self.sms_reads.append(after)
                if self.unlinked:
                    raise RequestError("no link", "not_connected")
                rows = [row for row in self.rows if row["id"] > after[row["table"]]]
                return {"rows": rows[: args["limit"]]}
            case "sms.media":
                part, offset = args["part"], args["offset"]
                self.on_part(part, offset)
                self.part_reads.append((part, offset))
                if self.unlinked:
                    raise RequestError("no link", "not_connected")
                held = self.parts.get(part, "gone")
                if isinstance(held, str):
                    raise RequestError(f"no part {part}", held)
                return _piece(held, offset)
            case "sms.send":
                named(args, "address")
                named(args, "text")
                self.sends.append(args | {"ref": ref})
                return self.send_answers.pop(0) if self.send_answers else EXECUTED
        raise RequestError(f"the fake owner does not serve {op}")

    def _subscribe(self, peer: _Peer) -> None:
        for event in self.unacknowledged:
            self._tell(peer, event)
        self._subscribers.add(peer)
        self.subscriptions += 1

    def _ack(self, session: str, seq: int) -> None:
        self.on_ack(session, seq)
        self.acks.append((session, seq))
        self.unacknowledged = [
            event
            for event in self.unacknowledged
            if event["session"] != session or event["seq"] > seq
        ]
        self.held = {
            (of, number, media): data
            for (of, number, media), data in self.held.items()
            if of != session or number > seq
        }


def _name(node: Node) -> str:
    short = node.res_id.removeprefix(resource_id(node.package, ""))
    return short or node.text or node.desc or node.class_name


def _rests(timeout: int) -> bool:
    return timeout * 1000 >= QUIET_MS


def _piece(data: bytes, offset: int) -> Message:
    return piece(data[offset : offset + PIECE], offset, len(data))
