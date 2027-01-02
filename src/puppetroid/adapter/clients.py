import argparse
import hashlib
import hmac
import re
from collections.abc import Mapping

CLIENT = re.compile("[a-z][a-z0-9-]{0,31}")
HASH_PREFIX = "sha256:"


def read_token_hash(value: str) -> bytes:
    digest = value.removeprefix(HASH_PREFIX)
    if not value.startswith(HASH_PREFIX) or len(digest) != 64:
        raise ValueError("the token hash is not sha256: and 64 hex digits")
    return bytes.fromhex(digest)


def token_client(clients: Mapping[str, bytes], token: str) -> str | None:
    given = hashlib.sha256(token.encode(errors="surrogateescape")).digest()
    found = None
    for name, digest in clients.items():
        if hmac.compare_digest(given, digest):
            found = name
    return found


def known_client(clients: Mapping[str, bytes], header: str | None) -> str | None:
    scheme, _, token = (header or "").partition(" ")
    found = token_client(clients, token)
    return found if scheme.lower() == "bearer" else None


def listen_address(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    if not host or not port.isascii() or not port.isdigit():
        raise argparse.ArgumentTypeError("an address is HOST:PORT")
    return host.removeprefix("[").removesuffix("]"), int(port)


def client_name(value: str) -> str:
    if not CLIENT.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "the name of a client starts with a lower-case letter and has up to 32"
            " lower-case letters, digits and hyphens"
        )
    return value


def declared_client(value: str) -> tuple[str, bytes]:
    name, _, token_hash = value.partition("=")
    return client_name(name), read_token_hash(token_hash)
