import asyncio
import os
import socket
import sys
import traceback
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from ..adapter import frames
from ..adapter.frames import Audio, Frame, FrameError, Tell
from ..adapter.stderr import log
from ..tell import Want, to_helper
from .bus import BLUEZ, Bus
from .errors import Broken, Refused, Stuck
from .link import Link

START = 10
OFF = 4
BEAT = 3
RETRY = 0.2
MAX_UNREAD = 64000
STUCK = 75


def notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(message.encode(), address)


class Owner:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer
        self.hangs = False

    @classmethod
    async def connect(cls, path: Path) -> "Owner":
        while True:
            try:
                return cls(*await asyncio.open_unix_connection(path))
            except OSError:
                await asyncio.sleep(RETRY)

    def send(self, frame: Frame) -> None:
        if self.hangs:
            return
        self.writer.write(frames.encode(frame))
        if self.writer.transport.get_write_buffer_size() > MAX_UNREAD:
            self.hangs = True
            self.writer.transport.abort()

    async def frame(self) -> Frame:
        try:
            frame = await frames.read(self.reader)
        except (FrameError, OSError) as e:
            raise Broken(
                self._lost(f"the connection to the owner broke: {e}")
            ) from None
        if frame is None:
            raise Broken(self._lost("the owner closed the connection"))
        return frame

    def _lost(self, why: str) -> str:
        return "the owner reads no frames" if self.hangs else why

    async def wanted(self) -> Want:
        match await self.frame():
            case Tell() as said if isinstance(wanted := to_helper(said), Want):
                return wanted
        raise Broken("the owner did not say first which link it wants")

    async def serve(self, link: Link) -> None:
        while True:
            match await self.frame():
                case Audio() as audio:
                    link.play(audio)
                case Tell() as said:
                    link.told(to_helper(said))
                case _:
                    raise Broken("the owner sent a frame that only the helper sends")


async def beat() -> None:
    while True:
        notify("WATCHDOG=1")
        await asyncio.sleep(BEAT)


async def turn_off(bus: Bus) -> None:
    async with asyncio.timeout(OFF):
        if await bus.has(BLUEZ):
            await bus.meet()
            if bus.adapters():
                await bus.quiet()


async def carry(path: Path) -> None:
    bus = await Bus.system()
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(beat())
        async with asyncio.timeout(START):
            await bus.meet()
        try:
            async with asyncio.timeout(START):
                await bus.arrive()
        except TimeoutError:
            log("the helper waits for a bluetooth controller")
            notify("READY=1")
            await bus.arrive()
            # BlueALSA takes no controller that came after its own start.
            raise Broken("a bluetooth controller came") from None
        async with asyncio.timeout(START):
            await bus.quiet()
        async with asyncio.timeout(START):
            owner = await Owner.connect(path)
        notify("READY=1")
        async with asyncio.timeout(START):
            wanted = await owner.wanted()
            await bus.appear()
        link = Link(bus, owner.send, bus.host, wanted)
        await bus.serve(link)
        tasks.create_task(link.run())
        tasks.create_task(link.expel())
        tasks.create_task(bus.watch())
        tasks.create_task(owner.serve(link))


def causes(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [cause for inner in error.exceptions for cause in causes(inner)]
    return [error]


def explain(error: BaseException) -> str:
    match error:
        case Broken() | Refused() | FrameError():
            return str(error)
        case TimeoutError():
            return "the owner, BlueZ or BlueALSA gave no answer in time"
    # The message of an unknown error may hold an address, so only its type is logged.
    where = "".join(traceback.format_tb(error.__traceback__))
    return f"{type(error).__name__}\n{where}"


def run(work: Coroutine[Any, Any, None], failed: str) -> None:
    try:
        asyncio.run(work)
    except Exception as e:  # noqa: BLE001
        found = causes(e)
        for cause in found:
            log(f"{failed}: {explain(cause)}")
        sys.exit(STUCK if any(isinstance(cause, Stuck) for cause in found) else 1)


def main() -> None:
    run(carry(Path(sys.argv[1])), "the helper exits")


async def silence() -> None:
    await turn_off(await Bus.system())


def off() -> None:
    run(silence(), "the radio was not turned off")
