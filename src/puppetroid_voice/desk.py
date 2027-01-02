import asyncio
from collections.abc import AsyncGenerator, Callable, Generator, Iterable, Mapping
from contextlib import (
    AbstractAsyncContextManager,
    asynccontextmanager,
    contextmanager,
)
from dataclasses import dataclass, replace
from time import time
from typing import Literal

from puppetroid.call_client.line import Call, Line, NotHeld, Over, Ring
from puppetroid_voice.brain import Part, Vendors, cascading
from puppetroid_voice.brief import Brief, Credential, parse
from puppetroid_voice.conversation import Conversation
from puppetroid_voice.feed import Feed
from puppetroid_voice.note import Note, Noted
from puppetroid_voice.phone import MOST_STUCK, Attendant, Stuck
from puppetroid_voice.pipeline import conversing
from puppetroid_voice.trace import Stage
from puppetroid_voice.vigil import Patience
from puppetroid_voice.work import Work

KEPT_CALLS = 100
SPEECH: dict[Part, str] = {"stt": "hearing", "tts": "speaking"}

type Error = Literal[
    "invalid_request",
    "not_found",
    "method_not_allowed",
    "wrong_version",
    "taken",
    "no_agent",
    "lost_place",
    "busy",
    "idempotency_conflict",
    "out_of_place",
    "too_large",
    "failed",
    "unavailable",
]


class Declined(Exception):
    def __init__(
        self,
        error: Error,
        message: str,
        field: str | None = None,
        at: int | None = None,
    ) -> None:
        super().__init__(message)
        self.error: Error = error
        self.message = message
        self.field = field
        self.at = at


@dataclass(frozen=True, slots=True)
class Dialed:
    number: str
    brief: object
    call: Conversation


class Desk:
    def __init__(
        self,
        line: Line,
        vendors: Vendors,
        took: Callable[[dict[Stage, float]], None] | None = None,
        note: Note | None = None,
    ) -> None:
        self.feed = Feed()
        self._line = line
        self._vendors = vendors
        self._took = took
        self._note = note or Note(None)
        self._rings: dict[str, Noted] = {}
        self._held: set[str] = set()
        self._missed: list[Noted] = []
        self._telling: asyncio.Task[None] | None = None
        self._keys: Mapping[str, Credential] = {}
        self._incoming: Brief | None = None
        self._present = False
        self._leaving: asyncio.TimerHandle | None = None
        self._current: Conversation | None = None
        self._calls: dict[str, Conversation] = {}
        self._dials: dict[str, Dialed] = {}
        self._stuck: list[Work] = []
        self._news = asyncio.Event()

    @property
    def begins_at(self) -> int:
        current = self._current
        if current is None or not current.began_at:
            return self.feed.last
        return current.began_at - 1

    async def run(self) -> None:
        self._rings = {one.id: one for one in self._note.read()}
        async with asyncio.TaskGroup() as self._group:
            self._group.create_task(self._follows_rings())
            async for ring in self._line.rings():
                self._sees([ring])
                await self._answers(ring)

    async def _answers(self, ring: Ring) -> None:
        while True:
            while (brief := self._answering()) is None:
                await self._news.wait()
            noted = self._rings.get(ring.id)
            if noted is None or noted.told:
                return
            self._held.add(ring.id)
            fault = await self._vendors.fault(brief)
            if self._answering() is brief:
                break
            self._frees(noted)
        call = Conversation(
            brief, self.feed.tell, "incoming", ring.number, began=noted.time
        )
        if fault is None:
            self._begins(call, ring.answer())
            return
        if self._frees(noted):
            return
        self._keeps(call)
        call.misses("not_answered", fault)
        self._rings[ring.id] = replace(noted, told=True)
        self._notes()

    def _frees(self, noted: Noted) -> bool:
        self._held.discard(noted.id)
        if noted.id in self._rings:
            return False
        self._misses([noted])
        return True

    async def _follows_rings(self) -> None:
        async for rings in self._line.ringing():
            self._sees(rings)
            there = {ring.id for ring in rings}
            self._misses(
                one
                for id, one in self._rings.items()
                if id not in there and not one.told and id not in self._held
            )
            self._rings = {id: self._rings[id] for id in there}
            self._held &= there
            self._notes()

    def _misses(self, over: Iterable[Noted]) -> None:
        self._missed += over
        if self._missed and (self._telling is None or self._telling.done()):
            self._telling = self._group.create_task(self._tells_missed())
        self._notes()

    def _sees(self, rings: list[Ring]) -> None:
        for ring in rings:
            self._rings.setdefault(ring.id, Noted(ring.id, ring.number, int(time())))
        self._notes()

    def _notes(self) -> None:
        self._note.write([*self._missed, *self._rings.values()])

    async def _tells_missed(self) -> None:
        while self._missed:
            while (brief := self._answering()) is None:
                await self._news.wait()
            ring = self._missed.pop(0)
            call = Conversation(
                brief, self.feed.tell, "incoming", ring.number, began=ring.time
            )
            self._keeps(call)
            call.misses("missed")
            self._notes()

    def _incoming_now(self) -> Brief | None:
        return self._incoming if self._present else None

    def _answering(self) -> Brief | None:
        return None if self._current else self._incoming_now()

    def welcomes(self, keys: Mapping[str, Credential], incoming: object) -> None:
        self._refuses_a_second()
        brief = None if incoming is None else self._brief(incoming, keys, "incoming")
        self._keys, self._incoming = keys, brief
        self._tell()

    @contextmanager
    def listening(self) -> Generator[None]:
        self._refuses_a_second()
        self._present = True
        if self._leaving is not None:
            self._leaving.cancel()
        self._tell()
        try:
            yield
        finally:
            self._present = False
            if self._current is not None:
                gone_s = self._current.brief.patience.gone_s
                loop = asyncio.get_running_loop()
                self._leaving = loop.call_later(gone_s, self._gone, self._current)

    async def dials(self, client_key: str, number: str, data: object) -> Conversation:
        if (known := self._dialed(client_key, number, data)) is not None:
            return known
        if part := await self._vendors.fault(self._dialable(data)):
            raise Declined(
                "unavailable",
                f"the speech server for {SPEECH[part]} does not work,"
                " so nobody was called",
            )
        if (known := self._dialed(client_key, number, data)) is not None:
            return known
        brief = self._dialable(data)
        call = Conversation(brief, self.feed.tell, "outgoing", number, client_key)
        self._dials[client_key] = Dialed(number, data, call)
        self._begins(call, self._line.dial(number, client_key))
        return call

    def call(self, id: str) -> Conversation:
        if id not in self._calls:
            raise Declined("not_found", "there is no such call in this run")
        return self._calls[id]

    def _dialed(
        self, client_key: str, number: str, data: object
    ) -> Conversation | None:
        if (dialed := self._dials.get(client_key)) is None:
            return None
        if (dialed.number, dialed.brief) != (number, data):
            raise Declined(
                "idempotency_conflict",
                "this client_key was used for another number or another brief,"
                " so make up a new one for a new call",
                "client_key",
            )
        return dialed.call

    def _dialable(self, data: object) -> Brief:
        if not self._present:
            raise Declined("no_agent", "open the events first, or nobody would answer")
        brief = self._brief(data, self._keys, "brief")
        if self._current is not None:
            raise Declined("busy", "a call is on, so dial again when it is over")
        if self._line.contact.state != "connected":
            raise Declined("unavailable", "the call service is not reached")
        return brief

    def _refuses_a_second(self) -> None:
        if self._present:
            raise Declined("taken", "another client is the agent and reads the events")

    def _brief(self, data: object, keys: Mapping[str, Credential], path: str) -> Brief:
        brief = parse(data, keys, path)
        self._vendors.cascade(brief, path)
        return brief

    def _begins(
        self, call: Conversation, having: AbstractAsyncContextManager[Call]
    ) -> None:
        self._current = call
        self._keeps(call)
        call.give_up = self._group.create_task(self._carries(call, having)).cancel

    def _keeps(self, call: Conversation) -> None:
        self._calls[call.id] = call
        for old in list(self._calls)[:-KEPT_CALLS]:
            key = self._calls.pop(old).shown["client_key"]
            self._dials.pop(key, None)

    async def _carries(
        self, call: Conversation, having: AbstractAsyncContextManager[Call]
    ) -> None:
        over: Over | None = None

        @asynccontextmanager
        async def held() -> AsyncGenerator[Call]:
            nonlocal over
            try:
                async with having as line:
                    call.holds(line)
                    try:
                        yield line
                    finally:
                        over = line.over
            except NotHeld as missed:
                over = missed.over
                raise

        waits = call.brief.patience
        attendant = Attendant(
            call.brief,
            conversing(
                cascading(call, self._vendors),
                Patience(waits.answer_s, waits.quiet_s, ends=False),
            ),
            call.takes,
            self._took,
            self._stuck,
        )
        stopped = True
        try:
            await attendant.talk(held())
            stopped = False
        finally:
            call.ends(over, stopped)
            self._current = None
            self._tell()
        if len(self._stuck) >= MOST_STUCK:
            raise Stuck(f"the work of {len(self._stuck)} calls does not end")

    def _gone(self, call: Conversation) -> None:
        if call is self._current:
            call.finish("agent_gone")

    def _tell(self) -> None:
        self._news.set()
        self._news = asyncio.Event()
