import pwd
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .config import Adapter, ConfigError

ROOT = 0

type Lookup = Callable[[str], int]


@dataclass(frozen=True)
class AdapterUser:
    adapter: str


@dataclass(frozen=True)
class ClientToken:
    client: str


type Holder = AdapterUser | ClientToken


def label(peer: Holder) -> str:
    match peer:
        case AdapterUser(adapter):
            return f"adapter:{adapter}"
        case ClientToken(client):
            return f"client:{client}"


@dataclass(frozen=True)
class Peers:
    own: int
    adapters: Mapping[int, str]
    gateway: int | None = None

    def identify(self, uid: int) -> AdapterUser | None:
        adapter = self.adapters.get(uid)
        return None if adapter is None else AdapterUser(adapter)


def uid_of(user: str) -> int:
    return pwd.getpwnam(user).pw_uid


def resolve(
    adapters: Mapping[str, Adapter],
    own: int,
    uid_of: Lookup = uid_of,
    gateway: str | None = None,
) -> Peers:
    known: dict[int, str] = {}
    for name, adapter in sorted(adapters.items()):
        where = f"adapters.{name}.user"
        try:
            uid = uid_of(adapter.user)
        except KeyError:
            raise ConfigError(
                f"{where}: this host has no user {adapter.user!r}"
            ) from None
        if uid in (ROOT, own):
            raise ConfigError(
                f"{where}: {adapter.user!r} is root or the owner's own user, "
                "and an adapter runs as a user of its own"
            )
        if uid in known:
            raise ConfigError(
                f"{where}: adapter {known[uid]!r} already runs as {adapter.user!r}"
            )
        known[uid] = name
    return Peers(own, known, _gateway(gateway, own, known, uid_of))


def _gateway(
    user: str | None,
    own: int,
    adapters: Mapping[int, str],
    uid_of: Lookup,
) -> int | None:
    if user is None:
        return None
    try:
        uid = uid_of(user)
    except KeyError:
        raise ConfigError(f"gateway: this host has no user {user!r}") from None
    if uid in (ROOT, own) or uid in adapters:
        raise ConfigError(
            f"gateway: {user!r} is root, the owner or an adapter's user, "
            "and the gateway runs as a user of its own"
        )
    return uid
