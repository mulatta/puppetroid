import asyncio
from collections.abc import AsyncGenerator, Callable, Generator, Mapping
from contextlib import (
    AbstractAsyncContextManager,
    asynccontextmanager,
    contextmanager,
)
from dataclasses import dataclass
from typing import Literal

from puppetroid.call_client.line import Call, Line, NotHeld, Over
from puppetroid_voice.brain import Vendors, cascading
from puppetroid_voice.brief import Brief, Credential, parse
from puppetroid_voice.conversation import Conversation
from puppetroid_voice.feed import Feed
from puppetroid_voice.phone import MOST_STUCK, Attendant, Stuck
from puppetroid_voice.pipeline import conversing
from puppetroid_voice.trace import Stage
from puppetroid_voice.vigil import Patience
from puppetroid_voice.work import Work

KEPT_CALLS = 100
SPEECH = {"stt": "hearing", "tts": "speaking"}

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
    ) -> None:
        self.feed = Feed()
        self._line = line
        self._vendors = vendors
        self._took = took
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
        async with asyncio.TaskGroup() as self._group:
            async for ring in self._line.rings():
                while (
                    self._current is not None
                    or not self._present
                    or not (brief := self._incoming)
                ):
                    await self._news.wait()
                call = Conversation(brief, self.feed.tell, "incoming")
                self._begins(call, ring.answer())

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
        self._calls[call.id] = call
        for old in list(self._calls)[:-KEPT_CALLS]:
            key = self._calls.pop(old).shown["client_key"]
            self._dials.pop(key, None)
        call.give_up = self._group.create_task(self._carries(call, having)).cancel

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
