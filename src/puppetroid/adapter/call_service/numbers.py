import re
import sqlite3
from pathlib import Path

COUNTRY = re.compile(r"\+[1-9][0-9]{0,3}")
INTERNATIONAL = re.compile(r"\+[1-9][0-9]{6,14}")
NATIONAL = re.compile(r"0[1-9][0-9]{5,13}")
LOCAL = re.compile(r"[1-9][0-9]{2,14}")
SEPARATORS = str.maketrans("", "", " -.()")


def written(number: str) -> str:
    plain = number.translate(SEPARATORS)
    if INTERNATIONAL.fullmatch(plain) or LOCAL.fullmatch(plain):
        return plain
    if NATIONAL.fullmatch(plain):
        raise ValueError(
            "write the number with its country code, such as +82 10 0000 0001"
            " for 010 0000 0001"
        )
    raise ValueError("that is no phone number")


def shown(number: str | None, country: str | None) -> str | None:
    if number is None:
        return None
    plain = number.translate(SEPARATORS)
    if INTERNATIONAL.fullmatch(plain) or LOCAL.fullmatch(plain):
        return plain
    if country is not None and NATIONAL.fullmatch(plain):
        return country + plain[1:]
    return None


class Allowed:
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path, autocommit=True)
        self._db.execute("CREATE TABLE IF NOT EXISTS allowed (number TEXT PRIMARY KEY)")

    def allow(self, number: str) -> None:
        self._db.execute("INSERT OR IGNORE INTO allowed VALUES (?)", (number,))

    def deny(self, number: str) -> bool:
        gone = self._db.execute("DELETE FROM allowed WHERE number = ?", (number,))
        return gone.rowcount > 0

    def __contains__(self, number: object) -> bool:
        found = self._db.execute("SELECT 1 FROM allowed WHERE number = ?", (number,))
        return found.fetchone() is not None

    def numbers(self) -> list[str]:
        rows = self._db.execute("SELECT number FROM allowed ORDER BY number")
        return [number for (number,) in rows]

    def close(self) -> None:
        self._db.close()
