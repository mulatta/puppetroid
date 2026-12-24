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
    CancelPairing,
    CarriedNothing,
    Confirm,
    Ends,
    LinkState,
    Moved,
    Pair,
    Refuse,
    Removed,
    ToHelper,
    Want,
    tell,
)
from .errors import Broken, Busy, Refused, Stuck
from .samples import Pipe, Pump

WISH = 10
RETRY = 1
BUSY = 4
LOOK = 0.02
PATIENCE = 30
MAX_PATIENCE = 300
FINISH = 30
GRACE = 5


@dataclass(frozen=True)
class Phone:
    path: str
    address: str


@dataclass(frozen=True)
class Removal:
    phone: Phone
    stranger: bool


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

    async def present(self) -> None: ...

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
    confirmed: str | None = None

    def close(self) -> None:
        if self.question is not None and not self.question.answer.done():
            self.question.answer.set_result(False)


@dataclass(frozen=True)
class Unbonded:
    strangers: frozenset[Phone]


@dataclass(frozen=True)
class Pairing:
    window: Window
    confirmed: str | None


@dataclass(frozen=True)
class Down:
    phone: Phone
    strangers: frozenset[Phone]


@dataclass(frozen=True)
class Away:
    phone: Phone
    attempt: int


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
        self.on = False
        self.bonds: dict[str, Phone] = {}
        self.strangers: dict[str, Removal] = {}
        self.strange = asyncio.Event()
        self.expelling = asyncio.Lock()
        self.pcms: dict[str, Pcm] = {}
        self.answered: str | None = None
        self.near: set[str] = set()
        self.reaching = False
        self.attempt = 0
        self.afresh = 0.0
        self.unheard = False
        self.patience: asyncio.TimerHandle | None = None
        self.window: Window | None = None
        self.exposed = True
        self.pump: Pump | None = None
        self.said: LinkState | None = None
        self.why: str | None = None
        self.moved = asyncio.Event()
        self.expiry: asyncio.TimerHandle | None = None
        self._want(wanted)

    def found(self, phone: Phone) -> None:
        self.bonds[phone.path] = phone
        self._move()

    def bonded(self, phone: Phone) -> None:
        if phone.path in self.bonds or phone.path in self.strangers:
            return
        if self.window is not None and self.window.confirmed == phone.path:
            self.bonds[phone.path] = phone
            self._end_window(None)
            return
        self.strangers[phone.path] = Removal(phone, stranger=True)
        self.strange.set()
        self._move()

    def unbonded(self, device: str) -> None:
        removal = self.strangers.pop(device, None)
        if removal is not None:
            if removal.stranger:
                log("a bond that the owner did not confirm is removed")
                self.send(tell(Removed()))
            self._move()
        elif self.bonds.pop(device, None) is not None:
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
                if message is Want.UP and self.wanted is Want.DOWN:
                    self.said = None
                self._want(message)
            case CancelPairing():
                self._end_window(None)
            case Pair(seconds):
                for path, phone in self.bonds.items():
                    self.strangers[path] = Removal(phone, stranger=False)
                self.bonds = {}
                self._end_window(None)
                self.window = Window(seconds)
            case Confirm(passkey) if self.window and (
                question := self._pending(passkey)
            ):
                self.window.confirmed = question.device
                question.answer.set_result(True)
                self._move()
            case Refuse(passkey) if self._pending(passkey):
                self._end_window("the owner refused the passkey")
            case Confirm() | Refuse():
                log("an answer came for a passkey that nobody asks about")
            case CarriedNothing():
                self._carried_nothing()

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

    def connected(self, device: str) -> None:
        if device not in self.near:
            self.near.add(device)
            self._move()

    def disconnected(self, device: str) -> None:
        if device in self.near:
            self.near.remove(device)
            self._move()
        question = self.window.question if self.window else None
        if question is not None and question.device == device:
            self._end_window("the phone ended the pairing")

    def _want(self, wanted: Want) -> None:
        self.wanted = wanted
        if self.expiry is not None:
            self.expiry.cancel()
            self.expiry = None
        if wanted is Want.UP:
            loop = asyncio.get_running_loop()
            self.expiry = loop.call_later(WISH, self._expire)
        self._move()

    def _expire(self) -> None:
        self.wanted = Want.DOWN
        self._move("the owner did not repeat its wish for the link")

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
            return Pairing(self.window, self.window.confirmed)
        phone = self._phone()
        strangers = frozenset(r.phone for r in self.strangers.values())
        if phone is None:
            return Unbonded(strangers)
        if self.wanted is Want.DOWN:
            return Down(phone, strangers)
        sides = {
            pcm.side: pcm for pcm in self.pcms.values() if pcm.device == phone.path
        }
        if not self.on or not sides:
            return Away(phone, self.attempt)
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
        active: State | None = None
        ends: Ends | None = None
        work: asyncio.Task[None] | None = None
        try:
            while True:
                await self.moved.wait()
                self.moved.clear()
                if work is not None and work.done():
                    work.result()
                phone = self._phone()
                if phone is None and ends is not None and ends.phone is not None:
                    # BlueZ drops the devices of a controller that went away before the controller.
                    await self.radio.present()
                    phone = self._phone()
                now = Ends(self.host, phone.address if phone else None)
                if now != ends:
                    ends = now
                    self.send(tell(ends))
                state = self.state()
                if state == active:
                    self.why = None
                else:
                    if work is not None:
                        await _stop(work)
                        state = self.state()
                    active = state
                    if isinstance(state, Unbonded) and self.bonds:
                        self.why = f"{len(self.bonds)} devices are bonded"
                    work = asyncio.create_task(self._work(state))
                    work.add_done_callback(lambda _: self.moved.set())
                self._watch(state)
                name = NAMES[type(state)]
                if name is not self.said or self.why is not None:
                    self.said = name
                    self.send(tell(Moved(name, self.why)))
                    self.why = None
        finally:
            if work is not None:
                await _stop(work)

    def _watch(self, state: State) -> None:
        match state:
            case Handshake():
                waits = True
            case Away(phone):
                waits = self.reaching or phone.path in self.near
            case Idle() | Carrying() if self.unheard:
                waits = False
            case _:
                waits = False
                self._settle()
        if waits and self.patience is None:
            seconds = self._limit()
            loop = asyncio.get_running_loop()
            self.patience = loop.call_later(seconds, self._run_out, seconds)
        elif not waits and self.patience is not None:
            self.patience.cancel()
            self.patience = None

    def _limit(self) -> int:
        return min(PATIENCE * 2**self.attempt, MAX_PATIENCE)

    def _settle(self) -> None:
        self.attempt = 0
        self.unheard = False

    def _run_out(self, seconds: int) -> None:
        self.patience = None
        self._start_afresh(f"nothing answered for {seconds} s, so the radio goes off")

    def _carried_nothing(self) -> None:
        if not isinstance(self.state(), Idle | Carrying):
            return
        ago = asyncio.get_running_loop().time() - self.afresh
        if self.attempt and ago < self._limit():
            log(
                "a call heard nothing again, and the radio stays on: "
                f"it went off {round(ago)} s ago, and the limit is {self._limit()} s"
            )
            return
        self.unheard = True
        self._start_afresh("a call heard nothing over the link, so the radio goes off")

    def _start_afresh(self, why: str) -> None:
        self.on = False
        self.attempt += 1
        self.afresh = asyncio.get_running_loop().time()
        self._move(why)

    async def expel(self) -> None:
        while True:
            await self.strange.wait()
            self.strange.clear()
            if self.on:
                await self._expel()

    async def _expel(self) -> None:
        async with self.expelling:
            for removal in list(self.strangers.values()):
                try:
                    await self.radio.forget(removal.phone)
                except Refused:
                    await asyncio.sleep(RETRY)
                    if self.on and removal.phone.path in self.strangers:
                        raise

    async def _work(self, state: State) -> None:
        try:
            match state:
                case Pairing(window, confirmed):
                    await self._pair(window, confirmed)
                case Unbonded(strangers) | Down(_, strangers):
                    await self._close_window()
                    # BlueZ removes no bond while the radio is off.
                    if strangers:
                        await self._power(True)
                    await self._power(False)
                case Away(phone, _):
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
            self.near.clear()
            self.answered = None
            await self.radio.power(False)
        await self.radio.power(on)
        self.on = on
        self._move()
        if on:
            await self._expel()

    async def _pair(self, window: Window, confirmed: str | None) -> None:
        if confirmed is not None:
            await self._close_window()
            await asyncio.sleep(FINISH)
            self._end_window("the phone did not finish the pairing")
            return
        await self._power(True)
        self.exposed = True
        await self.radio.open_window(window.seconds)
        await asyncio.sleep(window.seconds)
        self._end_window("nobody paired in time")

    async def _reach(self, phone: Phone) -> None:
        loop = asyncio.get_running_loop()
        reason, busy = "", 0
        away: float | None = None
        while True:
            self._reaches(True)
            began = loop.time()
            try:
                await self.radio.connect(phone)
                busy, away = 0, None
            except Refused as e:
                busy = busy + 1 if isinstance(e, Busy) else 0
                if str(e) != reason:
                    reason = str(e)
                    log(f"the phone was not reached: {reason}")
                if busy == BUSY:
                    raise Stuck("BlueZ is stuck, and systemd starts it again") from None
                now = loop.time()
                if busy or phone.path in self.near or now - began >= PATIENCE:
                    away = None
                elif away is None:
                    away = began
                elif now - away >= PATIENCE:
                    self._settle()
            finally:
                self._reaches(False)
            await asyncio.sleep(RETRY)

    def _reaches(self, reaching: bool) -> None:
        self.reaching = reaching
        self._move()

    async def _greet(self, phone: Phone) -> None:
        loop = asyncio.get_running_loop()
        began = loop.time()
        while True:
            with contextlib.suppress(Refused):
                if await self.radio.answered(phone):
                    self.answered = phone.path
                    self._move()
                    return
            await asyncio.sleep(max(LOOK, (loop.time() - began) / 50))

    async def _carry(self, heard: Pcm, spoken: Pcm, rate: int) -> None:
        with (
            contextlib.closing(await self.radio.open(heard)) as source,
            contextlib.closing(await self.radio.open(spoken)) as sink,
        ):
            pump = Pump(source, sink, rate, self._hear)
            self.send(Start(rate))
            self.pump = pump
            try:
                await pump.run()
            finally:
                self.pump = None
                self.send(Stop())
                if pump.dropped:
                    log(f"{pump.dropped} chunk(s) came faster than they left")

    def _hear(self, audio: Frame) -> None:
        self._settle()
        self.send(audio)


async def _stop(work: asyncio.Task[None]) -> None:
    work.cancel()
    await asyncio.wait({work})
    if not work.cancelled():
        work.result()
