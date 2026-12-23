from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import ClassVar, Literal, NewType

Package = NewType("Package", str)
AppPattern = NewType("AppPattern", str)
Permission = NewType("Permission", str)
type PermissionKey = tuple[Package, Permission]
type PermissionTarget = Literal["grant", "deny"]
PERMISSION_TARGETS: tuple[PermissionTarget, ...] = ("grant", "deny")
type Namespace = Literal["global", "secure", "system"]
NAMESPACES: tuple[Namespace, ...] = ("global", "secure", "system")
type SettingKey = tuple[Namespace, str]
type Scope = Literal["uid", "package"]
SCOPES: tuple[Scope, ...] = ("uid", "package")
type AppOpKey = tuple[Package, Scope, str]
type AppOpMode = Literal["allow", "ignore", "deny", "default", "foreground"]
APP_OP_MODES: tuple[AppOpMode, ...] = (
    "allow",
    "ignore",
    "deny",
    "default",
    "foreground",
)
type AppTarget = Literal["installed", "disabled", "absent"]
APP_TARGETS: tuple[AppTarget, ...] = ("installed", "disabled", "absent")
type Unlisted = Literal["keep", "remove"]
UNLISTED: tuple[Unlisted, ...] = ("keep", "remove")
type PanelState = Literal["on", "off"]
PANEL_STATES: tuple[PanelState, ...] = ("on", "off")
type ZenState = Literal["off", "priority", "alarms", "none"]
ZEN_STATES: tuple[ZenState, ...] = ("off", "priority", "alarms", "none")
type IdleScreen = Literal["home"]
IDLE_SCREENS: tuple[IdleScreen, ...] = ("home",)
ZEN_MODE: SettingKey = ("global", "zen_mode")
ZEN_MODE_ETAG: SettingKey = ("global", "zen_mode_config_etag")
type WifiSecurity = Literal["open", "owe", "wpa2", "wpa3"]
WIFI_SECURITIES: tuple[WifiSecurity, ...] = ("open", "owe", "wpa2", "wpa3")
COMPANION = Package("puppetroid.companion")
LISTENER = f"{COMPANION}/{COMPANION}.Listener"
ADMIN = f"{COMPANION}/.Admin"
DIALER = "android.app.role.DIALER"
SMS_PERMISSIONS = tuple(
    Permission(f"android.permission.{name}")
    for name in ("READ_SMS", "RECEIVE_SMS", "SEND_SMS")
)


@dataclass(frozen=True)
class Apk:
    path: Path
    version_code: int


@dataclass(frozen=True)
class AppSpec:
    state: AppTarget | None
    apk: Apk | None = None


@dataclass(frozen=True)
class WifiNetwork:
    security: WifiSecurity
    ssid: str | None
    psk: str | None = field(default=None, repr=False)

    @property
    def resolved(self) -> bool:
        needs_psk = self.security in ("wpa2", "wpa3")
        return bool(self.ssid) and (bool(self.psk) or not needs_psk)


@dataclass(frozen=True)
class AppState:
    version_code: int
    enabled: bool
    third_party: bool


@dataclass(frozen=True)
class Desired:
    apps: Mapping[Package, AppSpec] = field(default_factory=dict)
    unlisted: Unlisted = "keep"
    keep_apps: AbstractSet[AppPattern] = frozenset()
    permissions: Mapping[PermissionKey, PermissionTarget] = field(default_factory=dict)
    appops: Mapping[AppOpKey, AppOpMode] = field(default_factory=dict)
    settings: Mapping[SettingKey, str] = field(default_factory=dict)
    input_method: str | None = None
    panel: PanelState | None = None
    dnd: ZenState | None = None
    wifi: Mapping[str, WifiNetwork] = field(default_factory=dict)
    notifications: AbstractSet[Package] = frozenset()
    lock_on_unplug: bool = False
    idle_screen: IdleScreen | None = None
    sms: bool = False
    calls: bool = False
    radio_name: str | None = None
    screen: bool = False

    @property
    def listener(self) -> bool:
        return bool(self.notifications) or self.lock_on_unplug


@dataclass(frozen=True)
class Observed:
    apps: Mapping[Package, AppState] = field(default_factory=dict)
    permissions: Mapping[PermissionKey, bool] = field(default_factory=dict)
    install_permissions: AbstractSet[PermissionKey] = frozenset()
    appops: Mapping[AppOpKey, str] = field(default_factory=dict)
    unreadable_appops: Mapping[AppOpKey, str] = field(default_factory=dict)
    settings: Mapping[SettingKey, str] = field(default_factory=dict)
    input_method: str | None = None
    panel: PanelState | None = None
    dnd: ZenState | None = None
    wifi: AbstractSet[str] = frozenset()
    listeners: AbstractSet[str] = frozenset()
    admin_active: bool = False
    bluetooth: bool | None = None
    dialers: AbstractSet[Package] = frozenset()


class Phase(IntEnum):
    RELEASE = 1
    APPS = 2
    ROLES = 3
    GRANTS = 4
    INPUT_METHOD = 5
    SETTINGS = 6
    NETWORK = 7
    PANEL = 8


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
class Grant:
    phase: ClassVar[Phase] = Phase.GRANTS
    verb: ClassVar[str] = "grant"
    desired: ClassVar[str] = "grant"
    package: Package
    permission: Permission
    current: PermissionTarget | None

    @property
    def path(self) -> str:
        return f"permissions.{self.package}.{self.permission}"


@dataclass(frozen=True)
class Revoke:
    phase: ClassVar[Phase] = Phase.GRANTS
    verb: ClassVar[str] = "revoke"
    desired: ClassVar[str] = "deny"
    package: Package
    permission: Permission
    current: PermissionTarget | None

    @property
    def path(self) -> str:
        return f"permissions.{self.package}.{self.permission}"


@dataclass(frozen=True)
class SetAppOp:
    phase: ClassVar[Phase] = Phase.GRANTS
    verb: ClassVar[str] = "set_appop"
    package: Package
    scope: Scope
    op: str
    mode: AppOpMode
    current: str | None

    @property
    def path(self) -> str:
        return f"appops.{self.package}.{self.scope}.{self.op}"

    @property
    def desired(self) -> str:
        return self.mode


@dataclass(frozen=True)
class AllowListener:
    phase: ClassVar[Phase] = Phase.GRANTS
    verb: ClassVar[str] = "allow_listener"
    path: ClassVar[str] = "notifications"
    current: ClassVar[str] = "disallowed"
    desired: ClassVar[str] = "allowed"
    component: str


@dataclass(frozen=True)
class ActivateAdmin:
    phase: ClassVar[Phase] = Phase.GRANTS
    verb: ClassVar[str] = "activate_admin"
    path: ClassVar[str] = "admin"
    current: ClassVar[str] = "inactive"
    desired: ClassVar[str] = "active"


@dataclass(frozen=True)
class DeactivateAdmin:
    phase: ClassVar[Phase] = Phase.RELEASE
    verb: ClassVar[str] = "deactivate_admin"
    path: ClassVar[str] = "admin"
    current: ClassVar[str] = "active"
    desired: ClassVar[str] = "inactive"


@dataclass(frozen=True)
class AddRoleHolder:
    phase: ClassVar[Phase] = Phase.ROLES
    verb: ClassVar[str] = "add_role_holder"
    role: str
    package: Package
    current: str

    @property
    def path(self) -> str:
        return f"roles.{self.role}"

    @property
    def desired(self) -> str:
        return self.package


@dataclass(frozen=True)
class RemoveRoleHolder:
    phase: ClassVar[Phase] = Phase.ROLES
    verb: ClassVar[str] = "remove_role_holder"
    desired: ClassVar[str] = "released"
    role: str
    package: Package

    @property
    def path(self) -> str:
        return f"roles.{self.role}"

    @property
    def current(self) -> str:
        return self.package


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


@dataclass(frozen=True)
class SetPanel:
    phase: ClassVar[Phase] = Phase.PANEL
    verb: ClassVar[str] = "set_panel"
    path: ClassVar[str] = "panel"
    state: PanelState
    current: PanelState | None

    @property
    def desired(self) -> str:
        return self.state


@dataclass(frozen=True)
class SetDnd:
    phase: ClassVar[Phase] = Phase.SETTINGS
    verb: ClassVar[str] = "set_dnd"
    path: ClassVar[str] = "dnd"
    state: ZenState
    current: ZenState | None

    @property
    def desired(self) -> str:
        return self.state


@dataclass(frozen=True)
class EnableBluetooth:
    phase: ClassVar[Phase] = Phase.NETWORK
    verb: ClassVar[str] = "enable_bluetooth"
    path: ClassVar[str] = "audioLink.bluetooth"
    current: ClassVar[str] = "off"
    desired: ClassVar[str] = "on"


@dataclass(frozen=True)
class AddWifi:
    phase: ClassVar[Phase] = Phase.NETWORK
    verb: ClassVar[str] = "add_wifi"
    current: ClassVar[str] = "absent"
    desired: ClassVar[str] = "present"
    label: str
    network: WifiNetwork

    @property
    def path(self) -> str:
        return f"wifi.{self.label}"


@dataclass(frozen=True)
class RemoveWifi:
    phase: ClassVar[Phase] = Phase.NETWORK
    verb: ClassVar[str] = "remove_wifi"
    path: ClassVar[str] = "wifi"
    current: ClassVar[str] = "unlisted"
    desired: ClassVar[str] = "absent"
    ssid: str


type Action = (
    Install
    | Uninstall
    | Enable
    | Disable
    | Grant
    | Revoke
    | SetAppOp
    | AllowListener
    | ActivateAdmin
    | DeactivateAdmin
    | AddRoleHolder
    | RemoveRoleHolder
    | SetInputMethod
    | PutSetting
    | SetDnd
    | SetPanel
    | EnableBluetooth
    | AddWifi
    | RemoveWifi
)


class Reason(StrEnum):
    DIFFERS = "DIFFERS"
    NOT_INSTALLABLE = "NOT_INSTALLABLE"
    NOT_RUNTIME = "NOT_RUNTIME"
    NO_PACKAGE = "NO_PACKAGE"
    COMMAND_FAILED = "COMMAND_FAILED"
    UNAUTHORIZED = "UNAUTHORIZED"
    DEVICE_GONE = "DEVICE_GONE"
    NO_SERIAL = "NO_SERIAL"
    NO_SECRET = "NO_SECRET"
    REVERTED = "REVERTED"
    UNHEALTHY = "UNHEALTHY"
    ACCESS = "ACCESS"
    NO_LINK = "NO_LINK"
    OTHER_BOND = "OTHER_BOND"
    LOCKED = "LOCKED"
    UNKNOWN_SCREEN = "UNKNOWN_SCREEN"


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
            if state.third_party
            and package not in referenced(desired)
            and not kept(package, desired.keep_apps)
        ]
    installing = {a.package for a in actions if isinstance(a, Install)}
    for (package, permission), target in desired.permissions.items():
        permission_actions, finding = _permission(
            package, permission, target, observed, installing
        )
        actions += permission_actions
        findings += finding
    for key, mode in desired.appops.items():
        package, scope, op = key
        path = f"appops.{package}.{scope}.{op}"
        current = observed.appops.get(key)
        if key in observed.unreadable_appops:
            detail = observed.unreadable_appops[key]
            findings.append(Finding(path, Reason.COMMAND_FAILED, None, mode, detail))
        elif package not in observed.apps and package not in installing:
            if mode in ("allow", "foreground"):
                findings.append(Finding(path, Reason.NO_PACKAGE, "absent", mode))
        elif current != mode:
            actions.append(SetAppOp(package, scope, op, mode, current))
    companion_actions: list[Action] = []
    if desired.listener and LISTENER not in observed.listeners:
        companion_actions.append(AllowListener(LISTENER))
    if desired.lock_on_unplug and not observed.admin_active:
        companion_actions.append(ActivateAdmin())
    if desired.calls and COMPANION not in observed.dialers:
        holders = ";".join(sorted(observed.dialers))
        companion_actions.append(AddRoleHolder(DIALER, COMPANION, holders))
    if COMPANION in observed.apps or COMPANION in installing:
        actions += companion_actions
    else:
        findings += [
            Finding(a.path, Reason.NO_PACKAGE, "absent", a.desired)
            for a in companion_actions
        ]
    if observed.admin_active and not desired.lock_on_unplug:
        actions.append(DeactivateAdmin())
    if COMPANION in observed.dialers and not desired.calls:
        actions.append(RemoveRoleHolder(DIALER, COMPANION))
    for permission in SMS_PERMISSIONS:
        if desired.sms:
            sms_actions, finding = _permission(
                COMPANION, permission, "grant", observed, installing
            )
            actions += sms_actions
            findings += finding
        elif not desired.calls and observed.permissions.get((COMPANION, permission)):
            actions.append(Revoke(COMPANION, permission, "grant"))
    if desired.input_method and desired.input_method != observed.input_method:
        actions.append(SetInputMethod(desired.input_method, observed.input_method))
    actions += [
        PutSetting(ns, key, value, current=observed.settings.get((ns, key)))
        for (ns, key), value in desired.settings.items()
        if observed.settings.get((ns, key)) != value
    ]
    if desired.dnd and desired.dnd != observed.dnd:
        actions.append(SetDnd(desired.dnd, observed.dnd))
    if desired.radio_name:
        if observed.bluetooth is None:
            findings.append(Finding(EnableBluetooth.path, Reason.COMMAND_FAILED))
        elif not observed.bluetooth:
            actions.append(EnableBluetooth())
    if desired.wifi:
        wifi_actions, wifi_findings = _wifi(desired.wifi, observed.wifi)
        actions += wifi_actions
        findings += wifi_findings
    if desired.panel and desired.panel != observed.panel:
        actions.append(SetPanel(desired.panel, observed.panel))
    return sorted(actions, key=lambda a: a.phase), findings


def kept(package: Package, patterns: AbstractSet[AppPattern]) -> bool:
    return any(
        package.startswith(pattern.removesuffix("*"))
        if pattern.endswith(".*")
        else package == pattern
        for pattern in patterns
    )


def referenced(desired: Desired) -> set[Package]:
    packages = set(desired.apps)
    packages |= {package for package, _ in desired.permissions}
    packages |= {package for package, _, _ in desired.appops}
    if desired.input_method:
        packages.add(Package(desired.input_method.split("/")[0]))
    return packages


def paths(desired: Desired) -> frozenset[str]:
    items = {f"apps.{package}" for package in desired.apps}
    items |= {f"permissions.{package}.{p}" for package, p in desired.permissions}
    items |= {f"appops.{package}.{scope}.{op}" for package, scope, op in desired.appops}
    items |= {f"settings.{ns}.{key}" for ns, key in desired.settings}
    items |= {f"wifi.{label}" for label in desired.wifi}
    if desired.sms:
        items |= {f"permissions.{COMPANION}.{p}" for p in SMS_PERMISSIONS}
    for path, declared in (
        (EnableBluetooth.path, desired.radio_name),
        ("wifi", desired.wifi),
        ("inputMethod", desired.input_method),
        ("panel", desired.panel),
        ("dnd", desired.dnd),
        ("notifications", desired.notifications),
        ("admin", desired.lock_on_unplug),
        (f"roles.{DIALER}", desired.calls),
    ):
        if declared:
            items.add(path)
    return frozenset(items)


def _wifi(
    declared: Mapping[str, WifiNetwork], suggested: AbstractSet[str]
) -> tuple[list[Action], list[Finding]]:
    unresolved = [
        Finding(f"wifi.{label}", Reason.NO_SECRET)
        for label, network in declared.items()
        if not network.resolved
    ]
    if unresolved:
        return [], unresolved
    ssids = {network.ssid for network in declared.values()}
    actions: list[Action] = [
        AddWifi(label, network)
        for label, network in declared.items()
        if network.ssid not in suggested
    ]
    actions += [RemoveWifi(ssid) for ssid in sorted(suggested - ssids)]
    return actions, []


def _permission(
    package: Package,
    permission: Permission,
    target: PermissionTarget,
    observed: Observed,
    installing: AbstractSet[Package],
) -> tuple[list[Action], list[Finding]]:
    path = f"permissions.{package}.{permission}"
    current: PermissionTarget | None = None
    if package in observed.apps:
        granted = observed.permissions.get((package, permission))
        if granted is None:
            if (package, permission) in observed.install_permissions:
                if target == "grant":
                    return [], []
                return [], [Finding(path, Reason.NOT_RUNTIME, "grant", target)]
            return [], [Finding(path, Reason.NOT_RUNTIME, None, target)]
        current = "grant" if granted else "deny"
        if current == target:
            return [], []
    elif package not in installing:
        if target == "deny":
            return [], []
        return [], [Finding(path, Reason.NO_PACKAGE, "absent", target)]
    if target == "grant":
        return [Grant(package, permission, current)], []
    return [Revoke(package, permission, current)], []


def _app(
    package: Package, spec: AppSpec, state: AppState | None
) -> tuple[list[Action], list[Finding]]:
    if spec.state is None:
        return [], []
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
