import asyncio
import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from . import socket
from .adapter.frames import Audio, Frame, Start, Stop, Tell
from .adapter.stderr import log
from .audio import End
from .audit import AudioLinkRecord, AudioRecord, Audit, PairingRecord
from .bond import Bonds
from .config import ConfigError
from .peer import ROOT, Lookup, Peers, uid_of
from .tell import (
    ADDRESS,
    PASSKEY,
    Asked,
    CancelPairing,
    Confirm,
    Ends,
    LinkState,
    Moved,
    Pair,
    Refuse,
    Removed,
    Want,
    from_helper,
    tell,
)

if TYPE_CHECKING:
    from .companion import Companion
    from .owner import Owner

REPEAT = 3
READY = (LinkState.IDLE, LinkState.CARRYING)


def resolve_helpers(
    audio_links: Mapping[str, str], peers: Peers, uid_of: Lookup = uid_of
) -> dict[str, int]:
    helpers: dict[str, int] = {}
    for device, user in sorted(audio_links.items()):
        where = f"devices.{device}.audioLink"
        try:
            uid = uid_of(user)
        except KeyError:
            raise ConfigError(f"{where}: this host has no user {user!r}") from None
        if uid in (ROOT, peers.own) or peers.identify(uid) is not None:
            raise ConfigError(
                f"{where}: {user!r} is root, the owner or an adapter's user, "
                "and the helper runs as a user of its own"
            )
        if uid in helpers.values():
            raise ConfigError(f"{where}: another device's helper runs as {user!r}")
        helpers[device] = uid
    return helpers


@dataclass
class Stream:
    rate: int
    call: str | None
    started: float = field(default_factory=monotonic)
    size: int = 0


@dataclass(eq=False)
class Helper:
    end: End
    moved: Moved
    ends: Ends | None = None
    passkey: str | None = None


class AudioLink:
    def __init__(self, companion: "Companion", audit: Audit):
        self.companion = companion
        self.name = companion.name
        self.stream: Stream | None = None
        self.audit = audit
        self.wanted = Want.DOWN
        self.ready = False
        self.helper: Helper | None = None
        self._bonds: Bonds | None = None
        self.again: asyncio.TimerHandle | None = None
        self.changed = asyncio.Event()

    @property
    def ends(self) -> Ends | None:
        return self.helper.ends if self.helper is not None else None

    @property
    def bonds(self) -> Bonds | None:
        return self._bonds

    @bonds.setter
    def bonds(self, bonds: Bonds | None) -> None:
        self._bonds = bonds
        self.companion.refresh_link()

    def bonded(self) -> bool:
        ends = self.ends
        return self.bonds is not None and ends is not None and self.bonds.matches(ends)

    def may_come_up(self) -> bool:
        return self.bonded() or (self.bonds is not None and self.ends is None)

    def plug(self, end: End) -> None:
        self.audit.record(AudioLinkRecord(self.name, "connected"))
        self.helper = Helper(end, Moved(LinkState.STARTING))
        end.send(tell(Want.DOWN))
        self.companion.refresh_link()

    def unplug(self) -> None:
        self.stop()
        self.audit.record(AudioLinkRecord(self.name, "closed"))
        self.helper = None
        self.companion.refresh_link()

    def audio(self, frame: Frame) -> None:
        match frame:
            case Start(rate):
                call = self.companion.audio_call()
                self.stream = Stream(rate, call)
                self.audit.record(AudioRecord(self.name, "start", call, rate, 0, 0, 0))
            case Audio(samples) if self.stream is not None:
                self.stream.size += len(samples)
                if self.stream.call is None:
                    self.stream.call = self.companion.audio_call()
            case Stop():
                self.stop()

    def stop(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            ms = round((monotonic() - stream.started) * 1000)
            self.audit.record(
                AudioRecord(
                    self.name,
                    "stop",
                    stream.call,
                    stream.rate,
                    ms,
                    stream.size,
                    stream.size,
                )
            )

    async def until(self, holds: Callable[[], bool], seconds: float) -> bool:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                while not holds():
                    await self.changed.wait()
        return holds()

    def _change(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    def want(self, wanted: Want, why: str | None = None) -> None:
        if self.wanted is wanted and (wanted is Want.DOWN or self.again is not None):
            return
        if self.wanted is not wanted:
            self.wanted = wanted
            self.ready = False
            self.audit.record(AudioLinkRecord(self.name, wanted.value, why))
            self._change()
        if self.again is not None:
            self.again.cancel()
            self.again = None
        if self.helper is None:
            return
        self.helper.end.send(tell(wanted))
        if wanted is Want.UP:
            loop = asyncio.get_running_loop()
            self.again = loop.call_later(REPEAT, self._repeat)

    def _repeat(self) -> None:
        self.again = None
        self.companion.refresh_link()

    def ask(self, message: Pair | CancelPairing | Confirm | Refuse) -> bool:
        if self.helper is None:
            return False
        self.helper.end.send(tell(message))
        return True

    def told(self, said: Tell) -> None:
        if self.helper is None:
            return
        match from_helper(said):
            case Moved(state, why) as moved:
                if why and (ADDRESS.search(why.upper()) or PASSKEY.search(why)):
                    why = None
                ready = state in READY
                if ready != (self.helper.moved.state in READY):
                    event = "ready" if ready else "lost"
                    self.audit.record(
                        AudioLinkRecord(self.name, event, why or state.value)
                    )
                self.ready = self.wanted is Want.UP and ready
                self.helper.moved = moved
                self.helper.passkey = None
                because = "" if why is None else f": {why}"
                log(f"{self.name}: audio link is {state.value}{because}")
            case Ends() as ends:
                self.helper.ends = ends
            case Removed():
                self.audit.record(PairingRecord(self.name, "stranger removed"))
            case Asked(passkey):
                self.helper.passkey = passkey
        self.companion.refresh_link()
        self._change()


def _told(
    audio_link: AudioLink, received: Callable[[Frame], None], frame: Frame
) -> None:
    if isinstance(frame, Tell):
        audio_link.told(frame)
    else:
        received(frame)
        audio_link.audio(frame)


async def _serve(
    owner: "Owner", reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    uid = socket.peer_uid(writer.get_extra_info("socket"))
    wire = socket.Wire(writer)
    for name, companion in owner.companions.items():
        line = companion.line
        if line is None or owner.helpers.get(name) != uid:
            continue
        link = line.plug(wire)
        if link is not None:
            log(f"{name}: audio helper connected")
            audio_link = owner.audio_links[name]
            audio_link.plug(wire)
            told = partial(_told, audio_link, partial(line.received, link))
            lost = await socket.carried(reader, wire, told)
            line.unplug(link)
            audio_link.unplug()
            log(f"{name}: audio helper left: {lost or 'it closed the connection'}")
        break
    writer.close()


async def listen(owner: "Owner", path: Path) -> asyncio.Server:
    path.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(
        lambda reader, writer: _serve(owner, reader, writer), path
    )
    path.chmod(0o600)
    return server
