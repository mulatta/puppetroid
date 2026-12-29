import argparse
import asyncio
import base64
import contextlib
import logging
import os
import re
import shutil
import signal
import sqlite3
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from puppetroid.adapter import COMMAND_FD, SOCKET, Refused, connect
from puppetroid.adapter.clients import client_name, declared_client, listen_address
from puppetroid.adapter.numbers import Home
from puppetroid.adapter.state import alone
from puppetroid.adapter.stderr import STDERR

from . import store
from .api import Api, bound
from .call import Client, Right
from .desk import LONGEST_S, LONGEST_TAKEN_S, Desk, tell
from .dials import DAY_S, PER_DAY, Dials
from .holds import Holds, Past
from .numbers import COUNTRY, PREFIX, Numbers, Standing, start
from .recordings import (
    CLOSE_S,
    ENCODER,
    KEEP_DAYS,
    PIECE,
    Record,
    Recording,
    Recordings,
    seconds,
)
from .store import NotAStore, Store, UnknownVersion

NAME = "calls"
FILES = "recordings"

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
        help="the calling code of the country whose numbers the phone shows in the"
        " national form, such as +82",
    )
    serve.add_argument(
        "--national-prefix",
        type=_prefix,
        metavar="DIGITS",
        help="the digits that the national form of a number of --country starts"
        " with, such as 0. The service puts the calling code in their place. Give"
        " it empty for a country whose numbers have no such digits. It needs"
        " --country (default: 0 for each calling code that the service knows to"
        " have it, and nothing for the others)",
    )
    serve.add_argument(
        "--others",
        choices=("ring", "decline", "serve"),
        default="ring",
        help="what happens to a call whose number is neither allowed nor blocked, is"
        " hidden, or cannot be read: it rings on and no client sees it, it is"
        " declined, or clients see it and may answer it (default: %(default)s)",
    )
    serve.add_argument(
        "--record",
        action="append",
        type=_recorded,
        default=[],
        dest="records",
        metavar="NAME=sent|both|off",
        help="what the service records of a call while this client holds it: the"
        " audio that the client sent, both sides, or nothing. Give it once for each"
        " client that is not recorded as sent (default: sent)",
    )
    serve.add_argument(
        "--keep-recordings",
        type=_days,
        default=KEEP_DAYS,
        metavar="DAYS",
        help="the days after its end at which the service deletes a recording"
        " (default: %(default)s)",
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
            help="the number with its country code, such as +82 10 0000 0001, in the"
            " national form of the --country that the service started with, or a"
            " number that has no country code, such as 15880000",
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
    kept = commands.add_parser(
        "recordings", help="read the recordings that the service keeps of calls"
    ).add_subparsers(dest="action", required=True)
    kept.add_parser(
        "list",
        help="print each recording's ID, call, client, sides, start in UTC, seconds"
        " (? until the file is measured), seconds that were dropped, seconds that the"
        " phone got and the file lacks (? when that is not known), state, and whether"
        " the audit holds its hashes",
    ).add_argument("--call", help="print only the recordings of this call")
    kept.add_parser(
        "verify",
        help="hash the file of each recording, and the audio it decodes to, and"
        " compare both with the hashes of its row. Says what a recording lacks that"
        " is not whole, also when its file is ok",
    ).add_argument(
        "ids", nargs="*", type=int, metavar="ID", help="a recording (default: all)"
    )
    export = kept.add_parser(
        "export",
        help="print the FLAC file of a recording in base64, after the owner wrote"
        " the export into its audit. Pipe it into `base64 -d`. Says on standard error"
        " what a recording lacks that is not whole",
    )
    export.add_argument("id", type=int, metavar="ID", help="the recording")
    export.add_argument("--adapter", default=NAME, help=argparse.SUPPRESS)
    export.add_argument("--socket", type=Path, default=SOCKET, help=argparse.SUPPRESS)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    root = parser()
    args = root.parse_args(argv)
    if COMMAND_FD in os.environ:
        words = (args.command, getattr(args, "action", None))
        os.write(int(os.environ[COMMAND_FD]), " ".join(filter(None, words)).encode())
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
        if args.national_prefix is not None and args.country is None:
            root.error(
                "--national-prefix needs --country, or the service cannot tell which"
                " calling code takes the place of the prefix"
            )
        try:
            for value in args.never_dial:
                start(value, _home(args))
        except ValueError as e:
            root.error(f"argument --never-dial: {e}")
        if not {name for name, _ in args.records} <= set(names):
            root.error("--record names no --client")
        records = dict.fromkeys(names, "sent") | dict(args.records)
        if set(records.values()) != {"off"} and shutil.which(ENCODER) is None:
            root.error(
                f"the service records calls with {ENCODER}, which is not on the PATH."
                " Install it, or set --record NAME=off for each client"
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
    if "number" in args:
        off = {"deny": Standing.LISTED, "unblock": Standing.BLOCKED}.get(args.command)
        try:
            args.number = numbers.read(args.number, off)
        except ValueError as e:
            print(f"puppetroid-{NAME} {args.command}: {e}", file=sys.stderr)
            return 2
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
        case "recordings":
            return _recordings(args, Recordings(kept, args.state_dir / FILES))
    return 0


async def _serve(args: argparse.Namespace, path: Path) -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    rights, records = dict(args.dialers), dict(args.records)
    clients = [
        Client(
            name,
            name in args.takers,
            rights.get(name, "none"),
            records.get(name, "sent"),
        )
        for name, _ in args.clients
    ]
    files = args.state_dir / FILES
    async with bound(args.listen) as listener:
        with contextlib.closing(Store(path)) as kept:
            files.mkdir(mode=0o700, exist_ok=True)
            numbers, home = Numbers(kept), _home(args)
            numbers.keep_home(home)
            desk = Desk(
                numbers,
                home,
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
                recordings=Recordings(kept, files),
                keep_s=args.keep_recordings * DAY_S,
            )
            try:
                async with listener.serving(Api(desk, dict(args.clients))) as port:
                    log.info("the API listens on port %d", port)
                    await desk.run()
            finally:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(3 * CLOSE_S):
                        await desk.rest()


def _recordings(args: argparse.Namespace, kept: Recordings) -> int:
    match args.action:
        case "list":
            for recording in kept.all(args.call):
                print(_listed(recording))
        case "verify":
            chosen = [
                recording
                for recording in kept.all()
                if not args.ids or recording.id in args.ids
            ]
            missing = set(args.ids) - {recording.id for recording in chosen}
            for id in sorted(missing):
                print(f"{id} unknown")
            good = not missing
            for recording in chosen:
                if recording.sha is None:
                    print(f"{recording.id} {recording.state}")
                    good = good and not args.ids
                    continue
                verdict = kept.verify(recording)
                lacks = "" if recording.whole else f", {recording.condition}"
                print(f"{recording.id} {verdict}{lacks}")
                good = good and verdict == "ok"
            return 0 if good else 1
        case "export":
            named = (args.adapter, args.socket) != (NAME, SOCKET)
            if named and COMMAND_FD in os.environ:
                print(
                    "the owner of the service records the export of an operator, so"
                    " --adapter and --socket are not taken",
                    file=sys.stderr,
                )
                return 1
            recording = kept.get(args.id)
            if recording is None or recording.pcm is None or recording.sha is None:
                print("the service keeps no file of this recording", file=sys.stderr)
                return 1
            if not recording.whole:
                print(
                    f"recording {recording.id} is not whole: {recording.condition}",
                    file=sys.stderr,
                )
            with contextlib.ExitStack() as held:
                try:
                    file = held.enter_context(kept.held(recording.id))
                except OSError:
                    file, verdict = None, "not checked"
                else:
                    verdict = "missing"
                    if file is not None:
                        verdict = kept.compared(recording, file)
                if file is None or verdict != "ok":
                    print(
                        "the recording did not verify, so nothing is printed:"
                        f" {verdict}",
                        file=sys.stderr,
                    )
                    return 1
                try:
                    asyncio.run(_exported(args, recording))
                except (OSError, Refused) as e:
                    print(
                        "the owner did not record the export, so nothing is"
                        f" printed: {e}",
                        file=sys.stderr,
                    )
                    return 1
                at, most = 0, PIECE - PIECE % 57
                while piece := os.pread(file, most, at):
                    sys.stdout.write(base64.encodebytes(piece).decode())
                    at += len(piece)
    return 0


async def _exported(args: argparse.Namespace, recording: Recording) -> None:
    owner = await connect(args.adapter, args.socket)
    try:
        await tell(owner, recording, "exported")
    finally:
        await owner.close()


def _listed(recording: Recording) -> str:
    started = datetime.fromtimestamp(recording.started, UTC)
    length = seconds(recording.frames or 0, recording.rate)
    missing = recording.missing
    return " ".join(
        (
            str(recording.id),
            recording.call,
            recording.client,
            recording.sides,
            started.isoformat(timespec="seconds"),
            "?" if recording.state == "open" else length,
            seconds(recording.dropped, recording.rate),
            "?" if missing is None else seconds(missing, recording.rate),
            recording.state,
            "noted" if recording.noted else "waiting" if recording.sha else "-",
        )
    )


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


def _days(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("that is no whole number of days")
    return int(value)


def _count(value: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("that is no count")
    return int(value)


def _recorded(value: str) -> tuple[str, Record]:
    name, _, record = value.partition("=")
    match record:
        case "sent" | "both" | "off":
            return client_name(name), record
    raise argparse.ArgumentTypeError("a record is NAME=sent, NAME=both or NAME=off")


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


def _prefix(value: str) -> str:
    if not PREFIX.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "a national prefix is at most 3 digits, such as 0"
        )
    return value


def _home(args: argparse.Namespace) -> Home | None:
    if args.country is None:
        return None
    return Home.of(args.country, args.national_prefix)


if __name__ == "__main__":
    raise SystemExit(main())
