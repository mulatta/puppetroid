import asyncio
import random
import unittest
from collections import Counter
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakescreen import DUMP, PACKAGE, element, hierarchy
from test_client_screens import ON_PIN, Named
from test_clients import BACK, CLIENTS, CONFIG, SERIALS
from test_screen_apps_owner import OTHER

from puppetroid import screens as screens_module
from puppetroid import socket as socket_module

SEED = 40193
ORDERS = 40
STEPS = 40
LIMIT = 3
TEXTS = ("a", "b", "c", "d", "e")
UNPLUGGED = {SERIALS["tablet"]: "device"}
PLUGGED = dict.fromkeys(SERIALS.values(), "device")
READS = ("screen.read", "screen.capture")
ACTIONS = [*["begin"] * 6, *["finish"] * 6, *["write"] * 5, *["page"] * 2]
ACTIONS += ["front", "reload", "plug"]


def page(texts: list[str], package: str) -> str:
    return hierarchy(
        *(
            element(
                "Button",
                text=text,
                package=package,
                clickable="true",
                bounds="[{},0][{},20]".format(
                    *(20 * (TEXTS.index(text) + n) for n in (0, 1))
                ),
            )
            for text in texts
        )
    )


class Held(Named):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(screens_module, "SCREENS", LIMIT))
        self.enterContext(
            mock.patch.dict(CONFIG, devices={name: {"holdIdle": 0} for name in SERIALS})
        )
        self.declare(**CLIENTS)
        self.holding = False
        self.waiting: asyncio.Queue[Future[str | None]] = asyncio.Queue()
        settled = self.owner.audit.settled

        def held(record: int) -> Future[str | None]:
            if not self.holding:
                return settled(record)
            waiting: Future[str | None] = Future()
            self.waiting.put_nowait(waiting)
            return waiting

        self.enterContext(mock.patch.object(self.owner.audit, "settled", held))

    async def begin(
        self, connection: Adapter, op: str, large: bool = False
    ) -> tuple[asyncio.Task[dict[str, Any]], Future[str | None]]:
        self.holding = True
        args = {"all": True} if op == "screen.read" else {}
        most = 100 if large else socket_module.MAX_RESPONSE
        with mock.patch.object(socket_module, "MAX_RESPONSE", most):
            task = self.start(connection, op, **args)
            settles = await asyncio.wait_for(self.waiting.get(), 2)
        self.holding = False
        return task, settles

    async def press(self, name: str, screen: str) -> str:
        response = await self.ask(name, "input.key", **BACK, screen=screen)
        result = response.get("result", response)
        return result.get("reason") or result["outcome"]


class Overlap(Held):
    async def test_a_read_that_waits_beside_a_refused_one_pushes_no_screen_out(self):
        for op in READS:
            for large, lost in ((True, None), (False, "full")):
                with self.subTest(op=op, large=large):
                    first = (await self.read())["name"]
                    for _ in range(LIMIT - 2):
                        await self.read()
                    one, two = await self.come("alice"), await self.come("alice")
                    waits, settles = await self.begin(one, op)
                    refused, ends = await self.begin(two, op, large)
                    settles.set_result(None)
                    self.assertTrue((await waits)["ok"])
                    ends.set_result(lost)
                    self.assertFalse((await refused)["ok"])
                    self.assertEqual(await self.press("alice", first), "done")

    async def test_a_screen_of_an_app_out_of_reach_waits_in_the_same_way(self):
        first = (await self.read("agent"))["name"]
        for _ in range(LIMIT - 2):
            await self.read("agent")
        one, two = await self.come("agent"), await self.come("agent")
        refused, ends = await self.begin(one, "screen.read", True)
        self.phone.answers["deviceInfo"] = {"currentPackageName": OTHER}
        self.phone.answers[DUMP] = page(["a"], OTHER)
        waits, settles = await self.begin(two, "screen.read")
        settles.set_result(None)
        self.assertIn("name", (await waits)["result"])
        ends.set_result(None)
        self.assertFalse((await refused)["ok"])
        home = {"key": "home", "screen": first}
        self.assertEqual(
            (await self.get("agent", "input.key", **home))["outcome"], "done"
        )

    async def test_both_numbers_of_a_node_that_two_reads_numbered_work(self):
        self.enterContext(mock.patch.object(screens_module, "SCREENS", 64))
        self.phone.answers[DUMP] = page(["a", "b"], PACKAGE)
        one, two = await self.come("alice"), await self.come("alice")
        begun = [await self.begin(c, "screen.read") for c in (one, two)]
        nodes: dict[int, str] = {}
        for task, settles in begun:
            settles.set_result(None)
            read = (await task)["result"]
            for node in read["nodes"]:
                self.assertEqual(
                    nodes.setdefault(node["element"], node["text"]), node["text"]
                )
        self.assertEqual(len(nodes), 4)
        for number, text in nodes.items():
            self.phone.calls.clear()
            last = (await self.read())["name"]
            await self.get("alice", "input.tap", screen=last, element=number)
            self.assertEqual(self.taps(), [[20 * TEXTS.index(text) + 10, 10, 100]])


@dataclass
class Screen:
    name: str
    revision: int
    elements: dict[int, tuple[str, str]]
    picture: bool = False


@dataclass
class Begun:
    client: str
    generation: int
    revision: int
    large: bool
    op: str
    task: asyncio.Task[dict[str, Any]]
    settles: Future[str | None]


class Orders(Held):
    async def test_any_order_of_two_clients_keeps_what_each_was_told(self):
        rng = random.Random(SEED)
        ran: Counter[str] = Counter()
        for order in range(ORDERS):
            steps: list[str] = []
            with self.subTest(order=order, steps=steps):
                await self.run_order(rng, steps, ran)
        for action in ("done", "stale", "no_match", "unknown_screen", "refused"):
            self.assertTrue(ran[action], ran)
        self.assertGreater(ran["overlap"], 50, ran)

    async def run_order(
        self, rng: random.Random, steps: list[str], ran: Counter[str]
    ) -> None:
        names = ("alice", "agent")
        rights: dict[str, dict[str, Any]] = {name: CLIENTS[name] for name in names}
        self.declare()
        self.declare(**rights)
        links = {name: [await self.come(name) for _ in range(2)] for name in names}
        tables: dict[str, list[Screen]] = {name: [] for name in names}
        ever: dict[str, list[Screen]] = {name: [] for name in names}
        numbers: dict[str, dict[int, tuple[str, str]]] = {name: {} for name in names}
        generation = dict.fromkeys(names, 0)
        begun: list[Begun] = []
        shown = ["a", "b"]
        revision, online, reached = 0, True, True

        def draw(package: str) -> None:
            self.phone.answers[DUMP] = page(shown, package)
            self.phone.answers["deviceInfo"] = {"currentPackageName": package}

        def told(name: str, screen: Screen, known: bool) -> None:
            ever[name].append(screen)
            if known:
                tables[name].append(screen)
                del tables[name][:-LIMIT]
                for number, node in screen.elements.items():
                    self.assertEqual(numbers[name].setdefault(number, node), node)

        async def finish(read: Begun, lost: str | None) -> None:
            begun.remove(read)
            read.settles.set_result(lost)
            response = await asyncio.wait_for(read.task, 2)
            hidden = read.client == "agent" and not reached
            kept = not read.large and (lost is None or hidden)
            self.assertEqual(response["ok"], kept, (steps, response))
            if not response["ok"]:
                ran["refused"] += 1
                return
            result = response["result"]
            elements = {
                node["element"]: (result["package"], node["text"])
                for node in result.get("nodes", ())
            }
            screen = Screen(
                result["name"], read.revision, elements, read.op == "screen.capture"
            )
            told(read.client, screen, read.generation == generation[read.client])

        draw(PACKAGE)
        for _ in range(STEPS):
            name = rng.choice(names)
            link = rng.choice(links[name])
            action = rng.choice(ACTIONS if online else [*ACTIONS, *["plug"] * 15])
            steps.append(action)
            if action == "begin" and online:
                op = rng.choice(READS) if name == "alice" and reached else READS[0]
                large = rng.random() < 0.25 and (reached or name == "alice")
                task, settles = await self.begin(link, op, large)
                begun.append(
                    Begun(name, generation[name], revision, large, op, task, settles)
                )
                ran["overlap"] += len(begun) > 1
            elif action == "finish" and begun:
                read = rng.choice(begun)
                await finish(read, "full" if rng.random() < 0.25 else None)
            elif action == "page":
                shown = rng.sample(TEXTS, 2)
                draw(PACKAGE if reached else OTHER)
            elif action == "front" and not begun:
                reached = not reached
                draw(PACKAGE if reached else OTHER)
            elif action == "reload":
                right = {"shell": not rights[name].get("shell", False)}
                rights[name] = rights[name] | right
                self.declare(**rights)
                generation[name] += 1
                tables[name].clear()
                numbers[name].clear()
            elif action == "plug":
                online = not online
                self.owner.on_devices(PLUGGED if online else UNPLUGGED)
                await self.owner.settle()
                revision += 1
            elif action == "write" and online and any(ever.values()):
                every = [*ever["alice"], *ever["agent"]]
                oldest = tables[name][:1] or every
                named = rng.choice(
                    rng.choice([oldest, oldest, tables[name] or every, every])
                )
                known = named in tables[name]
                current = named.revision == revision
                args: dict[str, Any] = {"key": "home"}
                op, want = "input.key", "done"
                live = {n: e for s in tables[name] for n, e in s.elements.items()}
                number = rng.choice(list(live)) if live else None
                if named.picture and known and reached:
                    op, args, number = "input.tap", {"at": ON_PIN}, None
                elif number is not None and known and rng.random() < 0.8:
                    op, args = "input.tap", {"element": number}
                    package, text = live[number]
                    if name == "agent" and not reached:
                        want = "outside_grant"
                    elif (
                        package != (PACKAGE if reached else OTHER) or text not in shown
                    ):
                        want = "no_match"
                else:
                    number = None
                if not known:
                    want = "unknown_screen"
                elif not current:
                    want = "stale"
                self.phone.calls.clear()
                response = await link.request(op, screen=named.name, **args)
                result = response.get("result", response)
                got = result.get("reason") or result["outcome"]
                self.assertEqual(got, want, (steps, response))
                ran[got] += 1
                if want == "done" and number is not None:
                    place = 20 * TEXTS.index(live[number][1]) + 10
                    self.assertEqual(self.taps(), [[place, 10, 100]], steps)
                touched = {method for method, _ in self.phone.calls}
                self.assertEqual(
                    bool(touched & {"click", "pressKeyCode"}), want == "done", steps
                )
                revision += known and current
                if "name" in result:
                    told(name, Screen(result["name"], revision, {}), True)
        for read in begun:
            await finish(read, None)
        if not online:
            self.owner.on_devices(PLUGGED)
            await self.owner.settle()
        for pair in links.values():
            for link in pair:
                await link.close()


if __name__ == "__main__":
    unittest.main()
