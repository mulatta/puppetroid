import contextlib
import os
import sys
import threading


class Stderr:
    def __init__(self, fd: int = 2) -> None:
        self.fd = fd
        self.lock = threading.Lock()

    def write(self, line: str) -> None:
        data = line.encode(errors="backslashreplace")
        with self.lock, contextlib.suppress(OSError):
            self._send(data)

    def _send(self, data: bytes) -> int:
        sent = 0
        while sent < len(data):
            sent += os.write(self.fd, data[sent:])
        return sent


STDERR = Stderr()


def log(message: str) -> None:
    if sys.stderr is sys.__stderr__:
        STDERR.write(message + "\n")
    else:
        with contextlib.suppress(OSError):
            print(message, file=sys.stderr, flush=True)
