import os
import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, NewType

from . import credential
from .adapter.access import Apps, Client, Grants, Power, Screen, Whole
from .adapter.clients import CLIENT, read_token_hash
from .adapter.request import DAY, LEASE_TIMEOUT
from .adapter.rights import PACKAGE, ConfigError
from .adapter.rights import fields as _fields
from .adapter.rights import grant as _grant
from .adapter.rights import package as _package
from .adapter.rights import string as _string
from .adapter.rights import table as _object
from .adapter.screen import resource_id
from .adapter.selector import Selector, SelectorError, parse_selector
from .apk import ApkError, read_apk
from .audit import CONTENT_DAYS, OUTPUT_BYTES, PICTURE_BYTES
from .model import (
    APP_OP_MODES,
    APP_TARGETS,
    COMPANION,
    IDLE_SCREENS,
    NAMESPACES,
    PANEL_STATES,
    PERMISSION_TARGETS,
    SCOPES,
    UNLISTED,
    WIFI_SECURITIES,
    ZEN_MODE,
    ZEN_STATES,
    Apk,
    AppOpKey,
    AppOpMode,
    AppPattern,
    AppSpec,
    Desired,
    Package,
    Permission,
    PermissionKey,
    PermissionTarget,
    SettingKey,
    Unlisted,
    WifiNetwork,
)
from .phone import Popup

DEVICE_NAME = re.compile(r"[a-z][a-z0-9_]*")
APP_OP = re.compile(r"[A-Z][A-Z0-9_]*")
APP_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*(?:\.\*)?")
CLAIM = re.compile(rf"sms|calls|notifications/({PACKAGE.pattern})")
CLI_LEASE_TIMEOUT = 600
HOLD_IDLE = 30
HOLD_TIMEOUT = 300
MEBIBYTE = 1 << 20
MIN_KEPT_BYTES = 10_000_000
SHARE_BYTES = 100 * MEBIBYTE
READS = ("notifications", "sms", "calls", "screen")


Claim = NewType("Claim", str)


@dataclass(frozen=True)
class Adapter:
    device: str
    user: str
    requires: Desired
    claims: frozenset[Claim] = frozenset()
    screen: Screen = None


@dataclass(frozen=True)
class MediaLimits:
    file: int = 16 * MEBIBYTE
    total: int = 64 * MEBIBYTE
    age: int = DAY


@dataclass(frozen=True)
class DialLimits:
    ring: int = 60
    longest: int = 3600


@dataclass(frozen=True)
class Config:
    devices: dict[str, Desired]
    adapters: dict[str, Adapter]
    lease_timeouts: dict[str, int]
    cli_lease_timeouts: dict[str, int]
    media: dict[str, MediaLimits]
    share_bytes: dict[str, int]
    operators: tuple[str, ...] = ()
    popups: dict[str, tuple[Popup, ...]] = field(default_factory=dict)
    server_idle: dict[str, int] = field(default_factory=dict)
    hold_idle: dict[str, int] = field(default_factory=dict)
    hold_timeouts: dict[str, int] = field(default_factory=dict)
    audio_links: dict[str, str] = field(default_factory=dict)
    dials: dict[str, DialLimits] = field(default_factory=dict)
    content_days: int = CONTENT_DAYS
    picture_bytes: int = PICTURE_BYTES
    output_bytes: int = OUTPUT_BYTES
    clients: dict[str, Client] = field(default_factory=dict)
    tokens: dict[str, bytes] = field(default_factory=dict)
    gateway: str | None = None


def _choice[T: str](value: Any, choices: tuple[T, ...], where: str) -> T:
    for choice in choices:
        if value == choice:
            return choice
    raise ConfigError(f"{where}: expected one of {list(choices)}, got {value!r}")


def _settings(value: Any, where: str) -> dict[SettingKey, str]:
    settings: dict[SettingKey, str] = {}
    for ns, entries in _object(value, where).items():
        namespace = _choice(ns, NAMESPACES, f"{where}.{ns}")
        for key, v in _object(entries, f"{where}.{ns}").items():
            settings[(namespace, key)] = _string(v, f"{where}.{ns}.{key}")
    if ZEN_MODE in settings:
        raise ConfigError(
            f"{where}.global.zen_mode: declare dnd instead, "
            "because Android writes its own zen_mode back over a settings put"
        )
    return settings


def _apk(package: Package, value: Any, where: str) -> Apk:
    path = Path(_string(value, where))
    try:
        manifest = read_apk(path)
    except ApkError as e:
        raise ConfigError(f"{where}: {e}") from e
    if manifest.package != package:
        raise ConfigError(f"{where}: {path} is {manifest.package}, not {package}")
    return Apk(path, manifest.version_code)


def _apps(value: Any, where: str) -> dict[Package, AppSpec]:
    apps: dict[Package, AppSpec] = {}
    for name, spec in _object(value, where).items():
        package = Package(name)
        fields = _fields(spec, f"{where}.{name}", {"state", "apk"})
        state = fields.get("state")
        apk = fields.get("apk")
        if state is None:
            if apk is not None:
                raise ConfigError(f"{where}.{name}.apk: needs a state")
            apps[package] = AppSpec(None)
            continue
        apps[package] = AppSpec(
            _choice(state, APP_TARGETS, f"{where}.{name}.state"),
            None if apk is None else _apk(package, apk, f"{where}.{name}.apk"),
        )
    return apps


def _in_app(value: Any, where: str, app: Package) -> Selector:
    try:
        first, *rest = parse_selector(value, where)
    except SelectorError as e:
        raise ConfigError(f"{where}: {e}") from None
    return (first if first.package else replace(first, package=app), *rest)


def _popups(value: Any, where: str) -> tuple[Popup, ...]:
    popups: list[Popup] = []
    for app, rules in _object(value, where).items():
        package = Package(app)
        for name, rule in _object(rules, f"{where}.{app}").items():
            at = f"{where}.{app}.{name}"
            fields = _fields(rule, at, {"when", "tap"})
            if fields.keys() != {"when", "tap"}:
                raise ConfigError(f"{at}: needs when and tap")
            popups.append(
                Popup(
                    package,
                    name,
                    _in_app(fields["when"], f"{at}.when", package),
                    _in_app(fields["tap"], f"{at}.tap", package),
                )
            )
    return tuple(popups)


def _permissions(value: Any, where: str) -> dict[PermissionKey, PermissionTarget]:
    permissions: dict[PermissionKey, PermissionTarget] = {}
    for package, entries in _object(value, where).items():
        for permission, target in _object(entries, f"{where}.{package}").items():
            permissions[(Package(package), Permission(permission))] = _choice(
                target, PERMISSION_TARGETS, f"{where}.{package}.{permission}"
            )
    return permissions


def _appops(value: Any, where: str) -> dict[AppOpKey, AppOpMode]:
    appops: dict[AppOpKey, AppOpMode] = {}
    for package, scopes in _object(value, where).items():
        fields = _fields(scopes, f"{where}.{package}", set(SCOPES))
        for scope in SCOPES:
            at = f"{where}.{package}.{scope}"
            for op, mode in _object(fields.get(scope, {}), at).items():
                if not APP_OP.fullmatch(op):
                    raise ConfigError(
                        f"{at}.{op}: name the op as appops prints it, "
                        "such as RUN_IN_BACKGROUND"
                    )
                appops[(Package(package), scope, op)] = _choice(
                    mode, APP_OP_MODES, f"{at}.{op}"
                )
    return appops


def _wifi(
    value: Any, where: str, device: str, environ: Mapping[str, str]
) -> dict[str, WifiNetwork]:
    networks: dict[str, WifiNetwork] = {}
    for label, spec in _object(value, where).items():
        at = f"{where}.{label}"
        if not DEVICE_NAME.fullmatch(label):
            raise ConfigError(f"{at}: label must match {DEVICE_NAME.pattern}")
        fields = _fields(spec, at, {"security"})
        security = _choice(fields.get("security"), WIFI_SECURITIES, f"{at}.security")
        networks[label] = WifiNetwork(
            security,
            credential.read(f"wifi-{device}-{label}-ssid", environ),
            credential.read(f"wifi-{device}-{label}-psk", environ),
        )
    return networks


def _notifications(value: Any, where: str) -> frozenset[Package]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    return frozenset(
        Package(_string(package, f"{where}[{i}]")) for i, package in enumerate(value)
    )


def _keep_apps(value: Any, where: str, unlisted: Unlisted) -> frozenset[AppPattern]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    patterns: set[AppPattern] = set()
    for i, pattern in enumerate(value):
        if not APP_PATTERN.fullmatch(_string(pattern, f"{where}[{i}]")):
            raise ConfigError(
                f"{where}[{i}]: {pattern!r} is not a package name, "
                "or a package name and .* for the packages under it"
            )
        patterns.add(AppPattern(pattern))
    if patterns and unlisted == "keep":
        raise ConfigError(
            f"{where}: unlistedApps is keep, so no unlisted app is removed and "
            "the patterns would do nothing"
        )
    return frozenset(patterns)


def _claims(value: Any, where: str, requires: Desired) -> frozenset[Claim]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    claims: set[Claim] = set()
    for i, key in enumerate(value):
        match = CLAIM.fullmatch(_string(key, f"{where}[{i}]"))
        if match is None:
            raise ConfigError(
                f"{where}[{i}]: {key!r} is not sms, calls, or notifications/<package>"
            )
        reads = {"sms": requires.sms, "calls": requires.calls}
        if not reads.get(key, match[1] in requires.notifications):
            raise ConfigError(f"{where}: {key} needs its read requirement in requires")
        claims.add(Claim(key))
    return frozenset(claims)


def _listed(value: Any, where: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    return frozenset(_package(app, f"{where}[{i}]") for i, app in enumerate(value))


def _capture(value: Any, where: str) -> frozenset[str] | Literal["all"]:
    return "all" if value == "all" else _listed(value, where)


def _apps_of(
    apps: frozenset[str],
    capture: frozenset[str] | Literal["all"],
    where: str,
    who: str,
) -> Apps:
    if capture == "all":
        capture = apps
    if beyond := sorted(capture - apps):
        raise ConfigError(
            f"{where}.capture: {', '.join(beyond)} is not in apps, so the "
            f"{who} may not use it"
        )
    return Apps(apps, capture)


def _screen(given: Mapping[str, Any], where: str, requires: Desired) -> Screen:
    macros = {
        macro: _grant(grant, f"{where}.grants.{macro}")
        for macro, grant in _object(given.get("grants", {}), f"{where}.grants").items()
    }
    if macros and requires.screen:
        raise ConfigError(
            f"{where}.grants: requires.screen gives the whole screen, "
            "so the grants would limit nothing"
        )
    capture = _capture(given.get("capture", []), f"{where}.capture")
    if capture and not requires.screen and "apps" not in given:
        raise ConfigError(
            f"{where}.capture: the adapter has neither the whole screen nor a list "
            "of apps, so it could capture nothing"
        )
    if "apps" in given:
        apps = _listed(given["apps"], f"{where}.apps")
        if not apps:
            raise ConfigError(
                f"{where}.apps: names no app, so the adapter could open nothing"
            )
        if requires.screen:
            raise ConfigError(
                f"{where}.apps: requires.screen gives the whole screen, "
                "so the list would limit nothing"
            )
        if macros:
            raise ConfigError(
                f"{where}.apps: an adapter has a list of apps or grants, not both"
            )
        return _apps_of(apps, capture, where, "adapter")
    if requires.screen:
        return Whole(capture)
    return Grants(macros) if macros else None


def _client(
    name: str, value: Any, devices: Container[str], where: str
) -> tuple[Client, bytes]:
    if not CLIENT.fullmatch(name):
        raise ConfigError(f"{where}: name must match {CLIENT.pattern}")
    fields = _fields(
        value,
        where,
        {"tokenHash", "device", "apps", "capture", "readOnly", *Power},
    )
    try:
        token = read_token_hash(_string(fields.get("tokenHash"), f"{where}.tokenHash"))
    except ValueError as e:
        raise ConfigError(f"{where}.tokenHash: {e}") from None
    device = _string(fields.get("device"), f"{where}.device")
    if device not in devices:
        raise ConfigError(f"{where}.device: {device!r} is not declared")
    capture = _capture(fields.get("capture", []), f"{where}.capture")
    if fields.get("apps") == "all":
        screen = Whole(capture)
    else:
        apps = _listed(fields.get("apps"), f"{where}.apps")
        listed = _apps_of(apps, capture, where, "client")
        screen = listed if apps else None
    read_only = _boolean(fields.get("readOnly", False), f"{where}.readOnly")
    powers = frozenset(
        power
        for power in Power
        if _boolean(fields.get(power, False), f"{where}.{power}")
    )
    return Client(name, device, screen, read_only, powers), token


def _clients(
    value: Any, devices: Container[str]
) -> tuple[dict[str, Client], dict[str, bytes]]:
    clients: dict[str, Client] = {}
    tokens: dict[str, bytes] = {}
    for name, given in _object(value, "clients").items():
        where = f"clients.{name}"
        client, token = _client(name, given, devices, where)
        if token in tokens.values():
            raise ConfigError(f"{where}.tokenHash: another client has the same")
        clients[name], tokens[name] = client, token
    return clients, tokens


def _boolean(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: expected a boolean")
    return value


def _seconds(value: Any, where: str, least: int = 1) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{where}: expected an integer")
    if not least <= value <= DAY:
        raise ConfigError(f"{where}: expected {least} to {DAY} seconds")
    return value


def _days(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 3650:
        raise ConfigError(f"{where}: expected 1 to 3650 days")
    return value


def _bytes(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConfigError(f"{where}: expected a number of bytes")
    return value


def _kept_bytes(value: Any, where: str) -> int:
    if _bytes(value, where) < MIN_KEPT_BYTES:
        raise ConfigError(f"{where}: expected at least {MIN_KEPT_BYTES} bytes")
    return value


def _media(value: Any, where: str) -> MediaLimits:
    fields = _fields(value, where, {"maxFileBytes", "maxTotalBytes", "maxAge"})
    default = MediaLimits()
    limits = MediaLimits(
        _bytes(fields.get("maxFileBytes", default.file), f"{where}.maxFileBytes"),
        _bytes(fields.get("maxTotalBytes", default.total), f"{where}.maxTotalBytes"),
        _seconds(fields.get("maxAge", default.age), f"{where}.maxAge"),
    )
    if limits.file > limits.total:
        raise ConfigError(f"{where}: maxFileBytes is more than maxTotalBytes")
    return limits


def _device(
    value: Any,
    where: str,
    device: str,
    environ: Mapping[str, str],
    companion: Apk | None,
) -> Desired:
    fields = _fields(
        value,
        where,
        {
            "unlistedApps",
            "apps",
            "permissions",
            "appops",
            "settings",
            "inputMethod",
            "panel",
            "dnd",
            "wifi",
            "notifications",
            "lockOnUnplug",
            "idleScreen",
            "sms",
            "calls",
            "screen",
        },
    )
    input_method = fields.get("inputMethod")
    panel = fields.get("panel")
    dnd = fields.get("dnd")
    idle_screen = fields.get("idleScreen")
    apps = _apps(fields.get("apps", {}), f"{where}.apps")
    notifications = _notifications(
        fields.get("notifications", []), f"{where}.notifications"
    )
    lock_on_unplug = _boolean(
        fields.get("lockOnUnplug", False), f"{where}.lockOnUnplug"
    )
    sms = _boolean(fields.get("sms", False), f"{where}.sms")
    calls = _boolean(fields.get("calls", False), f"{where}.calls")
    if (notifications or lock_on_unplug or sms or calls) and (
        COMPANION not in apps or apps[COMPANION].state is None
    ):
        apps[COMPANION] = AppSpec("installed", companion)
    return Desired(
        apps=apps,
        unlisted=_choice(
            fields.get("unlistedApps", "keep"), UNLISTED, f"{where}.unlistedApps"
        ),
        permissions=_permissions(fields.get("permissions", {}), f"{where}.permissions"),
        appops=_appops(fields.get("appops", {}), f"{where}.appops"),
        settings=_settings(fields.get("settings", {}), f"{where}.settings"),
        input_method=None
        if input_method is None
        else _string(input_method, f"{where}.inputMethod"),
        panel=None if panel is None else _choice(panel, PANEL_STATES, f"{where}.panel"),
        dnd=None if dnd is None else _choice(dnd, ZEN_STATES, f"{where}.dnd"),
        wifi=_wifi(fields.get("wifi", {}), f"{where}.wifi", device, environ),
        notifications=notifications,
        lock_on_unplug=lock_on_unplug,
        idle_screen=None
        if idle_screen is None
        else _choice(idle_screen, IDLE_SCREENS, f"{where}.idleScreen"),
        sms=sms,
        calls=calls,
        screen=_boolean(fields.get("screen", False), f"{where}.screen"),
    )


def parse_config(value: Any, environ: Mapping[str, str] = os.environ) -> Config:
    top = _object(value, "config")
    if top.get("version") != 1:
        raise ConfigError(f"config: unsupported version {top.get('version')!r}")
    companion = top.get("companion")
    apk = None if companion is None else _apk(COMPANION, companion, "companion")
    devices: dict[str, Desired] = {}
    lease_timeouts: dict[str, int] = {}
    cli_lease_timeouts: dict[str, int] = {}
    media: dict[str, MediaLimits] = {}
    share_bytes: dict[str, int] = {}
    popups: dict[str, tuple[Popup, ...]] = {}
    server_idle: dict[str, int] = {}
    hold_idle: dict[str, int] = {}
    hold_timeouts: dict[str, int] = {}
    audio_links: dict[str, str] = {}
    dials: dict[str, DialLimits] = {}
    for name, device in _object(top.get("devices", {}), "devices").items():
        if not DEVICE_NAME.fullmatch(name):
            raise ConfigError(f"devices.{name}: name must match {DEVICE_NAME.pattern}")
        where = f"devices.{name}"
        fields = dict(_object(device, where))
        lease_timeouts[name] = _seconds(
            fields.pop("leaseTimeout", LEASE_TIMEOUT), f"{where}.leaseTimeout"
        )
        cli_lease_timeouts[name] = max(
            lease_timeouts[name],
            _seconds(
                fields.pop("cliLeaseTimeout", CLI_LEASE_TIMEOUT),
                f"{where}.cliLeaseTimeout",
            ),
        )
        server_idle[name] = _seconds(
            fields.pop("serverIdle", 0), f"{where}.serverIdle", 0
        )
        hold_idle[name] = _seconds(
            fields.pop("holdIdle", HOLD_IDLE), f"{where}.holdIdle", 0
        )
        hold_timeouts[name] = _seconds(
            fields.pop("holdTimeout", HOLD_TIMEOUT), f"{where}.holdTimeout"
        )
        media[name] = _media(fields.pop("media", {}), f"{where}.media")
        share = _fields(fields.pop("share", {}), f"{where}.share", {"maxBytes"})
        share_bytes[name] = _bytes(
            share.get("maxBytes", SHARE_BYTES), f"{where}.share.maxBytes"
        )
        keep_apps = fields.pop("keepApps", [])
        popups[name] = _popups(fields.pop("popups", {}), f"{where}.popups")
        audio_link = fields.pop("audioLink", None)
        dial = fields.pop("dial", None)
        radio_name = None
        if audio_link is not None:
            radio_name = _string(
                fields.pop("radioName", "puppetroid"), f"{where}.radioName"
            )
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,30}", radio_name):
                raise ConfigError(f"{where}.radioName: invalid Bluetooth name")
        desired = _device(fields, where, name, environ, apk)
        devices[name] = replace(
            desired,
            radio_name=radio_name,
            keep_apps=_keep_apps(keep_apps, f"{where}.keepApps", desired.unlisted),
        )
        if audio_link is not None:
            audio_links[name] = _string(audio_link, f"{where}.audioLink")
            if not desired.calls:
                raise ConfigError(f"{where}.audioLink: needs calls")
        if dial is not None:
            if audio_link is None:
                raise ConfigError(f"{where}.dial: needs audioLink")
            limits = _fields(dial, f"{where}.dial", {"ring", "longest"})
            dials[name] = DialLimits(
                _seconds(limits.get("ring", DialLimits.ring), f"{where}.dial.ring"),
                _seconds(
                    limits.get("longest", DialLimits.longest),
                    f"{where}.dial.longest",
                ),
            )
    adapters: dict[str, Adapter] = {}
    claimants: dict[tuple[str, Claim], str] = {}
    for name, adapter in _object(top.get("adapters", {}), "adapters").items():
        where = f"adapters.{name}"
        fields = _fields(
            adapter,
            where,
            {"device", "user", "requires", "claims", "grants", "apps", "capture"},
        )
        device = _string(fields.get("device"), f"{where}.device")
        if device not in devices:
            raise ConfigError(f"{where}.device: {device!r} is not declared")
        user = _string(fields.get("user"), f"{where}.user")
        requires = _device(
            fields.get("requires", {}), f"{where}.requires", device, environ, apk
        )
        claims = _claims(fields.get("claims", []), f"{where}.claims", requires)
        for claim in claims:
            other = claimants.setdefault((device, claim), name)
            if other != name:
                raise ConfigError(
                    f"{where}.claims: {other} already claims {claim} on device {device}"
                )
        screen = _screen(fields, where, requires)
        adapters[name] = Adapter(device, user, requires, claims, screen)
    kept = _fields(
        top.get("audit", {}), "audit", {"contentDays", "pictureBytes", "outputBytes"}
    )
    operators = top.get("operators", [])
    if not isinstance(operators, list) or not all(
        isinstance(user, str) and user for user in operators
    ):
        raise ConfigError("operators: expected a list of user names")
    gateway = top.get("gateway")
    clients, tokens = _clients(top.get("clients", {}), devices)
    return Config(
        devices,
        adapters,
        lease_timeouts,
        cli_lease_timeouts,
        media,
        share_bytes,
        tuple(operators),
        popups,
        server_idle,
        hold_idle,
        hold_timeouts,
        audio_links,
        dials,
        _days(kept.get("contentDays", CONTENT_DAYS), "audit.contentDays"),
        _kept_bytes(kept.get("pictureBytes", PICTURE_BYTES), "audit.pictureBytes"),
        _kept_bytes(kept.get("outputBytes", OUTPUT_BYTES), "audit.outputBytes"),
        clients,
        tokens,
        None if gateway is None else _string(gateway, "gateway"),
    )


def _rights_only(adapter: Any, where: str) -> dict[str, Any]:
    fields = _object(adapter, where)
    requires = _object(fields.get("requires", {}), f"{where}.requires")
    return fields | {"requires": {k: v for k, v in requires.items() if k in READS}}


def parse_rights(value: Any) -> Config:
    top = _object(value, "config")
    devices = _object(top.get("devices", {}), "devices")
    adapters = _object(top.get("adapters", {}), "adapters")
    stripped = {
        "version": top.get("version"),
        "devices": {name: {} for name in devices},
        "adapters": {
            name: _rights_only(adapter, f"adapters.{name}")
            for name, adapter in adapters.items()
        },
        "clients": top.get("clients", {}),
    }
    return parse_config(stripped)


def _capture_json(screen: Screen) -> list[str] | str:
    match screen:
        case Whole("all"):
            return "all"
        case Whole(capture) | Apps(capture=capture):
            return sorted(capture)
    return []


def _screen_json(screen: Screen) -> dict[str, Any]:
    return {
        "screen": isinstance(screen, Whole),
        "apps": sorted(screen.packages) if isinstance(screen, Apps) else [],
        "capture": _capture_json(screen),
    }


def client_rights_json(client: Client) -> dict[str, Any]:
    return {
        "device": client.device,
        **_screen_json(client.screen),
        "readOnly": client.read_only,
        "powers": sorted(client.powers),
    }


def rights_json(adapter: Adapter) -> dict[str, Any]:
    requires, screen = adapter.requires, adapter.screen
    channels = {"calls": requires.calls, "sms": requires.sms}
    macros = screen.macros if isinstance(screen, Grants) else {}
    return {
        "device": adapter.device,
        "reads": [
            *(name for name, read in channels.items() if read),
            *(f"notifications/{app}" for app in sorted(requires.notifications)),
        ],
        "claims": sorted(adapter.claims),
        **_screen_json(screen),
        "grants": {
            name: {
                "app": grant.app,
                "tap": _short(grant.tap, grant.app),
                "text": _short(grant.text, grant.app),
            }
            for name, grant in macros.items()
        },
    }


def access_json(
    adapters: Mapping[str, Adapter],
    clients: Mapping[str, Client],
    device: str | None = None,
) -> dict[str, Any]:
    return {
        "adapters": {
            name: rights_json(adapter)
            for name, adapter in adapters.items()
            if device in (None, adapter.device)
        },
        "clients": {
            name: client_rights_json(client)
            for name, client in clients.items()
            if device in (None, client.device)
        },
    }


def _short(ids: Iterable[str], app: str) -> list[str]:
    return sorted(name.removeprefix(resource_id(app, "")) for name in ids)


def only_device(names: Iterable[str]) -> str:
    match sorted(names):
        case [name]:
            return name
        case []:
            raise ConfigError("the config declares no device")
        case several:
            raise ConfigError(
                f"the config declares several devices, so name one: {', '.join(several)}"
            )
