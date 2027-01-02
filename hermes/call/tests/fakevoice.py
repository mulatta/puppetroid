import asyncio
import json
import re
from contextlib import suppress

from aiohttp import web
from voice_contract import ERRORS, EVENTS, LIMITS, ROUTES, fits, holds, misfit

RANG = 1798765200


class Voice:
    def __init__(self):
        self.misfits, self.run = [], "run-1"
        self.keys = self.dialed = self.incoming = None
        self.refusal, self.tells_time = None, True
        self.rang = RANG
        self.agents = 0
        self._told = []
        self._news = asyncio.Event()
        self._moved = asyncio.Condition()
        self._stream, self._sent = None, 0
        self._count = 0
        self._begins("outgoing")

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
        runner = web.AppRunner(
            app, access_log=None, handler_cancellation=True, shutdown_timeout=0.1
        )
        await runner.setup()
        cleanup(runner.cleanup)
        await web.UnixSite(runner, socket).start()

    def _begins(self, direction, number=None):
        self._count += 1
        self.call, self._direction = f"call-{self._count}", direction
        self._number, self._began = number, len(self._told)
        self.said, self.pauses, self.hung_up = {}, [], asyncio.Event()
        self._over, self._turn, self._record = set(), 0, []
        self._is_on = False

    async def goes_unanswered(self, why, detail=None, number="+821000000001"):
        await self._is_ready()
        self._begins("incoming", number)
        self._tells_call("ended", why, detail)

    async def _is_ready(self):
        async with asyncio.timeout(20):
            while not (self._stream and self.incoming):
                await asyncio.sleep(0.01)

    async def comes_in(self, number="+821000000001"):
        await self._is_ready()
        self._begins("incoming", number)
        self.said[0] = self.incoming["first"]
        self._tells_call("ringing")
        self._tells_call("on")
        return self.call

    async def picks_up(self):
        self._tells_call("on")

    async def is_greeted(self, text):
        self._record.append({"who": "person", "text": text})
        self._tells_call("on")

    async def asks(self, text):
        self._turn += 1
        self.said[self._turn] = ""
        self._record.append({"who": "person", "text": text})
        self._tells("turn", call=self.call, turn=self._turn, text=text)

    async def hears(self, text=None, whole=True):
        text = self.said[self._turn] if text is None else text
        self._over.add(self._turn)
        if text:
            self._record.append({"who": "agent", "text": text})
        self._tells("heard", call=self.call, turn=self._turn, text=text, whole=whole)

    async def ended(self, why, detail=None):
        self._tells_call("ended", why, detail)

    async def is_heard(self):
        async with asyncio.timeout(20):
            while not (self._stream and self._sent == len(self._told)):
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

    async def breaks(self):
        await self.is_heard()
        stream, self._stream = self._stream, None
        stream.cancel()

    async def goes_away(self):
        self.refusal = "/v1/agent", "unavailable"
        await self.breaks()

    async def starts_again(self):
        await self.breaks()
        self.run, self._told = f"{self.run}+", []
        self._began, self._is_on = 0, False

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
        self._is_on = state != "ended"
        self._tells("call", **self._call(state, why, detail))

    def _call(self, state, why=None, detail=None):
        is_outgoing = self._direction == "outgoing"
        return {
            "id": self.call,
            "direction": self._direction,
            "state": state,
            "number": self.dialed["number"] if is_outgoing else self._number,
            "caller": None if is_outgoing else "stranger",
            "client_key": self.dialed["client_key"] if is_outgoing else None,
            "time": self.rang,
            "why": why,
            "detail": detail,
            "record": list(self._record),
        }

    def _tells(self, name, **told):
        told["seq"] = len(self._told) + 1
        if not fits(told, EVENTS[name]):
            self.misfits.append((name, told))
        if not self.tells_time:
            told.pop("time", None)
        self._told.append((name, told))
        self._news.set()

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
                if isinstance(told, tuple):
                    status, told = told
            if wrong := misfit(request.method, request.path, status, told):
                self.misfits.append(wrong)
            return web.json_response(told, status=status)

        return handle

    def _refuses(self, error, at=None):
        told = {"error": error, "message": "invented", "field": None, "at": at}
        return ERRORS[error], told

    async def _welcomes(self, request, body):
        if self._stream is not None:
            return self._refuses("taken")
        self.agents += 1
        self.keys, self.incoming = body["keys"], body["incoming"]
        seq = self._began if self._is_on else len(self._told)
        return {"version": 1, "run": self.run, "seq": seq}

    async def _streams(self, request, body):
        if self._stream is not None:
            return self._refuses("taken")
        run, seq = request.query["run"], int(request.query["after"])
        if run != self.run or seq > len(self._told):
            return self._refuses("lost_place")
        self._stream, self._sent = asyncio.current_task(), seq
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        try:
            await response.prepare(request)
            await response.write(b": keep-alive\n\n")
            while True:
                while seq < len(self._told):
                    name, told = self._told[seq]
                    data = json.dumps(told)
                    event = f"id: {told['seq']}\nevent: {name}\ndata: {data}\n\n"
                    await response.write(event.encode())
                    seq = self._sent = told["seq"]
                self._news.clear()
                while not await self._has_news():
                    await response.write(b": keep-alive\n\n")
        finally:
            if self._stream is asyncio.current_task():
                self._stream = None

    async def _has_news(self):
        with suppress(TimeoutError):
            async with asyncio.timeout(LIMITS["keep_alive_seconds"]):
                return await self._news.wait()
        return False

    async def _dials(self, request, body):
        if self._is_on:
            return self._refuses("busy")
        self.dialed = body
        self._begins("outgoing")
        self.said[0] = body["brief"]["first"]
        self._tells_call("dialing")
        return self._call("dialing") | {"seq": len(self._told)}

    async def _says(self, request, body):
        turn, state = body["turn"], "over"
        if request.match_info["id"] != self.call or turn not in self.said:
            return self._refuses("not_found")
        async with self._moved:
            if turn not in self._over:
                known, at, text = self.said[turn], body["at"], body["text"]
                if at > len(known) or not (known[at:] + text).startswith(text):
                    return self._refuses("out_of_place", len(known))
                self.said[turn] = known[:at] + text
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
        return self._call("on") | {"seq": max(1, len(self._told))}
