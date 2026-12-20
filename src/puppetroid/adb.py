import contextlib
import os
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from . import credential
from .model import Finding, Reason
from .reconcile import USER, CommandFailed

TIMEOUT = 60
INSTALL_TIMEOUT = 300
# scrcpy's own client gives this server 10 s to answer.
PANEL_TIMEOUT = 20
UNFORWARD_TIMEOUT = 5
# adbd stops a command within 2 s after its client dies.
GRACE = 2
PANEL_JAR = "/data/local/tmp/puppetroid-panel.jar"
SET_DISPLAY_POWER = 10


class TimedOut(CommandFailed):
    pass


class PhoneGone(CommandFailed):
    def __init__(self, name: str, finding: Finding):
        super().__init__(f"{name}: {finding.reason}")
        self.finding = finding


def _left(deadline: float) -> float:
    return max(deadline - time.monotonic(), 0)


@dataclass(frozen=True)
class Adb:
    name: str
    serial: str

    def _run(
        self, *args: str, timeout: float | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["adb", "-s", self.serial, *args],
                check=False,
                capture_output=True,
                text=True,
                input=stdin,
                timeout=TIMEOUT if timeout is None else timeout,
            )
        except subprocess.TimeoutExpired as e:
            time.sleep(GRACE)
            raise TimedOut(f"{self.name}: adb {args[0]} timed out") from e

    def _check(
        self, *args: str, timeout: float | None = None, stdin: str | None = None
    ) -> str:
        result = self._run(*args, timeout=timeout, stdin=stdin)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise CommandFailed(message.replace(self.serial, self.name))
        return result.stdout

    def shell(self, *args: str) -> str:
        return self._check("shell", shlex.join(args))

    def run_shell(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return self._run("shell", shlex.join(argv))

    def shell_stdin(self, *args: str) -> str:
        return self._check("shell", stdin=shlex.join(args) + "\n")

    def install(self, apk: Path) -> None:
        self._check("install", "-r", "--user", USER, str(apk), timeout=INSTALL_TIMEOUT)

    def wait_booted(self) -> None:
        self._check(
            "shell",
            'until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 1; done',
            timeout=INSTALL_TIMEOUT,
        )

    def reverse(self, remote: str, local: str) -> None:
        self._check("reverse", remote, local)

    def unreverse(self, remote: str) -> None:
        self._run("reverse", "--remove", remote, timeout=UNFORWARD_TIMEOUT)

    def push(self, local: str, remote: str) -> None:
        self._check("push", local, remote)

    def forward(self, path: str, remote: str) -> None:
        self._check("forward", f"localfilesystem:{path}", remote)

    def unforward(self, path: str) -> None:
        self._run(
            "forward",
            "--remove",
            f"localfilesystem:{path}",
            timeout=UNFORWARD_TIMEOUT,
        )

    def spawn(self, command: str, output: IO[bytes]) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            ["adb", "-s", self.serial, "shell", command],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )

    def set_panel(self, on: bool) -> None:
        jar = os.environ.get("PUPPETROID_SCRCPY_SERVER")
        version = os.environ.get("PUPPETROID_SCRCPY_VERSION")
        if not jar or not version:
            raise CommandFailed("PUPPETROID_SCRCPY_SERVER and _VERSION are not set")
        deadline = time.monotonic() + PANEL_TIMEOUT
        self._check("push", jar, PANEL_JAR, timeout=_left(deadline))
        scid = f"{secrets.randbelow(1 << 31):08x}"
        command = shlex.join(
            [
                f"CLASSPATH={PANEL_JAR}",
                "app_process",
                "/",
                "com.genymobile.scrcpy.Server",
                version,
                f"scid={scid}",
                "log_level=warn",
                "video=false",
                "audio=false",
                "control=true",
                "tunnel_forward=true",
                "send_device_meta=false",
                "cleanup=false",
                "power_on=false",
            ]
        )
        with tempfile.TemporaryDirectory() as directory:
            path = f"{directory}/panel.sock"
            server = subprocess.Popen(
                ["adb", "-s", self.serial, "shell", command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                with self._forwarded(path, f"localabstract:scrcpy_{scid}", deadline):
                    with self._control(path, deadline) as control:
                        control.settimeout(_left(deadline))
                        control.sendall(bytes([SET_DISPLAY_POWER, on]))
                    status = server.wait(timeout=_left(deadline))
                    if status != 0:
                        raise CommandFailed(
                            f"{self.name}: the panel server exited with {status}"
                        )
            except subprocess.TimeoutExpired as e:
                raise CommandFailed(
                    f"{self.name}: the panel server did not exit"
                ) from e
            finally:
                if server.poll() is None:
                    server.kill()
                    server.wait()
                    time.sleep(GRACE)

    @contextlib.contextmanager
    def _forwarded(self, path: str, remote: str, deadline: float) -> Generator[None]:
        local = f"localfilesystem:{path}"
        remove = ("forward", "--remove", local)
        try:
            self._check("forward", local, remote, timeout=_left(deadline))
            yield
        except BaseException:
            with contextlib.suppress(CommandFailed, ValueError, OSError):
                self._run(*remove, timeout=UNFORWARD_TIMEOUT)
            raise
        self._run(*remove, timeout=UNFORWARD_TIMEOUT)

    def _control(self, path: str, deadline: float) -> socket.socket:
        while _left(deadline) > 0:
            control = socket.socket(socket.AF_UNIX)
            try:
                control.settimeout(_left(deadline))
                control.connect(path)
                control.settimeout(_left(deadline))
                if control.recv(1) == b"\0":
                    return control
            except OSError:
                pass
            control.close()
            time.sleep(0.1)
        raise CommandFailed(f"{self.name}: the panel server did not answer")

    def problem(self) -> Finding | None:
        try:
            result = self._run("get-state")
        except CommandFailed as e:
            return Finding("", Reason.DEVICE_GONE, detail=str(e))
        if result.returncode == 0 and result.stdout.strip() == "device":
            return None
        if "unauthorized" in result.stdout + result.stderr:
            return Finding("", Reason.UNAUTHORIZED)
        return Finding("", Reason.DEVICE_GONE)


def connect(name: str) -> Adb | Finding:
    serial = credential.serial(name)
    if not serial:
        return Finding("", Reason.NO_SERIAL)
    adb = Adb(name, serial)
    return adb.problem() or adb


@contextlib.contextmanager
def reached(name: str) -> Generator[Adb]:
    phone = connect(name)
    if isinstance(phone, Finding):
        raise PhoneGone(name, phone)
    try:
        yield phone
    except (CommandFailed, ValueError, OSError) as e:
        problem = phone.problem()
        if problem is None:
            raise
        raise PhoneGone(name, problem) from e
