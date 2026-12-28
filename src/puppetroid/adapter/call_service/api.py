import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http import HTTPStatus

from aiohttp import web

from puppetroid.adapter.clients import known_client

from .desk import Declined, Desk, Error, Seen
from .dials import Dial
from .talk import carry

KEEPALIVE_S = 15
STOP_S = 1
IDLE_S = 60
MAX_WAITING = 100
MAX_NUMBER = 40
MAX_KEY = 200
CLIENT = web.RequestKey("client", str)
STATUS: dict[Error, HTTPStatus] = {
    "not_found": HTTPStatus.NOT_FOUND,
    "held_by_another": HTTPStatus.CONFLICT,
    "not_held": HTTPStatus.CONFLICT,
    "not_ringing": HTTPStatus.CONFLICT,
    "not_active": HTTPStatus.CONFLICT,
    "ending": HTTPStatus.CONFLICT,
    "ended": HTTPStatus.CONFLICT,
    "busy": HTTPStatus.CONFLICT,
    "no_audio_link": HTTPStatus.SERVICE_UNAVAILABLE,
    "not_connected": HTTPStatus.SERVICE_UNAVAILABLE,
    "rejected": HTTPStatus.BAD_GATEWAY,
    "unknown": HTTPStatus.GATEWAY_TIMEOUT,
    "dial_not_allowed": HTTPStatus.FORBIDDEN,
    "number_not_allowed": HTTPStatus.FORBIDDEN,
    "invalid_number": HTTPStatus.UNPROCESSABLE_ENTITY,
    "idempotency_conflict": HTTPStatus.CONFLICT,
    "dial_limit": HTTPStatus.TOO_MANY_REQUESTS,
}
HTTP_ERRORS = {
    HTTPStatus.BAD_REQUEST: "invalid_request",
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
    HTTPStatus.UPGRADE_REQUIRED: "upgrade_required",
}

type Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def described(seen: Seen, client: str) -> dict[str, str | None]:
    held_by = None if seen.holder is None else "another"
    return {
        "id": seen.id,
        "number": seen.number,
        "caller": seen.caller,
        "state": seen.state,
        "held_by": "you" if seen.holder == client else held_by,
        "why": seen.why,
    }


def placed(dial: Dial) -> dict[str, str | None]:
    return {
        "id": dial.id,
        "number": dial.number,
        "state": dial.state,
        "call": dial.call,
        "reason": dial.reason,
    }


def failed(status: int, error: str) -> web.Response:
    headers = {}
    if status == HTTPStatus.UNAUTHORIZED:
        headers["WWW-Authenticate"] = "Bearer"
    return web.json_response({"error": error}, status=status, headers=headers)


class Api:
    def __init__(self, desk: Desk, clients: Mapping[str, bytes]) -> None:
        self.desk = desk
        self.clients = clients
        self.known: set[web.RequestHandler] = set()

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._guard])
        app.add_routes(
            [
                web.get("/v1/events", self.events),
                web.get("/v1/calls", self.list),
                web.get("/v1/calls/{id}", self.show),
                web.post("/v1/calls/{id}/answer", self.answer),
                web.post("/v1/calls/{id}/end", self.end),
                web.get("/v1/calls/{id}/audio", self.audio),
                web.post("/v1/dials", self.dial),
                web.get("/v1/dials/{id}", self.dialed),
            ]
        )
        return app

    @web.middleware
    async def _guard(
        self, request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        client = known_client(self.clients, request.headers.get("Authorization"))
        if client is None:
            refusal = failed(HTTPStatus.UNAUTHORIZED, "unauthorized")
            refusal.force_close()
            return refusal
        self.known.add(request.protocol)
        request[CLIENT] = client
        try:
            return await handler(request)
        except Declined as e:
            return failed(STATUS[e.error], e.error)
        except web.HTTPException as e:
            if e.status < HTTPStatus.BAD_REQUEST:
                raise
            known = HTTP_ERRORS.get(HTTPStatus(e.status), "invalid_request")
            return failed(e.status, known)

    def _shown(self, request: web.Request, seen: Seen) -> web.Response:
        return web.json_response(described(seen, request[CLIENT]))

    async def list(self, request: web.Request) -> web.Response:
        calls = [described(seen, request[CLIENT]) for seen in self.desk.now()]
        return web.json_response({"calls": calls})

    async def show(self, request: web.Request) -> web.Response:
        return self._shown(request, self.desk.show(request.match_info["id"]))

    async def answer(self, request: web.Request) -> web.Response:
        id = request.match_info["id"]
        return self._shown(request, await self.desk.answer(request[CLIENT], id))

    async def end(self, request: web.Request) -> web.Response:
        id = request.match_info["id"]
        return self._shown(request, await self.desk.end(request[CLIENT], id))

    async def audio(self, request: web.Request) -> web.StreamResponse:
        return await carry(
            self.desk, request[CLIENT], request.match_info["id"], request
        )

    async def dial(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest from None
        match body:
            case {"number": str(number), "client_key": str(key)} if (
                0 < len(number) <= MAX_NUMBER and 0 < len(key) <= MAX_KEY
            ):
                dial = await self.desk.dial(request[CLIENT], number, key)
                return web.json_response(placed(dial))
        raise web.HTTPBadRequest

    async def dialed(self, request: web.Request) -> web.Response:
        dial = self.desk.dialed(request[CLIENT], request.match_info["id"])
        return web.json_response(placed(dial))

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"}
        )
        with self.desk.watch(request[CLIENT]) as news:
            await response.prepare(request)
            try:
                while (seen := await _next(news)) is not None:
                    await response.write(_event(seen, request[CLIENT]))
            except ConnectionError:
                pass
        return response


async def _next(news: asyncio.Queue[Seen | None]) -> Seen | str | None:
    try:
        return await asyncio.wait_for(news.get(), KEEPALIVE_S)
    except TimeoutError:
        return "keep-alive"


@dataclass(frozen=True)
class Door:
    server: web.Server
    known: set[web.RequestHandler]

    def __call__(self) -> web.RequestHandler:
        there = self.server.connections
        self.known.intersection_update(there)
        waiting = [one for one in there if one not in self.known]
        for one in waiting[: max(0, len(waiting) + 1 - MAX_WAITING)]:
            one.force_close()
        return self.server()


@dataclass(eq=False)
class Listener:
    server: asyncio.Server | None = None
    door: Door | None = None

    def __call__(self) -> web.RequestHandler:
        assert self.door is not None
        return self.door()

    @asynccontextmanager
    async def serving(self, api: Api) -> AsyncGenerator[int]:
        assert self.server is not None
        runner = web.AppRunner(
            api.app(),
            access_log=None,
            keepalive_timeout=IDLE_S,
            shutdown_timeout=STOP_S,
        )
        await runner.setup()
        assert runner.server is not None
        self.door = Door(runner.server, api.known)
        try:
            await self.server.start_serving()
            yield self.server.sockets[0].getsockname()[1]
        finally:
            self.server.close()
            await runner.cleanup()


@asynccontextmanager
async def bound(address: tuple[str, int]) -> AsyncGenerator[Listener]:
    listener = Listener()
    loop = asyncio.get_running_loop()
    listener.server = await loop.create_server(listener, *address, start_serving=False)
    try:
        yield listener
    finally:
        listener.server.close()


@asynccontextmanager
async def listening(api: Api, address: tuple[str, int]) -> AsyncGenerator[int]:
    async with bound(address) as listener, listener.serving(api) as port:
        yield port


def _event(seen: Seen | str, client: str) -> bytes:
    if isinstance(seen, str):
        return f": {seen}\n\n".encode()
    return f"event: call\ndata: {json.dumps(described(seen, client))}\n\n".encode()
