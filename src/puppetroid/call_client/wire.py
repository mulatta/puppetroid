import json
from collections.abc import AsyncIterator, Iterator
from contextlib import suppress
from typing import Any
from urllib.parse import quote

from aiohttp import (
    ClientConnectorError,
    ClientError,
    ClientHandlerType,
    ClientOSError,
    ClientRequest,
    ClientResponse,
    ConnectionTimeoutError,
    ServerDisconnectedError,
)

from .facts import UNPLACED, Fact, Missing, Started, Unreadable, seen
from .want import (
    LOST,
    Act,
    Answer,
    Decline,
    Dial,
    End,
    Handshake,
    Look,
    Open,
    PlaceDial,
    Read,
    ReadDial,
    Reply,
    Request,
)


class NoWebSocket(Exception):
    def __init__(self, status: int, body: bytes) -> None:
        super().__init__(status)
        self.status = status
        self.body = body


async def refuse(response: ClientResponse) -> None:
    if response.status >= 400 and "Upgrade" in response.request_info.headers:
        raise NoWebSocket(response.status, await response.read())


class Broke(ClientError):
    pass


async def sent_once(
    request: ClientRequest, handler: ClientHandlerType
) -> ClientResponse:
    try:
        return await handler(request)
    except (ClientConnectorError, ConnectionTimeoutError):
        raise
    except (ClientOSError, ServerDisconnectedError) as broke:
        raise Broke from broke


def json_of(text: str | bytes) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        raise Unreadable("no JSON") from None


def _dial(data: Any) -> Dial:
    match data:
        case {"state": "placed", "call": str(call), "run": int(run)}:
            hold = data.get("hold")
            return Dial("placed", run, call, hold if isinstance(hold, str) else None)
        case {"state": "failed", "run": int(run)}:
            reason = data.get("reason")
            known = reason if reason in UNPLACED else "rejected"
            return Dial("failed", run, reason=known)
        case {"state": str(state), "run": int(run)} if state != "placed":
            return Dial(state, run)
    raise Unreadable("no dial of the contract")


def _refusal(id: str | None, error: str, data: dict[str, Any]) -> Iterator[Fact]:
    with suppress(Unreadable):
        yield seen(data.get("call"))
    match data:
        case {"run": int(run), "rev": int(rev)}:
            if id is not None and error == "not_found":
                yield Missing(run, rev, id)
            yield Started(run)


def reply_of(request: Request | None, status: int, body: bytes) -> Reply:
    of_dial = isinstance(request, PlaceDial | ReadDial)
    id = None if request is None or of_dial else request.id
    try:
        data = json_of(body)
        if status == 200 and of_dial:
            dial = _dial(data)
            return Reply(status, facts=(Started(dial.run),), dial=dial)
        if status == 200:
            return Reply(status, facts=(seen(data),))
    except Unreadable:
        return LOST if status == 200 else Reply(status)
    match data:
        case {"error": str(error)}:
            return Reply(status, error, tuple(_refusal(id, error, data)))
    return Reply(status)


def _call(id: str) -> str:
    return f"calls/{quote(id, safe='')}"


def asked_as(request: Act | Look) -> tuple[str, str, dict[str, Any] | None]:
    match request:
        case Answer(id=id, run=run, key=key):
            return "POST", f"{_call(id)}/answer", {"run": run, "client_key": key}
        case End(id=id, run=run, key=key):
            return "POST", f"{_call(id)}/end", {"run": run, "client_key": key}
        case Decline(id=id, run=run):
            return "POST", f"{_call(id)}/decline", {"run": run}
        case PlaceDial(number=number, key=key):
            return "POST", "dials", {"number": number, "client_key": key}
        case Read(id=id):
            return "GET", _call(id), None
        case ReadDial(key=key):
            return "GET", f"dials?client_key={quote(key, safe='')}", None


def opened_as(request: Handshake) -> str:
    path = f"{_call(request.id)}/audio?run={request.run}"
    if isinstance(request, Open):
        return f"{path}&hold={quote(request.hold, safe='')}"
    return f"{path}&take=true&client_key={quote(request.key, safe='')}"


async def events_of(response: ClientResponse) -> AsyncIterator[tuple[str, Any]]:
    name, data = "", ""
    async for raw in response.content:
        field, _, value = raw.decode(errors="replace").rstrip("\r\n").partition(":")
        match field:
            case "event":
                name = value.strip()
            case "data":
                data += value
            case "" if not value:
                if name in ("calls", "call"):
                    yield name, json_of(data)
                name, data = "", ""
