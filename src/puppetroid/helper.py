import asyncio
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from . import socket
from .adapter.stderr import log
from .config import ConfigError
from .peer import Lookup, Peers, label, uid_of

if TYPE_CHECKING:
    from .owner import Owner


def resolve_helpers(
    audio_links: Mapping[str, str], peers: Peers, uid_of: Lookup = uid_of
) -> dict[str, int]:
    helpers: dict[str, int] = {}
    for device, user in sorted(audio_links.items()):
        where = f"devices.{device}.audioLink"
        try:
            uid = uid_of(user)
        except KeyError:
            raise ConfigError(f"{where}: this host has no user {user!r}") from None
        peer = peers.identify(uid)
        if peer is not None:
            raise ConfigError(
                f"{where}: {user!r} is {label(peer)} to the owner, "
                "and the helper runs as a user of its own"
            )
        if uid in helpers.values():
            raise ConfigError(f"{where}: another device's helper runs as {user!r}")
        helpers[device] = uid
    return helpers


async def _serve(
    owner: "Owner", reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    uid = socket.peer_uid(writer.get_extra_info("socket"))
    wire = socket.Wire(writer)
    for name, companion in owner.companions.items():
        line = companion.line
        if line is None or owner.helpers.get(name) != uid:
            continue
        link = line.plug(wire)
        if link is not None:
            log(f"{name}: audio link up")
            lost = await socket.carried(reader, wire, partial(line.received, link))
            line.unplug(link)
            log(f"{name}: audio link closed: {lost or 'the helper closed it'}")
        break
    writer.close()


async def listen(owner: "Owner", path: Path) -> asyncio.Server:
    path.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(
        lambda reader, writer: _serve(owner, reader, writer), path
    )
    path.chmod(0o600)
    return server
