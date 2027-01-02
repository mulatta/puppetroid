from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from typing import Self

from .audio import Audio, Mark
from .exchange import Contact, Errand, Exchange, NotServed
from .facts import Caller, Seen
from .want import Aim, Ended, How, Lost, NotPlaced, Over, Refused, Unsure, Want

__all__ = [
    "Audio",
    "Call",
    "Contact",
    "Elsewhere",
    "Ended",
    "Line",
    "Lost",
    "Mark",
    "NotHeld",
    "NotPlaced",
    "NotServed",
    "Over",
    "Refused",
    "Ring",
    "Unsure",
]


class NotHeld(Exception):
    def __init__(self, over: Over) -> None:
        super().__init__(over)
        self.over = over


class _Audios:
    def __init__(self, errand: Errand) -> None:
        self._errand = errand

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> Audio:
        errand = self._errand
        await errand.until(
            lambda: errand.offered is not None or errand.over is not None
        )
        if errand.offered is None:
            raise StopAsyncIteration
        audio, errand.offered = errand.offered, None
        return audio


class Call:
    def __init__(self, errand: Errand) -> None:
        assert errand.want.id is not None
        self.id = errand.want.id
        self.audio: AsyncIterator[Audio] = _Audios(errand)
        self._errand = errand

    @property
    def number(self) -> str | None:
        shown = self._errand.shown
        dialed = self._errand.want.number or None
        return dialed if shown is None else shown.number or dialed

    @property
    def caller(self) -> Caller | None:
        shown = self._errand.shown
        return None if shown is None else shown.caller

    @property
    def over(self) -> Over | None:
        return self._errand.over

    async def end(self) -> Over:
        self._errand.aim(Aim.END)
        return await _over(self._errand)


async def _over(errand: Errand) -> Over:
    await errand.until(lambda: errand.over is not None)
    assert errand.over is not None
    return errand.over


@asynccontextmanager
async def _having(
    exchange: Exchange, want: Want, shown: Seen | None = None
) -> AsyncGenerator[Call]:
    errand = exchange.begin(want, shown)
    try:
        await errand.until(lambda: errand.had or errand.over is not None)
        if errand.over is not None:
            raise NotHeld(errand.over)
        yield Call(errand)
    finally:
        errand.aim(Aim.LEAVE)


class _Shown:
    def __init__(self, exchange: Exchange, shown: Seen) -> None:
        self.id = shown.id
        self.number = shown.number
        self.caller = shown.caller
        self._exchange = exchange
        self._shown = shown

    def _want(self, how: How) -> Want:
        return Want(how, self._shown.id, self._shown.run)


class Ring(_Shown):
    def answer(self) -> AbstractAsyncContextManager[Call]:
        return _having(self._exchange, self._want(How.ANSWER), self._shown)

    async def decline(self) -> Over:
        want = self._want(How.DECLINE)
        return await _over(self._exchange.begin(want, self._shown))


class Elsewhere(_Shown):
    def take(self) -> AbstractAsyncContextManager[Call]:
        return _having(self._exchange, self._want(How.TAKE), self._shown)


class Line:
    def __init__(self, url: str, token: str) -> None:
        self._exchange = Exchange(url, token)

    async def __aenter__(self) -> Self:
        await self._exchange.open_up()
        return self

    async def __aexit__(self, kind: type[BaseException] | None, *_: object) -> None:
        await self._exchange.close(kind is None)

    @property
    def contact(self) -> Contact:
        return self._exchange.contact

    async def rings(self) -> AsyncIterator[Ring]:
        async for shown in self._exchange.offers(lambda call: call.free):
            yield Ring(self._exchange, shown)

    async def ringing(self) -> AsyncIterator[list[Ring]]:
        async for known in self._exchange.changes():
            calls = known.calls.values()
            yield [Ring(self._exchange, call) for call in calls if call.free]

    async def elsewhere(self) -> AsyncIterator[Elsewhere]:
        async for shown in self._exchange.offers(self._exchange.is_elsewhere):
            yield Elsewhere(self._exchange, shown)

    def dial(
        self, number: str, key: str | None = None
    ) -> AbstractAsyncContextManager[Call]:
        want = Want(How.DIAL, number=number)
        if key is not None:
            want = replace(want, key=key, sure=False)
        return _having(self._exchange, want)
