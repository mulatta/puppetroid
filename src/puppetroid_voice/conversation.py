import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from time import time
from typing import Any, Literal
from uuid import uuid4

from puppetroid.call_client.line import (
    Call,
    Ended,
    Lost,
    NotPlaced,
    Over,
    Refused,
    Unsure,
)
from puppetroid_voice.answer import Heard, Script, Speech
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import Talk
from puppetroid_voice.session import Running, Session
from puppetroid_voice.speech import Contexts

type Direction = Literal["incoming", "outgoing"]
type State = Literal["dialing", "ringing", "on", "ended"]
type Who = Literal["person", "agent"]
type Then = Literal["more", "pause", "end"]
type AnswerState = Literal["open", "over"]
type Why = Literal[
    "hung_up",
    "agent",
    "time",
    "no_answer",
    "not_placed",
    "taken",
    "not_answered",
    "missed",
    "quiet",
    "agent_silent",
    "agent_gone",
    "voice_failed",
    "stopped",
    "phone",
]
type Tell = Callable[[str, dict[str, Any]], int]

NO_ANSWER = ("remote", "time_limit")
LAST_S = 15


class NoTurn(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class Say:
    speech: Speech
    text: str = field(repr=False)
    then: Then


@dataclass(frozen=True, slots=True)
class Leave:
    pass


@dataclass(frozen=True, slots=True)
class Cut:
    pass


type Order = Say | Leave | Cut


def cause(
    over: Over | None, direction: Direction, was_on: bool
) -> tuple[Why, str | None]:
    placing = direction == "outgoing" and not was_on
    match over:
        case None | Ended("client"):
            return "voice_failed", None
        case Ended(why) if placing and why in NO_ANSWER:
            return "no_answer", why
        case Ended("remote"):
            return "hung_up", "remote"
        case Ended("time_limit"):
            return "time", "time_limit"
        case Lost(("taken" | "answered") as why):
            return "taken", why
        case NotPlaced(reason):
            return "not_placed", reason
        case Refused(status, error) if placing:
            return "not_placed", error or str(status)
        case Refused(status, error):
            return "phone", error or str(status)
        case Unsure():
            return "phone", "unknown"
        case Ended(why) | Lost(why):
            return "phone", why


class Conversation:
    def __init__(
        self,
        brief: Brief,
        tell: Tell,
        direction: Direction,
        number: str | None = None,
        client_key: str | None = None,
        began: int | None = None,
    ) -> None:
        self.id = uuid4().hex
        self.brief = brief
        self.began_at = self.seq = 0
        self.state: State = "ringing" if direction == "incoming" else "dialing"
        self.orders: asyncio.Queue[Order] = asyncio.Queue()
        self.give_up: Callable[[], object] = lambda: None
        self._tell = tell
        self._direction: Direction = direction
        self._number = number
        self._caller: str | None = None
        self._client_key = client_key
        self._time = int(time()) if began is None else began
        self._why: tuple[Why, str | None] | None = None
        self._record: list[dict[str, str]] = []
        self._script = Script()
        self._answers: dict[int, Speech] = {}
        self._talk: Talk | None = None
        self._finals: list[str] = []
        self._guess = ""
        self._timers: list[asyncio.TimerHandle] = []
        self._first = brief.first
        self._silence: asyncio.TimerHandle | None = None
        if direction == "outgoing":
            self._tells_state()

    @property
    def shown(self) -> dict[str, Any]:
        why, detail = (None, None) if self._why is None else self._why
        over = self.state == "ended"
        return {
            "seq": self.seq,
            "id": self.id,
            "direction": self._direction,
            "state": self.state,
            "number": self._number,
            "caller": self._caller,
            "client_key": self._client_key,
            "time": self._time,
            "why": why if over else None,
            "detail": detail if over else None,
            "record": list(self._record),
        }

    @property
    def leaving(self) -> bool:
        return self._why is not None

    @property
    def awaits_agent(self) -> bool:
        reads = self._contexts.open is not None
        return not reads and any(speech.open for speech in self._answers.values())

    def holds(self, call: Call) -> None:
        self._number, self._caller = call.number, call.caller
        self._tells_state()

    def takes(self, state: Session[Talk]) -> None:
        if not isinstance(state, Running):
            return
        self._settles_all()
        self._talk = state.audio
        if self.state == "on":
            self._waits()
            return
        self.state = "on"
        self._tells_state()
        self._recites(self.brief.announcement)
        self._waits()
        self._times(self._talk.seconds_left)

    def speaks(self, speaking: bool) -> None:
        if self._silence is not None:
            self._silence.cancel()
        if not speaking and not any(self._finals):
            self._waits()

    def guesses(self, text: str, final: bool) -> None:
        guess = " ".join([*self._finals, text.strip()]).strip()
        if final:
            self._finals.append(text.strip())
        if guess and guess != self._guess:
            self._guess = guess
            if not self.leaving:
                self._tells("guess", {"text": guess})

    def asks(self, text: str) -> None:
        self._finals.clear()
        self._guess = ""
        if self.leaving:
            self._records("person", text)
            return
        if self._first is not None:
            if text.strip():
                self._records("person", text)
                self._tells_state()
            self._opens()
            return
        self._settles_all(but_kept=True)
        turn = max(self._answers, default=0) + 1
        self._answers[turn] = self._script.begins(turn)
        self._records("person", text)
        self._tells("turn", {"turn": turn, "text": text})

    def say(self, turn: int, at: int, text: str, then: Then) -> tuple[int, AnswerState]:
        if turn not in self._answers:
            raise NoTurn(turn)
        speech = self._answers[turn]
        if speech.open:
            new = speech.take(at, text)
            speech.open = then != "end"
            if new or then != "more":
                self.orders.put_nowait(Say(speech, new, then))
        return len(speech.text), "open" if speech.open else "over"

    def stops(self) -> None:
        for speech in self._script.unsettled:
            if not speech.kept:
                speech.open, speech.cut = False, True
        self.was_cut()

    def reads(self, speech: Speech, context: str, words: str) -> None:
        self._script.reads(speech, context, words)

    def passed(self, speech: Speech) -> None:
        speech.passed = True
        self.fell_silent()

    def fell_silent(self) -> None:
        for speech, heard in self._script.reached(self._contexts).items():
            if heard.whole:
                self._settles(speech, heard)

    def was_cut(self) -> None:
        for speech, heard in self._script.reached(self._contexts).items():
            if speech.cut and not self._script.sounds(speech, self._contexts):
                self._settles(speech, heard)

    def finish(self, why: Why, detail: str | None = None) -> None:
        if self.leaving:
            return
        self._why = why, detail
        if self.state != "on":
            self.give_up()
            return
        for speech in self._answers.values():
            speech.open = False
        self._recites(self.brief.goodbye)
        self.orders.put_nowait(Leave())

    def ends(self, over: Over | None, stopped: bool = False) -> None:
        for timer in self._timers:
            timer.cancel()
        if self._why is None:
            was_on = self.state == "on"
            self._why = (
                ("stopped", None) if stopped else cause(over, self._direction, was_on)
            )
        self._settles_all()
        self._records("person", self._guess)
        self.state = "ended"
        if self.seq or self._why[0] == "hung_up":
            self._tells_state()

    def misses(self, why: Why, detail: str | None = None) -> None:
        self._why, self.state = (why, detail), "ended"
        self._tells_state()

    def _waits(self) -> None:
        if self._silence is not None:
            self._silence.cancel()
        if first_ms := self.brief.patience.first_ms:
            loop = asyncio.get_running_loop()
            self._silence = loop.call_later(first_ms / 1000, self._opens)
        else:
            self._opens()

    def _opens(self) -> None:
        if self._first is None or self.leaving:
            return
        first, self._first = self._first, None
        self._answers[0] = self._script.begins(0)
        self.say(0, 0, first, "end")

    def _times(self, left: int) -> None:
        end, loop = self.brief.end, asyncio.get_running_loop()
        talks_s = min(end.seconds, left - min(LAST_S, left / 2))
        notice_s = min(end.notice_s, talks_s)
        self._timers = [
            loop.call_later(talks_s - notice_s, self._closes, int(notice_s)),
            loop.call_later(talks_s, self._runs_out),
        ]

    def _closes(self, seconds_left: int) -> None:
        if not self.leaving:
            self._tells("closing", {"seconds_left": seconds_left})

    def _runs_out(self) -> None:
        self.stops()
        self.orders.put_nowait(Cut())
        self.finish("time")

    def _recites(self, text: str | None) -> None:
        if text is not None:
            speech = self._script.begins(None, kept=True)
            speech.open = False
            self.orders.put_nowait(Say(speech, speech.take(0, text), "end"))

    @property
    def _contexts(self) -> Contexts:
        return Contexts() if self._talk is None else self._talk.contexts

    def _settles_all(self, but_kept: bool = False) -> None:
        for speech, heard in self._script.reached(self._contexts).items():
            if not (but_kept and speech.kept):
                speech.open, speech.cut = False, True
                self._settles(speech, heard)

    def _settles(self, speech: Speech, heard: Heard) -> None:
        self._script.settled(speech)
        self._records("agent", heard.text)
        if speech.turn is not None:
            told = {"turn": speech.turn, "text": heard.text, "whole": heard.whole}
            self._tells("heard", told)

    def _records(self, who: Who, text: str) -> None:
        if text.strip():
            self._record.append({"who": who, "text": text.strip()})

    def _tells(self, name: str, data: dict[str, Any]) -> None:
        self.seq = self._tell(name, {"call": self.id} | data)

    def _tells_state(self) -> None:
        self.seq = self._tell("call", self.shown)
        self.began_at = self.began_at or self.seq
