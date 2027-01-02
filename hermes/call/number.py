import re

WRITTEN = re.compile(r"\+?[0-9]+")
BETWEEN = re.compile(r"[\s().-]")
GROUP = 4


def plain(number: str) -> str:
    bare = BETWEEN.sub("", number)
    return bare if WRITTEN.fullmatch(bare) else number


def shown(number: str) -> str:
    # Hermes masks seven digits or more behind a plus when it shows an approval.
    bare = plain(number)
    if WRITTEN.fullmatch(bare) is None:
        return bare
    digits = bare.removeprefix("+")
    first = len(digits) % GROUP
    groups = [digits[at : at + GROUP] for at in range(first, len(digits), GROUP)]
    return bare[: len(bare) - len(digits)] + " ".join([digits[:first], *groups]).strip()
