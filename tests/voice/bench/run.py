import argparse
import asyncio
import hashlib
import json
import os
import shlex
import shutil
import signal
import sys
import time
from asyncio.subprocess import Process
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from call import Exchange, carry, order
from machine import timed
from measure import NotInterrupted, Unanswered, measure, tally
from phone import Phone, Stuck
from record import Cleared, Given, Marked, Record, Returned, Sent, now
from report import (
    Finding,
    Limit,
    Numbers,
    Outcome,
    Run,
    compared,
    decided,
    judged,
    load,
    numbers,
    ruled,
    save,
    shown,
    trace,
)
from script import TICK_MS, Script
from scripts import scripts
from vendors import Vendors
from wire import BINARY, Hop

HERE = Path(__file__).parent
PLAIN = (sys.executable, str(HERE / "plain.py"))
ALONE = (sys.executable, str(HERE / "alone.py"))
RATE = 16000
REST_S = 3
LEAVES_S = 1
STOPS_S = 5
ROUNDS = 10
CALLS = 2
STATUS = {Outcome.PASSED: 0, Outcome.FAILED: 1, Outcome.UNDECIDED: 3}


@dataclass(frozen=True, slots=True)
class Net:
    delay_ms: float = 0
    jitter_ms: float = 0

    @property
    def reach(self) -> int:
        return round((self.delay_ms + self.jitter_ms + 2 * TICK_MS) * 1e6)


def _index_the_voice(script: Script) -> None:
    script.read(script.mic(0, 1))


async def _ended(child: Process) -> int:
    try:
        return await asyncio.wait_for(child.wait(), LEAVES_S)
    except TimeoutError:
        child.terminate()
    try:
        code = await asyncio.wait_for(child.wait(), STOPS_S)
    except TimeoutError:
        raise Stuck("the build did not end when it was told to") from None
    return 0 if code in (-signal.SIGTERM, 128 + signal.SIGTERM) else code


def take(script: Script, build: Sequence[str], net: Net, seed: int) -> Record:
    (record,) = takes(script, build, net, seed, calls=1)
    return record


def takes(
    script: Script, build: Sequence[str], net: Net, seed: int, calls: int
) -> list[Record]:
    _index_the_voice(script)
    record = Record(RATE, reach=net.reach)
    done: list[Record] = []

    def sent(kind: int, payload: bytes) -> None:
        if kind == BINARY:
            record.events.append(Sent(now(), payload))
            return
        match order(payload):
            case "clear", _:
                record.events.append(Cleared(now()))
            case "mark", str(name):
                record.events.append(Marked(now(), name))

    def given(kind: int, payload: bytes) -> None:
        if kind == BINARY:
            record.events.append(Given(now(), payload))
            return
        match order(payload):
            case "mark", str(name):
                record.events.append(Returned(now(), name))

    async def one_call(
        exchange: Exchange, vendors: Vendors, alive: Callable[[], None]
    ) -> None:
        nonlocal record
        record = Record(RATE, reach=net.reach)
        vendors.begin(record)
        exchange.ring()
        taken = Record(RATE, reach=net.reach)
        async with timed(taken.trips):
            await Phone(script, record, vendors).talk(exchange, alive)
        for _ in range(REST_S * 1000 // TICK_MS):
            if not vendors.sockets:
                break
            await asyncio.sleep(TICK_MS / 1000)
        taken.events += record.events
        taken.ticks += record.ticks
        done.append(taken)

    async def work(exchange: Exchange) -> None:
        vendors = Vendors(script, record)
        service = int(exchange.url.rpartition(":")[2])
        hop = Hop(service, net.delay_ms, net.jitter_ms, seed, sent, given)
        async with vendors.open() as urls, hop.open() as port:
            call = f"http://127.0.0.1:{port}"
            places = {"call": call, "token": exchange.token, "calls": calls, **urls}
            child = await asyncio.create_subprocess_exec(
                *build, env=os.environ | {"VOICE_BENCH": json.dumps(places)}
            )

            def alive() -> None:
                if child.returncode is not None:
                    raise Stuck(f"the build ended with {child.returncode}")

            try:
                for _ in range(calls):
                    await one_call(exchange, vendors, alive)
                if code := await _ended(child):
                    raise Stuck(f"the build ended with {code} after the call")
            finally:
                if child.returncode is None:
                    child.kill()
                await child.wait()

    try:
        carry(RATE, work)
    except Stuck as stuck:
        stuck.record, stuck.done = record, done
        raise
    return done


def _conditions(script: Script, build: Sequence[str], net: Net) -> dict[str, Any]:
    program = os.path.realpath(shutil.which(build[0]) or build[0])
    files = [Path(part) for part in build[1:] if Path(part).is_file()]
    return {
        "build": [program, *build[1:]],
        "files": {
            str(file): hashlib.sha256(file.read_bytes()).hexdigest()[:12]
            for file in files
        },
        "script": hashlib.sha256(repr(script).encode()).hexdigest()[:12],
        "rate": RATE,
        "delay_ms": net.delay_ms,
        "jitter_ms": net.jitter_ms,
    }


def ran(
    name: str,
    script: Script,
    build: Sequence[str],
    net: Net,
    seed: int,
    calls: int = 1,
) -> tuple[Run, list[Record]]:
    before, begun = os.getloadavg()[0], time.monotonic()
    conditions = _conditions(script, build, net)
    stuck = None
    try:
        records = takes(script, build, net, seed, calls)
    except Stuck as why:
        stuck, records = why, [*why.done, why.record or Record(RATE)][:calls]
    got = [
        _judged(script, record, stuck if at == len(records) - 1 else None)
        for at, record in enumerate(records)
    ]
    found, told, frames = got[0]
    for others, _, more in got[1:]:
        wrong = [
            f"{limit}: {one.why}"
            for limit, one in others.items()
            if one.outcome is Outcome.FAILED
        ]
        outcome = Outcome.FAILED if wrong else Outcome.PASSED
        found[str(Limit.NEXT)] = Finding(outcome, "; ".join(wrong))
        frames = [*frames, *more]
    loads = [before, os.getloadavg()[0]]
    took = time.monotonic() - begun
    return Run(name, told, frames, found, conditions, loads, took), records


def _judged(
    script: Script, record: Record, stuck: Stuck | None
) -> tuple[dict[str, Finding], Numbers, list[float]]:
    try:
        if stuck is not None:
            raise stuck
        got = measure(script, record)
    except (Stuck, Unanswered, NotInterrupted) as why:
        broke = Finding(Outcome.FAILED, f"{why}\n{tally(script, record)}")
        return {str(Limit.WHOLE): broke}, {}, []
    return judged(got, RATE), numbers(got), got.frames


def _same(one: dict[str, Any], two: dict[str, Any], *, builds: bool) -> None:
    for key in one.keys() | two.keys():
        if one.get(key) != two.get(key) and (builds or key not in ("build", "files")):
            raise SystemExit(
                f"these runs differ in {key}: {one.get(key)} and {two.get(key)}"
            )


def _take(asked: argparse.Namespace) -> int:
    asked.out.mkdir(parents=True, exist_ok=True)
    kept = asked.out / "runs.jsonl"
    net = Net(asked.delay_ms, asked.jitter_ms)
    known = scripts()
    runs = load(kept) if kept.exists() else {}
    names = asked.script or list(known)
    for name in names:
        for run in runs.get(name, []):
            _same(
                run.conditions, _conditions(known[name], asked.build, net), builds=True
            )
    for _ in range(asked.times):
        if asked.decide and runs and decided(_all(runs)) is not Outcome.UNDECIDED:
            break
        for name in names:
            seed = len(runs.setdefault(name, []))
            run, records = ran(name, known[name], asked.build, net, seed, CALLS)
            for at, record in enumerate(records):
                (asked.out / f"{name}-{seed}.{at}.trace.jsonl").write_text(
                    trace(record, known[name].read)
                )
            save(kept, run)
            runs[name].append(run)
    return _show(kept, asked.build)


def _all(runs: dict[str, list[Run]]) -> list[Run]:
    return [run for taken in runs.values() for run in taken]


def _show(path: Path, build: Sequence[str] = ()) -> int:
    runs = load(path)
    for name, taken in runs.items():
        print(f"{name}, {len(taken)} runs\n{shown(taken)}\n")
    every = _all(runs)
    print(ruled(every))
    outcome = decided(every)
    if outcome is Outcome.UNDECIDED:
        again = shlex.join(build or every[0].conditions["build"])
        call = sum(run.seconds for run in every) / len(every)
        print(
            f"\nTo decide the rest, {call * len(scripts()):.0f} s a round:\n"
            f"run.py judge {path.parent} -- {again}"
        )
    return STATUS[outcome]


def _compare(asked: argparse.Namespace) -> int:
    base, other = load(asked.base), load(asked.other)
    both = [name for name in base if name in other]
    if not both:
        raise SystemExit("the two have no script in common")
    for name in both:
        _same(base[name][0].conditions, other[name][0].conditions, builds=False)
        print(f"{name}: {compared(base[name], other[name])}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    taking = commands.add_parser("take", help="take calls of some scripts")
    taking.add_argument("--script", action="append", choices=scripts())
    taking.add_argument("--times", type=int, default=1)
    taking.set_defaults(decide=False)
    judging = commands.add_parser(
        "judge", help="take rounds of every script until each limit is decided"
    )
    judging.add_argument("--rounds", type=int, default=ROUNDS, dest="times")
    judging.set_defaults(decide=True, script=None)
    for command in (taking, judging):
        command.add_argument("out", type=Path)
        command.add_argument("--delay-ms", type=float, default=3)
        command.add_argument("--jitter-ms", type=float, default=1.5)
        command.add_argument("build", nargs="*", default=PLAIN)
    showing = commands.add_parser("show")
    showing.add_argument("runs", type=Path)
    comparing = commands.add_parser("compare")
    comparing.add_argument("base", type=Path)
    comparing.add_argument("other", type=Path)
    asked = parser.parse_args()
    match asked.command:
        case "take" | "judge":
            return _take(asked)
        case "show":
            return _show(asked.runs)
        case _:
            return _compare(asked)


if __name__ == "__main__":
    sys.exit(main())
