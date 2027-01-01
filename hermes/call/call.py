import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Literal

from .gateway import Session, opened
from .line import Feed, Line, Record
from .voice import BROKEN, Refused, Then, reason

LINE = "puppetroid-call-line"
REST_S = 10


@dataclass(frozen=True, slots=True)
class Talk:
    profile: str | None
    toolsets: tuple[str, ...]
    prompt: str
    texts: Mapping[str, str]
    wants_account: bool


@dataclass(frozen=True, slots=True)
class Outcome:
    why: str
    detail: str
    record: Record
    account: str = ""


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
        self, talk: Talk, line: Line, session: Session, id: str, feed: Feed
    ) -> None:
        self._texts = talk.texts
        self._line = line
        self._session = session
        self._id = id
        self._feed = feed
        self._answer: Answer | None = None
        self._before: list[str] = []
        self._news = asyncio.Event()

    def told(self, kind: str, payload: dict[str, Any]) -> None:
        answer = self._answer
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
            await self._say(answer, at, text, "end" if hangs_up else then)
            if hangs_up:
                await self._line.end(self._id)

    async def follow(self) -> dict[str, Any]:
        while True:
            name, told = await self._feed.get()
            if name == "call":
                if told["state"] == "ended":
                    self._answer = None
                    return told
                self._before = [
                    one["text"] for one in told["record"] if one["who"] == "person"
                ]
            elif name == "turn":
                if self._feed.is_past(told["turn"]):
                    self._before.append(told["text"])
                else:
                    await self._ask(told["turn"], told["text"])
            elif told["turn"] == 0:
                if not told["whole"]:
                    self._before.append(self._texts["heard"].format(heard=told["text"]))
            elif self._answer is None:
                if told["text"]:
                    self._before.append(self._texts["said"].format(said=told["text"]))
            else:
                await self._hear(self._answer, told["text"], told["whole"])

    async def _say(self, answer: Answer, at: int, text: str, then: Then) -> None:
        try:
            await self._line.say(self._id, answer.turn, at, text, then)
        except Refused as no:
            # The voice program keeps what a session that was lost had said of this answer.
            if at or no.at is None:
                raise
            answer.at += no.at
            await self._line.say(self._id, answer.turn, no.at, text, then)

    async def _ask(self, turn: int, text: str) -> None:
        asked = "\n".join(filter(None, (*self._before, text)))
        self._before = []
        self._answer = Answer(turn, asked)
        await self._session.submit(str(turn), asked)

    async def _hear(self, answer: Answer, heard: str, whole: bool) -> None:
        self._answer = None
        if whole and answer.is_over and not answer.has_gap:
            return
        # Hermes can drop a turn from its memory that was stopped before a word of the answer came.
        has_words = answer.at > 0 or answer.unsent != ""
        note = self._texts["heard"].format(heard=heard)
        self._before = [note if has_words else answer.asked]
        await self._session.stop()


async def carry(
    talk: Talk, line: Line, begin: Callable[[], Awaitable[tuple[str, Feed]]]
) -> Outcome:
    id, feed, ended = "", None, None
    try:
        async with (
            opened(talk.profile, talk.toolsets, talk.prompt) as session,
            asyncio.TaskGroup() as group,
        ):
            id, feed = await begin()
            call = Call(talk, line, session, id, feed)
            session.on_event = call.told
            writing = group.create_task(call.write())
            ended = await call.follow()
            writing.cancel()
            account = await _settled(talk, session, ended["record"])
            return _outcome(ended, account)
    except Exception as failure:
        if feed is None:
            raise
        if ended is not None:
            return _outcome(ended)
        return await given_up(line, id, feed, failure)


async def given_up(line: Line, id: str, feed: Feed, failure: Exception) -> Outcome:
    with suppress(*BROKEN):
        async with asyncio.timeout(REST_S):
            if feed.ended is None:
                await line.end(id)
            while feed.ended is None:
                await feed.get()
    return Outcome("lost", reason(failure), feed.record)


async def told_again(talk: Talk, record: Record) -> str:
    async with opened(talk.profile, talk.toolsets, talk.prompt) as session:
        return await _account(talk, session, record)


async def _settled(talk: Talk, session: Session, record: Record) -> str:
    with suppress(*BROKEN):
        await session.stop()
        if talk.wants_account:
            return await _account(talk, session, record)
    return ""


def _outcome(ended: dict[str, Any], account: str = "") -> Outcome:
    return Outcome(ended["why"], ended["detail"] or "", ended["record"], account)


async def _account(talk: Talk, session: Session, record: Record) -> str:
    if not said_by("person", record):
        return ""
    lines = "\n".join(f"{one['who']}: {_one_line(one['text'])}" for one in record)
    return await session.reply("account", talk.texts["account"].format(record=lines))


def said_by(who: str, record: Record) -> list[str]:
    return [_one_line(one["text"]) for one in record if one["who"] == who]


def _one_line(text: str) -> str:
    return " ".join(text.split())
