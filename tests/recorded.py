import contextlib
import json
import socket
import tempfile
import unittest
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

from puppetroid.audit import SCOPE, Audit, Journal, Ledger, Scope

KEY = b"a test host secret"


class Recorded:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.audit = Audit(KEY, [self.sink])

    def sink(self, line: str, time: float) -> None:
        self.lines.append(line)

    def records(self, kind: str | None = None) -> list[dict[str, Any]]:
        records = [json.loads(line) for line in self.lines]
        return [r for r in records if kind is None or r["kind"] == kind]

    @contextlib.contextmanager
    def under(self, parent: int | None = None) -> Generator[None]:
        token = SCOPE.set(Scope(self.audit, parent))
        try:
            yield
        finally:
            SCOPE.reset(token)

    def to_real_sinks(self, case: unittest.TestCase) -> Callable[[], bytes]:
        directory = Path(case.enterContext(tempfile.TemporaryDirectory()))
        ledger = Ledger(directory / "audit")
        case.addCleanup(ledger.close)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        case.addCleanup(listener.close)
        listener.bind(str(directory / "journal"))
        listener.setblocking(False)
        journal = Journal(directory / "journal")
        case.addCleanup(journal.close)
        self.audit.sinks = [ledger.append, journal.send, self.sink]
        self.audit.directory = directory / "audit"
        received: list[bytes] = []

        def written() -> bytes:
            while True:
                try:
                    received.append(listener.recv(1 << 20))
                except BlockingIOError:
                    break
            files = b"".join(p.read_bytes() for p in (directory / "audit").iterdir())
            return files + b"".join(received)

        return written
