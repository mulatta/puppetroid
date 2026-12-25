import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DAY_S = 86400
PER_DAY = 20

type State = Literal["sent", "placed", "failed", "unknown"]
type Reason = Literal[
    "busy", "not_connected", "no_audio_link", "not_enabled", "rejected"
]

DIAL = "SELECT id, client, client_key, number, state, call, reason FROM dials"


@dataclass(frozen=True, slots=True)
class Dial:
    id: str
    client: str
    key: str
    number: str
    state: State
    call: str | None = None
    reason: Reason | None = None


class Dials:
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path, autocommit=True)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS dials ("
            "id TEXT PRIMARY KEY, client TEXT NOT NULL, client_key TEXT NOT NULL,"
            " number TEXT NOT NULL, state TEXT NOT NULL, call TEXT, reason TEXT,"
            " at REAL NOT NULL, UNIQUE (client, client_key))"
        )
        self._db.execute("UPDATE dials SET state = 'unknown' WHERE state = 'sent'")

    def _one(self, where: str, *values: str) -> Dial | None:
        row = self._db.execute(f"{DIAL} WHERE {where}", values).fetchone()
        return None if row is None else Dial(*row)

    def keyed(self, client: str, key: str) -> Dial | None:
        return self._one("client = ? AND client_key = ?", client, key)

    def named(self, client: str, id: str) -> Dial | None:
        return self._one("client = ? AND id = ?", client, id)

    def since(self, at: float) -> int:
        (count,) = self._db.execute(
            "SELECT COUNT(*) FROM dials WHERE at > ? AND state != 'failed'", (at,)
        ).fetchone()
        return count

    def add(self, dial: Dial, at: float) -> None:
        self._db.execute(
            "INSERT INTO dials VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                dial.id,
                dial.client,
                dial.key,
                dial.number,
                dial.state,
                dial.call,
                dial.reason,
                at,
            ),
        )

    def settle(self, dial: Dial) -> None:
        self._db.execute(
            "UPDATE dials SET state = ?, call = ?, reason = ? WHERE id = ?",
            (dial.state, dial.call, dial.reason, dial.id),
        )

    def close(self) -> None:
        self._db.close()
