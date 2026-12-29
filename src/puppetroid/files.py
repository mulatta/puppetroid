import base64
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .adapter.request import PIECE, RequestError


@dataclass(eq=False)
class Arriving:
    link: object
    stream: str
    size: int = 0
    digest: Any = field(default_factory=hashlib.sha256)

    def stored(self, answer: Mapping[str, Any] | None) -> bool:
        return (
            answer is not None
            and answer.get("size") == self.size
            and answer.get("sha256") == self.digest.hexdigest()
        )


@dataclass(frozen=True)
class Ready:
    link: object
    stream: str
    size: int


@dataclass(frozen=True)
class Lost:
    link: object
    size: int


type File = Arriving | Ready | Lost


def _lost() -> RequestError:
    return RequestError("the file did not reach the phone whole", "lost")


def decoded(data: str) -> bytes:
    try:
        piece = base64.b64decode(data, validate=True)
    except ValueError:
        raise RequestError("data is not base64") from None
    if len(piece) > PIECE:
        raise RequestError(f"data is over {PIECE} bytes")
    return piece


@dataclass
class Files:
    held: dict[str, File] = field(default_factory=dict)

    def _on(self, link: object, name: str) -> File | None:
        match self.held.get(name):
            case Arriving() | Ready() as file if file.link is not link:
                return Lost(file.link, file.size)
            case file:
                return file

    def append(
        self, link: object, stream: str, name: str, data: bytes, most: int
    ) -> Arriving:
        match self._on(link, name):
            case None:
                file = Arriving(link, stream)
            case Arriving() as file:
                pass
            case Ready():
                raise RequestError("the file ended with its last piece", "ended")
            case Lost():
                raise _lost()
        kept = sum(held.size for held in self.held.values() if held.link is link)
        if kept + len(data) > most:
            raise RequestError(
                f"the files of the lease are over the {most} bytes of share.maxBytes",
                "too_large",
            )
        file.size += len(data)
        file.digest.update(data)
        self.held[name] = file
        return file

    def end(self, name: str) -> None:
        file = self.held[name]
        assert isinstance(file, Arriving)
        self.held[name] = Ready(file.link, file.stream, file.size)

    def lose(self, name: str) -> RequestError:
        file = self.held[name]
        self.held[name] = Lost(file.link, file.size)
        return _lost()

    def ready(self, link: object, name: str) -> Ready:
        match self._on(link, name):
            case None:
                raise RequestError("this lease put no file of this ID", "unknown_file")
            case Arriving():
                raise RequestError("the file has no last piece yet", "incomplete")
            case Lost():
                raise _lost()
            case Ready() as file:
                return file
