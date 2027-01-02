import json
import logging
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

NAME = "rings.json"

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Noted:
    id: str
    number: str | None = field(repr=False)
    time: int
    told: bool = False


class Note:
    def __init__(self, folder: Path | None) -> None:
        self._path = None if folder is None else folder / NAME
        self._rings: list[Noted] = []

    def read(self) -> list[Noted]:
        if self._path is None:
            return []
        try:
            self._rings = [Noted(**one) for one in json.loads(self._path.read_text())]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as failure:
            log.error("cannot read the noted rings: %s", type(failure).__name__)
        return list(self._rings)

    def write(self, rings: Iterable[Noted]) -> None:
        rings = list(rings)
        if self._path is None or rings == self._rings:
            return
        new = self._path.with_suffix(".new")
        try:
            file = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with open(file, "w") as opened:
                json.dump([asdict(one) for one in rings], opened)
            new.replace(self._path)
        except OSError as failure:
            log.error("cannot note the rings: %s", type(failure).__name__)
        else:
            self._rings = rings
