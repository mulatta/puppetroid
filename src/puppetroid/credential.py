import os
from collections.abc import Mapping
from pathlib import Path


def read(name: str, environ: Mapping[str, str] = os.environ) -> str | None:
    directory = environ.get("CREDENTIALS_DIRECTORY")
    if directory is None:
        return None
    try:
        value = Path(directory, name).read_text().rstrip("\n")
    except FileNotFoundError:
        return None
    return value or None


def serial(device: str) -> str | None:
    return read(f"serial-{device}")
