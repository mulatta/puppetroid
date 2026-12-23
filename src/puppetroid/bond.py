import re
from collections.abc import Iterator
from dataclasses import dataclass

from .model import Finding, Reason
from .tell import ADDRESS, Ends


@dataclass(frozen=True, repr=False)
class Bonds:
    address: str
    devices: frozenset[str]
    access: frozenset[str]

    def matches(self, ends: Ends) -> bool:
        return ends.phone == self.address and ends.host in self.devices


def _after(text: str, title: str) -> Iterator[str]:
    lines = map(str.strip, text.splitlines())
    for line in lines:
        if line == title:
            break
    return lines


def parse_bonds(address: str, text: str) -> Bonds:
    address = address.strip().upper()
    if not ADDRESS.fullmatch(address) or address == "02:00:00:00:00:00":
        raise ValueError("no phone address")
    devices: set[str] = set()
    lines = _after(text, "Bonded devices:")
    for row in lines:
        if not row:
            break
        device = row.split(maxsplit=1)[0].upper()
        if not ADDRESS.fullmatch(device):
            raise ValueError("unreadable bond")
        devices.add(device)
    else:
        raise ValueError("incomplete bond list")
    following = next((row for row in lines if row), "")
    if following and not re.fullmatch(r"[^:]+:", following):
        raise ValueError("unclear end of bond list")
    access: set[str] = set()
    for row in _after(text, "Metadata:"):
        if not row:
            break
        before, sep, rest = row.partition("{profile connection policy(")
        if not sep:
            continue
        policies = rest.partition(")")[0].split("|")
        if "PBAP=100" in policies or "MAP=100" in policies:
            access.add(before.strip().partition(" ")[0].upper())
    return Bonds(address, frozenset(devices), frozenset(access))


def findings(bonds: Bonds | None, ends: Ends | None) -> list[Finding]:
    if ends is None:
        return [
            Finding("audioLink.host", Reason.COMMAND_FAILED),
            Finding("audioLink", Reason.NO_LINK),
        ]
    if bonds is None:
        return []
    found: list[Finding] = []
    if not bonds.matches(ends):
        found.append(Finding("audioLink.bond", Reason.DIFFERS, "missing", "present"))
    others = bonds.devices - {ends.host}
    if others:
        found.append(
            Finding("audioLink.others", Reason.OTHER_BOND, str(len(others)), "0")
        )
    if ends.host not in bonds.devices:
        return found
    suffix = ends.host[-6:]
    masked = "XX:XX:XX:XX" + suffix in bonds.access
    if masked and any(device.endswith(suffix) for device in others):
        found.append(Finding("audioLink.access", Reason.COMMAND_FAILED))
    elif masked or ends.host in bonds.access:
        found.append(Finding("audioLink.access", Reason.ACCESS, "allowed", "off"))
    return found
