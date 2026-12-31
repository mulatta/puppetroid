import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .texts import TEXTS

SECONDS = 300
QUIET_S = 30
AFTER = "1s"
TIME = re.compile(r"([0-9]+(?:\.[0-9]+)?)(ms|s)")
CONFIRM = ("number", "purpose", "first")


class Unset(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    socket: str
    speech: Mapping[str, Any]
    keys: Mapping[str, str]
    toolsets: tuple[str, ...]
    profile: str | None
    confirm: str
    goodbye: str
    texts: Mapping[str, str]
    first_ms: int

    def brief(self, first: str) -> dict[str, Any]:
        return {
            "model": self.speech,
            "announcement": None,
            "first": first,
            "goodbye": self.goodbye,
            "end": {"seconds": SECONDS},
            "patience": {"quiet_s": QUIET_S, "first_ms": self.first_ms},
        }


def read(setting: Callable[[str], Any]) -> Settings:
    socket, speech, keys = setting("socket"), setting("speech"), setting("keys")
    toolsets, texts = setting("toolsets") or [], setting("texts") or {}
    confirm, goodbye = setting("confirm"), setting("goodbye")
    opening, profile = setting("opening") or {}, setting("profile")
    after = opening.get("after", AFTER) if isinstance(opening, Mapping) else None
    first_ms = _milliseconds(after)
    fits = {
        "socket": _is_text(socket),
        "speech": isinstance(speech, Mapping) and bool(speech),
        "keys": isinstance(keys, Mapping) and all(map(_is_text, keys.values())),
        "toolsets": isinstance(toolsets, list) and all(map(_is_text, toolsets)),
        "confirm": _takes(confirm, CONFIRM),
        "goodbye": _is_text(goodbye),
        "profile": profile is None or _is_text(profile),
        "opening.after": first_ms is not None,
        "texts": isinstance(texts, Mapping),
    }
    if fits["texts"]:
        fits |= {
            f"texts.{name}": name in TEXTS and _takes(text, TEXTS[name].names)
            for name, text in texts.items()
        }
    wrong = [name for name, right in fits.items() if not right]
    if wrong or first_ms is None:
        raise Unset(", ".join(wrong))
    texts = {name: text.default for name, text in TEXTS.items()} | dict(texts)
    return Settings(
        socket=socket,
        speech=speech,
        keys=keys,
        toolsets=tuple(toolsets),
        profile=profile,
        confirm=confirm,
        goodbye=goodbye,
        texts=texts,
        first_ms=first_ms,
    )


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _milliseconds(value: object) -> int | None:
    if not (isinstance(value, str) and (told := TIME.fullmatch(value))):
        return None
    number, unit = told.groups()
    return round(float(number) * (1000 if unit == "s" else 1))


def _takes(text: object, names: tuple[str, ...]) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    try:
        if names:
            text.format(**dict.fromkeys(names, ""))
    except (LookupError, ValueError):
        return False
    return True
