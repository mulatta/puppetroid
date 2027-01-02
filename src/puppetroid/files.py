import base64
import hashlib
from collections.abc import Container, Mapping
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
    stream: str
    size: int


type File = Arriving | Ready | Lost


def lost() -> RequestError:
    return RequestError("the file did not reach the phone whole", "lost")


def decoded(data: str) -> bytes:
    try:
        piece = base64.b64decode(data, validate=True)
    except ValueError:
        raise RequestError("data is not base64") from None
    if len(piece) > PIECE:
        raise RequestError(f"data is over {PIECE} bytes")
    return piece


@dataclass(eq=False)
class Files:
    adapter: str
    device: str
    held: dict[str, File] = field(default_factory=dict)

    def on_link(self, link: object, id: str) -> File | None:
        match self.held.get(id):
            case Arriving() | Ready() as file if file.link is not link:
                return Lost(file.link, file.stream, file.size)
            case file:
                return file

    def all_on(self, link: object) -> list[File]:
        return [file for file in self.held.values() if file.link is link]

    def append(self, link: object, stream: str, id: str, data: bytes) -> Arriving:
        match self.on_link(link, id):
            case None:
                file = Arriving(link, stream)
            case Arriving() as file:
                pass
            case Ready():
                raise RequestError("the file ended with its last piece", "ended")
            case Lost():
                raise lost()
        file.size += len(data)
        file.digest.update(data)
        self.held[id] = file
        return file

    def end(self, id: str, file: Arriving) -> None:
        if self.held.get(id) is not file:
            raise lost()
        self.held[id] = Ready(file.link, file.stream, file.size)

    def lose(self, id: str, file: Arriving) -> RequestError:
        if self.held.get(id) is file:
            self.held[id] = Lost(file.link, file.stream, file.size)
        return lost()

    def withdraw(self, streams: Container[str]) -> None:
        for id, file in self.held.items():
            if file.stream in streams:
                self.held[id] = Lost(file.link, file.stream, file.size)

    def lose_all(self) -> None:
        self.held = {
            id: Lost(None, file.stream, file.size) for id, file in self.held.items()
        }


@dataclass
class Shelf:
    kept: set[Files] = field(default_factory=set)

    def _of(self, adapter: str) -> list[Files]:
        return [files for files in self.kept if files.adapter == adapter]

    def admit(
        self, files: Files, link: object, id: str, data: bytes, most: int
    ) -> None:
        of_adapter = self._of(files.adapter)
        if any(id in other.held for other in of_adapter if other is not files):
            raise RequestError("another connection put a file of this ID", "taken")
        kept = sum(file.size for each in of_adapter for file in each.all_on(link))
        if kept + len(data) > most:
            raise RequestError(
                f"the files of the adapter are over the {most} bytes of share.maxBytes",
                "too_large",
            )
        self.kept.add(files)

    def ready(self, adapter: str, link: object, id: str) -> Ready:
        for files in self._of(adapter):
            match files.on_link(link, id):
                case Arriving():
                    raise RequestError("the file has no last piece yet", "incomplete")
                case Lost():
                    raise lost()
                case Ready() as file:
                    return file
        raise RequestError("the adapter put no file of this ID", "unknown_file")
