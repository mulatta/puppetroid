import json
from dataclasses import astuple, dataclass, field
from typing import Literal

from puppetroid.adapter.numbers import Home

from .store import Store

DAY_S = 86400
PER_DAY = 20

type State = Literal["sent", "placed", "failed", "unknown"]
type Reason = Literal[
    "busy", "not_connected", "no_audio_link", "not_enabled", "rejected"
]

DIAL = "id, client, client_key, number, country, state, call, reason, prefix"


@dataclass(frozen=True, slots=True)
class Dial:
    id: str
    client: str
    key: str = field(repr=False)
    number: str = field(repr=False)
    country: str | None
    state: State
    call: str | None = None
    reason: Reason | None = None
    prefix: str | None = None

    @property
    def home(self) -> Home | None:
        if self.country is None or self.prefix is None:
            return None
        return Home(self.country, self.prefix)


@dataclass(frozen=True, slots=True)
class Placed:
    id: str
    number: str = field(repr=False)
    state: State
    call: str | None
    hold: str | None = field(repr=False)
    run: int
    reason: Reason | None


class Dials:
    def __init__(self, store: Store) -> None:
        self._store = store
        self._db = store.db
        self._settled: dict[str, Dial] = {}

    def _one(self, where: str, *values: str) -> Dial | None:
        query = f"SELECT {DIAL} FROM dials WHERE {where}"
        row = self._db.execute(query, values).fetchone()
        if row is None:
            return None
        dial = Dial(*row)
        return self._settled.get(dial.id, dial)

    def keyed(self, client: str, key: str) -> Dial | None:
        return self._one("client = ? AND client_key = ?", client, key)

    def named(self, client: str, id: str) -> Dial | None:
        return self._one("client = ? AND id = ?", client, id)

    def since(self, at: float) -> int:
        failed = [dial.id for dial in self._settled.values() if dial.state == "failed"]
        (count,) = self._db.execute(
            "SELECT COUNT(*) FROM dials WHERE at > ? AND state != 'failed'"
            " AND id NOT IN (SELECT value FROM json_each(?))",
            (at, json.dumps(failed)),
        ).fetchone()
        return count

    def add(self, dial: Dial, at: float) -> None:
        row = (*astuple(dial), at)
        self._store.do(
            lambda db: db.execute(
                f"INSERT INTO dials ({DIAL}, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row,
            )
        )

    def settle(self, dial: Dial) -> None:
        self._settled[dial.id] = dial
        row = (dial.state, dial.call, dial.reason, dial.id)
        self._store.keep(
            f"that dial {dial.id} is {dial.state}",
            lambda db: db.execute(
                "UPDATE dials SET state = ?, call = ?, reason = ? WHERE id = ?", row
            ),
        )
