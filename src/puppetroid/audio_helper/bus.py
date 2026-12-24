import asyncio
import contextlib
import os
import re
from typing import Any

from dbus_fast import BusType, Message, MessageFlag, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusObjectPath, DBusStr, DBusUInt32
from dbus_fast.errors import DBusError
from dbus_fast.service import ServiceInterface, dbus_method

from ..adapter.stderr import log
from .errors import Broken, Busy, Refused
from .link import Link, Pcm, Phone, Side
from .samples import Pipe

DBUS, BLUEZ, ALSA = "org.freedesktop.DBus", "org.bluez", "org.bluealsa"
PROPERTIES, OBJECTS = f"{DBUS}.Properties", f"{DBUS}.ObjectManager"
ADAPTER, DEVICE = f"{BLUEZ}.Adapter1", f"{BLUEZ}.Device1"
AGENTS, AGENT = f"{BLUEZ}.AgentManager1", f"{BLUEZ}.Agent1"
PCM, RFCOMM = f"{ALSA}.PCM1", f"{ALSA}.RFCOMM1"
SERVICES = {BLUEZ: "BlueZ", ALSA: "BlueALSA"}
ROOTS = {BLUEZ: "/", ALSA: "/org/bluealsa"}
PINGED = {BLUEZ: ("/org/bluez", AGENTS), ALSA: ("/org/bluealsa", f"{ALSA}.Manager1")}
AGENT_PATH = "/puppetroid/agent"
AUDIO_GATEWAY = "0000111f-0000-1000-8000-00805f9b34fb"
WATCHED = {ADAPTER, DEVICE, PCM}
ANSWER = 5
START = 10
PING = 3
APPEAR = 0.2
BUSY = {"br-connection-busy", f"{BLUEZ}.Error.Busy"}

type Properties = dict[str, Any]


def reason(error: DBusError) -> str:
    known = re.fullmatch(r"br-connection-[a-z-]+", error.text)
    return error.text if known else error.type


def subject(interface: str, body: tuple[object, ...]) -> object:
    if interface != PROPERTIES:
        return interface
    return body[1] if len(body) > 1 else body[0]


def _close_pipes(asked: asyncio.Task[Message]) -> None:
    if not asked.cancelled() and asked.exception() is None:
        for pipe in asked.result().unix_fds:
            os.close(pipe)


class Agent(ServiceInterface):
    def __init__(self, link: Link):
        super().__init__(AGENT)
        self.link = link

    @dbus_method()
    async def RequestConfirmation(
        self, device: DBusObjectPath, passkey: DBusUInt32
    ) -> None:
        if not await self.link.confirm(device, f"{passkey:06}"):
            raise DBusError(f"{BLUEZ}.Error.Rejected", "refused")

    @dbus_method()
    def AuthorizeService(self, device: DBusObjectPath, uuid: DBusStr) -> None:
        # BlueALSA serves one channel of a phone, and Android leaves its own one when the host opens another.
        log("a connection was refused: only the host opens one")
        raise DBusError(f"{BLUEZ}.Error.Rejected", "refused")

    @dbus_method()
    def RequestAuthorization(self, device: DBusObjectPath) -> None:
        raise DBusError(f"{BLUEZ}.Error.Rejected", "refused")

    @dbus_method()
    def Cancel(self) -> None:
        self.link.cancelled()

    @dbus_method()
    def Release(self) -> None:
        pass


class Bus:
    def __init__(self, bus: MessageBus):
        self.bus = bus
        self.owners: dict[str, str] = {}
        self.objects: dict[tuple[str, str], Properties] = {}
        self.adapter = ""
        self.powered = False
        self.turning: asyncio.Task[None] | None = None
        self.link: Link | None = None
        self.broken: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.broken.add_done_callback(lambda broken: broken.exception())
        bus.add_message_handler(self._receive)

    @classmethod
    async def system(cls) -> "Bus":
        return cls(
            await MessageBus(bus_type=BusType.SYSTEM, negotiate_unix_fd=True).connect()
        )

    async def meet(self) -> None:
        await self._find(BLUEZ)

    def adapters(self) -> list[str]:
        return sorted(path for path, kind in self.objects if kind == ADAPTER)

    async def arrive(self) -> None:
        while not self.adapters():
            await self._listen(APPEAR)

    async def quiet(self) -> None:
        self.adapter = self.adapters()[0]
        for name in ("Powered", "Pairable"):
            await self._clear(name)

    async def _clear(self, name: str) -> None:
        # BlueZ refuses a change while an earlier one, of a helper that died, is under way.
        while True:
            try:
                return await self._set(name, "b", False)
            except Refused:
                await asyncio.sleep(APPEAR)

    async def appear(self) -> None:
        await self._find(ALSA)

    async def has(self, service: str) -> bool:
        return await self._call(
            DBUS, "/org/freedesktop/DBus", DBUS, "NameHasOwner", "s", service
        )

    async def _find(self, service: str) -> None:
        for kind in (OBJECTS, PROPERTIES):
            await self._match(f"sender='{service}',interface='{kind}'")
        await self._match(f"sender='{DBUS}',member='NameOwnerChanged',arg0='{service}'")
        while not await self.has(service):
            await asyncio.sleep(APPEAR)
        self.owners[service] = await self._call(
            DBUS, "/org/freedesktop/DBus", DBUS, "GetNameOwner", "s", service
        )
        found = await self._call(service, ROOTS[service], OBJECTS, "GetManagedObjects")
        for path, interfaces in found.items():
            self._added(path, interfaces)

    @property
    def host(self) -> str:
        return self.objects[self.adapter, ADAPTER]["Address"]

    async def serve(self, link: Link) -> None:
        for (path, kind), known in self.objects.items():
            if kind == DEVICE and self._ours(known) and known["Bonded"]:
                link.found(Phone(path, known["Address"]))
        self.link = link
        for path, kind in self.objects:
            self._tell(path, kind)
        self.bus.export(AGENT_PATH, Agent(link))
        for member, signature, body in (
            ("RegisterAgent", "os", (AGENT_PATH, "DisplayYesNo")),
            ("RequestDefaultAgent", "o", (AGENT_PATH,)),
        ):
            await self._call(BLUEZ, "/org/bluez", AGENTS, member, signature, *body)

    async def watch(self) -> None:
        while True:
            for service, (path, interface) in PINGED.items():
                with contextlib.suppress(Refused):
                    await self._call(
                        service, path, PROPERTIES, "GetAll", "s", interface
                    )
            await self._listen(PING)

    async def _listen(self, seconds: float) -> None:
        done, _ = await asyncio.wait({self.broken}, timeout=seconds)
        if done:
            self.broken.result()

    async def power(self, on: bool) -> None:
        # BlueZ refuses a change of the power while an earlier one is under way.
        self.turning = asyncio.create_task(self._turn(self.turning, on))
        await asyncio.shield(self.turning)

    async def _turn(self, before: asyncio.Task[None] | None, on: bool) -> None:
        if before is not None:
            with contextlib.suppress(Broken, Refused):
                await before
        if not on:
            self.powered = False
        if self.objects[self.adapter, ADAPTER]["Powered"] is not on:
            await self._set("Powered", "b", on, timeout=START)
        self.powered = on

    async def present(self) -> None:
        try:
            await self._call(
                BLUEZ, self.adapter, PROPERTIES, "Get", "ss", ADAPTER, "Address"
            )
        except Refused:
            raise Broken("the bluetooth controller went away") from None

    async def forget(self, phone: Phone) -> None:
        await self._call(BLUEZ, self.adapter, ADAPTER, "RemoveDevice", "o", phone.path)

    async def open_window(self, seconds: int) -> None:
        await self._set_timers(seconds)
        await self._set("Pairable", "b", True)
        await self._set("Discoverable", "b", True)
        # BlueZ restarts the timers of an earlier window only when they are set while the window is open.
        await self._set_timers(seconds)

    async def _set_timers(self, seconds: int) -> None:
        await self._set("PairableTimeout", "u", seconds)
        await self._set("DiscoverableTimeout", "u", seconds)

    async def close_window(self) -> None:
        await self._set("Pairable", "b", False)
        # BlueZ refuses to set Discoverable while the radio is off, which has ended it already.
        if self.objects[self.adapter, ADAPTER]["Discoverable"]:
            await self._set("Discoverable", "b", False)

    async def connect(self, phone: Phone) -> None:
        await self._call(
            BLUEZ,
            phone.path,
            DEVICE,
            "ConnectProfile",
            "s",
            AUDIO_GATEWAY,
            timeout=None,
        )

    async def answered(self, phone: Phone) -> bool:
        path = f"/org/bluealsa{phone.path.removeprefix('/org/bluez')}/rfcomm"
        features = await self._call(
            ALSA, path, PROPERTIES, "Get", "ss", RFCOMM, "Features"
        )
        return bool(features.value)

    async def open(self, pcm: Pcm) -> Pipe:
        asking = asyncio.create_task(self._ask(ALSA, pcm.path, PCM, "Open"))
        try:
            reply = await asyncio.shield(asking)
        except asyncio.CancelledError:
            asking.add_done_callback(_close_pipes)
            raise
        samples, control = (reply.unix_fds[index] for index in reply.body)
        return Pipe(samples, control)

    async def _set(
        self, name: str, signature: str, value: object, timeout: float = ANSWER
    ) -> None:
        change = "ssv", ADAPTER, name, Variant(signature, value)
        # BlueZ refuses a change while an earlier one is under way, its own ones among them.
        try:
            async with asyncio.timeout(START):
                while True:
                    try:
                        await self._call(
                            BLUEZ,
                            self.adapter,
                            PROPERTIES,
                            "Set",
                            *change,
                            timeout=timeout,
                        )
                        break
                    except Busy:
                        await asyncio.sleep(APPEAR)
        except TimeoutError:
            raise Broken(f"BlueZ does not let {name} change") from None
        self.objects[self.adapter, ADAPTER][name] = value

    async def _match(self, rule: str) -> None:
        await self._call(
            DBUS,
            "/org/freedesktop/DBus",
            DBUS,
            "AddMatch",
            "s",
            f"type='signal',{rule}",
        )

    async def _call(self, *call: Any, timeout: float | None = ANSWER) -> Any:
        reply = await self._ask(*call, timeout=timeout)
        return reply.body[0] if reply.body else None

    async def _ask(
        self,
        service: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        *body: object,
        timeout: float | None = ANSWER,
    ) -> Message:
        message = Message(
            destination=service,
            path=path,
            interface=interface,
            member=member,
            flags=MessageFlag.NO_AUTOSTART,
            signature=signature,
            body=list(body),
        )
        named = SERVICES.get(service, "the bus")
        try:
            async with asyncio.timeout(timeout):
                reply = await self.bus.call(message)
        except TimeoutError:
            of = subject(interface, body)
            raise Broken(f"{named} does not answer {member} of {of}") from None
        if reply is None:
            raise Broken("the bus closed the connection")
        if reply.message_type is MessageType.ERROR:
            text = str(reply.body[0]) if reply.body else ""
            why = reason(DBusError(reply.error_name or "unknown", text))
            kind = Busy if why in BUSY else Refused
            raise kind(f"{named} refused {member}: {why}")
        return reply

    def _break(self, why: str) -> None:
        if not self.broken.done():
            self.broken.set_exception(Broken(why))

    def _receive(self, message: Message) -> None:
        if message.message_type is not MessageType.SIGNAL:
            return
        try:
            self._heard(message)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            self._break(f"a signal was not understood: {type(e).__name__}")

    def _heard(self, message: Message) -> None:
        if message.member == "NameOwnerChanged" and message.sender == DBUS:
            service, before, _ = message.body
            if service in SERVICES and before:
                self._break(f"{SERVICES[service]} went away")
            return
        if message.sender not in self.owners.values():
            return
        match message.member, message.body:
            case "InterfacesAdded", [path, interfaces]:
                self._added(path, interfaces)
            case "InterfacesRemoved", [path, interfaces]:
                for kind in interfaces:
                    self._removed(path, kind)
            case "PropertiesChanged", [kind, changed, _] if (
                message.path,
                kind,
            ) in self.objects:
                self._changed(message.path or "", kind, changed)
                powered = changed.get("Powered")
                if (
                    message.path == self.adapter
                    and powered
                    and not powered.value
                    and self.powered
                ):
                    self._break("the bluetooth controller was turned off")

    def _added(self, path: str, interfaces: dict[str, dict[str, Variant]]) -> None:
        for kind in interfaces.keys() & WATCHED:
            self.objects[path, kind] = {}
            self._changed(path, kind, interfaces[kind])

    def _changed(self, path: str, kind: str, changed: dict[str, Variant]) -> None:
        self.objects[path, kind] |= {name: v.value for name, v in changed.items()}
        self._tell(path, kind)

    def _ours(self, device: Properties) -> bool:
        return device["Adapter"] == self.adapter

    def _removed(self, path: str, kind: str) -> None:
        known = self.objects.pop((path, kind), None)
        if known is None or self.link is None:
            return
        if kind == PCM:
            self.link.lost(path)
        elif kind == DEVICE and self._ours(known):
            self.link.unbonded(path)
            self.link.disconnected(path)
        elif path == self.adapter:
            self._break("the bluetooth controller went away")

    def _tell(self, path: str, kind: str) -> None:
        if self.link is None:
            return
        known = self.objects[path, kind]
        if kind == PCM and known["Transport"] == "HFP-HF":
            self.link.saw(
                Pcm(
                    path,
                    known["Device"],
                    Side(known["Mode"]),
                    known["Sampling"] or None,
                    known["Running"],
                )
            )
        elif kind == DEVICE and self._ours(known):
            if known["Bonded"]:
                self.link.bonded(Phone(path, known["Address"]))
            else:
                self.link.unbonded(path)
            if known["Connected"]:
                self.link.connected(path)
            else:
                self.link.disconnected(path)
