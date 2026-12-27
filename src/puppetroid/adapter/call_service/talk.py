import asyncio
import contextlib
import json
import logging
from dataclasses import asdict, dataclass, field
from typing import Any

from aiohttp import WSMsgType, web

from puppetroid.adapter.calls import CallAudio
from puppetroid.adapter.frames import (
    MAX_MARK,
    MAX_RATE,
    MAX_SAMPLES,
    SAMPLE,
    Audio,
    Carried,
    Frame,
    Given,
    Mark,
    Start,
)

from .call import Open, Take, View
from .desk import Desk, Live, Seat
from .recordings import Tape

log = logging.getLogger(__name__)

HEARTBEAT_S = 5
SLOW_S = 3
OVER_S = 2
CLOSE_S = 1
LEAVE_S = 2
MAX_MESSAGE = 1 << 20
MAX_UNSENT_S = 50
MAX_MARKS = 1000


@dataclass(frozen=True, slots=True)
class Close:
    code: int
    reason: str


OVER = Close(1000, "ended")
REPLACED = Close(4001, "replaced")
TOO_MUCH = Close(4002, "too_much_audio")
AUDIO_LOST = Close(4003, "audio_lost")
TOO_SLOW = Close(4004, "too_slow")
TAKEN = Close(4005, "taken")
RELEASED = Close(4006, "released")
GONE = {"taken": TAKEN, "released": RELEASED, "ended": OVER}
HEARS = (None, "ended")


class Invalid(Exception):
    pass


def handshake(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(
        heartbeat=HEARTBEAT_S, compress=False, max_msg_size=MAX_MESSAGE, timeout=CLOSE_S
    )
    if not ws.can_prepare(request):
        raise web.HTTPUpgradeRequired
    return ws


async def carry(
    desk: Desk,
    client: str,
    id: str,
    asked: Open | Take,
    request: web.Request,
    ws: web.WebSocketResponse,
) -> None:
    async with desk.attend(client, id, asked) as (live, seat, audio, held):
        await ws.prepare(request)
        close = await Talk(desk, live, seat, audio, ws).run(held)
    if close is not None:
        log.info("call %s: closing the websocket: %s", id, close.reason)
        try:
            async with asyncio.timeout(2 * CLOSE_S):
                await ws.close(code=close.code, message=close.reason.encode())
        except TimeoutError:
            if request.transport is not None:
                request.transport.abort()


@dataclass(eq=False)
class Talk:
    desk: Desk
    live: Live
    seat: Seat
    audio: CallAudio
    ws: web.WebSocketResponse
    rate: int | None = None
    unsent: int = 0
    tape: Tape | None = None
    told: int | None = None
    leaving: bool = False
    frames: asyncio.Queue[tuple[Frame | None, float]] = field(
        default_factory=asyncio.Queue
    )
    waiting: int = 0
    marks: int = 0
    starts: int = 0
    taken: asyncio.Event = field(default_factory=asyncio.Event)
    stood: float = 0.0
    since: float | None = None

    async def run(self, held: View) -> Close | None:
        reading = self.seat.hearing = self.desk.hears(self._read())
        hearing = asyncio.create_task(self._hear(held, reading))
        speaking = asyncio.create_task(self._speak())
        outliving = asyncio.create_task(self._outlive())
        watching = asyncio.create_task(self._watch())
        shut = asyncio.create_task(self.seat.shut.wait())
        works = (hearing, speaking, outliving, watching)
        try:
            await asyncio.wait((*works, shut), return_when=asyncio.FIRST_COMPLETED)
            done = [work.result() for work in works if work.done()]
            if self.seat.held.gone is not None:
                close = GONE[self.seat.held.gone]
            else:
                close = done[0] if done else REPLACED
        finally:
            for task in (*works, shut):
                task.cancel()
            self._leave(reading)
            await asyncio.gather(*works, shut, return_exceptions=True)
        if close is OVER:
            with contextlib.suppress(ConnectionError, TimeoutError):
                async with asyncio.timeout(SLOW_S):
                    await self._tell(type="ended", why=self.live.call.why)
        return close

    def _leave(self, reading: asyncio.Task[None]) -> None:
        self.leaving = True
        self.taken.set()
        self.audio.finish()
        late = asyncio.get_running_loop().call_later(LEAVE_S, self._give_up, reading)
        reading.add_done_callback(lambda _: late.cancel())

    def _give_up(self, reading: asyncio.Task[None]) -> None:
        self.audio.abort()
        reading.cancel()

    def _hears(self) -> bool:
        return not self.seat.lost and self.seat.held.gone in HEARS

    def _records(self) -> bool:
        return not self.leaving and self._hears()

    async def _told_start(self) -> None:
        before = self.starts
        while self._records() and self.starts == before:
            await self._room()

    def _shelve(self) -> None:
        if self.tape is not None:
            self.desk.recorded(self.tape, self.told)
            self.tape = None

    async def _tell(self, **message: Any) -> None:
        await self.ws.send_json(message)

    def _awake(self) -> float:
        return asyncio.get_running_loop().time() - self.stood

    async def _watch(self) -> Close:
        now = asyncio.get_running_loop().time
        step = SLOW_S / 20
        seen = now()
        while True:
            await asyncio.sleep(step)
            self.stood += max(0.0, now() - seen - step)
            seen = now()
            if self.since is not None and self._awake() - self.since > SLOW_S:
                return TOO_SLOW

    async def _read(self) -> None:
        given, rate = b"", MAX_RATE
        told, begun, final = None, False, True
        try:
            while (frame := await self.audio.read()) is not None:
                arrived = self._awake()
                if told is not None or (begun and isinstance(frame, Start)):
                    final = False
                match frame:
                    case Given(samples=given):
                        continue
                    case Carried(samples=told):
                        continue
                    case Start(rate=rate):
                        begun = True
                        if self._records():
                            self._shelve()
                            self.frames.put_nowait((frame, arrived))
                            await self._told_start()
                            given = b""
                            continue
                    case Audio(samples=samples):
                        if self.live.call.over:
                            self.live.sound.late += len(samples) // SAMPLE
                        if self.tape is not None:
                            self.tape.exchanged(given, samples)
                        most = max(0, SLOW_S * rate * SAMPLE - len(samples))
                        while not self.leaving and self.waiting > most:
                            await self._room()
                        self.waiting += len(samples)
                    case Mark():
                        while not self.leaving and self.marks >= MAX_MARKS:
                            await self._room()
                        self.marks += 1
                given = b""
                if not self.leaving:
                    self.frames.put_nowait((frame, arrived))
            self.told = told if final and not self.seat.lost else None
        finally:
            self.frames.put_nowait((None, 0))
            self._shelve()
            await self.audio.close()

    async def _room(self) -> None:
        self.taken.clear()
        await self.taken.wait()

    async def _hear(self, held: View, reading: asyncio.Task[None]) -> Close | None:
        self.since = self._awake()
        try:
            await self._tell(type="held", call=asdict(held))
            busy = self._awake()
            while True:
                idle = self.frames.empty()
                self.since = None
                frame, arrived = await self.frames.get()
                if frame is None:
                    break
                if not self._hears():
                    return None
                if idle:
                    busy = self._awake()
                self.since = max(arrived, busy)
                match frame:
                    case Start(rate=rate):
                        if not self._records():
                            return None
                        self.rate = rate
                        left = self.desk.seconds_left(self.live)
                        self.tape = self.desk.record(self.live, self.seat.held, rate)
                        self.starts += 1
                        self.taken.set()
                        await self._tell(type="start", rate=rate, seconds_left=left)
                    case Audio(samples=samples):
                        self.waiting -= len(samples)
                        self.taken.set()
                        self.unsent = max(0, self.unsent - len(samples))
                        self.seat.held.samples_in += len(samples) // SAMPLE
                        await self.ws.send_bytes(samples)
                    case Mark(name=name):
                        self.marks -= 1
                        self.taken.set()
                        await self._tell(type="mark", name=name)
        except ConnectionError:
            return None
        await asyncio.shield(reading)
        try:
            await asyncio.wait_for(self.seat.held.over.wait(), OVER_S)
        except TimeoutError:
            return AUDIO_LOST
        return None

    async def _outlive(self) -> None:
        await self.seat.held.over.wait()
        if self.seat.held.gone == "ended":
            await asyncio.sleep(OVER_S)

    async def _speak(self) -> Close | None:
        async for message in self.ws:
            if self.seat.held.gone is not None:
                continue
            try:
                with contextlib.suppress(ConnectionError):
                    if message.type is WSMsgType.BINARY:
                        if not self._fits(message.data):
                            return TOO_MUCH
                        self._count(message.data)
                        await self._play(message.data)
                    elif message.type is WSMsgType.TEXT:
                        await self._obey(message.data)
            except Invalid as e:
                return Close(1008, str(e))
        return None

    async def _play(self, samples: bytes) -> None:
        held = self.seat.held
        for at in range(0, len(samples), MAX_SAMPLES):
            if held.gone is not None:
                return
            piece = samples[at : at + MAX_SAMPLES]
            held.samples_out += len(piece) // SAMPLE
            await self.audio.play(piece)

    def _started(self) -> int:
        if self.rate is None:
            raise Invalid("only end may come before start")
        return self.rate

    def _fits(self, samples: bytes) -> bool:
        rate = self._started()
        if len(samples) % SAMPLE:
            raise Invalid("a sample has 2 bytes")
        self.unsent += len(samples)
        return self.unsent <= MAX_UNSENT_S * rate * SAMPLE

    def _count(self, samples: bytes) -> None:
        if samples.count(0) < len(samples):
            spoken = len(samples) / (SAMPLE * self._started())
            self.live.sound.spoken_s += spoken

    async def _obey(self, text: str) -> None:
        try:
            message = json.loads(text)
        except (ValueError, RecursionError):
            message = None
        match message:
            case {"type": "end"}:
                self.desk.hang_up(self.live, self.seat.held)
            case {"type": "clear"}:
                self._started()
                self.unsent = 0
                await self.audio.clear()
            case {"type": "mark", "name": str(name)} if _marks(name):
                self._started()
                await self.audio.mark(name)
            case _:
                raise Invalid("that is no message of the API")


def _marks(name: str) -> bool:
    try:
        return len(name.encode()) <= MAX_MARK
    except UnicodeEncodeError:
        return False
