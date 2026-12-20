import json
from importlib.resources import files
from typing import Any

OWNER: dict[str, Any] = json.loads(
    files("puppetroid").joinpath("owner.json").read_text()
)
