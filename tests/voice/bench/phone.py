import asyncio
from collections.abc import Callable
from typing import Protocol

from naming import runs
from record import Began, Finished, HungUp, Record, Tick, now
from script import TICK_MS, After, Into, Left, Pause, Script, Speech, When, spoken
from vendors import Reply, Vendors

LONGEST_S = 60
GIVE_UP_MS = 2000


class Exchange(Protocol):
    def swap(self, spoken: bytes) -> bytes: ...

    def hang_up(self) -> None: ...


class Stuck(Exception):
    record: Record | None = None
    done: tuple[Record, ...] | list[Record] = ()


class Phone:
    def __init__(self, script: Script, record: Record, vendors: Vendors) -> None:
        self.script = script
        self.record = record
        self.vendors = vendors
        self.size = record.rate * TICK_MS // 1000
        self.spoken = {(s.turn, s.part): s for s in spoken(script, record.rate)}
        self.speaking: list[tuple[int, int, int] | None] = []
        self.turn = 0
        self.reply: Reply | None = None
        self.played = 0
        self.sounding = 0
        self.resting = 0
        self.silent = 0
        self.unheard = 0

    async def talk(self, exchange: Exchange, alive: Callable[[], None]) -> None:
        loop = asyncio.get_running_loop()
        begun = loop.time()
        ticks = 0
        while not self._over():
            alive()
            if self.vendors.unscripted is not None:
                raise Stuck(f"the agent was asked {self.vendors.unscripted!r}")
            if self._gave_up and not isinstance(self._next(), After):
                raise Stuck(f"the bot fell silent before {self._next()}")
            if self.unheard * TICK_MS >= GIVE_UP_MS:
                turn = self.turn - 1
                raise Stuck(f"the speech to text never heard the caller in turn {turn}")
            ticks += 1
            due = begun + ticks * TICK_MS / 1000
            if due - begun > LONGEST_S:
                raise Stuck(f"turn {self.turn} waits for {self._next()}")
            await asyncio.sleep(due - loop.time())
            self._tick(exchange, round((loop.time() - due) * 1e9))
        self.record.events.append(HungUp(now()))
        exchange.hang_up()

    def _next(self) -> When:
        turns = self.script.turns
        if self.turn < len(turns):
            return turns[self.turn].when
        return self.script.hang_up

    @property
    def _gave_up(self) -> bool:
        return self.silent * TICK_MS >= GIVE_UP_MS

    @property
    def _lost(self) -> bool:
        reply = self.reply
        answered = reply is not None and reply.turn == self.turn - 1
        return (
            not self.speaking and not answered and self.vendors.waits_for(self.turn - 1)
        )

    def _over(self) -> bool:
        return (
            self.turn == len(self.script.turns)
            and not self.speaking
            and self._due(self.script.hang_up)
        )

    def _due(self, when: When) -> bool:
        reply = self.reply
        if self.turn and (reply is None or reply.turn != self.turn - 1):
            return False
        match when:
            case After(ms):
                return bool(self.resting) and self.resting * TICK_MS >= ms
            case Into(ms):
                return bool(self.sounding) and self.sounding * TICK_MS >= ms
            case Left(ms):
                assert reply is not None
                left = reply.end - self.played
                return reply.made and left <= ms * self.record.rate // 1000

    def _tick(self, exchange: Exchange, late: int) -> None:
        waiting = not self.speaking and self.turn < len(self.script.turns)
        if waiting and self._due(self._next()):
            self._speak()
        part = self.speaking.pop(0) if self.speaking else None
        mic = bytes(2 * self.size)
        if part is not None:
            turn, number, first = part
            mic = self.script.mic(first, self.size)
        at = now()
        played = exchange.swap(mic)
        if part is not None:
            speech = self.spoken[turn, number]
            if first == speech.first:
                self.record.events.append(Began(at, turn, number))
            if first + self.size == speech.end:
                self.record.events.append(Finished(at, turn, number))
        self.record.ticks.append(Tick(at, late, played))
        self.unheard = self.unheard + 1 if self._lost else 0
        self._follow(played)

    def _speak(self) -> None:
        number = 0
        for part in self.script.turns[self.turn].parts:
            match part:
                case Pause(ms):
                    self.speaking += [None] * (ms // TICK_MS)
                case Speech():
                    said = self.spoken[self.turn, number]
                    self.speaking += [
                        (self.turn, number, first)
                        for first in range(said.first, said.end, self.size)
                    ]
                    number += 1
        self.turn += 1
        self.sounding = self.resting = self.silent = 0

    def _follow(self, played: bytes) -> None:
        heard, _ = runs(played)
        self.played = max((run.end for run in heard), default=self.played)
        reply = self.vendors.reply
        if reply is None:
            self.resting += self.vendors.listening
            return
        if reply is not self.reply:
            self.reply, self.sounding, self.silent = reply, 0, 0
        if self.played > reply.first:
            self.sounding += 1
        mine = reply.made and reply.turn == self.turn - 1 and not self.speaking
        self.silent = self.silent + 1 if mine and not heard else 0
        over = reply.made and (self.played >= reply.end or self._gave_up)
        self.resting = self.resting + 1 if over else 0
