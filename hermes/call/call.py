import asyncio
from collections.abc import AsyncIterator
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Literal

import aiohttp

from .gateway import Hermes, attached
from .settings import Settings
from .voice import Then, Voice, connected

LINE = "puppetroid-call-line"
STOP_S = 10
BROKEN = (OSError, aiohttp.ClientError)


@dataclass(frozen=True, slots=True)
class Job:
    key: str
    number: str
    purpose: str
    first: str
    chat: str


@dataclass(slots=True)
class Answer:
    turn: int
    asked: str
    at: int = 0
    unsent: str = ""
    then: Then | Literal["hang_up"] = "more"
    segment: int = 0
    offset: int = 0
    has_gap: bool = False

    @property
    def is_over(self) -> bool:
        return self.then in ("end", "hang_up")

    def takes(self, text: str, segment: int, offset: int) -> None:
        if offset != (self.offset if segment == self.segment else 0):
            self.then, self.has_gap = "end", True
            return
        # Hermes counts the offset in UTF-16 code units.
        units = len(text.encode("utf-16-le", "surrogatepass")) // 2
        self.segment, self.offset = segment, offset + units
        self.unsent += text
        self.then = "more"


class Call:
    def __init__(
        self, job: Job, id: str, session: str, note: str, voice: Voice, hermes: Hermes
    ) -> None:
        self._job = job
        self._id = id
        self._session = session
        self._note = note
        self._voice = voice
        self._hermes = hermes
        self._answer: Answer | None = None
        self._before: list[str] = []
        self._submission = ""
        self._admission: str | None = None
        self._generation = 0
        self._started = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._news = asyncio.Event()

    def told(self, event: dict[str, Any]) -> None:
        kind, payload = event["type"], event.get("payload") or {}
        answer = self._answer
        if (
            kind == "message.start"
            and payload.get("user_submission_id") == self._submission
        ):
            self._admission = event["admission_id"]
            self._generation = event["execution_generation"]
            self._started.set()
        if self._admission is None or event.get("admission_id") != self._admission:
            return
        if kind == "message.complete":
            self._idle.set()
        if answer is None or answer.is_over:
            return
        if kind == "message.delta" and payload.get("text"):
            answer.takes(payload["text"], payload["segment"], payload["offset"])
        elif kind == "tool.start":
            answer.then = "hang_up" if payload["name"] == "call_end" else "pause"
        elif kind == "message.complete":
            answer.then = "end"
        else:
            return
        self._news.set()

    async def write(self) -> None:
        while True:
            await self._news.wait()
            self._news.clear()
            if (answer := self._answer) is None:
                continue
            at, text, then = answer.at, answer.unsent, answer.then
            answer.at, answer.unsent = at + len(text), ""
            hangs_up = then == "hang_up"
            await self._voice.say(
                self._id, answer.turn, at, text, "end" if hangs_up else then
            )
            if hangs_up:
                await self._voice.end(self._id)

    async def follow(
        self, events: AsyncIterator[tuple[str, dict[str, Any]]]
    ) -> dict[str, Any]:
        async for name, told in events:
            if name == "call" and told["id"] == self._id:
                if told["state"] == "ended":
                    return told
                self._before = [
                    one["text"] for one in told["record"] if one["who"] == "person"
                ]
            elif name == "heard" and told["turn"] == 0:
                if not told["whole"]:
                    self._before.append(self._note.format(heard=told["text"]))
            elif name == "turn":
                await self._ask(told["turn"], told["text"])
            elif name == "heard" and self._answer is not None:
                await self._hear(self._answer, told["text"], told["whole"])
        raise ConnectionError("the voice program closed the events")

    async def stop(self) -> None:
        async with asyncio.timeout(STOP_S):
            if self._idle.is_set():
                return
            await self._started.wait()
            if not self._idle.is_set():
                await self._hermes.ask(
                    "session.interrupt",
                    session_id=self._session,
                    execution_generation=self._generation,
                )

    async def _ask(self, turn: int, text: str) -> None:
        async with asyncio.timeout(STOP_S):
            await self._idle.wait()
        asked = "\n".join(filter(None, (*self._before, text)))
        self._before = []
        self._answer = Answer(turn, asked)
        self._submission = f"{self._job.key}-{turn}"
        self._admission = None
        self._started.clear()
        self._idle.clear()
        await self._hermes.ask(
            "prompt.submit",
            session_id=self._session,
            submission_id=self._submission,
            text=asked,
        )

    async def _hear(self, answer: Answer, heard: str, whole: bool) -> None:
        self._answer = None
        if whole and answer.is_over and not answer.has_gap:
            return
        # Hermes can drop a turn from its memory that was stopped before a word of the answer came.
        has_words = answer.at > 0 or answer.unsent != ""
        self._before = [self._note.format(heard=heard) if has_words else answer.asked]
        await self.stop()


async def hold(
    job: Job, settings: Settings, keys: dict[str, str], placed: Future[None]
) -> dict[str, Any]:
    texts = settings.texts
    async with (
        connected(settings.socket) as voice,
        attached(settings.profile) as hermes,
        asyncio.TaskGroup() as group,
    ):
        reading = group.create_task(hermes.read())
        prompt = texts["brief"].format(
            number=job.number, purpose=job.purpose, first=job.first
        )
        session = await hermes.ask(
            "session.create",
            request_id=job.key,
            source="tool",
            toolsets=[LINE, *settings.toolsets],
            client={"name": "puppetroid-call"},
            client_env={"HERMES_EPHEMERAL_SYSTEM_PROMPT": prompt},
        )
        async with voice.events(await voice.register(keys)) as events:
            id = await voice.dial(job.key, job.number, settings.brief(job.first))
            call = Call(job, id, session["session_id"], texts["heard"], voice, hermes)
            hermes.on_event = call.told
            writing = group.create_task(call.write())
            placed.set_result(None)
            try:
                return await call.follow(events)
            finally:
                with suppress(*BROKEN):
                    await voice.end(id)
                with suppress(*BROKEN):
                    await call.stop()
                writing.cancel()
                reading.cancel()
