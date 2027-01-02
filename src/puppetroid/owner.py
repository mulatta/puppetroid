import asyncio
import contextlib
import hashlib
import json
import math
import os
import secrets
import shutil
import signal
import socket
import subprocess
import time
from collections import Counter, defaultdict
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
    Generator,
    Mapping,
    Sequence,
)
from collections.abc import Set as AbstractSet
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from . import bond, credential, helper, pairing
from .adapter.access import Apps, Client, Power, Whole
from .adapter.request import CLOSED, TIMED_OUT, RequestError, not_free
from .adapter.stderr import log
from .adb import PhoneGone, connect, reached, stop_shells
from .audio import Talk
from .audit import (
    SCOPE,
    Audit,
    HoldEnd,
    HoldRecord,
    Journal,
    LeaseRecord,
    Ledger,
    PairingRecord,
    PopupRecord,
    RunRecord,
    Scope,
    ServerRecord,
)
from .companion import LINK_WAIT, Companion, Installs, Opener, Up, open_companion
from .config import Adapter, ConfigError, parse_config
from .cut import ACTION, Action, unless_cut, until_cut
from .files import Files, Shelf
from .model import Desired, Finding, Package, Reason, paths
from .peer import (
    AdapterUser,
    Cli,
    ClientToken,
    Holder,
    Lookup,
    Peer,
    Peers,
    label,
    resolve,
    uid_of,
)
from .phone import (
    Done,
    Failed,
    Launch,
    Offered,
    OpenShare,
    Popup,
    Unknown,
    View,
    await_closed,
    open_share,
    open_url,
    quiet,
    shown,
    start_app,
    tap_popup,
)
from .picture import Kept
from .reconcile import (
    IN_CALL,
    WITHOUT_CALLS,
    CommandFailed,
    Guard,
    Outcome,
    RunFailed,
    plan,
    read_panel,
    reconcile_run,
    snapshot,
)
from .screens import Screens
from .socket import ClientConnection, Untrusted, changed, listen
from .tell import Ends, LinkState
from .turn import (
    RECONCILE,
    TAKEN,
    DeviceTurn,
    Hold,
    Lease,
    LeaseError,
    Single,
    Stale,
    Taken,
)
from .uiautomator import MethodFailed, Uiautomator

type Run = Callable[[str, Desired, frozenset[str]], Outcome]
type PanelCheck = Callable[[str], bool]
type OpenServer = Callable[[str], Uiautomator]
type Home = Callable[[str], None]
type Boot = Callable[[str], None]
type StopShells = Callable[[str], bool]
type Asked = tuple[int, list[Finding]]
type RunShell = Callable[
    [str, Sequence[str], str | None], subprocess.CompletedProcess[str]
]

LIMIT = 3
UNCOUNTED = frozenset({"panel"})
SCHEDULED = frozenset({"interval", "panel", "taken"})

PANEL_CHECK = 10
FOLDED = 3600
FOLD_CHECK = 60
LIST_WAIT = 10
RETRY = 1
TAKE_IDLE = 300
TAKE_WAIT = 10
SEND_WAIT = 10
STOP_WAIT = 10
SENDS = frozenset({"notifications.act", "share.send"})
SELECTORS = ("model:", "product:", "device:", "usb:")
COMMANDS = Path("/run/puppetroid-commands")
ADB_KEY = "adb-key"
HASH_KEY = "audit-hash-key"


def parse_devices(payload: str) -> dict[str, str]:
    return dict(
        line.split("\t", 1)[:2] for line in payload.splitlines() if "\t" in line
    )


async def read_frames(stream: asyncio.StreamReader) -> AsyncIterator[dict[str, str]]:
    while True:
        try:
            size = int(await stream.readexactly(4), 16)
            payload = await stream.readexactly(size)
        except asyncio.IncompleteReadError:
            return
        yield parse_devices(payload.decode())


@dataclass
class Reverts:
    counts: dict[str, int] = field(default_factory=dict)
    fixed: frozenset[str] = frozenset()

    def held(self) -> frozenset[str]:
        return frozenset(path for path, n in self.counts.items() if n >= LIMIT)

    def update(self, outcome: Outcome) -> None:
        if not outcome.observed:
            return
        for path in self.fixed:
            if path in outcome.differed:
                self.counts[path] = self.counts.get(path, 0) + 1
            else:
                self.counts.pop(path, None)
        self.fixed = outcome.fixed - UNCOUNTED


@dataclass(frozen=True)
class Ran:
    config_hash: str
    time: str
    findings: list[Finding]


def run_device(name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
    phone = connect(name)
    if isinstance(phone, Finding):
        return Outcome([phone], observed=False)
    return reconcile_run(phone, desired, hold)


def panel_lit(name: str) -> bool:
    phone = connect(name)
    return not isinstance(phone, Finding) and read_panel(phone) == "on"


def wait_booted(name: str) -> None:
    with reached(name) as phone:
        phone.wait_booted()


def press_home(name: str) -> None:
    with reached(name) as phone:
        phone.wait_booted()
        phone.shell("input", "keyevent", "KEYCODE_HOME")


def observe_device(name: str, packages: Sequence[Package]) -> dict[str, Any]:
    with reached(name) as phone:
        return snapshot(phone, packages)


def plan_device(name: str, desired: Desired, ends: Ends | None) -> dict[str, Any]:
    with reached(name) as phone:
        return plan(phone, desired, ends)


def adb_shell(
    name: str, argv: Sequence[str], stdin: str | None
) -> subprocess.CompletedProcess[str]:
    with reached(name) as phone:
        try:
            return phone.run_shell(argv, stdin)
        except UnicodeDecodeError:
            raise CommandFailed(f"{name}: the output is not UTF-8") from None


def write_status(directory: Path, status: dict[str, object]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / ".status.json.tmp"
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(directory / "status.json")


@contextlib.contextmanager
def unwritten_status_logged(name: str) -> Generator[None]:
    try:
        yield
    except OSError as e:
        log(f"{name}: status.json was not written: {e}")


def _who(lease: Lease) -> str:
    holder = lease.holder
    return holder.adapter if isinstance(holder, AdapterUser) else label(holder)


class Stopping(LeaseError):
    pass


class Owner:
    def __init__(
        self,
        config: Path,
        state: Path,
        run: Run = run_device,
        panel_lit: PanelCheck = panel_lit,
        open_link: Opener = open_companion,
        server: OpenServer = Uiautomator,
        home: Home = press_home,
        launch: Launch = start_app,
        view: View = open_url,
        open_share: OpenShare = open_share,
        boot: Boot = wait_booted,
        uid_of: Lookup = uid_of,
        audit: Audit | None = None,
        shell: RunShell = adb_shell,
        stop_shells: StopShells = stop_shells,
    ):
        self.config = config
        self.state = state
        self.run = run
        self.panel_lit = panel_lit
        self.open_link = open_link
        self.server = server
        self.home = home
        self.launch = launch
        self.view = view
        self.open_share = open_share
        self.boot = boot
        self.uid_of = uid_of
        self.shell = shell
        self.commands = COMMANDS
        self.stop_shells = stop_shells
        self.audit = audit or Audit(secrets.token_bytes(32))
        self.peers = Peers(os.getuid(), {})
        self.panel_failed: set[str] = set()
        self.reverts: dict[str, Reverts] = {}
        self.forced: set[str] = set()
        self.devices: dict[str, Desired] = {}
        self.adapters: dict[str, Adapter] = {}
        self.lease_timeouts: dict[str, int] = {}
        self.share_bytes: dict[str, int] = {}
        self.shelf = Shelf()
        self.captures: dict[tuple[Holder, str], Kept] = {}
        self.clients: dict[str, Client] = {}
        self.tokens: dict[str, bytes] = {}
        self.gateway: str | None = None
        self.client_connections: set[ClientConnection] = set()
        self.screens: dict[str, Screens] = {}
        self.popups: dict[str, tuple[Popup, ...]] = {}
        self.cli_lease_timeouts: dict[str, int] = {}
        self.server_idle: dict[str, int] = {}
        self.hold_idle: dict[str, int] = {}
        self.hold_timeouts: dict[str, int] = {}
        self.greeted: Counter[str] = Counter()
        self.companions: dict[str, Companion] = {}
        self.talks: dict[Talk, str] = {}
        self.installs: dict[str, Installs] = defaultdict(Installs)
        self.links: dict[str, asyncio.Task[None]] = {}
        self.helpers: dict[str, int] = {}
        self.audio_links: dict[str, helper.AudioLink] = {}
        self.ran: dict[str, Ran] = {}
        self.latest_run: dict[str, int] = {}
        self.health: dict[str, list[Finding]] = {}
        self.changed = asyncio.Event()
        self.config_hash = ""
        self.config_error: str | None = None
        self.turns: dict[str, DeviceTurn] = {}
        self.servers: dict[str, Uiautomator] = {}
        self.ready: set[str] | None = None
        self.tasks: set[asyncio.Task[None]] = set()
        self.ops: set[asyncio.Task[Any]] = set()
        self.asked: dict[str, list[asyncio.Future[Asked]]] = {}
        self.stopping = False

    def load(self) -> bool:
        try:
            data = self.config.read_bytes()
            config = parse_config(json.loads(data))
            self._check_serials(config.devices.keys())
            peers = resolve(
                config.adapters,
                os.getuid(),
                self.uid_of,
                config.operators,
                config.gateway,
            )
            helpers = helper.resolve_helpers(config.audio_links, peers, self.uid_of)
        except (OSError, ValueError, ConfigError) as e:
            self.config_error = f"{self.config}: {e}"
            log(f"keeping the last config: {self.config_error}")
            self._refresh_status()
            return False
        self.devices = config.devices
        self.adapters = config.adapters
        self.peers = peers
        self.screens = {
            name: self.screens[name]
            if self.clients.get(name) == client
            and self.tokens.get(name) == config.tokens[name]
            else Screens()
            for name, client in config.clients.items()
        }
        self.clients = config.clients
        self.tokens = config.tokens
        self.gateway = config.gateway
        self.lease_timeouts = config.lease_timeouts
        self.share_bytes = config.share_bytes
        self.popups = config.popups
        self.cli_lease_timeouts = config.cli_lease_timeouts
        self.server_idle = config.server_idle
        self.hold_idle = config.hold_idle
        self.hold_timeouts = config.hold_timeouts
        self.audit.keep(config.content_days, config.picture_bytes, config.output_bytes)
        self.config_hash = hashlib.sha256(data).hexdigest()
        self.config_error = None
        for name in self.devices.keys() - self.turns.keys():
            self.turns[name] = DeviceTurn()
            self.servers[name] = self.server(name)
        self.reverts.clear()
        for name in self.companions.keys() - config.audio_links.keys():
            self.companions[name].declare_dial(config.dials.get(name))
            self.companions[name].carry_audio(None)
        self.companions = {
            name: self.companions.get(name)
            or Companion(
                name,
                log,
                partial(self._status_changed, name),
                self.audit,
                self.installs[name],
            )
            for name, desired in self.devices.items()
            if desired.notifications or desired.sms or desired.calls
        }
        self.audio_links = {
            name: self.audio_links[name]
            if self.helpers.get(name) == uid
            else helper.AudioLink(self.companions[name], self.audit)
            for name, uid in helpers.items()
        }
        for name, companion in self.companions.items():
            companion.limit(config.media[name])
            companion.declare_dial(config.dials.get(name))
            companion.carry_audio(self.audio_links.get(name))
            companion.listened = self.devices[name].listener
            companion.feed.readers = {
                adapter: spec.requires.notifications
                for adapter, spec in self.adapters.items()
                if spec.device == name
            }
            companion.texters = {
                adapter
                for adapter, spec in self.adapters.items()
                if spec.device == name and spec.requires.sms
            }
            companion.takers = {
                adapter
                for adapter, spec in self.adapters.items()
                if spec.device == name and spec.requires.calls
            }
        self._drop_audio(
            lambda talk: not talk.allowed(), "its adapter may no longer have it"
        )
        self.helpers = helpers
        self._match_phones()
        for connection in self.client_connections:
            connection.end_if_revoked()
        self._end_unregistered()
        self._sync_links()
        self._touch()
        self._refresh_status()
        return True

    def control_closed(self, control: object) -> None:
        for companion in self.companions.values():
            companion.control_closed(control)
        self._drop_audio(
            lambda talk: talk.control is control,
            "the connection that took the call closed",
        )

    def _drop_audio(self, gone: Callable[[Talk], bool], why: str) -> None:
        for talk, call in self.talks.items():
            if gone(talk):
                talk.drop()
                log(f"{call}: {why}")

    def _refresh_status(self) -> None:
        for name in self.devices:
            with unwritten_status_logged(name):
                self._status_changed(name)

    def _check_serials(self, names: AbstractSet[str]) -> None:
        known: dict[str, str] = {}
        for name in sorted(names | self.turns.keys()):
            serial = credential.serial(name)
            if serial and serial.startswith(SELECTORS):
                raise ConfigError(f"devices.{name}: adb's selectors are no serial")
            if serial and serial in known:
                raise ConfigError(
                    f"devices {known[serial]} and {name} are the same phone. "
                    "To rename a device, restart the owner"
                )
            if serial:
                known[serial] = name

    @property
    def connected(self) -> set[str]:
        return {name for name in self.devices if self.turns[name].phone is not None}

    def _match_phones(self) -> None:
        ready = self.ready or set()
        for name, turn in self.turns.items():
            if turn.phone is not None and turn.phone not in ready:
                turn.disconnected()
            serial = credential.serial(name)
            if turn.phone is None and serial in ready:
                turn.phone = serial

    def _end_unregistered(self) -> None:
        for files in list(self.shelf.kept):
            spec = self.adapters.get(files.adapter)
            if spec is None or spec.device != files.device:
                self.drop_files(files)
        for name, turn in self.turns.items():
            for lease in turn.leases():
                match lease.holder:
                    case AdapterUser(adapter):
                        spec = self.adapters.get(adapter)
                        if spec is None or spec.device != name:
                            why = f"adapter {adapter!r} is no longer registered"
                            self.end_lease(lease, why)
                    case Cli(uid):
                        if self.peers.identify(uid) != lease.holder:
                            self.end_lease(lease, f"uid {uid} is no longer an operator")
            for single in turn.singles():
                hold = single.hold
                if hold is None or self._may_hold(hold, name):
                    continue
                if isinstance(hold.holder, ClientToken):
                    turn.withdraw(single)
                    single.answer.set_exception(changed(hold.holder.client))
            hold = turn.hold
            if hold is not None and not self._may_hold(hold, name):
                self._end_hold(name, "unregistered")

    def party(self, holder: Holder) -> Adapter | Client | None:
        match holder:
            case AdapterUser(name):
                return self.adapters.get(name)
            case ClientToken(name):
                return self.clients.get(name)

    def _may_hold(self, hold: Hold, device: str) -> bool:
        party = self.party(hold.holder)
        if party is None or party.device != device:
            return False
        if hold.taken:
            return isinstance(party, Client) and Power.TAKE in party.powers
        return isinstance(party.screen, Whole | Apps)

    def _touch(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    def _sync_links(self) -> None:
        for name in list(self.links):
            if name not in self.connected or name not in self.companions:
                self.links.pop(name).cancel()
        for name, companion in self.companions.items():
            if name in self.connected and name not in self.links:
                self.links[name] = asyncio.create_task(companion.run(self.open_link))

    def adapter_ready(self, adapter: str) -> bool:
        spec = self.adapters.get(adapter)
        if spec is None or spec.device not in self.connected:
            return False
        ran = self.ran.get(spec.device)
        if ran is None or ran.config_hash != self.config_hash:
            return False
        items = paths(spec.requires)
        return not any(f.path == "" or f.path in items for f in ran.findings)

    async def wait_ready(self, adapter: str) -> None:
        while True:
            changed = self.changed
            if self.adapter_ready(adapter):
                return
            await changed.wait()

    def report_health(self, adapter: str, findings: list[Finding]) -> None:
        self.health[adapter] = findings
        self._status_changed(self.adapters[adapter].device)

    def _status_changed(self, name: str) -> None:
        if name in self.ran:
            self._write_status(name)

    def request(self, name: str, cause: str) -> None:
        if name not in self.devices:
            return
        log(f"{name}: reconcile requested ({cause})")
        if cause not in SCHEDULED:
            self.forced.add(name)
        self.turns[name].ask(RECONCILE)
        self._advance(name)

    async def stop(self) -> None:
        self.stopping = True
        for asked in self.asked.values():
            for future in asked:
                if not future.done():
                    future.set_exception(Stopping("the owner is stopping"))
        self.asked.clear()
        for turn in self.turns.values():
            for single in turn.singles():
                single.answer.set_exception(Stopping("the owner is stopping"))
            for lease in turn.leases():
                if lease is not turn.user:
                    turn.end(lease, "the owner is stopping")
        self._touch()
        await asyncio.gather(*map(self._leave, self.turns))
        self.audit.stop()

    async def _leave(self, name: str) -> None:
        turn = self.turns[name]
        if turn.action is not None and turn.action.op in SENDS:
            await self._rests(turn, SEND_WAIT)
        if turn.action is not None:
            turn.action.stop(Stopping("the owner is stopping"))
        if not await self._rests(turn, STOP_WAIT) or turn.phone is None:
            return
        if turn.started or (name in self.connected and turn.unconfirmed):
            await self._stop_warm(name, "stopping")

    async def _rests(self, turn: DeviceTurn, seconds: float) -> bool:
        try:
            async with asyncio.timeout(seconds), turn.running:
                lease = turn.user
                if isinstance(lease, Lease):
                    async with lease.ops:
                        return True
                return True
        except TimeoutError:
            return False

    def _starts(self) -> None:
        if self.stopping:
            raise Stopping("the owner is stopping")

    def longest_leases(self, holder: Peer) -> dict[str, int]:
        return (
            self.cli_lease_timeouts if isinstance(holder, Cli) else self.lease_timeouts
        )

    def _advance(self, name: str) -> None:
        if self.stopping:
            return
        turn = self.turns[name]
        held = turn.hold
        party = turn.grant()
        if held is not None and turn.hold is not held:
            self._hold_ended(name, held, "lease")
        if turn.hold is not None and turn.hold is not held:
            who = label(turn.hold.holder)
            self.audit.record(HoldRecord(who, name, "began"))
        if turn.hold is not None:
            self._watch_hold(name, turn.hold)
        if isinstance(party, Lease):
            longest = self.longest_leases(party.holder).get(name, party.timeout)
            party.timeout = min(party.timeout, longest)
            log(f"{name}: lease opened by {_who(party)} for {party.timeout} s")
            party.opened = self.audit.record(
                LeaseRecord(
                    label(party.holder),
                    name,
                    "opened",
                    timeout=party.timeout,
                    grant=None if party.macro is None else party.macro.name,
                )
            )
            party.expires = time.monotonic() + party.timeout
            party.timer = asyncio.get_running_loop().call_later(
                party.timeout, self.end_lease, party, TIMED_OUT
            )
        elif isinstance(party, Single):
            self._spawn(self._in_turn(name, party.run()))
        elif party is not None:
            self._spawn(self._reconcile(name))

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def _watch_hold(self, name: str, hold: Hold) -> None:
        ends, why = self.turns[name].hold_ends(hold)
        if ends == math.inf:
            hold.set_timer(None)
            return
        loop = asyncio.get_running_loop()
        left = ends - time.monotonic()
        hold.set_timer(loop.call_later(left, self._end_hold, name, why))

    def _end_hold(self, name: str, why: HoldEnd) -> None:
        turn = self.turns[name]
        hold = turn.hold
        if hold is None or self.stopping:
            return
        turn.end_hold()
        self._hold_ended(name, hold, why)
        if turn.idle is None:
            self._cool(name)
        self._advance(name)

    def _hold_ended(self, name: str, hold: Hold, why: HoldEnd) -> None:
        self.audit.record(HoldRecord(label(hold.holder), name, "ended", why))

    def end_hold_of(self, holder: Holder, why: HoldEnd, taken: bool = False) -> None:
        for name, turn in self.turns.items():
            hold = turn.hold
            if hold is not None and (hold.holder, hold.taken) == (holder, taken):
                self._end_hold(name, why)

    async def take(self, name: str, holder: Holder) -> tuple[Hold, str | None]:
        self._starts()
        turn = self.turns[name]
        hold, cut = turn.hold, None
        if hold is None or not hold.taken or hold.holder != holder:
            hold, cut = self._take_from_others(name, holder)
            work = partial(self._make_sure, name, hold, cut)
            hold.sure = self._ask(name, work, holder=holder).answer
        elif hold.rested is not None:
            hold.rested = time.monotonic()
            self._watch_hold(name, hold)
        assert hold.sure is not None
        await asyncio.wait({hold.sure}, timeout=TAKE_WAIT)
        if hold.sure.done():
            hold.sure.result()
        if turn.hold is not hold:
            raise Taken
        return hold, None if cut is None else cut.op

    def _take_from_others(
        self, name: str, holder: Holder
    ) -> tuple[Hold, Action | None]:
        turn = self.turns[name]
        user = turn.user
        action = turn.action
        if action is not None and action.holder == holder:
            action = None
        before = action and action.holder if user is None else user.holder
        hold = Hold(holder, TAKE_IDLE, math.inf, taken=True)
        if isinstance(user, Lease):
            self.end_lease(user, TAKEN)
        elif user is not None:
            self._hold_ended(name, user, "taken")
        turn.take(hold)
        for single in turn.singles():
            if single.op == "device.take":
                turn.withdraw(single)
                single.answer.set_exception(Taken())
        self.audit.record(
            HoldRecord(
                label(holder),
                name,
                "took",
                taken_from=None if before in (None, holder) else label(before),
                cut=None if action is None else action.op,
            )
        )
        if action is not None:
            action.stop(Taken())
        self._touch()
        return hold, action

    async def _make_sure(self, name: str, hold: Hold, cut: Action | None) -> None:
        async def sure(work: Awaitable[bool | None]) -> bool:
            try:
                return await work is not False
            except (CommandFailed, ValueError, OSError) as e:
                log(f"{name}: what was cut off may go on: {e}")
                return False

        known = await asyncio.gather(
            sure(self._stop_what_answers_nothing(name)),
            sure(self._write(self.stop_shells, name)),
            sure(self._withdraw_files(name)),
        )
        hold.stopped = all(known) and (cut is None or not cut.may_go_on)

    async def _stop_what_answers_nothing(self, name: str) -> None:
        if not self.turns[name].serving:
            await self._confirm_stop(name)

    async def _withdraw_files(self, name: str) -> bool:
        companion = self.companions.get(name)
        if companion is None:
            return True
        streams = await companion.withdraw()
        for files in self.shelf.kept:
            if files.device == name:
                files.withdraw(streams or ())
        return streams is not None

    def adapter_left(self, adapter: str) -> None:
        self.greeted[adapter] -= 1
        if not self.greeted[adapter]:
            self.end_hold_of(AdapterUser(adapter), "gone")

    async def _in_turn[T](self, name: str, work: Coroutine[Any, Any, T]) -> T:
        try:
            async with self.turns[name].running:
                return await work
        finally:
            self.turns[name].finish()
            self._advance(name)

    async def open_lease(self, lease: Lease, wait: int | None) -> None:
        self.turns[lease.device].ask(lease)
        if self.stopping:
            self.end_lease(lease, "the owner is stopping")
        self._advance(lease.device)
        try:
            if wait != 0:
                async with asyncio.timeout(wait):
                    await lease.settled.wait()
        except TimeoutError:
            pass
        finally:
            if not lease.settled.is_set():
                self.end_lease(lease, not_free(wait))
        if lease.ended:
            raise LeaseError(lease.ended.why, lease.ended.reason)

    def close_lease(self, lease: Lease) -> None:
        self.turns[lease.device].require(lease)
        self.end_lease(lease, CLOSED)

    def end_lease(self, lease: Lease, why: str) -> None:
        name = lease.device
        if self.turns[name].end(lease, why):
            log(f"{name}: lease of {_who(lease)} ended: {why}")
            ended = self.audit.record(
                LeaseRecord(label(lease.holder), name, "ended", why=why)
            )
            self._spawn(self._in_turn(name, self._drain(lease, ended)))

    async def op[T](
        self, lease: Lease, work: Callable[[Uiautomator], T], writes: bool = False
    ) -> tuple[T, int]:
        return await self._to_its_end(self._op(lease, work, writes))

    async def _to_its_end[T](self, work: Coroutine[Any, Any, T]) -> T:
        op = asyncio.create_task(work)
        self.ops.add(op)
        op.add_done_callback(self.ops.discard)
        return await asyncio.shield(op)

    async def _op[T](
        self, lease: Lease, work: Callable[[Uiautomator], T], writes: bool
    ) -> tuple[T, int]:
        async with self._leased(lease) as turn:
            if not turn.serving:
                lease.used = True
            return await self._serve(
                lease.device, work, writes, lambda: turn.require(lease)
            )

    @contextlib.asynccontextmanager
    async def _leased(self, lease: Lease) -> AsyncGenerator[DeviceTurn]:
        turn = self.turns[lease.device]
        scope = SCOPE.get()
        ids, evidence = (None, None) if scope is None else (scope.ids, scope.evidence)
        op = None if scope is None else scope.op
        SCOPE.set(Scope(self.audit, lease.opened, ids, evidence, op))
        async with lease.ops:
            turn.require(lease)
            with turn.acting(Action(op, lease.holder)):
                yield turn

    async def put_file(self, files: Files, id: str, data: bytes, last: bool) -> None:
        companion = self._companion(files.device)
        most = self.share_bytes[files.device]
        await companion.put(self.shelf, files, id, data, last, most)

    async def fetched(self, adapter: str, device: str, id: str, timeout: int) -> bool:
        companion = self._companion(device)
        file = self.shelf.ready(adapter, companion.link, id)
        return await companion.fetched(file, timeout)

    def drop_files(self, files: Files) -> None:
        self.shelf.kept.discard(files)
        if files.device in self.companions:
            self.companions[files.device].clear(files)
        files.lose_all()

    async def share(
        self,
        lease: Lease,
        adapter: str,
        package: str,
        shortcut: str,
        files: Sequence[tuple[str, str, str]],
    ) -> dict[str, str]:
        device = lease.device

        async def share() -> dict[str, str]:
            async with self._leased(lease) as turn:
                companion = self._companion(device)
                link = companion.link
                offered = [
                    Offered(self.shelf.ready(adapter, link, file).stream, name, mime)
                    for file, name, mime in files
                ]
                assert isinstance(link, Up)
                lease.used = True
                if not turn.serving:
                    await self._confirm_stop(device)
                    turn.require(lease)
                turn.version += 1
                return await companion.share(
                    link,
                    lambda id: self._write(
                        self.open_share, device, id, package, shortcut, offered
                    ),
                )

        return await self._to_its_end(share())

    def _companion(self, name: str) -> Companion:
        companion = self.companions.get(name)
        if companion is None:
            raise RequestError("the device has no companion link", "not_connected")
        return companion

    async def _start_server(self, name: str, check: Callable[[], None]) -> Uiautomator:
        turn = self.turns[name]
        server = self.servers[name]
        while not turn.serving:
            await self._confirm_stop(name)
            check()
            self._starts()
            turn.server_may_run()
            connection = turn.connection
            await self._write(server.start)
            turn.server_started(connection)
            check()
        return server

    async def _serve[T](
        self,
        name: str,
        work: Callable[[Uiautomator], T],
        writes: bool,
        check: Callable[[], None],
        seen: bool = False,
        look: Callable[[Uiautomator], dict[str, Any]] | None = None,
    ) -> tuple[T, int]:
        turn = self.turns[name]
        server = await self._start_server(name, check)
        turn.server_may_run()
        connection = turn.connection
        try:
            if writes:
                closed, answered = await self._close_popups(name, server)
                version = turn.version
                if closed is not None and seen:
                    if not answered:
                        raise Stale(version, closed)
                    try:
                        screen = (
                            None if look is None else await self._write(look, server)
                        )
                    except CommandFailed as e:
                        raise Stale(version, closed) from e
                    turn.server_started(connection)
                    raise Stale(version, closed, screen)
                if not answered:
                    raise Untrusted(Unknown())
                turn.version += 1
            version = turn.version
            result = await self._write(work, server)
        except MethodFailed:
            turn.server_started(connection)
            raise
        if not isinstance(result, Unknown):
            turn.server_started(connection)
        return result, version

    async def _close_popups(
        self, name: str, server: Uiautomator
    ) -> tuple[Popup | None, bool]:
        turn, call = self.turns[name], quiet(server.call)
        left = list(self.popups.get(name, ()))
        closed, answered = None, True
        while left:
            popup = await self._write(shown, call, left)
            if popup is None:
                break
            left.remove(popup)
            started = time.monotonic()
            turn.version += 1
            outcome = await self._write(tap_popup, call, popup)
            ms = round((time.monotonic() - started) * 1000)
            self.audit.record(
                PopupRecord(name, popup.app, popup.name, _result(outcome), ms)
            )
            closed, answered = popup, not isinstance(outcome, Unknown)
            if not isinstance(outcome, Done):
                break
            await self._write(await_closed, call, popup)
        return closed, answered

    async def alone[T](
        self,
        name: str,
        holder: Holder,
        work: Callable[[Uiautomator], T],
        seen: int | None,
        look: Callable[[Uiautomator], dict[str, Any]] | None,
        still: Callable[[], None],
    ) -> tuple[T, int]:
        turn = self.turns[name]

        def current() -> None:
            still()
            if seen is not None and seen != turn.version:
                raise Stale(turn.version)

        writes = seen is not None

        async def run() -> tuple[T, int]:
            current()
            return await self._serve(name, work, writes, current, writes, look)

        hold = Hold(holder, self.hold_idle[name], self.hold_timeouts[name])
        rest = partial(self._rest, name)
        return await self._single(name, run, rest, holder, hold, writes)

    async def _rest(self, name: str) -> None:
        if self.stopping:
            return
        turn = self.turns[name]
        idle = self.server_idle.get(name, 0)
        stays = idle > 0 or turn.hold is not None
        if stays and turn.serving:
            if idle:
                loop = asyncio.get_running_loop()
                turn.set_idle(loop.call_later(idle, self._cool, name))
            return
        try:
            await self._confirm_stop(name)
        except (LeaseError, CommandFailed, ValueError, OSError) as e:
            log(f"{name}: the server was not stopped after an op: {e}")

    async def _single[T](
        self,
        name: str,
        work: Callable[[], Coroutine[Any, Any, T]],
        after: Callable[[], Coroutine[Any, Any, None]] | None = None,
        holder: Peer | None = None,
        hold: Hold | None = None,
        acts: bool = True,
    ) -> T:
        single = self._ask(name, work, after, holder, hold, acts)
        try:
            return await asyncio.shield(single.answer)
        finally:
            self.turns[name].withdraw(single)

    def _ask(
        self,
        name: str,
        work: Callable[[], Coroutine[Any, Any, Any]],
        after: Callable[[], Coroutine[Any, Any, None]] | None = None,
        holder: Peer | None = None,
        hold: Hold | None = None,
        acts: bool = True,
    ) -> Single:
        turn = self.turns[name]

        async def run() -> None:
            SCOPE.set(scope)
            assert turn.action is not None
            try:
                with turn.acting(turn.action):
                    result = await work()
                single.answer.set_result(result)
            except BaseException as e:
                single.answer.set_exception(e)
                if not isinstance(e, Exception):
                    raise
            if after is not None:
                await after()

        self._starts()
        scope = SCOPE.get()
        answer = asyncio.get_running_loop().create_future()
        op = None if scope is None else scope.op
        single = Single(run, answer, holder, hold, op, acts)
        turn.ask(single)
        self._advance(name)
        return single

    async def _write[**P, T](
        self, work: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        self._starts()
        return await asyncio.to_thread(work, *args, **kwargs)

    async def run_shell(
        self,
        name: str,
        argv: Sequence[str],
        stdin: str | None,
        holder: Peer | None,
        still: Callable[[], None],
    ) -> subprocess.CompletedProcess[str]:
        async def run() -> subprocess.CompletedProcess[str]:
            await self._confirm_stop(name)
            still()
            self.turns[name].version += 1
            return await self._write(self.shell, name, argv, stdin)

        return await self._single(name, run, holder=holder)

    async def run_command(self, service: str, argv: Sequence[str]) -> dict[str, Any]:
        try:
            reader, writer = await asyncio.open_unix_connection(
                self.commands / f"{service}.sock"
            )
        except (FileNotFoundError, ConnectionRefusedError):
            raise RequestError(f"service {service!r} takes no commands") from None
        try:
            writer.write(json.dumps(argv).encode() + b"\n")
            await writer.drain()
            answer = await reader.read()
        finally:
            writer.close()
        if not answer:
            raise RequestError(
                f"service {service!r} ended without an answer, so look before you"
                " repeat the command",
                "unknown",
            )
        return json.loads(answer)

    async def act[T](
        self, name: str, holder: Peer | None, send: Callable[[], Awaitable[T]]
    ) -> T:
        turn = self.turns[name]

        async def run() -> T:
            if not turn.serving:
                await self._confirm_stop(name)
            self._starts()
            turn.version += 1
            return await send()

        async def run_in(lease: Lease, action: Action) -> T:
            try:
                with turn.acting(action):
                    return await run()
            finally:
                lease.ops.release()

        lease = turn.user
        if isinstance(lease, Lease) and lease.holder == holder:
            await lease.ops.acquire()
            if lease.ended is None:
                turn.action = Action("notifications.act", holder)
                return await self._to_its_end(run_in(lease, turn.action))
            lease.ops.release()
        return await self._single(name, run, partial(self._rest, name), holder)

    async def observe(self, name: str, packages: Sequence[Package]) -> dict[str, Any]:
        return await self._write(observe_device, name, packages)

    async def plan(self, name: str) -> dict[str, Any]:
        link = self.audio_links.get(name)
        ends = link.ends if link is not None else None
        return await self._write(plan_device, name, self.devices[name], ends)

    async def reconcile_now(self, name: str) -> Asked:
        self._starts()
        asked = asyncio.get_running_loop().create_future()
        self.asked.setdefault(name, []).append(asked)
        self.request(name, "cli")
        return await asked

    def _restores(self, name: str) -> bool:
        desired = self.devices.get(name)
        return desired is not None and desired.idle_screen is not None

    async def _confirm_stop(self, name: str) -> None:
        turn = self.turns[name]
        while turn.unconfirmed:
            self._starts()
            turn.server_may_run()
            connection = turn.connection
            await self._write(self.servers[name].stop)
            turn.server_stopped(connection)

    def _cool(self, name: str) -> None:
        turn = self.turns[name]
        turn.set_idle(None)
        if not self.stopping and turn.hold is None and turn.cool():
            self._spawn(self._in_turn(name, self._stop_warm(name, "idle")))

    async def _stop_warm(self, name: str, why: Literal["idle", "stopping"]) -> None:
        stopped = self.audit.record(ServerRecord(name, "stopped", why))
        SCOPE.set(Scope(self.audit, stopped))
        turn = self.turns[name]
        turn.server_may_run()
        connection = turn.connection
        try:
            await asyncio.to_thread(self.servers[name].stop)
        except (CommandFailed, ValueError, OSError) as e:
            self.audit.record(ServerRecord(name, "failed", why))
            log(f"{name}: the server was not stopped: {e}")
            return
        turn.server_stopped(connection)

    async def _drain(self, lease: Lease, ended: int) -> None:
        SCOPE.set(Scope(self.audit, ended))
        name = lease.device
        turn = self.turns[name]
        async with lease.ops:
            with turn.acting(Action(None, lease.holder)):
                await self._restore(lease)

    async def _restore(self, lease: Lease) -> None:
        name = lease.device
        turn = self.turns[name]
        while turn.user is lease and (lease.used or self._restores(name)):
            changed = self.changed
            try:
                await self._confirm_stop(name)
                connection = turn.connection
                if self._restores(name):
                    turn.version += 1
                    await self._write(self.home, name)
                if connection == turn.connection:
                    return
            except Stopping:
                return
            except PhoneGone as e:
                if e.finding.reason is Reason.NO_SERIAL or name not in self.devices:
                    return
                ran = self.ran.get(name)
                if ran is None or ran.findings != [e.finding]:
                    config_hash = ran.config_hash if ran else self.config_hash
                    with unwritten_status_logged(name):
                        self._record(name, config_hash, [e.finding])
            except (CommandFailed, ValueError, OSError) as e:
                if changed.is_set():
                    continue
                log(f"{name}: the phone was not restored after the lease: {e}")
                return
            if name in self.connected:
                await asyncio.sleep(RETRY)
            else:
                await changed.wait()

    def request_all(self, cause: str) -> None:
        for name in self.devices:
            self.request(name, cause)

    def on_devices(self, states: dict[str, str]) -> None:
        ready = {serial for serial, state in states.items() if state == "device"}
        first = self.ready is None
        last = self.ready or set()
        new = ready - last
        self.ready = ready
        before = self.connected
        self._match_phones()
        names = {self.turns[name].phone: name for name in self.connected}
        for name in before - self.connected:
            if name in self.companions:
                self.companions[name].disconnected()
        unmanaged = len(new - names.keys())
        if unmanaged:
            log(f"{unmanaged} connected phone(s) match no declared device")
        if first:
            self.request_all("start")
        else:
            for serial in new & names.keys():
                self.request(names[serial], "connected")
        self._sync_links()
        self._touch()

    async def check_panels(self) -> None:
        for name, desired in self.devices.items():
            if (
                desired.panel != "off"
                or name in self.panel_failed
                or self.turns[name].reconcile_pending
            ):
                continue
            try:
                lit = await asyncio.to_thread(self.panel_lit, name)
            except (CommandFailed, ValueError, OSError):
                continue
            if lit:
                self.request(name, "panel")

    async def _reconcile(self, name: str) -> None:
        asked = self.asked.pop(name, [])
        answer: Asked | None = None
        try:
            answer = await self._recorded_run(name)
        finally:
            for future in asked:
                if future.done():
                    continue
                if answer is None:
                    future.set_exception(CommandFailed(f"{name}: the run did not end"))
                else:
                    future.set_result(answer)

    async def _recorded_run(self, name: str) -> Asked | None:
        started = time.monotonic()
        findings: list[Finding] | None = None
        start = self.audit.record(RunRecord(name, "start"))
        self.latest_run[name] = start
        connection = self.turns[name].connection
        SCOPE.set(Scope(self.audit, start))
        forced = name in self.forced
        try:
            with contextlib.suppress(Stopping):
                ran = await self._in_turn(name, self._cuttable_run(name))
                if ran is not None:
                    config_hash, findings = ran
                    if name in self.audio_links:
                        fine = await self.companions[name].link_is_as_wanted()
                        fault = Finding("audioLink", Reason.NO_LINK)
                        if not fine and fault not in findings:
                            findings = [*findings, fault]
                    if (
                        self.latest_run[name] == start
                        and self.turns[name].connection == connection
                        and self.config_hash == config_hash
                    ):
                        self._record(name, config_hash, findings)
        except Taken:
            if forced:
                self.forced.add(name)
            self.request(name, "taken")
        finally:
            ms = round((time.monotonic() - started) * 1000)
            count = None if findings is None else len(findings)
            self.audit.record(RunRecord(name, "end", count, ms))
        return None if findings is None else (start, findings)

    def _record(self, name: str, config_hash: str, findings: list[Finding]) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self.ran[name] = Ran(config_hash, now, findings)
        self._touch()
        self._write_status(name)

    async def _pair(
        self, link: helper.AudioLink, desired: Desired, hold: frozenset[str]
    ) -> Finding | None:
        name = link.name
        path = "audioLink.bond"
        counts = self.reverts[name].counts
        if link.bonded():
            counts.pop(path, None)
            return None
        ends, bonds, agent = link.ends, link.bonds, link.helper
        if ends is None or bonds is None or agent is None or desired.radio_name is None:
            return None
        if path in hold:
            return Finding(path, Reason.REVERTED, "missing", "present")
        companion = link.companion
        listed = companion.listed
        ended = companion.calls_ended
        turn = self.turns[name]
        connection = turn.connection

        def current() -> bool:
            action = ACTION.get()
            return (
                not self.stopping
                and not (action and action.cut)
                and self.devices.get(name) is desired
                and turn.connection == connection
                and companion.listed is listed
                and companion.calls_ended == ended
                and not companion.calls
            )

        def check() -> None:
            if not current() or link.helper is not agent or link.ends != ends:
                raise CommandFailed()

        apart = LinkState.DOWN, LinkState.UNBONDED
        if (
            listed is None
            or not await unless_cut(
                link.until(lambda: agent.moved.state in apart, LINK_WAIT)
            )
            or not current()
        ):
            return None
        try:
            await self._write(pairing.require_unlocked, name)
            check()
        except pairing.Locked:
            return Finding(path, Reason.LOCKED)
        except (CommandFailed, ValueError, OSError):
            return Finding(path, Reason.COMMAND_FAILED)
        self.audit.record(PairingRecord(name, "started"))
        counts[path] = counts.get(path, 0) + 1
        try:
            try:
                server = await self._start_server(name, check)
                await self._write(pairing.require_unlocked, name)
                if await self._write(pairing.reread, name, bonds.address) != bonds:
                    raise CommandFailed()
                session = pairing.Session(
                    link, agent, ends, bonds, desired.radio_name, server.call, current
                )
                try:
                    result = await session.run()
                finally:
                    if current():
                        await self._write(self.home, name)
            finally:
                await self._confirm_stop(name)
            now = await self._write(pairing.reread, name, bonds.address)
            if not current() or link.helper is not agent:
                raise CommandFailed()
            link.bonds = now
            if result == "confirmed":
                if not link.bonded():
                    self.audit.record(PairingRecord(name, "failed"))
                    return None
                counts.pop(path, None)
                self.audit.record(PairingRecord(name, "bonded"))
            else:
                self.audit.record(PairingRecord(name, result))
            return None
        except pairing.Locked:
            self.audit.record(PairingRecord(name, "refused"))
            return Finding(path, Reason.LOCKED)
        except pairing.UnknownScreen as e:
            self.audit.record(PairingRecord(name, "unknown screen"))
            return Finding(
                path,
                Reason.UNKNOWN_SCREEN,
                detail=f"expected {e}",
            )
        except TimeoutError:
            self.audit.record(PairingRecord(name, "timeout"))
        except (CommandFailed, ValueError, OSError):
            self.audit.record(PairingRecord(name, "failed"))
        return Finding(path, Reason.COMMAND_FAILED)

    async def _cuttable_run(self, name: str) -> tuple[str, list[Finding]] | None:
        turn = self.turns[name]
        assert turn.action is not None
        with turn.acting(turn.action):
            ran = await self._run_once(name)
            with until_cut():
                return ran

    async def _run_once(self, name: str) -> tuple[str, list[Finding]] | None:
        if name not in self.devices:
            return None
        config_hash = self.config_hash
        connection = self.turns[name].connection
        try:
            await self._write(self.boot, name)
            await self._confirm_stop(name)
            desired = self.devices.get(name)
            if desired is None:
                return None
            config_hash = self.config_hash
            reverts = self.reverts.setdefault(name, Reverts())
            hold = frozenset() if name in self.forced else reverts.held()
            self.forced.discard(name)
            self.turns[name].version += 1
            WITHOUT_CALLS.set(self._without_calls(name))
            outcome = await self._write(self.run, name, desired, hold)
        except PhoneGone as e:
            outcome = Outcome([e.finding], observed=False)
        except (CommandFailed, ValueError, OSError) as e:
            failed = e.findings if isinstance(e, RunFailed) else []
            outcome = Outcome(
                [Finding("", Reason.COMMAND_FAILED, detail=str(e)), *failed],
                observed=False,
            )
        findings = outcome.findings
        link = self.audio_links.get(name)
        if link is not None and connection == self.turns[name].connection:
            if outcome.observed:
                link.bonds = outcome.bonds
            if outcome.observed and self.devices.get(name) is desired:
                failure = await self._pair(link, desired, hold)
                seen = link.bonds
                if (
                    failure is not None
                    and seen is None
                    and outcome.bonds is not None
                    and self.devices.get(name) is desired
                    and self.turns[name].connection == connection
                ):
                    with contextlib.suppress(CommandFailed, ValueError, OSError):
                        seen = await self._write(
                            pairing.reread, name, outcome.bonds.address
                        )
                findings = findings + bond.findings(seen, link.ends)
                if failure is not None:
                    findings = [f for f in findings if f.path != failure.path] + [
                        failure
                    ]
        reverts = self.reverts.setdefault(name, Reverts())
        reverts.update(outcome)
        log(f"{name}: run ended with {len(findings)} finding(s)")
        if any(f.path == "panel" for f in findings):
            self.panel_failed.add(name)
        else:
            self.panel_failed.discard(name)
        return config_hash, findings

    def _without_calls(self, name: str) -> Guard:
        loop = asyncio.get_running_loop()
        installs = self.installs[name]

        async def listed() -> Companion | None:
            asked, companion = None, self.companions.get(name)
            while companion is not None and companion is not asked:
                listed = asyncio.wait_for(companion.knows_calls.wait(), LIST_WAIT)
                with contextlib.suppress(TimeoutError):
                    await unless_cut(listed)
                asked, companion = companion, self.companions.get(name)
            return companion

        async def starts(asked: Companion | None) -> bool | None:
            companion = self.companions.get(name)
            if companion is not asked:
                return None
            return not (companion and companion.has_a_call) and installs.start()

        def asks[T](answer: Coroutine[Any, Any, T]) -> T:
            return asyncio.run_coroutine_threadsafe(answer, loop).result()

        @contextlib.contextmanager
        def without_calls(in_call: Callable[[], bool]) -> Generator[None]:
            started = None
            while started is None:
                asked = asks(listed())
                if in_call():
                    raise CommandFailed(IN_CALL)
                started = asks(starts(asked))
            if not started:
                raise CommandFailed(IN_CALL)
            try:
                yield
            finally:
                loop.call_soon_threadsafe(installs.stop)

        return without_calls

    def _write_status(self, name: str) -> None:
        ran = self.ran[name]
        health = [
            finding
            for adapter, spec in sorted(self.adapters.items())
            if spec.device == name
            for finding in self.health.get(adapter, [])
        ]
        status: dict[str, object] = {
            "configHash": ran.config_hash,
            "time": ran.time,
            "findings": [asdict(f) for f in ran.findings + health],
        }
        reverts = self.reverts.get(name)
        if reverts and reverts.counts:
            status["reverts"] = dict(sorted(reverts.counts.items()))
        companion = self.companions.get(name)
        if companion and any(companion.feed.dropped.values()):
            status["dropped"] = dict(companion.feed.dropped)
        if self.config_error:
            status["configError"] = self.config_error
        unavailable = self.audit.unavailable()
        if unavailable is not None:
            status["audit"] = "unavailable"
            status["auditError"] = unavailable
        write_status(self.state / name, status)

    async def follow_audit(self) -> None:
        while True:
            turned = self.audit.turned()
            self._refresh_status()
            await asyncio.wrap_future(turned)

    async def settle(self) -> None:
        while self.tasks:
            await asyncio.gather(*self.tasks)
            await asyncio.sleep(0)


def _result(outcome: Done | Failed | Unknown) -> str:
    match outcome:
        case Done():
            return "done"
        case Failed(reason):
            return f"failed: {reason}"
        case Unknown():
            return "unknown"


def notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.sendto(message.encode(), address)


async def _wait_for(path: Path, server: asyncio.subprocess.Process) -> None:
    for _ in range(100):
        if path.exists():
            return
        if server.returncode is not None:
            break
        await asyncio.sleep(0.1)
    raise RuntimeError(f"adb server did not open {path}")


def admit(path: Path, group: str) -> None:
    try:
        shutil.chown(path, group=group)
    except LookupError:
        raise ConfigError(f"this host has no group {group!r}") from None
    path.chmod(0o660)


def adb_server_environment(
    environ: Mapping[str, str] = os.environ,
) -> dict[str, str]:
    environment = dict(environ)
    directory = environ.get("CREDENTIALS_DIRECTORY")
    if directory is not None and Path(directory, ADB_KEY).is_file():
        environment["ADB_VENDOR_KEYS"] = str(Path(directory, ADB_KEY))
    return environment


def open_audit(state: Path) -> Audit:
    ledger = Ledger(state / "audit")
    key = credential.read(HASH_KEY)
    if key is None:
        log("audit: no hash key, so a hash matches only records since this start")
    secret = secrets.token_bytes(32) if key is None else key.encode()
    return Audit(secret, [Journal().send], ledger.last(), log=log, ledger=ledger)


async def serve(config: Path, interval: int, adapters_group: str | None) -> int:
    runtime = Path(os.environ["RUNTIME_DIRECTORY"])
    state = Path(os.environ["STATE_DIRECTORY"])
    owner = Owner(config, state, audit=open_audit(state))
    SCOPE.set(Scope(owner.audit))
    if not owner.load():
        return 1
    adapters = await listen(owner, runtime / "owner.sock")
    if adapters_group is not None:
        admit(runtime / "owner.sock", adapters_group)
    clients = await listen(owner, runtime / "client.sock", ClientConnection)
    if owner.gateway is not None:
        admit(runtime / "client.sock", owner.gateway)
    helpers = await helper.listen(owner, runtime / "audio.sock")
    adb_dir = runtime / "adb"
    adb_dir.mkdir(mode=0o700, exist_ok=True)
    adb_socket = adb_dir / "adb.sock"
    adb_socket.unlink(missing_ok=True)
    spec = f"localfilesystem:{adb_socket}"
    os.environ["ADB_SERVER_SOCKET"] = spec
    # adb's own USB scan opens a phone on the kernel event, before udev sets its group.
    os.environ["ADB_LIBUSB"] = "1"
    server = await asyncio.create_subprocess_exec(
        "adb", "-L", spec, "server", "nodaemon", env=adb_server_environment()
    )
    tracker: asyncio.subprocess.Process | None = None
    try:
        await _wait_for(adb_socket, server)
        tracker = await asyncio.create_subprocess_exec(
            "adb", "track-devices", stdout=asyncio.subprocess.PIPE
        )
        assert tracker.stdout is not None
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, stop.set)
        loop.add_signal_handler(signal.SIGINT, stop.set)

        def reload() -> None:
            owner.load()
            owner.request_all("reload")

        loop.add_signal_handler(signal.SIGHUP, reload)

        async def track(stream: asyncio.StreamReader) -> None:
            async for states in read_frames(stream):
                first = owner.ready is None
                owner.on_devices(states)
                if first:
                    notify("READY=1")

        async def tick() -> None:
            while True:
                await asyncio.sleep(interval)
                owner.request_all("interval")

        async def panels() -> None:
            while True:
                await asyncio.sleep(PANEL_CHECK)
                await owner.check_panels()

        async def folds() -> None:
            while True:
                await asyncio.sleep(FOLD_CHECK)
                owner.audit.flush(FOLDED - FOLD_CHECK)
                await asyncio.to_thread(owner.audit.expire)

        waits = {
            asyncio.create_task(stop.wait()): "stopped",
            asyncio.create_task(track(tracker.stdout)): "adb track-devices ended",
            asyncio.create_task(server.wait()): "adb server exited",
            asyncio.create_task(tick()): "",
            asyncio.create_task(panels()): "",
            asyncio.create_task(folds()): "",
            asyncio.create_task(owner.follow_audit()): "",
        }
        done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await owner.stop()
        reason = waits[done.pop()]
        notify("STOPPING=1")
        if reason != "stopped":
            log(reason)
            return 1
        return 0
    finally:
        adapters.close()
        clients.close()
        helpers.close()
        for process in (tracker, server):
            if process is not None and process.returncode is None:
                process.terminate()
                await process.wait()
