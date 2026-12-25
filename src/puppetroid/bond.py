import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import Enum, auto
from types import MappingProxyType

from .model import Finding, Reason
from .tell import ADDRESS, Ends


class Policy(Enum):
    ALLOWED = auto()
    FORBIDDEN = auto()
    UNSET = auto()


@dataclass(frozen=True, repr=False)
class Bonds:
    address: str
    devices: frozenset[str]
    policies: Mapping[str, Policy | None]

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
        device = row.removeprefix("(Connected) ").split(maxsplit=1)[0].upper()
        if not ADDRESS.fullmatch(device):
            raise ValueError("unreadable bond")
        devices.add(device)
    else:
        raise ValueError("incomplete bond list")
    following = next((row for row in lines if row), "")
    if following and not re.fullmatch(r"[^:]+:", following):
        raise ValueError("unclear end of bond list")
    return Bonds(address, frozenset(devices), _policies(text, devices))


def _policy(row: str) -> Policy | None:
    rest = row.partition("{profile connection policy(")[2]
    values, closed, _ = rest.partition(")")
    policies = sorted(
        value for value in values.split("|") if value.startswith(("PBAP=", "MAP="))
    )
    if "PBAP=100" in policies or "MAP=100" in policies:
        return Policy.ALLOWED
    if not closed or len(policies) != 2:
        return None
    messages, contacts = policies
    if messages == "MAP=0" and contacts == "PBAP=0":
        return Policy.FORBIDDEN
    if messages in ("MAP=0", "MAP=-1") and contacts in ("PBAP=0", "PBAP=-1"):
        return Policy.UNSET
    return None


def _policies(text: str, devices: set[str]) -> Mapping[str, Policy | None]:
    addresses: dict[str, list[str]] = {}
    for device in devices:
        addresses[device] = [device]
        masked = "XX:XX:XX:XX" + device[-6:]
        addresses.setdefault(masked, []).append(device)

    policies: dict[str, Policy | None] = {}
    for row in _after(text, "Metadata:"):
        if not row:
            break
        candidates = addresses.get(row.split(maxsplit=1)[0].upper(), [])
        policy = _policy(row) if len(candidates) == 1 else None
        for device in candidates:
            if device not in policies or policy is Policy.ALLOWED:
                policies[device] = policy
            elif policies[device] is not Policy.ALLOWED:
                policies[device] = None
    return MappingProxyType(policies)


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
    policy = bonds.policies.get(ends.host)
    if policy is None:
        found.append(Finding("audioLink.access", Reason.COMMAND_FAILED))
    elif policy is Policy.ALLOWED:
        found.append(Finding("audioLink.access", Reason.ACCESS, "allowed", "off"))
    return found
