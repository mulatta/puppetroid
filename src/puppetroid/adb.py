import os
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .model import Finding, Reason
from .reconcile import USER, CommandFailed

TIMEOUT = 60
INSTALL_TIMEOUT = 300
PANEL_JAR = "/data/local/tmp/puppetroid-panel.jar"
SET_DISPLAY_POWER = 10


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
            raise CommandFailed(f"{self.name}: adb {args[0]} timed out") from e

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

    def set_panel(self, on: bool) -> None:
        jar = os.environ.get("PUPPETROID_SCRCPY_SERVER")
        version = os.environ.get("PUPPETROID_SCRCPY_VERSION")
        if not jar or not version:
            raise CommandFailed("PUPPETROID_SCRCPY_SERVER and _VERSION are not set")
        self._check("push", jar, PANEL_JAR)
        scid = f"{secrets.randbelow(1 << 31):08x}"
        server = subprocess.Popen(
            [
                "adb",
                "-s",
                self.serial,
                "shell",
                shlex.join(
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
                ),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with tempfile.TemporaryDirectory() as directory:
            local = f"localfilesystem:{directory}/panel.sock"
            try:
                self._check("forward", local, f"localabstract:scrcpy_{scid}")
                with self._control(f"{directory}/panel.sock") as control:
                    control.sendall(bytes([SET_DISPLAY_POWER, on]))
                server.wait(timeout=TIMEOUT)
            except subprocess.TimeoutExpired as e:
                raise CommandFailed(
                    f"{self.name}: the panel server did not exit"
                ) from e
            finally:
                if server.poll() is None:
                    server.kill()
                    server.wait()
                self._run("forward", "--remove", local)

    def _control(self, path: str) -> socket.socket:
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            control = socket.socket(socket.AF_UNIX)
            try:
                control.connect(path)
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
    serial = os.environ.get(f"PUPPETROID_SERIAL_{name.upper()}", "")
    if not serial:
        return Finding("", Reason.NO_SERIAL)
    adb = Adb(name, serial)
    return adb.problem() or adb
