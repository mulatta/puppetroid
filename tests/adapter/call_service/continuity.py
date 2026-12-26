import asyncio
from array import array
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from itertools import count, pairwise

from aiohttp import ClientWebSocketResponse, WSMsgType
from bench import RATE, WAIT, FakeLink, Phone, Service

CHUNK = RATE // 50
AHEAD_S = 0.5
BAND = 5000
BANDS = 6
CALLER = 30000

type Fault = Callable[[int, bytes], bytes]
type Open = Callable[[], Awaitable[ClientWebSocketResponse]]


def spoken(turn: int, start: int, size: int) -> bytes:
    base = turn % BANDS * BAND + 1
    return array(
        "h", (-(base + n % BAND) for n in range(start, start + size))
    ).tobytes()


def called(start: int, size: int) -> bytes:
    return array("h", (1 + n % CALLER for n in range(start, start + size))).tobytes()


def samples(data: Iterable[bytes]) -> array[int]:
    return array("h", b"".join(data))


@dataclass
class Heard:
    gaps: list[int] = field(default_factory=list)
    turns: int = 0
    strange: int = 0
    skipped: int = 0
    holes: int = 0


def at_the_phone(line: Iterable[bytes]) -> Heard:
    heard = Heard()
    silent, following = 0, 0
    for sample in samples(line):
        if sample == 0:
            silent += 1
            continue
        band, n = divmod(-sample - 1, BAND)
        turn = heard.turns - 1
        if n == 0 and band == (turn + 1) % BANDS:
            heard.turns += 1
            if turn >= 0:
                heard.gaps.append(silent)
        elif turn < 0 or band != turn % BANDS:
            heard.strange += 1
            continue
        else:
            heard.holes += silent
            heard.skipped += n != following
        silent, following = 0, (n + 1) % BAND
    return heard


def at_the_clients(turns: Iterable[Iterable[bytes]]) -> Heard:
    heard = Heard()
    following: int | None = None
    for turn in turns:
        first = True
        for sample in samples(turn):
            if not 0 < sample <= CALLER:
                heard.strange += 1
                continue
            lost = 0 if following is None else (sample - 1 - following) % CALLER
            if lost > CALLER // 2:
                heard.strange += 1
                continue
            if first and following is not None:
                heard.gaps.append(lost)
            elif lost:
                heard.skipped += 1
            heard.turns += first
            first = False
            following = sample % CALLER
    return heard


def unchanged(_: int, chunk: bytes) -> bytes:
    return chunk


@dataclass
class Turn:
    ws: ClientWebSocketResponse
    number: int
    came: list[tuple[float, bytes]] = field(default_factory=list)
    ended: int | None = None


@dataclass
class Record:
    line: list[bytes]
    turns: list[Turn]

    @property
    def phone(self) -> Heard:
        return at_the_phone(self.line)

    @property
    def clients(self) -> Heard:
        return at_the_clients([data for _, data in turn.came] for turn in self.turns)

    @property
    def waits(self) -> list[float]:
        return [
            new.came[0][0] - old.came[-1][0] if old.came and new.came else float("inf")
            for old, new in pairwise(self.turns)
        ]


class Talking(Service):
    async def up(self) -> Phone:
        phone = await super().up()
        self.addCleanup(asyncio.create_task(self.beat(phone)).cancel)
        return phone

    async def beat(self, phone: Phone) -> None:
        while True:
            phone.send(type="pong")
            await asyncio.sleep(1)

    async def handed_over(
        self,
        opened: Iterable[Open],
        turn_s: float = 0.3,
        to_phone: Fault = unchanged,
        to_client: Fault = unchanged,
    ) -> Record:
        link = await self.sounding()
        await self.held()
        now = asyncio.get_running_loop().time
        record = Record([], [])
        tasks: list[asyncio.Task[None]] = []

        async def radio(link: FakeLink) -> None:
            begun = now()
            for n in count():
                await asyncio.sleep(max(0, begun + n * CHUNK / RATE - now()))
                said = to_client(n, called(n * CHUNK, CHUNK))
                record.line.append(to_phone(n, await link.exchange(said)))

        async def speak(turn: Turn) -> None:
            begun, sent = now(), 0
            while True:
                due = int((now() - begun + AHEAD_S) * RATE)
                while sent < due:
                    await turn.ws.send_bytes(spoken(turn.number, sent, CHUNK))
                    sent += CHUNK
                await asyncio.sleep(CHUNK / RATE)

        async def follow(turn: Turn) -> None:
            speaking = None
            async for message in turn.ws:
                if message.type is WSMsgType.BINARY:
                    turn.came.append((now(), message.data))
                elif '"start"' in message.data:
                    speaking = asyncio.create_task(speak(turn))
            turn.ended = turn.ws.close_code
            if speaking is not None:
                speaking.cancel()
                await asyncio.gather(speaking, return_exceptions=True)

        tasks.append(asyncio.create_task(radio(link)))
        try:
            for number, open in enumerate(opened):
                turn = Turn(await open(), number)
                record.turns.append(turn)
                tasks.append(asyncio.create_task(follow(turn)))
                await asyncio.sleep(turn_s)
                if number:
                    async with asyncio.timeout(WAIT):
                        await asyncio.wait({tasks[-2]})
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await record.turns[-1].ws.close()
        return record


class InTurn(Talking):
    takers = frozenset({"first", "second"})

    def takes(self, count: int) -> list[Open]:
        clients = (self.first, self.second)
        return [self.first.talk, *(clients[n % 2].take for n in range(1, count + 1))]
