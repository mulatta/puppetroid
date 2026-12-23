import array
import asyncio
import fcntl
import json
import os
import socket
import sys
import termios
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
QUEUE_MS = 60
WISH = 10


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
        if not self.helper.wanted or device != self.helper.device:
            raise DBusError("org.bluez.Error.Rejected", "nobody wants the link")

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
        self.confirmed = None
        self.alsa = {}
        self.ready = False
        self.passkey = None
        self.pcms = None
        self.wire = None
        self.carrying = False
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
        if not self.open_window or self.verdict:
            self.tell({"refused": passkey})
            return False
        self.verdict = asyncio.get_running_loop().create_future()
        self.passkey = passkey
        self.tell({"passkey": passkey, "device": device})
        try:
            if await asyncio.wait_for(self.verdict, 60):
                self.confirmed = device
        except TimeoutError:
            pass
        return self.confirmed == device

    def cancelled(self):
        self.tell({"pairing": "cancelled"})
        asyncio.ensure_future(self.window(False))

    def tell(self, what):
        log("tell", json.dumps(what))
        data = json.dumps(what).encode()
        self.wire.write(frames.HEADER.pack(TELL, len(data)) + data)

    async def bluetooth(self):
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
        bonded = [
            path
            for path, ifaces in found.items()
            if ifaces.get("org.bluez.Device1", {})
            .get("Bonded", Variant("b", False))
            .value
        ]
        self.device = bonded[0] if len(bonded) == 1 else None
        log("bonded", bonded)
        await self.window(False)

    async def power(self, on):
        for _ in range(50):
            try:
                await self.set(self.adapter, "org.bluez.Adapter1", "Powered", "b", on)
                log("radio", on)
                return
            except DBusError as e:
                log("radio", on, "failed", e.text)
                await asyncio.sleep(0.1)

    async def window(self, open):
        self.open_window = open
        if self.verdict and not self.verdict.done():
            self.verdict.set_result(False)
        if open:
            self.verdict = self.confirmed = None
            await self.power(True)
            seconds = int(os.environ.get("WINDOW", "20"))
            for name in ("PairableTimeout", "DiscoverableTimeout"):
                await self.set(self.adapter, "org.bluez.Adapter1", name, "u", seconds)
        for name in ("Pairable", "Discoverable"):
            try:
                await self.set(self.adapter, "org.bluez.Adapter1", name, "b", open)
            except DBusError as e:
                log(name, open, "failed", e.text)
        log("window", open)
        if not open and not self.wanted:
            await self.power(False)

    async def remove(self, device):
        await self.call(
            BLUEZ, self.adapter, "org.bluez.Adapter1", "RemoveDevice", "o", device
        )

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

    async def answers(self):
        path = next(iter(self.alsa)).rsplit("/", 2)[0] + "/rfcomm"
        reply = await self.call(
            ALSA, path, PROPS, "Get", "ss", "org.bluealsa.RFCOMM1", "Features"
        )
        return bool(reply.body[0].value)

    async def connect(self):
        while True:
            self.wake.clear()
            pause = 1
            try:
                if not self.wanted or not self.device:
                    pass
                elif not self.alsa:
                    t = time.monotonic()
                    await self.device_call("ConnectProfile", AG)
                    log(f"connected in {time.monotonic() - t:.2f}")
                    pause = 0.02
                elif not self.ready:
                    self.ready = await self.answers()
                    pause = 0.02
                    if self.ready:
                        self.tell({"state": "idle"})
            except (DBusError, TimeoutError) as e:
                log("connect failed", type(e).__name__, getattr(e, "text", ""))
            try:
                await asyncio.wait_for(self.wake.wait(), pause)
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

    async def expire(self):
        while True:
            await asyncio.sleep(0.2)
            if self.wanted and time.monotonic() - self.wished > WISH:
                log("the owner did not repeat its wish")
                await self.want(False)
                self.tell({"state": "down", "why": "the owner is silent"})

    async def want(self, up):
        self.wanted = up
        await self.power(up or self.open_window)
        self.wake.set()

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
            if self.ready:
                self.tell({"state": "away"})
            self.ready = False
            self.wake.set()
            self.changed.set()
        elif m.member == "PropertiesChanged" and m.body[0] == "org.bluez.Adapter1":
            log("adapter", {k: v.value for k, v in m.body[1].items()})
        elif m.member == "PropertiesChanged" and m.body[0] == "org.bluez.Device1":
            new = {
                k: v.value for k, v in m.body[1].items() if k in ("Bonded", "Connected")
            }
            if new:
                log("device", new)
            if new.get("Bonded") and m.path != self.confirmed:
                self.tell({"stranger": m.path})
                asyncio.ensure_future(self.remove(m.path))
            elif new.get("Bonded"):
                self.device = m.path
                self.tell({"bonded": True})
            elif "Bonded" in new and m.path == self.device:
                self.device = None
                self.tell({"bonded": False})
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
            running = len(sides) == 2 and all(
                s.get("Running") and s.get("Codec") for _, s in sides.values()
            )
            if running and self.pcms is None:
                try:
                    self.pcms = {k: await self.open(p) for k, (p, _) in sides.items()}
                except DBusError as e:
                    log("open failed", e.text)
                    continue
                log("opened", {k: s["Codec"] for k, (_, s) in sides.items()})
                os.set_blocking(self.pcms["source"][0], False)
                os.set_blocking(self.pcms["sink"][0], False)
                asyncio.get_running_loop().add_reader(self.pcms["source"][0], self.hear)
            if running and self.pcms and not self.carrying:
                self.carrying = True
                self.took = time.monotonic()
                self.dropped = 0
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
                self.close()
                self.wire.write(frames.encode(frames.Stop()))
                log("stop, dropped", self.dropped)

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

    def speak(self, data):
        queued = array.array("i", [0])
        fcntl.ioctl(self.pcms["sink"][0], termios.FIONREAD, queued)
        if queued[0] * CHUNK_MS <= self.chunk * QUEUE_MS:
            os.write(self.pcms["sink"][0], data)
            self.took = time.monotonic()
            return
        self.dropped += 1
        if time.monotonic() - self.took > 3:
            log("bluealsa takes no samples")
            os._exit(3)

    async def owner(self, reader):
        while True:
            kind, size = frames.HEADER.unpack(
                await reader.readexactly(frames.HEADER.size)
            )
            data = await reader.readexactly(size)
            if kind == frames.AUDIO and self.pcms and self.carrying:
                self.speak(data)
            elif kind == TELL:
                await self.told(json.loads(data))

    async def told(self, what):
        log("told", what)
        if "window" in what:
            await self.window(what["window"])
        for answer in what.keys() & {"confirm", "refuse"}:
            if not self.verdict or self.verdict.done() or self.passkey != what[answer]:
                log("an answer to no question", what)
            else:
                self.verdict.set_result(answer == "confirm")
        if "pair" in what:
            self.open_window, self.verdict, self.confirmed = True, None, None
            await self.power(True)
            asyncio.ensure_future(self.ask(what["pair"], what.get("bondable", True)))
        if "forget" in what:
            await self.power(True)
            await self.remove(self.device)
            await self.power(self.wanted or self.open_window)
            self.device = None
        if "link" in what:
            self.wished = time.monotonic()
            if self.wanted != (what["link"] == "up"):
                await self.want(what["link"] == "up")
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
        self.bus = await MessageBus(
            bus_type=BusType.SYSTEM, negotiate_unix_fd=True
        ).connect()
        self.open_window, self.wanted, self.wake = False, False, asyncio.Event()
        await self.present(BLUEZ)
        self.adapter = "/org/bluez/hci0"
        await self.power(False)
        reader, self.wire = await asyncio.open_unix_connection(sys.argv[1])
        notify("READY=1")
        await self.present(ALSA)
        await self.bluealsa()
        await self.bluetooth()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.carry())
            tasks.create_task(self.connect())
            tasks.create_task(self.ping())
            tasks.create_task(self.expire())
            tasks.create_task(self.owner(reader))


asyncio.run(Helper().run())
