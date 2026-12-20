import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any

from .adb import Adb, connect
from .config import ConfigError, parse_config
from .model import (
    NAMESPACES,
    ZEN_MODE,
    ZEN_MODE_ETAG,
    Desired,
    Finding,
    Package,
    diff,
)
from .owner import serve
from .reconcile import (
    CommandFailed,
    observe,
    read_apps,
    read_dnd,
    read_input_method,
    read_panel,
    read_permissions,
    read_settings,
    reconcile,
)

OWNER_SOCKET = Path("/run/puppetroid/owner.sock")
NO_DIFF, ERROR, DIFFERS = 0, 1, 2


def _config_path(arg: str | None) -> Path:
    return Path(
        arg or os.environ.get("PUPPETROID_CONFIG") or "/etc/puppetroid/config.json"
    )


def _desired(args: argparse.Namespace) -> Desired:
    devices = parse_config(json.loads(_config_path(args.config).read_text())).devices
    if args.device not in devices:
        raise ConfigError(f"device {args.device!r} is not declared")
    return devices[args.device]


def _print_findings(device: str, findings: list[Finding], as_json: bool) -> None:
    if as_json:
        print(json.dumps({"device": device, "findings": [asdict(f) for f in findings]}))
        return
    for f in findings:
        values = f" ({f.current!r} -> {f.desired!r})" if f.desired is not None else ""
        detail = f": {f.detail}" if f.detail else ""
        print(f"{device}: {f.reason} {f.path or 'device'}{values}{detail}")


def _phone(args: argparse.Namespace) -> Adb:
    phone = connect(args.device)
    if isinstance(phone, Finding):
        _print_findings(args.device, [phone], args.json)
        raise SystemExit(ERROR)
    return phone


def _observe(args: argparse.Namespace) -> int:
    phone = _phone(args)
    apps = {
        package: {"state": "installed" if state.enabled else "disabled"}
        for package, state in sorted(read_apps(phone).items())
    }
    permissions = {
        package: {
            permission: "grant" if granted else "deny"
            for permission, granted in sorted(
                read_permissions(phone, package).runtime.items()
            )
        }
        for package in args.package
        if package in apps
    }
    settings: dict[str, dict[str, str]] = {}
    for ns in NAMESPACES:
        for (_, key), value in read_settings(phone, ns).items():
            if (ns, key) not in (ZEN_MODE, ZEN_MODE_ETAG):
                settings.setdefault(ns, {})[key] = value
    print(
        json.dumps(
            {
                "apps": apps,
                "permissions": permissions,
                "inputMethod": read_input_method(phone),
                "settings": settings,
                "panel": read_panel(phone),
                "dnd": read_dnd(phone),
            },
            indent=None if args.json else 2,
        )
    )
    return NO_DIFF


def _plan(args: argparse.Namespace) -> int:
    desired = _desired(args)
    actions, findings = diff(desired, observe(_phone(args), desired))
    if args.json:
        print(
            json.dumps(
                {
                    "device": args.device,
                    "actions": [
                        {
                            "action": a.verb,
                            "path": a.path,
                            "current": a.current,
                            "desired": a.desired,
                        }
                        for a in actions
                    ],
                    "findings": [asdict(f) for f in findings],
                }
            )
        )
    else:
        for a in actions:
            print(f"{args.device}: {a.verb} {a.path} {a.current!r} -> {a.desired!r}")
        _print_findings(args.device, findings, as_json=False)
        if not actions and not findings:
            print(f"{args.device}: no changes")
    return DIFFERS if actions or findings else NO_DIFF


def _apply(args: argparse.Namespace) -> int:
    findings = reconcile(_phone(args), _desired(args))
    _print_findings(args.device, findings, args.json)
    if not findings and not args.json:
        print(f"{args.device}: converged")
    return DIFFERS if findings else NO_DIFF


def _serve(args: argparse.Namespace) -> int:
    return asyncio.run(
        serve(_config_path(args.config), args.interval, args.adapters_group)
    )


def _ran(result: dict[str, Any]) -> int:
    sys.stdout.write(result["stdout"])
    sys.stderr.write(result["stderr"])
    return result["status"]


def _exchange(path: Path, request: object) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX) as connection:
        connection.connect(str(path))
        with connection.makefile("rw") as stream:
            stream.write(json.dumps(request) + "\n")
            stream.flush()
            return json.loads(stream.readline())


def _shell(args: argparse.Namespace) -> int:
    request = {
        "id": 1,
        "op": "phone.shell",
        "args": {"device": args.device, "argv": args.argv},
    }
    response = _exchange(args.socket, request)
    if not response["ok"]:
        print(f"puppetroid: {response['error']}", file=sys.stderr)
        return ERROR
    return _ran(response["result"])


def relay(program: list[str], requests: IO[str], answers: IO[str]) -> None:
    argv = json.loads(requests.readline() or "null")
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        result = {"status": ERROR, "stdout": "", "stderr": "puppetroid: bad request\n"}
    else:
        ran = subprocess.run(
            [*program, *argv],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        result = {"status": ran.returncode, "stdout": ran.stdout, "stderr": ran.stderr}
    answers.write(json.dumps(result) + "\n")
    answers.flush()


def _relay(args: argparse.Namespace) -> int:
    relay(args.program, sys.stdin, sys.stdout)
    return NO_DIFF


def _call(args: argparse.Namespace) -> int:
    return _ran(_exchange(args.socket, args.argv))


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config")
    common.add_argument("--json", action="store_true")
    common.add_argument("--direct", action="store_true")
    parser = argparse.ArgumentParser(prog="puppetroid")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("observe", _observe), ("plan", _plan), ("apply", _apply)):
        sub = commands.add_parser(name, parents=[common])
        sub.add_argument("device")
        sub.set_defaults(run=run, package=[])
    commands.choices["observe"].add_argument(
        "--package",
        action="append",
        type=Package,
        help="also print the runtime permissions of this package",
    )
    serve_parser = commands.add_parser("serve")
    serve_parser.add_argument("--config")
    serve_parser.add_argument("--interval", type=int, default=300)
    serve_parser.add_argument(
        "--adapters-group", help="the group whose members may open owner.sock"
    )
    serve_parser.set_defaults(run=_serve, direct=True)
    phone = commands.add_parser("phone", help="work on a phone through the owner")
    phone.add_argument("device")
    actions = phone.add_subparsers(dest="action", required=True)
    shell = actions.add_parser(
        "shell",
        help="run one command in the phone's shell, recorded in the audit",
    )
    shell.add_argument("--socket", type=Path, default=OWNER_SOCKET)
    shell.add_argument("argv", nargs="+", help="the command, after --")
    shell.set_defaults(run=_shell, direct=True)
    adapter_cli = commands.add_parser(
        "adapter-cli", help="run an adapter's CLI as its user for an operator"
    ).add_subparsers(dest="action", required=True)
    serve_cli = adapter_cli.add_parser(
        "serve",
        help="read the arguments from stdin, run the program with them, and"
        " write its output and exit status to stdout",
    )
    serve_cli.add_argument("program", nargs="+")
    serve_cli.set_defaults(run=_relay, direct=True)
    call = adapter_cli.add_parser(
        "call", help="send the arguments to the socket and print what comes back"
    )
    call.add_argument("socket", type=Path)
    call.add_argument("argv", nargs="+", help="the arguments, after --")
    call.set_defaults(run=_call, direct=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.direct:
        print(f"puppetroid: no owner at {OWNER_SOCKET}; pass --direct", file=sys.stderr)
        return ERROR
    try:
        return args.run(args)
    except (ConfigError, CommandFailed, OSError, ValueError) as e:
        print(f"puppetroid: {e}", file=sys.stderr)
        return ERROR
