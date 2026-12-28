from dataclasses import astuple, dataclass
from typing import Literal

from .store import Store

type Began = Literal["answer", "take", "dial"]
type Direction = Literal["incoming", "outgoing"]

ROW = "call, client, direction, began, started, ended, why, samples_in, samples_out"


@dataclass(frozen=True, slots=True)
class Past:
    call: str
    client: str
    direction: Direction
    began: Began
    started: float
    ended: float
    why: str
    samples_in: int
    samples_out: int


class Holds:
    def __init__(self, store: Store) -> None:
        self._store = store

    def add(self, past: Past) -> None:
        row = astuple(past)
        self._store.keep(
            f"who held call {past.call}",
            lambda db: db.execute(
                f"INSERT INTO holds ({ROW}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row
            ),
        )

    def find(
        self,
        client: str | None = None,
        since: float | None = None,
        until: float | None = None,
    ) -> list[Past]:
        rows = self._store.db.execute(
            f"SELECT {ROW} FROM holds WHERE (:client IS NULL OR client = :client)"
            " AND (:since IS NULL OR started >= :since)"
            " AND (:until IS NULL OR started < :until) ORDER BY started, id",
            {"client": client, "since": since, "until": until},
        )
        return [Past(*row) for row in rows]
