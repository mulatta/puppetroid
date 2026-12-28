from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from pathlib import Path

from puppetroid.reconcile import CommandFailed

ZEN_MODES = {"off": "0", "priority": "1", "none": "2", "alarms": "3"}
DIALER = "android.app.role.DIALER"
VENDOR_DIALER = "com.android.dialer"


@dataclass
class FakeApp:
    version: int
    enabled: bool = True
    third_party: bool = True
    runtime: dict[str, bool] = field(default_factory=dict)
    appops: dict[tuple[str, str], str] = field(default_factory=dict)


class FakePhone:
    def __init__(
        self,
        *,
        apps: dict[str, FakeApp] | None = None,
        settings: dict[str, dict[str, str]] | None = None,
        apks: dict[Path, tuple[str, FakeApp]] | None = None,
        stuck: AbstractSet[str] = frozenset(),
        failing: AbstractSet[str] = frozenset(),
        imes: AbstractSet[str] = frozenset(),
        input_method: str | None = None,
        op_defaults: dict[str, str] | None = None,
        panel: str = "on",
        suggestions: AbstractSet[str] = frozenset(),
        listeners: AbstractSet[str] = frozenset(),
        admins: AbstractSet[str] = frozenset(),
        dnd: str = "off",
        dialer: str = VENDOR_DIALER,
        unqualified: AbstractSet[str] = frozenset(),
        call_states: str = "mCallState=0\n",
    ):
        self.apps = apps if apps is not None else {}
        self.settings = settings if settings is not None else {}
        self.apks = apks if apks is not None else {}
        self.stuck = stuck
        self.failing = failing
        self.imes = imes
        self.enabled_imes: set[str] = set()
        self.input_method = input_method
        self.op_defaults = op_defaults if op_defaults is not None else {}
        self.panel = panel
        self.suggestions: dict[str, tuple[str, str | None]] = {
            ssid: ("open", None) for ssid in suggestions
        }
        self.listeners = set(listeners)
        self.admins = set(admins)
        self.dnd = dnd
        self.dialer = dialer
        self.unqualified = unqualified
        self.call_states = call_states
        self.by_role: set[str] = set()
        self.stdin_writes: list[tuple[str, ...]] = []
        self.writes: list[tuple[str, ...]] = []
        self.reads: list[tuple[str, ...]] = []

    def set_panel(self, on: bool) -> None:
        state = "on" if on else "off"
        self.writes.append(("set_panel", state))
        if "panel" not in self.stuck:
            self.panel = state

    def install(self, apk: Path) -> None:
        self.writes.append(("install", str(apk)))
        package, app = self.apks[apk]
        if package in self.failing:
            raise CommandFailed("INSTALL_FAILED_INVALID_APK")
        current = self.apps.get(package)
        if current and current.version > app.version:
            raise CommandFailed("INSTALL_FAILED_VERSION_DOWNGRADE")
        if package in self.stuck:
            return
        if current:
            app = replace(app, enabled=current.enabled, runtime=current.runtime)
        self.apps[package] = replace(app, runtime=dict(app.runtime), appops={})

    def shell_stdin(self, *args: str) -> str:
        self.stdin_writes.append(args)
        match args:
            case ("cmd", "wifi", "add-suggestion", ssid, security, *psk):
                if ssid not in self.stuck:
                    self.suggestions[ssid] = (security, psk[0] if psk else None)
            case ("cmd", "wifi", "remove-suggestion", ssid):
                self.suggestions.pop(ssid, None)
            case _:
                raise AssertionError(args)
        return ""

    def shell(self, *args: str) -> str:
        self.reads.append(args)
        match args:
            case ("pm", "list", "packages", "--user", "0", "--show-versioncode"):
                return "".join(
                    f"package:{p} versionCode:{a.version}\n"
                    for p, a in self.apps.items()
                )
            case ("pm", "list", "packages", "--user", "0", "-d"):
                return "".join(
                    f"package:{p}\n" for p, a in self.apps.items() if not a.enabled
                )
            case ("pm", "list", "packages", "--user", "0", "-3"):
                return "".join(
                    f"package:{p}\n" for p, a in self.apps.items() if a.third_party
                )
            case ("settings", "--user", "0", "list", ns):
                zen = {"zen_mode": self._zen_mode()} if ns == "global" else {}
                return "".join(
                    f"{k}={v}\n" for k, v in (self.settings[ns] | zen).items()
                )
            case ("cmd", "appops", "get", "--user", "0", target, op):
                return self._appops_get(target, op)
            case ("dumpsys", "package", package):
                return self._dumpsys(package)
            case ("cmd", "wifi", "list-suggestions"):
                if not self.suggestions:
                    return "No suggestions on this device\n"
                return "SSID                         Security type(s)\n" + "".join(
                    f"{ssid:<32} {security}\n"
                    for ssid, (security, _) in self.suggestions.items()
                )
            case (
                "cmd",
                "role",
                "get-role-holders",
                "--user",
                "0",
                "android.app.role.DIALER",
            ):
                return f"{self.dialer}\n"
            case ("dumpsys", "device_policy"):
                return (
                    "Enabled Device Admins (User 0, provisioningState: 0):\n"
                    + "".join(
                        f"  {admin}:\n    uid=10001\n" for admin in sorted(self.admins)
                    )
                    + "\n"
                )
            case ("dumpsys", "telephony.registry"):
                return f"  Phone Id=0\n    {self.call_states}"
            case ("dumpsys", "SurfaceFlinger", "--displays"):
                return f"Display 0\n    powerMode={self.panel.upper()}\n"
            case ("settings", "--user", "0", "get", "global", "zen_mode"):
                return f"{self._zen_mode()}\n"
            case ("settings", "--user", "0", "get", "secure", "default_input_method"):
                return f"{self.input_method or 'null'}\n"
            case (
                "settings",
                "--user",
                "0",
                "get",
                "secure",
                "enabled_notification_listeners",
            ):
                return f"{':'.join(sorted(self.listeners)) or 'null'}\n"
        self.writes.append(args)
        match args:
            case ("pm", "uninstall", "--user", "0", package):
                self._app(package)
                if any(admin.startswith(f"{package}/") for admin in self.admins):
                    raise CommandFailed("DELETE_FAILED_DEVICE_POLICY_MANAGER")
                if package not in self.stuck:
                    del self.apps[package]
            case ("pm", "enable" | "disable-user" as verb, "--user", "0", package):
                app = self._app(package)
                if package not in self.stuck:
                    app.enabled = verb == "enable"
            case ("pm", "grant" | "revoke" as verb, "--user", "0", package, perm):
                app = self._app(package)
                if perm not in app.runtime:
                    raise CommandFailed(f"{perm} is not a changeable permission type")
                if perm not in self.stuck:
                    app.runtime[perm] = verb == "grant"
            case ("cmd", "appops", "set", "--user", "0", *rest):
                *uid, package, op, mode = rest
                modes = self._app(package).appops
                key = ("uid" if uid == ["--uid"] else "package", op)
                if op in self.stuck:
                    pass
                elif mode == self.op_defaults[op]:
                    modes.pop(key, None)
                else:
                    modes[key] = mode
            case ("cmd", "appops", "write-settings"):
                pass
            case ("ime", "enable" | "set" as verb, "--user", "0", component):
                if component not in self.imes:
                    raise CommandFailed(f"Unknown input method {component}")
                if verb == "enable":
                    self.enabled_imes.add(component)
                elif component not in self.enabled_imes:
                    raise CommandFailed(f"{component} is not enabled")
                elif component not in self.stuck:
                    self.input_method = component
            case ("cmd", "notification", "allow_listener", component, "0"):
                if "notifications" not in self.stuck:
                    self.listeners.add(component)
            case ("cmd", "notification", "set_dnd", state):
                if "dnd" not in self.stuck:
                    self.dnd = state
                    self.settings.setdefault("global", {})["zen_mode_config_etag"] = (
                        f"etag-{state}"
                    )
            case ("cmd", "role", "add-role-holder", "--user", "0", role, package):
                app = self._app(package)
                if package in self.unqualified:
                    raise CommandFailed("Error: see logcat for details.")
                if role not in self.stuck:
                    self.dialer = package
                    self.by_role = {
                        p for p, granted in app.runtime.items() if not granted
                    }
                    app.runtime.update(dict.fromkeys(self.by_role, True))
            case ("cmd", "role", "remove-role-holder", "--user", "0", role, package):
                if self.dialer == package and role not in self.stuck:
                    self.dialer = VENDOR_DIALER
                    self._app(package).runtime.update(
                        dict.fromkeys(self.by_role, False)
                    )
            case ("dpm", "set-active-admin", "--user", "0", admin):
                self._app(admin.split("/")[0])
                self.admins.add(admin)
            case (
                "am",
                "broadcast",
                "--user",
                "0",
                "--include-stopped-packages",
                "-n",
                "puppetroid.companion/.DeactivateReceiver",
            ):
                if "admin" not in self.stuck:
                    self.admins.discard("puppetroid.companion/.Admin")
            # Android 14 ZenModeHelper writes its own mode back over a settings put.
            case ("settings", "--user", "0", "put", "global", "zen_mode", _):
                pass
            case ("settings", "--user", "0", "put", ns, key, value):
                if key not in self.stuck:
                    self.settings[ns][key] = value
            case _:
                raise AssertionError(args)
        return ""

    def _zen_mode(self) -> str:
        return ZEN_MODES.get(self.dnd, self.dnd)

    def _appops_get(self, target: str, op: str) -> str:
        if op not in self.op_defaults:
            raise CommandFailed(f"Unknown operation string: {op}")
        modes = {} if target == "9999" else self._app(target).appops
        lines = []
        if ("uid", op) in modes:
            lines.append(f"Uid mode: {op}: {modes['uid', op]}")
        if ("package", op) in modes:
            lines.append(f"{op}: {modes['package', op]}; time=+1m ago")
        if not lines:
            lines = ["No operations.", f"Default mode: {self.op_defaults[op]}"]
        return "".join(f"{line}\n" for line in lines)

    def _dumpsys(self, package: str) -> str:
        app = self._app(package)

        def runtime(flip: bool) -> str:
            return "".join(
                f"        {p}: granted={str(g != flip).lower()}, flags=[ ]\n"
                for p, g in app.runtime.items()
            )

        entry = (
            f"  Package [{package}] (1a2b):\n"
            "    User 0: ceDataInode=1 installed=true enabled=0\n"
            "      runtime permissions:\n"
        )
        return (
            f"Packages:\n{entry}{runtime(False)}"
            f"Hidden system packages:\n{entry}{runtime(True)}"
        )

    def _app(self, package: str) -> FakeApp:
        if package not in self.apps:
            raise CommandFailed(f"Unknown package: {package}")
        return self.apps[package]
