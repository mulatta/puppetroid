import array
import asyncio
import contextlib
import fcntl
import os
import termios
from collections.abc import Callable
from dataclasses import dataclass

from ..adapter.frames import SAMPLE, Audio, Frame
from .errors import Broken, Refused

GATHER_MS = 20
QUEUE_MS = 100
STALLED = 3
READ = 4096


@dataclass(frozen=True)
class Pipe:
    samples: int
    control: int

    def close(self) -> None:
        os.close(self.samples)
        os.close(self.control)


def _queued(pipe: int) -> int:
    size = array.array("i", [0])
    fcntl.ioctl(pipe, termios.FIONREAD, size)
    return size[0]


class Pump:
    def __init__(
        self, source: Pipe, sink: Pipe, rate: int, send: Callable[[Frame], None]
    ):
        self.source = source.samples
        self.sink = sink.samples
        self.send = send
        self.chunk = rate * GATHER_MS // 1000 * SAMPLE
        self.queue = rate * QUEUE_MS // 1000 * SAMPLE
        self.gathered = bytearray()
        self.dropped = 0
        self.stuck: float | None = None
        self.ended: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        os.set_blocking(self.source, False)
        os.set_blocking(self.sink, False)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        loop.add_reader(self.source, self._hear)
        try:
            await self.ended
        finally:
            loop.remove_reader(self.source)

    def _hear(self) -> None:
        with contextlib.suppress(BlockingIOError):
            samples = os.read(self.source, READ)
            if not samples:
                self._end(Refused("BlueALSA closed the pipe of a call"))
            self.gathered += samples
        if len(self.gathered) >= self.chunk:
            whole = len(self.gathered) // SAMPLE * SAMPLE
            self.send(Audio(bytes(self.gathered[:whole])))
            del self.gathered[:whole]

    def speak(self, samples: bytes) -> None:
        samples = samples[-self.queue :]
        if _queued(self.sink) + len(samples) > self.queue:
            self._drop()
            return
        self.stuck = None
        try:
            os.write(self.sink, samples)
        except BlockingIOError:
            self._drop()
        except BrokenPipeError:
            self._end(Refused("BlueALSA closed the pipe of a call"))

    def _drop(self) -> None:
        self.dropped += 1
        now = asyncio.get_running_loop().time()
        self.stuck = now if self.stuck is None else self.stuck
        if now - self.stuck > STALLED:
            self._end(Broken("BlueALSA takes no samples"))

    def _end(self, why: Exception) -> None:
        asyncio.get_running_loop().remove_reader(self.source)
        if not self.ended.done():
            self.ended.set_exception(why)
