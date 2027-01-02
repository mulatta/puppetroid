from collections.abc import Callable, Container, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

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
    CLIENT_APPS = "client.apps"
    CLIENT_TOUCH = "client.touch"
    CLIENT_CAPTURE = "client.capture"
    CLIENT_SHELL = "client.shell"
    CLIENT_CONFIGURE = "client.configure"
    CLIENT_AUDIT = "client.audit"
    CLIENT_SERVICES = "client.services"

    CLIENT_TAKE = "client.take"


class Channel(StrEnum):
    NOTIFICATIONS = "notifications"
    SMS = "sms"
    CALLS = "calls"


class Power(StrEnum):
    TAKE = "take"
    SHELL = "shell"
    CONFIGURE = "configure"
    AUDIT = "audit"
    SERVICES = "services"


OPENED = {
    Power.SHELL: Role.CLIENT_SHELL,
    Power.CONFIGURE: Role.CLIENT_CONFIGURE,
    Power.AUDIT: Role.CLIENT_AUDIT,
    Power.SERVICES: Role.CLIENT_SERVICES,
    Power.TAKE: Role.CLIENT_TAKE,
}


@dataclass(frozen=True)
class Rules:
    peers: Mapping[object, frozenset[Role]]
    claims: Mapping[object, Channel]
    packages: frozenset[object] = frozenset()


@dataclass(frozen=True)
class Whole:
    capture: frozenset[str] | Literal["all"] = frozenset()


@dataclass(frozen=True)
class Grant:
    app: str
    tap: frozenset[str] = frozenset()
    text: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Grants:
    macros: Mapping[str, Grant]


@dataclass(frozen=True)
class Apps:
    packages: frozenset[str]
    capture: frozenset[str] = frozenset()


type Screen = Whole | Apps | Grants | None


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


@dataclass(frozen=True)
class Client:
    name: str
    device: str
    screen: Whole | Apps | None = None
    read_only: bool = False
    powers: frozenset[Power] = frozenset()


type Who = Cli | Client | Unnamed | Unregistered | Adapter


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


type Rule[T] = Callable[[T, str, Any], bool]
type Table[T] = Mapping[str, Mapping[str, Rule[T]]]


def _any(right: object, name: str, value: Any) -> bool:
    return True


def _named(apps: Container[str], name: str, value: Any) -> Step | None:
    selector = parse_selector(value, name)
    if any(step.package is not None and step.package not in apps for step in selector):
        return None
    return selector[-1]


def _app(grant: Grant, name: str, value: Any) -> bool:
    return value == grant.app


def _node(grant: Grant, name: str, value: Any) -> bool:
    return _named({grant.app}, name, value) is not None


def _node_or_none(grant: Grant, name: str, value: Any) -> bool:
    return value is None or _node(grant, name, value)


def _tapped(grant: Grant, name: str, value: Any) -> bool:
    step = _named({grant.app}, name, value)
    return step is not None and step.res_id in grant.tap


def _filled(grant: Grant, name: str, value: Any) -> bool:
    step = _named({grant.app}, name, value)
    return step is not None and step.res_id in grant.text


def _short(grant: Grant, name: str, value: Any) -> bool:
    return value is None or value is False


def _home_or_back(grant: Grant, name: str, value: Any) -> bool:
    return value in ("home", "back")


THEN: dict[str, Rule[object]] = {"then": _any, "rest": _any}
GRANTED: Table[Grant] = {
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


def _listed(apps: Apps, name: str, value: Any) -> bool:
    return isinstance(value, str) and value in apps.packages


def _in_listed(apps: Apps, name: str, value: Any) -> bool:
    return _named(apps.packages, name, value) is not None


def _in_listed_or_none(apps: Apps, name: str, value: Any) -> bool:
    return value is None or _in_listed(apps, name, value)


def _pressed(apps: Apps, name: str, value: Any) -> bool:
    return isinstance(value, str) and value in KEYS


KEYS = frozenset({"home", "back", "enter"})
WRITE: dict[str, Rule[object]] = {**THEN, "seen": _any, "saw": _any}
LISTED: Table[Apps] = {
    "lease.open": {"timeout": _any, "wait": _any, "unless_in_use": _any},
    "lease.close": {},
    "files.put": {"file": _any, "data": _any, "last": _any},
    "files.fetched": {"file": _any, "timeout": _any},
    "share.send": {"package": _listed, "shortcut": _any, "files": _any},
    "app.start": {"package": _listed, "url": _any, **WRITE},
    "screen.read": {"within": _in_listed_or_none, "all": _any},
    "screen.wait": {"selector": _in_listed_or_none, "until": _any, "timeout": _any},
    "screen.info": {},
    "screen.capture": {},
    "screen.done": {},
    "screen.scroll": {
        "container": _in_listed,
        "target": _in_listed,
        "direction": _any,
        **WRITE,
    },
    "input.tap": {
        "selector": _in_listed_or_none,
        "at": _any,
        "long": _any,
        **WRITE,
    },
    "input.text": {"selector": _in_listed, "text": _any, **WRITE},
    "input.key": {"key": _pressed, **WRITE},
    "input.swipe": {"selector": _in_listed, "direction": _any, **WRITE},
}


def barred(rules: Rules, who: Who, op: str, args: Mapping[str, Any]) -> Refused | None:
    peers = rules.peers.get(op, frozenset())
    if not _roles(who) & peers:
        return Refused(_error(who, op, peers))
    if isinstance(who, Client) and args.get("device") not in (None, who.device):
        return Refused(f"client {who.name!r} works on {who.device} only")
    return None


def decide(
    rules: Rules, who: Who, op: str, args: Mapping[str, Any], state: State
) -> Allowed | Refused:
    refused = barred(rules, who, op, args)
    if refused is not None:
        return refused
    if Role.SCREEN in rules.peers[op]:
        limited = _on_screen(who, op, args, state.macro)
        if isinstance(limited, Refused):
            return limited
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
        case Client(screen=screen, read_only=read_only, powers=powers):
            roles = {OPENED[power] for power in powers & OPENED.keys()}
            if screen is not None:
                roles.add(Role.CLIENT_APPS)
                if not read_only:
                    roles.add(Role.CLIENT_TOUCH)
                if screen.capture:
                    roles.add(Role.CLIENT_CAPTURE)
            return frozenset(roles)


def _error(who: Who, op: str, peers: frozenset[Role]) -> str:
    if peers == {Role.CLIENT_TAKE} and not isinstance(who, Client):
        return f"{op} is for a client only"
    match who:
        case Adapter(name):
            if Role.HELLO in peers:
                return "hello was already said"
            for role in (Role.NOTIFICATIONS, Role.SMS, Role.CALLS, Role.SCREEN):
                if role in peers:
                    return f"adapter {name!r} requires no {role}"
            return f"{op} is for {'the CLI' if Role.CLI in peers else 'a client'} only"
        case Client(name):
            if Role.HELLO in peers:
                return "hello was already said"
            return f"client {name!r} has no right to {op}"
        case Cli(hello) | Unregistered(hello) if hello is not None:
            return f"adapter {hello!r} is no longer registered to this user"
    if Role.HELLO in peers:
        return "hello is for the user of a registered adapter"
    return "this op needs hello first"


def _claimed(who: Adapter, claim: str) -> Allowed | Refused:
    if claim in who.claims:
        return Allowed(claim)
    return Refused(f"adapter {who.name!r} holds no claim {claim}", claim)


def _on_screen(
    who: Who, op: str, args: Mapping[str, Any], macro: Macro | None
) -> Allowed | Refused:
    match who:
        case Adapter(name, screen=Grants() as grants):
            return _granted(name, grants, op, args, macro)
        case _ if op == "lease.open" and args.get("grant") is not None:
            return Refused("grant is for an adapter with grants")
        case Adapter(name, screen=Whole(capture) | Apps(capture=capture)) if (
            op == "screen.capture" and not capture
        ):
            return Refused(
                f"adapter {name!r} may capture no app, because the host allows it none"
            )
        case Adapter(name, screen=Apps() as apps) | Client(name, screen=Apps() as apps):
            kind = "adapter" if isinstance(who, Adapter) else "client"
            listed = ", ".join(sorted(apps.packages))
            beyond = f"may use only {listed}, and this {op} asks for more"
            return _obeyed(LISTED, apps, op, args, Refused(f"{kind} {name!r} {beyond}"))
        case _:
            return Allowed()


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
    if op in ("lease.close", "screen.done", "files.put", "files.fetched"):
        return Allowed()
    if macro is None:
        return Refused(NO_LEASE)
    if screen.macros.get(macro.name) != macro.grant:
        return Refused(
            f"the grant {macro.name!r} changed after lease.open, so open a new lease"
        )
    ungranted = Refused(f"adapter {name!r} has no grant for {op}")
    return _obeyed(GRANTED, macro.grant, op, args, ungranted)


def _obeyed[T](
    table: Table[T], right: T, op: str, args: Mapping[str, Any], refused: Refused
) -> Allowed | Refused:
    rules = table.get(op)
    if rules is None or any(
        value is not None and arg not in rules for arg, value in args.items()
    ):
        return refused
    try:
        allowed = all(rule(right, arg, args.get(arg)) for arg, rule in rules.items())
    except SelectorError as e:
        return Refused(str(e), kept=e.kept)
    return Allowed() if allowed else refused
