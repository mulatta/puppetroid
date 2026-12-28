import asyncio
import inspect
import logging
import re
from collections import deque
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Iterable
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass, field
from enum import Enum, auto
from functools import partial
from itertools import islice
from os.path import dirname
from types import FrameType, TracebackType
from typing import Any

from puppetroid.call_client.line import (
    Audio,
    Call,
    Ended,
    Line,
    Lost,
    NotHeld,
    Over,
    Unsure,
)
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief
from puppetroid_voice.session import (
    CallId,
    Closing,
    HoldValue,
    Idle,
    Prepared,
    Reason,
    Running,
    Session,
)
from puppetroid_voice.sound import Sound
from puppetroid_voice.speech import Context, Contexts
from puppetroid_voice.trace import Point, Stage, Trace
from puppetroid_voice.work import Work, waits

LEAD_S = 0.25
STALL_S = 1.0
HEARD_AFTER_S = 0.5
END_S = 5.0
SWEEP_S = 1.0
MOST_STUCK = 10
SLOW = "Executing %s took %.3f seconds"
HANDLER = "default_exception_handler"
VALUED = {
    "Exception in callback ": "Exception in callback",
    "Task <": "Task has errored out but its parent task is already completed",
}
CANCELLED = re.compile(
    r"<\w+ cancelled(?: when=\S+)?(?: ((?:[\w.]|<locals>|<lambda>)+)\()?"
)

log = logging.getLogger(__name__)


class Why(Enum):
    GONE = auto()
    SAID = auto()
    FAILED = auto()
    STOPPED = auto()


@dataclass(frozen=True, slots=True)
class Resumed:
    deaf_s: float
    again_s: float


@dataclass(frozen=True, slots=True)
class Spoken:
    context_id: str
    sent: int
    heard: int


@dataclass(frozen=True, slots=True)
class Account:
    rate: int
    spoken: tuple[Spoken, ...]

    @classmethod
    def of(cls, rate: int, contexts: Iterable[Context]) -> "Account":
        return cls(
            rate, tuple(Spoken(one.name, one.sent, one.heard) for one in contexts)
        )


@dataclass(eq=False, slots=True)
class Piece:
    context: Context
    sound: Sound[int]
    begins: bool = field(default=False, init=False)
    went: bool = field(default=False, init=False)
    left: asyncio.Future[bool] | None = field(default=None, init=False)

    @property
    def has_left(self) -> bool:
        return self.left is not None and self.left.done() and self.left.result()


class Talk:
    def __init__(
        self,
        first: Audio,
        others: AsyncIterator[Audio],
        trace: Trace,
        before: "Talk | None" = None,
    ) -> None:
        self.rate = first.rate
        self.seconds_left = first.seconds_left
        self.contexts = Contexts()
        self.after: Audio | None = first
        self.trace = trace
        self.over: asyncio.Future[Why] = asyncio.get_running_loop().create_future()
        self.last_heard = None if before is None else before.last_heard
        self.last_left = self._now()
        self._lost = None if before is None else before.account()
        self._others = others
        self._audio: Audio | None = None
        self._waiting: deque[Piece] = deque()
        self._sent = 0
        self._clearing: asyncio.Task[bool] | None = None
        self._clears = 0
        self._era = 0
        self._ends = 0.0
        self._news = asyncio.Event()

    @property
    def goes_on(self) -> bool:
        return self.after is not None and self.after.rate == self.rate

    @property
    def silent(self) -> bool:
        return not self._waiting

    async def hears(self) -> AsyncGenerator[bytes | Account | Resumed]:
        try:
            if self._lost is not None and self._lost.spoken:
                yield self._lost
            while (audio := self.after) is not None and self.goes_on:
                again_s = self._length_s(one for one in self._waiting if one.went)
                self._begin(audio)
                if self.last_heard is None:
                    self.last_heard = self._now()
                else:
                    yield Resumed(self._now() - self.last_heard, again_s)
                async for samples in audio:
                    self.last_heard = self._now()
                    yield samples
                self._settle()
                self._audio = None
                self._era += 1
                self.after = await anext(self._others, None)
            self.leave(Why.GONE)
        finally:
            self.leave(Why.FAILED)

    async def carry(self) -> None:
        while True:
            await self._until(self._has_more)
            era = self._era
            if self._out_s > STALL_S:
                await self._until(
                    lambda era=era: era != self._era or self._out_s <= STALL_S
                )
                self._ends = self._now() + self._out_s
            if (at := self._ends - LEAD_S) > self._now():
                await self._until(lambda era=era: era != self._era, at)
            if era == self._era:
                await self._write()

    async def say(self, piece: Piece) -> bool:
        if self.over.done() or piece.context.cut:
            return False
        self._waiting.append(piece)
        self._tell()
        await self._until(
            lambda: piece.went or piece not in self._waiting or self.over.done()
        )
        return piece.went

    def cut(self, at: int) -> Account | None:
        self._settle()
        cut = self.contexts.cut(at)
        if cut is None:
            return None
        sent = [*islice(self._waiting, self._sent)]
        self._waiting = deque(one for one in self._waiting if not one.context.cut)
        self._era += 1
        if any(piece.context.cut for piece in sent):
            for piece in self._waiting:
                piece.left = None
            self._sent, self._ends = 0, 0.0
            self._clears += 1
            if self._audio is not None:
                self._clearing = asyncio.create_task(self._audio.clear())
                self._clearing.add_done_callback(self._tell)
        self._tell()
        return Account.of(self.rate, cut)

    def account(self) -> Account:
        waiting = dict.fromkeys(piece.context for piece in self._waiting)
        return Account.of(self.rate, waiting)

    async def silence(self) -> None:
        await self._until(lambda: self.silent or self.over.done())

    async def finish(self) -> None:
        await self.silence()
        self.leave(Why.SAID)

    def leave(self, why: Why) -> None:
        if not self.over.done():
            self.over.set_result(why)
            self._tell()

    def _begin(self, audio: Audio) -> None:
        self._audio, self._sent, self._ends = audio, 0, self._now()
        self._clearing = None
        self._era += 1
        for piece in self._waiting:
            piece.left = None
        self._tell()

    def _has_more(self) -> bool:
        clears = self._clearing is not None and not self._clearing.done()
        return (
            self._audio is not None and not clears and self._sent < len(self._waiting)
        )

    @property
    def _out_s(self) -> float:
        return self._length_s(islice(self._waiting, self._sent))

    def _length_s(self, pieces: Iterable[Piece]) -> float:
        return sum(piece.sound.samples for piece in pieces) / self.rate

    async def _write(self) -> None:
        audio, piece = self._audio, self._waiting[self._sent]
        assert audio is not None
        self._sent += 1
        clears = self._clears
        if not piece.went:
            piece.went, piece.begins = True, not piece.context.sent
            piece.context.sent += piece.sound.samples
        self._ends = max(self._ends, self._now()) + self._length_s([piece])
        self._tell()
        if not await audio.send(piece.sound.pcm) or clears != self._clears:
            return
        left = await audio.mark()
        if audio is self._audio and clears == self._clears:
            piece.left = left
            left.add_done_callback(self._settle)
        if piece.begins:
            self.trace.note(Point.SPOKE)

    def _settle(self, _: object = None) -> None:
        out = enumerate(islice(self._waiting, self._sent), 1)
        left = max((at for at, piece in out if piece.has_left), default=0)
        if not left:
            return
        gone = [self._waiting.popleft() for _ in range(left)]
        self._sent -= left
        for piece in gone:
            piece.context.heard += piece.sound.samples
        self.last_left = self._now()
        self._tell()
        if any(piece.begins for piece in gone):
            self.trace.note(Point.LEFT)

    async def _until(self, ready: Callable[[], bool], at: float | None = None) -> None:
        with suppress(TimeoutError):
            async with asyncio.timeout_at(at):
                while not ready():
                    await self._news.wait()

    def _tell(self, _: object = None) -> None:
        self._news.set()
        self._news = asyncio.Event()

    def _now(self) -> float:
        return asyncio.get_running_loop().time()


type Converse = Callable[[Brief, Talk], Coroutine[Any, Any, None]]


def reason(over: Over | None, why: Why) -> Reason:
    match over:
        case None | Ended("client") if why is not Why.GONE:
            return Reason.FAILED if why is Why.FAILED else Reason.ASKED
        case Ended():
            return Reason.ENDED
        case Lost():
            return Reason.LOST
    return Reason.FAILED


def last(failure: BaseException) -> TracebackType | None:
    at = failure.__traceback__
    while at is not None and at.tb_next is not None:
        at = at.tb_next
    return at


def place(failure: BaseException) -> str:
    at = last(failure)
    where = "" if at is None else f" at {at.tb_frame.f_code.co_qualname}:{at.tb_lineno}"
    return type(failure).__name__ + where


def raised(failure: BaseException) -> str:
    at = last(failure)
    where = "" if at is None else f" in {at.tb_frame.f_code.co_filename}"
    inner = failure.exceptions if isinstance(failure, BaseExceptionGroup) else ()
    within = f" [{', '.join(map(raised, inner))}]" if inner else ""
    return place(failure) + where + within


def tells_no_word(_: asyncio.AbstractEventLoop, told: dict[str, Any]) -> None:
    failure = told.get("exception")
    what = ", ".join(sorted(told)) if failure is None else place(failure)
    aside(partial(log.error, "nobody waited for what failed: %s", what))


def named(thing: object) -> str:
    return getattr(thing, "__qualname__", None) or type(thing).__qualname__


def works(task: asyncio.Task[Any]) -> str:
    return waits(task) or named(task.get_coro())


def ran(handle: object) -> str:
    step = getattr(handle, "_callback", None)
    while isinstance(step, partial):
        step = step.func
    task = getattr(step, "__self__", None)
    if isinstance(task, asyncio.Task):
        return works(task)
    cut = CANCELLED.match(repr(handle)) if step is None else None
    if cut is None:
        return named(step)
    return f"cancelled {cut[1]}" if cut[1] else "a cancelled callback"


def kind(thing: object) -> str:
    if isinstance(thing, asyncio.Task):
        return works(thing)
    if isinstance(thing, asyncio.Handle):
        return ran(thing)
    return type(thing).__qualname__


def given(frame: FrameType | None) -> dict[str, Any]:
    while frame is not None and frame.f_code.co_name != HANDLER:
        frame = frame.f_back
    return {} if frame is None else frame.f_locals.get("context", {})


def tale(told: dict[str, Any]) -> str:
    message = told.get("message") or "Unhandled exception in event loop"
    fixed = next((to for of, to in VALUED.items() if message.startswith(of)), message)
    apart = {"message", "exception", "source_traceback", "handle_traceback"}
    things = [f"{key} {kind(told[key])}" for key in sorted(told.keys() - apart)]
    if made := told.get("source_traceback"):
        ours = [at for at in made if dirname(at.filename) not in asyncio.__path__]
        at = (ours or made)[-1]
        things.append(f"made at {at.name}:{at.lineno} in {at.filename}")
    return ", ".join([fixed, *things])


def keeps_no_word(record: logging.LogRecord) -> bool:
    if record.msg == SLOW and isinstance(record.args, tuple):
        handle = getattr(asyncio.get_running_loop(), "_current_handle", None)
        record.args = (ran(handle), *record.args[1:])
    elif record.funcName == HANDLER:
        record.msg, record.args = tale(given(inspect.currentframe())), None
    elif isinstance(record.args, tuple):
        record.args = tuple(
            raised(one) if isinstance(one, BaseException) else one
            for one in record.args
        )
    failure = record.exc_info[1] if record.exc_info else None
    if failure is not None:
        record.msg, record.exc_info = f"{record.msg}: {raised(failure)}", None
    return True


class Stuck(Exception):
    pass


class Attendant:
    def __init__(
        self,
        brief: Brief,
        converse: Converse,
        tell: Callable[[Session[Talk]], None] = lambda state: None,
        took: Callable[[dict[Stage, float]], None] | None = None,
        stuck: list[Work] | None = None,
    ) -> None:
        self._brief = brief
        self._converse = converse
        self._tell = tell
        self._took = took
        self._stuck = [] if stuck is None else stuck

    async def attend(self, line: Line) -> None:
        async for ring in line.rings():
            await self.talk(ring.answer())
            if len(self._stuck) >= MOST_STUCK:
                raise Stuck(f"the work of {len(self._stuck)} calls does not end")

    async def talk(self, having: AbstractAsyncContextManager[Call]) -> Over:
        loop = asyncio.get_running_loop()
        if loop.get_exception_handler() is None:
            loop.set_exception_handler(tells_no_word)
        logging.getLogger("asyncio").addFilter(keeps_no_word)
        closing: Closing | None = None
        try:
            async with having as call:
                prepared = Idle().prepare(CallId(call.id), self._brief)
                closing = prepared.close(Reason.FAILED)
                self._say(prepared)
                try:
                    closing = await self._talks(call, prepared)
                except asyncio.CancelledError:
                    closing = prepared.close(reason(call.over, Why.STOPPED))
                    raise
        except NotHeld as missed:
            aside(partial(log.info, "no call: %s", missed.over))
            return missed.over
        finally:
            if closing is not None:
                self._say(closing)
                self._say(closing.rest())
        over = call.over or Unsure()
        aside(
            partial(
                log.info, "call %s is over: %s, %s", call.id, closing.reason.value, over
            )
        )
        return over

    async def _talks(self, call: Call, prepared: Prepared) -> Closing:
        state: Prepared | Running[Talk] = prepared
        why, talk = Why.GONE, None
        audio = await anext(call.audio, None)
        while audio is not None and why is Why.GONE:
            talk = Talk(audio, call.audio, Trace(self._took), talk)
            state = prepared.run(HoldValue(audio.hold), talk)
            self._say(state)
            why = await self._converses(call, talk)
            audio = talk.after
        return state.close(reason(call.over, why))

    async def _converses(self, call: Call, talk: Talk) -> Why:
        work = Work(self._converse(self._brief, talk), call.id)
        ending: set[asyncio.Task[None]] = set()
        try:
            await asyncio.wait({work.main, talk.over}, return_when="FIRST_COMPLETED")
            talk.leave(Why.FAILED)
            why = talk.over.result()
            if why is not Why.GONE:
                ending = {asyncio.create_task(self._hang_up(call, why))}
            return why
        finally:
            talk.leave(Why.STOPPED)
            await self._ends(work, ending)

    async def _hang_up(self, call: Call, why: Why) -> None:
        if why is Why.SAID:
            await asyncio.sleep(HEARD_AFTER_S)
        await call.end()

    async def _ends(self, work: Work, ending: set[asyncio.Task[None]]) -> None:
        late = {work.main, *ending}
        try:
            _, late = await asyncio.wait(late, timeout=END_S - SWEEP_S)
            if work.left():
                what = "the conversation of call %s is cut off: %s"
                aside(partial(log.warning, what, work.name, str(work)))
        finally:
            for task in ending & late:
                task.cancel()
            sweeping = asyncio.create_task(self._sweep(work))
            try:
                await asyncio.wait({sweeping})
            finally:
                await sweeping
        for task in ending - late:
            task.result()

    async def _sweep(self, work: Work) -> None:
        works = [*self._stuck, work]
        swept = await asyncio.gather(*(one.sweep(SWEEP_S) for one in works))
        self._stuck[:] = [
            one for one, clean in zip(works, swept, strict=True) if not clean
        ]
        if (failure := work.failure) is not None:
            what = "the conversation of call %s failed: %s"
            aside(partial(log.error, what, work.name, place(failure)))
        for one in self._stuck:
            what = "call %s left work behind that does not end: %s"
            aside(partial(log.error, what, one.name, str(one)))

    def _say(self, state: Session[Talk]) -> None:
        try:
            self._tell(state)
        except Exception as failure:  # noqa: BLE001
            what = "nobody took the state of a call: %s"
            aside(partial(log.error, what, place(failure)))
