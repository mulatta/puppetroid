import re
import sqlite3
from enum import Enum
from pathlib import Path

COUNTRY = re.compile(r"\+[1-9][0-9]{0,3}")
INTERNATIONAL = re.compile(r"\+[1-9][0-9]{6,14}")
NATIONAL = re.compile(r"0[1-9][0-9]{5,13}")
# From libphonenumber 9.0.37: national prefix 0, and no number starts with 01 to 09.
PREFIX_0 = (
    "20|27|3[1-3]|4[013469]|5[134578]|6[0-46]|8[1246]|9[0-58]|21[1-38]|23[1-4]|24[39]"
    "|25[12456]|26[0-5]|291|35[3589]|37[0347]|38[0-35-79]|42[13]|508|59[013-68]|686"
    "|85[056]|88[06]|96[1-467]|97[01267]|99[4-6]"
)
PREFIXED = re.compile(rf"\+(?:{PREFIX_0})0[1-9][0-9]*")
START = re.compile(r"\+[1-9][0-9]{0,14}")
START_0 = re.compile(rf"\+(?:{PREFIX_0})0[0-9]*")
LOCAL = re.compile(r"[1-9][0-9]{2,14}")
SEPARATORS = str.maketrans("", "", " -.()")


def written(number: str) -> str:
    plain = number.translate(SEPARATORS)
    if PREFIXED.fullmatch(plain):
        raise ValueError(
            "leave out the 0 after the country code, such as +82 10 0000 0001"
            " for +82 010 0000 0001"
        )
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
    if country is not None and NATIONAL.fullmatch(plain):
        plain = country + plain[1:]
    if INTERNATIONAL.fullmatch(plain) or LOCAL.fullmatch(plain):
        return plain
    return None


def start(value: str) -> str:
    if START_0.fullmatch(value):
        raise ValueError(
            "leave out the 0 after the country code, such as +8260 for +82060"
        )
    if not START.fullmatch(value):
        raise ValueError(
            "write a + and the first digits of the numbers with their country code,"
            " such as +8260"
        )
    return value


class Standing(Enum):
    LISTED = "listed"
    BLOCKED = "blocked"


class Numbers:
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path, autocommit=True)
        self._db.execute("BEGIN IMMEDIATE")
        tables = self._db.execute("SELECT name FROM sqlite_master").fetchall()
        if ("numbers",) not in tables:
            self._db.execute(
                "CREATE TABLE numbers (number TEXT PRIMARY KEY, standing TEXT NOT NULL)"
            )
        if ("allowed",) in tables:
            self._db.execute(
                "INSERT OR IGNORE INTO numbers SELECT number, ? FROM allowed",
                (Standing.LISTED.value,),
            )
            self._db.execute("DROP TABLE allowed")
        self._db.execute("COMMIT")

    def allow(self, number: str) -> None:
        self._put(number, Standing.LISTED)

    def deny(self, number: str) -> bool:
        return self._take(number, Standing.LISTED)

    def block(self, number: str) -> None:
        self._put(number, Standing.BLOCKED)

    def unblock(self, number: str) -> bool:
        return self._take(number, Standing.BLOCKED)

    def _put(self, number: str, standing: Standing) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO numbers VALUES (?, ?)", (number, standing.value)
        )

    def _take(self, number: str, standing: Standing) -> bool:
        gone = self._db.execute(
            "DELETE FROM numbers WHERE number = ? AND standing = ?",
            (number, standing.value),
        )
        return gone.rowcount > 0

    def standing(self, number: str | None) -> Standing | None:
        row = self._db.execute(
            "SELECT standing FROM numbers WHERE number = ?", (number,)
        ).fetchone()
        return None if row is None else Standing(row[0])

    def numbers(self, standing: Standing) -> list[str]:
        rows = self._db.execute(
            "SELECT number FROM numbers WHERE standing = ? ORDER BY number",
            (standing.value,),
        )
        return [number for (number,) in rows]

    def close(self) -> None:
        self._db.close()
