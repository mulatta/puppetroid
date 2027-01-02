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
INCOMING = ("first", "purpose", "chat", "goodbye")
CHAT = ("platform", "chat_id")


class Unset(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Incoming:
    first: str
    purpose: str
    goodbye: str
    platform: str
    chat_id: str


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
    incoming: Incoming | None

    def brief(self, first: str, goodbye: str | None = None) -> dict[str, Any]:
        return {
            "model": self.speech,
            "announcement": None,
            "first": first,
            "goodbye": goodbye or self.goodbye,
            "end": {"seconds": SECONDS},
            "patience": {"quiet_s": QUIET_S, "first_ms": self.first_ms},
        }


def read(setting: Callable[[str], Any]) -> Settings:
    socket, speech, keys = setting("socket"), setting("speech"), setting("keys")
    toolsets, texts = setting("toolsets") or [], setting("texts") or {}
    confirm, goodbye = setting("confirm"), setting("goodbye")
    opening, profile = setting("opening") or {}, setting("profile")
    after = opening.get("after", AFTER) if isinstance(opening, Mapping) else None
    first_ms, incoming = _milliseconds(after), setting("incoming")
    fits = {
        "socket": _is_text(socket),
        "speech": isinstance(speech, Mapping) and bool(speech),
        "keys": isinstance(keys, Mapping) and all(map(_is_text, keys.values())),
        "toolsets": isinstance(toolsets, list) and all(map(_is_text, toolsets)),
        "confirm": _takes(confirm, CONFIRM),
        "goodbye": _is_text(goodbye),
        "profile": _is_text(profile) or (profile is None and incoming is None),
        "opening.after": first_ms is not None,
        "texts": isinstance(texts, Mapping),
    }
    if fits["texts"]:
        fits |= {
            f"texts.{name}": name in TEXTS and _takes(text, TEXTS[name].names)
            for name, text in texts.items()
        }
    if incoming is not None:
        fits |= _fits_incoming(incoming)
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
        incoming=None if incoming is None else _incoming(incoming, goodbye),
    )


def _fits_incoming(given: object) -> dict[str, bool]:
    if not isinstance(given, Mapping):
        return {"incoming": False}
    chat = given.get("chat")
    fits = {f"incoming.{name}": name in INCOMING for name in given}
    fits |= {
        "incoming.first": _is_text(given.get("first")),
        "incoming.purpose": _is_text(given.get("purpose")),
        "incoming.goodbye": "goodbye" not in given or _is_text(given["goodbye"]),
        "incoming.chat": isinstance(chat, Mapping),
    }
    if isinstance(chat, Mapping):
        fits |= {f"incoming.chat.{name}": name in CHAT for name in chat}
        fits |= {f"incoming.chat.{name}": _is_text(chat.get(name)) for name in CHAT}
    return fits


def _incoming(given: Mapping[str, Any], goodbye: str) -> Incoming:
    chat = given["chat"]
    return Incoming(
        first=given["first"],
        purpose=given["purpose"],
        goodbye=given.get("goodbye", goodbye),
        platform=chat["platform"],
        chat_id=chat["chat_id"],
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
