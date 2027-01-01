import asyncio
import json
import sys
from types import ModuleType

from aiohttp import web

ENVIRONMENT = {}
SESSION = {"HERMES_SESSION_KEY": "chat-1"}
ATTACH = {}
RESERVED = {"model", "plugins", "security", "settings"}


def _provides(module, **names):
    package, _, _ = module.partition(".")
    for name in {package, module}:
        sys.modules.setdefault(name, ModuleType(name))
    vars(sys.modules[module]).update(names)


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
_provides("agent.secret_scope", get_secret=ENVIRONMENT.get)
_provides("gateway.session_context", get_session_env=SESSION.get)
_provides("hermes_cli.chat_launch", hermes_command=_hermes_command)
_provides(
    "hermes_cli.profiles", get_profile_dir=lambda name: f"/invented/profiles/{name}"
)
_provides("hermes_constants", get_hermes_home=lambda: "/invented/home")


class Context:
    def __init__(self, settings):
        self.settings = settings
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

    def inject_message(self, content, session_key):
        self._loop.call_soon_threadsafe(self.results.put_nowait, (session_key, content))
        return True

    async def call(self, tool, **args):
        return json.loads(await asyncio.to_thread(self.tools[tool], args))


class Turn:
    def __init__(self, gateway, asked, number):
        self.text = asked["text"]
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

    async def completes(self):
        await self._tells("message.complete")

    async def _tells(self, kind, **payload):
        await self._gateway.tells({"type": kind, "payload": payload} | self._place)


class Gateway:
    def __init__(self):
        self.sessions, self.running = [], (0, None)
        self.turns = asyncio.Queue()
        self.socket = self.home = None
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

    async def tells(self, event):
        frame = {"jsonrpc": "2.0", "method": "event", "params": event}
        await self.socket.send_json(frame)

    async def _serves(self, request):
        self.home = request.query["home"]
        self.socket = web.WebSocketResponse(protocols=["invented-protocol"])
        await self.socket.prepare(request)
        async for message in self.socket:
            frame = json.loads(message.data)
            answer = await self._answers(frame["method"], frame["params"])
            await self.socket.send_json({"jsonrpc": "2.0", "id": frame["id"]} | answer)
        return self.socket

    async def _answers(self, method, params):
        match method:
            case "session.create":
                self.sessions.append(params)
                return {"result": {"session_id": "session-1"}}
            case "prompt.submit":
                self._count += 1
                self.turns.put_nowait(Turn(self, params, self._count))
                return {"result": {"status": "queued"}}
            case "session.interrupt":
                generation, turn = self.running
                if params["execution_generation"] != generation:
                    return {"error": {"code": 4000, "message": "stale_generation"}}
                turn.interrupted.set()
                await turn.completes()
                return {"result": {}}
        return {"error": {"code": -32601, "message": "unknown method"}}
