import asyncio
import hashlib
import json
import os
import signal
import socket
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path

from .adb import connect
from .companion import Companion, Opener, open_companion
from .config import Adapter, ConfigError, parse_config
from .model import Desired, Finding, Reason, paths
from .reconcile import CommandFailed, Outcome, RunFailed, read_panel, reconcile_run
from .socket import listen

type Run = Callable[[str, Desired, frozenset[str]], Outcome]
type PanelCheck = Callable[[str], bool]

LIMIT = 3
UNCOUNTED = frozenset({"panel"})
SCHEDULED = frozenset({"interval", "panel"})

PANEL_CHECK = 10


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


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


class Turn(StrEnum):
    IDLE = "idle"
    RECONCILING = "reconciling"


@dataclass
class DeviceTurn:
    state: Turn = Turn.IDLE
    again: bool = False

    def request(self) -> bool:
        if self.state is Turn.IDLE:
            self.state = Turn.RECONCILING
            return True
        self.again = True
        return False

    def finish(self) -> bool:
        if self.again:
            self.again = False
            return True
        self.state = Turn.IDLE
        return False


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
    phone.wait_booted()
    return reconcile_run(phone, desired, hold)


def panel_lit(name: str) -> bool:
    phone = connect(name)
    return not isinstance(phone, Finding) and read_panel(phone) == "on"


def write_status(directory: Path, status: dict[str, object]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / ".status.json.tmp"
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(directory / "status.json")


class Owner:
    def __init__(
        self,
        config: Path,
        state: Path,
        run: Run = run_device,
        panel_lit: PanelCheck = panel_lit,
        open_link: Opener = open_companion,
    ):
        self.config = config
        self.state = state
        self.run = run
        self.panel_lit = panel_lit
        self.open_link = open_link
        self.panel_failed: set[str] = set()
        self.reverts: dict[str, Reverts] = {}
        self.forced: set[str] = set()
        self.devices: dict[str, Desired] = {}
        self.adapters: dict[str, Adapter] = {}
        self.companions: dict[str, Companion] = {}
        self.links: dict[str, asyncio.Task[None]] = {}
        self.connected: set[str] = set()
        self.ran: dict[str, Ran] = {}
        self.health: dict[str, list[Finding]] = {}
        self.changed = asyncio.Event()
        self.config_hash = ""
        self.config_error: str | None = None
        self.turns: dict[str, DeviceTurn] = {}
        self.ready: set[str] | None = None
        self.tasks: set[asyncio.Task[None]] = set()

    def load(self) -> bool:
        try:
            data = self.config.read_bytes()
            config = parse_config(json.loads(data))
        except (OSError, ValueError, ConfigError) as e:
            self.config_error = f"{self.config}: {e}"
            log(f"keeping the last config: {self.config_error}")
            return False
        self.devices = config.devices
        self.adapters = config.adapters
        self.config_hash = hashlib.sha256(data).hexdigest()
        self.config_error = None
        self.reverts.clear()
        self.companions = {
            name: self.companions.get(name)
            or Companion(name, log, partial(self._status_changed, name))
            for name, desired in self.devices.items()
            if desired.notifications
        }
        for name, companion in self.companions.items():
            companion.feed.readers = {
                adapter: spec.requires.notifications
                for adapter, spec in self.adapters.items()
                if spec.device == name
            }
        self._sync_links()
        self._touch()
        return True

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
        if self.turns.setdefault(name, DeviceTurn()).request():
            task = asyncio.create_task(self._runs(name))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    def request_all(self, cause: str) -> None:
        for name in self.devices:
            self.request(name, cause)

    def on_devices(self, states: dict[str, str]) -> None:
        ready = {serial for serial, state in states.items() if state == "device"}
        names = {
            os.environ.get(f"PUPPETROID_SERIAL_{name.upper()}", ""): name
            for name in self.devices
        }
        new = ready if self.ready is None else ready - self.ready
        self.connected = {names[serial] for serial in ready & names.keys()}
        unmanaged = len(new - names.keys())
        if unmanaged:
            log(f"{unmanaged} connected phone(s) match no declared device")
        if self.ready is None:
            self.request_all("start")
        else:
            for serial in new & names.keys():
                self.request(names[serial], "connected")
        self.ready = ready
        self._sync_links()
        self._touch()

    async def check_panels(self) -> None:
        for name, desired in self.devices.items():
            turn = self.turns.get(name)
            if (
                desired.panel != "off"
                or name in self.panel_failed
                or (turn and turn.state is Turn.RECONCILING)
            ):
                continue
            try:
                lit = await asyncio.to_thread(self.panel_lit, name)
            except (CommandFailed, ValueError, OSError):
                continue
            if lit:
                self.request(name, "panel")

    async def _runs(self, name: str) -> None:
        while True:
            desired = self.devices.get(name)
            reverts = self.reverts.setdefault(name, Reverts())
            hold = frozenset() if name in self.forced else reverts.held()
            self.forced.discard(name)
            if desired is not None:
                config_hash = self.config_hash
                findings = await asyncio.to_thread(self._run_once, name, desired, hold)
                time = datetime.now(UTC).isoformat(timespec="seconds")
                self.ran[name] = Ran(config_hash, time, findings)
                self._write_status(name)
                self._touch()
            if not self.turns[name].finish():
                return

    def _run_once(
        self, name: str, desired: Desired, hold: frozenset[str]
    ) -> list[Finding]:
        try:
            outcome = self.run(name, desired, hold)
        except (CommandFailed, ValueError, OSError) as e:
            failed = e.findings if isinstance(e, RunFailed) else []
            outcome = Outcome(
                [Finding("", Reason.COMMAND_FAILED, detail=str(e)), *failed],
                observed=False,
            )
        findings = outcome.findings
        reverts = self.reverts.setdefault(name, Reverts())
        reverts.update(outcome)
        log(f"{name}: run ended with {len(findings)} finding(s)")
        if any(f.path == "panel" for f in findings):
            self.panel_failed.add(name)
        else:
            self.panel_failed.discard(name)
        return findings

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
        write_status(self.state / name, status)

    async def settle(self) -> None:
        while self.tasks:
            await asyncio.gather(*self.tasks)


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


async def serve(config: Path, interval: int) -> int:
    runtime = Path(os.environ["RUNTIME_DIRECTORY"])
    owner = Owner(config, Path(os.environ["STATE_DIRECTORY"]))
    if not owner.load():
        return 1
    adapters = await listen(owner, runtime / "owner.sock")
    adb_dir = runtime / "adb"
    adb_dir.mkdir(mode=0o700, exist_ok=True)
    adb_socket = adb_dir / "adb.sock"
    adb_socket.unlink(missing_ok=True)
    spec = f"localfilesystem:{adb_socket}"
    os.environ["ADB_SERVER_SOCKET"] = spec
    # adb's own USB scan opens a phone on the kernel event, before udev sets its group.
    os.environ["ADB_LIBUSB"] = "1"
    server = await asyncio.create_subprocess_exec(
        "adb", "-L", spec, "server", "nodaemon"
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

        waits = {
            asyncio.create_task(stop.wait()): "stopped",
            asyncio.create_task(track(tracker.stdout)): "adb track-devices ended",
            asyncio.create_task(server.wait()): "adb server exited",
            asyncio.create_task(tick()): "",
            asyncio.create_task(panels()): "",
        }
        done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        reason = waits[done.pop()]
        notify("STOPPING=1")
        if reason != "stopped":
            log(reason)
            return 1
        return 0
    finally:
        adapters.close()
        for process in (tracker, server):
            if process is not None and process.returncode is None:
                process.terminate()
                await process.wait()
