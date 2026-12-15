from typing import Protocol

from .model import (
    NAMESPACES,
    Action,
    Desired,
    Finding,
    Observed,
    PutSetting,
    Reason,
    diff,
)
from .parse import parse_settings_list


class CommandFailed(Exception):
    pass


class Phone(Protocol):
    def shell(self, *args: str) -> str: ...


def observe(phone: Phone, namespaces: tuple[str, ...] = NAMESPACES) -> Observed:
    settings = {}
    for ns in NAMESPACES:
        if ns in namespaces:
            settings |= parse_settings_list(ns, phone.shell("settings", "list", ns))
    return Observed(settings=settings)


def apply(phone: Phone, action: Action) -> None:
    match action:
        case PutSetting(namespace, key, value):
            phone.shell("settings", "put", namespace, key, value)


def reconcile(phone: Phone, desired: Desired) -> list[Finding]:
    namespaces = tuple({ns for ns, _ in desired.settings})
    failed: list[Finding] = []
    for action in diff(desired, observe(phone, namespaces)):
        try:
            apply(phone, action)
        except CommandFailed as e:
            failed.append(
                Finding(
                    action.path,
                    Reason.COMMAND_FAILED,
                    action.current,
                    action.value,
                    str(e),
                )
            )
    failed_paths = {f.path for f in failed}
    return failed + [
        Finding(a.path, Reason.DIFFERS, a.current, a.value)
        for a in diff(desired, observe(phone, namespaces))
        if a.path not in failed_paths
    ]
