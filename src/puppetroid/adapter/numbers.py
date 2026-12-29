import re
from dataclasses import dataclass

SEPARATORS = str.maketrans("", "", " -.()")
# From libphonenumber 9.0.37: national prefix 0, and no number starts with 01 to 09.
PREFIX_0 = (
    "20|27|3[1-3]|4[013469]|5[134578]|6[0-46]|8[1246]|9[0-58]|21[1-38]|23[1-4]|24[39]"
    "|25[12456]|26[0-5]|291|35[3589]|37[0347]|38[0-35-79]|42[13]|508|59[013-68]|686"
    "|85[056]|88[06]|96[1-467]|97[01267]|99[4-6]"
)


@dataclass(frozen=True, slots=True)
class Home:
    country: str
    prefix: str

    @classmethod
    def of(cls, country: str, prefix: str | None = None) -> "Home":
        if prefix is None:
            prefix = "0" if re.fullmatch(PREFIX_0, country[1:]) else ""
        return cls(country, prefix)

    def significant(self, plain: str) -> str | None:
        rest = plain.removeprefix(self.prefix)
        return None if rest == plain or rest[:1] in ("", "0") else rest
