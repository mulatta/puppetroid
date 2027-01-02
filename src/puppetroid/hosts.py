import json
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigError


@dataclass(frozen=True)
class Host:
    ssh: str


@dataclass(frozen=True)
class Hosts:
    path: Path
    hosts: dict[str, Host]
    default: str | None = None

    def pick(self, name: str | None) -> Host | None:
        if name is None:
            return None if self.default is None else self.hosts[self.default]
        if name not in self.hosts:
            names = ", ".join(sorted(self.hosts)) or "none"
            raise ConfigError(f"{self.path}: no host {name!r}; it names {names}")
        return self.hosts[name]


def hosts_path() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(config) if os.path.isabs(config) else Path.home() / ".config"
    return base / "puppetroid" / "hosts.json"


def _host(name: str, raw: object) -> Host:
    if not isinstance(raw, dict) or raw.keys() != {"ssh"}:
        raise ConfigError(f"host {name!r} is not an object with only ssh")
    ssh = raw["ssh"]
    if not isinstance(ssh, str) or not ssh or ssh.startswith("-"):
        raise ConfigError(
            f"the ssh of host {name!r} is not a destination such as user@host"
        )
    return Host(ssh)


def parse_hosts(path: Path, raw: object) -> Hosts:
    if not isinstance(raw, dict) or not raw.keys() <= {"default", "hosts"}:
        raise ConfigError("it is not an object with default and hosts")
    hosts = raw.get("hosts", {})
    if not isinstance(hosts, dict):
        raise ConfigError("hosts is not an object")
    parsed = {name: _host(name, entry) for name, entry in hosts.items()}
    default = raw.get("default")
    if default is not None and (not isinstance(default, str) or default not in hosts):
        raise ConfigError(f"default {default!r} is not one of hosts")
    return Hosts(path, parsed, default)


def load_hosts(path: Path) -> Hosts:
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        return Hosts(path, {})
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}: {e}") from None
    try:
        return parse_hosts(path, raw)
    except ConfigError as e:
        raise ConfigError(f"{path}: {e}") from None


def over_ssh(host: Host, argv: list[str]) -> list[str]:
    return ["ssh", host.ssh, shlex.join(["puppetroid-owner", "--local", *argv])]
