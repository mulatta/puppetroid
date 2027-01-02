import contextlib
import json
import select
import socket
import sys
from collections.abc import Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .adapter import MAX_REQUEST, Refused, mcp
from .adapter.request import PROTOCOL
from .adapter.stderr import log
from .mcp import INSTRUCTIONS, tools

CLIENT_SOCKET = Path("/run/puppetroid/client.sock")
OPS = "/v1/ops"
LINES = "application/x-ndjson"
PIECE = 65536
KEEPALIVE = {"TCP_KEEPIDLE": 30, "TCP_KEEPINTVL": 10, "TCP_KEEPCNT": 3}
ERRORS = {
    HTTPStatus.BAD_REQUEST: "invalid_request",
    HTTPStatus.UNAUTHORIZED: "unauthorized",
    HTTPStatus.FORBIDDEN: "origin_not_allowed",
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "too_large",
    HTTPStatus.SERVICE_UNAVAILABLE: "unavailable",
}

type Message = dict[str, Any]


class UnknownToken(Exception):
    pass


class Gone(Exception):
    pass


class Away(Exception):
    pass


class Asked:
    def __init__(self, path: Path, token: str, client: socket.socket) -> None:
        self.client = client
        self.watching = True
        self.held = b""
        self.owner = socket.socket(socket.AF_UNIX)
        try:
            self.owner.connect(str(path))
            self._greet(token)
        except BaseException:
            self.close()
            raise

    def _greet(self, token: str) -> None:
        args = {"token": token, "protocol": PROTOCOL}
        *_, (_, greeted) = self.answers(json.dumps({"op": "hello", "args": args}))
        if greeted["ok"]:
            return
        if greeted.get("reason") == "unknown_token":
            raise UnknownToken
        raise ConnectionError(greeted["error"])

    def answers(self, request: str) -> Iterator[tuple[bytes, Message]]:
        self.owner.sendall(request.encode() + b"\n")
        message: Message = {"event": None}
        while "event" in message:
            line = self._line()
            message = json.loads(line)
            yield line, message

    def call(self, op: str, ref: str, args: Message) -> Message:
        request = {"op": op, "ref": ref, "args": args}
        *_, (_, answer) = self.answers(json.dumps(request, ensure_ascii=False))
        if not answer["ok"]:
            raise Refused(answer["error"], answer.get("reason"))
        return answer["result"]

    def _line(self) -> bytes:
        while b"\n" not in self.held:
            self._wait()
            piece = self.owner.recv(PIECE)
            if not piece:
                raise ConnectionError("the owner closed the connection")
            self.held += piece
        line, _, self.held = self.held.partition(b"\n")
        return line + b"\n"

    def _wait(self) -> None:
        waited = select.poll()
        waited.register(self.owner, select.POLLIN)
        if self.watching:
            waited.register(self.client, select.POLLIN)
        if self.client.fileno() not in dict(waited.poll()):
            return
        try:
            ended = not self.client.recv(1, socket.MSG_PEEK)
        except OSError:
            ended = True
        if ended:
            raise Gone
        self.watching = False

    def close(self) -> None:
        self.owner.close()


def _bearer(header: str | None) -> str | None:
    scheme, _, token = (header or "").partition(" ")
    return token if scheme.lower() == "bearer" else None


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], path: Path) -> None:
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)
        self.path = path

    def get_request(self) -> tuple[socket.socket, Any]:
        client, address = super().get_request()
        client.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for option, value in KEEPALIVE.items():
            client.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
        return client, address

    def handle_error(self, request: object, client_address: object) -> None:
        log(f"the gateway broke a request: {type(sys.exception()).__name__}")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    disable_nagle_algorithm = True
    path = ""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def send_error(
        self, code: int, message: str | None = None, explain: str | None = None
    ) -> None:
        self.close_connection = True
        self._refuse(HTTPStatus(code))

    def do_GET(self) -> None:
        unread = mcp.body_length(self.headers) != 0
        self.close_connection = self.close_connection or unread
        self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, Allow="POST")

    do_DELETE = do_GET

    def do_POST(self) -> None:
        length = mcp.body_length(self.headers)
        if length is None or length > MAX_REQUEST:
            self.close_connection = True
            big = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            self._refuse(HTTPStatus.BAD_REQUEST if length is None else big)
            return
        body = self.rfile.read(length)
        if self.path not in (mcp.PATH, OPS):
            self._refuse(HTTPStatus.NOT_FOUND)
            return
        if self.headers.get("Origin") is not None:
            self._refuse(HTTPStatus.FORBIDDEN)
            return
        token = _bearer(self.headers.get("Authorization"))
        try:
            if token is None:
                raise UnknownToken
            if self.path == OPS:
                self._ops(token, body)
            else:
                self._mcp(token, body)
        except UnknownToken:
            self._refuse(HTTPStatus.UNAUTHORIZED, **{"WWW-Authenticate": "Bearer"})
        except Away:
            self._refuse(HTTPStatus.SERVICE_UNAVAILABLE)
        except RecursionError:
            self._refuse(HTTPStatus.BAD_REQUEST)
        except (Gone, OSError):
            self.close_connection = True

    def _asked(self, token: str) -> Asked:
        server = self.server
        assert isinstance(server, Server)
        try:
            return Asked(server.path, token, self.connection)
        except OSError as e:
            raise Away from e

    def _mcp(self, token: str, body: bytes) -> None:
        with contextlib.closing(self._asked(token)) as asked:
            given = tools(asked.call)
            self._send(*mcp.answer("", self.headers, body, INSTRUCTIONS, given))

    def _ops(self, token: str, body: bytes) -> None:
        try:
            request = body.decode()
            whole = isinstance(json.loads(request), dict)
        except ValueError:
            whole = False
        if not whole:
            self._refuse(HTTPStatus.BAD_REQUEST)
            return
        with contextlib.closing(self._asked(token)) as asked:
            self._begin()
            for line, _ in asked.answers(request.replace("\n", " ")):
                self._piece(line)
            self._piece(b"")

    def _begin(self) -> None:
        self.chunked = self.request_version != "HTTP/1.0"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", LINES)
        if self.chunked:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def _piece(self, data: bytes) -> None:
        framed = b"%x\r\n%b\r\n" % (len(data), data)
        self.wfile.write(framed if self.chunked else data)

    def _refuse(self, status: HTTPStatus, **headers: str) -> None:
        name = ERRORS.get(status, ERRORS[HTTPStatus.BAD_REQUEST])
        said = None if self.path == mcp.PATH else {"error": name}
        self._send(status, said, **headers)

    def _send(self, status: HTTPStatus, body: Message | None, **headers: str) -> None:
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
