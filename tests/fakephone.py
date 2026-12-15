from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path

from puppetroid.reconcile import CommandFailed


@dataclass
class FakeApp:
    version: int
    enabled: bool = True
    third_party: bool = True


class FakePhone:
    def __init__(
        self,
        *,
        apps: dict[str, FakeApp] | None = None,
        settings: dict[str, dict[str, str]] | None = None,
        apks: dict[Path, tuple[str, int]] | None = None,
        stuck: AbstractSet[str] = frozenset(),
        failing: AbstractSet[str] = frozenset(),
        imes: AbstractSet[str] = frozenset(),
        input_method: str | None = None,
    ):
        self.apps = apps if apps is not None else {}
        self.settings = settings if settings is not None else {}
        self.apks = apks if apks is not None else {}
        self.stuck = stuck
        self.failing = failing
        self.imes = imes
        self.enabled_imes: set[str] = set()
        self.input_method = input_method
        self.writes: list[tuple[str, ...]] = []
        self.reads = 0

    def install(self, apk: Path) -> None:
        self.writes.append(("install", str(apk)))
        package, version = self.apks[apk]
        if package in self.failing:
            raise CommandFailed("INSTALL_FAILED_INVALID_APK")
        current = self.apps.get(package)
        if current and current.version > version:
            raise CommandFailed("INSTALL_FAILED_VERSION_DOWNGRADE")
        if package not in self.stuck:
            self.apps[package] = FakeApp(version, current.enabled if current else True)

    def shell(self, *args: str) -> str:
        self.reads += 1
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
                return "".join(f"{k}={v}\n" for k, v in self.settings[ns].items())
            case ("settings", "--user", "0", "get", "secure", "default_input_method"):
                return f"{self.input_method or 'null'}\n"
        self.writes.append(args)
        match args:
            case ("pm", "uninstall", "--user", "0", package):
                self._app(package)
                if package not in self.stuck:
                    del self.apps[package]
            case ("pm", "enable" | "disable-user" as verb, "--user", "0", package):
                app = self._app(package)
                if package not in self.stuck:
                    app.enabled = verb == "enable"
            case ("ime", "enable" | "set" as verb, "--user", "0", component):
                if component not in self.imes:
                    raise CommandFailed(f"Unknown input method {component}")
                if verb == "enable":
                    self.enabled_imes.add(component)
                elif component not in self.enabled_imes:
                    raise CommandFailed(f"{component} is not enabled")
                elif component not in self.stuck:
                    self.input_method = component
            case ("settings", "--user", "0", "put", ns, key, value):
                if key not in self.stuck:
                    self.settings[ns][key] = value
            case _:
                raise AssertionError(args)
        return ""

    def _app(self, package: str) -> FakeApp:
        if package not in self.apps:
            raise CommandFailed(f"Unknown package: {package}")
        return self.apps[package]
