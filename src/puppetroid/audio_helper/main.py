import asyncio
import os
import socket
import sys
import traceback
from pathlib import Path

from ..adapter import frames
from ..adapter.frames import Audio, Frame, FrameError, Tell
from ..adapter.stderr import log
from ..tell import Want, to_helper
from .bus import Bus
from .errors import Broken, Refused
from .link import Link

START = 10
BEAT = 3
RETRY = 0.2
MAX_UNREAD = 64000


def notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(message.encode(), address)


class Owner:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer

    @classmethod
    async def connect(cls, path: Path) -> "Owner":
        while True:
            try:
                return cls(*await asyncio.open_unix_connection(path))
            except OSError:
                await asyncio.sleep(RETRY)

    def send(self, frame: Frame) -> None:
        self.writer.write(frames.encode(frame))
        if self.writer.transport.get_write_buffer_size() > MAX_UNREAD:
            raise Broken("the owner reads no frames")

    async def frame(self) -> Frame:
        try:
            frame = await frames.read(self.reader)
        except (FrameError, OSError) as e:
            raise Broken(f"the connection to the owner broke: {e}") from None
        if frame is None:
            raise Broken("the owner closed the connection")
        return frame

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


async def carry(path: Path) -> None:
    async with asyncio.timeout(START):
        owner = await Owner.connect(path)
    notify("READY=1")
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(beat())
        async with asyncio.timeout(START):
            wanted = await owner.wanted()
            bus = await Bus.system()
            await bus.appear()
        link = Link(bus, owner.send, bus.host, wanted)
        await bus.serve(link)
        tasks.create_task(link.run())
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
            return f"the owner, BlueZ or BlueALSA was not there after {START} s"
    # The message of an unknown error may hold an address, so only its type is logged.
    where = "".join(traceback.format_tb(error.__traceback__))
    return f"{type(error).__name__}\n{where}"


def main() -> None:
    try:
        asyncio.run(carry(Path(sys.argv[1])))
    except Exception as e:  # noqa: BLE001
        for cause in causes(e):
            log(f"the helper exits: {explain(cause)}")
        sys.exit(1)
