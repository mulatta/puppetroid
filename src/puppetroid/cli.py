import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any

from . import printed
from .adapter import COMMAND_FD
from .adapter.clients import listen_address
from .adb import Adb, connect
from .config import (
    ConfigError,
    access_json,
    only_device,
    parse_config,
    parse_rights,
)
from .gateway import CLIENT_SOCKET
from .gateway import Server as Gateway
from .model import Desired, Finding, Package
from .owner import serve
from .peer import ROOT
from .reconcile import CommandFailed, plan, reconcile, snapshot
from .socket import peer_uid

OWNER_SOCKET = Path("/run/puppetroid/owner.sock")
NO_DIFF, ERROR, DIFFERS = 0, 1, 2
COMMAND = re.compile(r"[a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)*")


def _config_path(arg: str | None) -> Path:
    return Path(
        arg or os.environ.get("PUPPETROID_CONFIG") or "/etc/puppetroid/config.json"
    )


def _declared(args: argparse.Namespace) -> dict[str, Desired]:
    return parse_config(json.loads(_config_path(args.config).read_text())).devices


def _desired(args: argparse.Namespace) -> tuple[str, Desired]:
    devices = _declared(args)
    device = args.device or only_device(devices)
    if device not in devices:
        raise ConfigError(f"device {device!r} is not declared")
    return device, devices[device]


def _owner_stopped(path: Path) -> None:
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError):
            return
        except OSError as e:
            raise OSError(
                f"--direct runs only while the owner is stopped, and {path}"
                f" does not tell: {e.strerror or e}"
            ) from None
    raise OSError(
        f"the owner runs at {path}, and --direct would leave no audit record;"
        " use a client's token to go through the owner, or stop the owner to"
        " repair it"
    )


def _phone(device: str, as_json: bool) -> Adb:
    phone = connect(device)
    if isinstance(phone, Finding):
        findings = [asdict(phone)]
        if as_json:
            print(json.dumps({"device": device, "findings": findings}))
        else:
            print(*printed.found(device, findings), sep="\n")
        raise SystemExit(ERROR)
    return phone


def _repairs(args: argparse.Namespace) -> None:
    if not args.direct or os.geteuid() != ROOT:
        raise PermissionError(
            f"{args.command}: only root runs it here, with --direct and while the"
            f" owner is stopped; with a client's token, run puppetroid {args.command}"
        )
    _owner_stopped(args.socket)


def _observe(args: argparse.Namespace) -> int:
    _repairs(args)
    phone = _phone(args.device or only_device(_declared(args)), args.json)
    state = snapshot(phone, args.package)
    print(json.dumps(state, indent=None if args.json else 2))
    return NO_DIFF


def _plan(args: argparse.Namespace) -> int:
    _repairs(args)
    device, desired = _desired(args)
    planned = {"device": device} | plan(_phone(device, args.json), desired)
    print(json.dumps(planned) if args.json else "\n".join(printed.planned(planned)))
    return DIFFERS if planned["actions"] or planned["findings"] else NO_DIFF


def _apply(args: argparse.Namespace) -> int:
    _repairs(args)
    device, desired = _desired(args)
    ran = reconcile(_phone(device, args.json), desired)
    result = {"device": device, "findings": [asdict(f) for f in ran]}
    print(json.dumps(result) if args.json else "\n".join(printed.applied(result)))
    return DIFFERS if result["findings"] else NO_DIFF


def _access(args: argparse.Namespace) -> int:
    declared = parse_rights(json.loads(args.config.read_text()))
    for right in printed.rights(access_json(declared.adapters, declared.clients)):
        print(right)
    return NO_DIFF


def _serve(args: argparse.Namespace) -> int:
    return asyncio.run(
        serve(_config_path(args.config), args.interval, args.adapters_group)
    )


def relay(
    program: list[str], requests: IO[str], answers: IO[str], uid: int, log: IO[str]
) -> None:
    argv = json.loads(requests.readline() or "null")
    reported = None
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        result = {"status": ERROR, "stdout": "", "stderr": "puppetroid: bad request\n"}
    else:
        read, write = os.pipe()
        with os.fdopen(read, "rb") as reports:
            try:
                ran = subprocess.run(
                    [*program, *argv],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    check=False,
                    pass_fds=(write,),
                    env=os.environ | {COMMAND_FD: str(write)},
                )
            finally:
                os.close(write)
            name = reports.read(256).decode("ascii", "replace")
        reported = name if COMMAND.fullmatch(name) else None
        result = {"status": ran.returncode, "stdout": ran.stdout, "stderr": ran.stderr}
    print(
        json.dumps({"uid": uid, "command": reported, "status": result["status"]}),
        file=log,
        flush=True,
    )
    answers.write(json.dumps(result) + "\n")
    answers.flush()


def _gateway(args: argparse.Namespace) -> int:
    Gateway(args.listen, args.socket).serve_forever()
    return NO_DIFF


def _relay(args: argparse.Namespace) -> int:
    with socket.socket(fileno=os.dup(sys.stdin.fileno())) as caller:
        uid = peer_uid(caller)
    relay(args.program, sys.stdin, sys.stdout, uid, sys.stderr)
    return NO_DIFF


DESCRIPTION = """\
Run the owner and its gateway, and repair a phone while the owner is stopped. Each
other command on a phone is a client's: puppetroid, with a token."""


def _parser() -> argparse.ArgumentParser:
    device_help = "the device to work on; may be left out when only one is declared"
    socket_help = f"the owner's socket (default: {OWNER_SOCKET})"
    config_help = (
        "the config to read (default: $PUPPETROID_CONFIG, then"
        " /etc/puppetroid/config.json)"
    )
    parser = argparse.ArgumentParser(
        prog="puppetroid-owner",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="COMMAND",
        title="commands",
    )

    def command(name: str, help: str, **kwargs: Any) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=help, description=help, **kwargs)

    for name, run, help, json_help in (
        (
            "observe",
            _observe,
            "print the phone's state as JSON in the shape of a declaration",
            "print the JSON on one line",
        ),
        (
            "plan",
            _plan,
            "print what apply would change; exit 2 when something differs",
            "print the actions and findings as JSON",
        ),
        (
            "apply",
            _apply,
            (
                "reconcile the phone with its declaration now and print the"
                " findings left; exit 2 when some are left"
            ),
            "print the findings as JSON",
        ),
    ):
        sub = command(name, help)
        sub.add_argument("device", nargs="?", help=device_help)
        sub.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
        sub.add_argument("--json", action="store_true", help=json_help)
        sub.add_argument(
            "--direct",
            action="store_true",
            help="reach the phone through adb here, around the owner and its"
            " audit; only root, and only while the owner is stopped, to repair it",
        )
        sub.add_argument("--config", help=f"with --direct, {config_help}")
        sub.set_defaults(run=run, package=[])
    commands.choices["observe"].add_argument(
        "--package",
        action="append",
        type=Package,
        help="also print the runtime permissions of this package; repeat it"
        " for more packages",
    )
    access = command(
        "access",
        "print what each adapter and client may do, one right on each line",
        epilog="Before a deploy, compare them with the lines of puppetroid access,"
        " to see what an update of an adapter asks for.",
    )
    access.add_argument(
        "--config",
        type=Path,
        required=True,
        help="the config.json to read, such as one that is not deployed yet",
    )
    access.set_defaults(run=_access)
    serve_parser = command("serve", "run the owner; its systemd unit starts it")
    serve_parser.add_argument("--config", help=config_help)
    serve_parser.add_argument(
        "--interval",
        type=int,
        default=300,
        help="seconds between scheduled reconcile runs (default: 300)",
    )
    serve_parser.add_argument(
        "--adapters-group", help="the group whose members may open owner.sock"
    )
    serve_parser.set_defaults(run=_serve)
    gateway = command(
        "gateway",
        "pass the requests of clients with a token on to the owner; its systemd"
        " unit starts it",
    )
    gateway.add_argument(
        "--listen",
        type=listen_address,
        required=True,
        metavar="HOST:PORT",
        help="the address of the port, which has no TLS",
    )
    gateway.add_argument(
        "--socket",
        type=Path,
        default=CLIENT_SOCKET,
        help=f"the owner's socket for clients (default: {CLIENT_SOCKET})",
    )
    gateway.set_defaults(run=_gateway)
    adapter_cli = commands.add_parser(
        "adapter-cli", description="run an adapter's CLI as its user for a client"
    ).add_subparsers(dest="action", required=True)
    serve_cli = adapter_cli.add_parser(
        "serve",
        help="read the arguments from stdin, run the program with them, and"
        " write its output and exit status to stdout",
    )
    serve_cli.add_argument("program", nargs="+")
    serve_cli.set_defaults(run=_relay)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except (ConfigError, CommandFailed, OSError, ValueError) as e:
        print(f"puppetroid-owner: {e}", file=sys.stderr)
        return ERROR
