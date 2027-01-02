import contextlib
import os
import secrets
import shlex
import signal
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from . import audit, credential
from .cut import ACTION, NotRun, until_cut
from .model import Finding, Reason
from .reconcile import USER, CommandFailed

TIMEOUT = 60
INSTALL_TIMEOUT = 300
# scrcpy's own client gives this server 10 s to answer.
PANEL_TIMEOUT = 20
UNFORWARD_TIMEOUT = 5
# adbd stops a command within 2 s after its client dies.
GRACE = 2
CUT_GRACE = 0.5
LEFT = "PUPPETROID_SHELL"
# A shell command outlives its adb client, and so does what it put in the background.
STOP_SHELLS = f"""for n in 1 2 3 4 5; do
pids=$(grep -lszE '^(export )?{LEFT}=' /proc/[0-9]*/environ /proc/[0-9]*/cmdline | cut -d/ -f3)
[ -z "$pids" ] && exit 0
kill -9 $pids
sleep 0.1
done
exit 1"""
PANEL_JAR = "/data/local/tmp/puppetroid-panel.jar"
SET_DISPLAY_POWER = 10


class TimedOut(CommandFailed):
    pass


class CutOff(TimedOut):
    pass


class PhoneGone(CommandFailed):
    def __init__(self, name: str, finding: Finding):
        super().__init__(f"{name}: {finding.reason}")
        self.finding = finding


def run(
    argv: Sequence[str], *, input: str | None, timeout: float, grace: float
) -> subprocess.CompletedProcess[str]:
    with until_cut():
        process = subprocess.Popen(
            argv,
            stdin=None if input is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    with process:
        try:
            with until_cut(threading.Timer(grace, process.kill).start):
                printed, errors = process.communicate(input, timeout)
        except NotRun:
            process.kill()
            printed, errors = process.communicate()
        except BaseException:
            process.kill()
            raise
    return subprocess.CompletedProcess(argv, process.returncode, printed, errors)


def _was_killed(result: subprocess.CompletedProcess[str]) -> bool:
    action = ACTION.get()
    if action is None or not action.cut or result.returncode != -signal.SIGKILL:
        return False
    action.may_go_on = True
    return True


def _left(deadline: float) -> float:
    return max(deadline - time.monotonic(), 0)


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


@dataclass(frozen=True)
class Adb:
    name: str
    serial: str

    def _run(
        self,
        entry: str,
        args: Sequence[str],
        shown: Sequence[str] | None = None,
        timeout: float | None = None,
        stdin: str | None = None,
        grace: float = CUT_GRACE,
    ) -> subprocess.CompletedProcess[str]:
        shown = args if shown is None else shown
        started = time.monotonic()
        try:
            result = run(
                ["adb", "-s", self.serial, *args],
                input=stdin,
                timeout=TIMEOUT if timeout is None else timeout,
                grace=grace,
            )
        except subprocess.TimeoutExpired:
            audit.ran(self.name, entry, shown, "timed out", _ms(started))
            time.sleep(GRACE)
            raise TimedOut(f"{self.name}: adb {args[0]} timed out") from None
        except NotRun:
            raise
        except BaseException as e:
            audit.ran(
                self.name, entry, shown, f"error: {type(e).__name__}", _ms(started)
            )
            raise
        if _was_killed(result):
            audit.ran(self.name, entry, shown, "cut off", _ms(started))
            raise CutOff(f"{self.name}: adb {args[0]} was cut off")
        audit.ran(self.name, entry, shown, result.returncode, _ms(started))
        return result

    def _check(
        self,
        entry: str,
        args: Sequence[str],
        shown: Sequence[str] | None = None,
        timeout: float | None = None,
        stdin: str | None = None,
    ) -> str:
        result = self._run(entry, args, shown, timeout, stdin)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise CommandFailed(message.replace(self.serial, self.name))
        return result.stdout

    def _start(
        self, entry: str, command: str, output: IO[bytes] | int
    ) -> subprocess.Popen[bytes]:
        argv = ("shell", command)
        started = time.monotonic()
        try:
            with until_cut():
                process = subprocess.Popen(
                    ["adb", "-s", self.serial, *argv],
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                )
        except NotRun:
            raise
        except BaseException as e:
            audit.ran(
                self.name, entry, argv, f"error: {type(e).__name__}", _ms(started)
            )
            raise
        audit.ran(self.name, entry, argv, "started", _ms(started))
        return process

    def shell(self, *args: str) -> str:
        return self._check("shell", ("shell", shlex.join(args)), ("shell", *args))

    def run_shell(
        self, argv: Sequence[str], stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        command = shlex.join(argv)
        marked = f"export {LEFT}=1; {command}"
        shown = ("shell", command)
        return self._run("run_shell", ("shell", marked), shown, stdin=stdin, grace=0)

    def stop_shells(self) -> bool:
        return self._run("stop_shells", ("shell", STOP_SHELLS)).returncode == 0

    def shell_stdin(self, *args: str) -> str:
        return self._check(
            "shell_stdin", ("shell",), ("shell", *args), stdin=shlex.join(args) + "\n"
        )

    def install(self, apk: Path) -> None:
        self._check(
            "install",
            ("install", "-r", "--user", USER, str(apk)),
            timeout=INSTALL_TIMEOUT,
        )

    def wait_booted(self) -> None:
        self._check(
            "wait_booted",
            (
                "shell",
                'until [ "$(getprop sys.boot_completed)" = 1 ]; do sleep 1; done',
            ),
            timeout=INSTALL_TIMEOUT,
        )

    def reverse(self, remote: str, local: str) -> None:
        self._check("reverse", ("reverse", remote, local))

    def unreverse(self, remote: str) -> None:
        self._run(
            "unreverse", ("reverse", "--remove", remote), timeout=UNFORWARD_TIMEOUT
        )

    def push(self, local: str, remote: str) -> None:
        self._check("push", ("push", local, remote))

    def forward(self, path: str, remote: str) -> None:
        self._check("forward", ("forward", f"localfilesystem:{path}", remote))

    def unforward(self, path: str) -> None:
        self._run(
            "unforward",
            ("forward", "--remove", f"localfilesystem:{path}"),
            timeout=UNFORWARD_TIMEOUT,
        )

    def spawn(self, command: str, output: IO[bytes]) -> subprocess.Popen[bytes]:
        return self._start("spawn", command, output)

    def set_panel(self, on: bool) -> None:
        jar = os.environ.get("PUPPETROID_SCRCPY_SERVER")
        version = os.environ.get("PUPPETROID_SCRCPY_VERSION")
        if not jar or not version:
            raise CommandFailed("PUPPETROID_SCRCPY_SERVER and _VERSION are not set")
        deadline = time.monotonic() + PANEL_TIMEOUT
        self._check("set_panel", ("push", jar, PANEL_JAR), timeout=_left(deadline))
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
            server = self._start("set_panel", command, subprocess.DEVNULL)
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
            self._check(
                "set_panel", ("forward", local, remote), timeout=_left(deadline)
            )
            yield
        except BaseException:
            with contextlib.suppress(CommandFailed, ValueError, OSError):
                self._run("set_panel", remove, timeout=UNFORWARD_TIMEOUT)
            raise
        self._run("set_panel", remove, timeout=UNFORWARD_TIMEOUT)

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
            result = self._run("problem", ("get-state",))
        except NotRun:
            raise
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


def stop_shells(name: str) -> bool:
    with reached(name) as phone:
        return phone.stop_shells()
