import asyncio
import contextlib
import itertools
import random
import resource
import sys
import unittest
from array import array
from collections import Counter
from collections.abc import Coroutine
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bench import NUMBER, RATE, STRANGER, FakeLink, Phone
from between import Between, Fate
from line_scene import Scene

from puppetroid.adapter.call_service.desk import Desk
from puppetroid.call_client.exchange import Errand
from puppetroid.call_client.facts import Fact, Known, Seen
from puppetroid.call_client.line import (
    Audio,
    Call,
    Elsewhere,
    Ended,
    Line,
    Lost,
    Mark,
    NotHeld,
    NotPlaced,
    Over,
    Refused,
    Ring,
)
from puppetroid.call_client.want import Aim, Want

COUNTS: Counter[str] = Counter()
LASTS_S = 45
SETTLES_S = 20
FINISHES_S = 150
TICK_S = 0.1
AHEAD_S = 20
SAMPLES = int(RATE * TICK_S)
FRIEND = "+15550100142"
OTHER = {NUMBER: FRIEND, FRIEND: NUMBER}
MEMORY = 2 << 30


def causes_of(desk: Any, id: str) -> set[str | None]:
    if hasattr(desk, "_endings"):
        return {ending.cause for ending in desk._endings.get(id, ())}
    return {ending.cause for ending in desk._calls[id].endings}


class Weather:
    def __init__(self, draw: random.Random) -> None:
        self.draw = draw
        self.fair = False
        self.over = False

    def fate(self, kind: str) -> Fate:
        draw, audio = self.draw, kind in ("audio", "take")
        good = self.over or (audio and self.fair) or draw.random() < 0.6
        if audio:
            self.fair = not good
        if good:
            return Fate(before=draw.uniform(0, 0.05), after=draw.uniform(0, 0.05))
        fate = Fate(
            late=asyncio.Event() if draw.random() < 0.05 else None,
            before=draw.choice((0, draw.uniform(0, 3))),
            after=draw.choice((0, draw.uniform(0, 3))),
            never_comes=draw.random() < 0.1,
            reply_is_lost=draw.random() < 0.1,
        )
        if kind == "events":
            fate.before, fate.after = draw.uniform(0, 1), 0
            fate.chunk = lambda: 0 if self.over else draw.uniform(0, 1)
        elif audio:
            fate.chunk = lambda: 0 if self.over else draw.uniform(0, 0.2)
        return fate


@dataclass(eq=False)
class Speech:
    call: str
    audio: Audio
    said: list[int] = field(default_factory=list)
    cleared: int = 0
    marks: list[tuple[int, int, Mark]] = field(default_factory=list)


@dataclass(frozen=True)
class Asked:
    number: str
    key: str | None


class Voice:
    def __init__(self, storm: "Storm", name: str, tag: int, line: Line, front: Between):
        self.storm = storm
        self.draw = random.Random(f"{storm.seed} {tag}")
        self.name = name
        self.tag = tag
        self.line = line
        self.front = front
        self.having: dict[str, Call] = {}
        self.offered: set[str] = set()
        self.dialed: dict[str, str] = {}
        self.results: dict[str, Over] = {}
        self.speeches: list[Speech] = []
        self.words = itertools.count((tag << 12) + 1)
        self.asks = ""
        self.stops = False
        self.tasks: set[asyncio.Task[Any]] = set()

    @property
    def known(self) -> Known:
        return self.line._exchange.known

    @property
    def errands(self) -> list[Errand]:
        return self.line._exchange.errands

    def wrong(self, what: str) -> None:
        self.storm.wrong.append(f"{self.tag} {what}")

    def watch(self) -> None:
        exchange = self.line._exchange
        learn, begin = exchange.learn, exchange.begin
        loop = asyncio.get_running_loop()

        def learns(*facts: Fact) -> None:
            learn(*facts)
            if self.draw.random() < 0.5:
                loop.call_later(self.draw.uniform(0, 6), learn, *facts)

        def begins(want: Want, shown: Seen | None) -> Errand:
            self.asks = want.key
            return begin(want, shown)

        exchange.learn, exchange.begin = learns, begins

    def asked_with(self, key: str, number: str | None) -> bool:
        asked = self.front.of("answer", "take", "dial")
        mine = any(passed.asked["client_key"] == key for passed in asked)
        return mine and self.dialed.get(key, number) == number

    def held(self, id: str) -> str | None:
        live = self.storm.desk._calls.get(id)
        if live is None or live.call.over or live.held is None:
            return None
        key = live.held.hold.name.key
        return key if self.asked_with(key, live.call.number) else None

    def holds(self, id: str) -> bool:
        return self.held(id) is not None

    async def answers(self) -> None:
        async for ring in self.line.rings():
            self.offered.add(ring.id)
            if not self.stops:
                self.also(self.meets(ring))

    async def takes(self) -> None:
        async for elsewhere in self.line.elsewhere():
            if not self.stops and self.draw.random() < 0.4:
                await asyncio.sleep(self.draw.uniform(0, 3))
                self.also(self.has(elsewhere.take(), elsewhere))

    async def dials(self) -> None:
        while not self.stops:
            await asyncio.sleep(self.draw.uniform(0, 6))
            asked = self.asks_for()
            if asked.key is not None:
                self.dialed[asked.key] = asked.number
                self.results.pop(asked.key, None)
            await self.has(self.line.dial(asked.number, asked.key), asked)

    def asks_for(self) -> Asked:
        keys = self.storm.keys
        if keys and self.draw.random() < 0.4:
            key = self.draw.choice(list(keys))
            maker, number = keys[key]
            return Asked(number if maker == self.tag else OTHER[number], key)
        number = self.draw.choice((NUMBER, FRIEND))
        if self.draw.random() < 0.4:
            return Asked(number, None)
        key = f"{self.tag}+&{self.draw.random()}"
        keys[key] = self.tag, number
        return Asked(number, key)

    def also(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.finished)

    def finished(self, task: asyncio.Task[Any]) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and (failure := task.exception()) is not None:
            self.wrong(f"failed: {failure!r}")

    async def meets(self, ring: Ring) -> None:
        self.names(ring.id, ring.number, ring.caller)
        await asyncio.sleep(self.draw.choice((0, self.draw.uniform(0, 2))))
        if self.draw.random() < 0.1:
            self.storm.declined.add(ring.id)
            with contextlib.suppress(TimeoutError):
                over = await asyncio.wait_for(ring.decline(), 20)
                self.judges(over, ring._shown.run, ring.id)
            return
        await self.has(ring.answer(), ring)

    def names(self, id: str, number: str | None, caller: str | None) -> None:
        true = self.storm.numbers_of[id]
        if number != true or (true == STRANGER and caller != "stranger"):
            self.wrong(f"takes {id} of {true} for {number}, {caller}")

    async def has(
        self,
        having: AbstractAsyncContextManager[Call],
        asked: Ring | Elsewhere | Asked,
    ) -> None:
        patience = self.draw.choice((60, self.draw.uniform(0, 8)))
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(patience):
                await self.talks(having, asked)

    async def talks(
        self,
        having: AbstractAsyncContextManager[Call],
        asked: Ring | Elsewhere | Asked,
    ) -> None:
        try:
            async with having as call:
                self.storm.count["held"] += 1
                self.enters(call, asked)
                self.having[call.id] = call
                try:
                    await self.converses(call)
                finally:
                    self.having.pop(call.id, None)
        except NotHeld as failed:
            self.storm.count[repr(failed.over)] += 1
            match asked:
                case Asked(number=number):
                    self.dialed[self.asks] = number
                    self.results[self.asks] = failed.over
                case Ring() | Elsewhere():
                    self.judges(failed.over, asked._shown.run, asked.id)
        if not isinstance(asked, Asked):
            self.leaves_nothing(asked.id)

    def enters(self, call: Call, asked: Ring | Elsewhere | Asked) -> None:
        self.names(call.id, call.number, call.caller)
        want = call._errand.want
        there = self.storm.desks[want.run]._calls[call.id].call
        match asked:
            case Asked(number=number, key=key):
                placed = None if there.dial is None else there.dial.key
                if (placed, call.number) != (key or want.key, number):
                    self.wrong(f"dialed {number} and has {call.id} of another dial")
            case _ if asked.id != call.id:
                self.wrong(f"asked for {asked.id} and has {call.id}")

    def judges(self, over: Over, run: int, id: str) -> None:
        live, known = self.storm.desks[run]._calls.get(id), self.known
        shown = known.calls.get(id)
        match over:
            case Ended(why=why):
                true = None if live is None else live.call.why
                if why != true:
                    self.wrong(f"says that {id} ended with {why}, and it was {true}")
            case Lost("replaced"):
                self.wrong(f"lost {id} to a WebSocket that nobody opened")
            case Lost("gone") if shown is not None and id not in known.missing:
                if shown.state == "withdrawn":
                    self.wrong(f"says that {id} is gone, and it is withdrawn")

    async def converses(self, call: Call) -> None:
        listening = asyncio.create_task(self.listens(call))
        try:
            patience = self.draw.choice((60, self.draw.uniform(1, 25)))
            await asyncio.wait({listening}, timeout=patience)
            if call.over is None and self.draw.random() < 0.7:
                self.having.pop(call.id, None)
                self.judges(await call.end(), call._errand.want.run, call.id)
        finally:
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
        if not listening.cancelled():
            listening.result()

    async def listens(self, call: Call) -> None:
        last = 0
        async for audio in call.audio:
            self.storm.count["resumed" if audio.resumed else "heard"] += 1
            speaking = asyncio.create_task(self.speaks(call, audio))
            begun = False
            async for samples in audio:
                for word, _ in itertools.groupby(array("H", samples)):
                    right = word in (last, last + 1) if begun else word >= last
                    if not word or not right:
                        self.wrong(f"hears {word} of {call.id} after {last}")
                    begun, last = True, word
                if self.draw.random() < 0.02:
                    await asyncio.sleep(self.draw.uniform(0, 1))
            await speaking
        assert call.over is not None
        self.storm.count[repr(call.over)] += 1
        self.judges(call.over, call._errand.want.run, call.id)
        self.leaves_nothing(call.id)

    def leaves_nothing(self, id: str) -> None:
        held = self.held(id)
        if held is not None and held not in {e.want.key for e in self.errands}:
            self.wrong(f"forgot that it holds {id}")

    async def speaks(self, call: Call, audio: Audio) -> None:
        speech, begun, seconds = Speech(call.id, audio), self.storm.now(), 0.0
        self.speeches.append(speech)
        while True:
            count = 1 if self.draw.random() < 0.97 else self.draw.randrange(45, 80)
            words = list(itertools.islice(self.words, count))
            speech.said += words
            samples = array("H", (word for word in words for _ in range(SAMPLES)))
            if not await audio.send(samples.tobytes()):
                return
            shown = self.known.on(call.id)
            if shown is None or shown.hold != audio.hold:
                self.wrong(f"spoke on {call.id}, which it does not hold")
            await self.marks(speech)
            seconds += count * TICK_S
            ahead = seconds - (self.storm.now() - begun)
            await asyncio.sleep(max(TICK_S, ahead - AHEAD_S))

    async def marks(self, speech: Speech) -> None:
        what = self.draw.random()
        if what < 0.1:
            mark = await speech.audio.mark()
            speech.marks.append((speech.cleared, speech.said[-1], mark))
            if what < 0.02:
                mark.cancel()
        elif what < 0.11 and await speech.audio.clear():
            speech.cleared = speech.said[-1]


class Storm(Scene):
    longest_s = 25
    dials_per_day = 1000
    others = "serve"

    def __init__(self, seed: int) -> None:
        super().__init__("lasts")
        self.seed = seed
        self.count = COUNTS

    def id(self) -> str:
        return f"{super().id()} {self.seed}"

    __str__ = id

    async def asyncSetUp(self) -> None:
        self.desks: dict[int, Desk] = {}
        self.failed: list[BaseException] = []
        self.addCleanup(self.nothing_failed)
        await super().asyncSetUp()
        self.numbers.allow(FRIEND)
        self.draw = random.Random(self.seed)
        self.wrong: list[str] = []
        self.voices: list[Voice] = []
        self.weathers: list[Weather] = []
        self.calm = False
        self.keys: dict[str, tuple[int, str]] = {}
        self.declined: set[str] = set()
        self.states: dict[str, str] = {}
        self.numbers_of: dict[str, str] = {}
        self.heard: Counter[int] = Counter()
        self.last_heard: Counter[int] = Counter()

    def keep(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = super().keep(work)
        task.add_done_callback(self.finished)
        return task

    def finished(self, task: asyncio.Task[Any]) -> None:
        if not task.cancelled() and (failure := task.exception()) is not None:
            self.failed.append(failure)

    def nothing_failed(self) -> None:
        self.assertEqual(self.failed, [])

    async def listen(self) -> None:
        await super().listen()
        self.desks[self.run] = self.desk

    async def voice(self, name: str) -> Voice:
        tag = len(self.voices) + 1
        weather = Weather(random.Random(f"{self.seed} weather {tag}"))
        front = await self.between()
        front.fates = weather.fate
        line = await self.line(name, front)
        voice = Voice(self, name, tag, line, front)
        voice.watch()
        self.voices.append(voice)
        self.weathers.append(weather)
        return voice

    async def lasts(self) -> None:
        self.phone = await self.up()
        await self.sound()
        self.serve()
        await self.said("the owner tells of calls")
        self.keep(self.handset(self.phone))
        self.keep(self.beat(self.phone))
        waiting, dialing, answering = [], [], []
        for name, role in [
            ("first", self.draw.choice(("answers", "dials"))),
            ("first", self.draw.choice(("answers", "dials", "takes"))),
            ("second", self.draw.choice(("answers", "takes"))),
        ]:
            voice = await self.voice(name)
            running = self.keep(getattr(voice, role)())
            (dialing if role == "dials" else waiting).append(running)
            if role == "answers":
                answering.append(voice)
        world = [*map(self.keep, (self.cuts(), self.incoming(), self.blocks()))]
        begun = self.now()
        for _ in range(self.draw.choice((0, 0, 1, 2))):
            await asyncio.sleep(self.draw.uniform(3, LASTS_S / 2))
            await self.restarts()
        await asyncio.sleep(max(0, begun + LASTS_S - self.now()))
        self.calm = True
        for weather, voice in zip(self.weathers, self.voices, strict=True):
            weather.over = voice.stops = True
        await asyncio.wait_for(asyncio.gather(*world), 30)
        await asyncio.sleep(SETTLES_S)
        await self.agree()
        await self.offers_all(answering)
        await asyncio.wait_for(asyncio.gather(*dialing), FINISHES_S)
        await self.until(lambda: not any(v.tasks for v in self.voices), FINISHES_S)
        for task in waiting:
            self.assertFalse(task.done(), task)
            await self.drop(task)
        errands = [errand for voice in self.voices for errand in voice.errands]
        await self.until(lambda: all(errand.idle for errand in errands), 70)
        await asyncio.sleep(SETTLES_S)
        await self.agree()
        for voice in self.voices:
            self.assertFalse([id for id in self.desk._calls if voice.holds(id)])
            await voice.line.__aexit__(None)
            self.settles_marks(voice)
            self.settles_dials(voice)
        left = [task for task in asyncio.all_tasks() if "call_client" in repr(task)]
        self.assertEqual((left, self.wrong), ([], []))

    async def offers_all(self, answering: list[Voice]) -> None:
        last = {"last-1", "last-2"}
        for id in sorted(last):
            self.turns(id, "ringing")
        with contextlib.suppress(TimeoutError):
            await self.until(lambda: all(last <= v.offered for v in answering), 5)
        for voice in answering:
            if missed := last - voice.offered:
                voice.wrong(f"was not offered {missed}")
        for id in sorted(last):
            self.turns(id, "ended", cause="remote", ms=None)

    def settles_marks(self, voice: Voice) -> None:
        for speech in voice.speeches:
            for cleared, until, mark in speech.marks:
                if not mark.done():
                    voice.wrong(f"never learned of the mark after {until}")
                elif mark.cancelled():
                    self.count["mark cancelled"] += 1
                elif not mark.result():
                    self.count["mark lost"] += 1
                    if not speech.audio._broken:
                        voice.wrong(f"lost the mark after {until} without a break")
                elif cleared == speech.cleared:
                    self.count["mark left"] += 1
                    said = [word for word in speech.said if cleared < word <= until]
                    if unheard := [w for w in said if self.heard[w] < SAMPLES]:
                        voice.wrong(f"says that {unheard} left for the phone")

    def settles_dials(self, voice: Voice) -> None:
        made = {passed.asked["client_key"] for passed in voice.front.of("dial")}
        for read in voice.front.of("read_dial"):
            if read.asked.get("client_key") not in made:
                voice.wrong("reads a dial that it never sent")
        for key, over in voice.results.items():
            dial = self.dials.keyed(voice.name, key)
            if dial is not None and dial.number != voice.dialed[key]:
                dial = None
            state = None if dial is None else dial.state
            reason = None if dial is None else dial.reason
            match over:
                case Refused():
                    right = dial is None
                case NotPlaced():
                    right = (state, reason) == ("failed", over.reason)
                case Ended() | Lost():
                    right = state == "placed"
                case _:
                    right = True
            if not right:
                voice.wrong(f"says {over} of a dial that is {dial}")
            if right and isinstance(over, Ended) and dial and dial.call:
                there = [run for run, d in self.desks.items() if dial.call in d._calls]
                voice.judges(over, there[0], dial.call)

    async def agree(self) -> None:
        self.assertEqual(self.wrong, [])
        for voice in self.voices:
            _, listed = await getattr(self, voice.name).get("/v1/calls")
            known = voice.known
            believed = {
                call.id: (call.rev, call.state, call.hold, call.hold_key)
                for call in known.calls.values()
                if call.on
            }
            told = {
                call["id"]: (call["rev"], call["state"], call["hold"], call["hold_key"])
                for call in listed["calls"]
            }
            self.assertEqual((known.run, believed), (listed["run"], told))
            for id, call in voice.having.items():
                self.assertEqual(call.over is None, voice.holds(id), (id, call.over))

    async def restarts(self) -> None:
        for voice in self.voices:
            voice.front.cut()
        await self.starts_again()

    async def cuts(self) -> None:
        while not self.calm:
            await asyncio.sleep(self.draw.uniform(0.5, 8))
            front = self.draw.choice(self.voices).front
            front.cut(self.draw.choice(("events", "audio", "take")))

    async def blocks(self) -> None:
        while not self.calm:
            await asyncio.sleep(self.draw.uniform(3, 20))
            for change in (self.numbers.block, self.numbers.allow):
                change(NUMBER)
                self.desk.now("third")
                await asyncio.sleep(self.draw.uniform(0, 4))

    async def incoming(self) -> None:
        for number in itertools.count(1):
            await asyncio.sleep(self.draw.uniform(0, 8))
            if self.calm:
                return
            if any(state != "ended" for state in self.states.values()):
                continue
            id = f"in-{number}"
            if self.draw.random() < 0.3:
                self.numbers_of[id] = STRANGER
            self.turns(id, "ringing")
            self.keep(self.gives_up(id, self.draw.uniform(4, 20)))

    async def gives_up(self, id: str, after: float) -> None:
        await asyncio.sleep(after)
        if self.states[id] in ("ringing", "dialing"):
            self.turns(id, "ended", cause="remote", ms=None)

    def turns(self, id: str, state: str, **said: Any) -> None:
        if self.states.get(id) != "ended":
            self.states[id] = state
            number = self.numbers_of.setdefault(id, NUMBER)
            self.shows(id, state, number, **said)

    async def handset(self, phone: Phone) -> None:
        while not phone.writer.is_closing():
            try:
                asked = await phone.receive()
            except TimeoutError:
                continue
            if asked is None:
                return
            self.keep(self.obeys(phone, asked))

    async def obeys(self, phone: Phone, asked: dict[str, Any]) -> None:
        what, id = asked["type"], asked.get("call", "")
        declines = asked.get("decline", False)
        if what == "end" and not declines:
            self.sees_an_end(id)
        does = self.draw.random() < 0.85
        await asyncio.sleep(self.draw.choice((0, self.draw.uniform(0, 1))))
        if what == "dial":
            busy = any(state != "ended" for state in self.states.values())
            does = does and not busy
            id = f"out-{asked['request']}"
        elif what == "answer" or declines:
            does = does and self.states.get(id) == "ringing"
        result = "executed" if does else "failed"
        phone.send(type="result", id=asked["id"], outcome=result)
        if not does:
            return
        match what:
            case "dial":
                self.requests[id] = asked["request"]
                self.numbers_of[id] = asked["number"]
                self.turns(id, "dialing")
                self.keep(self.picks_up(id))
                self.keep(self.gives_up(id, 12))
            case "answer":
                self.turns(id, "active")
            case "end":
                self.turns(id, "ended", cause="host", ms=900)

    async def picks_up(self, id: str) -> None:
        await asyncio.sleep(self.draw.uniform(0.2, 9))
        if self.states[id] == "dialing" and self.draw.random() < 0.8:
            self.turns(id, "active")

    def sees_an_end(self, id: str) -> None:
        live = self.desk._calls.get(id)
        if live is None or live.held is None or live.call.over:
            return
        key = live.held.hold.name.key
        causes = causes_of(self.desk, id)
        for voice in self.voices:
            if id in self.declined or not voice.asked_with(key, live.call.number):
                continue
            aims = [
                errand.want.aim for errand in voice.errands if errand.want.key == key
            ]
            if not aims or (Aim.HAVE in aims and "time_limit" not in causes):
                voice.wrong(f"has {id} ended: {causes}, {aims}")

    async def pump(self, link: FakeLink) -> None:
        for word in itertools.count(1):
            played = await link.exchange(array("H", [word]).tobytes() * SAMPLES)
            for said, samples in itertools.groupby(array("H", played)):
                if said:
                    self.hears(said, len(list(samples)))
            await asyncio.sleep(TICK_S)

    def hears(self, word: int, samples: int) -> None:
        voice = self.voices[(word >> 12) - 1]
        self.heard[word] += samples
        if word < self.last_heard[voice.tag] or self.heard[word] > SAMPLES:
            voice.wrong(f"says {word} after {self.last_heard[voice.tag]}")
        self.last_heard[voice.tag] = word
        for speech in voice.speeches:
            if word in speech.said and not (
                self.states[speech.call] == "active" and voice.holds(speech.call)
            ):
                voice.wrong(f"says {word} on {speech.call}, which it does not hold")


def main() -> int:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    seeds = range(int(sys.argv[1]), int(sys.argv[-1]) + 1)
    suite = unittest.TestSuite(map(Storm, seeds))
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    for test, _ in result.failures + result.errors:
        print(f"failed: {Path(__file__).name} {getattr(test, 'seed', test)}")
    print(*(f"{count:6} {what}" for what, count in COUNTS.most_common()), sep="\n")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
