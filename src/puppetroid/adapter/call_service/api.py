import asyncio
import json
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from http import HTTPStatus
from typing import Any

from aiohttp import web

from puppetroid.adapter.clients import known_client

from .call import Answer, Decline, End, Error, GiveUp, Open, Take, View
from .desk import Declined, Desk, Listing, Refusal
from .dials import Placed
from .talk import carry, handshake

KEEPALIVE_S = 15
STOP_S = 1
IDLE_S = 60
MAX_WAITING = 100
MAX_NUMBER = 40
MAX_KEY = 200
DIGITS = re.compile(r"[0-9]{1,18}")
CLIENT = web.RequestKey("client", str)
STATUS: dict[Error, HTTPStatus] = {
    "another_run": HTTPStatus.CONFLICT,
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


def _refused(status: int, refusal: Refusal) -> web.Response:
    headers = {}
    if status == HTTPStatus.UNAUTHORIZED:
        headers["WWW-Authenticate"] = "Bearer"
    return web.json_response(asdict(refusal), status=status, headers=headers)


def _answered(shown: View | Listing | Placed) -> web.Response:
    return web.json_response(asdict(shown))


class Fields:
    def __init__(self, given: Mapping[str, Any]) -> None:
        self._given = given

    @classmethod
    async def of_body(cls, request: web.Request) -> "Fields":
        try:
            async with asyncio.timeout(IDLE_S):
                body = await request.read()
        except TimeoutError:
            request.protocol.force_close()
            raise web.HTTPRequestTimeout from None
        try:
            given = json.loads(body)
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest from None
        if not isinstance(given, dict):
            raise web.HTTPBadRequest
        return cls(given)

    @classmethod
    def of_query(cls, request: web.Request, *names: str) -> "Fields":
        if any(len(request.query.getall(name, [])) > 1 for name in names):
            raise web.HTTPBadRequest
        given: dict[str, Any] = {
            name: request.query[name] for name in names if name in request.query
        }
        if "run" in given:
            digits = DIGITS.fullmatch(given["run"])
            given["run"] = int(digits[0]) if digits else None
        return cls(given)

    def __contains__(self, name: str) -> bool:
        return name in self._given

    @property
    def run(self) -> int:
        run = self._given.get("run")
        if type(run) is not int or run < 1:
            raise web.HTTPBadRequest
        return run

    def text(self, name: str, most: int | None = None) -> str:
        value = self._given.get(name)
        if not isinstance(value, str) or not value or not _is_unicode(value):
            raise web.HTTPBadRequest
        if most is not None and len(value) > most:
            raise web.HTTPBadRequest
        return value

    @property
    def key(self) -> str:
        return self.text("client_key", MAX_KEY)


def _is_unicode(value: str) -> bool:
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


class Api:
    def __init__(self, desk: Desk, clients: Mapping[str, bytes]) -> None:
        self.desk = desk
        self.clients = clients
        self.known: set[web.RequestHandler] = set()

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._guard])
        for path, handler in {
            "/v1/events": self.events,
            "/v1/calls": self.list,
            "/v1/calls/{id}": self.show,
            "/v1/calls/{id}/audio": self.audio,
            "/v1/dials": self.dialed_with,
            "/v1/dials/{id}": self.dialed,
        }.items():
            app.router.add_get(path, handler, allow_head=False)
        for path, handler in {
            "/v1/calls/{id}/answer": self.answer,
            "/v1/calls/{id}/end": self.end,
            "/v1/calls/{id}/decline": self.decline,
            "/v1/dials": self.dial,
        }.items():
            app.router.add_post(path, handler)
        return app

    @web.middleware
    async def _guard(
        self, request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        client = known_client(self.clients, request.headers.get("Authorization"))
        if client is None:
            refusal = _refused(HTTPStatus.UNAUTHORIZED, Refusal("unauthorized"))
            refusal.force_close()
            return refusal
        self.known.add(request.protocol)
        request[CLIENT] = client
        try:
            return await handler(request)
        except Declined as e:
            return _refused(STATUS[e.error], e.refusal)
        except web.HTTPException as e:
            if e.status < HTTPStatus.BAD_REQUEST:
                raise
            known = HTTP_ERRORS.get(HTTPStatus(e.status), "invalid_request")
            return _refused(e.status, self.desk.refusal(known))

    async def list(self, request: web.Request) -> web.Response:
        return _answered(self.desk.now(request[CLIENT]))

    async def show(self, request: web.Request) -> web.Response:
        return _answered(self.desk.show(request[CLIENT], request.match_info["id"]))

    async def answer(self, request: web.Request) -> web.Response:
        given = await Fields.of_body(request)
        asked = Answer(given.run, given.key)
        id = request.match_info["id"]
        return _answered(await self.desk.answer(request[CLIENT], id, asked))

    async def end(self, request: web.Request) -> web.Response:
        given = await Fields.of_body(request)
        if ("hold" in given) == ("client_key" in given):
            raise web.HTTPBadRequest
        asked = (
            End(given.run, given.text("hold"))
            if "hold" in given
            else GiveUp(given.run, given.key)
        )
        id = request.match_info["id"]
        return _answered(await self.desk.end(request[CLIENT], id, asked))

    async def decline(self, request: web.Request) -> web.Response:
        asked = Decline((await Fields.of_body(request)).run)
        id = request.match_info["id"]
        return _answered(await self.desk.decline(request[CLIENT], id, asked))

    async def audio(self, request: web.Request) -> web.StreamResponse:
        ws = handshake(request)
        given = Fields.of_query(request, "run", "hold", "take", "client_key")
        if ("hold" in given) == ("take" in given or "client_key" in given):
            raise web.HTTPBadRequest
        if "hold" in given:
            asked = Open(given.run, given.text("hold"))
        elif given.text("take") == "true":
            asked = Take(given.run, given.key)
        else:
            raise web.HTTPBadRequest
        id = request.match_info["id"]
        await carry(self.desk, request[CLIENT], id, asked, request, ws)
        return ws

    async def dial(self, request: web.Request) -> web.Response:
        given = await Fields.of_body(request)
        number, key = given.text("number", MAX_NUMBER), given.key
        return _answered(await self.desk.dial(request[CLIENT], number, key))

    async def dialed_with(self, request: web.Request) -> web.Response:
        key = Fields.of_query(request, "client_key").key
        return _answered(self.desk.dialed_with(request[CLIENT], key))

    async def dialed(self, request: web.Request) -> web.Response:
        return _answered(self.desk.dialed(request[CLIENT], request.match_info["id"]))

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"}
        )
        with self.desk.watch(request[CLIENT]) as (listing, news):
            await response.prepare(request)
            try:
                await response.write(_event("calls", listing))
                while (seen := await _next(news)) is not None:
                    await response.write(seen)
            except ConnectionError:
                pass
        return response


KEEP_ALIVE = b": keep-alive\n\n"


async def _next(news: asyncio.Queue[View | None]) -> bytes | None:
    try:
        seen = await asyncio.wait_for(news.get(), KEEPALIVE_S)
    except TimeoutError:
        return KEEP_ALIVE
    return None if seen is None else _event("call", seen)


@dataclass(frozen=True)
class Gateway:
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
    gateway: Gateway | None = None

    def __call__(self) -> web.RequestHandler:
        assert self.gateway is not None
        return self.gateway()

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
        self.gateway = Gateway(runner.server, api.known)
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


def _event(name: str, shown: View | Listing) -> bytes:
    return f"event: {name}\ndata: {json.dumps(asdict(shown))}\n\n".encode()
