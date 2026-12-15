from .model import Namespace, SettingKey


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
