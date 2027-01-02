import argparse
import asyncio
import code
import getpass
import json
import linecache
import os
import re
import socket
import subprocess
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any

from . import adapter
from .adapter import COMMAND_FD
from .adapter.clients import listen_address, read_token_hash
from .adb import Adb, connect
from .config import (
    ConfigError,
    access_json,
    only_device,
    parse_config,
    parse_rights,
)
from .drawing import drawing
from .hosts import Host, hosts_path, load_hosts, over_ssh
from .mcp import serve as serve_mcp
from .model import Desired, Finding, Package
from .owner import serve
from .reconcile import CommandFailed, plan, reconcile, snapshot
from .script import leased
from .socket import MAX_STDIN, PROTOCOL, peer_uid

OWNER_SOCKET = Path("/run/puppetroid/owner.sock")
NO_DIFF, ERROR, DIFFERS = 0, 1, 2
COMMAND = re.compile(r"[a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)*")
ADAPTER = re.compile(r"[a-z][a-z0-9-]*")


class Refused(Exception):
    pass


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


def _print_findings(device: str, findings: list[dict[str, Any]]) -> None:
    for f in findings:
        values = (
            f" ({f['current']!r} -> {f['desired']!r})"
            if f["desired"] is not None
            else ""
        )
        detail = f": {f['detail']}" if f["detail"] else ""
        print(f"{device}: {f['reason']} {f['path'] or 'device'}{values}{detail}")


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
        " leave out --direct to go through the owner, or stop the owner to"
        " repair it"
    )


def _phone(device: str, as_json: bool) -> Adb:
    phone = connect(device)
    if isinstance(phone, Finding):
        findings = [asdict(phone)]
        if as_json:
            print(json.dumps({"device": device, "findings": findings}))
        else:
            _print_findings(device, findings)
        raise SystemExit(ERROR)
    return phone


def _request(op: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"id": 1, "op": op, "args": args, "protocol": PROTOCOL}


def _ask(args: argparse.Namespace, op: str, **given: Any) -> dict[str, Any]:
    device = {} if args.device is None else {"device": args.device}
    response = _exchange(args.socket, _request(op, device | given))
    if not response["ok"]:
        raise Refused(response["error"])
    return response["result"]


def _observe(args: argparse.Namespace) -> int:
    if args.direct:
        _owner_stopped(args.socket)
        phone = _phone(args.device or only_device(_declared(args)), args.json)
        state = snapshot(phone, args.package)
    else:
        state = _ask(
            args,
            "device.observe",
            **({"packages": args.package} if args.package else {}),
        )
    print(json.dumps(state, indent=None if args.json else 2))
    return NO_DIFF


def _plan(args: argparse.Namespace) -> int:
    if args.direct:
        _owner_stopped(args.socket)
        device, desired = _desired(args)
        planned: dict[str, Any] = {"device": device} | plan(
            _phone(device, args.json), desired
        )
    else:
        planned = _ask(args, "device.plan")
    device, actions, findings = (
        planned["device"],
        planned["actions"],
        planned["findings"],
    )
    if args.json:
        print(json.dumps(planned))
    else:
        for a in actions:
            print(
                f"{device}: {a['action']} {a['path']} {a['current']!r}"
                f" -> {a['desired']!r}"
            )
        _print_findings(device, findings)
        if not actions and not findings:
            print(f"{device}: no changes")
    return DIFFERS if actions or findings else NO_DIFF


def _apply(args: argparse.Namespace) -> int:
    if args.direct:
        _owner_stopped(args.socket)
        device, desired = _desired(args)
        ran = reconcile(_phone(device, args.json), desired)
        result: dict[str, Any] = {
            "device": device,
            "findings": [asdict(f) for f in ran],
        }
    else:
        result = _ask(args, "device.reconcile")
    device, findings = result["device"], result["findings"]
    if args.json:
        print(json.dumps(result))
    else:
        _print_findings(device, findings)
        if not findings:
            print(f"{device}: converged")
    return DIFFERS if findings else NO_DIFF


def _screen_rights(given: dict[str, Any]) -> list[str]:
    return [
        *(["the whole screen"] if given["screen"] else []),
        *(f"the screen of {app}" for app in given["apps"]),
        *(
            ["pictures of every app"]
            if given["capture"] == "all"
            else [f"pictures of {app}" for app in given["capture"]]
        ),
    ]


def _client_rights(given: dict[str, Any]) -> list[str]:
    untouched = ["touches nothing"] if given["readOnly"] else []
    return [*_screen_rights(given), *untouched, *given["powers"]] or ["no rights"]


def _rights(given: dict[str, Any]) -> list[str]:
    macros = [
        line
        for name, grant in sorted(given["grants"].items())
        for line in (
            f"macro {name} works in {grant['app']}",
            *(f"macro {name} taps {node}" for node in grant["tap"]),
            *(f"macro {name} fills {node}" for node in grant["text"]),
        )
    ]
    return [
        *_screen_rights(given),
        *(f"reads {channel}" for channel in given["reads"]),
        *(f"acts on {claim}" for claim in given["claims"]),
        *macros,
    ] or ["no rights"]


def _access(args: argparse.Namespace) -> int:
    if args.config is None:
        listed = _ask(args, "access.list")
    else:
        declared = parse_rights(json.loads(args.config.read_text()))
        listed = access_json(declared.adapters, declared.clients)
    for name, given in sorted(listed["adapters"].items()):
        for right in _rights(given):
            print(f"{name} on {given['device']}: {right}")
    for name, given in sorted(listed.get("clients", {}).items()):
        for right in _client_rights(given):
            print(f"client {name} on {given['device']}: {right}")
    return NO_DIFF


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


def _typed(what: str, given: bytes) -> str | None:
    if len(given) > MAX_STDIN:
        raise ValueError(f"{what} is over {MAX_STDIN} bytes")
    try:
        return given.decode() or None
    except UnicodeDecodeError:
        raise ValueError(f"{what} is not UTF-8") from None


def _piped(what: str) -> str | None:
    if sys.stdin.isatty():
        return None
    return _typed(what, sys.stdin.buffer.read(MAX_STDIN + 1))


def _script(args: argparse.Namespace) -> str | None:
    what = "run: the script"
    if args.code is not None:
        return _typed(what, args.code.encode())
    if args.file is not None:
        with args.file.open("rb") as file:
            return _typed(what, file.read(MAX_STDIN + 1))
    return _piped(what)


def _shell(args: argparse.Namespace) -> int:
    device = {} if args.device is None else {"device": args.device}
    stdin = {} if args.stdin is None else {"stdin": args.stdin}
    request = _request("device.shell", device | {"argv": args.argv} | stdin)
    response = _exchange(args.socket, request)
    if not response["ok"]:
        raise Refused(response["error"])
    result = response["result"]
    if "unread" in result:
        raise Refused(
            f"shell: the command ran and gave status {result['status']}, but the"
            " audit could not keep its output, so it is not shown"
        )
    return _ran(result)


class _Script(code.InteractiveInterpreter):
    failed = False

    def showtraceback(self) -> None:
        self.failed = True
        super().showtraceback()


def _run(args: argparse.Namespace) -> int:
    name = "<run>" if args.file is None else str(args.file)
    lines = args.script.splitlines(keepends=True)
    linecache.cache[name] = (len(args.script), None, lines, name)
    try:
        compiled = compile(args.script, name, "exec")
    except SyntaxError as e:
        traceback.print_exception(e, limit=0)
        return ERROR
    with leased(args.socket, PROTOCOL, args.device, args.script, args.lease) as device:
        script = _Script({"__name__": "__main__", "d": device})
        script.runcode(compiled)
    return ERROR if script.failed else NO_DIFF


def _verify(args: argparse.Namespace) -> int:
    response = _exchange(args.socket, _request("audit.verify", {}))
    if not response["ok"]:
        raise Refused(response["error"])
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
    request = _request("audit.find", {"value": args.value})
    response = _exchange(args.socket, request, lambda event: print(event["line"]))
    if not response["ok"]:
        raise Refused(response["error"])
    result = response["result"]
    print(
        f"audit: records that name {result['hash']}: {result['found']}", file=sys.stderr
    )
    return NO_DIFF


def _show(args: argparse.Namespace) -> int:
    record, result = _content(args.socket, args.id)
    if args.picture and "saw" in record and "picture" not in result.get("content", {}):
        _, pictured = _found(args.socket, record["saw"])
        missing = None
        if "content" in record and not result["found"]:
            missing = f"the place of this touch is not drawn: {result['why']}"
            print(f"puppetroid: audit: id {args.id}: {missing}", file=sys.stderr)
        touch = result.get("content", {})
        print(_drawn(record["saw"], pictured, touch, missing))
        return NO_DIFF
    _held(args.id, result)
    if args.picture:
        print(_drawn(args.id, result, {}))
        return NO_DIFF
    shown = {"record": record, "content": result["content"]} | {
        name: result[name] for name in ("output", "lost") if name in result
    }
    print(json.dumps(shown, ensure_ascii=False, indent=2))
    return NO_DIFF


def _content(path: Path, id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    sent: dict[str, Any] = {"record": {}}
    request = _request("audit.content", {"record": id})
    response = _exchange(path, request, sent.update)
    if not response["ok"]:
        raise Refused(response["error"])
    output = {"output": sent["output"]} if "output" in sent else {}
    return sent["record"], response["result"] | output


def _held(id: int, result: dict[str, Any]) -> None:
    if not result["found"]:
        raise Refused(f"audit: id {id}: {result['why']}")


def _found(path: Path, id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    record, result = _content(path, id)
    _held(id, result)
    return record, result


def _drawn(
    id: int, result: dict[str, Any], touch: dict[str, Any], missing: str | None = None
) -> str:
    if "lost" in result:
        raise Refused(f"audit: id {id}: {result['lost']}")
    if "picture" not in result:
        raise Refused(f"audit: id {id}: the record has no picture, only nodes or text")
    return drawing(result["content"]["picture"], result["picture"], touch, missing)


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


def _client(value: str) -> tuple[str, bytes]:
    name, _, digest = value.partition("=")
    try:
        if not name:
            raise ValueError("a client has a name")
        return name, read_token_hash(digest)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{value}: {e}") from None


def _mcp(args: argparse.Namespace) -> int:
    serve_mcp(args.adapter, args.listen, dict(args.clients), args.socket)
    threading.Event().wait()
    return 0


def _relay(args: argparse.Namespace) -> int:
    with socket.socket(fileno=os.dup(sys.stdin.fileno())) as caller:
        uid = peer_uid(caller)
    relay(args.program, sys.stdin, sys.stdout, uid, sys.stderr)
    return NO_DIFF


def _call(args: argparse.Namespace) -> int:
    return _ran(_exchange(args.socket, args.argv))


DESCRIPTION = """\
Work on the phones that a puppetroid owner holds. Each command that works on a
phone goes to the owner, which runs it and records it in its audit. Only
--direct goes around the owner, and only while it is stopped. access --config
reads a file here, and an adapter's CLI works on the adapter's own store."""

SHELL_USAGE = """\
puppetroid shell [--socket SOCKET] [device] -- argv ...
       puppetroid shell [--socket SOCKET] [device] < script
       puppetroid shell [--socket SOCKET] [device] -i -- argv ... < input"""

RUN_USAGE = """\
puppetroid run [--socket SOCKET] [--lease SECONDS] [device] -c CODE
       puppetroid run [--socket SOCKET] [--lease SECONDS] [device] -f FILE
       puppetroid run [--socket SOCKET] [--lease SECONDS] [device] < script"""

RUN_FUNCTIONS = """\
The script is Python, and d is the phone. The run holds one lease of the
device, and each function sends one op to the owner. The audit keeps the
script and each op. A function that fails stops the script: the lease closes
and the exit status is 1. Only the wait functions, exists(timeout=...) and
scroll.to wait for a node, so wait before a tap on a screen that still loads.

  d.app_start(package_name=None, url=None)
                               start the app's launcher activity, or open a link
  d.press(key)                 press home, back or enter
  d.click(x, y)                tap a point, in pixels
  d.long_click(x, y)           hold a point for 1 second
  d.swipe(fx, fy, tx, ty, duration=0.275)
  d.nodes(all=False)           read the screen: a list of nodes
  d.wait_idle(timeout=10)      wait until the screen comes to rest; false when
                               it did not
  d.info  d.window_size()  d.app_current()
                               read the size of the window and the app in front
  d.last_toast                 read the text of the last toast

  d(text=..., description=..., resourceId=..., className=...,
    packageName=..., instance=...) names a node, and it has:

  .click()  .long_click()      tap the centre of the one node that matches
  .set_text(text)              replace the text of a field
  .wait(timeout=10)            wait until a node matches; false when none did
  .wait_gone(timeout=10)       wait until no node matches
  .exists  .count  .get_text() read the matches once
  .nodes(all=False)            read the nodes under the matches
  .child(text=..., ...)        name a node under this one
  .scroll.to(text=..., ...)    scroll this list until a node under it is in
                               view; true when it is
  .scroll.horiz.to(...)        the same for a list that scrolls sideways;
                               .scroll.vert is the default"""


def _wrappers(builtins: frozenset[str]) -> list[str]:
    found: set[str] = set()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            name = entry.name.removeprefix("puppetroid-")
            if (
                name != entry.name
                and ADAPTER.fullmatch(name)
                and entry.is_file()
                and os.access(entry.path, os.X_OK)
            ):
                found.add(name)
    return sorted(found - builtins)


class _Top(argparse.ArgumentParser):
    builtins: frozenset[str] = frozenset()

    def format_help(self) -> str:
        wrappers = _wrappers(self.builtins)
        listed = "".join(f"\n  {name}" for name in wrappers) or " none"
        self.epilog = (
            "puppetroid NAME ARGS ... runs the adapter's CLI puppetroid-NAME."
            f"\nAdapter CLIs on PATH:{listed}"
        )
        return super().format_help()


def _parser() -> tuple[argparse.ArgumentParser, frozenset[str], list[str]]:
    device_help = "the device to work on; may be left out when only one is declared"
    socket_help = f"the owner's socket (default: {OWNER_SOCKET})"
    config_help = (
        "the config to read (default: $PUPPETROID_CONFIG, then"
        " /etc/puppetroid/config.json)"
    )
    parser = _Top(
        prog="puppetroid",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--host",
        metavar="NAME",
        help=f"run the command over ssh on this host of {hosts_path()};"
        " the file's default host when left out",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="run the command here, even when hosts.json names a default host",
    )
    parser.set_defaults(here=False)
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="COMMAND",
        title="commands",
        parser_class=argparse.ArgumentParser,
    )
    shown: list[str] = []

    def command(name: str, help: str, **kwargs: Any) -> argparse.ArgumentParser:
        shown.append(name)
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
            " audit; runs only while the owner is stopped, to repair it",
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
        "print what each adapter may do, one right on each line",
        epilog="Compare the lines before a deploy with the lines of --config to"
        " see what an update of an adapter asks for.",
    )
    access.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
    access.add_argument(
        "--config",
        type=Path,
        help="read this config.json here, such as one that is not deployed yet,"
        " and ask no owner",
    )
    access.set_defaults(run=_access, device=None)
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
    serve_parser.set_defaults(run=_serve, here=True)
    shell = command(
        "shell",
        "run a command or a script in the phone's shell",
        usage=SHELL_USAGE,
        epilog="Without a command, sh runs the script on standard input. A"
        " command after -- gets standard input only with -i.",
    )
    shell.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
    shell.add_argument(
        "-i",
        dest="input",
        action="store_true",
        help="give standard input to the command after --",
    )
    shell.add_argument("device", nargs="?", help=device_help)
    shell.set_defaults(run=_shell)
    run = command(
        "run",
        "run a Python script whose functions drive the phone's screen",
        usage=RUN_USAGE,
        epilog=RUN_FUNCTIONS,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    run.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
    run.add_argument(
        "--lease",
        type=int,
        metavar="SECONDS",
        help="hold the device this long, up to its cliLeaseTimeout"
        " (default: its leaseTimeout)",
    )
    run.add_argument("device", nargs="?", help=device_help)
    source = run.add_mutually_exclusive_group()
    source.add_argument("-c", dest="code", metavar="CODE", help="the script itself")
    source.add_argument(
        "-f", dest="file", metavar="FILE", type=Path, help="a file with the script"
    )
    run.set_defaults(run=_run)
    audit = command(
        "audit", "check the audit's hash chain and find its records"
    ).add_subparsers(dest="action", required=True, metavar="ACTION")
    verify = audit.add_parser(
        "verify",
        help="check the hash chain of the months kept and name the first bad id",
    )
    verify.add_argument("--json", action="store_true", help="print the result as JSON")
    find = audit.add_parser(
        "find",
        help="read a number or a text on standard input and print the records"
        " that name its keyed hash",
    )
    show = audit.add_parser(
        "show",
        help="print the record of a screen op and what its caller sent, touched"
        " and read",
    )
    show.add_argument("id", type=int, help="the id of the record")
    show.add_argument(
        "--picture",
        action="store_true",
        help="print an SVG of the picture that the record gave, or that it acted on"
        " with the touch drawn over it",
    )
    for sub, run in ((verify, _verify), (find, _find), (show, _show)):
        sub.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
        sub.set_defaults(run=run)
    adapter_cli = commands.add_parser(
        "adapter-cli", description="run an adapter's CLI as its user for an operator"
    ).add_subparsers(dest="action", required=True)
    serve_cli = adapter_cli.add_parser(
        "serve",
        help="read the arguments from stdin, run the program with them, and"
        " write its output and exit status to stdout",
    )
    serve_cli.add_argument("program", nargs="+")
    serve_cli.set_defaults(run=_relay, here=True)
    call = adapter_cli.add_parser(
        "call", help="send the arguments to the socket and print what comes back"
    )
    call.add_argument("socket", type=Path)
    call.add_argument("argv", nargs="+", help="the arguments, after --")
    call.set_defaults(run=_call, here=True)
    served = commands.add_parser(
        "adapter-mcp",
        description="serve the screen of a device as MCP tools, as an adapter",
    )
    served.add_argument("adapter", help="the adapter's name in the owner's config")
    served.add_argument(
        "--listen",
        type=listen_address,
        required=True,
        metavar="HOST:PORT",
        help="the address of the MCP endpoint, which has no TLS",
    )
    served.add_argument(
        "--client",
        action="append",
        type=_client,
        required=True,
        dest="clients",
        metavar="NAME=sha256:HEX",
        help="a client and the SHA-256 hash of its bearer token; repeat it",
    )
    served.add_argument("--socket", type=Path, default=OWNER_SOCKET, help=socket_help)
    served.set_defaults(run=_mcp, here=True)
    builtins = frozenset(commands.choices)
    parser.builtins = builtins
    return parser, builtins, shown


def _target(argv: list[str]) -> tuple[str | None, bool, list[str]]:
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
    return name, local, argv


def _host(name: str | None, local: bool) -> Host | None:
    return None if local else load_hosts(hosts_path()).pick(name)


def _forward(host: Host, argv: list[str], given: bytes | None) -> int:
    return subprocess.run(over_ssh(host, argv), input=given, check=False).returncode


def _adapter(argv: list[str], shown: list[str]) -> int:
    wrapper = f"puppetroid-{argv[0]}"
    try:
        return subprocess.run([wrapper, *argv[1:]], check=False).returncode
    except FileNotFoundError:
        raise OSError(
            f"{argv[0]} is no command of puppetroid, and {wrapper} is not on"
            f" PATH; the commands are {', '.join(shown)}"
        ) from None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser, builtins, shown = _parser()
    try:
        name, local, argv = _target(argv)
        if argv and argv[0] not in builtins and ADAPTER.fullmatch(argv[0]):
            host = _host(name, local)
            return _forward(host, argv, None) if host else _adapter(argv, shown)
    except (ConfigError, OSError) as e:
        print(f"puppetroid: {e}", file=sys.stderr)
        return ERROR
    head, command = argv, []
    if argv[:1] == ["shell"] and "--" in argv:
        split = argv.index("--")
        head, command = argv[:split], argv[split + 1 :]
    args = parser.parse_args(head)
    if args.run in (_observe, _plan, _apply) and args.config and not args.direct:
        parser.error(
            f"{args.command}: --config goes with --direct; the owner reads its own"
        )
    if args.run is _access and args.config:
        if name is not None:
            parser.error("access: --config reads a file here, so it takes no --host")
        args.here = True
    try:
        given = None
        if args.run is _shell:
            args.stdin = (
                _piped("shell: the input") if args.input or not command else None
            )
            if not command and args.stdin is None:
                parser.error(
                    "shell: give the command after --, or a script on standard"
                    " input, as in puppetroid shell < check.sh"
                )
            args.argv = command or ["sh"]
            given = (args.stdin or "").encode()
        if args.run is _run:
            args.script = _script(args)
            if args.script is None:
                parser.error(
                    "run: give the script with -c, in a file with -f, or on"
                    " standard input, as in puppetroid run < tap.py"
                )
            given = args.script.encode()
            argv = ["run"]
            if args.socket != OWNER_SOCKET:
                argv += ["--socket", str(args.socket)]
            if args.lease is not None:
                argv += ["--lease", str(args.lease)]
            if args.device is not None:
                argv.append(args.device)
        if args.run is _find:
            args.value = _value()
            given = f"{args.value}\n".encode()
        host = None if args.here else _host(name, local)
        if host is not None:
            return _forward(host, argv, given)
        return args.run(args)
    except (
        ConfigError,
        CommandFailed,
        OSError,
        ValueError,
        Refused,
        adapter.Refused,
    ) as e:
        print(f"puppetroid: {e}", file=sys.stderr)
        return ERROR
