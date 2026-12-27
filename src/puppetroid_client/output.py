import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from io import TextIOWrapper
from typing import TextIO


def open_streams() -> None:
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, os.fdopen(_nowhere(), "w"))
        stream = getattr(sys, name)
        assert isinstance(stream, TextIOWrapper)
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")


@contextmanager
def read_or_not(stream: TextIO) -> Generator[None]:
    try:
        yield
        stream.flush()
    except OSError:
        discard(stream)


def discard(stream: TextIO) -> None:
    os.dup2(_nowhere(), stream.fileno())


def note(text: str) -> None:
    with read_or_not(sys.stderr):
        print(text, file=sys.stderr)


def _nowhere() -> int:
    return os.open(os.devnull, os.O_WRONLY)
