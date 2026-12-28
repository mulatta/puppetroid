import re
import unicodedata
from bisect import bisect_right
from itertools import accumulate, pairwise

SENTENCE_END = re.compile(r"(?<=[.!?…])\s|(?<=[.!?…][\"'”’)\]])\s|(?<=[。！？])(?=.)")
SPACES = re.compile(r"\s+")

JOINER = "\u200d"
EXTENDS = re.compile(
    "[\u200c\u200d\uff9e\uff9f\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]"
)
FLAG_LETTER = re.compile("[\U0001f1e6-\U0001f1ff]")
LEADING = "[\u1100-\u115f\ua960-\ua97c]"
VOWEL = "[\u1160-\u11a7\ud7b0-\ud7c6]"
TRAILING = "[\u11a8-\u11ff\ud7cb-\ud7fb]"
SYLLABLE = re.compile(
    f"{LEADING}(?:{LEADING}|{VOWEL}|[가-힣])|(?:{VOWEL}|[가-힣])(?:{VOWEL}|{TRAILING})"
    f"|{TRAILING}{{2}}"
)


def units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def split(text: str, limit: int) -> list[str]:
    if units(text) <= limit:
        return [text] if text else []
    said = _paired(text).strip()
    if not said:
        return [text[:limit]]
    whole = _boundaries(said)
    ends = _last_ends(said, limit, whole)
    resumes = _resumes(said, limit, whole)
    gaps = [
        (found.start(), found[0].count("\n"))
        for found in SPACES.finditer(said)
        if whole[found.start()]
    ]
    paragraphs = [start for start, breaks in gaps if breaks > 1]
    inside = [
        [start for start, breaks in gaps if breaks],
        [
            found.start()
            for found in SENTENCE_END.finditer(said)
            if whole[found.start()]
        ],
        [start for start, _ in gaps],
    ]
    needed = _needed(paragraphs, ends, resumes)

    def cut(start: int) -> int:
        end = ends[start]
        if end < len(said):
            if start < (last := _last(paragraphs, end)):
                return last
            for places in inside:
                last = _last(places, end)
                if start < last and needed[resumes[last]] < needed[start]:
                    return last
        return end

    pieces, start = [], 0
    while start < len(said):
        end = cut(start)
        pieces.append(said[start:end].rstrip())
        start = resumes[end]
    return pieces


def end(text: str, limit: int) -> str:
    line = " ".join(_paired(text).split())
    whole = _boundaries(line)
    sizes = [0, *accumulate(1 + (char > "\uffff") for char in line)]
    fits = [
        start
        for start in range(len(line) + 1)
        if whole[start] and sizes[-1] - sizes[start] <= limit
    ]
    words = [
        start
        for start in fits
        if (not start or line[start - 1] == " ")
        and sizes[-1] - sizes[start] >= limit // 2
    ]
    return line[(words or fits)[0] :]


def _last(places: list[int], end: int) -> int:
    before = bisect_right(places, end)
    return places[before - 1] if before else 0


def _needed(paragraphs: list[int], ends: list[int], resumes: list[int]) -> list[int]:
    found = [0] * (len(ends) + 1)
    paragraph_ends = {*paragraphs, len(ends)}
    paragraph_end = len(ends)
    for start in reversed(range(len(ends))):
        end = ends[start]
        found[start] = 1 + (found[resumes[end]] if end < paragraph_end else 0)
        if start in paragraph_ends:
            paragraph_end = start
    return found


def _paired(text: str) -> str:
    return text.encode("utf-16-le", "surrogatepass").decode(
        "utf-16-le", "surrogatepass"
    )


def _boundaries(text: str) -> list[bool]:
    found = [True]
    flag_letters = 0
    for before, char in pairwise(text):
        flag_letters = flag_letters + 1 if FLAG_LETTER.match(before) else 0
        joined = (
            unicodedata.category(char).startswith("M")
            or EXTENDS.match(char)
            or (before == JOINER and not char.isspace())
            or (flag_letters % 2 == 1 and FLAG_LETTER.match(char))
            or SYLLABLE.match(before + char)
        )
        found.append(not joined)
    return [*found, True]


def _last_ends(text: str, limit: int, whole: list[bool]) -> list[int]:
    sizes = [0, *accumulate(1 + (char > "\uffff") for char in text)]
    boundaries = [place for place, starts in enumerate(whole) if starts]
    ends, first = [0] * len(text), len(text)
    for start in reversed(range(len(text))):
        first = first if text[start].isspace() else start
        end = max(bisect_right(sizes, sizes[start] + limit) - 1, first + 1)
        boundary = boundaries[bisect_right(boundaries, end) - 1]
        ends[start] = boundary if boundary > first else end
    return ends


def _resumes(text: str, limit: int, whole: list[bool]) -> list[int]:
    found = list(range(len(text) + 1))
    for spaces in SPACES.finditer(text):
        start, end = spaces.span()
        line = text.rfind("\n", start, end) + 1
        if line and (
            end - line >= limit // 2
            or units(text[line : whole.index(True, end + 1)]) > limit
        ):
            line = 0
        found[start : end + 1] = [line or end] * (end + 1 - start)
    return found
