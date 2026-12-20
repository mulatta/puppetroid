import argparse
import asyncio
import getpass
import json
import os
import re
import socket
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any

from .adapter import COMMAND_FD
from .adb import Adb, connect
from .config import ConfigError, only_device, parse_config
from .hosts import Host, hosts_path, load_hosts, over_ssh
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
from .socket import MAX_STDIN, peer_uid

OWNER_SOCKET = Path("/run/puppetroid/owner.sock")
NO_DIFF, ERROR, DIFFERS = 0, 1, 2
COMMAND = re.compile(r"[a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)*")
ADAPTER = re.compile(r"[a-z][a-z0-9-]*")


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


def _print_findings(device: str, findings: list[Finding], as_json: bool) -> None:
    if as_json:
        print(json.dumps({"device": device, "findings": [asdict(f) for f in findings]}))
        return
    for f in findings:
        values = f" ({f.current!r} -> {f.desired!r})" if f.desired is not None else ""
        detail = f": {f.detail}" if f.detail else ""
        print(f"{device}: {f.reason} {f.path or 'device'}{values}{detail}")


def _owner_stopped() -> None:
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(OWNER_SOCKET))
        except (FileNotFoundError, ConnectionRefusedError):
            return
        except OSError as e:
            raise OSError(
                f"--direct runs only while the owner is stopped, and {OWNER_SOCKET}"
                f" does not tell: {e.strerror or e}"
            ) from None
    raise OSError(
        f"the owner runs at {OWNER_SOCKET}, and --direct would leave no audit"
        " record; use puppetroid shell, or stop the owner to repair it"
    )


def _phone(device: str, as_json: bool) -> Adb:
    phone = connect(device)
    if isinstance(phone, Finding):
        _print_findings(device, [phone], as_json)
        raise SystemExit(ERROR)
    return phone


def _observe(args: argparse.Namespace) -> int:
    _owner_stopped()
    phone = _phone(args.device or only_device(_declared(args)), args.json)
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
    _owner_stopped()
    device, desired = _desired(args)
    actions, findings = diff(desired, observe(_phone(device, args.json), desired))
    if args.json:
        print(
            json.dumps(
                {
                    "device": device,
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
            print(f"{device}: {a.verb} {a.path} {a.current!r} -> {a.desired!r}")
        _print_findings(device, findings, as_json=False)
        if not actions and not findings:
            print(f"{device}: no changes")
    return DIFFERS if actions or findings else NO_DIFF


def _apply(args: argparse.Namespace) -> int:
    _owner_stopped()
    device, desired = _desired(args)
    findings = reconcile(_phone(device, args.json), desired)
    _print_findings(device, findings, args.json)
    if not findings and not args.json:
        print(f"{device}: converged")
    return DIFFERS if findings else NO_DIFF


def _serve(args: argparse.Namespace) -> int:
    return asyncio.run(
        serve(_config_path(args.config), args.interval, args.adapters_group)
    )


def _ran(result: dict[str, Any]) -> int:
    sys.stdout.write(result["stdout"])
    sys.stderr.write(result["stderr"])
    return result["status"]


def _exchange(
    path: Path,
    request: object,
    on_event: Callable[[dict[str, Any]], None] = lambda event: None,
) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX) as connection:
        try:
            connection.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError) as e:
            raise OSError(f"the owner is not running at {path}: {e.strerror}") from None
        with connection.makefile("rw") as stream:
            stream.write(json.dumps(request) + "\n")
            stream.flush()
            while line := stream.readline():
                message = json.loads(line)
                if "event" not in message:
                    return message
                on_event(message)
    raise OSError(f"the owner at {path} closed the connection")


def _script() -> str | None:
    if sys.stdin.isatty():
        return None
    given = sys.stdin.buffer.read(MAX_STDIN + 1)
    if len(given) > MAX_STDIN:
        raise ValueError(f"shell: the input is over {MAX_STDIN} bytes")
    try:
        return given.decode() or None
    except UnicodeDecodeError:
        raise ValueError("shell: the input is not UTF-8") from None


def _shell(args: argparse.Namespace) -> int:
    device = {} if args.device is None else {"device": args.device}
    stdin = {} if args.stdin is None else {"stdin": args.stdin}
    request = {
        "id": 1,
        "op": "phone.shell",
        "args": device | {"argv": args.argv} | stdin,
    }
    response = _exchange(args.socket, request)
    if not response["ok"]:
        print(f"puppetroid: {response['error']}", file=sys.stderr)
        return ERROR
    return _ran(response["result"])


def _verify(args: argparse.Namespace) -> int:
    response = _exchange(args.socket, {"id": 1, "op": "audit.verify"})
    if not response["ok"]:
        print(f"puppetroid: {response['error']}", file=sys.stderr)
        return ERROR
    result = response["result"]
    if args.json:
        print(json.dumps(result))
    elif not result["intact"]:
        print(f"audit: broken at id {result['id']}: {result['why']}")
    elif result["first"] is None:
        print("audit: no records yet")
    else:
        print(f"audit: ids {result['first']} to {result['last']} are intact")
        if result["deleted_before"]:
            print(
                f"audit: the records before id {result['first']} went with the"
                " months that the retention deleted"
            )
    return NO_DIFF if result["intact"] else DIFFERS


def _value() -> str:
    if sys.stdin.isatty():
        value = getpass.getpass("number or text: ")
    else:
        value = sys.stdin.read().removesuffix("\n")
    if not value:
        raise ValueError("give a number or a text on standard input")
    return value


def _find(args: argparse.Namespace) -> int:
    request = {"id": 1, "op": "audit.find", "args": {"value": args.value}}
    response = _exchange(args.socket, request, lambda event: print(event["line"]))
    if not response["ok"]:
        print(f"puppetroid: {response['error']}", file=sys.stderr)
        return ERROR
    result = response["result"]
    print(
        f"audit: records that name {result['hash']}: {result['found']}", file=sys.stderr
    )
    return NO_DIFF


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


def _relay(args: argparse.Namespace) -> int:
    with socket.socket(fileno=os.dup(sys.stdin.fileno())) as caller:
        uid = peer_uid(caller)
    relay(args.program, sys.stdin, sys.stdout, uid, sys.stderr)
    return NO_DIFF


def _call(args: argparse.Namespace) -> int:
    return _ran(_exchange(args.socket, args.argv))


def _parser() -> tuple[argparse.ArgumentParser, frozenset[str]]:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config")
    common.add_argument("--json", action="store_true")
    common.add_argument("--direct", action="store_true")
    parser = argparse.ArgumentParser(
        prog="puppetroid",
        epilog="puppetroid NAME ARGS ... runs the adapter's CLI puppetroid-NAME",
    )
    parser.add_argument(
        "--host",
        metavar="NAME",
        help=f"run the command on this host of {hosts_path()} over ssh;"
        " its default host when left out",
    )
    parser.add_argument(
        "--local", action="store_true", help="run the command here, on no host"
    )
    parser.set_defaults(here=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("observe", _observe), ("plan", _plan), ("apply", _apply)):
        sub = commands.add_parser(name, parents=[common])
        sub.add_argument(
            "device", nargs="?", help="the device; the config's only one when left out"
        )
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
    serve_parser.set_defaults(run=_serve, direct=True, here=True)
    shell = commands.add_parser(
        "shell",
        usage="puppetroid shell [--socket SOCKET] [device] [-- argv ...]",
        help="run one command in the phone's shell through the owner,"
        " recorded in the audit; without argv, sh runs the script on"
        " standard input",
    )
    shell.add_argument("--socket", type=Path, default=OWNER_SOCKET)
    shell.add_argument(
        "device", nargs="?", help="the device; the owner's only one when left out"
    )
    shell.set_defaults(run=_shell, direct=True)
    audit = commands.add_parser(
        "audit", help="check and search the audit through the owner"
    ).add_subparsers(dest="action", required=True)
    verify = audit.add_parser(
        "verify",
        help="check the hash chain of the months kept and name the first bad id",
    )
    verify.add_argument("--json", action="store_true")
    find = audit.add_parser(
        "find",
        help="read a number or a text on standard input and print the records"
        " that name its keyed hash",
    )
    for sub, run in ((verify, _verify), (find, _find)):
        sub.add_argument("--socket", type=Path, default=OWNER_SOCKET)
        sub.set_defaults(run=run, direct=True)
    adapter_cli = commands.add_parser(
        "adapter-cli", help="run an adapter's CLI as its user for an operator"
    ).add_subparsers(dest="action", required=True)
    serve_cli = adapter_cli.add_parser(
        "serve",
        help="read the arguments from stdin, run the program with them, and"
        " write its output and exit status to stdout",
    )
    serve_cli.add_argument("program", nargs="+")
    serve_cli.set_defaults(run=_relay, direct=True, here=True)
    call = adapter_cli.add_parser(
        "call", help="send the arguments to the socket and print what comes back"
    )
    call.add_argument("socket", type=Path)
    call.add_argument("argv", nargs="+", help="the arguments, after --")
    call.set_defaults(run=_call, direct=True, here=True)
    return parser, frozenset(commands.choices)


def _target(argv: list[str]) -> tuple[Host | None, list[str]]:
    name, local = None, False
    while argv:
        if argv[0] == "--local":
            local, argv = True, argv[1:]
        elif argv[0] == "--host" and len(argv) > 1:
            name, argv = argv[1], argv[2:]
        elif argv[0].startswith("--host="):
            name, argv = argv[0].removeprefix("--host="), argv[1:]
        else:
            break
    if local and name is not None:
        raise ConfigError("--host and --local exclude each other")
    return None if local else load_hosts(hosts_path()).pick(name), argv


def _forward(host: Host, argv: list[str], given: bytes | None) -> int:
    return subprocess.run(over_ssh(host, argv), input=given, check=False).returncode


def _adapter(argv: list[str]) -> int:
    wrapper = f"puppetroid-{argv[0]}"
    try:
        return subprocess.run([wrapper, *argv[1:]], check=False).returncode
    except FileNotFoundError:
        raise OSError(
            f"{argv[0]} is no command of puppetroid, and {wrapper} is not on PATH"
        ) from None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser, builtins = _parser()
    try:
        host, argv = _target(argv)
        if argv and argv[0] not in builtins and ADAPTER.fullmatch(argv[0]):
            return _forward(host, argv, None) if host else _adapter(argv)
    except (ConfigError, OSError) as e:
        print(f"puppetroid: {e}", file=sys.stderr)
        return ERROR
    head, command = argv, []
    if argv[:1] == ["shell"] and "--" in argv:
        split = argv.index("--")
        head, command = argv[:split], argv[split + 1 :]
    args = parser.parse_args(head)
    if not args.direct:
        print(
            f"puppetroid: {args.command} reaches the phone only with --direct,"
            " which runs only while the owner is stopped",
            file=sys.stderr,
        )
        return ERROR
    try:
        given = None
        if args.run is _shell:
            args.stdin = _script()
            if not command and args.stdin is None:
                parser.error(
                    "shell: give the command after --, or a script on standard"
                    " input, as in puppetroid shell < check.sh"
                )
            args.argv = command or ["sh"]
            given = (args.stdin or "").encode()
        if args.run is _find:
            args.value = _value()
            given = f"{args.value}\n".encode()
        if host is not None and not args.here:
            return _forward(host, argv, given)
        return args.run(args)
    except (ConfigError, CommandFailed, OSError, ValueError) as e:
        print(f"puppetroid: {e}", file=sys.stderr)
        return ERROR
