import pwd
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .config import Adapter, ConfigError

ROOT = 0

type Lookup = Callable[[str], int]


@dataclass(frozen=True)
class Cli:
    pass


@dataclass(frozen=True)
class AdapterUser:
    adapter: str


type Peer = Cli | AdapterUser


@dataclass(frozen=True)
class Peers:
    own: int
    adapters: Mapping[int, str]

    def identify(self, uid: int) -> Peer | None:
        if uid in (ROOT, self.own):
            return Cli()
        adapter = self.adapters.get(uid)
        return None if adapter is None else AdapterUser(adapter)


def uid_of(user: str) -> int:
    return pwd.getpwnam(user).pw_uid


def resolve(
    adapters: Mapping[str, Adapter], own: int, uid_of: Lookup = uid_of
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
    return Peers(own, known)
