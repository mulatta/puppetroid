import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from .failure import Failure


def check_place(to: Path, force: bool) -> None:
    if to.exists() and not to.is_file():
        raise Failure(f"{to} is not a file. Name the file to write")
    if not force and os.path.lexists(to):
        raise _exists(to)


def save(pieces: Iterable[bytes], size: int, to: Path, force: bool) -> None:
    try:
        handle, name = tempfile.mkstemp(".partial", ".puppetroid-", to.parent)
    except OSError as e:
        raise _unwritten(to, e) from None
    partial = Path(name)
    try:
        written = 0
        with open(handle, "wb") as file:
            for piece in pieces:
                written += file.write(piece)
            file.flush()
            os.fsync(file.fileno())
        if written != size:
            raise Failure("the download was cut, so no file was written. Try again")
        if force:
            os.replace(partial, to)
        else:
            _add(partial, to)
    except FileExistsError:
        raise _exists(to) from None
    except OSError as e:
        raise _unwritten(to, e) from None
    finally:
        partial.unlink(missing_ok=True)


def _add(partial: Path, to: Path) -> None:
    try:
        os.link(partial, to)
    except FileExistsError:
        raise
    except OSError as e:
        raise Failure(
            f"cannot write {to} without the risk of replacing another file:"
            f" {e.strerror}. If no file there matters, use --force"
        ) from None


def _exists(to: Path) -> Failure:
    return Failure(f"{to} exists. Name another file, or replace it with --force")


def _unwritten(to: Path, error: OSError) -> Failure:
    return Failure(f"cannot write {to}: {error.strerror}")
