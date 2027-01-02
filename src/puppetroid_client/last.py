import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .output import note
from .services import state_path

OPEN = os.O_RDONLY | os.O_NOCTTY | os.O_CLOEXEC

type Shown = dict[str, dict[str, str]]


def remember(service: str, slot: str, name: str) -> None:
    leader = _leader(sys.stdout.fileno())
    began = None if leader is None else _began(leader)
    if leader is None or began is None:
        return
    shown = _shown(leader, began)
    shown.setdefault(service, {})[slot] = name
    path = _path(leader)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _forget_ended(path.parent)
        partial = path.with_suffix(f".{os.getpid()}")
        partial.write_text(json.dumps({"began": began, "shown": shown}))
        partial.replace(path)
    except OSError as e:
        note(f"cannot keep the name of this screen in {path}: {e.strerror}")


def last(service: str, slot: str) -> str | None:
    leader = _leader("/dev/tty")
    began = None if leader is None else _began(leader)
    if leader is None or began is None:
        return None
    return _shown(leader, began).get(service, {}).get(slot)


def _leader(terminal: int | str) -> int | None:
    try:
        opened = os.open(terminal, OPEN) if isinstance(terminal, str) else terminal
        try:
            os.tcgetpgrp(opened)
        finally:
            if opened != terminal:
                os.close(opened)
    except OSError:
        return None
    return os.getsid(0)


def _began(process: int) -> str | None:
    with contextlib.suppress(OSError):
        stat = Path(f"/proc/{process}/stat").read_text()
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return f"{boot} {stat.rpartition(')')[2].split()[19]}"
    with contextlib.suppress(OSError):
        asked = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(process)],
            check=False,
            capture_output=True,
            text=True,
            env=os.environ | {"LC_ALL": "C", "TZ": "UTC"},
        )
        return asked.stdout.strip() or None
    return None


def _shown(leader: int, began: str) -> Shown:
    try:
        kept: dict[str, Any] = json.loads(_path(leader).read_text())
        return kept["shown"] if kept["began"] == began else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _path(leader: int) -> Path:
    return state_path() / "terminals" / f"{leader}.json"


def _forget_ended(directory: Path) -> None:
    for path in directory.glob("*.json"):
        try:
            os.kill(int(path.stem), 0)
        except ProcessLookupError:
            path.unlink(missing_ok=True)
        except (PermissionError, ValueError):
            pass
