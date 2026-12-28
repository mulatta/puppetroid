import json
import logging
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from http import HTTPStatus
from pathlib import Path

from aiohttp import web

from puppetroid_voice.answer import OutOfPlace
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Credential, Found, Refused, an_object, text
from puppetroid_voice.conversation import NoTurn, Then
from puppetroid_voice.desk import Declined, Desk, Error
from puppetroid_voice.phone import place

VERSION = 1
KEEPALIVE_S = 15.0
STOP_S = 1.0
MAX_BODY = 65536
MAX_KEY = 200
MAX_NUMBER = 40
DIGITS = re.compile(r"[0-9]{1,18}")
THENS: tuple[Then, ...] = ("more", "pause", "end")
STATUS: dict[Error, HTTPStatus] = {
    "invalid_request": HTTPStatus.BAD_REQUEST,
    "not_found": HTTPStatus.NOT_FOUND,
    "method_not_allowed": HTTPStatus.METHOD_NOT_ALLOWED,
    "wrong_version": HTTPStatus.CONFLICT,
    "taken": HTTPStatus.CONFLICT,
    "no_agent": HTTPStatus.CONFLICT,
    "lost_place": HTTPStatus.CONFLICT,
    "busy": HTTPStatus.CONFLICT,
    "idempotency_conflict": HTTPStatus.CONFLICT,
    "out_of_place": HTTPStatus.CONFLICT,
    "too_large": HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    "failed": HTTPStatus.INTERNAL_SERVER_ERROR,
    "unavailable": HTTPStatus.SERVICE_UNAVAILABLE,
}
HTTP_ERRORS: dict[int, tuple[Error, str]] = {
    404: ("not_found", "there is no such path"),
    405: ("method_not_allowed", "the path has no such method"),
    413: ("too_large", f"a body holds at most {MAX_BODY} bytes"),
}
KEEP_ALIVE = b": keep-alive\n\n"

type Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]

log = logging.getLogger(__name__)


def _refused(no: Declined) -> web.Response:
    told = {
        "error": no.error,
        "message": no.message,
        "field": no.field,
        "at": no.at,
    }
    return web.json_response(told, status=STATUS[no.error])


async def _body(request: web.Request) -> Found:
    try:
        given = json.loads(await request.read())
        json.dumps(given, ensure_ascii=False).encode()
    except (ValueError, RecursionError):
        given = None
    return an_object(given, "body")


def _count(given: Found, name: str) -> int:
    found = given.get(name)
    if type(found) is not int or found < 0:
        raise Refused(name, "a whole number, 0 or more")
    return found


def _short(given: Found, name: str, most: int) -> str:
    found = text(given, "", name)
    if len(found) > most:
        raise Refused(name, f"at most {most} characters")
    return found


class Api:
    def __init__(self, desk: Desk) -> None:
        self.desk = desk

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._guard], client_max_size=MAX_BODY)
        app.router.add_put("/v1/agent", self.welcome)
        app.router.add_get("/v1/events", self.events, allow_head=False)
        app.router.add_post("/v1/dials", self.dial)
        app.router.add_post("/v1/calls/{id}/say", self.say)
        app.router.add_post("/v1/calls/{id}/end", self.end)
        return app

    @web.middleware
    async def _guard(
        self, request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        try:
            return await handler(request)
        except Declined as no:
            return _refused(no)
        except Refused as no:
            return _refused(Declined("invalid_request", str(no), no.path))
        except web.HTTPException as no:
            known = "invalid_request", "the program cannot read the request"
            return _refused(Declined(*HTTP_ERRORS.get(no.status, known)))
        except Exception as failure:  # noqa: BLE001
            aside(partial(log.error, "a request failed: %s", place(failure)))
            return _refused(Declined("failed", "the log of the program says where"))

    async def welcome(self, request: web.Request) -> web.Response:
        given = await _body(request)
        if _count(given, "version") != VERSION:
            raise Declined(
                "wrong_version",
                f"the voice program speaks version {VERSION} of its API and the agent"
                " speaks another, so install both from one release of puppetroid",
                "version",
            )
        found = an_object(given.get("keys"), "keys")
        if not all(isinstance(key, str) and key.strip() for key in found.values()):
            raise Refused("keys", "a text for each vendor")
        keys = {vendor: Credential(str(key)) for vendor, key in found.items()}
        if "incoming" not in given:
            raise Refused("incoming", "a brief, or null to answer no call")
        self.desk.welcomes(keys, given["incoming"])
        run, seq = self.desk.feed.run, self.desk.begins_at
        return web.json_response({"version": VERSION, "run": run, "seq": seq})

    async def events(self, request: web.Request) -> web.StreamResponse:
        feed, seq = self.desk.feed, self._place(request)
        response = web.StreamResponse(
            headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"}
        )
        with self.desk.listening():
            await response.prepare(request)
            try:
                await response.write(KEEP_ALIVE)
                while seq < feed.last or not feed.closed:
                    if not await feed.news(seq, KEEPALIVE_S):
                        await response.write(KEEP_ALIVE)
                    elif seq < feed.last:
                        events, seq = feed.after(seq), feed.last
                        await response.write(events)
            except ConnectionError:
                pass
        return response

    async def dial(self, request: web.Request) -> web.Response:
        given = await _body(request)
        key = _short(given, "client_key", MAX_KEY)
        number = _short(given, "number", MAX_NUMBER)
        call = self.desk.dials(key, number, given.get("brief"))
        return web.json_response(call.shown, status=HTTPStatus.ACCEPTED)

    async def say(self, request: web.Request) -> web.Response:
        call = self.desk.call(request.match_info["id"])
        given = await _body(request)
        turn, at = _count(given, "turn"), _count(given, "at")
        words = given.get("text")
        if not isinstance(words, str):
            raise Refused("text", "text, which may be empty")
        then = next((one for one in THENS if one == given.get("then")), None)
        if then is None:
            raise Refused("then", f"one of {', '.join(THENS)}")
        try:
            at, state = call.say(turn, at, words, then)
        except NoTurn:
            raise Declined("not_found", "the call had no such turn", "turn") from None
        except OutOfPlace as no:
            message = "the piece does not continue the answer, which goes on at `at`"
            raise Declined("out_of_place", message, "at", no.at) from None
        return web.json_response({"turn": turn, "at": at, "state": state})

    async def end(self, request: web.Request) -> web.Response:
        call = self.desk.call(request.match_info["id"])
        call.finish("agent")
        return web.json_response(call.shown)

    def _place(self, request: web.Request) -> int:
        feed, after = self.desk.feed, request.headers.get("Last-Event-ID")
        if after is None:
            after = request.query.get("after", "")
        if DIGITS.fullmatch(after) is None:
            raise Refused("after", "the seq of an event, or 0")
        if not (run := request.query.get("run")):
            raise Refused("run", "the run that PUT /v1/agent answered")
        if run != feed.run or not feed.knows(int(after)):
            raise Declined(
                "lost_place",
                "the program does not know this place, so send PUT /v1/agent again and"
                " begin at the seq of its answer",
                "after" if run == feed.run else "run",
            )
        return int(after)


@asynccontextmanager
async def listening(desk: Desk, path: Path) -> AsyncGenerator[None]:
    runner = web.AppRunner(
        Api(desk).app(),
        access_log=None,
        handler_cancellation=True,
        shutdown_timeout=STOP_S,
    )
    await runner.setup()
    try:
        await web.UnixSite(runner, str(path)).start()
        yield
    finally:
        desk.feed.close()
        await runner.cleanup()
