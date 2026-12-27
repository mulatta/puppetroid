import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from puppetroid.adapter import Connection, calls


@dataclass(eq=False)
class Passage:
    op: str
    held: bool = False
    go: asyncio.Event = field(default_factory=asyncio.Event)
    lost: bool = False
    outcome: Any = None


@dataclass(eq=False)
class Gates:
    waiting: list[Passage] = field(default_factory=list)
    dialing: bool = False
    closing: bool = False
    says: calls.Reason | None = None

    async def hold(self, op: str, held: bool = False) -> Passage:
        passage = Passage(op, held)
        self.waiting.append(passage)
        try:
            await passage.go.wait()
        finally:
            self.waiting.remove(passage)
        if passage.lost:
            raise ConnectionError("the owner was lost before it told of this")
        return passage

    def end(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def end(connection: Connection, call: str, **given: Any) -> Any:
            passage = await self.hold("end", given.get("held", False))
            passage.outcome = await real(connection, call, **given)
            return passage.outcome

        return end

    def audio(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def audio(connection: Connection, call: str, **given: Any) -> Any:
            await self.hold("audio")
            return await real(connection, call, **given)

        return audio

    def answer(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def answer(connection: Connection, call: str, **given: Any) -> Any:
            return self._worded(await real(connection, call, **given))

        return answer

    def dial(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def dial(*args: Any, **given: Any) -> Any:
            outcome = await real(*args, **given)
            if not isinstance(outcome, calls.Unknown):
                await self.hold("dialed")
            return self._worded(outcome)

        return dial

    def _worded(self, outcome: Any) -> Any:
        refused = isinstance(outcome, calls.Failed) and self.says
        return calls.Failed(self.says) if refused else outcome

    def event(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def event(connection: Connection) -> calls.AnyEvent:
            told = await real(connection)
            if isinstance(told, calls.Ended | calls.DialedEnded):
                await self.hold("event")
            elif isinstance(told, calls.Dialing) and self.dialing:
                await self.hold("dialing")
            return told

        return event

    def close(self, real: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
        async def close(audio: calls.CallAudio) -> None:
            try:
                if self.closing:
                    await self.hold("closing")
            finally:
                await real(audio)

        return close
