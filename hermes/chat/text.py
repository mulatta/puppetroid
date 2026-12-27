import re

FENCE = re.compile(r"\s*(?P<run>`{3,}(?=[^`]*$)|~{3,})(?P<info>.*)")
TILDES = re.compile(r"\s*~{3,}\s*")
ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])(?=\s)")
CODE = re.compile(r"\0|(?<!`)(`+)(?!`)(?:(?!\n[ \t]*\n)[\s\S])+?(?<!`)\1(?!`)")
HIDDEN = re.compile(r"\0([0-9]+)\0")
OPENERS = r"""\s(\["'“‘「『《〈【（*_"""
ENDS = r"(?<![\s(\[{\\])"
SPAN = "{1,500}?"
DEEPEST = 8
MARKS = re.compile(
    r"^[ ]{0,3}(?P<hashes>\#{1,6})[ \t]+(?=\S)"
    r"(?P<heading>.*?)(?:[ \t]+(?P=hashes))?[ \t]*$"
    r"|(?<![A-Za-z0-9_)\]])!?\[(?P<title>[^\]\n]{1,1000})\]"
    r"\((?P<target>(?:[a-zA-Z][\w+.-]*://|mailto:|tel:|\.{1,2}/)"
    r"(?:[^()\s]|\([^()\s]*\))+)\)"
    r"|(?P<address>(?:https?://|www\.)\S+)"
    rf"|(?<![^{OPENERS}가-힣])(?P<stars>\*{{2,3}})(?=[^\s*/])"
    rf"(?P<strong>.{SPAN}){ENDS}(?<!/)(?P=stars)(?![*A-Za-z0-9/])"
    rf"|(?<![^{OPENERS}])__(?=[^\s_])(?![A-Za-z0-9_.-]+__)"
    rf"(?P<barred>.{SPAN}){ENDS}__(?!\w)",
    re.MULTILINE,
)


def plain(text: str) -> str:
    kept, prose, fence = [], [], ""
    columns, in_code, after_blank = [], False, False
    lines = text.split("\n")
    last_tildes = max(
        (place for place, line in enumerate(lines) if TILDES.fullmatch(line)),
        default=-1,
    )
    for place, line in enumerate(lines):
        mark = FENCE.fullmatch(line)
        info = mark["info"].strip() if mark else ""
        if fence:
            if mark and mark["run"].startswith(fence) and not info:
                fence = ""
            else:
                kept.append(line)
        elif mark and (mark["run"][0] == "`" or place < last_tildes):
            kept += _unmarked(prose)
            prose = []
            fence = mark["run"]
            if not info.isascii():
                kept.append(info)
        elif not line.strip():
            prose.append(line)
        else:
            item, indent = ITEM.match(line.expandtabs(4)), _indent(line)
            if not indent or item or after_blank:
                inside = [column for column in columns if column <= indent]
                columns = inside or columns[: 1 if indent and not item else 0]
            free = after_blank, not item
            starts = all(free) if columns else any(free)
            deep = indent >= (columns[-1] if columns else 0) + 4
            in_code = deep and (in_code or starts)
            if in_code:
                kept += [*_unmarked(prose), line]
                prose = []
            else:
                columns += [_column(line.expandtabs(4), item.end())] if item else []
                prose.append(line)
        after_blank = not line.strip()
    bare = "\n".join(kept + _unmarked(prose))
    return bare if bare.strip() else text


def _indent(line: str) -> int:
    line = line.expandtabs(4)
    return len(line) - len(line.lstrip())


def _column(line: str, marker_end: int) -> int:
    gap = _indent(line[marker_end:])
    return marker_end + (gap if gap <= 4 and line[marker_end:].strip() else 1)


def _unmarked(lines: list[str]) -> list[str]:
    if not lines:
        return []
    spans: list[str] = []

    def hide(found: re.Match[str]) -> str:
        spans.append(found[0])
        return f"\0{len(spans) - 1}\0"

    bare = _bare(CODE.sub(hide, "\n".join(lines)))
    return [HIDDEN.sub(lambda found: spans[int(found[1])], bare)]


def _bare(text: str, depth: int = 0) -> str:
    if depth == DEEPEST:
        return text
    return MARKS.sub(lambda found: _inside(found, depth + 1), text)


def _inside(found: re.Match[str], depth: int) -> str:
    if found["title"] is not None:
        title, target = _bare(found["title"], depth), found["target"]
        return target if title == target else f"{title} ({target})"
    inside = found["heading"] or found["strong"] or found["barred"]
    return found[0] if inside is None else _bare(inside, depth)
