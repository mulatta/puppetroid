import json
import os
import re
import socket
from collections.abc import Generator, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from functools import cached_property
from http.client import (
    HTTPConnection,
    HTTPException,
    HTTPResponse,
    HTTPSConnection,
)
from typing import Any, BinaryIO
from urllib.parse import urlencode

from .failure import Failure
from .services import Address, TokenSource, read_token

type Body = dict[str, Any]

TIMEOUT_S = 10.0
SILENT_S = 30
PROBES = 3
PIECE = 65536
MAX_ERROR = 65536
HIDDEN = "[token]"
CODE = re.compile("[a-z][a-z0-9_]{0,63}")


class Unreachable(Failure):
    passing = True

    def __init__(self, why: str, asked: bool) -> None:
        super().__init__(
            f"cannot reach the service: {why}. Check its url, that it runs, and that"
            " this machine may connect to it"
        )
        self.why = why
        self.asked = asked


class Refused(Failure):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"the service answered {status} {code}".rstrip())
        self.status = status
        self.code = code
        self.passing = status >= 500


class NotTheApi(Failure):
    def __init__(self) -> None:
        super().__init__(
            "what listens there answers, but not as a service of this kind. Check the"
            " url"
        )


class Reply:
    def __init__(self, response: HTTPResponse, token: str) -> None:
        self._response = response
        self._token = token

    def header(self, name: str) -> str:
        value = self._response.getheader(name)
        if value is None:
            raise NotTheApi
        return value.replace(self._token, HIDDEN)

    def lines(self) -> Iterator[bytes]:
        while True:
            with _network():
                line = self._response.readline()
            if not line:
                return
            yield line

    def pieces(self) -> Iterator[bytes]:
        while True:
            with _network():
                piece = self._response.read(PIECE)
            if not piece:
                return
            yield piece

    def body(self) -> Body:
        with _network():
            given = self._response.read()
        return self.parsed(given)

    def parsed(self, given: bytes) -> Body:
        try:
            return as_body(_without(self._token, json.loads(given)))
        except ValueError:
            raise NotTheApi from None


@dataclass(frozen=True)
class Api:
    address: Address
    source: TokenSource

    @cached_property
    def token(self) -> str:
        return read_token(self.source)

    def get(
        self,
        path: str,
        query: Mapping[str, str | int] | None = None,
        read_s: float = TIMEOUT_S,
    ) -> AbstractContextManager[Reply]:
        if query:
            path += "?" + urlencode(query, errors="surrogateescape")
        return self._ask("GET", path, None, 200, read_s, {})

    def body(self, path: str, query: Mapping[str, str | int] | None = None) -> Body:
        with self.get(path, query) as reply:
            return reply.body()

    def ask(self, path: str, body: Body) -> AbstractContextManager[Reply]:
        given = json.dumps(body).encode()
        return self._ask(
            "POST", path, given, 200, None, {"Content-Type": "application/json"}
        )

    def post(self, path: str, body: Body, headers: Mapping[str, str]) -> Body:
        given = json.dumps(body).encode()
        named = {"Content-Type": "application/json", **headers}
        with self._ask("POST", path, given, 202, TIMEOUT_S, named) as reply:
            return reply.body()

    def post_file(
        self,
        path: str,
        query: Mapping[str, str],
        file: BinaryIO,
        headers: Mapping[str, str],
    ) -> Body:
        size = os.fstat(file.fileno()).st_size
        named = {"Content-Length": str(size), **headers}
        path += "?" + urlencode(query, errors="surrogateescape")
        with self._ask("POST", path, file, 202, TIMEOUT_S, named) as reply:
            return reply.body()

    @contextmanager
    def _ask(
        self,
        method: str,
        path: str,
        body: bytes | BinaryIO | None,
        wanted: int,
        read_s: float | None,
        named: Mapping[str, str],
    ) -> Generator[Reply]:
        address = self.address
        kind = HTTPSConnection if address.tls else HTTPConnection
        connection = kind(address.host, address.port, timeout=TIMEOUT_S)
        whole = True
        headers = {"Authorization": f"Bearer {self.token}", **named}
        try:
            with _network(asked=False):
                connection.connect()
                connection.sock.settimeout(read_s)
                if read_s is None:
                    _notice_silence(connection.sock)
                try:
                    connection.request(method, address.path + path, body, headers)
                except (BrokenPipeError, ConnectionResetError):
                    whole = False
            with _network(asked=whole):
                response = connection.getresponse()
                refused = response.status != wanted
                refusal = self._refusal(response) if refused else None
            if refusal is not None:
                raise refusal
            with response:
                yield Reply(response, self.token)
        finally:
            connection.close()

    def _refusal(self, response: HTTPResponse) -> Failure:
        if response.status < 300:
            return NotTheApi()
        if response.status == 401:
            return Failure(
                "the service refused the token. Check that the configured token is the"
                " one that the operator of the service made for this client"
            )
        if 300 <= response.status < 400:
            return Failure(
                "the service answered with a redirect, which is not followed so that"
                " the token goes nowhere else. Write the address of the service itself"
                " as its url"
            )
        try:
            answer = Reply(response, self.token).parsed(response.read(MAX_ERROR))
            code = answer.get("error")
        except NotTheApi:
            code = None
        known = isinstance(code, str) and CODE.fullmatch(code)
        return Refused(response.status, code if known else "")


def _notice_silence(connection: socket.socket) -> None:
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    linux, darwin = "TCP_KEEPIDLE", "TCP_KEEPALIVE"
    for option, value in (
        (getattr(socket, linux, None) or getattr(socket, darwin), SILENT_S),
        (socket.TCP_KEEPINTVL, SILENT_S // PROBES),
        (socket.TCP_KEEPCNT, PROBES),
    ):
        connection.setsockopt(socket.IPPROTO_TCP, option, value)


def as_body(value: object) -> Body:
    if not isinstance(value, dict):
        raise NotTheApi
    return value


def part[Kind](body: Body, name: str, kind: type[Kind]) -> Kind:
    value = body.get(name)
    if not isinstance(value, kind):
        raise NotTheApi
    return value


def _without(token: str, value: object) -> object:
    match value:
        case str():
            return value.replace(token, HIDDEN)
        case list():
            return [_without(token, item) for item in value]
        case dict():
            return {
                name.replace(token, HIDDEN): _without(token, item)
                for name, item in value.items()
            }
    return value


@contextmanager
def _network(asked: bool = True) -> Generator[None]:
    try:
        yield
    except TimeoutError:
        raise Unreachable("it did not answer in time", asked) from None
    except (OSError, HTTPException, UnicodeError) as e:
        why = e.strerror if isinstance(e, OSError) else None
        raise Unreachable(why or type(e).__name__, asked) from None
