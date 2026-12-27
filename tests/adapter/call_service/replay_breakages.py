import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from breakages import BREAKAGES, ROOT, SERVICE, Breakage

LIMIT_S = 10
TIME_S = 600

BROKEN = [
    Breakage(
        "a call that does not ring is said to be busy",
        "call.py",
        '        return "not_ringing"\n',
        '        return "busy"\n',
        "",
    ),
    Breakage(
        "an answer that worked says that the call ended",
        "api.py",
        "        return _answered(await self.desk.answer(request[CLIENT], id, asked))\n",
        '        shown = asdict(await self.desk.answer(request[CLIENT], id, asked))\n        shown["state"] = "ended"\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "a call that lost its owner is shown as ended by the other party",
        "api.py",
        '        return _answered(self.desk.show(request[CLIENT], request.match_info["id"]))\n',
        '        shown = asdict(self.desk.show(request[CLIENT], request.match_info["id"]))\n        if shown["why"] == "owner":\n            shown["why"] = "remote"\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "a list names no holder",
        "api.py",
        "        return _answered(self.desk.now(request[CLIENT]))\n",
        '        shown = asdict(self.desk.now(request[CLIENT]))\n        shown["calls"] = [one | {"held_by": None} for one in shown["calls"]]\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "a taken call lasts longer than its limit",
        "desk.py",
        "        self._longest_taken_s = max(longest_s, longest_taken_s)\n",
        "        self._longest_taken_s = 20 * max(longest_s, longest_taken_s)\n",
        "",
    ),
    Breakage(
        "an end is taken back after some seconds",
        "desk.py",
        "        self._end_until_over(id, RETRY_S)\n        if live.call.over:\n",
        "        self._end_until_over(id, RETRY_S)\n        asyncio.get_running_loop().call_later(5, self._endings.pop, id, None)\n        if live.call.over:\n",
        "",
    ),
    Breakage(
        "a client without the right dials",
        "desk.py",
        'if right == "none" or self._home is None:',
        "if self._home is None:",
        "",
    ),
    Breakage(
        "a new holder first hears the last sample of the one before",
        "talk.py",
        "                        await self.ws.send_bytes(samples)\n",
        '                        before = getattr(self.live, "last", None)\n                        if before and before[0] is not self.seat.held:\n                            await self.ws.send_bytes(before[1])\n                        self.live.last = (self.seat.held, samples)\n                        await self.ws.send_bytes(samples)\n',
        "",
    ),
    Breakage(
        "a refusal that comes after the end takes the last holder away",
        "desk.py",
        '        if live.call.over:\n            error = "ended"\n        elif error in',
        '        if live.call.over and error not in (None, "unknown"):\n            live.call = replace(live.call, hold=None)\n            error = "ended"\n        elif live.call.over:\n            error = "ended"\n        elif error in',
        "",
    ),
    Breakage(
        "an end that the phone took says that the call ended",
        "api.py",
        "        return _answered(await self.desk.end(request[CLIENT], id, asked))\n",
        '        shown = asdict(await self.desk.end(request[CLIENT], id, asked))\n        shown["state"] = "ended"\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "a dial does not show its number",
        "api.py",
        '        return _answered(self.desk.dialed(request[CLIENT], request.match_info["id"]))\n',
        '        shown = asdict(self.desk.dialed(request[CLIENT], request.match_info["id"]))\n        return web.json_response(shown | {"number": None})\n',
        "",
    ),
    Breakage(
        "a new stream does not begin with an active call",
        "api.py",
        '                await response.write(_event("calls", listing))\n',
        '                import dataclasses\n                on = [one for one in listing.calls if one.state != "active"]\n                await response.write(_event("calls", dataclasses.replace(listing, calls=on)))\n',
        "",
    ),
    Breakage(
        "the last holder alone reads another reason",
        "api.py",
        '        return _answered(self.desk.show(request[CLIENT], request.match_info["id"]))\n',
        '        shown = asdict(self.desk.show(request[CLIENT], request.match_info["id"]))\n        if shown["why"] == "owner" and shown["held_by"] == "you":\n            shown["why"] = "remote"\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "a call is always one of a stranger",
        "api.py",
        '        return _answered(self.desk.show(request[CLIENT], request.match_info["id"]))\n',
        '        shown = asdict(self.desk.show(request[CLIENT], request.match_info["id"]))\n        shown["caller"] = "stranger"\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "the end of the time is first told as one of the other party",
        "desk.py",
        '        self._change(live, state="ended", why=why)\n',
        '        if why == "time_limit":\n            self._publish(replace(live.call, state="ended", why="remote"))\n        self._change(live, state="ended", why=why)\n',
        "",
    ),
    Breakage(
        "a call that was hidden and then ended is not withdrawn",
        "desk.py",
        "            elif call.id in watcher.shown:\n",
        '            elif call.why == "remote":\n                continue\n            elif call.id in watcher.shown:\n',
        "",
    ),
    Breakage(
        "a list never answers",
        "api.py",
        "        return _answered(self.desk.now(request[CLIENT]))\n",
        "        await asyncio.Event().wait()\n        return _answered(self.desk.now(request[CLIENT]))\n",
        "",
    ),
    Breakage(
        "a list waits for a thread that never ends",
        "api.py",
        "        return _answered(self.desk.now(request[CLIENT]))\n",
        "        import threading\n        await asyncio.to_thread(threading.Event().wait)\n        return _answered(self.desk.now(request[CLIENT]))\n",
        "",
    ),
    Breakage(
        "a second stream of a client never begins",
        "api.py",
        "        with self.desk.watch(request[CLIENT]) as (listing, news):\n",
        "        if any(one.client == request[CLIENT] for one in self.desk._watchers) and not self.desk.now(request[CLIENT]).calls:\n            await asyncio.Event().wait()\n        with self.desk.watch(request[CLIENT]) as (listing, news):\n",
        "",
    ),
    Breakage(
        "an answer to a call that its owner ended never comes back",
        "api.py",
        "        return _answered(await self.desk.answer(request[CLIENT], id, asked))\n",
        '        try:\n            return _answered(await self.desk.answer(request[CLIENT], id, asked))\n        except Declined as e:\n            if e.refusal.call is not None and e.refusal.call.why == "owner":\n                await asyncio.Event().wait()\n            raise\n',
        "",
    ),
    Breakage(
        "an answer that waits is forgotten when the owner is lost",
        "desk.py",
        "            word = await asyncio.shield(held.word)\n",
        "            word = await asyncio.shield(held.word)\n            if self._owner is None:\n                await asyncio.Event().wait()\n",
        "",
    ),
    Breakage(
        "a later hold of a client has the value of the earlier one",
        "desk.py",
        "Hold(secrets.token_hex(16), name, began)",
        'Hold(f"hold-of-{name.client}", name, began)',
        "",
    ),
    Breakage(
        "an error is one revision behind",
        "desk.py",
        "return Refusal(error, self._run, self._rev, seen)",
        "return Refusal(error, self._run, max(self._rev - 1, 0), seen)",
        "",
    ),
    Breakage(
        "a list is one revision ahead of its calls",
        "desk.py",
        "return Listing(self._run, self._rev, views)",
        "return Listing(self._run, self._rev + 1, views)",
        "",
    ),
    Breakage(
        "an error leaves out the call that it is about",
        "desk.py",
        "        return Declined(error, self.refusal(error, live, client))",
        '        return Declined(error, self.refusal(error, None if error == "not_held" else live, client))',
        "",
    ),
    Breakage(
        "a WebSocket shows the call as it is when the audio opens",
        "desk.py",
        "                yield live, seat, audio, taken\n",
        "                yield live, seat, audio, view(live.call, client)\n",
        "",
    ),
    Breakage(
        "a take counts the time of the call anew",
        "desk.py",
        "            live.since + longest_s, self._hang_up",
        "            asyncio.get_running_loop().time() + longest_s, self._hang_up",
        "",
    ),
    Breakage(
        "every take adds time",
        "desk.py",
        "        self._limit(live, self._longest_taken_s)\n",
        "        self._limit(live, self._longest_taken_s * len(self._used[live.call.id]))\n",
        "",
    ),
    Breakage(
        "an open WebSocket does not stop the wait for one",
        "desk.py",
        "                seat.open = True\n                self._stop_vacant(live)\n",
        "                seat.open = True\n",
        "",
    ),
    Breakage(
        "a dial shows the hold of a call that is over",
        "desk.py",
        "        live.held = None\n        held.ends(gone)\n",
        '        if gone != "ended":\n            live.held = None\n        held.ends(gone)\n',
        "",
    ),
    Breakage(
        "a WebSocket that was replaced closes as taken",
        "talk.py",
        'REPLACED = Close(4001, "replaced")',
        'REPLACED = Close(4005, "replaced")',
        "",
    ),
    Breakage(
        "the phone is asked to answer twice",
        "desk.py",
        "        error = _error(await self._ask(op, live.call.id))\n        if live.call.over",
        "        await self._ask(op, live.call.id)\n        error = _error(await self._ask(op, live.call.id))\n        if live.call.over",
        "",
    ),
    Breakage(
        "an answer is confirmed before the phone took it",
        "desk.py",
        "        if held.answering:\n            word",
        "        if go is Go.ACT:\n            return view(live.call, client)\n        if held.answering:\n            word",
        "",
    ),
    Breakage(
        "a WebSocket gives another reason for the end",
        "talk.py",
        'type="ended", why=self.live.call.why',
        'type="ended", why="other"',
        "",
    ),
    Breakage(
        "a second WebSocket is a change of the call",
        "desk.py",
        "        while live.seat is not None:\n            live.seat.shut.set()\n",
        "        while live.seat is not None:\n            self._change(live)\n            live.seat.shut.set()\n",
        "",
    ),
    Breakage(
        "an answer without a word starts no wait for a WebSocket",
        "desk.py",
        "            self._count(live)\n            self._leave_vacant(live)\n            self._change(live)\n",
        "            self._count(live)\n            if error is None:\n                self._leave_vacant(live)\n            self._change(live)\n",
        "",
    ),
    Breakage(
        "a key that holds nothing is given up as if it had held the call",
        "call.py",
        '            return Go.ACT if held else "not_held"\n        case End',
        "            return Go.ACT if held else Go.OVER\n        case End",
        "",
    ),
    Breakage(
        "an end over the WebSocket is asked once",
        "desk.py",
        "                if ending.wanted:\n",
        '                if ending.wanted and ending.cause != "client":\n',
        "",
    ),
    Breakage(
        "a dial shows an earlier run",
        "desk.py",
        "            self._run,\n            dial.reason,",
        "            1,\n            dial.reason,",
        "",
    ),
    Breakage(
        "a stream leaves out a change when another waits",
        "api.py",
        "                while (seen := await _next(news)) is not None:\n                    await response.write(seen)\n",
        "                while (seen := await _next(news)) is not None:\n                    if news.qsize() == 1:\n                        continue\n                    await response.write(seen)\n",
        "",
    ),
    Breakage(
        "a refused decline ends the call later",
        "desk.py",
        "            if go is Go.ACT and error is not None:\n                raise",
        "            if error is not None:\n                self._end_unheld(id)\n            if go is Go.ACT and error is not None:\n                raise",
        "",
    ),
    Breakage(
        "the clients hear a second late that the owner is lost",
        "desk.py",
        "            self._owner = None\n            self._forsake()\n",
        "            self._owner = None\n            await asyncio.sleep(1)\n            self._forsake()\n",
        "",
    ),
    Breakage(
        "a list without a call has no revision",
        "desk.py",
        "return Listing(self._run, self._rev, views)",
        "return Listing(self._run, self._rev if views else 0, views)",
        "",
    ),
    Breakage(
        "a WebSocket that was refused keeps the next one waiting",
        "desk.py",
        "        finally:\n            live.seat = None\n            seat.left.set()\n",
        "        finally:\n            if seat.open:\n                live.seat = None\n            seat.left.set()\n",
        "",
    ),
    Breakage(
        "the wait for a WebSocket begins anew with a second one",
        "desk.py",
        "        seat = live.seat = Seat(held)\n",
        "        seat = live.seat = Seat(held)\n        self._stop_vacant(live)\n        self._leave_vacant(live)\n",
        "",
    ),
    Breakage(
        "the end of the other party has no reason",
        "desk.py",
        '    return "time_limit" if why == "limit" else why',
        '    return "other" if why == "remote" else why',
        "",
    ),
    Breakage(
        "a call that shows beside a dialed one is left alone",
        "desk.py",
        "        if live is None or live.held is None:\n",
        "        dialed = any(one.call.dial and not one.call.over for one in self._calls.values())\n        if (live is None and not dialed) or (live and live.held is None):\n",
        "",
    ),
    Breakage(
        "a call that the phone lost stays on",
        "desk.py",
        "                if live is not None:\n                    self._over(live, self._why(id, why))\n",
        '                if live is not None and why != "other":\n                    self._over(live, self._why(id, why))\n',
        "",
    ),
]

ALLOWED = [
    Breakage(
        "a list has a new field",
        "api.py",
        "        return _answered(self.desk.now(request[CLIENT]))\n",
        '        shown = asdict(self.desk.now(request[CLIENT]))\n        shown["calls"] = [one | {"version": 1} for one in shown["calls"]]\n        shown["version"] = 1\n        return web.json_response(shown)\n',
        "",
    ),
    Breakage(
        "an answer has a new field",
        "api.py",
        "    return web.json_response(asdict(shown))\n",
        '    return web.json_response(asdict(shown) | {"version": 1})\n',
        "",
    ),
    Breakage(
        "an error has a new field",
        "api.py",
        "    return web.json_response(asdict(refusal), status=status, headers=headers)\n",
        '    return web.json_response(asdict(refusal) | {"version": 1}, status=status, headers=headers)\n',
        "",
    ),
    Breakage(
        "an event has a new field",
        "api.py",
        "json.dumps(asdict(shown))",
        'json.dumps(asdict(shown) | {"version": 1})',
        "",
    ),
    Breakage(
        "a list takes a moment",
        "api.py",
        "        return _answered(self.desk.now(request[CLIENT]))\n",
        "        await asyncio.sleep(0.001)\n        return _answered(self.desk.now(request[CLIENT]))\n",
        "",
    ),
    Breakage(
        "an event comes twice",
        "desk.py",
        "                watcher.news.put_nowait(view(call, watcher.client))\n",
        "                watcher.news.put_nowait(view(call, watcher.client))\n                watcher.news.put_nowait(view(call, watcher.client))\n",
        "",
    ),
    Breakage(
        "a stream brings a new kind of event",
        "api.py",
        "                while (seen := await _next(news)) is not None:\n                    await response.write(seen)\n",
        "                while (seen := await _next(news)) is not None:\n                    await response.write(seen)\n                    await response.write(b'event: service-info\\ndata: {\"available\":true}\\n\\n')\n",
        "",
    ),
    Breakage(
        "a WebSocket brings a new kind of message",
        "talk.py",
        '            await self._tell(type="held", call=asdict(held))\n',
        '            await self._tell(type="held", call=asdict(held))\n            await self._tell(type="news")\n',
        "",
    ),
    Breakage(
        "a change takes two revisions",
        "desk.py",
        "        self._rev += 1\n",
        "        self._rev += 2\n",
        "",
    ),
    Breakage(
        "an answer takes a moment",
        "api.py",
        "        return _answered(await self.desk.answer(request[CLIENT], id, asked))\n",
        "        shown = await self.desk.answer(request[CLIENT], id, asked)\n        await asyncio.sleep(0.005)\n        return _answered(shown)\n",
        "",
    ),
    Breakage(
        "a start skips some runs",
        "store.py",
        "SET run = max(run + 1, ?)",
        "SET run = max(run + 1000000, ?)",
        "",
    ),
]

LATE = (
    "the owner of the replay learns of each end at once, and its clients read at once"
)
SAME_TURN = "the message must come in the same turn of the loop as the take"
OPERATOR = "the operator changes nothing but the list of allowed numbers"
MALFORMED = "the clients of the replay send no malformed request"
MANY = "the replay has two calls, and forgetting takes over a hundred"
LOG = "the replay reads no log"
OVER = "no call of the replay rings after its end"
ONCE = "the replay dials once"
PATIENT = "each client of the replay waits for its reply"
PROCESS = "the replay runs one service, and in its own process"
COMMANDS = "the replay runs no command"
STORE = "the replay begins with a new store and has it alone"
DISK = "the disk of the replay takes every write at once"
RECORDS = "the replay records no call"
UNSEEN: Mapping[str, str] = {
    "the value of a hold is printed": LOG,
    "nothing says that a store is new": LOG,
    "a stream that nobody reads grows without end": "the clients read all the time",
    "a client may be slower than the contract says": "the clients read all the time",
    "a call that ended is forgotten one too early": MANY,
    "the used keys go with the call": MANY,
    "a known dial is refused once the right is gone": OPERATOR,
    "a repeated dial is read with the country of today": OPERATOR,
    "a repeated dial is read with the national prefix of today": OPERATOR,
    "a client dials a blocked number": OPERATOR,
    "a client dials a number that the host never dials": OPERATOR,
    "a dialed call that nobody picked up ends without its reason": OPERATOR,
    "a WebSocket that waited opens for a hold that was lost": (
        "the service judges the request again before the WebSocket opens"
    ),
    "an end over the WebSocket of an earlier hold ends the call": SAME_TURN,
    "an earlier hold still hears the call": SAME_TURN,
    "an earlier hold still speaks": SAME_TURN,
    "the audio of a call goes on after the owner is lost": LATE,
    "a call that left the list of ended calls keeps its audio without the owner": MANY,
    "a reader that outlived its WebSocket keeps its audio without the owner": LATE,
    "a WebSocket reads on for the end of its call after the owner is lost": LATE,
    "what waited for the client is told after the owner was lost": LATE,
    "a count that was read before the owner was lost closes the recording": RECORDS,
    "no line says how much audio arrived after the end of a call": LOG,
    "what came before the end of a call is not told": SAME_TURN,
    "a long message goes on after its hold": SAME_TURN,
    "the query is read before the handshake": MALFORMED,
    "a field that is given twice is taken": MALFORMED,
    "a run that is no integer is taken": MALFORMED,
    "a stranger learns the run of the service": MALFORMED,
    "a dial that failed counts for the limit of a day": ONCE,
    "a dial that failed on a full disk counts for the limit of a day": ONCE,
    "a late word of the owner settles a dial a second time": ONCE,
    "a hold that was taken leaves no row": "no client reads the rows of the holds",
    "a call that is over rings again": OVER,
    "a call that no client saw rings again once it is over": OVER,
    "a request whose body does not come keeps its connection": (
        "the clients of the replay send whole requests"
    ),
    "a request for a dial that goes takes the dial from the others": PATIENT,
    "an answer that nobody waits for any more is lost for the others": PATIENT,
    "a stream forgets the wrong call": MANY,
    "a second service uses the store of the first": PROCESS,
    "a child of the service keeps the lock of the store": PROCESS,
    "a service opens its store before it has its port": PROCESS,
    "a new store counts its runs from one": STORE,
    "a service writes into the file of another program": STORE,
    "a migration drops the dials without a result": STORE,
    "a dial from before its country was kept is read with none": STORE,
    "a dial from before its prefix was kept is read with none": STORE,
    "a dial is refused with the number that it showed": STORE,
    "a command reads a number without the country of the service": COMMANDS,
    "the service does not keep its country for the commands": COMMANDS,
    "a store from before the recordings gets no table for them": STORE,
    "a file of another program that has a run is taken for a store": STORE,
    "a store that lacks its recordings is opened": STORE,
    "a store that a later service changed meanwhile gets a lower version": STORE,
    "a store that another makes meanwhile is taken for a foreign file": STORE,
    "a store that another opens at the same time is not opened": STORE,
    "a write beside a store that closes waits for ever": STORE,
    "a result that the disk refused is not written any more": DISK,
    "a row that the disk refused is dropped": DISK,
    "a write goes ahead of one that the disk refused": DISK,
    "the event loop waits for a hold to be written": DISK,
    "the event loop waits for a dial to be written": DISK,
    "a dial is sent before the disk took it": DISK,
    "the writes that the disk refused change their order": DISK,
    "a dial that waits for the disk is not found by its key": DISK,
    "a dial that waits for the disk is not found by its id": DISK,
    "the owner is not asked which samples left": RECORDS,
    "what the phone got just before a take is not recorded": RECORDS,
    "a recording starts after its hold": RECORDS,
    "the first sound of a call is not recorded when it meets the end": RECORDS,
    "a recording begins before its client is told the start": RECORDS,
    "a recording begins behind the start that its client was told": RECORDS,
    "a start that waited for the client is not told after the end of the call": LATE,
    "the audio waits until the disk took the count": RECORDS,
    "a recording whose row the disk refuses is given up": RECORDS,
    "a commit that fails keeps the lock of its file": RECORDS,
    "every write waits for an encoder from before": RECORDS,
    "an encoder that outlives the service holds no lock": RECORDS,
    "a recovery settles a recording that still ends": RECORDS,
    "the retention deletes hashes that the owner did not take": RECORDS,
    "a service that stops leaves its recording open": RECORDS,
}


def replays(change: Breakage, folders: Sequence[Path]) -> tuple[int, str]:
    text = (ROOT / SERVICE / change.file).read_text()
    if (found := text.count(change.old)) != 1:
        return -1, f"{change.file} has its text {found} times"
    with tempfile.TemporaryDirectory() as made:
        shutil.copytree(ROOT / "src", made, dirs_exist_ok=True)
        broken = Path(made) / SERVICE.relative_to("src") / change.file
        broken.chmod(0o644)
        broken.write_text(text.replace(change.old, change.new))
        here = Path(__file__).parent
        told = subprocess.run(
            [sys.executable, here / "model_replay.py", *folders],
            check=False,
            env=os.environ
            | {
                "PYTHONPATH": os.pathsep.join(map(str, (made, ROOT / "tests", here))),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NIX_BUILD_CORES": "1",
                "CALL_SERVICE_REPLAY_FIRST": "1",
                "CALL_SERVICE_REPLAY_LIMIT": str(LIMIT_S),
            },
            capture_output=True,
            text=True,
            timeout=TIME_S,
        )
    return told.returncode, told.stdout + told.stderr


def noticed(change: Breakage, folders: Sequence[Path]) -> str | None:
    for some in (folders[:1], folders):
        status, told = replays(change, some)
        if status == 1 and "\nFAIL " in f"\n{told}":
            return None
        if status:
            return told[-2000:]
    return "every trace plays to its end"


def passed(change: Breakage, folders: Sequence[Path]) -> str | None:
    status, told = replays(change, folders)
    return told[-2000:] if status else None


def main(folders: Sequence[Path]) -> int:
    known = {breakage.what for breakage in BREAKAGES}
    if strange := UNSEEN.keys() - known:
        print(f"no breakage is called {sorted(strange)}")
        return 1
    broken = [one for one in (*BREAKAGES, *BROKEN) if one.what not in UNSEEN]
    workers = min(int(os.environ.get("NIX_BUILD_CORES") or 0) or os.cpu_count() or 1, 8)
    with ThreadPoolExecutor(workers) as pool:
        seen = pool.map(lambda one: noticed(one, folders), broken)
        allowed = pool.map(lambda one: passed(one, folders[:1]), ALLOWED)
        missed = [(one, why) for one, why in zip(broken, seen, strict=True) if why]
        failed = [(one, why) for one, why in zip(ALLOWED, allowed, strict=True) if why]
    for one, why in missed:
        print(f"not noticed: {one.what}: {why}")
    for one, why in failed:
        print(f"allowed, and it fails: {one.what}: {why}")
    print(f"the replay notices {len(broken) - len(missed)} of {len(broken)} breakages")
    print(f"it passes {len(ALLOWED) - len(failed)} of {len(ALLOWED)} allowed changes")
    print(f"it cannot see {len(UNSEEN)} breakages")
    return 1 if missed or failed else 0


if __name__ == "__main__":
    raise SystemExit(main([*map(Path, sys.argv[1:])]))
