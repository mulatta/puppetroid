import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol

from .adapter.frames import (
    SAMPLE,
    Audio,
    Carried,
    Clear,
    Frame,
    Given,
    Mark,
    Start,
    Stop,
)
from .tell import CarriedNothing, tell

WAIT = 10
UNATTENDED = 10
MAX_UNSENT = 60
MAX_MARKS = 1000

type Refusal = Literal["busy", "no_audio_link"]
type Cause = Literal["audio_link", "unattended", "link", "limit"]
type HangUp = Callable[[Cause, str], None]


class Lost(Exception):
    pass


class End(Protocol):
    def send(self, frame: Frame) -> bool: ...

    def close(self) -> None: ...

    def abort(self) -> None: ...


class Unsent:
    def __init__(self, rate: int):
        self.rate = rate
        self.room = MAX_UNSENT * rate * SAMPLE
        self.marks = 0
        self.waiting: deque[bytes | Mark] = deque()

    def add(self, samples: bytes) -> None:
        if len(samples) > self.room:
            raise Lost(f"it sent more than {MAX_UNSENT} s of audio that has not left")
        self.room -= len(samples)
        self.waiting.append(samples)

    def mark(self, mark: Mark) -> list[Mark]:
        if not self.waiting:
            return [mark]
        if self.marks == MAX_MARKS:
            raise Lost(f"it sent more than {MAX_MARKS} marks that have not left")
        self.marks += 1
        self.waiting.append(mark)
        return []

    def clear(self) -> list[Mark]:
        marks = [item for item in self.waiting if isinstance(item, Mark)]
        self.room += sum(len(i) for i in self.waiting if isinstance(i, bytes))
        self.marks = 0
        self.waiting.clear()
        return marks

    def take(self, size: int) -> tuple[bytes, list[Mark]]:
        taken = bytearray()
        marks: list[Mark] = []
        while self.waiting:
            match self.waiting[0]:
                case Mark() as mark:
                    marks.append(mark)
                    self.waiting.popleft()
                case _ if len(taken) == size:
                    break
                case bytes() as samples:
                    need = size - len(taken)
                    taken += samples[:need]
                    if len(samples) > need:
                        self.waiting[0] = samples[need:]
                    else:
                        self.waiting.popleft()
        self.room += len(taken)
        self.marks -= len(marks)
        return bytes(taken), marks


class State(Enum):
    WAITING = "no audio yet"
    CARRYING = "carrying"
    ENDED = "ended"


@dataclass(eq=False)
class CallAudio:
    state: State = State.WAITING
    talk: "Talk | None" = None
    carried: int | None = None
    lost: Cause | None = None

    def release(self) -> None:
        talk, self.talk = self.talk, None
        if talk is not None and talk.end is not None:
            talk.sum()
            talk.end.close()

    def finish(self) -> None:
        self.state = State.ENDED
        self.release()


@dataclass(eq=False)
class Talk:
    call: CallAudio
    left: Callable[[CallAudio], None]
    allowed: Callable[[], bool]
    given: bool = False
    control: object = None
    end: End | None = None
    unsent: Unsent | None = None
    carried: int = 0
    summed: bool = False

    def begin(self, end: End) -> None:
        if self.call.talk is self:
            self.end = end
        else:
            end.close()

    def close(self) -> None:
        if self.call.talk is self:
            self.call.talk = None
            self.left(self.call)
        self.sum()

    def sum(self) -> None:
        if self.given and self.end is not None and not self.summed:
            self.summed = True
            self.end.send(Carried(self.carried))

    def shut(self) -> None:
        self.close()
        if self.end is not None:
            self.end.close()

    def drop(self) -> None:
        end, self.end = self.end, None
        self.close()
        if end is not None:
            end.abort()

    def told(self, frame: Frame) -> None:
        if self.call.talk is not self or self.end is None:
            return
        if self.unsent is None:
            raise Lost("it sent a frame before start")
        marks: list[Mark] = []
        match frame:
            case Audio(samples):
                self.unsent.add(samples)
            case Mark():
                marks = self.unsent.mark(frame)
            case Clear():
                marks = self.unsent.clear()
            case _:
                raise Lost(
                    "it sent a frame that only the owner or the audio link sends"
                )
        for mark in marks:
            self.end.send(mark)


@dataclass(eq=False)
class Link:
    end: End
    rate: int | None = None


class Turn(Enum):
    CARRIES = "carries"
    WAITS = "waits for another call"
    LEFT_ON_HOLD = "on hold, and no other call explains it"


@dataclass
class Live:
    call: CallAudio
    hang_up: HangUp
    since: float
    silent: asyncio.TimerHandle
    unattended: asyncio.TimerHandle | None = None

    def attend(self) -> None:
        if self.unattended is not None:
            self.unattended.cancel()
            self.unattended = None

    def stop(self) -> None:
        self.silent.cancel()
        self.attend()


class Line:
    def __init__(self) -> None:
        self.link: Link | None = None
        self.live: Live | None = None
        self.turn = Turn.CARRIES

    def take(self, turn: Turn) -> None:
        if turn is not self.turn and self.live is not None:
            self.live.since = asyncio.get_running_loop().time()
        self.turn = turn

    def plug(self, end: End) -> Link | None:
        if self.link is not None:
            return None
        self.link = Link(end)
        return self.link

    def unplug(self, link: Link | None) -> None:
        if link is None or link is not self.link:
            return
        self.link = None
        link.end.close()
        self._drop()

    def close(self) -> None:
        self._lose("audio_link", "the config changed its audio link")
        self.unplug(self.link)

    def received(self, link: Link, frame: Frame) -> None:
        if link is not self.link:
            return
        match frame:
            case Start(rate) if link.rate is None:
                link.rate = rate
            case Audio(samples) if link.rate is not None:
                self._exchange(link.end, link.rate, samples)
            case Stop() if link.rate is not None:
                link.rate = None
                self._drop()
            case _:
                raise Lost("it sent a frame out of turn")

    def _drop(self) -> None:
        if self.turn is Turn.CARRIES:
            self._lose("audio_link", "the audio link dropped")

    def _exchange(self, end: End, rate: int, samples: bytes) -> None:
        size = len(samples)
        live = self.live
        if live is None or self.turn is not Turn.CARRIES:
            end.send(Audio(bytes(size)))
            return
        call = live.call
        live.since = asyncio.get_running_loop().time()
        call.state = State.CARRYING
        call.carried = (call.carried or 0) + size
        talk = call.talk
        if talk is not None and talk.unsent is not None and talk.unsent.rate != rate:
            talk.shut()
            talk = None
        if talk is None or talk.end is None:
            end.send(Audio(bytes(size)))
            return
        if talk.unsent is None:
            talk.unsent = Unsent(rate)
            talk.end.send(Start(rate))
        left, marks = talk.unsent.take(size)
        took = end.send(Audio(left.ljust(size, b"\0")))
        if took and left and talk.given:
            talk.end.send(Given(left))
        talk.end.send(Audio(samples))
        talk.carried += size // SAMPLE
        for mark in marks:
            talk.end.send(mark)

    def began(self, call: CallAudio, hang_up: HangUp) -> None:
        if self.live is not None and self.live.call is call:
            return
        call.carried = 0
        loop = asyncio.get_running_loop()
        silent = loop.call_later(WAIT, self._check_silence)
        self.live = Live(call, hang_up, loop.time(), silent)
        if call.talk is None:
            self._left(call)

    def _check_silence(self) -> None:
        live = self.live
        if live is None:
            return
        loop = asyncio.get_running_loop()
        waits = self.turn is Turn.WAITS
        left = WAIT if waits else live.since + WAIT - loop.time()
        if left > 0:
            live.silent = loop.call_later(left, self._check_silence)
        elif self.turn is Turn.LEFT_ON_HOLD:
            self._lose("audio_link", f"it was left on hold for {WAIT} s")
        else:
            if self.link is not None:
                self.link.end.send(tell(CarriedNothing()))
            self._lose("audio_link", f"the audio link carried nothing for {WAIT} s")

    def finished(self, call: CallAudio) -> None:
        if self.live is not None and self.live.call is call:
            self.live.stop()
            self.live = None
        call.finish()

    def lose(self, call: CallAudio, cause: Cause) -> None:
        call.lost = cause
        self.finished(call)

    def _left(self, call: CallAudio) -> None:
        live = self.live
        if live is not None and live.call is call:
            live.unattended = asyncio.get_running_loop().call_later(
                UNATTENDED,
                self._lose,
                "unattended",
                f"it had no audio connection for {UNATTENDED} s",
            )

    def _lose(self, cause: Cause, why: str) -> None:
        live = self.live
        if live is not None:
            self.lose(live.call, cause)
            live.hang_up(cause, why)

    def open(
        self,
        call: CallAudio,
        allowed: Callable[[], bool],
        given: bool = False,
        control: object = None,
    ) -> Talk | Refusal:
        if call.talk is not None:
            return "busy"
        if self.link is None or call.state is State.ENDED:
            return "no_audio_link"
        if self.live is not None and self.live.call is call:
            self.live.attend()
        call.talk = Talk(call, self._left, allowed, given, control)
        return call.talk
