import re
from dataclasses import dataclass
from enum import Enum

from .store import Store

COUNTRY = re.compile(r"\+[1-9][0-9]{0,3}")
INTERNATIONAL = re.compile(r"\+[1-9][0-9]{6,14}")
NATIONAL = re.compile(r"0[1-9][0-9]{5,13}")
SIGNIFICANT = re.compile(r"[1-9][0-9]{5,13}")
PREFIX = re.compile(r"[0-9]{0,3}")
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


@dataclass(frozen=True, slots=True)
class Home:
    country: str
    prefix: str

    @classmethod
    def of(cls, country: str, prefix: str | None = None) -> "Home":
        if prefix is None:
            prefix = "0" if re.fullmatch(PREFIX_0, country[1:]) else ""
        return cls(country, prefix)


def _tabled(plain: str, home: Home | None) -> bool:
    return home is None or home.prefix == "0" or not plain.startswith(home.country)


def prefixed(plain: str, home: Home | None = None) -> bool:
    return PREFIXED.fullmatch(plain) is not None and _tabled(plain, home)


def shown(number: str | None, home: Home | None) -> str | None:
    if number is None:
        return None
    plain = number.translate(SEPARATORS)
    if home is not None and home.prefix and plain.startswith(home.prefix):
        rest = plain.removeprefix(home.prefix)
        if SIGNIFICANT.fullmatch(rest):
            plain = home.country + rest
    if INTERNATIONAL.fullmatch(plain) or LOCAL.fullmatch(plain):
        return plain
    return None


def written(number: str, home: Home | None = None) -> str:
    plain = shown(number, home)
    if plain is None:
        if NATIONAL.fullmatch(number.translate(SEPARATORS)):
            raise ValueError(
                "write the number with its country code, such as +82 10 0000 0001"
                " for 010 0000 0001"
            )
        raise ValueError("that is no phone number")
    if prefixed(plain, home):
        raise ValueError(
            "leave out the 0 after the country code, such as +82 10 0000 0001"
            " for +82 010 0000 0001"
        )
    return plain


def start(value: str, home: Home | None = None) -> str:
    if START_0.fullmatch(value) and _tabled(value, home):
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
    def __init__(self, store: Store) -> None:
        self._db = store.db

    def keep_home(self, home: Home | None) -> None:
        kept = (None, "") if home is None else (home.country, home.prefix)
        self._db.execute("UPDATE service SET country = ?, prefix = ?", kept)

    def read(self, number: str, taken_off: Standing | None = None) -> str:
        shown = number.translate(SEPARATORS)
        if taken_off is not None and self.standing(shown) is taken_off:
            return shown
        return self._read(number)

    def _read(self, number: str) -> str:
        country, prefix = self._db.execute(
            "SELECT country, prefix FROM service"
        ).fetchone()
        plain = written(number, None if country is None else Home(country, prefix))
        if prefix is None and not plain.startswith("+"):
            raise ValueError(
                "start the service first, because its country says how a number"
                " without a country code is read"
            )
        return plain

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
