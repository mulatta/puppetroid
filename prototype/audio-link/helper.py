import asyncio
import fcntl
import json
import os
import socket
import sys
import time

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusObjectPath, DBusStr, DBusUInt32
from dbus_fast.errors import DBusError
from dbus_fast.service import ServiceInterface, dbus_method

from puppetroid.adapter import frames

BLUEZ, ALSA = "org.bluez", "org.bluealsa"
PROPS, OBJECTS = "org.freedesktop.DBus.Properties", "org.freedesktop.DBus.ObjectManager"
AG = "0000111f-0000-1000-8000-00805f9b34fb"
AGENT = "/puppetroid/agent"
TELL = 6
CHUNK_MS = int(os.environ.get("CHUNK_MS", "20"))


def log(*what):
    print(f"{time.monotonic():.4f}", *what, flush=True)


def notify(what):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.sendto(what.encode(), os.environ["NOTIFY_SOCKET"])


class Agent(ServiceInterface):
    def __init__(self, helper):
        super().__init__("org.bluez.Agent1")
        self.helper = helper

    @dbus_method()
    async def RequestConfirmation(self, device: DBusObjectPath, passkey: DBusUInt32):
        if not await self.helper.compare(device, f"{passkey:06}"):
            raise DBusError("org.bluez.Error.Rejected", "the passkeys differ")

    @dbus_method()
    def AuthorizeService(self, device: DBusObjectPath, uuid: DBusStr):
        if device != self.helper.device:
            raise DBusError("org.bluez.Error.Rejected", "not the phone")

    @dbus_method()
    def RequestAuthorization(self, device: DBusObjectPath):
        raise DBusError("org.bluez.Error.Rejected", "no passkey")

    @dbus_method()
    def Cancel(self):
        self.helper.cancelled()

    @dbus_method()
    def Release(self):
        pass


class Helper:
    def __init__(self):
        self.device = None
        self.verdict = None
        self.alsa = {}
        self.pcms = None
        self.wire = None
        self.carrying = False
        self.arrived = time.monotonic()
        self.changed = asyncio.Event()

    async def call(self, dest, path, iface, member, sig="", *body, timeout=30):
        reply = await asyncio.wait_for(
            self.bus.call(
                Message(
                    destination=dest,
                    path=path,
                    interface=iface,
                    member=member,
                    signature=sig,
                    body=list(body),
                )
            ),
            timeout,
        )
        if reply.message_type is MessageType.ERROR:
            raise DBusError(reply.error_name, str(reply.body))
        return reply

    async def set(self, path, iface, name, sig, value):
        await self.call(
            BLUEZ, path, PROPS, "Set", "ssv", iface, name, Variant(sig, value)
        )

    async def compare(self, device, passkey):
        if not self.open_window:
            self.tell({"refused": passkey})
            return False
        self.verdict = asyncio.get_running_loop().create_future()
        self.tell({"passkey": passkey, "device": device})
        try:
            yes = await asyncio.wait_for(self.verdict, 60)
        except TimeoutError:
            yes = False
        return yes

    def cancelled(self):
        self.tell({"pairing": "cancelled"})

    def tell(self, what):
        log("tell", json.dumps(what))
        data = json.dumps(what).encode()
        self.wire.write(frames.HEADER.pack(TELL, len(data)) + data)

    async def bluetooth(self):
        self.adapter = "/org/bluez/hci0"
        self.bus.export(AGENT, Agent(self))
        await self.call(
            BLUEZ,
            "/org/bluez",
            "org.bluez.AgentManager1",
            "RegisterAgent",
            "os",
            AGENT,
            "DisplayYesNo",
        )
        await self.call(
            BLUEZ,
            "/org/bluez",
            "org.bluez.AgentManager1",
            "RequestDefaultAgent",
            "o",
            AGENT,
        )
        found = (await self.call(BLUEZ, "/", OBJECTS, "GetManagedObjects")).body[0]
        for path, ifaces in found.items():
            if (
                ifaces.get("org.bluez.Device1", {})
                .get("Bonded", Variant("b", False))
                .value
            ):
                self.device = path
        await self.set(self.adapter, "org.bluez.Adapter1", "Powered", "b", True)
        await self.window(False)

    async def window(self, open):
        self.open_window = open
        if open:
            for name in ("PairableTimeout", "DiscoverableTimeout"):
                await self.call(
                    BLUEZ,
                    self.adapter,
                    PROPS,
                    "Set",
                    "ssv",
                    "org.bluez.Adapter1",
                    name,
                    Variant("u", int(os.environ.get("WINDOW", "20"))),
                )
        for name in ("Pairable", "Discoverable"):
            await self.set(self.adapter, "org.bluez.Adapter1", name, "b", open)
        log("window", open)

    async def device_call(self, member, *args):
        await self.call(
            BLUEZ,
            self.device,
            "org.bluez.Device1",
            member,
            "s" * len(args),
            *args,
            timeout=20,
        )

    async def connect(self):
        failed = 0
        while True:
            self.wake.clear()
            ready = bool(self.alsa) and all(p.get("Codec") for p in self.alsa.values())
            try:
                if not self.device:
                    pass
                elif not self.wanted:
                    if self.alsa:
                        await self.device_call("DisconnectProfile", AG)
                        log("profile let go")
                elif not self.alsa:
                    t = time.monotonic()
                    await self.device_call("ConnectProfile", AG)
                    log(f"connected in {time.monotonic() - t:.2f}")
                    failed = 0
                elif not ready and time.monotonic() - self.arrived > 15:
                    log("the handshake hangs")
                    await self.device_call("Disconnect")
            except (DBusError, TimeoutError) as e:
                failed += 1
                log("connect failed", failed, type(e).__name__, getattr(e, "text", ""))
                if failed % 3 == 0:
                    try:
                        await self.device_call("Disconnect")
                        log("dropped the device")
                    except (DBusError, TimeoutError) as e:
                        log("drop failed", getattr(e, "text", repr(e)))
            try:
                await asyncio.wait_for(self.wake.wait(), 2)
            except TimeoutError:
                pass

    async def ping(self):
        while True:
            for dest, path in ((BLUEZ, "/org/bluez"), (ALSA, "/org/bluealsa")):
                try:
                    await self.call(
                        dest,
                        path,
                        PROPS if dest == ALSA else "org.freedesktop.DBus.Properties",
                        "GetAll",
                        "s",
                        "org.bluealsa.Manager1"
                        if dest == ALSA
                        else "org.bluez.AgentManager1",
                        timeout=5,
                    )
                except TimeoutError:
                    log(dest, "does not answer")
                    os._exit(3)
                except DBusError as e:
                    if (
                        "NoReply" in e.type
                        or "Unknown" in e.type
                        and "Name" in e.type
                        or "NameHasNoOwner" in e.type
                    ):
                        log(dest, "gone", e.type)
                        os._exit(3)
            notify("WATCHDOG=1")
            await asyncio.sleep(3)

    async def ask(self, address, bondable):
        path = f"{self.adapter}/dev_{address.replace(':', '_')}"
        try:
            await self.call(BLUEZ, self.adapter, "org.bluez.Adapter1", "StartDiscovery")
            for _ in range(60):
                found = (
                    await self.call(BLUEZ, "/", OBJECTS, "GetManagedObjects")
                ).body[0]
                if path in found:
                    break
                await asyncio.sleep(0.5)
            await self.call(BLUEZ, self.adapter, "org.bluez.Adapter1", "StopDiscovery")
            log("found", path in found)
            await self.set(
                self.adapter, "org.bluez.Adapter1", "Pairable", "b", bondable
            )
            await self.call(BLUEZ, path, "org.bluez.Device1", "Pair", timeout=60)
            log("pair succeeded")
        except (DBusError, TimeoutError) as e:
            log("pair failed", getattr(e, "text", repr(e)))
        await self.window(False)

    async def present(self, name):
        for _ in range(100):
            if (
                await self.call(
                    "org.freedesktop.DBus",
                    "/org/freedesktop/DBus",
                    "org.freedesktop.DBus",
                    "NameHasOwner",
                    "s",
                    name,
                )
            ).body[0]:
                return
            await asyncio.sleep(0.1)
        raise SystemExit(f"no {name}")

    def on_message(self, m):
        if m.message_type is not MessageType.SIGNAL:
            return
        if m.member == "InterfacesAdded" and "org.bluealsa.PCM1" in m.body[1]:
            self.alsa[m.body[0]] = {}
            self.arrived = time.monotonic()
            self.saw(m.body[0], m.body[1]["org.bluealsa.PCM1"])
        elif (
            m.member == "NameOwnerChanged"
            and m.body[0] in (BLUEZ, ALSA)
            and not m.body[2]
        ):
            log(m.body[0], "went away")
            os._exit(3)
        elif m.member == "InterfacesRemoved" and "org.bluealsa.PCM1" in m.body[1]:
            log("pcm gone", m.body[0])
            self.alsa.pop(m.body[0], None)
            self.changed.set()
        elif m.member == "PropertiesChanged" and m.body[0] == "org.bluez.Adapter1":
            log("adapter", {k: v.value for k, v in m.body[1].items()})
        elif m.member == "PropertiesChanged" and m.body[0] == "org.bluez.Device1":
            new = {
                k: v.value for k, v in m.body[1].items() if k in ("Bonded", "Connected")
            }
            if new:
                log("device", new)
            if "Bonded" in new:
                self.device = m.path if new["Bonded"] else None
                self.tell({"bonded": new["Bonded"]})
        elif (
            m.member == "PropertiesChanged"
            and m.body[0] == "org.bluealsa.PCM1"
            and m.path in self.alsa
        ):
            self.saw(m.path, m.body[1])

    def saw(self, path, props):
        props = {k: v.value for k, v in props.items()}
        log(
            "pcm",
            path.rsplit("/", 1)[-1],
            {k: props[k] for k in ("Codec", "Sampling", "Running") if k in props},
        )
        self.alsa.setdefault(path, {}).update(props)
        self.changed.set()

    async def bluealsa(self):
        for rule in (
            f"type='signal',sender='{ALSA}',interface='{OBJECTS}'",
            f"type='signal',sender='{ALSA}',interface='{PROPS}'",
            f"type='signal',sender='{BLUEZ}',interface='{PROPS}'",
            "type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged'",
        ):
            await self.call(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "AddMatch",
                "s",
                rule,
            )
        self.bus.add_message_handler(self.on_message)
        found = (
            await self.call(ALSA, "/org/bluealsa", OBJECTS, "GetManagedObjects")
        ).body[0]
        for path, ifaces in found.items():
            if "org.bluealsa.PCM1" in ifaces:
                self.saw(path, ifaces["org.bluealsa.PCM1"])

    async def open(self, path):
        reply = await self.call(ALSA, path, "org.bluealsa.PCM1", "Open")
        return [reply.unix_fds[i] for i in reply.body]

    async def carry(self):
        while True:
            await self.changed.wait()
            self.changed.clear()
            sides = {p.rsplit("/", 1)[-1]: (p, s) for p, s in self.alsa.items()}
            if (
                self.pcms is None
                and len(sides) == 2
                and all(s.get("Codec") for _, s in sides.values())
            ):
                try:
                    self.pcms = {k: await self.open(p) for k, (p, _) in sides.items()}
                except DBusError as e:
                    log("open failed", e.text)
                    continue
                log("opened", {k: s["Codec"] for k, (_, s) in sides.items()})
                fcntl.fcntl(self.pcms["sink"][0], fcntl.F_SETPIPE_SZ, 4096)
                os.set_blocking(self.pcms["source"][0], False)
                os.set_blocking(self.pcms["sink"][0], False)
                asyncio.get_running_loop().add_reader(self.pcms["source"][0], self.hear)
            running = len(sides) == 2 and all(
                s.get("Running") for _, s in sides.values()
            )
            if running and self.pcms and not self.carrying:
                self.carrying = True
                self.heard = bytearray()
                self.chunk = (
                    sides["source"][1]["Sampling"] * CHUNK_MS // 1000 * frames.SAMPLE
                )
                self.wire.write(
                    frames.encode(frames.Start(sides["source"][1]["Sampling"]))
                )
                log("start")
            elif self.carrying and not (running and self.pcms):
                self.carrying = False
                self.wire.write(frames.encode(frames.Stop()))
                log("stop")

    def hear(self):
        try:
            samples = os.read(self.pcms["source"][0], 4096)
        except BlockingIOError:
            return
        if not samples:
            log("pcm closed by bluealsa")
            self.close()
            self.changed.set()
            return
        if self.carrying:
            self.heard += samples
            if len(self.heard) >= self.chunk:
                self.wire.write(frames.encode(frames.Audio(bytes(self.heard))))
                self.heard.clear()

    def close(self):
        if self.pcms:
            asyncio.get_running_loop().remove_reader(self.pcms["source"][0])
            for fds in self.pcms.values():
                for fd in fds:
                    os.close(fd)
            self.pcms = None

    async def owner(self, reader):
        while True:
            kind, size = frames.HEADER.unpack(
                await reader.readexactly(frames.HEADER.size)
            )
            data = await reader.readexactly(size)
            if kind == frames.AUDIO and self.pcms and self.carrying:
                try:
                    os.write(self.pcms["sink"][0], data)
                except BlockingIOError:
                    log("sink full")
            elif kind == TELL:
                await self.told(json.loads(data))

    async def told(self, what):
        log("told", what)
        if "window" in what:
            await self.window(what["window"])
        if "confirm" in what and self.verdict and not self.verdict.done():
            self.verdict.set_result(what["confirm"])
        if "pair" in what:
            self.open_window = True
            asyncio.ensure_future(self.ask(what["pair"], what.get("bondable", True)))
        if "trust" in what:
            await self.set(self.device, "org.bluez.Device1", "Trusted", "b", True)
        if "forget" in what:
            await self.call(
                BLUEZ,
                self.adapter,
                "org.bluez.Adapter1",
                "RemoveDevice",
                "o",
                self.device,
            )
            self.device = None
        if "link" in what:
            self.wanted = what["link"] == "up"
            self.wake.set()
        if "raw" in what:
            for dest, path, iface, member, sig, *body in what["raw"]:
                try:
                    await self.call(dest, path, iface, member, sig, *body, timeout=5)
                    log("RAW", iface, member, "went through")
                except (DBusError, TimeoutError) as e:
                    log(
                        "RAW",
                        iface,
                        member,
                        "refused:",
                        getattr(e, "type", repr(e)),
                        getattr(e, "text", ""),
                    )

    async def run(self):
        reader, self.wire = await asyncio.open_unix_connection(sys.argv[1])
        self.bus = await MessageBus(
            bus_type=BusType.SYSTEM, negotiate_unix_fd=True
        ).connect()
        self.open_window, self.wanted, self.wake = False, True, asyncio.Event()
        notify("READY=1")
        await self.present(BLUEZ)
        await self.present(ALSA)
        await self.bluealsa()
        await self.bluetooth()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.carry())
            tasks.create_task(self.connect())
            tasks.create_task(self.ping())
            tasks.create_task(self.owner(reader))


asyncio.run(Helper().run())
