import asyncio
import contextlib
from collections.abc import Generator
from pathlib import Path
from typing import Any

from .adapter import MAX_LINE, Connection, Refused
from .adapter.screen import Device, Failed, Unsupported

__all__ = ["Device", "Failed", "Unsupported", "leased"]


async def _open(path: Path, protocol: int) -> Connection:
    try:
        reader, writer = await asyncio.open_unix_connection(path, limit=MAX_LINE)
    except (FileNotFoundError, ConnectionRefusedError) as e:
        raise OSError(f"the owner is not running at {path}: {e.strerror}") from None
    return Connection(reader, writer, protocol)


@contextlib.contextmanager
def leased(
    path: Path, protocol: int, device: str | None, script: str, timeout: int | None
) -> Generator[Device]:
    named: dict[str, Any] = {} if device is None else {"device": device}
    if timeout is not None:
        named["timeout"] = timeout
    with asyncio.Runner() as runner:
        connection = runner.run(_open(path, protocol))
        try:
            opened = runner.run(connection.call("lease.open", script=script, **named))
            ref = f"run:{opened['record']}"

            def call(op: str, **args: Any) -> Any:
                return runner.run(connection.call(op, ref=ref, **args))

            try:
                yield Device(call)
            finally:
                with contextlib.suppress(Refused, ConnectionError):
                    call("lease.close")
        finally:
            runner.run(connection.close())
