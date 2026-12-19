import os
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 100 * 1024 * 1024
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

    def write(self, sha256: str, data: bytes) -> None:
        self.directory.mkdir(exist_ok=True)
        partial = self.directory / f"{sha256}.partial"
        with partial.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(partial, self.directory / sha256)
        held = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(held)
        finally:
            os.close(held)

    def open(self, sha256: str) -> BinaryIO:
        return (self.directory / sha256).open("rb")

    def remove(self, sha256s: Iterable[str]) -> None:
        for sha256 in sha256s:
            (self.directory / sha256).unlink(missing_ok=True)

    def keep_only(self, sha256s: Collection[str]) -> None:
        if not self.directory.exists():
            return
        for path in self.directory.iterdir():
            if path.name not in sha256s:
                path.unlink()
