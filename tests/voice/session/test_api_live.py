import asyncio
import json
import signal
import sys
import unittest
from pathlib import Path
from time import time
from typing import Any

from bench import NUMBER
from faults import CUT, TALK
from live_scene import LiveScene
from measure import measure
from report import Outcome, judged
from run import Net, take
from voice_scene import BRIEF, KEYS

THROUGH = (sys.executable, str(Path(__file__).with_name("through_api.py")))
GREETS = BRIEF | {"first": "Good evening.", "goodbye": "Goodbye."}


class OnTheBench(unittest.TestCase):
    def test_the_bench_finds_no_fault_in_a_call_through_the_api(self):
        for script in (TALK, CUT):
            with self.subTest(script=script):
                got = measure(script, take(script, THROUGH, Net(delay_ms=1), seed=0))
                found = judged(got, 16000).values()
                failed = [one.why for one in found if one.outcome is Outcome.FAILED]
                self.assertEqual(failed, [])
                self.assertEqual(len(got.interruptions), script is CUT)


class Live(LiveScene):
    def texts(self) -> list[str]:
        return [text for _, text in self.vendors.read]

    async def test_an_agent_that_is_killed_leaves_nobody_waiting(self):
        agent = await self.spawns("agent_process.py", json.dumps(GREETS))
        self.shows("c7", "ringing")
        await self.until(lambda: self.texts() == ["Good evening."])
        await self.until(lambda: self.vendors.stt is not None)
        await self.vendors.hears("Hello.")
        await self.until(lambda: self.texts()[1:] == ["You said Hello."])
        await self.stops(agent, signal.SIGKILL)
        begun = self.now()
        await self.vendors.hears("Are you there?")
        await self.until(lambda: "end" in self.asked_for)
        self.assertLess(self.now() - begun, 6)
        self.assertEqual(self.texts()[2:], ["Goodbye."])
        after = await self.small_agent(None)
        await after.leaves()
        after.seq = 0
        await after.connects()
        ended = await after.state("ended")
        self.assertEqual(ended["why"], "agent_gone")
        self.assertIn({"who": "person", "text": "Are you there?"}, ended["record"])

    async def test_a_program_that_is_told_to_stop_hangs_up_and_says_so(self):
        agent = await self.small_agent()
        self.shows("c7", "ringing")
        await agent.state("on")
        await self.until(lambda: self.vendors.stt is not None)
        self.assertEqual(await self.stops(self.voice), 0)
        self.assertEqual((await agent.state("ended"))["why"], "stopped")
        await self.until(lambda: self.asked_for == ["answer", "end"])
        self.assertEqual(agent.wrong, [])

    async def test_a_program_that_starts_again_names_another_run(self):
        agent = await self.small_agent()
        self.shows("c7", "ringing")
        await agent.state("on")
        before = agent.run
        await self.dies(agent)
        await self.starts_again()
        await agent.connects()
        self.assertNotEqual(agent.run, before)
        self.assertEqual(agent.seq, 0)
        await self.until(lambda: self.asked_for == ["answer", "end"])

    async def test_a_dial_that_is_sent_again_to_another_run_rings_once(self):
        agent = await self.small_agent(None)
        await agent.dials(BRIEF, NUMBER)
        await self.until(lambda: self.asked_for == ["dial"])
        await self.dies(agent)
        await self.starts_again()
        await agent.connects()
        status, shown = await agent.dials(BRIEF, NUMBER)
        self.assertEqual((status, shown["state"]), (202, "dialing"))
        self.shows("c9", "ended", cause="remote", ms=None)
        ended = await agent.until(
            "call", lambda told: (told["id"], told["state"]) == (shown["id"], "ended")
        )
        self.assertEqual((ended["why"], ended["detail"]), ("no_answer", "remote"))
        self.assertEqual(self.asked_for.count("dial"), 1)

    async def test_a_token_that_the_service_does_not_know_ends_the_program(self):
        self.places["token"] = "another"
        self.assertEqual(await self.stops(self.voice), 0)
        stopped = await self.spawns("program.py")
        self.assertEqual(await asyncio.wait_for(stopped.wait(), 15), 1)


class Rings(LiveScene):
    def noted(self) -> list[dict[str, Any]]:
        path = self.folder / "rings.json"
        if not path.exists():
            return []
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        return json.loads(path.read_text())

    async def rings_unanswered(self) -> float:
        self.shows("c7", "ringing")
        await self.until(lambda: len(self.noted()) == 1)
        [ring] = self.noted()
        self.assertEqual(ring.keys(), {"id", "number", "time", "told"})
        self.assertEqual(ring["number"], NUMBER)
        self.assertAlmostEqual(ring["time"], time(), delta=5)
        return ring["time"]

    async def test_a_ring_that_a_dead_program_missed_is_told_once(self):
        began = await self.rings_unanswered()
        await self.dies()
        self.shows("c7", "ended", cause="remote", ms=None)
        await asyncio.sleep(1)
        await self.starts_again()
        other = await self.small_agent(None)
        await asyncio.sleep(1)
        self.assertEqual(other.events, [])
        await self.dies(other)
        await self.starts_again()
        agent = await self.small_agent(GREETS)
        told = await agent.state("ended")
        self.assertEqual((told["why"], told["detail"]), ("missed", None))
        self.assertEqual((told["number"], told["time"]), (NUMBER, began))
        self.assertEqual((told["direction"], told["record"]), ("incoming", []))
        self.assertEqual(self.noted(), [])
        await self.dies(agent)
        await self.starts_again()
        await agent.connects()
        self.shows("c8", "ringing")
        await agent.until("call", lambda told: told["state"] == "on")
        self.assertEqual(len(agent.events), 3)
        self.assertEqual(agent.wrong, [])

    async def test_a_ring_that_goes_on_is_answered_and_not_missed(self):
        began = await self.rings_unanswered()
        await self.dies()
        await asyncio.sleep(1)
        await self.starts_again()
        await asyncio.sleep(1)
        agent = await self.small_agent(GREETS)
        self.assertEqual((await agent.state("on"))["time"], began)
        await self.until(lambda: self.noted() == [])
        await self.dies(agent)
        await self.starts_again()
        await agent.connects()
        await self.until(lambda: self.asked_for == ["answer", "end"])
        self.assertNotIn("missed", [told["why"] for told in agent.told("call")])

    async def test_a_ring_that_ended_without_an_agent_is_told_after_a_restart(self):
        began = await self.rings_unanswered()
        self.shows("c7", "ended", cause="remote", ms=None)
        await asyncio.sleep(1)
        await self.dies()
        await self.starts_again()
        agent = await self.small_agent(GREETS)
        told = await agent.state("ended")
        self.assertEqual((told["why"], told["time"]), ("missed", began))
        await self.until(lambda: self.noted() == [])
        await self.dies(agent)
        await self.starts_again()
        await agent.connects()
        await asyncio.sleep(1)
        self.assertEqual(len(agent.told("call")), 1)

    async def test_a_note_that_cannot_be_read_or_written_stops_no_call(self):
        await self.dies()
        (self.folder / "rings.json").write_text("[{}]")
        (self.folder / "rings.new").mkdir()
        await self.starts_again()
        agent = await self.small_agent(GREETS)
        self.shows("c7", "ringing")
        await agent.state("on")


class Curl(LiveScene):
    async def curls(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        more = [] if body is None else ["--data", json.dumps(body)]
        process = await self._curl("-X", method, *more, f"http://voice{path}")
        told, _ = await asyncio.wait_for(process.communicate(), 10)
        return json.loads(told)

    async def _curl(self, *arguments: str) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            "curl",
            "--silent",
            "--no-buffer",
            "--unix-socket",
            str(self.socket_path),
            *arguments,
            stdout=asyncio.subprocess.PIPE,
        )

    async def test_curl_places_a_call_and_answers_in_it(self):
        hello = {"version": 1, "keys": KEYS, "incoming": None}
        welcome = await self.curls("PUT", "/v1/agent", hello)
        place = f"run={welcome['run']}&after={welcome['seq']}"
        stream = await self._curl(f"http://voice/v1/events?{place}")
        self.addAsyncCleanup(self.stops, stream)
        assert stream.stdout is not None
        self.assertEqual(await stream.stdout.readline(), b": keep-alive\n")

        async def told(name: str, *states: str) -> dict[str, Any]:
            assert stream.stdout is not None
            while True:
                line = await asyncio.wait_for(stream.stdout.readline(), 10)
                self.assertTrue(line)
                if line == f"event: {name}\n".encode():
                    await stream.stdout.readline()
                    data = json.loads((await stream.stdout.readline())[6:])
                    if not states or data["state"] in states:
                        return data

        dial = {"client_key": "k1", "number": NUMBER, "brief": GREETS}
        shown = await self.curls("POST", "/v1/dials", dial)
        self.assertEqual((await told("call"))["id"], shown["id"])
        await self.until(lambda: self.asked_for == ["dial"])
        self.shows("c9", "active")
        await told("call", "on")
        self.assertEqual((await told("heard"))["text"], "Good evening.")
        await self.vendors.hears("Who is there?")
        asked = await told("turn")
        self.assertEqual(asked["text"], "Who is there?")
        piece = {"turn": asked["turn"], "at": 0, "text": "It is me.", "then": "end"}
        taken = await self.curls("POST", f"/v1/calls/{shown['id']}/say", piece)
        self.assertEqual(taken, {"turn": 1, "at": 9, "state": "over"})
        self.assertTrue((await told("heard"))["whole"])
        await self.curls("POST", f"/v1/calls/{shown['id']}/end")
        ended = await told("call", "ended")
        self.assertEqual(ended["why"], "agent")
        self.assertEqual(
            [line["text"] for line in ended["record"]],
            ["Good evening.", "Who is there?", "It is me.", "Goodbye."],
        )


if __name__ == "__main__":
    unittest.main()
