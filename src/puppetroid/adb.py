import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .model import Finding, Reason
from .reconcile import USER, CommandFailed


@dataclass(frozen=True)
class Adb:
    name: str
    serial: str

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["adb", "-s", self.serial, *args],
            check=False,
            capture_output=True,
            text=True,
        )

    def _check(self, *args: str) -> str:
        result = self._run(*args)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise CommandFailed(message.replace(self.serial, self.name))
        return result.stdout

    def shell(self, *args: str) -> str:
        return self._check("shell", shlex.join(args))

    def install(self, apk: Path) -> None:
        self._check("install", "-r", "--user", USER, str(apk))

    def problem(self) -> Finding | None:
        result = self._run("get-state")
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
