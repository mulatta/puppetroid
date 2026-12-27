import argparse
import asyncio
import contextlib
import logging
import os
import re
import signal
import sqlite3
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from puppetroid.adapter import COMMAND_FD, SOCKET
from puppetroid.adapter.clients import client_name, declared_client, listen_address
from puppetroid.adapter.state import alone
from puppetroid.adapter.stderr import STDERR

from . import store
from .api import Api, bound
from .call import Client, Right
from .desk import LONGEST_S, LONGEST_TAKEN_S, Desk
from .dials import PER_DAY, Dials
from .holds import Holds, Past
from .numbers import COUNTRY, Numbers, Standing, start, written
from .store import NotAStore, Store, UnknownVersion

NAME = "calls"

log = logging.getLogger(__name__)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog=f"puppetroid-{NAME}")
    root.add_argument(
        "--state-dir",
        type=Path,
        default=Path(f"/var/lib/puppetroid-{NAME}"),
        help="the directory of the store (default: %(default)s)",
    )
    commands = root.add_subparsers(dest="command", required=True)
    serve = commands.add_parser(
        "serve", help="serve the calls of the phone and their audio to clients"
    )
    serve.add_argument(
        "--listen",
        type=listen_address,
        required=True,
        metavar="HOST:PORT",
        help="the address of the API, which has no TLS",
    )
    serve.add_argument(
        "--client",
        action="append",
        type=declared_client,
        required=True,
        dest="clients",
        metavar="NAME=sha256:HEX",
        help="a client of the API: its name and the SHA-256 hash of its token."
        " Give it once for each client",
    )
    serve.add_argument(
        "--longest-call",
        type=_seconds,
        default=LONGEST_S,
        metavar="SECONDS",
        help="the time after its answer at which a call is ended"
        " (default: %(default)s)",
    )
    serve.add_argument(
        "--take",
        action="append",
        type=client_name,
        default=[],
        dest="takers",
        metavar="NAME",
        help="a client that may take a call from the client that holds it, while the"
        " other party stays connected. Give it once for each such client",
    )
    serve.add_argument(
        "--dial",
        action="append",
        type=_dialer,
        default=[],
        dest="dialers",
        metavar="NAME=listed|any",
        help="a client that may place calls: to each allowed number with listed, or"
        " to each number of the country that is not blocked with any. It needs"
        " --country. Give it once for each such client",
    )
    serve.add_argument(
        "--never-dial",
        action="append",
        type=_start,
        default=[],
        metavar="+DIGITS",
        help="the start of numbers that no client dials, with the country code, such"
        " as +8260. Give it once for each such start (default: none)",
    )
    serve.add_argument(
        "--dials-per-day",
        type=_count,
        default=PER_DAY,
        metavar="COUNT",
        help="the most calls that the clients together place in 24 hours"
        " (default: %(default)s)",
    )
    serve.add_argument(
        "--longest-taken",
        type=_seconds,
        default=LONGEST_TAKEN_S,
        metavar="SECONDS",
        help="the time after its answer at which a call that was taken is ended,"
        " unless --longest-call is longer (default: %(default)s)",
    )
    serve.add_argument(
        "--country",
        type=_country,
        metavar="+CODE",
        help="the calling code that a number has when the phone shows it with a"
        " single leading 0, such as +82",
    )
    serve.add_argument(
        "--others",
        choices=("ring", "decline", "serve"),
        default="ring",
        help="what happens to a call whose number is neither allowed nor blocked, is"
        " hidden, or cannot be read: it rings on and no client sees it, it is"
        " declined, or clients see it and may answer it (default: %(default)s)",
    )
    serve.add_argument("--adapter", default=NAME, help=argparse.SUPPRESS)
    serve.add_argument("--socket", type=Path, default=SOCKET, help=argparse.SUPPRESS)
    for command, does in (
        ("allow", "let clients see and answer the calls of this number from now on"),
        (
            "deny",
            "take this number off the list, also for a call that rings now",
        ),
        ("block", "decline the calls of this number, and take it off the list"),
        ("unblock", "decline the calls of this number no more, and allow none"),
    ):
        commands.add_parser(command, help=does).add_argument(
            "number",
            type=_number,
            help="the number with its country code, such as +82 10 0000 0001, or a"
            " number that has none, such as 15880000",
        )
    over = commands.add_parser(
        "holds",
        help="print who held which call, once the hold is over: the ID of the call,"
        " the client, incoming or outgoing, whether an answer, a take or a dial began"
        " the hold, its start and its end in UTC, why it ended, and the samples that"
        " the client got and sent",
    )
    over.add_argument("--client", metavar="NAME", help="print only this client's")
    over.add_argument(
        "--since",
        type=_moment,
        metavar="TIME",
        help="print only the holds that began at this time or later, such as"
        " 2026-01-31 or 2026-01-31T09:00, in UTC",
    )
    over.add_argument(
        "--until",
        type=_moment,
        metavar="TIME",
        help="print only the holds that began before this time",
    )
    listing = commands.add_parser("list", help="print each allowed number")
    listing.add_argument(
        "--blocked", action="store_true", help="print each blocked number instead"
    )
    return root


def main(argv: Sequence[str] | None = None) -> int:
    root = parser()
    args = root.parse_args(argv)
    if COMMAND_FD in os.environ:
        os.write(int(os.environ[COMMAND_FD]), args.command.encode())
    if args.command == "serve":
        names, hashes = zip(*args.clients, strict=True)
        if len(set(names)) < len(names):
            root.error("--client names one client twice")
        if len(set(hashes)) < len(hashes):
            root.error("--client gives two clients the same token")
        if not set(args.takers) <= set(names):
            root.error("--take names no --client")
        if not {name for name, _ in args.dialers} <= set(names):
            root.error("--dial names no --client")
        if args.dialers and args.country is None:
            root.error(
                "--dial needs --country, or the service cannot tell which numbers"
                " are at home"
            )
        if args.others == "decline" and args.country is None:
            root.error(
                "--others decline needs --country, or it declines an allowed number"
                " that the phone writes in the national form"
            )
        if args.others == "serve" and args.country is None:
            root.error(
                "--others serve needs --country, or it shows a blocked number that"
                " the phone writes in the national form"
            )
    if not args.state_dir.is_dir():
        print(f"{args.state_dir} is no directory", file=sys.stderr)
        return 1
    path = args.state_dir / store.NAME
    try:
        if args.command == "serve":
            return _serves(args, path)
        with contextlib.closing(Store(path)) as kept:
            return _run(args, kept)
    except (NotAStore, UnknownVersion) as e:
        print(e, file=sys.stderr)
        return 1
    except sqlite3.OperationalError as e:
        if not store.is_locked(e):
            raise
        print(f"{path}: {e}", file=sys.stderr)
        return 1


def _serves(args: argparse.Namespace, path: Path) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s: %(message)s", stream=STDERR
    )
    with alone(args.state_dir) as only:
        if not only:
            log.error("another service runs on %s", args.state_dir)
            return 1
        with contextlib.suppress(asyncio.CancelledError, KeyboardInterrupt):
            asyncio.run(_serve(args, path))
        log.info("stopped")
    return 0


def _run(args: argparse.Namespace, kept: Store) -> int:
    numbers = Numbers(kept)
    match args.command:
        case "allow":
            numbers.allow(args.number)
        case "deny":
            if not numbers.deny(args.number):
                print("this number was not allowed", file=sys.stderr)
                return 1
        case "block":
            numbers.block(args.number)
        case "unblock":
            if not numbers.unblock(args.number):
                print("this number was not blocked", file=sys.stderr)
                return 1
        case "list":
            standing = Standing.BLOCKED if args.blocked else Standing.LISTED
            for number in numbers.numbers(standing):
                print(number)
        case "holds":
            for past in Holds(kept).find(args.client, args.since, args.until):
                print(_told(past))
    return 0


async def _serve(args: argparse.Namespace, path: Path) -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    rights = dict(args.dialers)
    clients = [
        Client(name, name in args.takers, rights.get(name, "none"))
        for name, _ in args.clients
    ]
    async with bound(args.listen) as listener:
        with contextlib.closing(Store(path)) as kept:
            desk = Desk(
                Numbers(kept),
                args.country,
                args.longest_call,
                args.adapter,
                args.socket,
                args.others,
                clients,
                args.longest_taken,
                run=kept.start(),
                dials=Dials(kept),
                holds=Holds(kept),
                dials_per_day=args.dials_per_day,
                never_dial=args.never_dial,
            )
            async with listener.serving(Api(desk, dict(args.clients))) as port:
                log.info("the API listens on port %d", port)
                await desk.run()


def _told(past: Past) -> str:
    started, ended = (
        datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
        for at in (past.started, past.ended)
    )
    return (
        f"{past.call} {past.client} {past.direction} {past.began} {started} {ended}"
        f" {past.why} {past.samples_in} {past.samples_out}"
    )


def _moment(value: str) -> float:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "a time is a date such as 2026-01-31, or a date and a time of day such as"
            " 2026-01-31T09:00"
        ) from None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


def _seconds(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("that is no whole number of seconds")
    return int(value)


def _count(value: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("that is no count")
    return int(value)


def _dialer(value: str) -> tuple[str, Right]:
    name, _, right = value.partition("=")
    match right:
        case "listed" | "any":
            return client_name(name), right
    raise argparse.ArgumentTypeError("a dialer is NAME=listed or NAME=any")


def _country(value: str) -> str:
    if not re.fullmatch(COUNTRY, value):
        raise argparse.ArgumentTypeError(
            "a country is a + and a calling code, such as +82"
        )
    return value


def _number(value: str) -> str:
    try:
        return written(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _start(value: str) -> str:
    try:
        return start(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


if __name__ == "__main__":
    raise SystemExit(main())
