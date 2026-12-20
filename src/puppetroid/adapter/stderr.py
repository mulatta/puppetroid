import contextlib
import errno
import os
import stat
import sys
import threading

DROPPED = "{} log line(s) were dropped, since stderr had no room for them\n"


class Stderr:
    def __init__(self, fd: int = 2) -> None:
        self.fd = fd
        self.dropped = 0
        self.rest = b""
        self.stream = False
        self.lock = threading.Lock()
        with contextlib.suppress(OSError):
            mode = os.fstat(fd).st_mode
            self.stream = stat.S_ISSOCK(mode) or stat.S_ISFIFO(mode)

    def write(self, line: str) -> None:
        data = line.encode(errors="backslashreplace")
        with self.lock, contextlib.suppress(OSError):
            if self.rest:
                self.rest = self.rest[self._send(self.rest) :]
            if self.rest:
                self.dropped += 1
                return
            if self.dropped:
                data = DROPPED.format(self.dropped).encode() + data
            sent = self._send(data)
            if sent:
                self.dropped, self.rest = 0, data[sent:]
            else:
                self.dropped += 1

    def _send(self, data: bytes) -> int:
        if hasattr(os, "RWF_NOWAIT") and self.stream:
            try:
                return os.pwritev(self.fd, [data], -1, os.RWF_NOWAIT)
            except BlockingIOError:
                return 0
            except OSError as e:
                if e.errno != errno.EOPNOTSUPP:
                    raise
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
