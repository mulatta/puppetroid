from typing import Any


def found(device: str, findings: list[dict[str, Any]]) -> list[str]:
    printed: list[str] = []
    for f in findings:
        values = (
            f" ({f['current']!r} -> {f['desired']!r})"
            if f["desired"] is not None
            else ""
        )
        detail = f": {f['detail']}" if f["detail"] else ""
        where = f["path"] or "device"
        printed.append(f"{device}: {f['reason']} {where}{values}{detail}")
    return printed


def planned(plan: dict[str, Any]) -> list[str]:
    device = plan["device"]
    actions = [
        f"{device}: {a['action']} {a['path']} {a['current']!r} -> {a['desired']!r}"
        for a in plan["actions"]
    ]
    return [*actions, *found(device, plan["findings"])] or [f"{device}: no changes"]


def applied(run: dict[str, Any]) -> list[str]:
    return found(run["device"], run["findings"]) or [f"{run['device']}: converged"]


def rights(listed: dict[str, Any]) -> list[str]:
    return [
        *(
            f"{name} on {given['device']}: {right}"
            for name, given in sorted(listed["adapters"].items())
            for right in _of_adapter(given)
        ),
        *(
            f"client {name} on {given['device']}: {right}"
            for name, given in sorted(listed.get("clients", {}).items())
            for right in _of_client(given)
        ),
    ]


def _of_screen(given: dict[str, Any]) -> list[str]:
    return [
        *(["the whole screen"] if given["screen"] else []),
        *(f"the screen of {app}" for app in given["apps"]),
        *(
            ["pictures of every app"]
            if given["capture"] == "all"
            else [f"pictures of {app}" for app in given["capture"]]
        ),
    ]


def _of_client(given: dict[str, Any]) -> list[str]:
    untouched = ["touches nothing"] if given["readOnly"] else []
    return [*_of_screen(given), *untouched, *given["powers"]] or ["no rights"]


def _of_adapter(given: dict[str, Any]) -> list[str]:
    macros = [
        line
        for name, grant in sorted(given["grants"].items())
        for line in (
            f"macro {name} works in {grant['app']}",
            *(f"macro {name} taps {node}" for node in grant["tap"]),
            *(f"macro {name} fills {node}" for node in grant["text"]),
        )
    ]
    return [
        *_of_screen(given),
        *(f"reads {channel}" for channel in given["reads"]),
        *(f"acts on {claim}" for claim in given["claims"]),
        *macros,
    ] or ["no rights"]
