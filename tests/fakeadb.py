import shlex
import subprocess
from typing import Any

from fakephone import FakePhone

from puppetroid.reconcile import CommandFailed


class FakeAdb:
    def __init__(self, phone: FakePhone | None = None):
        self.phone = phone
        self.ran: list[list[str]] = []

    def __call__(
        self, argv: list[str], *, input: str | None = None, **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        args = argv[3:]
        self.ran.append(args)
        if args == ["get-state"]:
            return subprocess.CompletedProcess(argv, 0, "device\n", "")
        if args[0] != "shell" or self.phone is None:
            return subprocess.CompletedProcess(argv, 0, "", "")
        try:
            if len(args) == 1:
                printed = self.phone.shell_stdin(*shlex.split(input or ""))
            else:
                printed = self.phone.shell(*shlex.split(args[1]))
        except CommandFailed as e:
            return subprocess.CompletedProcess(argv, 1, "", str(e))
        return subprocess.CompletedProcess(argv, 0, printed, "")
