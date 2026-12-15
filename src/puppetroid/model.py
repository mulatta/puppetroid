from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import ClassVar, Literal, NewType

Package = NewType("Package", str)
type Namespace = Literal["global", "secure", "system"]
NAMESPACES: tuple[Namespace, ...] = ("global", "secure", "system")
type SettingKey = tuple[Namespace, str]
type AppTarget = Literal["installed", "disabled", "absent"]
APP_TARGETS: tuple[AppTarget, ...] = ("installed", "disabled", "absent")
type Unlisted = Literal["keep", "remove"]
UNLISTED: tuple[Unlisted, ...] = ("keep", "remove")


@dataclass(frozen=True)
class Apk:
    path: Path
    version_code: int


@dataclass(frozen=True)
class AppSpec:
    state: AppTarget
    apk: Apk | None = None


@dataclass(frozen=True)
class AppState:
    version_code: int
    enabled: bool
    third_party: bool


@dataclass(frozen=True)
class Desired:
    apps: Mapping[Package, AppSpec] = field(default_factory=dict)
    unlisted: Unlisted = "keep"
    settings: Mapping[SettingKey, str] = field(default_factory=dict)
    input_method: str | None = None


@dataclass(frozen=True)
class Observed:
    apps: Mapping[Package, AppState] = field(default_factory=dict)
    settings: Mapping[SettingKey, str] = field(default_factory=dict)
    input_method: str | None = None


class Phase(IntEnum):
    APPS = 1
    INPUT_METHOD = 3
    SETTINGS = 4


@dataclass(frozen=True)
class Install:
    phase: ClassVar[Phase] = Phase.APPS
    verb: ClassVar[str] = "install"
    package: Package
    apk: Apk
    installed: int | None

    @property
    def path(self) -> str:
        return f"apps.{self.package}"

    @property
    def current(self) -> str:
        return "absent" if self.installed is None else str(self.installed)

    @property
    def desired(self) -> str:
        return str(self.apk.version_code)


@dataclass(frozen=True)
class Uninstall:
    phase: ClassVar[Phase] = Phase.APPS
    verb: ClassVar[str] = "uninstall"
    desired: ClassVar[str] = "absent"
    package: Package
    enabled: bool = True

    @property
    def path(self) -> str:
        return f"apps.{self.package}"

    @property
    def current(self) -> str:
        return "installed" if self.enabled else "disabled"


@dataclass(frozen=True)
class Enable:
    phase: ClassVar[Phase] = Phase.APPS
    verb: ClassVar[str] = "enable"
    current: ClassVar[str] = "disabled"
    desired: ClassVar[str] = "installed"
    package: Package

    @property
    def path(self) -> str:
        return f"apps.{self.package}"


@dataclass(frozen=True)
class Disable:
    phase: ClassVar[Phase] = Phase.APPS
    verb: ClassVar[str] = "disable"
    current: ClassVar[str] = "installed"
    desired: ClassVar[str] = "disabled"
    package: Package

    @property
    def path(self) -> str:
        return f"apps.{self.package}"


@dataclass(frozen=True)
class PutSetting:
    phase: ClassVar[Phase] = Phase.SETTINGS
    verb: ClassVar[str] = "put_setting"
    namespace: Namespace
    key: str
    value: str
    current: str | None

    @property
    def path(self) -> str:
        return f"settings.{self.namespace}.{self.key}"

    @property
    def desired(self) -> str:
        return self.value


@dataclass(frozen=True)
class SetInputMethod:
    phase: ClassVar[Phase] = Phase.INPUT_METHOD
    verb: ClassVar[str] = "set_input_method"
    path: ClassVar[str] = "inputMethod"
    component: str
    current: str | None

    @property
    def desired(self) -> str:
        return self.component


type Action = Install | Uninstall | Enable | Disable | SetInputMethod | PutSetting


class Reason(StrEnum):
    DIFFERS = "DIFFERS"
    NOT_INSTALLABLE = "NOT_INSTALLABLE"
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


def diff(desired: Desired, observed: Observed) -> tuple[list[Action], list[Finding]]:
    actions: list[Action] = []
    findings: list[Finding] = []
    for package, spec in desired.apps.items():
        app_actions, finding = _app(package, spec, observed.apps.get(package))
        actions += app_actions
        findings += finding
    if desired.unlisted == "remove":
        actions += [
            Uninstall(package, state.enabled)
            for package, state in observed.apps.items()
            if state.third_party and package not in referenced(desired)
        ]
    if desired.input_method and desired.input_method != observed.input_method:
        actions.append(SetInputMethod(desired.input_method, observed.input_method))
    actions += [
        PutSetting(ns, key, value, current=observed.settings.get((ns, key)))
        for (ns, key), value in desired.settings.items()
        if observed.settings.get((ns, key)) != value
    ]
    return sorted(actions, key=lambda a: a.phase), findings


def referenced(desired: Desired) -> set[Package]:
    packages = set(desired.apps)
    if desired.input_method:
        packages.add(Package(desired.input_method.split("/")[0]))
    return packages


def _app(
    package: Package, spec: AppSpec, state: AppState | None
) -> tuple[list[Action], list[Finding]]:
    if spec.state == "absent":
        return ([Uninstall(package, state.enabled)] if state else []), []
    installed = state.version_code if state else None
    actions: list[Action] = []
    if spec.apk and (installed is None or installed < spec.apk.version_code):
        actions.append(Install(package, spec.apk, installed))
    elif state is None:
        if spec.state == "disabled":
            return [], []
        return [], [
            Finding(f"apps.{package}", Reason.NOT_INSTALLABLE, "absent", "installed")
        ]
    enabled = state.enabled if state else True
    if spec.state == "installed" and not enabled:
        actions.append(Enable(package))
    if spec.state == "disabled" and enabled:
        actions.append(Disable(package))
    return actions, []
