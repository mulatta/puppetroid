from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .texts import TEXTS

SECONDS = 300
QUIET_S = 30
CONFIRM = ("number", "purpose")


class Unset(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    socket: str
    speech: Mapping[str, Any]
    keys: Mapping[str, str]
    toolsets: tuple[str, ...]
    confirm: str
    goodbye: str
    texts: Mapping[str, str]

    def brief(self) -> dict[str, Any]:
        return {
            "model": self.speech,
            "announcement": None,
            "first": None,
            "goodbye": self.goodbye,
            "end": {"seconds": SECONDS},
            "patience": {"quiet_s": QUIET_S},
        }


def read(setting: Callable[[str], Any]) -> Settings:
    socket, speech, keys = setting("socket"), setting("speech"), setting("keys")
    toolsets, texts = setting("toolsets") or [], setting("texts") or {}
    confirm, goodbye = setting("confirm"), setting("goodbye")
    fits = {
        "socket": _is_text(socket),
        "speech": isinstance(speech, Mapping) and bool(speech),
        "keys": isinstance(keys, Mapping) and all(map(_is_text, keys.values())),
        "toolsets": isinstance(toolsets, list) and all(map(_is_text, toolsets)),
        "confirm": _takes(confirm, CONFIRM),
        "goodbye": _is_text(goodbye),
        "texts": isinstance(texts, Mapping),
    }
    if fits["texts"]:
        fits |= {
            f"texts.{name}": name in TEXTS and _takes(text, TEXTS[name].names)
            for name, text in texts.items()
        }
    if wrong := [name for name, right in fits.items() if not right]:
        raise Unset(", ".join(wrong))
    texts = {name: text.default for name, text in TEXTS.items()} | dict(texts)
    return Settings(socket, speech, keys, tuple(toolsets), confirm, goodbye, texts)


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _takes(text: object, names: tuple[str, ...]) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    try:
        if names:
            text.format(**dict.fromkeys(names, ""))
    except (LookupError, ValueError):
        return False
    return True
