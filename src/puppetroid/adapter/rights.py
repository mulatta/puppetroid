import re
import tomllib
from pathlib import Path
from typing import Any

from .access import Adapter, Channel, Grant, Grants
from .screen import resource_id

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*")
RESOURCE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


class ConfigError(Exception):
    pass


def table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: expected an object")
    return value


def fields(value: Any, where: str, known: set[str]) -> dict[str, Any]:
    given = table(value, where)
    unknown = given.keys() - known
    if unknown:
        raise ConfigError(f"{where}: unsupported fields {sorted(unknown)}")
    return given


def string(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{where}: expected a string")
    return value


def _resource_ids(value: Any, where: str, app: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    for i, name in enumerate(value):
        if not RESOURCE_NAME.fullmatch(string(name, f"{where}[{i}]")):
            raise ConfigError(
                f"{where}[{i}]: {name!r} is not a resource ID without its <app>:id/"
            )
    return frozenset(resource_id(app, name) for name in value)


def package(value: Any, where: str) -> str:
    if not PACKAGE.fullmatch(string(value, where)):
        raise ConfigError(f"{where}: {value!r} is not a package name")
    return value


def grant(value: Any, where: str) -> Grant:
    given = fields(value, where, {"app", "tap", "text"})
    app = package(given.get("app"), f"{where}.app")
    return Grant(
        app,
        _resource_ids(given.get("tap", []), f"{where}.tap", app),
        _resource_ids(given.get("text", []), f"{where}.text", app),
    )


def read_rights(adapter: str, path: Path) -> Adapter:
    where = path.name
    try:
        file = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{where}: {e}") from None
    given = fields(file, where, {"app", "claims", "macro"})
    app = given.get("app")
    if app is not None:
        package(app, f"{where}: app")
    channels = _channels(given.get("claims", []), f"{where}: claims")
    macros = table(given.get("macro", {}), f"{where}: macro")
    needs = [f"macro.{name}" for name in sorted(macros)]
    if Channel.NOTIFICATIONS in channels:
        needs.insert(0, "claims.notifications")
    if app is None and needs:
        raise ConfigError(f"{where}: the file has to set app for {', '.join(needs)}")
    grants = {
        name: grant(
            {"app": app} | fields(ids, f"{where}: macro.{name}", {"tap", "text"}),
            f"{where}: macro.{name}",
        )
        for name, ids in macros.items()
    }
    claims = {
        f"notifications/{app}" if channel is Channel.NOTIFICATIONS else channel.value
        for channel in channels
    }
    return Adapter(
        adapter, channels, frozenset(claims), Grants(grants) if grants else None
    )


def _channels(value: Any, where: str) -> frozenset[Channel]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    known = [channel.value for channel in Channel]
    for i, claim in enumerate(value):
        if claim not in known:
            raise ConfigError(f"{where}[{i}]: {claim!r} is not one of {known}")
    return frozenset(Channel(claim) for claim in value)
