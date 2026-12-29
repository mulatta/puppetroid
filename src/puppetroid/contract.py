import json
from importlib.resources import files
from typing import Any

from .adapter.access import Channel, Role, Rules

OWNER: dict[str, Any] = json.loads(
    files("puppetroid").joinpath("owner.json").read_text()
)
PEERS: dict[object, frozenset[Role]] = {
    op: frozenset(Role(peer) for peer in entry["peers"])
    for op, entry in OWNER["ops"].items()
}
CLAIMS: dict[object, Channel] = {
    op: Channel(entry["claim"])
    for op, entry in OWNER["ops"].items()
    if "claim" in entry
}
PACKAGES = frozenset(op for op in CLAIMS if "package" in OWNER["ops"][op]["args"])
RULES = Rules(PEERS, CLAIMS, PACKAGES)
