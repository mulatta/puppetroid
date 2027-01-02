import json
import unicodedata
from datetime import datetime

from .http import Body

JOINERS = "\u200c\u200d"
SHORT = {"\t": "\\t", "\n": "\\n", "\r": "\\r", "\\": "\\\\"}


def escaped(text: str) -> str:
    if text.isprintable() and "\\" not in text:
        return text
    return "".join(
        character
        if _harmless(character) and character != "\\"
        else SHORT.get(character) or _escape(character)
        for character in text
    )


def as_json(body: Body) -> str:
    return harmless(json.dumps(body, ensure_ascii=False))


def harmless(text: str) -> str:
    if text.isprintable():
        return text
    return "".join(
        character if _harmless(character) else json.dumps(character)[1:-1]
        for character in text
    )


def as_time(time_ms: int) -> str:
    try:
        at = datetime.fromtimestamp(time_ms / 1000).astimezone()
    except (ValueError, OverflowError, OSError):
        return str(time_ms)
    return at.isoformat(timespec="seconds")


def row(*cells: object) -> str:
    return "\t".join("-" if cell is None else escaped(str(cell)) for cell in cells)


def _harmless(character: str) -> bool:
    return (
        character.isprintable()
        or character in JOINERS
        or unicodedata.category(character) == "Zs"
    )


def _escape(character: str) -> str:
    code = ord(character)
    if code < 0x100:
        return f"\\x{code:02x}"
    return f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"
