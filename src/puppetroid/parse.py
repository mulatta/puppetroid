from .model import Namespace, Package, SettingKey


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
