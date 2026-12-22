import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from ..adapter.frames import Audio, Frame, Start, Stop
from ..adapter.stderr import log
from ..tell import (
    Asked,
    Confirm,
    Ends,
    LinkState,
    Moved,
    Pair,
    Refuse,
    ToHelper,
    Want,
    tell,
)
from .errors import Broken, Refused
from .samples import Pipe, Pump

RETRY = 1
LOOK = 0.02
FINISH = 30
GRACE = 5


@dataclass(frozen=True)
class Phone:
    path: str
    address: str


class Side(Enum):
    HEARD = "source"
    SPOKEN = "sink"


@dataclass(frozen=True)
class Pcm:
    path: str
    device: str
    side: Side
    rate: int | None
    running: bool


class Radio(Protocol):
    async def power(self, on: bool) -> None: ...

    async def forget(self, phone: Phone) -> None: ...

    async def open_window(self, seconds: int) -> None: ...

    async def close_window(self) -> None: ...

    async def connect(self, phone: Phone) -> None: ...

    async def answered(self, phone: Phone) -> bool: ...

    async def open(self, pcm: Pcm) -> Pipe: ...


@dataclass(eq=False)
class Question:
    device: str
    passkey: str
    answer: asyncio.Future[bool]


@dataclass(eq=False)
class Window:
    seconds: int
    question: Question | None = None

    def close(self) -> None:
        if self.question is not None and not self.question.answer.done():
            self.question.answer.set_result(False)


@dataclass(frozen=True)
class Unbonded:
    pass


@dataclass(frozen=True)
class Pairing:
    window: Window
    confirmed: bool


@dataclass(frozen=True)
class Down:
    phone: Phone


@dataclass(frozen=True)
class Away:
    phone: Phone


@dataclass(frozen=True)
class Handshake:
    phone: Phone


@dataclass(frozen=True)
class Idle:
    phone: Phone


@dataclass(frozen=True)
class Carrying:
    phone: Phone
    heard: Pcm
    spoken: Pcm
    rate: int


type State = Unbonded | Pairing | Down | Away | Handshake | Idle | Carrying

NAMES: dict[type[State], LinkState] = {
    Unbonded: LinkState.UNBONDED,
    Pairing: LinkState.PAIRING,
    Down: LinkState.DOWN,
    Away: LinkState.AWAY,
    Handshake: LinkState.HANDSHAKE,
    Idle: LinkState.IDLE,
    Carrying: LinkState.CARRYING,
}


class Link:
    def __init__(
        self, radio: Radio, send: Callable[[Frame], None], host: str, wanted: Want
    ):
        self.radio = radio
        self.send = send
        self.host = host
        self.wanted = wanted
        self.on = False
        self.bonds: dict[str, Phone] = {}
        self.pcms: dict[str, Pcm] = {}
        self.answered: str | None = None
        self.window: Window | None = None
        self.exposed = True
        self.pump: Pump | None = None
        self.why: str | None = None
        self.moved = asyncio.Event()
        self.moved.set()

    def bonded(self, phone: Phone) -> None:
        if phone.path not in self.bonds:
            self.bonds[phone.path] = phone
            self._end_window(None)

    def unbonded(self, device: str) -> None:
        if self.bonds.pop(device, None) is not None:
            self._move("the bond is gone")

    def saw(self, pcm: Pcm) -> None:
        self.pcms[pcm.path] = pcm
        self._move()

    def lost(self, path: str) -> None:
        pcm = self.pcms.pop(path, None)
        if pcm is not None:
            if pcm.device == self.answered:
                self.answered = None
            self._move("the phone is not connected")

    def told(self, message: ToHelper) -> None:
        match message:
            case Want():
                self.wanted = message
                self._move()
            case Pair(seconds):
                self._end_window(None)
                self.window = Window(seconds)
            case Confirm(passkey) if question := self._pending(passkey):
                question.answer.set_result(True)
                self._move()
            case Refuse(passkey) if self._pending(passkey):
                self._end_window("the owner refused the passkey")
            case Confirm() | Refuse():
                log("an answer came for a passkey that nobody asks about")

    def play(self, audio: Audio) -> None:
        if self.pump is not None:
            self.pump.speak(audio.samples)

    async def confirm(self, device: str, passkey: str) -> bool:
        window = self.window
        if window is None or window.question is not None:
            log("a pairing was refused: no window is open for it")
            return False
        answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        window.question = Question(device, passkey, answer)
        self.send(tell(Asked(passkey)))
        return await answer

    def cancelled(self) -> None:
        if self.window is not None and self.window.question is not None:
            self._end_window("the phone ended the pairing")

    def disconnected(self, device: str) -> None:
        question = self.window.question if self.window else None
        if question is not None and question.device == device:
            self._end_window("the phone ended the pairing")

    def admits(self, device: str) -> bool:
        phone = self._phone()
        return phone is not None and device == phone.path and self.wanted is Want.UP

    def _pending(self, passkey: str) -> Question | None:
        question = self.window.question if self.window else None
        if question is None or question.answer.done() or question.passkey != passkey:
            return None
        return question

    def _move(self, why: str | None = None) -> None:
        self.why = why or self.why
        self.moved.set()

    def _end_window(self, why: str | None) -> None:
        if self.window is not None:
            self.window.close()
            self.window = None
        self._move(why)

    def _phone(self) -> Phone | None:
        return next(iter(self.bonds.values())) if len(self.bonds) == 1 else None

    def state(self) -> State:
        if self.window is not None:
            question = self.window.question
            answered = question is not None and question.answer.done()
            return Pairing(self.window, answered)
        phone = self._phone()
        if phone is None:
            return Unbonded()
        if self.wanted is Want.DOWN:
            return Down(phone)
        sides = {
            pcm.side: pcm for pcm in self.pcms.values() if pcm.device == phone.path
        }
        if not self.on or not sides:
            return Away(phone)
        heard, spoken = sides.get(Side.HEARD), sides.get(Side.SPOKEN)
        if heard is None or spoken is None or self.answered != phone.path:
            return Handshake(phone)
        if (
            heard.running
            and spoken.running
            and heard.rate
            and heard.rate == spoken.rate
        ):
            return Carrying(phone, heard, spoken, heard.rate)
        return Idle(phone)

    async def run(self) -> None:
        state: State | None = None
        said: LinkState | None = None
        ends: Ends | None = None
        work: asyncio.Task[None] | None = None
        try:
            while True:
                await self.moved.wait()
                self.moved.clear()
                if work is not None and work.done():
                    work.result()
                phone = self._phone()
                now = Ends(self.host, phone.address if phone else None)
                if now != ends:
                    ends = now
                    self.send(tell(ends))
                if self.state() == state:
                    self.why = None
                    continue
                if work is not None:
                    await _stop(work)
                state = self.state()
                name = NAMES[type(state)]
                if name is LinkState.UNBONDED and self.bonds:
                    self.why = f"{len(self.bonds)} devices are bonded"
                if name is not said or self.why is not None:
                    said = name
                    self.send(tell(Moved(name, self.why)))
                    self.why = None
                work = asyncio.create_task(self._work(state))
                work.add_done_callback(lambda _: self.moved.set())
        finally:
            if work is not None:
                await _stop(work)

    async def _work(self, state: State) -> None:
        try:
            match state:
                case Pairing(window, confirmed):
                    await self._pair(window, confirmed)
                case Unbonded() | Down():
                    await self._close_window()
                    await self._power(False)
                case Away(phone):
                    await self._close_window()
                    await self._power(True)
                    await self._reach(phone)
                case Handshake(phone):
                    await self._greet(phone)
                case Idle():
                    pass
                case Carrying(_, heard, spoken, rate):
                    await self._carry(heard, spoken, rate)
        except Refused as e:
            await asyncio.sleep(GRACE)
            raise Broken(str(e)) from None

    async def _close_window(self) -> None:
        if self.exposed:
            await self.radio.close_window()
            self.exposed = False

    async def _power(self, on: bool) -> None:
        if not on:
            self.on = False
        elif not self.on:
            self.pcms.clear()
            self.answered = None
        await self.radio.power(on)
        self.on = on
        self._move()

    async def _pair(self, window: Window, confirmed: bool) -> None:
        if confirmed:
            await self._close_window()
            await asyncio.sleep(FINISH)
            self._end_window("the phone did not finish the pairing")
            return
        await self._power(True)
        for phone in list(self.bonds.values()):
            await self.radio.forget(phone)
        self.exposed = True
        await self.radio.open_window(window.seconds)
        await asyncio.sleep(window.seconds)
        self._end_window("nobody paired in time")

    async def _reach(self, phone: Phone) -> None:
        reason = ""
        while True:
            try:
                await self.radio.connect(phone)
            except Refused as e:
                if str(e) != reason:
                    reason = str(e)
                    log(f"the phone was not reached: {reason}")
            await asyncio.sleep(RETRY)

    async def _greet(self, phone: Phone) -> None:
        while True:
            with contextlib.suppress(Refused):
                if await self.radio.answered(phone):
                    self.answered = phone.path
                    self._move()
                    return
            await asyncio.sleep(LOOK)

    async def _carry(self, heard: Pcm, spoken: Pcm, rate: int) -> None:
        with (
            contextlib.closing(await self.radio.open(heard)) as source,
            contextlib.closing(await self.radio.open(spoken)) as sink,
        ):
            pump = Pump(source, sink, rate, self.send)
            self.send(Start(rate))
            self.pump = pump
            try:
                await pump.run()
            finally:
                self.pump = None
                self.send(Stop())
                if pump.dropped:
                    log(f"{pump.dropped} chunk(s) came faster than they left")


async def _stop(work: asyncio.Task[None]) -> None:
    work.cancel()
    await asyncio.wait({work})
    if not work.cancelled():
        work.result()
