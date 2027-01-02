import asyncio
import contextlib
import random
import subprocess
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from fakeserver import FakeServer
from test_clients import client, token
from test_companion import SERIAL
from test_share import CONFIG
from test_take import WHO, WithCompanion

from puppetroid.adb import PhoneGone
from puppetroid.cut import ACTION, NotRun, until_cut
from puppetroid.model import Desired, Finding, Reason
from puppetroid.peer import label
from puppetroid.phone import Done, Outcome
from puppetroid.reconcile import Outcome as Ran
from puppetroid.turn import Hold
from puppetroid.uiautomator import Unanswered

SEED = 6020
ORDERS = 60
PLUGGED = {SERIAL: "device"}
PARTIES = {"agent": 1, "alice": 2, "carol": 3, "messenger": 4, "driver": 5}
TAKERS = ("alice", "carol")
UNPLUGGED = PhoneGone("phone", Finding("", Reason.DEVICE_GONE))


def swipe(name: str) -> dict[str, Any]:
    return {"from": {"x": PARTIES[name], "y": 1}, "to": {"x": 9, "y": 9}, "ms": 100}


class Writes:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running: dict[str, threading.Event] = {}
        self.plugged = True
        self.taker: str | None = None
        self.over = False
        self.wrong: list[str] = []
        self.ended: list[str] = []

    def begin(self, party: str) -> threading.Event:
        with self.lock:
            if not self.plugged:
                raise UNPLUGGED
            if self.running:
                self.wrong.append(f"{party} writes beside {list(self.running)}")
            if self.taker not in (None, party):
                self.wrong.append(f"{party} writes while {self.taker} has the phone")
            if self.over:
                self.wrong.append(f"{party} writes after the owner stopped")
            self.running[party] = threading.Event()
            return self.running[party]

    def end(self, party: str) -> None:
        with self.lock:
            self.running.pop(party, None)
            self.ended.append(party)

    def run(self, party: str) -> None:
        released, cut = self.begin(party), threading.Event()
        with until_cut(cut.set):
            while self.plugged and not cut.is_set():
                if released.wait(0.002):
                    return
        raise NotRun if cut.is_set() else UNPLUGGED

    def release(self) -> None:
        with self.lock:
            for released in self.running.values():
                released.set()


class Server(FakeServer):
    def __init__(self, writes: Writes, answers: dict[str, Any]):
        super().__init__("phone")
        self.writes = writes
        self.answers = answers

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        if method != "swipe":
            return super().call(method, params, timeout)
        [party] = [name for name, at in PARTIES.items() if at == params[0]]
        try:
            self.writes.run(party)
        except (NotRun, PhoneGone) as e:
            raise Unanswered(str(e)) from e
        self.writes.end(party)
        return True

    def stop(self) -> None:
        super().stop()
        for party in list(self.writes.running):
            self.writes.end(party)


class Order(WithCompanion):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.users.uids["driver"] = self.users.stranger + 1
        self.configured = True
        self.declared = {name: WHO[name] for name in ("agent", *TAKERS)}
        self.reload()
        await self.owner.settle()
        self.writes = Writes()
        answers = self.owner.servers["phone"]
        assert isinstance(answers, FakeServer)
        self.server = Server(self.writes, answers.answers)
        self.owner.servers["phone"] = self.server
        self.owner.shell = self.shell
        self.owner.stop_shells = self.stop_shells
        self.owner.home = lambda name: self.write("owner")
        self.owner.run = self.run_device_slowly
        self.connecting = asyncio.Lock()
        self.tasks: dict[asyncio.Task[Any], str] = {}
        self.connections: list[Adapter] = []
        self.sure = False
        self.left_unplugged = False
        self.began = self.took = 0
        self.looked: dict[str, int] = {}
        self.reads: set[int] = set()
        self.sharing = False
        self.slow = False
        self.unwritten: list[Future[str | None]] = []
        self.ran = {"old": 0, "late": 0}
        self.audited()

    def audited(self) -> None:
        audit = self.owner.audit
        record, settled = audit.record, audit.settled

        def recorded(entry: Any, *rest: Any) -> int:
            id = record(entry, *rest)
            read = getattr(entry, "ref", None)
            if read is not None:
                self.looked[read] = self.began
                self.reads.add(id)
            return id

        def held(id: int) -> Future[str | None]:
            if id not in self.reads or not self.slow:
                return settled(id)
            self.slow = False
            self.unwritten.append(Future())
            return self.unwritten[-1]

        self.enterContext(mock.patch.object(audit, "record", recorded))
        self.enterContext(mock.patch.object(audit, "settled", held))

    def written(self) -> None:
        self.slow = False
        while self.unwritten:
            waiting = self.unwritten.pop()
            if waiting.set_running_or_notify_cancel():
                waiting.set_result(None)
                self.ran["late"] += 1

    def reload(self) -> None:
        phone = CONFIG["devices"]["phone"] | {"holdIdle": 30, "idleScreen": "home"}
        driver = {"device": "phone", "user": "driver", "requires": {"screen": True}}
        adapters = CONFIG["adapters"] | {"driver": driver}
        people = {"gateway": "gateway"}
        gone = {"devices": {}, "adapters": {}, "clients": {}}
        here = {
            "devices": {"phone": phone},
            "adapters": adapters,
            "clients": self.declared,
        }
        self.configure(CONFIG | people | (here if self.configured else gone))

    def write(self, party: str) -> None:
        try:
            self.writes.run(party)
        finally:
            self.writes.end(party)

    def run_device_slowly(
        self, name: str, desired: Desired, hold: frozenset[str]
    ) -> Ran:
        self.write("owner")
        return Ran([])

    def shell(
        self, name: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        try:
            self.write(argv[0])
        except NotRun:
            action = ACTION.get()
            assert action is not None
            action.may_go_on = True
            raise
        return subprocess.CompletedProcess(argv, 0, "", "")

    def stop_shells(self, name: str) -> bool:
        if not self.writes.plugged:
            raise UNPLUGGED
        return True

    def open_share(
        self, name: str, id: str, package: str, shortcut: str, files: Sequence[Any]
    ) -> Outcome:
        released = self.writes.begin("messenger")
        self.sharing = True
        self.started.append((package, shortcut, files))

        async def answer() -> None:
            while not released.is_set():
                await asyncio.sleep(0.002)
            self.phone.send(type="shared", id=id, outcome="executed")

        asyncio.run_coroutine_threadsafe(answer(), self.loop)
        return Done()

    async def opened(self, name: str) -> Adapter:
        of_client = name not in ("driver", "messenger")
        async with self.connecting:
            self.users.connect_as("gateway" if of_client else name)
            connection = await Adapter.connect(
                self.gateway if of_client else self.socket
            )
            self.connections.append(connection)
            if of_client:
                await connection.request("hello", token=token(name), protocol=2)
            else:
                await connection.request("hello", adapter=name, protocol=2)
        return connection

    def begin(self, what: str, work: Callable[[], Any]) -> None:
        async def run() -> None:
            with contextlib.suppress(ConnectionError):
                await work()

        self.tasks[asyncio.create_task(run())] = what

    async def swipe(self, name: str) -> None:
        connection = await self.opened(name)
        ref = f"read-{len(self.connections)}"
        read = await connection.request("screen.read", ref=ref, all=True)
        if read["ok"]:
            screen, old = read["result"]["name"], self.took > self.looked[ref]
            answer = await connection.request(
                "input.swipe", screen=screen, **swipe(name)
            )
            if old:
                self.ran["old"] += 1
                told = answer.get("result", answer)
                self.assertNotIn(told.get("outcome"), ("done", "unknown"), told)
        await connection.request("screen.done")

    async def reads_late(self, name: str) -> None:
        self.slow = True
        late = len(self.unwritten)
        self.begin(f"late swipe of {name}", lambda: self.swipe(name))
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.05):
                while len(self.unwritten) == late:
                    await asyncio.sleep(0.002)

    async def shelled(self, name: str) -> None:
        await (await self.opened(name)).request("device.shell", argv=[name])

    async def leases(self, name: str, shares: bool = False) -> None:
        connection = await self.opened(name)
        if (await connection.request("lease.open"))["ok"]:
            if shares:
                file = f"{len(self.connections)}.png"
                data = {"data": "aGk=", "last": True}
                await connection.request("files.put", file=file, **data)
                await self.share(connection, file)
                self.share_ends()
            else:
                await connection.request("input.swipe", **swipe(name))
            await connection.request("lease.close")

    def share_ends(self) -> None:
        if self.sharing:
            self.sharing = False
            self.writes.end("messenger")

    async def once(self, name: str, op: str) -> dict[str, Any]:
        connection = await self.opened(name)
        async with asyncio.timeout(5):
            return await connection.request(op)

    async def takes(self, name: str) -> None:
        had, self.writes.taker = self.writes.taker, None
        self.began += had != name
        takes = asyncio.create_task(self.once(name, "device.take"))
        while not takes.done():
            if name in self.writes.running:
                self.writes.release()
            await asyncio.sleep(0.002)
        answer = await takes
        allowed = self.configured and self.declared.get(name, {}).get("take", False)
        self.assertEqual(answer["ok"], allowed, answer)
        if not allowed:
            self.writes.taker = had
            return
        self.writes.taker, self.took = name, self.began
        result = answer["result"]
        if had != name:
            self.sure = self.writes.plugged and result["cut"] != "device.shell"
        self.assertEqual(result["stopped"], self.sure, answer)
        if self.sure and had != name:
            others = self.writes.running.keys() - {name}
            self.assertEqual(others, set(), "a write goes on after the answer")
            offered = {file.stream for *_, files in self.started for file in files}
            self.assertEqual(offered & self.stored.keys(), set(), "an app has a file")

    async def gives_back(self, name: str) -> None:
        if self.writes.taker == name:
            self.writes.taker = None
        await self.once(name, "device.give_back")

    def hold(self) -> Hold | None:
        return self.owner.turns["phone"].hold

    def taken_by(self) -> str | None:
        hold = self.hold()
        if hold is None or not hold.taken:
            return None
        return label(hold.holder).removeprefix("client:")

    def leaves_idle(self) -> bool:
        hold = self.hold()
        if hold is None or not hold.taken or hold.timer is None:
            return False
        self.writes.taker = None
        self.owner._end_hold("phone", "idle")
        return True

    def drop(self, name: str) -> None:
        if name not in self.declared:
            self.declared[name] = WHO[name]
        elif self.declared[name].get("take") and self.random.random() < 0.5:
            self.declared[name] = client(name, apps="all")
        else:
            del self.declared[name]
        if self.writes.taker == name:
            self.writes.taker = None
        self.reload()
        self.owner.request_all("reload")

    def unplug(self) -> None:
        self.server.plugged = self.writes.plugged = False
        self.left_unplugged = True
        self.owner.on_devices({})
        self.phone.close()
        self.serving.cancel()

    async def plug(self) -> None:
        self.server.plugged = self.writes.plugged = True
        self.owner.on_devices(PLUGGED)
        await self.links()

    async def links(self) -> None:
        if self.writes.plugged and self.configured:
            self.phone = await self.up(f"s{len(self.connections)}")
            self.serving = asyncio.create_task(self.serve(self.phone))

    async def leaves_or_comes_back(self) -> None:
        self.configured = not self.configured
        if not self.configured:
            self.writes.taker = None
            self.share_ends()
        self.reload()
        self.owner.request_all("reload")
        await self.links()

    async def step(self) -> str:
        r = self.random
        name = r.choice(("agent", *TAKERS))
        taker = r.choice(TAKERS)
        steps = ["swipe", "swipe", "shell", "lease", "share", "run", "release"]
        steps += ["take", "take", "take", "give back", "idle", "client", "plug"]
        steps += ["config", "slow", "slow", "written"]
        match r.choice(steps):
            case "swipe":
                self.begin(f"swipe of {name}", lambda: self.swipe(name))
                return f"swipe of {name}"
            case "shell":
                self.begin("shell", lambda: self.shelled("agent"))
                return "shell"
            case "lease":
                holder = r.choice(("messenger", "driver"))
                self.begin(f"lease of {holder}", lambda: self.leases(holder))
                return f"lease of {holder}"
            case "share":
                self.begin("share", lambda: self.leases("messenger", True))
                return "share"
            case "run":
                self.owner.request("phone", "interval")
                return "run"
            case "release":
                self.writes.release()
                return "release"
            case "take":
                await self.takes(taker)
                return f"{taker} takes"
            case "give back":
                await self.gives_back(taker)
                return f"{taker} gives back"
            case "idle":
                return "idle" if self.leaves_idle() else "busy"
            case "client":
                self.drop(name)
                return f"reload of {name}"
            case "config":
                await self.leaves_or_comes_back()
                return "comes back" if self.configured else "leaves the config"
            case "slow":
                await self.reads_late(name)
                return f"late read of {name}"
            case "written":
                self.written()
                return "written"
        if self.writes.plugged:
            self.unplug()
            return "unplug"
        await self.plug()
        return "plug"

    async def ends(self) -> None:
        async with asyncio.timeout(10):
            while not all(task.done() for task in self.tasks) or self.owner.tasks:
                self.writes.release()
                self.written()
                if self.random.random() < 0.5:
                    self.leaves_idle()
                elif self.writes.taker is not None:
                    await self.gives_back(self.writes.taker)
                await asyncio.sleep(0.005)

    async def stops(self) -> None:
        ours = self.configured or not self.left_unplugged
        plugged = self.writes.plugged and ours
        await asyncio.wait_for(self.owner.stop(), 5)
        self.writes.over = True
        await asyncio.sleep(0.05)
        if plugged:
            self.assertEqual(self.writes.running, {}, "a write outlives the owner")

    async def everyone_gets_the_phone(self) -> None:
        self.declared = {name: WHO[name] for name in ("agent", *TAKERS)}
        if self.configured:
            self.reload()
        else:
            await self.leaves_or_comes_back()
        if not self.writes.plugged:
            await self.plug()
        await self.ends()
        self.writes.ended.clear()
        for name in self.declared:
            self.begin(f"last swipe of {name}", lambda name=name: self.swipe(name))
            await self.ends()
        for name in ("messenger", "driver"):
            self.begin(f"last lease of {name}", lambda name=name: self.leases(name))
        self.owner.request("phone", "interval")
        await self.ends()
        missing = {*PARTIES, "owner"} - set(self.writes.ended)
        self.assertEqual(missing, set(), "who did not get the phone")

    async def order(self, seed: int) -> None:
        self.random = random.Random(seed)
        trail: list[str] = []
        try:
            for _ in range(self.random.randint(3, 14)):
                trail.append(await self.step())
                await asyncio.sleep(self.random.choice((0, 0.003, 0.02)))
                self.assertEqual(self.writes.wrong, [])
                self.assertEqual(self.taken_by(), self.writes.taker)
            if seed % 3:
                trail.append("everyone")
                await self.everyone_gets_the_phone()
            else:
                trail.append("stop")
                await self.stops()
            for task in self.tasks:
                if task.done():
                    task.result()
            self.assertEqual(self.writes.wrong, [])
        except (AssertionError, TimeoutError) as e:
            waiting = [what for task, what in self.tasks.items() if not task.done()]
            raise AssertionError(f"{seed}: {trail}, {waiting} wait") from e
        finally:
            self.writes.plugged = False
            self.written()
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            for connection in self.connections:
                await connection.close()


class Orders(Order):
    async def test_in_every_order_one_party_writes_and_everyone_gets_the_phone(self):
        ran: Counter[str] = Counter()
        for seed in range(SEED, SEED + ORDERS):
            with self.subTest(seed=seed):
                await self.asyncSetUp()
                await self.order(seed)
                ran.update(self.ran)
        self.assertTrue(ran["old"] and ran["late"], ran)


del Order, WithCompanion
