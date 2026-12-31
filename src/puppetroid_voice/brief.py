from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, fields
from typing import Never


class Refused(ValueError):
    def __init__(self, path: str, wanted: str) -> None:
        super().__init__(f"{path or 'the brief'} needs {wanted}")
        self.path = path


class ForeignVoice(ValueError):
    def __init__(self, vendor: str, voice: "Voice") -> None:
        super().__init__(f"a voice of {voice.vendor} was given to {vendor}")


class Credential:
    __slots__ = ("__value",)

    def __init__(self, value: str) -> None:
        self.__value = value

    def reveal(self) -> str:
        return self.__value

    def __repr__(self) -> str:
        return "Credential(hidden)"

    def __deepcopy__(self, memo: object) -> "Credential":
        return self

    def __reduce__(self) -> Never:
        raise TypeError("a credential is not pickled")


@dataclass(frozen=True, slots=True)
class Preset:
    vendor: str
    name: str


@dataclass(frozen=True, slots=True)
class Custom:
    vendor: str
    id: str


type Voice = Preset | Custom


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    parameters: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Realtime:
    vendor: str
    name: str
    key: Credential
    instructions: str
    voice: Voice
    tools: tuple[Tool, ...]

    def __post_init__(self) -> None:
        if self.voice.vendor != self.vendor:
            raise ForeignVoice(self.vendor, self.voice)


@dataclass(frozen=True, slots=True)
class Stt:
    vendor: str
    name: str
    key: Credential


@dataclass(frozen=True, slots=True)
class Tts:
    vendor: str
    name: str
    key: Credential
    voice: Voice

    def __post_init__(self) -> None:
        if self.voice.vendor != self.vendor:
            raise ForeignVoice(self.vendor, self.voice)


@dataclass(frozen=True, slots=True)
class Cascade:
    language: str | None
    stt: Stt
    tts: Tts


@dataclass(frozen=True, slots=True)
class End:
    seconds: int = 180
    notice_s: int = 30


@dataclass(frozen=True, slots=True)
class Waits:
    answer_s: int = 15
    quiet_s: int = 120
    gone_s: int = 3
    first_ms: int = 0


@dataclass(frozen=True, slots=True)
class Brief:
    model: Realtime | Cascade
    announcement: str | None
    first: str | None
    goodbye: str | None
    end: End
    patience: Waits = Waits()


type Found = dict[str, object]
type Keys = Mapping[str, Credential]


def below(path: str, key: str | int) -> str:
    return f"{path}.{key}" if path else str(key)


def an_object(found: object, path: str) -> Found:
    if isinstance(found, dict):
        return found
    raise Refused(path, "an object")


def inner(holder: Found, path: str, key: str) -> tuple[Found, str]:
    return an_object(holder.get(key), below(path, key)), below(path, key)


def text(holder: Found, path: str, key: str) -> str:
    found = holder.get(key)
    if isinstance(found, str) and found.strip():
        return found
    raise Refused(below(path, key), "text")


def text_or_none(holder: Found, path: str, key: str) -> str | None:
    if key in holder and holder[key] is None:
        return None
    found = holder.get(key)
    if isinstance(found, str) and found.strip():
        return found
    raise Refused(below(path, key), "text, or null for none")


def seconds(holder: Found, path: str, key: str) -> int:
    found = holder.get(key)
    if type(found) is int and found > 0:
        return found
    raise Refused(below(path, key), "a whole number above zero")


def count(holder: Found, path: str, key: str) -> int:
    found = holder.get(key)
    if type(found) is int and found >= 0:
        return found
    raise Refused(below(path, key), "a whole number, 0 or more")


def a_voice(vendor: str, voice: Found, path: str) -> Voice:
    match voice.get("kind"):
        case "preset":
            return Preset(vendor, text(voice, path, "name"))
        case "custom":
            return Custom(vendor, text(voice, path, "id"))
    raise Refused(below(path, "kind"), "preset or custom")


def a_service(service: Found, path: str, keys: Keys) -> tuple[str, str, Credential]:
    vendor = text(service, path, "vendor")
    if vendor not in keys:
        raise Refused(below(path, "vendor"), "a vendor whose key came with the agent")
    return vendor, text(service, path, "name"), keys[vendor]


def a_model(model: Found, path: str, keys: Keys) -> Realtime | Cascade:
    match model.get("kind"):
        case "realtime":
            vendor, name, key = a_service(model, path, keys)
            return Realtime(
                vendor,
                name,
                key,
                text(model, path, "instructions"),
                a_voice(vendor, *inner(model, path, "voice")),
                the_tools(model.get("tools"), below(path, "tools")),
            )
        case "cascade":
            language = text_or_none(model, path, "language")
            stt = Stt(*a_service(*inner(model, path, "stt"), keys))
            tts, at = inner(model, path, "tts")
            vendor, name, key = a_service(tts, at, keys)
            voice = a_voice(vendor, *inner(tts, at, "voice"))
            return Cascade(language, stt, Tts(vendor, name, key, voice))
    raise Refused(below(path, "kind"), "realtime or cascade")


def a_tool(found: object, path: str) -> Tool:
    tool = an_object(found, path)
    return Tool(
        text(tool, path, "name"),
        text(tool, path, "description"),
        deepcopy(inner(tool, path, "parameters")[0]),
    )


def the_tools(found: object, path: str) -> tuple[Tool, ...]:
    if not isinstance(found, list):
        raise Refused(path, "a list")
    tools: dict[str, Tool] = {}
    for at, each in enumerate(found):
        tool = a_tool(each, below(path, at))
        if tool.name in tools:
            raise Refused(below(below(path, at), "name"), "a name of its own")
        tools[tool.name] = tool
    return tuple(tools.values())


def times[T: (End, Waits)](kind: type[T], brief: Found, path: str, key: str) -> T:
    if key not in brief:
        return kind()
    given, at = inner(brief, path, key)
    known = (each.name for each in fields(kind))
    reads = {"first_ms": count}
    return kind(
        **{
            name: reads.get(name, seconds)(given, at, name)
            for name in known
            if name in given
        }
    )


def parse(data: object, keys: Keys, path: str = "") -> Brief:
    brief = an_object(data, path)
    return Brief(
        a_model(*inner(brief, path, "model"), keys),
        text_or_none(brief, path, "announcement"),
        text_or_none(brief, path, "first"),
        text_or_none(brief, path, "goodbye"),
        times(End, brief, path, "end"),
        times(Waits, brief, path, "patience"),
    )
