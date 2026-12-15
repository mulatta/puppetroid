import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .model import Finding, Reason
from .reconcile import USER, CommandFailed

TIMEOUT = 60
INSTALL_TIMEOUT = 300


@dataclass(frozen=True)
class Adb:
    name: str
    serial: str

    def _run(
        self, *args: str, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["adb", "-s", self.serial, *args],
                check=False,
                capture_output=True,
                text=True,
                timeout=TIMEOUT if timeout is None else timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise CommandFailed(f"{self.name}: adb {args[0]} timed out") from e

    def _check(self, *args: str, timeout: float | None = None) -> str:
        result = self._run(*args, timeout=timeout)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise CommandFailed(message.replace(self.serial, self.name))
        return result.stdout

    def shell(self, *args: str) -> str:
        return self._check("shell", shlex.join(args))

    def install(self, apk: Path) -> None:
        self._check("install", "-r", "--user", USER, str(apk), timeout=INSTALL_TIMEOUT)

    def wait_booted(self) -> None:
        self._check(
            "shell",
            'until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 1; done',
            timeout=INSTALL_TIMEOUT,
        )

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
