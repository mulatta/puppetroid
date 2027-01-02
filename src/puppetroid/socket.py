import asyncio
import base64
import contextlib
import json
import re
import secrets
import socket
import struct
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from enum import Enum, auto
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import phone, picture
from .adapter import access, frames
from .adapter.access import Apps, Channel, Client, Grants, Macro, Whole
from .adapter.clients import token_client
from .adapter.frames import Frame, FrameError
from .adapter.nodes import (
    Failed,
    Failure,
    failed_json,
    kept_json,
    node_json,
    screen_json,
)
from .adapter.request import (
    NO_LEASE,
    PIECE,
    SECOND_LEASE,
    RequestError,
    awaited,
    axis,
    direction,
    hello_name,
    lease_times,
    piece,
    ref,
    request_args,
    require_protocol,
    rest_time,
)
from .adapter.request import arg as _arg
from .adapter.request import choice as _choice
from .adapter.request import flag as _flag
from .adapter.request import named as _named
from .adapter.request import selector as _selector
from .adapter.request import whole as _whole
from .adapter.stderr import log
from .audio import Lost, Talk
from .audit import (
    CODED,
    DIAL,
    SCOPE,
    SHA256,
    Evidence,
    Held,
    Intact,
    MaintenanceRecord,
    OpRecord,
    Output,
    Picture,
    Scope,
    Witness,
    private,
    summary,
    witnessed,
)
from .companion import (
    MAX_LINE,
    Companion,
    Message,
    Unanswered,
    encode,
)
from .config import Adapter, ConfigError, access_json, only_device
from .contract import OWNER, RULES
from .files import Files, decoded
from .model import Finding, Reason
from .peer import AdapterUser, Cli, ClientToken, Holder, Peer, label
from .phone import (
    Call,
    Confined,
    Done,
    Key,
    Outcome,
    OutsideGrant,
    Point,
    Scrolled,
    Unknown,
)
from .reconcile import CommandFailed
from .screens import Naming
from .turn import Lease, LeaseError, Stale
from .uiautomator import Uiautomator

if TYPE_CHECKING:
    from .owner import Owner


PROTOCOL: int = OWNER["version"]
FIRST = 1
MAX_RESPONSE = 2 * MAX_LINE
RECORD_ROOM = 32
GIVEN = 1000
MAX_SWIPE_MS = 10000
MAX_ROWS = 1000
MAX_ID = (1 << 63) - 1
TABLES = ("sms", "mms")
MAINTENANCE = frozenset({"device.shell", "service.run"})
SCRIPTED = frozenset({"lease.open", "script.open"})
RECEIPTS = frozenset({"call.recording"})
MIME = re.compile(r"[a-z0-9.+-]+/[a-z0-9.+-]+")
NUMBER = re.compile(r"\+?[0-9]{1,32}")
MAX_STDIN = 16384
MAX_UNREAD = 160000
SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")
LOCAL_SCHEMES = frozenset(
    {"file", "content", "intent", "android-app", "javascript", "data"}
)


LEASED = frozenset(
    op
    for op, entry in OWNER["ops"].items()
    if entry["turn"] in ("lease", "lease or alone", "lease or seen")
)
SCREENED = frozenset(
    op
    for op, entry in OWNER["ops"].items()
    if entry["turn"] in ("lease or alone", "lease or seen")
)
WRITES = frozenset(
    op
    for op, entry in OWNER["ops"].items()
    if entry["turn"] in ("takes", "cuts", "lease or seen")
    or "claim" in entry
    or op in MAINTENANCE
)


STALE = Failed(Failure.STALE)


class Untrusted(Exception):
    def __init__(self, outcome: Outcome | Scrolled):
        self.outcome = outcome


class Behind(Exception):
    def __init__(self, version: int):
        self.version = version


def changed(client: str) -> RequestError:
    return RequestError(
        f"the rights of client {client!r} changed while the op waited, so ask again"
    )


def peer_uid(sock: socket.socket) -> int:
    if sys.platform == "linux":
        credentials = sock.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        return struct.unpack("3i", credentials)[1]
    credentials = sock.getsockopt(0, socket.LOCAL_PEERCRED, struct.calcsize("IIh16I"))
    return struct.unpack_from("II", credentials)[1]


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


def _words(args: dict[str, Any], least: int = 0) -> list[str]:
    argv = args.get("argv")
    if (
        not isinstance(argv, list)
        or len(argv) < least
        or not all(isinstance(arg, str) for arg in argv)
    ):
        raise RequestError("argv is not a list of strings")
    return argv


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
        request.get("op") in SCRIPTED
        and isinstance(args, dict)
        and args.get("script") is not None
    )


def _point(value: object, name: str) -> Point:
    if not isinstance(value, dict):
        raise RequestError(f"{name} is not a point")
    return Point(_arg(value, "x", int), _arg(value, "y", int))


class Needs(Enum):
    NOTHING = auto()
    ITS_NODES = auto()
    ITS_FRONT = auto()


@dataclass(frozen=True)
class Reach:
    apps: Callable[[], frozenset[str]]
    fronted: frozenset[Needs]


def _reached(server: Uiautomator, reach: Reach | None, needs: Needs) -> Call:
    if reach is None:
        return server.call
    return Confined(server.call, reach.apps, needs in reach.fronted)


def _look(
    rest: int, reach: Reach | None, witness: Witness | None, server: Uiautomator
) -> Message:
    rested = phone.rest(_reached(server, reach, Needs.NOTHING), rest)
    try:
        nodes = phone.read(_reached(server, reach, Needs.ITS_NODES), None, True)
    except OutsideGrant:
        return {"unread": Failure.OUTSIDE_GRANT}
    if witness is not None:
        witness.shown["read"] = kept_json(nodes)
    return screen_json(nodes) | {"rested": rested}


def _shown(screen: Message, version: int) -> Message:
    counted = screen | {"version": version}
    return counted if "unread" in screen else {"screen": counted}


def _outcome(outcome: Outcome | Scrolled) -> Message:
    match outcome:
        case Done():
            return {"outcome": "done"}
        case Scrolled(found):
            return {"outcome": "done", "found": found}
        case Unknown():
            return {"outcome": "unknown"}
        case Failed():
            return failed_json(outcome)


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
        self.files: Files | None = None
        self.talk: Talk | None = None
        self.tasks: set[asyncio.Task[None]] = set()
        self.shown: dict[str | None, dict[int, None]] = {}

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
        try:
            await self._handle(request, started, ran)
        except Exception as e:  # noqa: BLE001
            bare = {name: request.get(name) for name in ("op", "ref")}
            error = _broken(e)
            written = self.record(bare, f"error: {error}", None, started, ran)
            await asyncio.wrap_future(self.owner.audit.settled(written))
            self.send({"id": request.get("id"), "ok": False, "error": error})

    async def _handle(self, request: Message, started: float, ran: list[int]) -> None:
        needed: list[str] = []
        name = request.get("op")
        screened = isinstance(name, str) and name in SCREENED
        device = self.device(name, request.get("args")) if screened else None
        witness = self.new_witness() if screened else None
        evidence = witness or (Evidence() if name in CODED else None)
        if witness is not None:
            witness.saw = self.saw(device, request.get("args"))
        op = name if isinstance(name, str) else None
        SCOPE.set(Scope(self.owner.audit, None, ran, evidence, op))
        try:
            response, kept = await self.answer(request, needed)
            line = encode(response)
        except BaseException as e:
            if not isinstance(e, Exception):
                gone = isinstance(e, asyncio.CancelledError)
                ended = "cancelled" if gone else f"error: {type(e).__name__}"
                if evidence is not None:
                    evidence.forget()
                self.record(
                    request, ended, None, started, ran, needed=needed, evidence=evidence
                )
                raise
            response = {"id": request.get("id"), "ok": False, "error": _broken(e)}
            kept = None
            line = encode(response)
        result = response.get("result")
        room = MAX_RESPONSE - (0 if witness is None else RECORD_ROOM)
        after = result.get("screen") if isinstance(result, dict) else None
        if len(line) > room and after and after.pop("before", None):
            line = encode(response)
        if len(line) > room and isinstance(result, dict) and "screen" in result:
            del result["screen"]
            result["unread"] = "too_large"
            if witness is not None:
                witness.shown.pop("read", None)
            line = encode(response)
        if len(line) > room:
            error = f"the result is over the {MAX_RESPONSE} bytes of a line"
            response = {"id": response["id"], "ok": False, "error": error}
            line = encode(response)
        result = response.get("result")
        run = result.get("run") if isinstance(result, dict) else None
        told, count = summary(response)
        if evidence is not None and not response["ok"]:
            evidence.forget()
        if kept is not None:
            told = f"error: {kept}"
        written = self.record(request, told, count, started, ran, run, needed, evidence)
        scripted = isinstance(result, dict) and _scripted(request)
        if scripted:
            result["record"] = written
            line = encode(response)
        lost = await asyncio.wrap_future(self.owner.audit.settled(written))
        record = written if lost is None else None
        if witness is not None and self.settled(device, witness, result, record):
            line = encode(response)
        if lost is not None and response["ok"]:
            if isinstance(result, dict) and "outcome" in result:
                if witness is not None and witness.shown:
                    for shown in ("screen", "nodes"):
                        result.pop(shown, None)
                    result["unread"] = "not_recorded"
                    line = encode(response)
            elif isinstance(result, dict) and request.get("op") in MAINTENANCE:
                given = {"status": result["status"], "unread": "not_recorded"}
                line = encode({"id": response["id"], "ok": True, "result": given})
            elif witness or scripted or request.get("op") in RECEIPTS:
                if scripted and self.lease is not None:
                    self.owner.end_lease(self.lease, "its script was not kept")
                error = f"audit unavailable: {lost}"
                line = encode({"id": response["id"], "ok": False, "error": error})
        self.writer.write(line)

    def new_witness(self) -> Witness:
        return Witness()

    def saw(self, device: str | None, args: object) -> int | None:
        given = self.given(device)
        last = next(reversed(given), None)
        named = args.get("saw", last) if isinstance(args, dict) else last
        return named if type(named) is int and named in given else None

    def adapted(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return args

    def settled(
        self, device: str | None, witness: Witness, result: object, record: int | None
    ) -> bool:
        if record is None or not witness.showed_screen():
            return False
        self.give(device, record)
        self.pictured(device, witness, record)
        if not isinstance(result, dict) or not self.leaseless():
            return False
        result["record"] = record
        return True

    def keep(self, place: tuple[Holder, str], kept: picture.Kept) -> None:
        self.owner.captures[place] = kept

    def picture(self, id: str) -> picture.Kept | None:
        return self.owner.captures.get((self.holder(), self.screen()))

    def given(self, device: str | None) -> dict[int, None]:
        return self.shown.setdefault(device, {})

    def give(self, device: str | None, record: int) -> None:
        given = self.given(device)
        given[record] = None
        while len(given) > GIVEN:
            del given[next(iter(given))]

    def pictured(self, device: str | None, witness: Witness, record: int) -> None:
        if witness.captured is None or device is None:
            return
        place = self.holder(), device
        kept = self.owner.captures.get(place)
        if kept is not None and kept.id == witness.captured["id"]:
            self.owner.captures[place] = replace(kept, record=record)

    async def answer(
        self, request: Message, needed: list[str]
    ) -> tuple[Message, str | None]:
        id = request.get("id")
        try:
            greeted = self.adapter is not None or not isinstance(self.peer(), Cli)
            first = PROTOCOL if greeted else FIRST
            args = request_args(request, OPS, first, PROTOCOL)
            args = self.adapted(request["op"], args)
            macro = None if self.lease is None else self.lease.macro
            state = access.State(self.posted, macro)
            decision = access.decide(RULES, self.who(), request["op"], args, state)
            if decision.claim is not None:
                needed.append(decision.claim)
            if isinstance(decision, access.Refused):
                raise RequestError(decision.error, kept=decision.kept)
            unavailable = self.owner.audit.unavailable()
            if unavailable is not None and request["op"] in WRITES:
                raise RequestError(f"audit unavailable: {unavailable}")
            result = await OPS[request["op"]](self, args)
        except Behind as e:
            outside = _outcome(Failed(Failure.OUTSIDE_GRANT))
            result = outside | {"version": e.version}
        except RequestError as e:
            named = {} if e.reason is None else {"reason": e.reason}
            return {"id": id, "ok": False, "error": str(e)} | named, e.kept
        except CommandFailed as e:
            kept = "the command failed" if private(request["op"], args) else None
            return {"id": id, "ok": False, "error": str(e)}, kept
        except LeaseError as e:
            named = {} if e.reason is None else {"reason": e.reason}
            return {"id": id, "ok": False, "error": str(e)} | named, None
        except OSError as e:
            return {"id": id, "ok": False, "error": str(e)}, None
        return {"id": id, "ok": True, "result": result}, None

    def record(
        self,
        request: Message,
        result: str,
        count: int | None,
        started: float,
        ran: list[int] | None = None,
        run: int | None = None,
        needed: Sequence[str] = (),
        evidence: Evidence | None = None,
    ) -> int:
        name = request.get("op")
        known = isinstance(name, str) and name in OPS
        args = request.get("args")
        typed = name in MAINTENANCE or _scripted(request)
        kind = MaintenanceRecord if typed else OpRecord
        given = args if known and isinstance(args, dict) else {}
        witness = evidence if isinstance(evidence, Witness) else None
        content = None if evidence is None else evidence.told(str(name), given)
        if witness is not None and not witness.typed_openly:
            given = {key: value for key, value in given.items() if key != "text"}
        return self.owner.audit.record(
            kind(
                peer=self.peer_name(),
                device=self.device(name, args),
                op=name if known else None,
                args=self.owner.audit.args(str(name), given),
                ref=ref(request),
                result=result if known or name is None else "error: unknown op",
                ms=round((time.monotonic() - started) * 1000),
                count=count,
                adb=tuple(ran) if ran else None,
                run=run,
                claim=needed[0] if needed else None,
                app=None if witness is None else witness.front(),
                capture=None if witness is None else witness.captured,
                saw=None if witness is None or name not in WRITES else witness.saw,
            ),
            content,
            None if evidence is None else evidence.attached,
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
            if not isinstance(device, str):
                return None
            known = device in self.owner.devices
            return device if known else self.owner.audit.hash(device)
        return None

    def peer(self) -> Peer | None:
        return self.owner.peers.identify(self.uid)

    def welcome(self) -> bool:
        return self.peer() is not None

    def greet(self, args: dict[str, Any]) -> str:
        adapters = self.owner.adapters
        name = hello_name(args, adapters, PROTOCOL)
        if self.peer() != AdapterUser(name):
            raise RequestError(f"adapter {name!r} is registered to another user")
        self.adapter = name
        self.owner.greeted[name] += 1
        return adapters[name].device

    def left(self) -> None:
        if self.adapter is not None:
            self.owner.adapter_left(self.adapter)

    def party(self) -> Adapter | Client | None:
        return None if self.adapter is None else self.owner.adapters.get(self.adapter)

    def still(self) -> Callable[[], None]:
        return lambda: None

    def its_phone(self) -> str | None:
        return None

    def only_device(self) -> str:
        try:
            return only_device(self.owner.devices)
        except ConfigError as e:
            raise RequestError(str(e)) from None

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

    def may(self, op: str, companion: Companion) -> bool:
        state = access.State(self.posted)
        decision = access.decide(RULES, self.who(), op, {}, state)
        return isinstance(decision, access.Allowed) and self.companion()[1] is companion

    def bound(self) -> str:
        if self.adapter is None:
            raise RequestError("this op needs hello first")
        return self.adapter

    def holder(self) -> Holder:
        return AdapterUser(self.bound())

    def shelved(self) -> Files:
        adapter, device = self.bound(), self.owner.adapters[self.bound()].device
        if self.files is None:
            self.files = Files(adapter, device)
        self.files.device = device
        return self.files

    def held(self) -> Lease:
        if self.lease is None:
            raise LeaseError(NO_LEASE)
        return self.lease

    def alone(self) -> bool:
        live = self.lease is not None and self.lease.ended is None
        return not live and self.leaseless()

    def leaseless(self) -> bool:
        who = self.who()
        return isinstance(who, access.Adapter | Client) and isinstance(
            who.screen, Whole | Apps
        )

    def screen(self) -> str:
        party = self.party()
        if party is not None and self.alone():
            return party.device
        return self.held().device

    def longest(self) -> int:
        if self.alone():
            return self.owner.lease_timeouts[self.screen()]
        return self.held().timeout

    def listed(self) -> frozenset[str]:
        party = self.party()
        screen = None if party is None else party.screen
        return screen.packages if isinstance(screen, Apps) else frozenset()

    def may_capture(self, package: str) -> bool:
        party = self.party()
        match None if party is None else party.screen:
            case Whole("all"):
                return True
            case Whole(capture) | Apps(capture=capture):
                return package in capture
        return False

    def reach(self) -> Reach | None:
        who = self.who()
        if isinstance(who, access.Adapter | Client) and isinstance(who.screen, Apps):
            return Reach(self.listed, frozenset({Needs.ITS_NODES, Needs.ITS_FRONT}))
        if self.lease is None or self.lease.macro is None or self.alone():
            return None
        apps = frozenset({self.lease.macro.grant.app})
        return Reach(lambda: apps, frozenset({Needs.ITS_FRONT}))

    def evidence(self) -> Evidence | None:
        scope = SCOPE.get()
        return None if scope is None else scope.evidence

    def witness(self) -> Witness | None:
        evidence = self.evidence()
        return evidence if isinstance(evidence, Witness) else None

    def show(self, **shown: Any) -> None:
        witness = self.witness()
        if witness is not None:
            witness.shown |= shown

    async def look[T](self, work: Callable[[Call], T], needs: Needs) -> tuple[T, int]:
        reach, witness = self.reach(), self.witness()

        def looked(server: Uiautomator) -> T | OutsideGrant:
            with witnessed(witness):
                try:
                    found = work(_reached(server, reach, needs))
                except OutsideGrant as e:
                    return e
                if witness is not None and witness.app is None:
                    phone.ask_front(server.call)
                return found

        if self.alone():
            found, version = await self.owner.alone(
                self.screen(), self.holder(), looked, None, None, self.still()
            )
        else:
            found, version = await self.owner.op(self.held(), looked)
        if isinstance(found, OutsideGrant):
            raise Behind(version)
        return found, version

    async def act(
        self,
        args: dict[str, Any],
        work: Callable[[Call], Outcome | Scrolled],
        needs: Needs,
    ) -> Message:
        rest = rest_time(args, self.longest)
        if args.get("saw") is not None:
            _arg(args, "saw", int)
        reach = self.reach()
        witness = self.witness()
        look = None if rest is None else partial(_look, rest, reach, witness)
        asks = reach is not None and needs in reach.fronted

        def then(server: Uiautomator) -> tuple[Outcome | Scrolled, Message | None]:
            with witnessed(witness):
                if witness is not None and not asks:
                    phone.ask_front(server.call)
                try:
                    outcome = work(_reached(server, reach, needs))
                except OutsideGrant:
                    outcome = Failed(Failure.OUTSIDE_GRANT)
            if isinstance(outcome, Unknown):
                raise Untrusted(outcome)
            if reach is not None and isinstance(outcome, Failed):
                outcome = replace(outcome, detail=None)
            if look is None or outcome == STALE:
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
                if not self.leaseless():
                    raise RequestError("seen is for an adapter with the screen")
                if not self.alone():
                    raise RequestError("an op inside a lease takes no seen")
                (outcome, screen), version = await self.owner.alone(
                    self.screen(), self.holder(), then, seen, look, self.still()
                )
        except Stale as e:
            if e.__cause__ is not None:
                log(f"{self.screen()}: no read after a popup: {e.__cause__}")
            stale = _outcome(STALE) | {"version": e.version}
            if e.popup is None or (
                reach is not None and e.popup.app not in reach.apps()
            ):
                if witness is not None:
                    witness.forget()
                return stale
            shown = {} if e.screen is None else _shown(e.screen, e.version)
            return stale | {"popup": e.popup.name} | shown
        except Untrusted as e:
            if e.__cause__ is not None:
                log(f"{self.screen()}: no read after a write: {e.__cause__}")
            return _outcome(e.outcome)
        if isinstance(outcome, Failed) and outcome.nodes:
            self.show(matches=kept_json(outcome.nodes))
        if screen is not None:
            return _outcome(outcome) | _shown(screen, version)
        if outcome in (STALE, Failed(Failure.OUTSIDE_GRANT)):
            return _outcome(outcome) | {"version": version}
        self.left_at(version)
        return _outcome(outcome)

    def left_at(self, version: int) -> None:
        pass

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


class ClientConnection(Connection):
    def __init__(self, owner: "Owner", writer: asyncio.StreamWriter, uid: int):
        super().__init__(owner, writer, uid)
        self.said: Client | None = None
        self.token = b""

    async def handle(self, request: Message) -> None:
        if self.said is None:
            try:
                args = request_args(request, OPS, PROTOCOL, PROTOCOL)
                if request["op"] != "hello":
                    raise RequestError("this op needs hello first")
                self.named(args)
            except RequestError as e:
                self.turn_away(request.get("id"), e)
                return
        await super().handle(request)

    async def refuse(self, id: object, error: str) -> None:
        if self.said is None:
            self.turn_away(id, RequestError(error))
        else:
            await super().refuse(id, error)

    def turn_away(self, id: object, error: RequestError) -> None:
        self.owner.audit.turn_away()
        named = {} if error.reason is None else {"reason": error.reason}
        self.send({"id": id, "ok": False, "error": str(error)} | named)

    def named(self, args: dict[str, Any]) -> Client:
        require_protocol(args, PROTOCOL)
        name = token_client(self.owner.tokens, _arg(args, "token", str))
        if name is None:
            raise RequestError("no client has this token", "unknown_token")
        return self.owner.clients[name]

    def greet(self, args: dict[str, Any]) -> str:
        self.said = self.named(args)
        self.token = self.owner.tokens[self.said.name]
        self.owner.client_connections.add(self)
        return self.said.device

    def party(self) -> Client | None:
        said = self.said
        if said is None or self.owner.tokens.get(said.name) != self.token:
            return None
        now = self.owner.clients[said.name]
        return now if now.device == said.device else None

    def end_if_revoked(self) -> None:
        if self.said is not None and self.party() is None:
            self.writer.close()

    def welcome(self) -> bool:
        return self.uid == self.owner.peers.gateway

    def left(self) -> None:
        self.owner.client_connections.discard(self)

    def peer(self) -> ClientToken | None:
        return None if self.said is None else ClientToken(self.said.name)

    def who(self) -> access.Who:
        if self.said is None:
            return access.Unnamed()
        return self.party() or access.Unregistered()

    def still(self) -> Callable[[], None]:
        holder, asked = self.holder(), self.who()

        def check() -> None:
            if self.who() != asked:
                raise changed(holder.client)

        return check

    def device(self, op: object, args: object) -> str | None:
        return self.its_phone()

    def its_phone(self) -> str | None:
        return None if self.said is None else self.said.device

    def only_device(self) -> str:
        return self.greeted().device

    def greeted(self) -> Client:
        if self.said is None:
            raise RequestError("this op needs hello first")
        return self.said

    def holder(self) -> ClientToken:
        return ClientToken(self.greeted().name)

    def new_witness(self) -> Witness:
        screens = self.owner.screens.get(self.greeted().name)
        return Witness() if screens is None else Naming(screens=screens)

    def naming(self) -> Naming | None:
        witness = self.witness()
        return witness if isinstance(witness, Naming) else None

    def saw(self, device: str | None, args: object) -> int | None:
        return None

    def adapted(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        naming = self.naming()
        if naming is None or op not in WRITES:
            return args
        if access.barred(RULES, self.who(), op, args) is not None:
            naming.refused(args)
            return args
        return naming.adapted(args)

    async def answer(
        self, request: Message, needed: list[str]
    ) -> tuple[Message, str | None]:
        response, kept = await super().answer(request, needed)
        result, naming = response.get("result"), self.naming()
        if naming is not None and isinstance(result, dict):
            args = request.get("args", {})
            await naming.answered(request["op"], args, result)
        return response, kept

    def settled(
        self, device: str | None, witness: Witness, result: object, record: int | None
    ) -> bool:
        return isinstance(witness, Naming) and witness.settled(result, record)

    def left_at(self, version: int) -> None:
        naming = self.naming()
        if naming is not None:
            naming.left = version

    def keep(self, place: tuple[Holder, str], kept: picture.Kept) -> None:
        naming = self.naming()
        if naming is not None:
            naming.taken = kept.taken

    def picture(self, id: str) -> picture.Kept | None:
        naming = self.naming()
        return None if naming is None else naming.picture(id)


async def hello(connection: Connection, args: dict[str, Any]) -> Message:
    return {"device": connection.greet(args), "protocol": PROTOCOL}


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
            f"notification {seq} of session {session!r} keeps no media {wanted!r}",
            kept="the notification keeps no such media",
        )
    offset = _whole(args, "offset", len(data))
    return piece(data[offset : offset + PIECE], offset, len(data))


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
    return piece(data, _whole(args, "offset", size), size)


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
    allowed = partial(connection.may, "call.answer", companion)
    call = _named(args, "call")
    return await companion.answer_call(name, call, allowed, connection)


async def call_dial(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    number, request = _named(args, "number"), _named(args, "request")
    if NUMBER.fullmatch(number) is None:
        raise RequestError("number is not digits after at most one +")
    if DIAL.fullmatch(request) is None:
        raise RequestError("request is not 32 hex digits")
    allowed = partial(connection.may, "call.dial", companion)
    return await companion.dial_call(name, number, request, allowed, connection)


async def call_end(connection: Connection, args: dict[str, Any]) -> Message:
    _, companion = connection.companion()
    return await companion.end_for_adapter(_named(args, "call"), _flag(args, "held"))


async def call_audio(connection: Connection, args: dict[str, Any]) -> Message:
    name, companion = connection.companion()
    if connection.lease is not None or len(connection.tasks) > 1:
        raise RequestError("call.audio needs a connection of its own")
    call = _named(args, "call")
    opened = companion.open_audio(
        name,
        call,
        partial(connection.may, "call.audio", companion),
        _flag(args, "given"),
    )
    if not isinstance(opened, Talk):
        return opened
    connection.talk = opened
    connection.owner.talks[opened] = (
        f"{companion.name}: closed the audio connection of call {call}"
    )
    return {"outcome": "executed"}


async def call_recording(connection: Connection, args: dict[str, Any]) -> Message:
    connection.bound()
    _named(args, "call")
    if _named(args, "event") not in ("closed", "exported"):
        raise RequestError("event is not closed or exported")
    if _named(args, "state") not in ("closed", "cut"):
        raise RequestError("state is not closed or cut")
    _whole(args, "dropped", MAX_ID)
    if args.get("missing") is not None:
        _whole(args, "missing", MAX_ID)
    for name in ("pcm", "file"):
        if SHA256.fullmatch(_named(args, name)) is None:
            raise RequestError(f"{name} is not sha256: and 64 hex digits")
    return {}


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
    timeout, wait = lease_times(args, owner.lease_timeouts[device], longest)
    if connection.lease is not None and connection.lease.ended is None:
        raise RequestError(SECOND_LEASE)
    macro = _macro(connection, args)
    unless_in_use = _flag(args, "unless_in_use")
    connection.lease = Lease(device, holder, timeout, macro, unless_in_use)
    await owner.open_lease(connection.lease, wait)
    app = {} if macro is None else {"app": macro.grant.app}
    return {"timeout": connection.lease.timeout} | app


async def lease_close(connection: Connection, args: dict[str, Any]) -> Message:
    connection.owner.close_lease(connection.held())
    return {}


async def script_open(connection: Connection, args: dict[str, Any]) -> Message:
    if _typed(args, "script") is None:
        raise RequestError("script is not a text")
    return {}


async def files_put(connection: Connection, args: dict[str, Any]) -> Message:
    data = decoded(_arg(args, "data", str))
    name, last = _named(args, "file"), _flag(args, "last")
    await connection.owner.put_file(connection.shelved(), name, data, last)
    return {}


async def files_fetched(connection: Connection, args: dict[str, Any]) -> Message:
    name, timeout = _named(args, "file"), _arg(args, "timeout", int)
    if timeout < 0:
        raise RequestError("timeout is below 0")
    adapter = connection.bound()
    device = connection.owner.adapters[adapter].device
    return {"fetched": await connection.owner.fetched(adapter, device, name, timeout)}


async def share_send(connection: Connection, args: dict[str, Any]) -> Message:
    package, shortcut = _named(args, "package"), _named(args, "shortcut")
    files: list[tuple[str, str, str]] = []
    for entry in _arg(args, "files", list):
        if not isinstance(entry, dict):
            raise RequestError("a file is not an object")
        mime = _named(entry, "mime")
        if MIME.fullmatch(mime) is None:
            raise RequestError("mime is not a type and a subtype")
        files.append((_named(entry, "file"), _named(entry, "name"), mime))
    if not files:
        raise RequestError("files is empty")
    return await connection.owner.share(
        connection.held(), connection.bound(), package, shortcut, files
    )


def _admitted[T: str | None](call: Call, app: T) -> T:
    if isinstance(call, Confined):
        call.admit(app)
    return app


async def app_start(connection: Connection, args: dict[str, Any]) -> Message:
    owner = connection.owner
    if args.get("url") is None:
        package = _named(args, "package")
        device = connection.screen()
        return await connection.act(
            args,
            lambda call: owner.launch(device, _admitted(call, package)),
            Needs.NOTHING,
        )
    url = _url(args)
    app = None if args.get("package") is None else _named(args, "package")
    device = connection.screen()
    return await connection.act(
        args,
        lambda call: owner.view(device, url, _admitted(call, app)),
        Needs.NOTHING,
    )


async def screen_read(connection: Connection, args: dict[str, Any]) -> Message:
    within = args.get("within")
    scope = None if within is None else _selector(within, "within")
    every = _flag(args, "all")
    nodes, version = await connection.look(
        lambda call: phone.read(call, scope, every), Needs.ITS_NODES
    )
    connection.show(read=kept_json(nodes))
    return screen_json(nodes) | {"version": version}


async def screen_wait(connection: Connection, args: dict[str, Any]) -> Message:
    until, selector, timeout = awaited(args, connection.longest)
    if selector is None:
        rested, version = await connection.look(
            lambda call: phone.rest(call, timeout), Needs.ITS_NODES
        )
        return {"met": rested, "version": version}
    waited, version = await connection.look(
        lambda call: phone.wait(call, selector, until, timeout), Needs.ITS_NODES
    )
    if waited.nodes is None:
        return {"met": waited.met, "version": version}
    if waited.nodes:
        connection.show(read=kept_json(waited.nodes))
    return {
        "met": waited.met,
        "nodes": [node_json(node) for node in waited.nodes],
        "version": version,
    }


async def screen_info(connection: Connection, args: dict[str, Any]) -> Message:
    window, version = await connection.look(phone.window, Needs.ITS_FRONT)
    connection.show(window=asdict(window))
    return asdict(window) | {"version": version}


async def screen_capture(connection: Connection, args: dict[str, Any]) -> Message:
    place = connection.holder(), connection.screen()
    found, version = await connection.look(
        lambda call: picture.capture(call, connection.may_capture), Needs.ITS_FRONT
    )
    if isinstance(found, Failed):
        return _outcome(found) | {"version": version}
    owner, taken = connection.owner, found.taken
    id = secrets.token_hex(8)
    connection.keep(place, picture.Kept(id, version, taken))
    shown = base64.b64encode(found.jpeg).decode()
    witness = connection.witness()
    if witness is not None:
        hashed = owner.audit.hash(shown)
        witness.captured = {"id": id, "hash": hashed, "bytes": len(found.jpeg)}
        witness.attached = Picture(
            found.jpeg,
            {
                "width": taken.width,
                "height": taken.height,
                "top": taken.top,
                "screen": [taken.front.width, taken.front.height],
            },
        )
    return {
        "capture": id,
        "picture": shown,
        "width": taken.width,
        "height": taken.height,
        "package": taken.front.package,
        "version": version,
    }


async def screen_toast(connection: Connection, args: dict[str, Any]) -> Message:
    text, version = await connection.look(phone.last_toast, Needs.ITS_FRONT)
    connection.show(toast=text)
    return {"text": text, "version": version}


async def screen_done(connection: Connection, args: dict[str, Any]) -> Message:
    connection.owner.end_hold_of(connection.holder(), "done")
    return {}


async def screen_scroll(connection: Connection, args: dict[str, Any]) -> Message:
    container = _selector(args.get("container"), "container")
    target = _selector(args.get("target"), "target")
    along = axis(args)
    return await connection.act(
        args,
        lambda call: phone.scroll(call, container, target, along),
        Needs.ITS_FRONT,
    )


async def input_tap(connection: Connection, args: dict[str, Any]) -> Message:
    by_selector = args.get("selector") is not None
    by_point = args.get("x") is not None or args.get("y") is not None
    by_picture = args.get("at") is not None
    if by_selector + by_point + by_picture != 1:
        raise RequestError("a tap takes one of a selector, x and y, and at")
    if by_picture:
        return await _tap_picture(connection, args)
    target = (
        _selector(args["selector"], "selector")
        if by_selector
        else _point(args, "a tap")
    )
    long = _flag(args, "long")
    return await connection.act(
        args, lambda call: phone.tap(call, target, long), Needs.ITS_NODES
    )


async def _tap_picture(connection: Connection, args: dict[str, Any]) -> Message:
    if args.get("seen") is None:
        raise RequestError("at goes with seen")
    if _flag(args, "long"):
        raise RequestError("at takes no long")
    at = _arg(args, "at", dict)
    id = _named(at, "capture")
    pixel = picture.Pixel(_arg(at, "x", int), _arg(at, "y", int))
    kept = connection.picture(id)
    witness = connection.witness()
    if witness is not None:
        witness.saw = kept.record if kept is not None and kept.id == id else None
    if kept is None or (kept.id, kept.version) != (id, _arg(args, "seen", int)):
        return await connection.act(args, lambda call: STALE, Needs.ITS_FRONT)
    taken = kept.taken
    try:
        point = picture.point(taken, pixel)
    except picture.Outside as e:
        raise RequestError(str(e)) from None
    return await connection.act(
        args,
        lambda call: picture.tap(call, taken, point, connection.may_capture),
        Needs.ITS_FRONT,
    )


async def input_text(connection: Connection, args: dict[str, Any]) -> Message:
    selector = _selector(args.get("selector"), "selector")
    text = _arg(args, "text", str)
    return await connection.act(
        args, lambda call: phone.set_text(call, selector, text), Needs.ITS_NODES
    )


async def input_key(connection: Connection, args: dict[str, Any]) -> Message:
    key = _choice(args, "key", {key.name.lower(): key for key in Key})
    needs = Needs.NOTHING if key is Key.HOME else Needs.ITS_FRONT
    return await connection.act(args, lambda call: phone.press_key(call, key), needs)


async def input_swipe(connection: Connection, args: dict[str, Any]) -> Message:
    by_selector = args.get("selector") is not None
    by_points = args.get("from") is not None or args.get("to") is not None
    if by_selector == by_points:
        raise RequestError(
            "a swipe takes either a selector and a direction or from and to"
        )
    if by_selector:
        selector = _selector(args["selector"], "selector")
        toward = direction(args)
        return await connection.act(
            args,
            lambda call: phone.swipe_across(call, selector, toward),
            Needs.ITS_FRONT,
        )
    start = _point(args.get("from"), "from")
    end = _point(args.get("to"), "to")
    ms = _whole(args, "ms", MAX_SWIPE_MS)
    return await connection.act(
        args, lambda call: phone.swipe(call, start, end, ms), Needs.ITS_FRONT
    )


def _device(connection: Connection, args: dict[str, Any]) -> str:
    if "device" not in args:
        args["device"] = connection.only_device()
    device = _named(args, "device")
    if device not in connection.owner.devices:
        raise RequestError(
            f"device {device!r} is not declared", kept="the device is not declared"
        )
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
    still = connection.still()
    run, findings = await connection.owner.reconcile_now(device)
    still()
    return {
        "device": device,
        "run": run,
        "findings": [asdict(finding) for finding in findings],
    }


async def device_take(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    hold, cut = await connection.owner.take(device, connection.holder())
    return {"cut": cut, "stopped": hold.stopped, "left": hold.idle}


async def device_give_back(connection: Connection, args: dict[str, Any]) -> Message:
    _device(connection, args)
    connection.owner.end_hold_of(connection.holder(), "returned", taken=True)
    return {}


async def device_shell(connection: Connection, args: dict[str, Any]) -> Message:
    device = _device(connection, args)
    argv = _words(args, 1)
    ran = await connection.owner.run_shell(
        device, argv, _typed(args, "stdin"), connection.peer(), connection.still()
    )
    evidence = connection.evidence()
    if evidence is not None:
        evidence.gave(Output(ran.stdout, ran.stderr))
    return {"status": ran.returncode, "stdout": ran.stdout, "stderr": ran.stderr}


async def service_run(connection: Connection, args: dict[str, Any]) -> Message:
    service, argv = _named(args, "service"), _words(args)
    spec = connection.owner.adapters.get(service)
    if spec is None or spec.device != connection.only_device():
        raise RequestError(f"no service {service!r} works on this phone")
    ran = await connection.owner.run_command(service, argv)
    evidence = connection.evidence()
    if evidence is not None:
        evidence.gave(Output(ran["stdout"], ran["stderr"]))
    return ran


async def access_list(connection: Connection, args: dict[str, Any]) -> Message:
    owner = connection.owner
    return access_json(owner.adapters, owner.clients, connection.its_phone())


async def audit_verify(connection: Connection, args: dict[str, Any]) -> Message:
    verdict = await asyncio.to_thread(connection.owner.audit.verify)
    return {"intact": isinstance(verdict, Intact)} | asdict(verdict)


async def audit_find(connection: Connection, args: dict[str, Any]) -> Message:
    value = _named(args, "value")
    hashed, lines = await asyncio.to_thread(
        connection.owner.audit.find, value, connection.its_phone()
    )
    for line in lines:
        connection.send({"event": "record", "line": line})
        await connection.writer.drain()
    return {"hash": hashed, "found": len(lines)}


async def audit_content(connection: Connection, args: dict[str, Any]) -> Message:
    id = _arg(args, "record", int)
    found = await asyncio.to_thread(
        connection.owner.audit.content, id, connection.its_phone()
    )
    if found.record is not None:
        connection.send({"event": "record", "record": found.record})
        await connection.writer.drain()
    if isinstance(found, Held):
        shown = {"found": True, "content": found.content}
        if found.picture is not None:
            shown["picture"] = base64.b64encode(found.picture).decode()
        if found.output is not None:
            connection.send({"event": "output", "output": asdict(found.output)})
            await connection.writer.drain()
        if found.lost is not None:
            shown["lost"] = found.lost
        return shown
    return {"found": False, "why": found.why}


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
    "call.dial": call_dial,
    "call.end": call_end,
    "call.audio": call_audio,
    "call.recording": call_recording,
    "lease.open": lease_open,
    "lease.close": lease_close,
    "script.open": script_open,
    "files.put": files_put,
    "files.fetched": files_fetched,
    "share.send": share_send,
    "app.start": app_start,
    "screen.read": screen_read,
    "screen.wait": screen_wait,
    "screen.info": screen_info,
    "screen.capture": screen_capture,
    "screen.toast": screen_toast,
    "screen.done": screen_done,
    "screen.scroll": screen_scroll,
    "input.tap": input_tap,
    "input.text": input_text,
    "input.key": input_key,
    "input.swipe": input_swipe,
    "device.observe": device_observe,
    "device.plan": device_plan,
    "device.reconcile": device_reconcile,
    "device.shell": device_shell,
    "service.run": service_run,
    "device.take": device_take,
    "device.give_back": device_give_back,
    "access.list": access_list,
    "audit.verify": audit_verify,
    "audit.find": audit_find,
    "audit.content": audit_content,
}


class Wire:
    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.lost: str | None = None

    def send(self, frame: Frame) -> bool:
        if self.writer.is_closing():
            return False
        self.writer.write(frames.encode(frame))
        if self.writer.transport.get_write_buffer_size() > MAX_UNREAD:
            self.lost = f"it left more than {MAX_UNREAD} bytes of frames unread"
            self.writer.transport.abort()
            return False
        return True

    def close(self) -> None:
        self.writer.close()

    def abort(self) -> None:
        self.writer.transport.abort()


async def carried(
    reader: asyncio.StreamReader, wire: Wire, told: Callable[[Frame], None]
) -> str | None:
    try:
        while (frame := await frames.read(reader)) is not None:
            told(frame)
    except (FrameError, Lost) as e:
        return wire.lost or str(e)
    except OSError:
        pass
    return wire.lost


async def _talk(
    connection: Connection, talk: Talk, reader: asyncio.StreamReader
) -> None:
    wire = Wire(connection.writer)
    talk.begin(wire)
    lost = await carried(reader, wire, talk.told)
    if lost is not None:
        log(f"{connection.peer_name()} lost its audio connection: {lost}")


def _broken(error: Exception) -> str:
    asyncio.get_running_loop().call_exception_handler(
        {"message": "a request broke the owner", "exception": error}
    )
    return f"the owner failed: {type(error).__name__}"


def _fault(request: Message) -> str | None:
    try:
        encode(request)
    except UnicodeEncodeError:
        return "a string is not valid Unicode"
    except RecursionError:
        return "the request is nested too deep"
    return None if isinstance(request.get("op", ""), str) else "op is not a string"


async def _serve(
    owner: "Owner",
    connected: type[Connection],
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    connection = connected(owner, writer, peer_uid(writer.get_extra_info("socket")))
    if not connection.welcome():
        writer.close()
        return
    try:
        while line := await reader.readline():
            try:
                request = json.loads(line)
            except (ValueError, RecursionError):
                request = None
            if not isinstance(request, dict):
                connection.spawn(connection.refuse(None, "not a JSON object"))
                continue
            fault = _fault(request)
            if fault is not None:
                id = request.get("id")
                connection.spawn(
                    connection.refuse(id if isinstance(id, int) else None, fault)
                )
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
        if connection.files is not None:
            owner.drop_files(connection.files)
        if connection.talk is not None:
            connection.talk.close()
        owner.control_closed(connection)
        connection.left()
        writer.close()
        if connection.talk is not None:
            try:
                with contextlib.suppress(OSError):
                    await writer.wait_closed()
            finally:
                del owner.talks[connection.talk]


async def listen(
    owner: "Owner", path: Path, connected: type[Connection] = Connection
) -> asyncio.Server:
    path.unlink(missing_ok=True)
    return await asyncio.start_unix_server(
        lambda reader, writer: _serve(owner, connected, reader, writer),
        path,
        limit=MAX_LINE,
    )
