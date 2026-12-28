import asyncio
import contextlib
import os
import re
import runpy
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import MappingProxyType
from typing import Any

from bench import DIALS, NUMBER, RATE, TOKENS, WAIT, FakeLink, Phone, Service
from between import Fate
from fakecompanion import described
from line_scene import Scene

from puppetroid.call_client import line

EXAMPLE = Path(__file__).parents[3] / "docs" / "guide" / "calls-line.py"
GUIDE = EXAMPLE.with_suffix(".md")
QUIET = bytes(320)


class Example(Service):
    config = DIALS
    dialers = MappingProxyType({"first": "listed"})

    async def example(self, *argv: str) -> asyncio.subprocess.Process:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(EXAMPLE),
            *argv,
            env=os.environ | {"CALLS_URL": self.url, "CALLS_TOKEN": TOKENS["first"]},
            stdout=asyncio.subprocess.PIPE,
        )
        self.addAsyncCleanup(self.killed, process)
        return process

    async def killed(self, process: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()

    async def prints(self, process: asyncio.subprocess.Process, text: str) -> None:
        assert process.stdout is not None
        async with asyncio.timeout(WAIT * 5):
            while text not in (line := (await process.stdout.readline()).decode()):
                self.assertTrue(line, f"the example never printed {text}")

    async def next_of(self, phone: Phone) -> dict[str, Any]:
        async with asyncio.timeout(WAIT * 5):
            while True:
                with contextlib.suppress(TimeoutError):
                    if (request := await phone.receive()) is not None:
                        return request

    async def speaks(self, link: FakeLink) -> None:
        async with asyncio.timeout(WAIT):
            while await link.exchange(QUIET) == QUIET:
                await asyncio.sleep(0.005)

    async def test_it_answers_and_stops_its_tone_when_spoken_to(self):
        link = await self.sounding()
        phone, _ = await self.ringing()
        example = await self.example()
        request = await self.next_of(phone)
        self.assertEqual(request["type"], "answer")
        phone.send(type="result", id=request["id"], outcome="executed")
        phone.call("c7", "active", NUMBER)
        await self.speaks(link)
        await self.prints(example, f"hears {RATE}")
        await link.exchange(b"\xff\x7f" * 160)
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=9)
        await self.prints(example, "over Ended(why='client')")

    async def test_it_places_a_call(self):
        link = await self.sounding()
        phone, _ = await self.started()
        example = await self.example(NUMBER)
        request = await self.next_of(phone)
        self.assertEqual((request["type"], request["number"]), ("dial", NUMBER))
        phone.send(type="result", id=request["id"], outcome="executed")
        for state in ("dialing", "active"):
            marked = described("c9", state, NUMBER, dialed=True)
            phone.send(type="call", **marked, request=request["request"])
            if state == "dialing":
                await self.prints(example, "holds c9")
        await self.speaks(link)
        marked = described("c9", "ended", NUMBER, dialed=True, cause="remote", ms=9)
        phone.send(type="call", **marked, request=request["request"])
        await self.prints(example, "over Ended(why='remote')")
        self.assertEqual(await asyncio.wait_for(example.wait(), WAIT), 0)


class Guide(Scene):
    async def talk(self, call: line.Call) -> None:
        self.talks.append(call)
        async for audio in call.audio:
            async for _ in audio:
                pass

    async def follows_the_guide(self, number: int) -> None:
        self.talks: list[line.Call] = []
        blocks = re.findall(r"```python\n(.*?)```", GUIDE.read_text(), re.DOTALL)
        answers = "".join(block for block in blocks if "ring.answer()" in block)
        loops = [block for block in blocks if "line.rings()" in block]
        self.assertEqual(len(loops), 2)
        body = textwrap.indent(answers + loops[number], "    ")
        names = {"url": self.front.url, "token": TOKENS["first"], "talk": self.talk}
        names |= vars(line) | {"asyncio": asyncio}
        with tempfile.NamedTemporaryFile("w", suffix=".py") as script:
            script.write(f"async def program():\n{body}")
            script.flush()
            program = runpy.run_path(script.name, names)["program"]
        await self.begin()
        self.keep(program())

    async def gives_up(self, call: str) -> None:
        answers = self.front.count("answer")
        self.front.give("answer", Fate(before=0.3))
        self.shows(call, "ringing")
        await self.front.nth(answers + 1, "answer")
        self.shows(call, "ended", cause="remote", ms=None)
        await asyncio.sleep(1)

    async def answers_after_a_caller_who_gave_up(self, number: int) -> None:
        await self.follows_the_guide(number)
        await self.gives_up("c7")
        self.shows("c8", "ringing")
        await self.until(lambda: self.talks, 5)
        self.assertEqual(self.talks[0].id, "c8")

    async def test_the_first_loop_goes_on_after_a_caller_who_gave_up(self):
        await self.answers_after_a_caller_who_gave_up(0)

    async def test_the_loop_with_tasks_goes_on_after_a_caller_who_gave_up(self):
        await self.answers_after_a_caller_who_gave_up(1)

    async def test_a_caller_who_gives_up_leaves_the_calls_in_progress(self):
        await self.follows_the_guide(1)
        self.shows("c7", "ringing")
        await self.until(lambda: self.talks, 5)
        await self.gives_up("c8")
        await asyncio.sleep(6)
        self.assertEqual([call.over for call in self.talks], [None])


del Scene, Service

if __name__ == "__main__":
    unittest.main()
