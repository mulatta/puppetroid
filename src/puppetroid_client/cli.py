import argparse
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import chat
from .command import SCRIPTS, Command, new_parser, table
from .failure import Exit, Failure
from .http import Api, Body
from .output import note, open_streams, read_or_not
from .services import (
    EXAMPLE,
    PLACE,
    SERVICES,
    ConfigError,
    Service,
    load_services,
    services_path,
)
from .show import as_json, row

INTERRUPTED = 130
NOT_BUILT = "the commands of this kind are not built yet"
COMMANDS: dict[str, tuple[Command, ...]] = {"chat": chat.COMMANDS}
CODES = (
    ("0", "done"),
    ("1", "not done"),
    ("2", "the command or the configuration cannot be read"),
    ("3", "send, outbox: nobody knows whether it was sent. Look before you repeat"),
    ("4", "send, outbox: it still waits"),
)
CONFIGURATION = f"""\
configuration:
  {PLACE}, or --config FILE, names the services:
  {EXAMPLE}"""
TOKENS = """\
The token is in a file, or a command prints it: {"command": ["PROGRAM", "WORD"]}.
A token written into the configuration itself is refused. While the command runs,
other programs on this machine can read its words, so write the name of the
token there and never the token."""


def main(argv: Sequence[str] | None = None) -> int:
    open_streams()
    try:
        code = _run(argv)
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        return Exit.DONE
    except KeyboardInterrupt:
        return INTERRUPTED
    finally:
        for stream in (sys.stdout, sys.stderr):
            with read_or_not(stream):
                pass


def _run(argv: Sequence[str] | None) -> int:
    root = new_parser(
        "puppetroid",
        "Read and answer the chats of a phone through its services, with a token.",
        *(
            table(f"commands of a {kind} service", _summaries(commands))
            for kind, commands in COMMANDS.items()
        ),
        table("exit codes", CODES),
        CONFIGURATION,
        "puppetroid SERVICE COMMAND --help says more about a command.",
    )
    root.add_argument(
        "--config",
        type=Path,
        metavar="FILE",
        help=f"the configuration (default: {PLACE}, or puppetroid/services.json in"
        " $XDG_CONFIG_HOME)",
    )
    root.add_argument(
        "service",
        metavar="SERVICE",
        help=f"the name of a service in the configuration, or {SERVICES} to list them"
        " and their health",
    )
    root.add_argument("words", nargs=argparse.REMAINDER, metavar="COMMAND ...")
    given = root.parse_args(argv)
    listing = _listing(given.words) if given.service == SERVICES else None
    path = given.config or services_path()
    try:
        services = load_services(path)
    except ConfigError as e:
        root.error(str(e))
    if listing is not None:
        return _list(services, listing.json)
    if given.service not in services:
        names = ", ".join(sorted(services)) or "none"
        root.error(f"{path} has no service {given.service!r}. It has {names}")
    service = services[given.service]
    if service.kind not in COMMANDS:
        root.error(f"{service.name} is of the kind {service.kind}, and {NOT_BUILT}")
    return _command(service, given.words)


def _command(service: Service, words: Sequence[str]) -> int:
    parser = new_parser(
        f"puppetroid {service.name}", f"The commands of the {service.kind} service."
    )
    named = parser.add_subparsers(metavar="COMMAND", required=True)
    for command in COMMANDS[service.kind]:
        made = named.add_parser(
            command.name,
            help=command.help,
            description=_sentence(command.help),
            epilog="\n\n".join((*command.about, SCRIPTS)),
            formatter_class=parser.formatter_class,
            allow_abbrev=False,
        )
        command.arguments(made)
        _json_option(made)
        made.set_defaults(command=command)
    args = parser.parse_args(words)
    try:
        return args.command.run(Api(service.address, service.token), args)
    except Failure as e:
        note(f"{service.name}: {e}")
        return e.exit or args.command.failure


def _listing(words: Sequence[str]) -> argparse.Namespace:
    parser = new_parser(
        f"puppetroid {SERVICES}",
        "List the configured services and their health.",
        "columns: the name, the kind, the url, ok or the problem, the time of the last"
        "\nmessage",
        "It ends with 1 when one of them has a problem, or has a kind whose commands are"
        " not\nbuilt yet. With --json, each line is one JSON object, health holds what the"
        " service\nsaid of itself, and ok is null when the service was not asked.",
        CONFIGURATION,
        TOKENS,
    )
    _json_option(parser)
    return parser.parse_args(words)


def _list(services: dict[str, Service], whole: bool) -> int:
    listed = sorted(services.values(), key=lambda service: service.name)
    with ThreadPoolExecutor() as pool:
        found = list(pool.map(_health, listed))
    failed = False
    with read_or_not(sys.stdout):
        for service, (health, problem) in zip(listed, found, strict=True):
            built = service.kind in COMMANDS
            failed = failed or problem is not None
            url = service.address.url
            entry = {"name": service.name, "kind": service.kind, "url": url}
            if whole:
                ok = problem is None if built else None
                state = {"ok": ok, "problem": problem, "health": health}
                print(as_json(entry | state))
            else:
                last = None if health is None else chat.last_message(health)
                print(row(*entry.values(), problem or "ok", last))
    return Exit.FAILED if failed else Exit.DONE


def _health(service: Service) -> tuple[Body | None, str | None]:
    if service.kind not in COMMANDS:
        return None, NOT_BUILT
    try:
        health = chat.health(Api(service.address, service.token))
    except Failure as e:
        return None, str(e)
    return health, chat.trouble(health)


def _summaries(commands: Sequence[Command]) -> list[tuple[str, str]]:
    return [(command.name, command.help) for command in commands]


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."


def _json_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print JSON lines")
