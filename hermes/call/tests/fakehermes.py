import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import UTC
from types import ModuleType, SimpleNamespace

from aiohttp import web

ENVIRONMENT = {}
SESSION = {"HERMES_SESSION_KEY": "chat-1"}
ATTACH = {}
RESERVED = {"model", "plugins", "security", "settings"}


def _provides(module, **names):
    parts = module.split(".")
    for end in range(1, len(parts) + 1):
        name = ".".join(parts[:end])
        sys.modules.setdefault(name, ModuleType(name))
    vars(sys.modules[module]).update(names)


@dataclass
class Entry:
    standalone_sender_fn: object
    max_message_length: int = 0
    standalone_max_message_length: int = 0


class Chats:
    def __init__(self):
        self.sent, self.failures = asyncio.Queue(), []
        self.takes_in_silence = False
        self.entry = Entry(self._sends)
        self.config = SimpleNamespace(enabled=True)

    async def _sends(self, config, chat_id, message, *, thread_id=None):
        assert config is self.config
        if self.failures:
            return {"error": self.failures.pop(0)}
        self.sent.put_nowait((chat_id, message))
        if self.takes_in_silence:
            return {"error": "no reply"}
        return {"success": True, "message_id": "1"}


class Adapter:
    def __init__(self, config, platform):
        self.platform, self.failure = platform, None

    def _mark_connected(self):
        self.is_marked = True

    def _mark_disconnected(self):
        self.is_marked = False

    def _set_fatal_error(self, code, message, *, retryable):
        self.failure = message, retryable

    @staticmethod
    def truncate_message(content, length):
        return [content[at : at + length] for at in range(0, len(content), length)]


CHATS = {}


def _hermes_command(args):
    assert args == ["gateway", "attach", "--json"]
    code = (
        "import os, sys; print(sys.argv[1].replace('HOME', os.environ['HERMES_HOME']))"
    )
    return [sys.executable, "-c", code, json.dumps(ATTACH)]


_provides(
    "agent.context_references",
    inert_references=lambda text: text.replace("@", "\uff20"),
)
_provides(
    "gateway.config",
    Platform=str,
    PlatformConfig=object,
    load_gateway_config=lambda: SimpleNamespace(
        platforms={name: chats.config for name, chats in CHATS.items()}
    ),
)
_provides(
    "gateway.platform_registry",
    PlatformEntry=Entry,
    platform_registry=SimpleNamespace(
        get=lambda name: CHATS[name].entry if name in CHATS else None
    ),
)
_provides("gateway.platforms._shared", get_scoped_secret=ENVIRONMENT.get)
_provides(
    "gateway.platforms.base", BasePlatformAdapter=Adapter, SendResult=SimpleNamespace
)
_provides("gateway.session_context", get_session_env=SESSION.get)
_provides("hermes_cli.chat_launch", hermes_command=_hermes_command)
_provides(
    "hermes_cli.profiles", get_profile_dir=lambda name: f"/invented/profiles/{name}"
)
_provides("hermes_constants", get_hermes_home=lambda: "/invented/home")
_provides("hermes_time", get_timezone=lambda: UTC)


class State:
    def __init__(self):
        self.kept = {}

    def get(self, key):
        return json.loads(self.kept.get(key, "null"))

    def set(self, key, value):
        self.kept[key] = json.dumps(value)


class Context:
    profile_name = "default"

    def __init__(self, settings, state=None):
        self.settings = settings
        self.state = state or State()
        self.platforms = {}
        self.tools, self.toolsets, self.hooks = {}, {}, {}
        self.schemas = {}
        self.results = asyncio.Queue()
        self._loop = asyncio.get_running_loop()

    def get_config(self, key, default=None):
        if key in RESERVED:
            raise ValueError(key)
        return self.settings.get(key, default)

    def register_tool(self, name, toolset, schema, handler, default_platforms=()):
        self.tools[name], self.schemas[name] = handler, schema
        self.toolsets[name] = toolset, tuple(default_platforms)

    def register_hook(self, name, callback):
        self.hooks[name] = callback

    def register_platform(self, name, adapter_factory, **_):
        self.platforms[name] = adapter_factory

    def inject_message(self, content, session_key):
        self._loop.call_soon_threadsafe(self.results.put_nowait, (session_key, content))
        return True

    async def call(self, tool, **args):
        return json.loads(await asyncio.to_thread(self.tools[tool], args))


class Turn:
    def __init__(self, gateway, socket, asked, number):
        self.text, self.session = asked["text"], asked["session_id"]
        self._socket = socket
        self.interrupted = asyncio.Event()
        self._gateway = gateway
        self._submission = asked["submission_id"]
        self._place = {
            "admission_id": f"admission-{number}",
            "execution_generation": number,
        }
        self._segment = self._offset = 0

    async def starts(self):
        self._gateway.running = self._place["execution_generation"], self
        await self._tells("message.start", user_submission_id=self._submission)

    async def writes(self, *pieces):
        for text in pieces:
            place = {"segment": self._segment, "offset": self._offset}
            self.loses(text)
            await self._tells("message.delta", text=text, **place)

    def loses(self, text):
        self._offset += len(text.encode("utf-16-le")) // 2

    async def uses(self, tool):
        self._segment, self._offset = self._segment + 1, 0
        await self._tells("tool.start", name=tool)

    async def completes(self, text="", status="complete"):
        await self._tells("message.complete", text=text, status=status)

    async def _tells(self, kind, **payload):
        event = {"type": kind, "payload": payload} | self._place
        await self._socket.send_json(
            {"jsonrpc": "2.0", "method": "event", "params": event}
        )


class Gateway:
    def __init__(self):
        self.sessions, self.running = [], (0, None)
        self.turns = asyncio.Queue()
        self.socket = self.home = None
        self.refuses = False
        self._count = 0

    async def start(self, cleanup):
        app = web.Application()
        app.router.add_get("/api/ws", self._serves)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.1)
        await runner.setup()
        cleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        ATTACH.clear()
        port = runner.addresses[0][1]
        ATTACH["url"] = f"ws://127.0.0.1:{port}/api/ws?home=HOME"
        ATTACH["protocols"] = ["invented-protocol", "invented-ticket"]

    async def _serves(self, request):
        self.home = request.query["home"]
        socket = self.socket = web.WebSocketResponse(protocols=["invented-protocol"])
        await socket.prepare(request)
        async for message in socket:
            frame = json.loads(message.data)
            answer = await self._answers(socket, frame["method"], frame["params"])
            await socket.send_json({"jsonrpc": "2.0", "id": frame["id"]} | answer)
        return socket

    async def _answers(self, socket, method, params):
        match method:
            case "session.create" if self.refuses:
                return {"error": {"code": 4000, "message": "no session today"}}
            case "session.create":
                self.sessions.append(params)
                return {"result": {"session_id": f"session-{len(self.sessions)}"}}
            case "prompt.submit":
                self._count += 1
                self.turns.put_nowait(Turn(self, socket, params, self._count))
                return {"result": {"status": "queued"}}
            case "session.interrupt":
                generation, turn = self.running
                if params["execution_generation"] != generation:
                    return {"error": {"code": 4000, "message": "stale_generation"}}
                turn.interrupted.set()
                await turn.completes(status="interrupted")
                return {"result": {}}
        return {"error": {"code": -32601, "message": "unknown method"}}
