import argparse
import asyncio
import os
from array import array
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, fields

from call import Voice

CHUNK_MS = 40


@dataclass(frozen=True, slots=True)
class Faults:
    lead_ms: int = 250
    patience_ms: int = 0
    hear_ms: int = 0
    decide_ms: int = 0
    gather_ms: int = 0
    speak_ms: int = 0
    pad_ms: int = 0
    stall_ms: int = 0
    stale_chunks: int = 0
    again_chunks: int = 0
    heard_off: int = 0
    says_heard: int = -1
    reclear: bool = False
    gate: bool = False
    drop_speech: bool = False
    faint: bool = False
    cut_at: int = 0
    mute: bool = False
    deaf: bool = False
    marks: int = -1
    crash_at_close: bool = False
    one_call: bool = False
    spoil: dict[int, str] = field(default_factory=dict)


def asked() -> Faults:
    parser = argparse.ArgumentParser()
    for one in fields(Faults):
        name = "--" + one.name.replace("_", "-")
        if one.type is bool:
            parser.add_argument(name, action="store_true")
        elif one.type is int:
            parser.add_argument(name, type=int, default=one.default)
    parser.add_argument("--spoil", action="append", default=[], metavar="CHUNK:HOW")
    given = vars(parser.parse_args())
    pairs = (text.split(":") for text in given.pop("spoil"))
    return Faults(**given, spoil={int(chunk): how for chunk, how in pairs})


async def mic(voice: Voice, faults: Faults) -> AsyncIterator[bytes]:
    dropped = not faults.drop_speech
    async for pcm in voice:
        if any(pcm) and not dropped:
            dropped = True
        elif any(pcm) or not faults.gate:
            if faults.faint:
                low = (
                    sample and 2 | sample & 1 for sample in memoryview(pcm).cast("h")
                )
                pcm = array("h", low).tobytes()
            size = faults.cut_at or len(pcm)
            for at in range(0, len(pcm), size):
                yield pcm[at : at + size]


@dataclass(slots=True)
class Speaker:
    voice: Voice
    faults: Faults
    sound: deque[bytes] = field(default_factory=deque)
    more: asyncio.Event = field(default_factory=asyncio.Event)
    said: deque[bytes] = field(default_factory=lambda: deque(maxlen=8))
    swapped: list[bytes] = field(default_factory=list)
    chunks: int = 0
    answer: int = 0
    fresh: bool = True
    sent: int = 0
    left: int = 0
    ends: float = 0.0

    @property
    def size(self) -> int:
        return 2 * self.voice.rate * CHUNK_MS // 1000

    @property
    def busy(self) -> bool:
        return bool(self.sound) or self.left < self.sent

    def begin(self) -> None:
        self.answer += 1
        self.fresh = True
        self.sent = self.left = 0

    def queue(self, pcm: bytes) -> None:
        self.sound.extend(
            pcm[at : at + self.size] for at in range(0, len(pcm), self.size)
        )
        self.more.set()

    async def stop(self) -> int:
        stale = list(self.sound)[: self.faults.stale_chunks]
        again = list(self.said)[: self.faults.again_chunks]
        heard = self.left + self.faults.heard_off
        self.sound.clear()
        self.answer += 1
        self.ends = 0.0
        self.sent = self.left
        await self.voice.clear()
        for chunk in (*again, *stale):
            await self.voice.send(chunk)
        if self.faults.reclear:
            await self.voice.clear()
        return heard if self.faults.says_heard < 0 else self.faults.says_heard

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            while not self.sound:
                self.more.clear()
                await self.more.wait()
            if self.fresh:
                self.fresh = False
                await asyncio.sleep(self.faults.speak_ms / 1000)
                if self.faults.pad_ms:
                    pad = self.voice.rate * self.faults.pad_ms // 1000
                    await self.voice.send(bytes(2 * pad))
                continue
            chunk = self.sound.popleft()
            answer, self.sent = self.answer, self.sent + len(chunk) // 2
            for piece in await self._spoilt(chunk):
                await self.voice.send(piece)
            self.said.append(chunk)
            if self.faults.marks < 0 or self.chunks <= self.faults.marks:
                await self.voice.mark(
                    lambda one=answer, sent=self.sent: self.gone(one, sent)
                )
            self.ends = max(self.ends, loop.time()) + len(chunk) / 2 / self.voice.rate
            await asyncio.sleep(self.ends - self.faults.lead_ms / 1000 - loop.time())

    def gone(self, answer: int, sent: int) -> None:
        if answer == self.answer:
            self.left = sent

    async def _spoilt(self, chunk: bytes) -> list[bytes]:
        number, self.chunks = self.chunks, self.chunks + 1
        if self.faults.mute:
            return [bytes(len(chunk))]
        match self.faults.spoil.get(number):
            case "drop":
                return []
            case "double":
                return [chunk, chunk]
            case "silence":
                return [bytes(len(chunk))]
            case "swap":
                self.swapped.append(chunk)
                return []
            case "stall":
                await asyncio.sleep(self.faults.stall_ms / 1000)
            case "crash":
                os._exit(17)
        before = [*self.swapped]
        self.swapped.clear()
        return [chunk, *before]
