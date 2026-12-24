import asyncio
import os
import socket
from dataclasses import dataclass

from puppetroid.audio_helper.errors import Broken, Busy, Refused
from puppetroid.audio_helper.link import Link, Pcm, Phone, Side
from puppetroid.audio_helper.samples import Pipe

HOST = "02:00:00:00:00:01"
PHONE = Phone("/bluez/phone", "02:00:00:00:00:02")
OTHER = Phone("/bluez/other", "02:00:00:00:00:03")


@dataclass(frozen=True)
class Far:
    samples: int
    control: socket.socket

    def close(self) -> None:
        os.close(self.samples)
        self.control.close()


class FakeRadio:
    def __init__(self) -> None:
        self.link: Link | None = None
        self.did: list[tuple[float, str]] = []
        self.on = False
        self.reachable = True
        self.busy = 0
        self.keeps_strangers = False
        self.opens = True
        self.there = True
        self.silent = False
        self.deaf = False
        self.stalls = False
        self.late = 0.0
        self.misses = 0
        self.left = 0
        self.connects = False
        self.window: int | None = 7
        self.far: dict[Side, Far] = {}

    def note(self, what: str) -> None:
        self.did.append((asyncio.get_running_loop().time(), what))

    def times(self, what: str) -> list[float]:
        return [at for at, done in self.did if done == what]

    def seen(self) -> Link:
        assert self.link is not None
        return self.link

    def pcm(
        self,
        side: Side,
        rate: int | None = 16000,
        running: bool = False,
        phone: Phone = PHONE,
    ) -> None:
        path = f"{phone.path}/{side.value}"
        self.seen().saw(Pcm(path, phone.path, side, rate, running))

    def pcms(self, rate: int | None = 16000, running: bool = False) -> None:
        for side in Side:
            self.pcm(side, rate, running)

    def leave(self) -> None:
        for side in Side:
            self.seen().lost(f"{PHONE.path}/{side.value}")

    async def power(self, on: bool) -> None:
        if on != self.on:
            self.note("on" if on else "off")
            self.on = on
            self.left = self.misses
            if not on:
                self.leave()

    async def present(self) -> None:
        if not self.there:
            raise Broken("the bluetooth controller went away")

    async def forget(self, phone: Phone) -> None:
        if not self.on:
            raise Refused("BlueZ refused RemoveDevice: org.bluez.Error.NotReady")
        if self.keeps_strangers:
            raise Refused("BlueZ refused RemoveDevice: org.bluez.Error.Failed")
        self.note(f"forget {phone.path}")
        self.seen().unbonded(phone.path)
        await asyncio.sleep(0.01)

    async def open_window(self, seconds: int) -> None:
        self.note("open")
        self.window = seconds

    async def close_window(self) -> None:
        self.note("close")
        self.window = None

    async def connect(self, phone: Phone) -> None:
        self.note("connect")
        if self.busy:
            self.busy -= 1
            raise Busy("BlueZ refused ConnectProfile: br-connection-busy")
        missed, self.left = self.left > 0, max(self.left - 1, 0)
        if missed or not self.reachable:
            if self.connects:
                self.seen().connected(phone.path)
            if self.late:
                await asyncio.sleep(self.late)
            raise Refused("BlueZ refused ConnectProfile: br-connection-page-timeout")
        if self.stalls:
            await asyncio.Event().wait()
        if not self.silent:
            self.pcms(rate=None)

    async def answered(self, phone: Phone) -> bool:
        return not self.deaf

    async def open(self, pcm: Pcm) -> Pipe:
        self.note(f"pipe {pcm.side.value}")
        if not self.opens:
            raise Refused("BlueALSA refused Open: org.freedesktop.DBus.Error.Failed")
        reading, writing = os.pipe()
        ours, theirs = socket.socketpair()
        near, far = (reading, writing) if pcm.side is Side.HEARD else (writing, reading)
        self.far[pcm.side] = Far(far, theirs)
        return Pipe(near, ours.detach())
