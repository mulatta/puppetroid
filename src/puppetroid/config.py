import re
from typing import Any

from .model import NAMESPACES, Desired, Namespace, SettingKey

DEVICE_NAME = re.compile(r"[a-z][a-z0-9_]*")


class ConfigError(Exception):
    pass


def _object(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: expected an object")
    return value


def _settings(value: Any, where: str) -> dict[SettingKey, str]:
    settings: dict[SettingKey, str] = {}
    for ns, entries in _object(value, where).items():
        if ns not in NAMESPACES:
            raise ConfigError(f"{where}.{ns}: unknown namespace")
        namespace: Namespace = ns
        for key, v in _object(entries, f"{where}.{ns}").items():
            if not isinstance(v, str):
                raise ConfigError(f"{where}.{ns}.{key}: expected a string")
            settings[(namespace, key)] = v
    return settings


def _device(value: Any, where: str) -> Desired:
    fields = _object(value, where)
    unknown = fields.keys() - {"settings"}
    if unknown:
        raise ConfigError(f"{where}: unsupported fields {sorted(unknown)}")
    return Desired(settings=_settings(fields.get("settings", {}), f"{where}.settings"))


def parse_config(value: Any) -> dict[str, Desired]:
    top = _object(value, "config")
    if top.get("version") != 1:
        raise ConfigError(f"config: unsupported version {top.get('version')!r}")
    devices: dict[str, Desired] = {}
    for name, device in _object(top.get("devices", {}), "devices").items():
        if not DEVICE_NAME.fullmatch(name):
            raise ConfigError(f"devices.{name}: name must match {DEVICE_NAME.pattern}")
        devices[name] = _device(device, f"devices.{name}")
    return devices
