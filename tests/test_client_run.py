import asyncio
import contextlib
import json
import unittest
from typing import Any

from clientline import Line
from fakescreen import DUMP, PACKAGE
from test_client_screens import page
from test_clients import BACK, CONFIG
from test_popups import NOTICE, RULE

from puppetroid.audit import Held
from puppetroid_client.device import Device, Failed
from puppetroid_client.phone import Phone
from puppetroid_client.script import Chain

TAP = 'd(text="Milk").click()'


class Running(Line):
    def refs(self) -> list[tuple[str, str | None]]:
        records = self.recorded.records("op")
        return [(r["op"], r["ref"]) for r in records if r["op"] != "hello"]

    async def other_writes(self) -> None:
        seen = await self.get("alice", "screen.read")
        await self.get("alice", "input.key", **BACK, screen=seen["name"])


class Script(Running):
    async def test_the_owner_has_the_text_before_the_first_op_and_each_op_names_it(
        self,
    ):
        script = f'{TAP}\nprint(d(text="Milk").get_text())\n'
        self.assertEqual(await self.line("run", "-c", script), (0, "Milk\n", ""))
        [opened] = self.ops("script.open")
        held = self.recorded.audit.content(opened["id"])
        assert isinstance(held, Held)
        self.assertEqual(held.content["args"]["script"], script)
        ref = f"run:{opened['id']}"
        self.assertEqual(
            self.refs(),
            [
                ("screen.read", ref),
                ("input.tap", ref),
                ("screen.wait", ref),
                ("screen.done", ref),
            ],
        )
        self.assertIsNone(self.owner.turns["phone"].hold)

    async def test_when_the_owner_cannot_keep_the_text_nothing_runs(self):
        await self.line("run", "-c", "pass")
        self.phone.log.clear()
        ledger = self.recorded.audit.ledger
        assert ledger is not None
        [path] = ledger.directory.glob("content-*")
        ledger.contents.close()
        path.unlink()
        path.mkdir()
        code, out, err = await self.line("run", "-c", f"print('ran'); {TAP}")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("audit unavailable", err)
        self.assertEqual(self.touched(), [])

    async def test_a_script_comes_from_a_file_or_from_standard_input(self):
        path = self.home / "tap.py"
        path.write_text("print(__name__)\nmissing()\n")
        code, out, err = await self.line("run", "-f", str(path))
        self.assertEqual((code, out), (1, "__main__\n"))
        self.assertIn(f'File "{path}", line 2', err)
        self.assertIn("missing()", err)
        self.assertEqual(await self.line("run", typed="print(1)"), (0, "1\n", ""))
        self.assertEqual((await self.line("run"))[0], 2)
        self.assertEqual((await self.line("run", "-c", "raise SystemExit(7)"))[0], 7)

    async def test_a_script_that_does_not_parse_or_is_too_long_reaches_no_owner(self):
        for script in ("d(", "#" * 16385):
            with self.subTest(script=script[:5]):
                self.assertEqual((await self.line("run", "-c", script))[0], 1)
        self.assertEqual(self.ops("script.open"), [])

    async def test_the_writes_of_a_script_read_the_phone_once(self):
        script = "\n".join([TAP] * 5)
        self.assertEqual((await self.line("run", "-c", script))[0], 0)
        ops = [op for op, _ in self.refs()]
        self.assertEqual(ops, ["screen.read", *["input.tap"] * 5, "screen.done"])

    async def test_a_script_goes_on_after_a_write_that_it_caught(self):
        script = (
            "from puppetroid_client.device import Failed\n"
            "try:\n    d(text='nowhere').click()\n"
            "except Failed as e:\n    print(e.reason)\n"
            f"{TAP}"
        )
        self.assertEqual(await self.line("run", "-c", script), (0, "no_match\n", ""))

    async def test_a_known_popup_is_closed_and_the_write_runs(self):
        devices = {
            "phone": {"popups": {PACKAGE: {"notice": RULE}}, "holdIdle": 30},
            "tablet": {},
        }
        self.config.write_text(json.dumps(CONFIG | {"devices": devices}))
        self.assertTrue(self.owner.load(), self.owner.config_error)
        self.phone.answers[DUMP] = NOTICE
        call = self.phone.call

        def closing(method: str, params: list[Any], timeout: float) -> Any:
            if method == "click":
                self.phone.answers[DUMP] = page("Milk")
            return call(method, params, timeout)

        self.phone.call = closing
        self.assertEqual(await self.line("run", "-c", TAP), (0, "", ""))
        results = [r["result"] for r in self.ops("input.tap")]
        self.assertEqual(results, ["failed: stale", "done"])


class Between(Running):
    @contextlib.asynccontextmanager
    async def paused(self, *script: str) -> Any:
        gate = self.home / "go"
        reached = self.home / "reached"
        pause = (
            "import pathlib, time\n"
            f"pathlib.Path({str(reached)!r}).touch()\n"
            f"while not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.01)\n"
        )
        text = pause.join(f"{part}\n" for part in script)
        running = asyncio.create_task(self.line("run", "-c", text))
        await self.until(reached.exists)
        yield running
        gate.touch()
        await running

    async def test_a_write_of_anybody_else_stops_the_next_write(self):
        async with self.paused(TAP, f"{TAP}\nprint('never')") as running:
            await self.other_writes()
        code, out, err = running.result()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("input.tap failed: stale", err)
        self.assertEqual(self.touched().count("click"), 1)

    async def test_an_op_that_names_no_screen_keeps_the_chain(self):
        async with self.paused(f"{TAP}\nd(text='Milk').wait()", TAP) as running:
            await self.other_writes()
        code, _, err = running.result()
        self.assertEqual(code, 1)
        self.assertIn("input.tap failed: stale", err)
        self.assertEqual(self.touched().count("click"), 1)

    async def test_after_it_looked_again_the_script_goes_on(self):
        async with self.paused(TAP, f"d.nodes()\n{TAP}") as running:
            await self.other_writes()
        self.assertEqual(running.result()[0], 0)

    async def test_another_party_waits_while_the_script_holds_the_phone(self):
        async with self.paused(TAP, TAP):
            other = asyncio.create_task(self.get("agent", "screen.read"))
            await asyncio.sleep(0.1)
            self.assertFalse(other.done())
        await other
        names = [
            (r["peer"], r["op"])
            for r in self.recorded.records("op")
            if r["op"] in ("input.tap", "screen.read")
        ]
        self.assertEqual(names[-1], ("client:agent", "screen.read"))

    async def test_a_write_after_a_look_notices_what_another_wrote_in_between(self):
        def look() -> Device:
            d = Device(Chain(self.phone_of("alice")))
            d(text="Milk").get_text()
            return d

        d = await asyncio.to_thread(look)
        await self.other_writes()
        with self.assertRaises(Failed) as failed:
            await asyncio.to_thread(d(text="Milk").click)
        self.assertEqual(failed.exception.reason, "stale")

    async def test_two_scripts_at_once_stay_apart_in_the_audit(self):
        await asyncio.gather(*(self.reads(f"# {n}") for n in range(2)))
        first, second = (f"run:{r['id']}" for r in self.ops("script.open"))
        refs = [ref for op, ref in self.refs() if op == "screen.read"]
        self.assertEqual(sorted(refs), sorted([first] * 5 + [second] * 5))

    async def reads(self, text: str) -> None:
        def run() -> None:
            phone = self.phone_of("alice")
            opened = phone.ask("script.open", script=text)
            ref = f"run:{opened['record']}"
            d = Device(Chain(Phone(phone.api, ref)))
            for _ in range(5):
                d.nodes()

        await asyncio.to_thread(run)


if __name__ == "__main__":
    unittest.main()
