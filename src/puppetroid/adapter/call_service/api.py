import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus

from aiohttp import web

from puppetroid.adapter.clients import known_client

from .desk import Declined, Desk, Error, Seen
from .talk import carry

KEEPALIVE_S = 15
CLIENT = web.RequestKey("client", str)
STATUS: dict[Error, HTTPStatus] = {
    "not_found": HTTPStatus.NOT_FOUND,
    "held_by_another": HTTPStatus.CONFLICT,
    "not_held": HTTPStatus.CONFLICT,
    "not_ringing": HTTPStatus.CONFLICT,
    "ended": HTTPStatus.CONFLICT,
    "busy": HTTPStatus.CONFLICT,
    "no_audio_link": HTTPStatus.SERVICE_UNAVAILABLE,
    "not_connected": HTTPStatus.SERVICE_UNAVAILABLE,
    "rejected": HTTPStatus.BAD_GATEWAY,
    "unknown": HTTPStatus.GATEWAY_TIMEOUT,
}
HTTP_ERRORS = {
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
        "state": seen.state,
        "held_by": "you" if seen.holder == client else held_by,
        "why": seen.why,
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
            ]
        )
        return app

    @web.middleware
    async def _guard(
        self, request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        client = known_client(self.clients, request.headers.get("Authorization"))
        if client is None:
            return failed(HTTPStatus.UNAUTHORIZED, "unauthorized")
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

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"}
        )
        with self.desk.watch() as news:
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


def _event(seen: Seen | str, client: str) -> bytes:
    if isinstance(seen, str):
        return f": {seen}\n\n".encode()
    return f"event: call\ndata: {json.dumps(described(seen, client))}\n\n".encode()
