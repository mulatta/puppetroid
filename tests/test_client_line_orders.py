import asyncio
import os
import random
import unittest
from typing import Any
from unittest import mock

from clientline import Line
from fakescreen import DUMP
from test_client_screens import page
from test_clients import BACK, CLIENTS, client

from puppetroid import screens
from puppetroid_client import last
from puppetroid_client.failure import Failure
from puppetroid_client.script import Chain

SEEDS = range(int(os.environ.get("ORDERS", "8")))
STEPS = 40
WRITES = ("click", "pressKeyCode")


class World:
    def __init__(self, case: "Orders", seed: int) -> None:
        self.case = case
        self.random = random.Random(seed)
        self.done: list[str] = []
        self.saw: dict[tuple[str, int], int | None] = {}
        self.fresh: dict[tuple[str, int], bool] = {}
        self.began = {1: 0, 2: 0}
        self.scripts = [Chain(case.phone_of("alice")) for _ in range(2)]
        self.changes = 0

    def writes(self) -> int:
        return sum(self.case.phone.log.count(method) for method in WRITES)

    def shown(self, slot: str, at: int) -> None:
        self.saw[slot, at] = self.writes()
        self.fresh[slot, at] = True

    def older(self) -> None:
        self.fresh = dict.fromkeys(self.fresh, False)

    async def step(self) -> None:
        actions: list[Any] = [
            (self.read, 3),
            (self.tap, 6),
            (self.capture, 1),
            (self.tap_picture, 2),
            (self.other, 2),
            (self.new_terminal, 1),
            (self.rights, 1),
            (self.restart, 1),
            (self.script_reads, 2),
            (self.script_taps, 4),
        ]
        names, weights = zip(*actions, strict=True)
        [action] = self.random.choices(names, weights)
        at, piped = self.random.choice((1, 2)), self.random.random() < 0.3
        self.done.append(f"{action.__name__} at {at}{' piped' if piped else ''}")
        await action(at, piped)

    async def line(self, at: int, piped: bool, *argv: str) -> int:
        code, _, err = await self.case.line(*argv, at=at, piped=piped)
        self.done[-1] += f" -> {int(code)} {err.strip()}"
        return code

    async def read(self, at: int, piped: bool) -> None:
        self.case.assertEqual(await self.line(at, piped, "read"), 0)
        self.older()
        if not piped:
            self.shown("screen", at)

    async def capture(self, at: int, piped: bool) -> None:
        path = str(self.case.home / "picture.jpg")
        code = await self.line(at, piped, "capture", path, "--force")
        self.case.assertEqual(code, 0)
        self.older()
        if not piped:
            self.shown("picture", at)

    async def tap(self, at: int, piped: bool) -> None:
        await self.acts("screen", at, piped, "tap", "--text", "Milk")

    async def tap_picture(self, at: int, piped: bool) -> None:
        await self.acts("picture", at, piped, "tap", "--at", "51,102")

    async def acts(self, slot: str, at: int, piped: bool, *argv: str) -> None:
        before, saw = self.writes(), self.saw.get((slot, at))
        fresh = self.fresh.get((slot, at), False)
        code = await self.line(at, piped, *argv)
        ran = self.writes() > before
        self.case.assertEqual(ran, code == 0)
        if ran:
            self.case.assertEqual(saw, before, "it acted on a screen not seen here")
            self.older()
            if not piped:
                self.shown("screen", at)
        elif fresh:
            self.case.assertNotEqual(saw, before, "it refused the screen seen here")
        if saw is None:
            self.case.assertEqual(code, 2)

    async def other(self, at: int, piped: bool) -> None:
        await self.case.get("alice", "screen.done")
        name = (await self.case.get("bystander", "screen.read"))["name"]
        await self.case.get("bystander", "input.key", **BACK, screen=name)
        await self.case.get("bystander", "screen.done")

    async def new_terminal(self, at: int, piped: bool) -> None:
        self.began[at] += 1
        for slot in ("screen", "picture"):
            self.saw.pop((slot, at), None)
            self.fresh.pop((slot, at), None)

    async def rights(self, at: int, piped: bool) -> None:
        self.changes += 1
        self.case.rights(self.changes)
        self.older()

    async def restart(self, at: int, piped: bool) -> None:
        self.case.owner.screens = {
            name: screens.Screens() for name in self.case.owner.screens
        }
        self.older()

    async def script_reads(self, at: int, piped: bool) -> None:
        await self.script(at, "screen.read")
        self.older()
        self.saw["script", at] = self.writes()

    async def script_taps(self, at: int, piped: bool) -> None:
        before, saw = self.writes(), self.saw.get(("script", at))
        outcome = await self.script(at, "input.tap", selector={"text": "Milk"})
        ran = self.writes() > before
        self.case.assertEqual(ran, outcome == "done", outcome)
        if ran:
            self.case.assertIn(saw, (None, before), "somebody wrote in between")
            self.saw["script", at] = self.writes()
        self.older()

    async def script(self, at: int, op: str, **args: Any) -> str:
        try:
            result = await asyncio.to_thread(self.scripts[at - 1], op, **args)
        except Failure as e:
            result = {"outcome": str(e)}
        said = result.get("reason") or result.get("outcome", "done")
        self.done[-1] += f" -> {said}"
        return said


class Orders(Line):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(screens, "SCREENS", 6))
        self.rights(0)
        call = self.phone.call

        def writing(method: str, params: list[Any], timeout: float) -> Any:
            result = call(method, params, timeout)
            if method in WRITES:
                self.phone.answers[DUMP] = page("Milk", f"{len(self.phone.log)}")
            return result

        self.phone.call = writing

    def rights(self, change: int) -> None:
        powers = CLIENTS["alice"] | {"take": bool(change % 2)}
        bystander = client("bystander", apps="all")
        self.declare(**CLIENTS | {"alice": powers, "bystander": bystander})

    async def test_no_order_acts_on_a_screen_that_was_not_seen_there(self):
        for seed in SEEDS:
            world = World(self, seed)
            with (
                self.subTest(seed=seed),
                mock.patch.object(
                    last,
                    "_began",
                    lambda leader, world=world: f"{world.began[leader]}",
                ),
            ):
                for at in world.began:
                    await world.new_terminal(at, False)
                    world.began[at] += 1000 * (seed + 1)
                try:
                    for _ in range(STEPS):
                        await world.step()
                except AssertionError as e:
                    raise AssertionError("\n".join([str(e), *world.done])) from e


if __name__ == "__main__":
    unittest.main()
