import hashlib
import os
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 100 * 1024 * 1024
MAX_SENT = 100 * 1024 * 1024
SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def picture_type(data: bytes) -> str | None:
    for signature, mime in SIGNATURES:
        if data.startswith(signature):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True, slots=True)
class Files:
    directory: Path

    def write(self, name: str, pieces: Iterable[bytes]) -> str:
        if not self.directory.exists():
            self.directory.mkdir(exist_ok=True)
            _sync(self.directory.parent)
        digest = hashlib.sha256()
        partial = self.directory / f"{name}.partial"
        try:
            with partial.open("wb") as file:
                for piece in pieces:
                    digest.update(piece)
                    file.write(piece)
                file.flush()
                os.fsync(file.fileno())
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        os.replace(partial, self.directory / name)
        _sync(self.directory)
        return digest.hexdigest()

    def open(self, name: str) -> BinaryIO:
        return (self.directory / name).open("rb")

    def names(self) -> list[str]:
        if not self.directory.exists():
            return []
        return [path.name for path in self.directory.iterdir()]

    def remove(self, names: Iterable[str]) -> None:
        for name in names:
            (self.directory / name).unlink(missing_ok=True)

    def keep_only(self, names: Collection[str]) -> None:
        self.remove(set(self.names()).difference(names))


def _sync(directory: Path) -> None:
    held = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(held)
    finally:
        os.close(held)
