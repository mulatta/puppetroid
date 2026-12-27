import re
from dataclasses import dataclass

from .model import Namespace, Package, PanelState, Permission, SettingKey, ZenState


def parse_settings_list(namespace: Namespace, text: str) -> dict[SettingKey, str]:
    settings: dict[SettingKey, str] = {}
    last: SettingKey | None = None
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            last = (namespace, key)
            settings[last] = value
        elif last is not None:
            settings[last] += "\n" + line
    return settings


def parse_settings_get(text: str) -> str | None:
    value = text.strip()
    return None if value == "null" else value


def parse_listeners(text: str) -> frozenset[str]:
    value = parse_settings_get(text)
    return frozenset(value.split(":")) if value else frozenset()


def parse_role_holders(text: str) -> frozenset[Package]:
    return frozenset(Package(holder) for holder in text.strip().split(";") if holder)


def parse_in_call(text: str) -> bool:
    states = re.findall(r"\bmCallState=(\d+)", text)
    if not states:
        raise ValueError("dumpsys telephony.registry names no call state")
    return any(state != "0" for state in states)


def parse_panel(text: str) -> PanelState:
    modes = [
        line.strip().removeprefix("powerMode=")
        for line in text.splitlines()
        if line.strip().startswith("powerMode=")
    ]
    if not modes:
        raise ValueError("dumpsys SurfaceFlinger lists no display")
    return "off" if all(mode.upper() == "OFF" for mode in modes) else "on"


ZEN_MODES: dict[str, ZenState] = {
    "0": "off",
    "1": "priority",
    "2": "none",
    "3": "alarms",
}


def parse_zen_mode(text: str) -> ZenState:
    value = text.strip()
    if value not in ZEN_MODES:
        raise ValueError(f"zen_mode is {value!r}, not one of {list(ZEN_MODES)}")
    return ZEN_MODES[value]


ADMIN_ENTRY = re.compile(r"[\w.]+/[\w.$]+:")


def parse_admins(text: str) -> frozenset[str]:
    admins: set[str] = set()
    depth: int | None = None
    lines = iter(text.splitlines())
    for line in lines:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if depth is None:
            if re.fullmatch(
                r"Enabled Device Admins \(User 0, provisioningState: [0-9]+\):",
                stripped,
            ):
                depth = indent + 2
            continue
        if not stripped:
            following = next((row.strip() for row in lines if row.strip()), "")
            if ADMIN_ENTRY.fullmatch(following):
                raise ValueError(
                    "dumpsys device_policy has a gap in the admin list for user 0"
                )
            return frozenset(admins)
        component = ADMIN_ENTRY.fullmatch(stripped)
        if indent == depth and component:
            admins.add(stripped.removesuffix(":"))
        elif (
            admins
            and indent == depth
            and stripped.startswith("Removing Device Admins (User 0): ")
        ):
            continue
        elif not admins or indent <= depth or component:
            raise ValueError(
                "dumpsys device_policy has an invalid admin list for user 0"
            )
    raise ValueError("dumpsys device_policy has no complete admin list for user 0")


def parse_suggestions(text: str) -> set[str]:
    lines = text.splitlines()
    if not lines or lines[0].startswith("No suggestions"):
        return set()
    return {line.rsplit(None, 1)[0] for line in lines[1:] if line.strip()}


def parse_package_names(text: str) -> set[Package]:
    return {
        Package(line.removeprefix("package:").split()[0])
        for line in text.splitlines()
        if line.startswith("package:")
    }


def parse_package_versions(text: str) -> dict[Package, int]:
    versions: dict[Package, int] = {}
    for line in text.splitlines():
        if line.startswith("package:"):
            package, version = line.removeprefix("package:").split()[:2]
            versions[Package(package)] = int(version.removeprefix("versionCode:"))
    return versions


@dataclass(frozen=True)
class PackagePermissions:
    runtime: dict[Permission, bool]
    install: frozenset[Permission]


def parse_permissions(package: Package, text: str) -> PackagePermissions:
    runtime: dict[Permission, bool] = {}
    install: set[Permission] = set()
    section = ""
    in_entry = in_user = in_runtime = in_install = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            section = stripped
            in_entry = False
        elif indent == 2:
            in_entry = (
                section == "Packages:" and stripped.startswith(f"Package [{package}]")
            ) or (section == "Shared users:" and stripped.startswith("SharedUser ["))
            in_user = in_runtime = in_install = False
        elif not in_entry:
            continue
        elif indent == 4:
            if stripped.startswith("User "):
                in_user = stripped.startswith("User 0:")
            in_install = stripped == "install permissions:"
            in_runtime = False
        elif indent == 6 and in_install:
            name, _, rest = stripped.partition(": granted=")
            if rest.startswith("true"):
                install.add(Permission(name))
        elif indent == 6:
            in_runtime = in_user and stripped == "runtime permissions:"
        elif indent == 8 and in_runtime:
            name, _, rest = stripped.partition(": granted=")
            runtime[Permission(name)] = rest.startswith("true")
    return PackagePermissions(runtime, frozenset(install))


@dataclass(frozen=True)
class AppOpModes:
    uid: str | None
    package: str | None
    default: str | None


def parse_appop(op: str, text: str) -> AppOpModes:
    modes: dict[str, str] = {}
    for line in text.splitlines():
        entry = line.split(";")[0].strip()
        for prefix, key in (
            (f"Uid mode: {op}: ", "uid"),
            (f"{op}: ", "package"),
            ("Default mode: ", "default"),
        ):
            if entry.startswith(prefix):
                modes[key] = entry.removeprefix(prefix)
                break
    return AppOpModes(modes.get("uid"), modes.get("package"), modes.get("default"))
