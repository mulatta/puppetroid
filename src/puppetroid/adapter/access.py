from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from .request import NO_LEASE
from .selector import SelectorError, Step, parse_selector


class Role(StrEnum):
    HELLO = "hello"
    ADAPTER = "adapter"
    NOTIFICATIONS = "notifications"
    SMS = "sms"
    CALLS = "calls"
    SCREEN = "screen"
    CLI = "cli"


class Channel(StrEnum):
    NOTIFICATIONS = "notifications"
    SMS = "sms"
    CALLS = "calls"


@dataclass(frozen=True)
class Rules:
    peers: Mapping[object, frozenset[Role]]
    claims: Mapping[object, Channel]
    packages: frozenset[object] = frozenset()


@dataclass(frozen=True)
class Whole:
    pass


@dataclass(frozen=True)
class Grant:
    app: str
    tap: frozenset[str] = frozenset()
    text: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Grants:
    macros: Mapping[str, Grant]


type Screen = Whole | Grants | None


@dataclass(frozen=True)
class Cli:
    hello: str | None = None


@dataclass(frozen=True)
class Unnamed:
    pass


@dataclass(frozen=True)
class Unregistered:
    hello: str | None = None


@dataclass(frozen=True)
class Adapter:
    name: str
    channels: frozenset[Channel] = frozenset()
    claims: frozenset[str] = frozenset()
    screen: Screen = None


type Who = Cli | Unnamed | Unregistered | Adapter


@dataclass(frozen=True)
class Macro:
    name: str
    grant: Grant


@dataclass(frozen=True)
class State:
    posted: Callable[[str], Mapping[str, str] | None]
    macro: Macro | None = None


@dataclass(frozen=True)
class Allowed:
    claim: str | None = None


@dataclass(frozen=True)
class Refused:
    error: str
    claim: str | None = None
    kept: str | None = field(default=None, compare=False)


def resource_id(app: str, name: str) -> str:
    return f"{app}:id/{name}"


type Rule = Callable[[Grant, str, Any], bool]


def _any(grant: Grant, name: str, value: Any) -> bool:
    return True


def _app(grant: Grant, name: str, value: Any) -> bool:
    return value == grant.app


def _named(grant: Grant, name: str, value: Any) -> Step | None:
    selector = parse_selector(value, name)
    if any(step.package not in (None, grant.app) for step in selector):
        return None
    return selector[-1]


def _node(grant: Grant, name: str, value: Any) -> bool:
    return _named(grant, name, value) is not None


def _node_or_none(grant: Grant, name: str, value: Any) -> bool:
    return value is None or _node(grant, name, value)


def _tapped(grant: Grant, name: str, value: Any) -> bool:
    step = _named(grant, name, value)
    return step is not None and step.res_id in grant.tap


def _filled(grant: Grant, name: str, value: Any) -> bool:
    step = _named(grant, name, value)
    return step is not None and step.res_id in grant.text


def _short(grant: Grant, name: str, value: Any) -> bool:
    return value is None or value is False


def _home_or_back(grant: Grant, name: str, value: Any) -> bool:
    return value in ("home", "back")


THEN: dict[str, Rule] = {"then": _any, "rest": _any}
GRANTED: dict[str, dict[str, Rule]] = {
    "files.put": {"file": _any, "data": _any, "last": _any},
    "share.send": {"package": _app, "shortcut": _any, "files": _any},
    "app.start": {"package": _app, **THEN},
    "screen.read": {"within": _node_or_none, "all": _any},
    "screen.wait": {"selector": _node_or_none, "until": _any, "timeout": _any},
    "screen.info": {},
    "screen.toast": {},
    "screen.scroll": {"container": _node, "target": _node, "direction": _any, **THEN},
    "input.tap": {"selector": _tapped, "long": _short, **THEN},
    "input.text": {"selector": _filled, "text": _any, **THEN},
    "input.key": {"key": _home_or_back, **THEN},
    "input.swipe": {"selector": _node, "direction": _any, **THEN},
}


def decide(
    rules: Rules, who: Who, op: str, args: Mapping[str, Any], state: State
) -> Allowed | Refused:
    peers = rules.peers.get(op, frozenset())
    if not _roles(who) & peers:
        return Refused(_error(who, op, peers))
    if isinstance(who, Adapter) and isinstance(who.screen, Grants):
        if Role.SCREEN in peers:
            granted = _granted(who.name, who.screen, op, args, state.macro)
            if isinstance(granted, Refused):
                return granted
    elif op == "lease.open" and args.get("grant") is not None:
        return Refused("grant is for an adapter with grants")
    channel = rules.claims.get(op)
    if channel is None or not isinstance(who, Adapter):
        return Allowed()
    if channel is not Channel.NOTIFICATIONS:
        return _claimed(who, channel.value)
    if op in rules.packages:
        package = args.get("package")
        if not isinstance(package, str):
            return Refused("package is not a str")
        return _claimed(who, f"notifications/{package}")
    session, key = args.get("session"), args.get("key")
    if not isinstance(session, str):
        return Refused("session is not a str")
    if not isinstance(key, str):
        return Refused("key is not a str")
    package = (state.posted(session) or {}).get(key)
    if package is None:
        return Allowed()
    return _claimed(who, f"notifications/{package}")


def _roles(who: Who) -> frozenset[Role]:
    match who:
        case Cli():
            return frozenset({Role.CLI})
        case Unnamed():
            return frozenset({Role.HELLO})
        case Unregistered():
            return frozenset()
        case Adapter(channels=channels, screen=screen):
            roles = frozenset({Role.ADAPTER, *(Role(channel) for channel in channels)})
            return roles if screen is None else roles | {Role.SCREEN}


def _error(who: Who, op: str, peers: frozenset[Role]) -> str:
    match who:
        case Adapter(name):
            if Role.HELLO in peers:
                return "hello was already said"
            for role in (Role.NOTIFICATIONS, Role.SMS, Role.CALLS, Role.SCREEN):
                if role in peers:
                    return f"adapter {name!r} requires no {role}"
            return f"{op} is for the CLI only"
        case Cli(hello) | Unregistered(hello) if hello is not None:
            return f"adapter {hello!r} is no longer registered to this user"
    if Role.HELLO in peers:
        return "hello is for the user of a registered adapter"
    return "this op needs hello first"


def _claimed(who: Adapter, claim: str) -> Allowed | Refused:
    if claim in who.claims:
        return Allowed(claim)
    return Refused(f"adapter {who.name!r} holds no claim {claim}", claim)


def _granted(
    name: str, screen: Grants, op: str, args: Mapping[str, Any], macro: Macro | None
) -> Allowed | Refused:
    if op == "lease.open":
        asked = args.get("grant")
        if asked is None:
            return Refused(f"adapter {name!r} has to name a grant")
        if not isinstance(asked, str) or asked not in screen.macros:
            return Refused(
                f"adapter {name!r} has no grant {asked!r}",
                kept=f"adapter {name!r} has no grant of this name",
            )
        return Allowed()
    if op == "lease.close":
        return Allowed()
    if macro is None:
        return Refused(NO_LEASE)
    if screen.macros.get(macro.name) != macro.grant:
        return Refused(
            f"the grant {macro.name!r} changed after lease.open, so open a new lease"
        )
    ungranted = Refused(f"adapter {name!r} has no grant for {op}")
    rules = GRANTED.get(op)
    if rules is None or any(
        value is not None and arg not in rules for arg, value in args.items()
    ):
        return ungranted
    try:
        allowed = all(
            rule(macro.grant, arg, args.get(arg)) for arg, rule in rules.items()
        )
    except SelectorError as e:
        return Refused(str(e), kept=e.kept)
    return Allowed() if allowed else ungranted
