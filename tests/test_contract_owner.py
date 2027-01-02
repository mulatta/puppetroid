import asyncio
import base64
import contextlib
import hashlib
import io
import json
import re
import shlex
import subprocess
import tempfile
import threading
import unittest
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import Any
from unittest import mock

import fakepicture
from credentials import credentials
from fakeadb import FakeAdb
from fakecompanion import Adapter, FakeCompanion, Phone, Users, key
from fakephone import FakeApp, FakePhone
from fakescreen import DUMP, INFO, NOTES, PACKAGE, TOAST
from fakeserver import FakeServer
from isolation import isolate_user_config
from recorded import Recorded

from puppetroid import adapter, adb, cli, companion
from puppetroid import socket as socket_module
from puppetroid.adapter import frames
from puppetroid.companion import Up
from puppetroid.model import Desired
from puppetroid.owner import Owner
from puppetroid.phone import Done, Offered
from puppetroid.reconcile import Outcome
from puppetroid.socket import ClientConnection, Connection, Op, listen

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "contract/public/owner.json").read_text())
OPS: dict[str, dict[str, Any]] = CONTRACT["ops"]
VERSION: int = CONTRACT["version"]
SERIAL = "TESTSERIAL01"
MSG = "com.example.messenger"
CLUB = "com.example.club"
PICTURE = b"\xff\xd8\xff\xe0" + bytes(64)
NUMBER = "+15550100123"
NAMESPACES: dict[str, dict[str, str]] = {"global": {}, "secure": {}, "system": {}}
READS = {"notifications": [MSG], "sms": True, "calls": True}
CHANNELS = READS | {"notifications": [MSG, CLUB]}
KINDS_OF_CLAIM = {"notifications", "sms", "calls"}
SCREEN = (
    "lease.open",
    "lease.close",
    "app.start",
    "screen.read",
    "screen.wait",
    "screen.info",
    "screen.capture",
    "screen.toast",
    "screen.done",
    "screen.scroll",
    "input.tap",
    "input.text",
    "input.key",
    "input.swipe",
)


def token(client: str) -> str:
    return f"token of {client}"


CONFIG = {
    "version": 1,
    "devices": {"phone": CHANNELS | {"screen": True}},
    "adapters": {
        "plain": {"device": "phone", "user": "plain"},
        "messenger": {
            "device": "phone",
            "user": "messenger",
            "requires": {"notifications": [MSG]},
            "claims": [f"notifications/{MSG}"],
        },
        "texts": {
            "device": "phone",
            "user": "texts",
            "requires": {"sms": True},
            "claims": ["sms"],
        },
        "agent": {
            "device": "phone",
            "user": "agent",
            "requires": {"calls": True},
            "claims": ["calls"],
        },
        "reader": {"device": "phone", "user": "reader", "requires": READS},
        "driver": {
            "device": "phone",
            "user": "driver",
            "requires": {"screen": True},
            "capture": [PACKAGE],
        },
        "sharer": {
            "device": "phone",
            "user": "sharer",
            "requires": {"notifications": [MSG, CLUB], "screen": True},
            "capture": [PACKAGE],
            "claims": [f"notifications/{CLUB}"],
        },
        "macros": {
            "device": "phone",
            "user": "macros",
            "grants": {"watch": {"app": PACKAGE}},
        },
    },
    "operators": ["alice"],
    "gateway": "gateway",
    "clients": {
        name: {
            "tokenHash": f"sha256:{hashlib.sha256(token(name).encode()).hexdigest()}",
            "device": "phone",
            "apps": "all",
        }
        | rights
        for name, rights in {
            "toucher": {},
            "looker": {"readOnly": True},
            "painter": {"capture": [PACKAGE], "readOnly": True},
            "sheller": {"apps": [], "shell": True},
            "admin": {"apps": [], "configure": True},
            "auditor": {"apps": [], "audit": True},
            "helper": {"apps": [], "services": True},
            "taker": {"apps": [], "take": True},
        }.items()
    },
}
PEERS: dict[str, tuple[str, str | None, frozenset[str]]] = {
    "cli": ("alice", None, frozenset({"cli"})),
    "before hello": ("plain", None, frozenset({"hello"})),
    "adapter": ("plain", "plain", frozenset({"adapter"})),
    "notifications": (
        "messenger",
        "messenger",
        frozenset({"adapter", "notifications"}),
    ),
    "sms": ("texts", "texts", frozenset({"adapter", "sms"})),
    "calls": ("agent", "agent", frozenset({"adapter", "calls"})),
    "reader": (
        "reader",
        "reader",
        frozenset({"adapter", "notifications", "sms", "calls"}),
    ),
    "screen": ("driver", "driver", frozenset({"adapter", "screen"})),
    "sharer": (
        "sharer",
        "sharer",
        frozenset({"adapter", "notifications", "screen"}),
    ),
}
CLIENTS: dict[str, frozenset[str]] = {
    "before hello": frozenset({"hello"}),
    "toucher": frozenset({"client.apps", "client.touch"}),
    "looker": frozenset({"client.apps"}),
    "painter": frozenset({"client.apps", "client.capture"}),
    "sheller": frozenset({"client.shell"}),
    "admin": frozenset({"client.configure"}),
    "auditor": frozenset({"client.audit"}),
    "helper": frozenset({"client.services"}),
    "taker": frozenset({"client.take"}),
}
GRANTED = {"grants": ("macros", "macros", frozenset({"adapter", "screen"}))}
CLAIMED: dict[str, str] = {
    "notifications": f"notifications/{MSG}",
    "sms": "sms",
    "calls": "calls",
    "sharer": f"notifications/{CLUB}",
}
WHOLE_SCREEN = {"screen", "sharer"}
PUT = {"file": "a.png", "data": "iVBORw==", "last": True}
BEFORE: dict[str, tuple[str, dict[str, Any]]] = {
    "files.fetched": ("files.put", PUT),
    "share.send": ("files.put", PUT),
}
ROW = {"text": "우유"}
LIST = {"class": "android.widget.FrameLayout"}
NAME = "zzzzz"
EXAMPLES: dict[str, list[dict[str, Any]]] = {
    "hello": [
        {"adapter": "plain", "protocol": 2},
        {"token": "token of toucher", "protocol": 2},
    ],
    "device.wait_ready": [{}],
    "health.report": [{"findings": [{"path": "login", "detail": "expired"}]}],
    "notifications.subscribe": [{}],
    "notifications.ack": [{"session": "s1", "seq": 0}],
    "notifications.reply": [
        {"session": "s1", "key": key(MSG, 1), "action": 0, "text": "곧 갈게"}
    ],
    "notifications.act": [{"session": "s1", "key": key(MSG, 1), "action": 0}],
    "notifications.media": [{"session": "s1", "seq": 1, "media": "m1", "offset": 0}],
    "sms.read": [
        {"after": {"sms": 0, "mms": 0}, "limit": 10},
        {"after": {"sms": 0, "mms": 0}},
    ],
    "sms.media": [{"part": 11, "offset": 0}],
    "sms.subscribe": [{}],
    "sms.send": [{"address": NUMBER, "text": "곧 갈게"}],
    "call.subscribe": [{}],
    "call.answer": [{"call": "c7"}],
    "call.dial": [{"number": NUMBER, "request": "0123456789abcdef0123456789abcdef"}],
    "call.end": [{"call": "c7"}, {"call": "c7", "held": True}],
    "call.audio": [{"call": "c7"}, {"call": "c7", "given": True}],
    "call.recording": [
        {
            "call": "c7",
            "event": "closed",
            "pcm": "sha256:" + "ab" * 32,
            "file": "sha256:" + "cd" * 32,
            "state": "cut",
            "dropped": 0,
            "missing": 160,
        },
        {
            "call": "c7",
            "event": "exported",
            "pcm": "sha256:" + "ab" * 32,
            "file": "sha256:" + "cd" * 32,
            "state": "closed",
            "dropped": 0,
        },
    ],
    "lease.open": [
        {"timeout": 5, "wait": 5, "unless_in_use": True},
        {"device": "phone", "script": "d.press('home')\n"},
        {"grant": "watch"},
    ],
    "lease.close": [{}],
    "script.open": [{"script": "d.press('home')\n"}],
    "files.put": [{"file": "a.png", "data": "iVBORw=="}, PUT],
    "files.fetched": [{"file": "a.png", "timeout": 0}],
    "share.send": [
        {
            "package": CLUB,
            "shortcut": "friend-7",
            "files": [{"file": "a.png", "name": "a.png", "mime": "image/png"}],
        }
    ],
    "app.start": [
        {"package": PACKAGE},
        {"package": PACKAGE, "screen": NAME, "then": "name"},
        {"url": "https://example.org/a?b=c"},
        {"url": "puppetroid-test://open", "package": PACKAGE},
        {"package": PACKAGE, "then": "read", "rest": 0},
        {"package": PACKAGE, "seen": 0, "saw": 0},
    ],
    "screen.read": [{"within": {"desc": "첫째 줄", "index": 0}, "all": True}, {}],
    "screen.wait": [
        {"selector": ROW, "until": "present", "timeout": 0},
        {"selector": ROW, "until": "absent", "timeout": 0},
        {"until": "idle", "timeout": 0},
    ],
    "screen.info": [{}],
    "screen.capture": [{}],
    "screen.toast": [{}],
    "screen.done": [{}],
    "screen.scroll": [
        {"container": LIST, "target": ROW},
        {"container": LIST, "target": ROW, "screen": NAME, "then": "name"},
        {"container": LIST, "target": ROW, "then": "read", "rest": 0},
        {"container": LIST, "target": ROW, "direction": "horizontal"},
        {"container": LIST, "target": ROW, "direction": "vertical"},
        {"container": LIST, "target": ROW, "seen": 0, "saw": 0},
    ],
    "input.tap": [
        {"x": 1, "y": 2, "long": False},
        {"selector": ROW},
        {"element": 1, "screen": NAME, "then": "name"},
        {"selector": ROW, "then": "read", "rest": 0},
        {"selector": ROW, "seen": 0, "saw": 0},
        {"at": {"capture": "0123456789abcdef", "x": 1, "y": 2}, "seen": 0, "saw": 0},
    ],
    "input.text": [
        {"selector": {"class": "android.widget.EditText"}, "text": "달걀"},
        {"element": 3, "text": "eggs", "screen": NAME, "then": "name"},
        {
            "selector": {"class": "android.widget.EditText"},
            "text": "달걀",
            "then": "read",
            "rest": 0,
        },
        {
            "selector": {"class": "android.widget.EditText"},
            "text": "달걀",
            "seen": 0,
            "saw": 0,
        },
    ],
    "input.key": [
        {"key": "back"},
        {"key": "back", "screen": NAME, "then": "name"},
        {"key": "home"},
        {"key": "enter"},
        {"key": "back", "then": "read", "rest": 0},
        {"key": "back", "seen": 0, "saw": 0},
    ],
    "input.swipe": [
        {"from": {"x": 1, "y": 2}, "to": {"x": 3, "y": 4}, "ms": 50},
        {
            "from": {"x": 1, "y": 2},
            "to": {"x": 3, "y": 4},
            "ms": 50,
            "then": "read",
            "rest": 0,
        },
        {"selector": ROW, "direction": "left"},
        {"element": 1, "direction": "left", "screen": NAME, "then": "name"},
        {"selector": ROW, "direction": "right"},
        {"selector": ROW, "direction": "up"},
        {"selector": ROW, "direction": "down"},
        {
            "from": {"x": 1, "y": 2},
            "to": {"x": 3, "y": 4},
            "ms": 50,
            "seen": 0,
            "saw": 0,
        },
    ],
    "device.observe": [{"device": "phone", "packages": [MSG]}, {}],
    "device.plan": [{"device": "phone"}, {}],
    "device.reconcile": [{"device": "phone"}, {}],
    "device.take": [{"device": "phone"}, {}],
    "device.give_back": [{"device": "phone"}, {}],
    "device.shell": [
        {"device": "phone", "argv": ["sh", "-c", "cat; id"], "stdin": "getprop\n"},
        {"argv": ["sh"]},
    ],
    "service.run": [{"service": "messenger", "argv": ["chats", "allow", "3"]}],
    "audit.verify": [{}],
    "audit.find": [{"value": NUMBER}],
    "audit.content": [{"record": 1}],
    "access.list": [{}],
}
OTHER_KIND: dict[str, Any] = {
    "string": 5,
    "integer": "5",
    "boolean": "yes",
    "array": "x",
    "object": "x",
    "selector": 5,
    "point": "x",
}
KINDS: dict[type, set[str]] = {
    bool: {"boolean"},
    int: {"integer"},
    str: {"string"},
    list: {"array"},
    dict: {"object", "selector", "point"},
    type(None): {"null"},
}
LIMITS = ("minimum", "maximum", "minLength", "enum")


def setUpModule() -> None:
    isolate_user_config()


def allowed(op: str, peer: str) -> bool:
    held = "claim" not in OPS[op] or CLAIMED.get(peer) == claim_of(op)
    return bool(PEERS[peer][2] & set(OPS[op]["peers"])) and held


def claim_of(op: str) -> str:
    claim, package = OPS[op]["claim"], EXAMPLES[op][0].get("package", MSG)
    return f"notifications/{package}" if claim == "notifications" else claim


def permitted(op: str, example: dict[str, Any]) -> str:
    if "token" in example:
        return "client before hello"
    if OPS[op]["peers"] == ["client.take"]:
        return "taker"
    if "screen" in example:
        return "toucher"
    if "seen" in example:
        return "screen"
    if "grant" in example:
        return "grants"
    peers = set(OPS[op]["peers"])
    clients = (client for client, roles in CLIENTS.items() if roles & peers)
    return next((peer for peer in PEERS if allowed(op, peer)), None) or next(clients)


def has_kind(value: object, kind: Any) -> bool:
    if isinstance(kind, dict):
        return any(has_kind(value, one) for one in kind["one_of"])
    return kind in KINDS[type(value)]


def uncounted(result: dict[str, Any]) -> dict[str, Any]:
    return {
        name: uncounted(value) if name == "screen" else value
        for name, value in result.items()
        if name not in ("version", "record", "name")
    }


def stored(piece: dict[str, Any]) -> dict[str, Any]:
    data = base64.b64decode(piece["data"])
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def with_argument(op: str, name: str) -> dict[str, Any]:
    return next(example for example in EXAMPLES[op] if name in example)


def arguments(word: str) -> list[tuple[str, str, Any]]:
    return [
        (op, name, listed[word])
        for op, entry in OPS.items()
        for name, listed in entry["args"].items()
        if word in listed
    ]


def leases(op: str, peer: str, example: dict[str, Any]) -> bool:
    return (
        peer in PEERS
        and OPS[op]["turn"].startswith("lease")
        and allowed("lease.open", peer)
        and "seen" not in example
    )


class Read(dict[str, Any]):
    def __init__(self, given: dict[str, Any]):
        super().__init__(given)
        self.read: set[str] = set()

    def get(self, name: object, default: Any = None) -> Any:
        self.read.add(str(name))
        return super().get(str(name), default)

    def __getitem__(self, name: str) -> Any:
        self.read.add(name)
        return super().__getitem__(name)

    def __contains__(self, name: object) -> bool:
        self.read.add(str(name))
        return super().__contains__(name)


class Owned(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = root / "config.json"
        config.write_text(json.dumps(CONFIG))
        self.users = Users(
            "plain",
            "messenger",
            "texts",
            "agent",
            "reader",
            "driver",
            "sharer",
            "macros",
            "alice",
            "gateway",
        )
        self.enterContext(
            mock.patch.object(socket_module, "peer_uid", self.users.peer_uid)
        )
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        credentials(self, {"serial-phone": SERIAL})
        self.enterContext(mock.patch.object(companion, "RETRY", 0.01))
        self.enterContext(mock.patch.object(companion, "SILENCE", 60))
        self.adb = FakeAdb(FakePhone(apps={MSG: FakeApp(1)}, settings=NAMESPACES))
        self.enterContext(mock.patch.object(adb, "run", self.adb))
        self.server = FakeServer("phone")
        self.server.answers = {
            DUMP: NOTES,
            "click": True,
            "setText": True,
            "pressKeyCode": True,
            "swipe": True,
            "scrollTo": True,
            "deviceInfo": INFO,
            "getLastToast": TOAST,
            "front": fakepicture.front(),
            "capture": fakepicture.shot(),
        }
        self.recorded = Recorded()
        self.recorded.to_real_sinks(self)
        self.asked: list[dict[str, Any]] = []
        self.writes: list[str] = []
        self.free = threading.Event()
        self.free.set()
        self.running = threading.Event()
        self.addCleanup(self.free.set)
        self.link = FakeCompanion()
        self.addAsyncCleanup(self.link.close)
        self.owner = Owner(
            config,
            root / "state",
            run=self.run_device,
            open_link=self.link.open,
            server=lambda name: self.server,
            launch=lambda name, package: self.server.launch(package),
            view=lambda name, url, package: self.server.view(url, package),
            boot=lambda name: None,
            uid_of=self.users.uid_of,
            audit=self.recorded.audit,
            shell=self.shell,
            open_share=self.open_share,
            stop_shells=lambda name: True,
        )
        self.owner.load()
        self.owner.commands = root
        service = await asyncio.start_unix_server(self.command, root / "messenger.sock")
        self.addAsyncCleanup(service.wait_closed)
        self.addCleanup(service.close)
        self.socket = root / "owner.sock"
        self.gateway = root / "client.sock"
        for path, kind in ((self.socket, Connection), (self.gateway, ClientConnection)):
            server = await listen(self.owner, path, kind)
            self.addAsyncCleanup(server.wait_closed)
            self.addCleanup(server.close)
        self.addCleanup(self.owner.on_devices, {})
        self.owner.on_devices({SERIAL: "device"})
        await self.owner.settle()
        self.phone = phone = await self.link.phone()
        self.addCleanup(phone.close)
        phone.hello()
        await phone.receive()
        phone.picture(MSG, "m1", PICTURE)
        phone.call("c7", "ringing", NUMBER)
        answering = asyncio.create_task(self.answer(phone))
        self.addCleanup(answering.cancel)
        feed = self.owner.companions["phone"].feed
        await self.until(lambda: feed.media("messenger", "s1", 1, "m1") is not None)

    def run_device(self, name: str, desired: Desired, hold: frozenset[str]) -> Outcome:
        self.writes.append("reconcile")
        self.running.set()
        self.free.wait(5)
        return Outcome([])

    def shell(
        self, device: str, argv: Sequence[str], stdin: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.writes.append("shell")
        return subprocess.CompletedProcess(argv, 0, "35\n", "")

    async def command(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readline()
        said = {"status": 0, "stdout": "3\tchat\n", "stderr": ""}
        writer.write(json.dumps(said).encode())
        writer.close()

    def open_share(
        self,
        name: str,
        id: str,
        package: str,
        shortcut: str,
        files: Sequence[Offered],
    ) -> Done:
        answer = partial(self.phone.send, type="shared", id=id, outcome="executed")
        self.loop.call_soon_threadsafe(answer)
        return Done()

    async def answer(self, phone: Phone) -> None:
        self.loop = asyncio.get_running_loop()
        while line := await phone.reader.readline():
            asked = json.loads(line)
            self.asked.append({k: v for k, v in asked.items() if k != "id"})
            match asked["type"]:
                case "read":
                    phone.send(type="rows", id=asked["id"], rows=[])
                case "part":
                    phone.stream(asked["id"], PICTURE)
                    phone.send(type="part", id=asked["id"], size=len(PICTURE))
                case "reply" | "act" | "answer" | "end":
                    phone.send(type="result", id=asked["id"], outcome="executed")
                case "withdraw":
                    phone.send(type="withdrawn", id=asked["id"], streams=[])
                case "send":
                    phone.send(type="sent", id=asked["id"], outcome="executed")
                case "piece" if asked["last"]:
                    phone.send(type="stored", id=asked["id"], **stored(asked))

    async def until(self, condition: Any) -> None:
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    async def come(self, client: str) -> Adapter:
        self.users.connect_as("gateway")
        connection = await Adapter.connect(self.gateway)
        self.addAsyncCleanup(connection.close)
        if client != "before hello":
            await connection.call("hello", token=token(client), protocol=VERSION)
        return connection

    async def connect(self, peer: str) -> Adapter:
        if peer == "client before hello":
            return await self.come("before hello")
        if peer in CLIENTS and peer not in PEERS:
            return await self.come(peer)
        user, name, _ = (PEERS | GRANTED)[peer]
        self.users.connect_as(user)
        connection = await Adapter.connect(self.socket, name)
        self.addAsyncCleanup(connection.close)
        return connection

    async def prepare(
        self, connection: Adapter, op: str, peer: str, args: dict[str, Any]
    ) -> None:
        if peer == "toucher" and "screen" in args:
            await connection.call("screen.read", all=True)
            shown = self.owner.screens[peer].shown
            _, shown[NAME] = shown.popitem()
        if op in BEFORE and peer in WHOLE_SCREEN:
            before, given = BEFORE[op]
            same = {name: args[name] for name in given.keys() & args.keys()}
            await connection.request(before, **given | same)

    async def ask(self, op: str, peer: str, args: dict[str, Any]) -> dict[str, Any]:
        connection = await self.connect(peer)
        if leases(op, peer, args):
            await connection.call("lease.open")
        await self.prepare(connection, op, peer, args)
        response = await asyncio.wait_for(connection.request(op, **args), 5)
        if peer == "toucher":
            await connection.call("screen.done")
        if op == "device.take" and peer == "taker":
            await connection.call("device.give_back")
        await connection.close()
        await self.owner.settle()
        return response

    async def ring(self) -> str:
        calls = self.owner.companions["phone"].calls
        call = f"c{8 + len(calls)}"
        self.phone.call(call, "ringing", NUMBER)
        await self.until(lambda: call in calls)
        return call

    async def told(
        self, op: str, example: dict[str, Any]
    ) -> tuple[dict[str, Any], list[Any], list[Any]]:
        if "call" in example:
            example = example | {"call": await self.ring()}
        calls, asked = len(self.server.calls), len(self.asked)
        response = await self.ask(op, permitted(op, example), example)
        self.assertTrue(response["ok"], response)
        if op == "files.put":
            await self.until(
                lambda: any(line["type"] == "piece" for line in self.asked[asked:])
            )
        result = uncounted(response["result"])
        heard = [
            {k: v for k, v in line.items() if k not in ("call", "stream")}
            for line in self.asked[asked:]
            if line["type"] not in ("ping", "clear")
        ]
        return result, self.server.calls[calls:], heard

    async def hold_turn(self) -> None:
        self.free.clear()
        self.running.clear()
        self.owner.request("phone", "interval")
        await asyncio.to_thread(self.running.wait, 5)

    def records(self, op: str) -> list[dict[str, Any]]:
        return [r for r in self.recorded.records() if r.get("op") == op]


class Contract(Owned):
    def test_the_owner_serves_the_ops_the_contract_lists(self):
        self.assertEqual(set(socket_module.OPS), set(OPS))
        self.assertEqual(set(EXAMPLES), set(OPS))

    def test_a_frame_has_the_kind_that_the_contract_gives_it(self):
        made = {
            "start": frames.Start(8000),
            "audio": frames.Audio(bytes(2)),
            "mark": frames.Mark("m"),
            "clear": frames.Clear(),
            "stop": frames.Stop(),
            "given": frames.Given(bytes(2)),
            "carried": frames.Carried(1),
        }
        self.assertEqual(
            {name: frames.encode(frame)[0] for name, frame in made.items()},
            CONTRACT["frames"],
        )

    def test_the_model_gives_the_turn_to_the_ops_that_take_it_here(self):
        model = (ROOT / "spec" / "owner.qnt").read_text()
        self.assertEqual(
            set(re.findall(r'"([^"]+)"', model)),
            {op for op, entry in OPS.items() if entry["turn"] == "takes"},
        )

    async def test_hello_answers_the_version_that_the_adapter_library_speaks(self):
        self.assertEqual(adapter.PROTOCOL, CONTRACT["version"])
        before = await self.connect("before hello")
        self.assertEqual(
            await before.call("hello", adapter="plain", protocol=CONTRACT["version"]),
            {"device": "phone", "protocol": CONTRACT["version"]},
        )

    async def test_each_op_answers_the_peers_it_names_and_refuses_the_rest(self):
        for op, examples in EXAMPLES.items():
            for peer in PEERS:
                with self.subTest(op=op, peer=peer):
                    response = await self.ask(op, peer, examples[0])
                    self.assertEqual(response["ok"], allowed(op, peer), response)

    async def test_each_op_answers_the_clients_it_names_and_refuses_the_rest(self):
        for op, examples in EXAMPLES.items():
            example = next((e for e in examples if "screen" in e), examples[-1])
            for client, roles in CLIENTS.items():
                with self.subTest(op=op, client=client):
                    connection = await self.come(client)
                    await self.prepare(connection, op, client, example)
                    response = await asyncio.wait_for(
                        connection.request(op, **example), 5
                    )
                    self.assertEqual(
                        response["ok"], bool(roles & set(OPS[op]["peers"])), response
                    )
                    if "client.apps" in roles:
                        await connection.call("screen.done")
                    if "client.take" in roles:
                        await connection.call("device.give_back")
                    await connection.close()
                    await self.owner.settle()

    def test_a_claim_names_one_of_the_three_kinds(self):
        claims = {op: entry["claim"] for op, entry in OPS.items() if "claim" in entry}
        self.assertTrue(claims)
        for op, claim in claims.items():
            with self.subTest(op=op):
                self.assertIn(claim, KINDS_OF_CLAIM)
                self.assertIn(OPS[op]["peers"], ([claim], ["screen"]))

    async def test_an_op_with_a_claim_answers_its_claimant_and_refuses_a_reader(self):
        for op, entry in OPS.items():
            if "claim" not in entry:
                continue
            with self.subTest(op=op):
                example = EXAMPLES[op][0]
                before = len(self.records(op))
                other = "screen" if entry["peers"] == ["screen"] else "reader"
                name = PEERS[other][1]
                response = await self.ask(op, other, example)
                error = f"adapter {name!r} holds no claim {claim_of(op)}"
                self.assertEqual(response, {"ok": False, "error": error})
                [record] = self.records(op)[before:]
                self.assertEqual(
                    (record["peer"], record["result"], record["claim"]),
                    (f"adapter:{name}", f"error: {error}", claim_of(op)),
                )
                response = await self.ask(op, permitted(op, example), example)
                self.assertTrue(response["ok"], response)
                self.assertEqual(self.records(op)[-1]["claim"], claim_of(op))

    async def test_a_screen_op_answers_an_adapter_with_the_screen_and_no_other(self):
        error = "adapter 'reader' requires no screen"
        for op in SCREEN:
            with self.subTest(op=op):
                before = len(self.records(op))
                response = await self.ask(op, "reader", EXAMPLES[op][0])
                self.assertEqual(response, {"ok": False, "error": error})
                [record] = self.records(op)[before:]
                self.assertEqual(
                    (record["peer"], record["result"]),
                    ("adapter:reader", f"error: {error}"),
                )
        self.assertEqual(self.server.calls, [])
        self.assertEqual(self.recorded.records("lease"), [])
        for op in SCREEN:
            with self.subTest(op=op):
                response = await self.ask(op, "screen", EXAMPLES[op][0])
                self.assertTrue(response["ok"], response)
                self.assertEqual(self.records(op)[-1]["peer"], "adapter:driver")
        self.assertEqual(
            {lease["peer"] for lease in self.recorded.records("lease")},
            {"adapter:driver"},
        )

    async def test_an_op_the_contract_does_not_list_is_refused_to_every_peer(self):
        async def unlisted(connection: Any, args: dict[str, Any]) -> Any:
            return {}

        self.enterContext(
            mock.patch.dict(socket_module.OPS, {"test.unlisted": unlisted})
        )
        for peer in PEERS:
            with self.subTest(peer=peer):
                connection = await self.connect(peer)
                response = await connection.request("test.unlisted")
                self.assertFalse(response["ok"], response)

    async def test_an_op_that_needs_a_lease_is_refused_without_one(self):
        for op, entry in OPS.items():
            if not entry["turn"].startswith("lease"):
                continue
            for peer in PEERS:
                if not allowed(op, peer):
                    continue
                if entry["turn"] == "lease or alone" and peer in WHOLE_SCREEN:
                    continue
                with self.subTest(op=op, peer=peer):
                    connection = await self.connect(peer)
                    response = await connection.request(op, **EXAMPLES[op][0])
                    self.assertFalse(response["ok"])
                    self.assertIn("lease.open", response["error"])
        self.assertEqual(self.server.calls, [])

    async def test_seen_is_for_an_adapter_with_the_screen_outside_a_lease(self):
        for op, entry in OPS.items():
            if entry["turn"] != "lease or seen":
                continue
            [example, *_] = [e for e in EXAMPLES[op] if "seen" in e]
            with self.subTest(op=op):
                alice = await self.connect("cli")
                await alice.call("lease.open")
                refused = await alice.request(op, **example)
                self.assertEqual(
                    refused["error"], "seen is for an adapter with the screen"
                )
                await alice.close()
                await self.owner.settle()
                response = await self.ask(op, "screen", example)
                self.assertEqual(response["result"]["reason"], "stale", response)
        self.assertEqual(self.server.calls, [])

    async def test_an_op_that_takes_the_turn_waits_for_a_run_and_others_do_not(self):
        for op, entry in OPS.items():
            if entry["turn"] in ("lease", "cuts"):
                continue
            example = EXAMPLES[op][-1]
            with self.subTest(op=op):
                await self.hold_turn()
                peer = (
                    "screen"
                    if entry["turn"].startswith("lease")
                    else permitted(op, example)
                )
                connection = await self.connect(peer)
                await self.prepare(connection, op, peer, example)
                asked = asyncio.create_task(connection.request(op, **example))
                self.addCleanup(asked.cancel)
                if entry["turn"] == "none":
                    self.assertTrue((await asyncio.wait_for(asked, 5))["ok"])
                    self.assertFalse(self.free.is_set())
                    self.free.set()
                else:
                    await asyncio.sleep(0.2)
                    self.assertFalse(asked.done())
                    self.assertEqual(self.writes, ["reconcile"])
                    self.free.set()
                    self.assertTrue((await asyncio.wait_for(asked, 5))["ok"])
                if op == "lease.open":
                    await connection.call("lease.close")
                await connection.close()
                await self.owner.settle()
                self.writes.clear()

    async def test_each_argument_has_its_kind_and_another_kind_is_refused(self):
        for op, examples in EXAMPLES.items():
            listed = OPS[op]["args"]
            self.assertEqual(set().union(*examples), set(listed), op)
            for example in examples:
                for name, value in example.items():
                    kind = listed[name]["kind"]
                    with self.subTest(op=op, arg=name):
                        self.assertIn(kind, KINDS[type(value)])
                        other = example | {name: OTHER_KIND[kind]}
                        response = await self.ask(op, permitted(op, example), other)
                        self.assertFalse(response["ok"], response)

    async def test_an_op_reads_no_argument_the_contract_does_not_list(self):
        read: dict[str, set[str]] = {}

        def recording(op: str, handler: Op) -> Op:
            async def run(connection: Any, args: dict[str, Any]) -> Any:
                given = Read(args)
                try:
                    return await handler(connection, given)
                finally:
                    read.setdefault(op, set()).update(given.read)

            return run

        self.enterContext(
            mock.patch.dict(
                socket_module.OPS,
                {op: recording(op, socket_module.OPS[op]) for op in OPS},
            )
        )
        for op, examples in EXAMPLES.items():
            for example in examples:
                with self.subTest(op=op):
                    response = await self.ask(op, permitted(op, example), example)
                    self.assertTrue(response["ok"], response)
            with self.subTest(op=op):
                self.assertLessEqual(read.get(op, set()), set(OPS[op]["args"]))

    async def test_each_argument_is_recorded_by_its_rule(self):
        hashed = self.recorded.audit.hash
        for op, examples in EXAMPLES.items():
            for example in examples:
                await self.ask(op, permitted(op, example), example)
                record = self.records(op)[-1]
                for name, value in example.items():
                    rule = OPS[op]["args"][name]["audit"]
                    kept = record["args"].get(name)
                    with self.subTest(op=op, arg=name, rule=rule):
                        match rule:
                            case "plain":
                                self.assertEqual(kept, value)
                            case "private":
                                self.assertEqual(kept, hashed(value))
                            case "text" if record["result"] == "failed: stale":
                                self.assertIsNone(kept)
                            case "text":
                                self.assertEqual(kept, hashed(value))
                                self.assertEqual(
                                    record["args"][f"{name}_len"], len(value)
                                )
                            case "code":
                                text = (
                                    value
                                    if isinstance(value, str)
                                    else shlex.join(value)
                                )
                                self.assertEqual(kept, hashed(text))
                                self.assertEqual(
                                    record["args"][f"{name}_len"], len(text)
                                )
                            case "selector":
                                self.assertIsNotNone(kept)
                                for hidden in ("text", "desc"):
                                    if hidden in value:
                                        self.assertNotIn(
                                            value[hidden],
                                            json.dumps(record, ensure_ascii=False),
                                        )
                            case "count":
                                self.assertEqual(kept, len(value))
                            case "digest" | "call" | "request":
                                self.assertEqual(kept, value)
                            case "place":
                                self.assertNotIn(name, record["args"])
                            case "secret":
                                self.assertNotIn(value, json.dumps(record))
                            case "device":
                                self.assertNotIn(name, record["args"])
                                self.assertEqual(record["device"], value)
                            case _:
                                self.fail(f"no rule {rule!r}")

    def test_each_op_and_each_value_says_what_it_means(self):
        for op, entry in OPS.items():
            with self.subTest(op=op):
                self.assertTrue(entry["description"])
                self.assertIn("result", entry)
            for where in ("args", "result"):
                for name, listed in entry.get(where, {}).items():
                    with self.subTest(op=op, where=where, name=name):
                        self.assertTrue(listed.get("description"))
            reasons = [r.get("reason") for r in entry.get("refusals", [])]
            with self.subTest(op=op, where="refusals"):
                self.assertEqual(len(reasons), len(set(reasons)))
                for refusal in entry.get("refusals", []):
                    self.assertTrue(refusal["description"])

    async def test_a_result_has_the_fields_that_the_contract_lists(self):
        for op, examples in EXAMPLES.items():
            listed = OPS[op]["result"]
            always = {name for name, field in listed.items() if field.get("required")}
            for example in examples:
                response = await self.ask(op, permitted(op, example), example)
                with self.subTest(op=op, example=example):
                    self.assertTrue(response["ok"], response)
                    result = response["result"]
                    self.assertLessEqual(set(result), set(listed))
                    self.assertLessEqual(always, set(result))
                    for name, value in result.items():
                        field = listed[name]
                        self.assertTrue(has_kind(value, field["kind"]), (name, value))
                        if "enum" in field:
                            self.assertIn(value, field["enum"], name)

    async def test_an_op_is_refused_without_an_argument_that_it_requires(self):
        for op, examples in EXAMPLES.items():
            for name, listed in OPS[op]["args"].items():
                with self.subTest(op=op, arg=name):
                    without = [e for e in examples if name not in e]
                    if not listed.get("required"):
                        self.assertTrue(without, "no example leaves it out")
                        continue
                    self.assertEqual(without, [])
                    example = examples[0]
                    less = {k: v for k, v in example.items() if k != name}
                    response = await self.ask(op, permitted(op, example), less)
                    self.assertFalse(response["ok"], response)

    async def test_an_argument_is_taken_at_its_limits_and_refused_beyond_them(self):
        beyond = {"minimum": -1, "maximum": 1}
        for word, step in beyond.items():
            for op, name, limit in arguments(word):
                example = with_argument(op, name)
                peer = permitted(op, example)
                with self.subTest(op=op, arg=name, limit=word):
                    response = await self.ask(op, peer, example | {name: limit})
                    self.assertTrue(response["ok"], response)
                    response = await self.ask(op, peer, example | {name: limit + step})
                    self.assertFalse(response["ok"], response)
        for op, name, least in arguments("minLength"):
            example = with_argument(op, name)
            peer = permitted(op, example)
            with self.subTest(op=op, arg=name, limit="minLength"):
                response = await self.ask(op, peer, example | {name: "x" * least})
                self.assertTrue(response["ok"], response)
                short = example | {name: "x" * (least - 1)}
                response = await self.ask(op, peer, short)
                self.assertFalse(response["ok"], response)
        for op, name, values in arguments("enum"):
            example = with_argument(op, name)
            given = {e[name] for e in EXAMPLES[op] if name in e}
            with self.subTest(op=op, arg=name, limit="enum"):
                self.assertEqual(given, set(values))
                other = example | {name: "none of them"}
                response = await self.ask(op, permitted(op, example), other)
                self.assertFalse(response["ok"], response)

    def test_a_limit_stands_on_an_argument_of_its_kind(self):
        kinds = {"minimum": "integer", "maximum": "integer"} | dict.fromkeys(
            ("minLength", "enum"), "string"
        )
        for word in LIMITS:
            for op, name, _ in arguments(word):
                with self.subTest(op=op, arg=name, limit=word):
                    self.assertEqual(OPS[op]["args"][name]["kind"], kinds[word])
        for op, name, default in arguments("default"):
            with self.subTest(op=op, arg=name):
                self.assertTrue(has_kind(default, OPS[op]["args"][name]["kind"]))
                self.assertNotIn("required", OPS[op]["args"][name])

    async def test_an_op_without_an_argument_acts_as_with_its_default(self):
        defaults = arguments("default")
        self.assertTrue(defaults)
        for op, name, default in defaults:
            for example in EXAMPLES[op]:
                less = {k: v for k, v in example.items() if k != name}
                with self.subTest(op=op, arg=name, example=less):
                    self.assertEqual(
                        await self.told(op, less),
                        await self.told(op, less | {name: default}),
                    )

    async def test_an_op_names_the_reason_of_a_refusal_of_its_own(self):
        self.phone.close()
        companion = self.owner.companions["phone"]
        await self.until(lambda: not isinstance(companion.link, Up))
        named = 0
        for op, examples in EXAMPLES.items():
            listed = {r.get("reason") for r in OPS[op].get("refusals", [])}
            example = examples[0]
            with self.subTest(op=op):
                response = await self.ask(op, permitted(op, example), example)
                if "not_connected" in listed:
                    named += 1
                    self.assertEqual(
                        (response["ok"], response.get("reason")),
                        (False, "not_connected"),
                        response,
                    )
                elif not response["ok"]:
                    self.assertIn(response.get("reason"), listed | {None}, response)
        self.assertTrue(named)


class Version(Owned):
    async def raw(self, user: str, request: dict[str, Any]) -> dict[str, Any]:
        self.users.connect_as(user)
        reader, writer = await asyncio.open_unix_connection(self.socket)
        self.addCleanup(writer.close)
        writer.write(json.dumps(request).encode() + b"\n")
        return json.loads(await asyncio.wait_for(reader.readline(), 5))

    async def command(self, *argv: str) -> tuple[int, str]:
        err = io.StringIO()
        self.users.connect_as("alice")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            status = await asyncio.to_thread(
                cli.main, [*argv, "--socket", str(self.socket)]
            )
        return status, err.getvalue()

    async def test_a_request_of_another_protocol_is_refused_before_its_op(self):
        for op in ("device.plan", "device.gone"):
            with self.subTest(op=op):
                request = {"id": 1, "op": op, "args": {}, "protocol": VERSION + 1}
                self.assertEqual(
                    await self.raw("alice", request),
                    {
                        "id": 1,
                        "ok": False,
                        "error": f"protocol {VERSION + 1} is not known, "
                        f"the owner speaks {VERSION}",
                    },
                )

    async def test_a_cli_request_without_a_protocol_speaks_the_first(self):
        request = {"id": 1, "op": "device.plan", "args": {}}
        response = await self.raw("alice", request)
        self.assertEqual(
            response["error"], f"protocol 1 is not known, the owner speaks {VERSION}"
        )
        with mock.patch.object(socket_module, "PROTOCOL", 1):
            self.assertTrue((await self.raw("alice", request))["ok"])

    async def test_the_cli_names_its_protocol_and_shows_the_refusal(self):
        status, err = await self.command("plan")
        self.assertNotEqual(status, cli.ERROR, err)
        newer = VERSION + 5
        refused = f"protocol {newer} is not known, the owner speaks {VERSION}"
        with mock.patch.object(cli, "PROTOCOL", newer):
            status, err = await self.command("plan")
        self.assertEqual((status, err), (cli.ERROR, f"puppetroid-owner: {refused}\n"))


if __name__ == "__main__":
    unittest.main()
