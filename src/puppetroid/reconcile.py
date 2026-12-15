from pathlib import Path
from typing import Protocol, assert_never

from .model import (
    Action,
    AppState,
    Desired,
    Disable,
    Enable,
    Finding,
    Grant,
    Install,
    Namespace,
    Observed,
    Package,
    PermissionKey,
    Phase,
    PutSetting,
    Reason,
    Revoke,
    SetInputMethod,
    SettingKey,
    Uninstall,
    diff,
)
from .parse import (
    PackagePermissions,
    parse_package_names,
    parse_package_versions,
    parse_permissions,
    parse_settings_get,
    parse_settings_list,
)

USER = "0"


class CommandFailed(Exception):
    pass


class Phone(Protocol):
    def shell(self, *args: str) -> str: ...

    def install(self, apk: Path) -> None: ...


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


def read_permissions(phone: Phone, package: Package) -> PackagePermissions:
    return parse_permissions(package, phone.shell("dumpsys", "package", package))


def observe(phone: Phone, desired: Desired) -> Observed:
    needs_apps = desired.apps or desired.unlisted == "remove" or desired.permissions
    apps = read_apps(phone) if needs_apps else {}
    permissions: dict[PermissionKey, bool] = {}
    install_permissions: set[PermissionKey] = set()
    for package in dict.fromkeys(package for package, _ in desired.permissions):
        if package in apps:
            held = read_permissions(phone, package)
            for permission, granted in held.runtime.items():
                permissions[(package, permission)] = granted
            install_permissions |= {(package, p) for p in held.install}
    settings: dict[SettingKey, str] = {}
    for ns in dict.fromkeys(ns for ns, _ in desired.settings):
        settings |= read_settings(phone, ns)
    return Observed(
        apps=apps,
        permissions=permissions,
        install_permissions=install_permissions,
        settings=settings,
        input_method=read_input_method(phone) if desired.input_method else None,
    )


def apply(phone: Phone, action: Action) -> None:
    match action:
        case Install(apk=apk):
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
        case SetInputMethod(component):
            phone.shell("ime", "enable", "--user", USER, component)
            phone.shell("ime", "set", "--user", USER, component)
        case PutSetting(namespace, key, value):
            phone.shell("settings", "--user", USER, "put", namespace, key, value)
        case _:
            assert_never(action)


def _apply_all(phone: Phone, actions: list[Action]) -> list[Finding]:
    failed: list[Finding] = []
    for action in actions:
        if action.path in {f.path for f in failed}:
            continue
        try:
            apply(phone, action)
        except CommandFailed as e:
            failed.append(
                Finding(
                    action.path,
                    Reason.COMMAND_FAILED,
                    action.current,
                    action.desired,
                    str(e),
                )
            )
    return failed


def reconcile(phone: Phone, desired: Desired) -> list[Finding]:
    actions, findings = diff(desired, observe(phone, desired))
    if not actions:
        return findings
    failed: list[Finding] = []
    for phase in Phase:
        todo = [a for a in actions if a.phase is phase]
        failed += _apply_all(phone, todo)
        if todo and phase is Phase.APPS:
            actions, _ = diff(desired, observe(phone, desired))
    actions, findings = diff(desired, observe(phone, desired))
    failed_paths = {f.path for f in failed}
    return (
        failed
        + findings
        + [
            Finding(a.path, Reason.DIFFERS, a.current, a.desired)
            for a in actions
            if a.path not in failed_paths
        ]
    )
