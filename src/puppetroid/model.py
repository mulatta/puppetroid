from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

type Namespace = Literal["global", "secure", "system"]
NAMESPACES: tuple[Namespace, ...] = ("global", "secure", "system")
type SettingKey = tuple[Namespace, str]


@dataclass(frozen=True)
class Desired:
    settings: Mapping[SettingKey, str]


@dataclass(frozen=True)
class Observed:
    settings: Mapping[SettingKey, str]


@dataclass(frozen=True)
class PutSetting:
    namespace: Namespace
    key: str
    value: str
    current: str | None

    @property
    def path(self) -> str:
        return f"settings.{self.namespace}.{self.key}"


type Action = PutSetting


class Reason(StrEnum):
    DIFFERS = "DIFFERS"
    COMMAND_FAILED = "COMMAND_FAILED"
    UNAUTHORIZED = "UNAUTHORIZED"
    DEVICE_GONE = "DEVICE_GONE"
    NO_SERIAL = "NO_SERIAL"


@dataclass(frozen=True)
class Finding:
    path: str
    reason: Reason
    current: str | None = None
    desired: str | None = None
    detail: str | None = None


def diff(desired: Desired, observed: Observed) -> list[Action]:
    return [
        PutSetting(ns, key, value, current=observed.settings.get((ns, key)))
        for (ns, key), value in desired.settings.items()
        if observed.settings.get((ns, key)) != value
    ]
