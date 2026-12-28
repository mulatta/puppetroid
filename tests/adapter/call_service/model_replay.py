import faulthandler
import json
import os
import resource
import subprocess
import sys
import threading
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from itf import read
from plays import Replay

LIMIT_S = float(os.environ.get("CALL_SERVICE_REPLAY_LIMIT", "60"))
MEMORY = 2 << 30
SAMPLED = ("ringing_", "talking_", "free_", "dialed_")


class Trace(Replay):
    def __init__(self, path: Path) -> None:
        super().__init__("replays")
        self.trace = path
        self.gap: str | None = None

    def id(self) -> str:
        return self.trace.name

    def at(self, where: str) -> None:
        say(at=where)

    async def replays(self) -> None:
        self.gap = await self.follows(read(self.trace, "s"))


def say(**said: Any) -> None:
    print(json.dumps(said), flush=True)


def work() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    for line in sys.stdin:
        trace, result = Trace(Path(line.strip())), unittest.TestResult()
        faulthandler.dump_traceback_later(LIMIT_S, exit=True)
        trace.run(result)
        faulthandler.cancel_dump_traceback_later()
        wrong = [text for _, text in [*result.failures, *result.errors]]
        say(
            done=trace.trace.name,
            wrong="\n".join(wrong) or None,
            crashed=bool(result.errors),
            gap=trace.gap,
        )


@dataclass
class Played:
    trace: str
    did: list[str] = field(default_factory=list)
    wrong: str | None = None
    crashed: bool = False
    gap: str | None = None


def stood(played: Played, told: str) -> str:
    where = played.did[-1] if played.did else "the beginning"
    return f"the replay did not go on after {where}\n{told}"


def replayed(paths: list[Path], stop: threading.Event, first: bool) -> list[Played]:
    results = []
    while paths and not stop.is_set():
        with subprocess.Popen(
            [sys.executable, __file__, "work"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as worker:
            assert worker.stdin and worker.stdout and worker.stderr
            for path in list(paths):
                if stop.is_set():
                    break
                played = Played(path.name.removesuffix(".itf.json"))
                results.append(played)
                paths.remove(path)
                worker.stdin.write(f"{path}\n")
                worker.stdin.flush()
                if not finishes(played, worker.stdout):
                    played.wrong = stood(played, worker.stderr.read())
                    stop.set()
                if first and played.wrong:
                    stop.set()
            worker.stdin.close()
    return results


def finishes(played: Played, lines: IO[str]) -> bool:
    for line in lines:
        said = json.loads(line)
        if "done" in said:
            played.wrong, played.gap = said["wrong"], said["gap"]
            played.crashed = said["crashed"]
            return True
        played.did.append(said["at"])
    return False


def main(folders: list[Path], summary: Path | None) -> int:
    paths = sorted(
        (path for folder in folders for path in folder.glob("*.itf.json")),
        key=lambda path: (path.name.startswith(SAMPLED), path.name),
    )
    if not paths:
        print(f"there is no trace in {folders}")
        return 1
    workers = min(int(os.environ.get("NIX_BUILD_CORES") or 0) or os.cpu_count() or 1, 8)
    with ThreadPoolExecutor(workers) as pool:
        stop, first = threading.Event(), "CALL_SERVICE_REPLAY_FIRST" in os.environ
        shares = [
            pool.submit(replayed, paths[n::workers], stop, first)
            for n in range(workers)
        ]
        results = sorted((one for share in shares for one in share.result()), key=str)
    if len(results) < len(paths):
        print(f"{len(paths) - len(results)} traces are left out")
    did = Counter(step.split()[-1] for one in results for step in one.did)
    gaps = {one.trace: one.gap for one in results if one.gap is not None}
    wrong = [(one.trace, one.wrong) for one in results if one.wrong is not None]
    wrong += [
        (name, f"a run that is written by hand stops: {gap}")
        for name, gap in gaps.items()
        if not name.startswith(SAMPLED)
    ]
    if not first and (unplayed := sorted(set(Replay.plays) - set(did))):
        wrong.append(("the traces", f"no trace plays {unplayed}"))
    crashed = {one.trace for one in results if one.crashed}
    for name, why in wrong:
        print(f"{'ERROR' if name in crashed else 'FAIL'} {name}\n{why}")
    told = {
        "traces": len(results),
        "whole": sum(one.gap is None and one.wrong is None for one in results),
        "failed": len(wrong),
        "cut": dict(Counter(gap.partition(": ")[2] for gap in gaps.values())),
        "steps": dict(did.most_common()),
    }
    print(json.dumps(told, indent=1))
    if summary is not None:
        summary.write_text(json.dumps(told | {"gaps": gaps, "wrong": dict(wrong)}))
    return 1 if wrong else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["work"]:
        work()
    else:
        given = os.environ.get("CALL_SERVICE_REPLAY_SUMMARY")
        sys.exit(main([*map(Path, sys.argv[1:])], Path(given) if given else None))
