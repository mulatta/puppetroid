import json
import os
import re
import stat
import subprocess
from collections.abc import Container
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard
from urllib.parse import urlsplit

from .failure import Failure

KINDS = ("chat", "screen", "calls")
SERVICES = "services"
PLACE = "~/.config/puppetroid/services.json"
EXAMPLE = (
    '{"services": {"NAME": {"kind": "screen", "url": "http://HOST:PORT",'
    ' "token": {"file": "/PATH"}}}}'
)
NAME = re.compile("[a-z][a-z0-9-]*")
TOKEN = re.compile("[\x21-\x7e]+")
COMMAND_S = 120
OTHERS_READ = stat.S_IRGRP | stat.S_IROTH


class ConfigError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class TokenFile:
    path: Path


@dataclass(frozen=True, slots=True)
class TokenCommand:
    argv: tuple[str, ...]


type TokenSource = TokenFile | TokenCommand


@dataclass(frozen=True, slots=True)
class Address:
    url: str
    tls: bool
    host: str
    port: int | None
    path: str


@dataclass(frozen=True, slots=True)
class Service:
    name: str
    kind: str
    address: Address
    token: TokenSource


def services_path() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(config) if os.path.isabs(config) else Path.home() / ".config"
    return base / "puppetroid" / "services.json"


def state_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME", "")
    base = Path(state) if os.path.isabs(state) else Path.home() / ".local" / "state"
    return base / "puppetroid"


def load_services(path: Path, commands: Container[str] = ()) -> dict[str, Service]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(
            f"{path} does not exist. It names each service, as {EXAMPLE}"
        ) from None
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}: {e}") from None
    if not isinstance(raw, dict) or raw.keys() != {SERVICES}:
        raise ConfigError(f"{path}: it is not an object with only {SERVICES}")
    entries = raw[SERVICES]
    if not isinstance(entries, dict):
        raise ConfigError(f"{path}: {SERVICES} is not an object")
    try:
        for name in entries:
            if not NAME.fullmatch(name) or name == SERVICES or name in commands:
                raise ConfigError(
                    f"{name!r} cannot name a service. A name has lower-case letters,"
                    " digits and hyphens, starts with a letter, and is no command of"
                    " puppetroid"
                )
        return {name: _service(name, entry) for name, entry in entries.items()}
    except ConfigError as e:
        raise ConfigError(f"{path}: {e}") from None


def read_token(source: TokenSource) -> str:
    match source:
        case TokenFile(path):
            try:
                with path.open("rb") as file:
                    mode = os.fstat(file.fileno()).st_mode
                    given = file.read()
            except OSError as e:
                raise Failure(
                    f"cannot read the token file {path}: {e.strerror}"
                ) from None
            if stat.S_ISREG(mode) and mode & OTHERS_READ:
                raise Failure(
                    f"others can read the token file {path}. Run chmod 600 on it, and"
                    " ask for a new token if somebody else uses this machine"
                )
        case TokenCommand(argv):
            given = _output(argv)
    token = given.decode(errors="replace").strip()
    if not TOKEN.fullmatch(token):
        raise Failure("the token is not one word of ASCII characters")
    if isinstance(source, TokenCommand) and any(token in word for word in source.argv):
        raise Failure(
            "the token is written into the configuration, in its command, and other"
            " programs on this machine could read it there while the command ran. Ask"
            " the operator of the service for a new token, and keep it in a file that"
            " only you can read, or in a password store"
        )
    return token


def _output(argv: tuple[str, ...]) -> bytes:
    try:
        done = subprocess.run(
            argv,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=COMMAND_S,
        )
    except subprocess.TimeoutExpired:
        raise Failure(
            f"the token command did not end within {COMMAND_S} seconds"
        ) from None
    except OSError as e:
        raise Failure(f"cannot run the token command: {e.strerror}") from None
    if done.returncode != 0:
        raise Failure(
            f"the token command ended with {done.returncode}. Run it by hand to see why"
        )
    return done.stdout


def _service(name: str, entry: object) -> Service:
    if not isinstance(entry, dict) or entry.keys() != {"kind", "url", "token"}:
        raise ConfigError(f"{name} is not an object with only kind, url and token")
    if entry["kind"] not in KINDS:
        raise ConfigError(f"the kind of {name} is not one of {', '.join(KINDS)}")
    return Service(
        name, entry["kind"], _address(name, entry["url"]), _source(name, entry["token"])
    )


def _address(name: str, given: object) -> Address:
    refused = ConfigError(
        f"the url of {name} is not http://HOST:PORT or https://HOST:PORT, with a path"
        " or without one, and with no user, password or query"
    )
    if not isinstance(given, str) or not TOKEN.fullmatch(given):
        raise refused
    try:
        parts = urlsplit(given)
        port = parts.port
    except ValueError:
        raise refused from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or port == 0
        or any(mark in given for mark in "@?#")
    ):
        raise refused
    path = parts.path.rstrip("/")
    return Address(
        given.rstrip("/"), parts.scheme == "https", parts.hostname, port, path
    )


def _source(name: str, given: object) -> TokenSource:
    match given:
        case {"file": path, **rest} if not rest and _is_word(path):
            path = os.path.expanduser(path)
            if os.path.isabs(path):
                return TokenFile(Path(path))
        case {"command": [_, *_] as words, **rest} if not rest:
            argv = tuple(word for word in words if _is_word(word))
            if len(argv) == len(words):
                return TokenCommand(argv)
    raise ConfigError(
        f"the token of {name} is neither"
        ' {"file": "/PATH"} nor {"command": ["PROGRAM", "ARGUMENT"]}, or one of them'
        " holds a character that no path or argument can hold. A token is never"
        " written into this file"
    )


def _is_word(given: object) -> TypeGuard[str]:
    try:
        return isinstance(given, str) and b"\0" not in os.fsencode(given)
    except UnicodeEncodeError:
        return False
