import asyncio
import logging
import threading
import time
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from hermes_time import get_timezone

from .call import LINE, Outcome, Talk, carry, given_up, said_by, told_again
from .chat import Chat, NotSent
from .gateway import admitted
from .line import Feed, Line, Place
from .settings import Incoming, Settings
from .voice import reason

NOTE = "incoming"
AGAIN_S = (5, 30, 120, 600, 1800)
HERMES_S = 2
LONGEST_S = 60
LISTED = 50
UNANSWERED = ("not_answered", "missed")

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Kept:
    number: str | None
    at: float
    since: int
    feed: Feed
    unsent: list[str] | None = None
    why: str | None = None

    def noted(self) -> dict[str, Any]:
        ended = self.feed.ended
        return {
            "number": self.number,
            "at": self.at,
            "why": self.why or (ended and ended["why"]),
            "since": self.since,
            "record": list(self.feed.record),
            "ended": ended and {"why": ended["why"], "detail": ended["detail"]},
            "unsent": None if self.unsent is None else list(self.unsent),
        }


class Resident:
    def __init__(
        self,
        state: Any,
        settings: Settings,
        incoming: Incoming,
        keys: Mapping[str, str],
        chat: Chat,
    ) -> None:
        brief = settings.brief(incoming.first, incoming.goodbye)
        self.line = Line(settings.socket, keys, brief, self._comes_in, self._notes)
        self.loop = asyncio.get_running_loop()
        self._state = state
        self._settings = settings
        self._incoming = incoming
        self._chat = chat
        self._calls: dict[str, Kept] = {}
        self._over: dict[str, dict[str, Any]] = {}
        self._noted: dict[str, Any] = {}
        self._news = asyncio.Event()
        self._writing = threading.Lock()
        self._notes_taken = self._notes_kept = 0

    async def run(self) -> None:
        noted = await self._reads()
        self._over = noted["over"]
        for id, one in noted["calls"].items():
            ended = one["ended"] and one["ended"] | {"record": one["record"]}
            feed = Feed(one["record"], ended)
            self._calls[id] = Kept(
                one["number"], one["at"], one["since"], feed, one["unsent"], one["why"]
            )
            if ended is None:
                self.line.expects(id, feed)
            else:
                self.line.ignores(id)
        for id in self._over:
            self.line.ignores(id)
        if "run" in noted:
            self.line.place = Place(noted["run"], noted["after"])
        self._noted = noted
        try:
            async with asyncio.TaskGroup() as self._group:
                self._group.create_task(self._writes())
                for id, kept in self._calls.items():
                    if kept.unsent is not None:
                        self._begins(self._sends(id, kept, kept.unsent))
                await self._reaches_hermes()
                for id, kept in list(self._calls.items()):
                    if kept.unsent is None:
                        self._begins(self._answers(id, kept))
                await self.line.stay()
        finally:
            try:
                self._saves(*self._takes_note())
            except Exception as failure:  # noqa: BLE001
                log.error(
                    "cannot note the calls at the stop: %s", type(failure).__name__
                )
            self.line.leaves("the gateway stopped")

    def _comes_in(self, told: dict[str, Any]) -> Feed:
        at = told.get("time", time.time())
        kept = Kept(told["number"], at, told["seq"] - 1, Feed())
        self._calls[told["id"]] = kept
        self._begins(self._answers(told["id"], kept))
        return kept.feed

    def _begins(self, work: Coroutine[Any, Any, None]) -> None:
        async def alone() -> None:
            try:
                await work
            except Exception as failure:  # noqa: BLE001
                log.error("the account of a call failed: %s", type(failure).__name__)

        self._group.create_task(alone())

    async def _reaches_hermes(self) -> None:
        wait, logged = HERMES_S, ""
        while True:
            try:
                await admitted(self._settings.profile)
                return
            except Exception as failure:  # noqa: BLE001
                why = reason(failure)
            if why != logged and wait > HERMES_S:
                log.warning("no calls until Hermes takes the profile: %s", why)
                logged = why
            await asyncio.sleep(wait)
            wait = min(2 * wait, LONGEST_S)

    async def _answers(self, id: str, kept: Kept) -> None:
        texts, feed = self._settings.texts, kept.feed
        number = kept.number or texts["hidden"]
        talk = Talk(
            profile=self._settings.profile,
            toolsets=(LINE,),
            prompt=texts["answer"].format(
                number=number,
                purpose=self._incoming.purpose,
                first=self._incoming.first,
            ),
            texts=texts,
            wants_account=True,
        )
        if feed.ended is None:
            outcome = await self._carries(talk, id, feed)
        else:
            outcome = await self._recalls(talk, feed.ended)
        kept.why = outcome.why
        report = self._report(kept, number, outcome)
        kept.unsent = await asyncio.to_thread(self._chat.pieces, report)
        self._notes()
        await self._sends(id, kept, kept.unsent)

    async def _carries(self, talk: Talk, id: str, feed: Feed) -> Outcome:
        async def begin() -> tuple[str, Feed]:
            return id, feed

        try:
            return await carry(talk, self.line, begin)
        except Exception as failure:  # noqa: BLE001
            return await given_up(self.line, id, feed, failure)

    async def _recalls(self, talk: Talk, ended: dict[str, Any]) -> Outcome:
        account = ""
        if said_by("person", ended["record"]):
            try:
                account = await told_again(talk, ended["record"])
            except Exception as failure:  # noqa: BLE001
                why = reason(failure)
                log.warning("no session wrote the account of a call: %s", why)
        detail = ended["detail"] or ""
        return Outcome(ended["why"], detail, ended["record"], account)

    def _report(self, kept: Kept, number: str, outcome: Outcome) -> str:
        texts, words = self._settings.texts, said_by("person", outcome.record)
        told = {
            "time": _clock(kept.at),
            "number": number,
            "why": _reason(texts, outcome.why, outcome.detail),
        }
        if outcome.why in UNANSWERED:
            return texts["unanswered"].format(**told)
        quoted = "\n".join(f"> {one}" for one in words)
        account = outcome.account.strip() or (
            texts["quoted"].format(words=quoted) if words else texts["silent"]
        )
        return texts["report"].format(**told, account=account)

    async def _sends(self, id: str, kept: Kept, unsent: list[str]) -> None:
        waits = iter(AGAIN_S)
        while unsent:
            try:
                await self._chat.send(unsent[0])
            except Exception as failure:  # noqa: BLE001
                wait = next(waits, None)
                if wait is None:
                    log.error(
                        "the account of a call did not reach the chat and is kept for"
                        " the next start of the gateway: %s",
                        _without(unsent[0], failure),
                    )
                    return
                await asyncio.sleep(wait)
            else:
                del unsent[0]
                self._notes()
        del self._calls[id]
        over = {"number": kept.number, "at": kept.at, "why": kept.why}
        self._over = dict([*self._over.items(), (id, over)][-LISTED:])
        self._notes()

    def _notes(self) -> None:
        self._news.set()

    async def _reads(self) -> dict[str, Any]:
        try:
            noted = await asyncio.to_thread(self._state.get, NOTE)
        except (OSError, RuntimeError) as failure:
            log.error("cannot read the noted calls: %s", type(failure).__name__)
            noted = None
        return noted or {"calls": {}, "over": {}}

    async def _writes(self) -> None:
        logged = ""
        while True:
            await self._news.wait()
            self._news.clear()
            try:
                await asyncio.to_thread(self._saves, *self._takes_note())
            except Exception as failure:  # noqa: BLE001
                if (why := type(failure).__name__) != logged:
                    log.error("cannot note the calls for a restart: %s", why)
                logged = why

    def _takes_note(self) -> tuple[int, dict[str, Any]]:
        self._notes_taken += 1
        return self._notes_taken, self._note()

    def _saves(self, turn: int, noted: dict[str, Any]) -> None:
        with self._writing:
            if turn < self._notes_kept:
                return
            if all(noted[part] == self._noted[part] for part in ("calls", "over")):
                return
            self._state.set(NOTE, noted)
            self._noted, self._notes_kept = noted, turn

    def _note(self) -> dict[str, Any]:
        place = self.line.place
        calls = {id: kept.noted() for id, kept in self._calls.items()}
        noted = {"calls": calls, "over": self._over}
        if place is None:
            return noted
        on = [kept.since for kept in self._calls.values() if kept.feed.ended is None]
        after = min(on, default=place.after)
        return noted | {"run": place.run, "after": after}


def listed(state: Any, texts: Mapping[str, str]) -> list[dict[str, Any]]:
    noted = state.get(NOTE) or {"calls": {}, "over": {}}
    calls = [*noted["over"].values(), *noted["calls"].values()]
    calls.sort(key=lambda one: one["at"], reverse=True)
    return [
        {
            "number": one["number"] or texts["hidden"],
            "time": _clock(one["at"]),
            "is_on": one["why"] is None,
            "why": one["why"] and _reason(texts, one["why"]),
        }
        for one in calls
    ]


def _clock(at: float) -> str:
    return f"{datetime.fromtimestamp(at, get_timezone()):%Y-%m-%d %H:%M}"


def _reason(texts: Mapping[str, str], why: str, detail: str = "") -> str:
    text = texts.get(f"ended_{why}", texts["ended_phone"])
    return text.format(detail=detail).strip()


def _without(words: str, failure: Exception) -> str:
    # The error of a platform can hold the text that it did not take.
    told = str(failure) if isinstance(failure, NotSent) else ""
    holds = any(line.strip() and line.strip() in told for line in words.splitlines())
    return told if told and not holds else type(failure).__name__
