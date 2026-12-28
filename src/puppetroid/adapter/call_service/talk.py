import asyncio
import contextlib
import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

from aiohttp import WSMsgType, web

from puppetroid.adapter.calls import CallAudio
from puppetroid.adapter.frames import (
    MAX_MARK,
    MAX_SAMPLES,
    SAMPLE,
    Audio,
    Mark,
    Start,
)

from .call import Open, Take, View
from .desk import Desk, Live, Seat

log = logging.getLogger(__name__)

HEARTBEAT_S = 5
SLOW_S = 3
OVER_S = 2
CLOSE_S = 1
MAX_MESSAGE = 1 << 20
MAX_UNSENT_S = 50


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

    async def run(self, held: View) -> Close | None:
        hearing = asyncio.create_task(self._hear(held))
        speaking = asyncio.create_task(self._speak())
        outliving = asyncio.create_task(self._outlive())
        shut = asyncio.create_task(self.seat.shut.wait())
        works = (hearing, speaking, outliving)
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
            await asyncio.gather(*works, shut, return_exceptions=True)
        if close is OVER:
            with contextlib.suppress(ConnectionError, TimeoutError):
                async with asyncio.timeout(SLOW_S):
                    await self._tell(type="ended", why=self.live.call.why)
        return close

    def _hears(self) -> bool:
        return not self.seat.lost and self.seat.held.gone in HEARS

    async def _tell(self, **message: Any) -> None:
        await self.ws.send_json(message)

    async def _hear(self, held: View) -> Close | None:
        try:
            async with asyncio.timeout(SLOW_S):
                await self._tell(type="held", call=asdict(held))
            while (frame := await self.audio.read()) is not None:
                if not self._hears():
                    return None
                async with asyncio.timeout(SLOW_S):
                    match frame:
                        case Start(rate=rate):
                            self.rate = rate
                            left = self.desk.seconds_left(self.live)
                            await self._tell(type="start", rate=rate, seconds_left=left)
                        case Audio(samples=samples):
                            if self.live.call.over:
                                self.live.sound.late += len(samples) // SAMPLE
                            self.unsent = max(0, self.unsent - len(samples))
                            self.seat.held.samples_in += len(samples) // SAMPLE
                            await self.ws.send_bytes(samples)
                        case Mark(name=name):
                            await self._tell(type="mark", name=name)
        except TimeoutError:
            return TOO_SLOW
        except ConnectionError:
            return None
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
