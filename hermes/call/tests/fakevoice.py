import asyncio
import json
import re

from aiohttp import web
from voice_contract import ERRORS, EVENTS, ROUTES, fits, holds, misfit


class Voice:
    def __init__(self):
        self.misfits = []
        self.keys = self.dialed = None
        self.refusal = None
        self.said, self.pauses, self.hung_up = {}, [], asyncio.Event()
        self._events = asyncio.Queue()
        self._over = set()
        self._moved = asyncio.Condition()
        self._seq, self._turn, self._record = 0, 0, []

    async def start(self, socket, cleanup):
        app = web.Application()
        for (method, path), handler in {
            ("PUT", "/v1/agent"): self._welcomes,
            ("GET", "/v1/events"): self._streams,
            ("POST", "/v1/dials"): self._dials,
            ("POST", "/v1/calls/{id}/say"): self._says,
            ("POST", "/v1/calls/{id}/end"): self._ends,
        }.items():
            app.router.add_route(method, path, self._checked(handler))
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.1)
        await runner.setup()
        cleanup(runner.cleanup)
        await web.UnixSite(runner, socket).start()

    async def picks_up(self):
        self._tells_call("on")

    async def is_greeted(self, text):
        self._record.append({"who": "person", "text": text})
        self._tells_call("on")

    async def asks(self, text):
        self._turn += 1
        self.said[self._turn] = ""
        self._record.append({"who": "person", "text": text})
        self._tells("turn", call="call-1", turn=self._turn, text=text)

    async def hears(self, text=None, whole=True):
        text = self.said[self._turn] if text is None else text
        self._over.add(self._turn)
        if text:
            self._record.append({"who": "agent", "text": text})
        self._tells("heard", call="call-1", turn=self._turn, text=text, whole=whole)

    async def ended(self, why, detail=None):
        self._tells_call("ended", why, detail)

    async def breaks(self):
        self._events.put_nowait(None)

    async def answered(self):
        async with self._moved:
            await self._moved.wait_for(lambda: self._turn in self._over)
        return self.said[self._turn]

    async def said_so_far(self, text):
        async with self._moved:
            await self._moved.wait_for(lambda: self.said[self._turn] == text)

    async def paused(self):
        async with self._moved:
            await self._moved.wait_for(lambda: self.pauses)
        return self.pauses[-1]

    def _tells_call(self, state, why=None, detail=None):
        self._tells("call", **self._call(state, why, detail))

    def _call(self, state, why=None, detail=None):
        return {
            "id": "call-1",
            "direction": "outgoing",
            "state": state,
            "number": self.dialed["number"],
            "caller": None,
            "client_key": self.dialed["client_key"],
            "why": why,
            "detail": detail,
            "record": list(self._record),
        }

    def _tells(self, name, **told):
        self._seq += 1
        told["seq"] = self._seq
        if not fits(told, EVENTS[name]):
            self.misfits.append((name, told))
        self._events.put_nowait((name, told))

    def _checked(self, handler):
        async def handle(request):
            body = json.loads(await request.read() or "null")
            [wanted] = [
                route.get("body")
                for (method, path), route in ROUTES.items()
                if method == request.method
                and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", path), request.path)
            ]
            if not (body is None if wanted is None else holds(body, wanted)):
                self.misfits.append((request.method, request.path, body))
            if self.refusal and request.path == self.refusal[0]:
                status, told = self._refuses(self.refusal[1])
            else:
                told = await handler(request, body)
                if isinstance(told, web.StreamResponse):
                    return told
                status = 202 if handler == self._dials else 200
            if wrong := misfit(request.method, request.path, status, told):
                self.misfits.append(wrong)
            return web.json_response(told, status=status)

        return handle

    def _refuses(self, error):
        told = {"error": error, "message": "invented", "field": None, "at": None}
        return ERRORS[error], told

    async def _welcomes(self, request, body):
        self.keys = body["keys"]
        return {"version": 1, "run": "run-1", "seq": self._seq}

    async def _streams(self, request, body):
        assert (request.query["run"], request.query["after"]) == ("run-1", "0")
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(b": keep-alive\n\n")
        while (event := await self._events.get()) is not None:
            name, told = event
            data = json.dumps(told)
            await response.write(
                f"id: {told['seq']}\nevent: {name}\ndata: {data}\n\n".encode()
            )
        return response

    async def _dials(self, request, body):
        self.dialed = body
        self.said[0] = body["brief"]["first"]
        self._tells_call("dialing")
        return self._call("dialing") | {"seq": self._seq}

    async def _says(self, request, body):
        turn, state = body["turn"], "over"
        async with self._moved:
            if turn not in self._over:
                if body["at"] != len(self.said[turn]):
                    self.misfits.append(("out of place", body))
                self.said[turn] += body["text"]
                if body["then"] == "pause":
                    self.pauses.append(self.said[turn])
                if body["then"] == "end":
                    self._over.add(turn)
                else:
                    state = "open"
            self._moved.notify_all()
        return {"turn": turn, "at": len(self.said[turn]), "state": state}

    async def _ends(self, request, body):
        self.hung_up.set()
        return self._call("on") | {"seq": self._seq}
