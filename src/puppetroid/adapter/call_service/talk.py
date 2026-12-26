import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass
from typing import Any

from aiohttp import WSMsgType, web

from puppetroid.adapter.calls import CallAudio
from puppetroid.adapter.frames import MAX_MARK, SAMPLE, Audio, Mark, Start

from .desk import Call, Desk, Seat
from .recordings import Tape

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


class Invalid(Exception):
    pass


async def carry(
    desk: Desk, client: str, id: str, request: web.Request
) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(
        heartbeat=HEARTBEAT_S, compress=False, max_msg_size=MAX_MESSAGE, timeout=CLOSE_S
    )
    if not ws.can_prepare(request):
        raise web.HTTPUpgradeRequired
    take = request.query.get("take") == "true"
    async with desk.attend(client, id, take) as (call, seat, audio):
        await ws.prepare(request)
        close = await Talk(desk, client, call, audio, ws).run(seat)
    if close is not None:
        log.info("call %s: closing the websocket: %s", id, close.reason)
        try:
            async with asyncio.timeout(2 * CLOSE_S):
                await ws.close(code=close.code, message=close.reason.encode())
        except TimeoutError:
            if request.transport is not None:
                request.transport.abort()
    return ws


@dataclass(eq=False)
class Talk:
    desk: Desk
    client: str
    call: Call
    audio: CallAudio
    ws: web.WebSocketResponse
    rate: int | None = None
    unsent: int = 0
    tape: Tape | None = None

    async def run(self, seat: Seat) -> Close | None:
        hearing = asyncio.create_task(self._hear())
        speaking = asyncio.create_task(self._speak())
        outliving = asyncio.create_task(self._outlive())
        replaced = asyncio.create_task(seat.replaced.wait())
        tasks = (hearing, speaking, outliving, replaced)
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            works = (hearing, speaking, outliving)
            gone = TAKEN if seat.taken else REPLACED
            close = next((work.result() for work in works if work.done()), gone)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._shelve()
        if close is OVER:
            with contextlib.suppress(ConnectionError, TimeoutError):
                async with asyncio.timeout(SLOW_S):
                    await self._tell(type="ended", why=self.call.why)
        return close

    def _shelve(self) -> None:
        if self.tape is not None:
            self.desk.recorded(self.tape)
            self.tape = None

    async def _tell(self, **message: Any) -> None:
        await self.ws.send_json(message)

    async def _hear(self) -> Close | None:
        try:
            while (frame := await self.audio.read()) is not None:
                async with asyncio.timeout(SLOW_S):
                    match frame:
                        case Start() if self.call.over.is_set():
                            return OVER
                        case Start(rate=rate):
                            self.rate = rate
                            self._shelve()
                            self.tape = self.desk.record(self.call, self.client, rate)
                            left = self.desk.seconds_left(self.call)
                            await self._tell(type="start", rate=rate, seconds_left=left)
                        case Audio(samples=samples):
                            self.unsent = max(0, self.unsent - len(samples))
                            if self.tape is not None:
                                self.tape.heard(samples)
                            await self.ws.send_bytes(samples)
                        case Mark(name=name):
                            await self._tell(type="mark", name=name)
        except TimeoutError:
            return TOO_SLOW
        except ConnectionError:
            return None
        try:
            await asyncio.wait_for(self.call.over.wait(), OVER_S)
        except TimeoutError:
            return AUDIO_LOST
        return OVER

    async def _outlive(self) -> Close:
        await self.call.over.wait()
        await asyncio.sleep(OVER_S)
        return OVER

    async def _speak(self) -> Close | None:
        async for message in self.ws:
            try:
                with contextlib.suppress(ConnectionError):
                    if message.type is WSMsgType.BINARY:
                        if not self._fits(message.data):
                            return TOO_MUCH
                        self._count(message.data)
                        if self.tape is not None:
                            self.tape.sent(message.data)
                        await self.audio.play(message.data)
                    elif message.type is WSMsgType.TEXT:
                        await self._obey(message.data)
            except Invalid as e:
                return Close(1008, str(e))
        return None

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
            self.call.sound.spoken_s += spoken

    async def _obey(self, text: str) -> None:
        try:
            message = json.loads(text)
        except (ValueError, RecursionError):
            message = None
        match message:
            case {"type": "end"}:
                self.desk.hang_up(self.client, self.call)
            case {"type": "clear"}:
                self._started()
                self.unsent = 0
                if self.tape is not None:
                    self.tape.cleared()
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
