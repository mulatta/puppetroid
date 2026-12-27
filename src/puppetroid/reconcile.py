import contextlib
import time
from collections.abc import Callable, Generator, Iterable
from collections.abc import Set as AbstractSet
from contextlib import AbstractContextManager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import Any, Protocol, assert_never

from . import bond
from .adapter.rights import PACKAGE
from .model import (
    ADMIN,
    COMPANION,
    DIALER,
    NAMESPACES,
    SCOPES,
    ZEN_MODE,
    ZEN_MODE_ETAG,
    Action,
    ActivateAdmin,
    AddRoleHolder,
    AddWifi,
    AllowListener,
    AppOpKey,
    AppState,
    DeactivateAdmin,
    Desired,
    Disable,
    Enable,
    EnableBluetooth,
    Finding,
    Grant,
    Install,
    Namespace,
    Observed,
    Package,
    PanelState,
    PermissionKey,
    Phase,
    PutSetting,
    Reason,
    RemoveRoleHolder,
    RemoveWifi,
    Revoke,
    Scope,
    SetAppOp,
    SetDnd,
    SetInputMethod,
    SetPanel,
    SettingKey,
    Uninstall,
    ZenState,
    diff,
)
from .parse import (
    PackagePermissions,
    parse_admins,
    parse_appop,
    parse_in_call,
    parse_listeners,
    parse_package_names,
    parse_package_versions,
    parse_panel,
    parse_permissions,
    parse_role_holders,
    parse_settings_get,
    parse_settings_list,
    parse_suggestions,
    parse_zen_mode,
)
from .tell import Ends

USER = "0"
NOBODY_UID = "9999"
# NotificationManagerService writes the listener setting 250 ms after a grant.
LISTENER_SAVE = 0.5
# DevicePolicyManagerService drops an admin only after the admin receives DEVICE_ADMIN_DISABLED.
ADMIN_REMOVAL = 5.0
ADMIN_POLL = 0.2
DEACTIVATE = f"{COMPANION}/.DeactivateReceiver"
IN_CALL = "the phone has a call, and a new companion would lose it"


class CommandFailed(Exception):
    pass


@contextlib.contextmanager
def _idle(in_call: Callable[[], bool]) -> Generator[None]:
    if in_call():
        raise CommandFailed(IN_CALL)
    yield


type Guard = Callable[[Callable[[], bool]], AbstractContextManager[None]]
WITHOUT_CALLS: ContextVar[Guard] = ContextVar("WITHOUT_CALLS", default=_idle)


class RunFailed(CommandFailed):
    def __init__(self, message: str, findings: list[Finding]):
        super().__init__(message)
        self.findings = findings


@dataclass(frozen=True)
class Outcome:
    findings: list[Finding]
    differed: frozenset[str] = frozenset()
    fixed: frozenset[str] = frozenset()
    observed: bool = True
    bonds: bond.Bonds | None = None


class Phone(Protocol):
    def shell(self, *args: str) -> str: ...

    def shell_stdin(self, *args: str) -> str: ...

    def install(self, apk: Path) -> None: ...

    def set_panel(self, on: bool) -> None: ...


def read_apps(phone: Phone) -> dict[Package, AppState]:
    def listing(*flags: str) -> str:
        return phone.shell("pm", "list", "packages", "--user", USER, *flags)

    versions = parse_package_versions(listing("--show-versioncode"))
    disabled = parse_package_names(listing("-d"))
    third_party = parse_package_names(listing("-3"))
    return {
        package: AppState(version, package not in disabled, package in third_party)
        for package, version in versions.items()
    }


def read_settings(phone: Phone, namespace: Namespace) -> dict[SettingKey, str]:
    return parse_settings_list(
        namespace, phone.shell("settings", "--user", USER, "list", namespace)
    )


def read_input_method(phone: Phone) -> str | None:
    return parse_settings_get(
        phone.shell("settings", "--user", USER, "get", "secure", "default_input_method")
    )


def read_listeners(phone: Phone) -> frozenset[str]:
    return parse_listeners(
        phone.shell(
            "settings",
            "--user",
            USER,
            "get",
            "secure",
            "enabled_notification_listeners",
        )
    )


def read_admin(phone: Phone) -> bool:
    return ADMIN in parse_admins(phone.shell("dumpsys", "device_policy"))


def read_dialers(phone: Phone) -> frozenset[Package]:
    try:
        holders = phone.shell("cmd", "role", "get-role-holders", "--user", USER, DIALER)
    except CommandFailed as e:
        if str(e) != "Unknown command: get-role-holders":
            raise
        if phone.shell("am", "get-current-user").strip() != USER:
            raise CommandFailed("Telecom needs user 0 to be active") from e
        dialer = phone.shell("telecom", "get-default-dialer").strip()
        if dialer == "null":
            return frozenset()
        if not PACKAGE.fullmatch(dialer):
            raise ValueError(f"Telecom returned no dialer package: {dialer!r}")
        return frozenset({Package(dialer)})
    return parse_role_holders(holders)


def read_in_call(phone: Phone) -> bool:
    return parse_in_call(phone.shell("dumpsys", "telephony.registry"))


def read_panel(phone: Phone) -> PanelState:
    return parse_panel(phone.shell("dumpsys", "SurfaceFlinger", "--displays"))


def read_dnd(phone: Phone) -> ZenState:
    return parse_zen_mode(phone.shell("settings", "--user", USER, "get", *ZEN_MODE))


def read_bluetooth(phone: Phone) -> bool | None:
    try:
        value = phone.shell("settings", "get", "global", "bluetooth_on").strip()
    except (CommandFailed, ValueError, OSError):
        return None
    return {"1": True, "0": False}.get(value)


def phone_bonds(phone: Phone) -> bond.Bonds:
    address = phone.shell("settings", "get", "secure", "bluetooth_address")
    return bond.parse_bonds(address, phone.shell("dumpsys", "bluetooth_manager"))


def read_bonds(
    phone: Phone, observed: Observed, failed: list[Finding]
) -> bond.Bonds | None:
    if not observed.bluetooth:
        return None
    try:
        return phone_bonds(phone)
    except (CommandFailed, ValueError, OSError):
        failed.append(Finding("audioLink.bond", Reason.COMMAND_FAILED))
        return None


def read_suggestions(phone: Phone) -> frozenset[str]:
    return frozenset(parse_suggestions(phone.shell("cmd", "wifi", "list-suggestions")))


def read_permissions(phone: Phone, package: Package) -> PackagePermissions:
    return parse_permissions(package, phone.shell("dumpsys", "package", package))


def read_appop(phone: Phone, package: Package, op: str) -> dict[AppOpKey, str]:
    def get(target: str) -> str:
        return phone.shell("cmd", "appops", "get", "--user", USER, target, op)

    modes = parse_appop(op, get(package))
    default = modes.default
    if default is None and None in (modes.uid, modes.package):
        default = parse_appop(op, get(NOBODY_UID)).default
    current: dict[Scope, str | None] = {
        "uid": modes.uid or default,
        "package": modes.package or default,
    }
    return {(package, scope, op): mode for scope, mode in current.items() if mode}


def observe(phone: Phone, desired: Desired) -> Observed:
    apps = read_apps(phone)
    permissions: dict[PermissionKey, bool] = {}
    install_permissions: set[PermissionKey] = set()
    for package in dict.fromkeys([*(p for p, _ in desired.permissions), COMPANION]):
        if package in apps:
            held = read_permissions(phone, package)
            for permission, granted in held.runtime.items():
                permissions[(package, permission)] = granted
            install_permissions |= {(package, p) for p in held.install}
    appops: dict[AppOpKey, str] = {}
    unreadable_appops: dict[AppOpKey, str] = {}
    for package, op in dict.fromkeys(
        (package, op) for package, _, op in desired.appops
    ):
        if package not in apps:
            continue
        try:
            appops |= read_appop(phone, package, op)
        except CommandFailed as e:
            unreadable_appops |= {(package, scope, op): str(e) for scope in SCOPES}
    settings: dict[SettingKey, str] = {}
    for ns in dict.fromkeys(ns for ns, _ in desired.settings):
        settings |= read_settings(phone, ns)
    return Observed(
        apps=apps,
        permissions=permissions,
        install_permissions=install_permissions,
        appops=appops,
        unreadable_appops=unreadable_appops,
        settings=settings,
        input_method=read_input_method(phone) if desired.input_method else None,
        panel=read_panel(phone) if desired.panel else None,
        dnd=read_dnd(phone) if desired.dnd else None,
        wifi=read_suggestions(phone) if desired.wifi else frozenset(),
        listeners=read_listeners(phone) if desired.listener else frozenset(),
        bluetooth=read_bluetooth(phone) if desired.radio_name else None,
        admin_active=read_admin(phone),
        dialers=read_dialers(phone)
        if desired.calls or COMPANION in apps
        else frozenset(),
    )


def snapshot(phone: Phone, packages: Iterable[Package]) -> dict[str, Any]:
    apps = {
        package: {"state": "installed" if state.enabled else "disabled"}
        for package, state in sorted(read_apps(phone).items())
    }
    permissions = {
        package: {
            permission: "grant" if granted else "deny"
            for permission, granted in sorted(
                read_permissions(phone, package).runtime.items()
            )
        }
        for package in packages
        if package in apps
    }
    settings: dict[str, dict[str, str]] = {}
    for ns in NAMESPACES:
        for (_, key), value in read_settings(phone, ns).items():
            if (ns, key) not in (ZEN_MODE, ZEN_MODE_ETAG):
                settings.setdefault(ns, {})[key] = value
    return {
        "apps": apps,
        "permissions": permissions,
        "inputMethod": read_input_method(phone),
        "settings": settings,
        "panel": read_panel(phone),
        "dnd": read_dnd(phone),
    }


def plan(
    phone: Phone, desired: Desired, ends: Ends | None = None
) -> dict[str, list[dict[str, Any]]]:
    observed = observe(phone, desired)
    actions, findings = diff(desired, observed)
    if desired.radio_name:
        bonds = read_bonds(phone, observed, findings)
        findings += bond.findings(bonds, ends)
    return {
        "actions": [
            {
                "action": a.verb,
                "path": a.path,
                "current": a.current,
                "desired": a.desired,
            }
            for a in actions
        ],
        "findings": [asdict(f) for f in findings],
    }


def apply(phone: Phone, action: Action) -> None:
    match action:
        case Install(package, apk) if package == COMPANION:
            with WITHOUT_CALLS.get()(partial(read_in_call, phone)):
                phone.install(apk.path)
        case Install(_, apk):
            phone.install(apk.path)
        case Uninstall(package):
            phone.shell("pm", "uninstall", "--user", USER, package)
        case Enable(package):
            phone.shell("pm", "enable", "--user", USER, package)
        case Disable(package):
            phone.shell("pm", "disable-user", "--user", USER, package)
        case Grant(package, permission):
            phone.shell("pm", "grant", "--user", USER, package, permission)
        case Revoke(package, permission):
            phone.shell("pm", "revoke", "--user", USER, package, permission)
        case SetAppOp(package, scope, op, mode):
            uid = ["--uid"] if scope == "uid" else []
            phone.shell("cmd", "appops", "set", "--user", USER, *uid, package, op, mode)
            phone.shell("cmd", "appops", "write-settings")
        case AllowListener(component):
            phone.shell("cmd", "notification", "allow_listener", component, USER)
            time.sleep(LISTENER_SAVE)
        case ActivateAdmin():
            phone.shell("dpm", "set-active-admin", "--user", USER, ADMIN)
        case DeactivateAdmin():
            phone.shell(
                "am",
                "broadcast",
                "--user",
                USER,
                "--include-stopped-packages",
                "-n",
                DEACTIVATE,
            )
            deadline = time.monotonic() + ADMIN_REMOVAL
            while read_admin(phone):
                if time.monotonic() >= deadline:
                    raise CommandFailed(f"{ADMIN} is still active")
                time.sleep(ADMIN_POLL)
        case AddRoleHolder(role, package):
            phone.shell("cmd", "role", "add-role-holder", "--user", USER, role, package)
        case RemoveRoleHolder(role, package):
            phone.shell(
                "cmd", "role", "remove-role-holder", "--user", USER, role, package
            )
        case SetInputMethod(component):
            phone.shell("ime", "enable", "--user", USER, component)
            phone.shell("ime", "set", "--user", USER, component)
        case PutSetting(namespace, key, value):
            phone.shell("settings", "--user", USER, "put", namespace, key, value)
        case SetDnd(state):
            phone.shell("cmd", "notification", "set_dnd", state)
        case SetPanel(state):
            phone.set_panel(state == "on")
        case EnableBluetooth():
            phone.shell("cmd", "bluetooth_manager", "enable")
        case AddWifi(network=network):
            psk = [network.psk] if network.psk else []
            phone.shell_stdin(
                "cmd",
                "wifi",
                "add-suggestion",
                network.ssid or "",
                network.security,
                *psk,
            )
        case RemoveWifi(ssid):
            phone.shell_stdin("cmd", "wifi", "remove-suggestion", ssid)
        case _:
            assert_never(action)


def _apply_all(phone: Phone, actions: list[Action]) -> list[Finding]:
    failed: list[Finding] = []
    skip: set[str] = set()
    for action in actions:
        if action.path in skip:
            continue
        try:
            apply(phone, action)
        except (CommandFailed, ValueError, OSError) as e:
            skip.add(action.path)
            if isinstance(action, AddWifi):
                skip.add(RemoveWifi.path)
            failed.append(
                Finding(
                    action.path,
                    Reason.COMMAND_FAILED,
                    action.current,
                    action.desired,
                    None if isinstance(action, EnableBluetooth) else str(e),
                )
            )
    return failed


def reconcile(
    phone: Phone, desired: Desired, ends: Ends | None = None
) -> list[Finding]:
    outcome = reconcile_run(phone, desired)
    if desired.radio_name:
        return outcome.findings + bond.findings(outcome.bonds, ends)
    return outcome.findings


def _panel(phone: Phone, desired: Desired, skip: AbstractSet[str]) -> list[Action]:
    if desired.panel is None or SetPanel.path in skip:
        return []
    current = read_panel(phone)
    return [] if current == desired.panel else [SetPanel(desired.panel, current)]


def reconcile_run(
    phone: Phone, desired: Desired, hold: frozenset[str] = frozenset()
) -> Outcome:
    failed: list[Finding] = []
    try:
        return _run(phone, desired, hold, failed)
    except (CommandFailed, ValueError, OSError) as e:
        raise RunFailed(str(e), failed) from e


def _run(
    phone: Phone, desired: Desired, hold: frozenset[str], failed: list[Finding]
) -> Outcome:
    early = _panel(phone, desired, hold)
    failed += _apply_all(phone, early)
    skip = hold | {f.path for f in failed}
    observed = observe(phone, desired)
    actions, findings = diff(desired, observed)
    applied = {a.path for a in early}
    differed = frozenset(applied | {a.path for a in actions})
    held = [
        Finding(a.path, Reason.REVERTED, a.current, a.desired)
        for a in actions
        if a.path in hold
    ]
    actions = [a for a in actions if a.path not in skip]
    if not actions:
        bonds = read_bonds(phone, observed, failed)
        return Outcome(
            held + failed + findings, differed, frozenset(applied - skip), bonds=bonds
        )
    for phase in Phase:
        todo = [a for a in actions if a.phase is phase]
        if phase is Phase.PANEL:
            todo = _panel(phone, desired, skip)
        applied |= {a.path for a in todo}
        failed += _apply_all(phone, todo)
        if todo and phase in (Phase.APPS, Phase.ROLES):
            actions, _ = diff(desired, observe(phone, desired))
            actions = [a for a in actions if a.path not in hold]
    final = observe(phone, desired)
    actions, findings = diff(desired, final)
    bonds = (
        None if EnableBluetooth.path in applied else read_bonds(phone, final, failed)
    )
    actions = [a for a in actions if a.path not in hold]
    failed_paths = {f.path for f in failed}
    remaining = {a.path for a in actions} | failed_paths
    return Outcome(
        held
        + failed
        + findings
        + [
            Finding(a.path, Reason.DIFFERS, a.current, a.desired)
            for a in actions
            if a.path not in failed_paths
        ],
        differed,
        frozenset(applied - remaining),
        bonds=bonds,
    )
