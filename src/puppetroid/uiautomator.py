import contextlib
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import Any

from .adb import Adb, reached
from .cut import until_cut
from .reconcile import CommandFailed

MAIN = "puppetroid.uiautomator.Main"
APK = "/data/local/tmp/puppetroid-uiautomator.apk"

START_TIMEOUT = 60
CALL_TIMEOUT = 60
SCROLL_TIMEOUT = 120
STOP_TIMEOUT = 5


class MethodFailed(CommandFailed):
    pass


class Unanswered(CommandFailed):
    pass


class Unreached(OSError):
    pass


def _hang_up(client: subprocess.Popen[bytes] | None, connection: socket.socket) -> None:
    if client is not None:
        client.kill()
    with contextlib.suppress(OSError):
        connection.shutdown(socket.SHUT_RDWR)


def _post(
    path: str, body: bytes, timeout: float, client: subprocess.Popen[bytes] | None
) -> bytearray:
    deadline = time.monotonic() + timeout

    def left() -> float:
        if (seconds := deadline - time.monotonic()) <= 0:
            raise TimeoutError
        return seconds

    head = (
        "POST /jsonrpc/0 HTTP/1.1\r\n"
        "Host: phone\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        "\r\n"
    )
    received = bytearray()
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(timeout)
        try:
            connection.connect(path)
        except OSError as e:
            raise Unreached(str(e)) from e
        connection.settimeout(left())
        with until_cut(partial(_hang_up, client, connection)):
            connection.sendall(head.encode() + body)
            while True:
                connection.settimeout(left())
                chunk = connection.recv(65536)
                if not chunk:
                    break
                received += chunk
    return received.partition(b"\r\n\r\n")[2]


def _pids(phone: Adb) -> list[str]:
    header, *rows = phone.shell("ps", "-A", "-o", "PID,ARGS").splitlines() or [""]
    if header.split() != ["PID", "ARGS"] or not rows:
        raise CommandFailed(f"{phone.name}: ps printed no process list")
    return [row.split()[0] for row in rows if row.split()[2:4] == ["/", MAIN]]


def _wait_gone(phone: Adb) -> list[str]:
    deadline = time.monotonic() + STOP_TIMEOUT
    while (pids := _pids(phone)) and time.monotonic() < deadline:
        time.sleep(0.2)
    return pids


class Uiautomator:
    def __init__(self, name: str):
        self.name = name
        self.client: subprocess.Popen[bytes] | None = None
        self.directory: tempfile.TemporaryDirectory[str] | None = None

    def _path(self, directory: tempfile.TemporaryDirectory[str]) -> str:
        return f"{directory.name}/server.sock"

    def start(self) -> None:
        apk = os.environ.get("PUPPETROID_UIAUTOMATOR_APK")
        if not apk:
            raise CommandFailed("PUPPETROID_UIAUTOMATOR_APK is not set")
        with reached(self.name) as phone:
            phone.push(apk, APK)
            self.directory = tempfile.TemporaryDirectory()
            output = Path(self.directory.name) / "output"
            name = f"puppetroid-{secrets.token_hex(16)}"
            command = f"CLASSPATH={APK} exec app_process / {MAIN} {name}"
            with output.open("wb") as f:
                self.client = phone.spawn(command, f)
            with until_cut(self.client.kill):
                self._await_listening(phone, self.client, output)
            phone.forward(self._path(self.directory), f"localabstract:{name}")

    def _await_listening(
        self, phone: Adb, client: subprocess.Popen[bytes], output: Path
    ) -> None:
        deadline = time.monotonic() + START_TIMEOUT
        while "listening" not in (
            printed := output.read_text(errors="replace").splitlines()
        ):
            if client.poll() is not None or time.monotonic() >= deadline:
                detail = "\n".join(printed).replace(phone.serial, self.name)
                raise CommandFailed(
                    f"{self.name}: the uiautomator server did not start: {detail}"
                )
            time.sleep(0.1)

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        if self.directory is None:
            raise CommandFailed(f"{self.name}: the uiautomator server does not run")
        request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        body = json.dumps(request).encode()
        try:
            path = self._path(self.directory)
            answer = json.loads(_post(path, body, timeout, self.client))
        except Unreached as e:
            raise CommandFailed(f"{self.name}: {method} was not sent: {e}") from e
        except OSError as e:
            raise Unanswered(f"{self.name}: {method} got no answer: {e!r}") from e
        except ValueError as e:
            why = type(e).__name__
            raise Unanswered(f"{self.name}: {method} got no answer: {why}") from e
        match answer:
            case {"id": 1, "result": result}:
                return result
            case {"id": 1, "error": dict(error)}:
                raise MethodFailed(f"{self.name}: {method}: {error}")
        raise Unanswered(f"{self.name}: {method} got no JSON-RPC answer")

    def stop(self) -> None:
        if self.client is not None:
            self.client.kill()
            self.client.wait()
            self.client = None
        with reached(self.name) as phone:
            phone.wait_booted()
            if pids := _wait_gone(phone):
                with contextlib.suppress(CommandFailed):
                    phone.shell("kill", "-9", *pids)
                if _wait_gone(phone):
                    raise CommandFailed(
                        f"{self.name}: the uiautomator server does not stop"
                    )
            phone.shell("input", "motionevent", "CANCEL", "0", "0")
            if self.directory is not None:
                phone.unforward(self._path(self.directory))
                self.directory.cleanup()
                self.directory = None
