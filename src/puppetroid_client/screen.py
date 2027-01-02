import argparse
import base64
import math
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .failure import Exit, Failure, Unsure, WrongUse
from .http import Api, Body, part
from .last import last, remember
from .lines import acts, changes, line_of, name_of, screen_lines
from .output import note
from .phone import Phone
from .save import check_place, save
from .show import harmless

SCREEN, PICTURE = "screen", "picture"
SELECTOR = {
    "text": "text",
    "description": "desc",
    "resource_id": "res_id",
    "class_name": "class",
    "package": "package",
    "instance": "index",
}
WAIT = 10
NO_SCREEN = (
    "name the screen that you act on with --screen: the five letters after Screen in the"
    " answer that showed it. Only a terminal remembers the last {} that it printed"
)
HIDDEN = (
    "an app is in front that this client may not use, so nothing of it is shown. Press"
    " home or open an app that it may use"
)
WHY = {
    "stale": "something else wrote to the phone after the screen that you named, or the"
    " phone was away. Read it again",
    "no_match": "no node matches",
    "disabled": "the node is disabled",
    "no_launcher": "the phone has no such app that can be opened",
    "no_handler": "no app of the phone opens this link",
    "outside_grant": HIDDEN,
    "capture_not_allowed": "the host lets this client take no picture of the app in front",
    "capture_blocked": "the app in front, or a window over it, forbids pictures",
    "moved": "a window came or went, or the phone turned meanwhile. Try again",
}


class Undone(Failure):
    pass


def read(api: Api, args: argparse.Namespace) -> Exit:
    result = Phone(api).ask("screen.read", all=True)
    if result.get("outcome", "done") != "done":
        _hidden(args, result["name"])
        return Exit.FAILED
    _print(args, result["name"], result["package"], screen_lines(result["nodes"]))
    return Exit.DONE


def tap(api: Api, args: argparse.Namespace) -> Exit:
    if args.at is not None:
        if args.element is not None or _selector(args) or args.long:
            raise WrongUse("--at goes with no element, no selector and no --long")
        return _write(api, args, "input.tap", PICTURE, at=args.at)
    long = {"long": True} if args.long else {}
    return _write(api, args, "input.tap", **_node(args), **long)


def type_text(api: Api, args: argparse.Namespace) -> Exit:
    return _write(api, args, "input.text", **_node(args), text=args.given)


def press(api: Api, args: argparse.Namespace) -> Exit:
    return _write(api, args, "input.key", key=args.key)


def swipe(api: Api, args: argparse.Namespace) -> Exit:
    return _write(api, args, "input.swipe", **_node(args), direction=args.direction)


def open_app(api: Api, args: argparse.Namespace) -> Exit:
    if ":" not in args.target:
        return _write(api, args, "app.start", package=args.target)
    within = {} if args.package is None else {"package": args.package}
    return _write(api, args, "app.start", url=args.target, **within)


def wait(api: Api, args: argparse.Namespace) -> Exit:
    selector = _selector(args)
    if args.idle == bool(selector) or (args.idle and args.gone):
        raise WrongUse("wait for a node that a selector names, or for --idle")
    until = "idle" if args.idle else "absent" if args.gone else "present"
    named = {} if args.idle else {"selector": selector}
    timeout = math.ceil(args.timeout)
    result = _done(Phone(api).ask("screen.wait", until=until, timeout=timeout, **named))
    met = part(result, "met", bool)
    said = {
        "idle": ("at rest", "still changing"),
        "present": ("present", "absent"),
        "absent": ("absent", "present"),
    }
    print(said[until][0 if met else 1])
    return Exit.DONE if met else Exit.FAILED


def info(api: Api, args: argparse.Namespace) -> Exit:
    window = _done(Phone(api).ask("screen.info"))
    size = f"{window['width']}x{window['height']}"
    package = harmless(window["package"])
    print(f"{package}, {size}, rotation {window['rotation']}")
    return Exit.DONE


def capture(api: Api, args: argparse.Namespace) -> Exit:
    check_place(args.file, args.force)
    taken = _done(Phone(api).ask("screen.capture"))
    jpeg = base64.b64decode(part(taken, "picture", str))
    save([jpeg], len(jpeg), args.file, args.force)
    size = f"{taken['width']}x{taken['height']}"
    package = harmless(taken["package"])
    print(f"Screen {taken['name']}, {package}, as a picture of {size}")
    _keep(args, PICTURE, taken["name"])
    return Exit.DONE


def done(api: Api, args: argparse.Namespace) -> Exit:
    Phone(api).ask("screen.done")
    return Exit.DONE


def _selector(args: argparse.Namespace) -> Body:
    given = {field: getattr(args, name, None) for name, field in SELECTOR.items()}
    return {field: value for field, value in given.items() if value is not None}


def _node(args: argparse.Namespace) -> Body:
    selector = _selector(args)
    if (args.element is None) != bool(selector):
        raise WrongUse("name one node: by its number in brackets, or by a selector")
    return {"selector": selector} if selector else {"element": args.element}


def _write(
    api: Api, args: argparse.Namespace, op: str, slot: str = SCREEN, **given: Any
) -> Exit:
    named = args.screen or last(args.entry, slot)
    if named is None:
        raise WrongUse(NO_SCREEN.format(slot))
    result = Phone(api).ask(op, screen=named, then="read", **given)
    outcome = result.get("outcome")
    if outcome == "unknown":
        raise Unsure(
            "nobody knows whether the phone did it. Read the screen before you act again"
        )
    if outcome != "done":
        _explain(result)
    _after(args, named, result)
    return Exit.DONE if outcome == "done" else Exit.FAILED


def _done(result: Body) -> Body:
    if result.get("outcome", "done") != "done":
        raise Undone(_why(result))
    return result


def _why(result: Body) -> str:
    reason = str(result.get("reason"))
    detail = f": {result['detail']}" if result.get("detail") else ""
    return f"nothing was done: {WHY.get(reason, reason)}{detail}"


def _explain(result: Body) -> None:
    if "popup" in result:
        popup = harmless(str(result["popup"]))
        note(f"nothing was done: the owner closed the known popup {popup} first")
        return
    if result.get("reason") != "ambiguous":
        note(_why(result))
        return
    nodes = result["nodes"]
    note(
        f"nothing was done: {len(nodes)} nodes match. Add --instance with one of these"
    )
    for instance, node in enumerate(nodes):
        line = line_of(node, acts(node), name_of(node), None)
        note(harmless(f"{instance}: {line}"))


def _after(args: argparse.Namespace, named: str, result: Body) -> None:
    screen = result.get("screen")
    if screen is None:
        if "name" in result:
            _hidden(args, result["name"])
        elif result.get("reason") != "stale":
            why = f" ({result['unread']})" if "unread" in result else ""
            note(f"the screen after it was not read{why}. Read it before you act again")
        return
    now = screen_lines(screen["nodes"])
    state = "" if screen["rested"] else ", still changing"
    before = screen.get("before")
    if not args.full and before and before["package"] == screen["package"]:
        changed = changes(screen_lines(before["nodes"]), now)
        if 2 * len(changed) <= len(now):
            what = "changes" if changed else "no change"
            state += f", {what} since {named}"
            now = changed
    _print(args, screen["name"], screen["package"], now, state)


def _print(
    args: argparse.Namespace, name: str, package: str, lines: list[str], state: str = ""
) -> None:
    app = f", {harmless(package)}" if package else ""
    print(f"Screen {name}{app}{state}{':' if lines else ''}")
    for line in lines:
        print(harmless(line))
    _keep(args, SCREEN, name)


def _hidden(args: argparse.Namespace, name: str) -> None:
    print(f"Screen {name}: {HIDDEN}")
    _keep(args, SCREEN, name)


def _keep(args: argparse.Namespace, slot: str, name: str) -> None:
    sys.stdout.flush()
    remember(args.entry, slot, name)


def point(value: str) -> Mapping[str, int]:
    x, _, y = value.partition(",")
    if not (x.isascii() and x.isdigit() and y.isascii() and y.isdigit()):
        raise argparse.ArgumentTypeError("a point is X,Y in pixels of the picture")
    return {"x": int(x), "y": int(y)}


def selecting(parser: argparse.ArgumentParser, text: bool = True) -> None:
    group = parser.add_argument_group(
        "selector", "A selector names the one node that has all of these."
    )
    if text:
        group.add_argument("--text", help="the text of the node")
    group.add_argument("--description", help="its content description")
    group.add_argument("--resource-id", metavar="ID", help="its whole resource ID")
    group.add_argument(
        "--class", dest="class_name", metavar="CLASS", help="its whole class name"
    )
    group.add_argument("--package", help="the package of its app")
    group.add_argument(
        "--instance",
        type=int,
        metavar="N",
        help="which one of several that match, from 0",
    )


def writing(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--screen",
        metavar="NAME",
        help="the screen to act on: the five letters after Screen in an answer."
        " Default in a terminal: the last one that it printed",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="show the whole screen after it, and not only the lines that changed",
    )


def acting(parser: argparse.ArgumentParser, text: bool = True) -> None:
    parser.add_argument(
        "element",
        nargs="?",
        type=int,
        metavar="ELEMENT",
        help="the number in brackets of a node on a screen that you read",
    )
    writing(parser)
    selecting(parser, text)


def tap_arguments(parser: argparse.ArgumentParser) -> None:
    acting(parser)
    parser.add_argument("--long", action="store_true", help="hold it for a second")
    parser.add_argument(
        "--at",
        type=point,
        metavar="X,Y",
        help="tap this pixel of the picture that capture wrote",
    )


def type_arguments(parser: argparse.ArgumentParser) -> None:
    acting(parser, text=False)
    parser.add_argument("given", metavar="TEXT", help="the text to put in")


def swipe_arguments(parser: argparse.ArgumentParser) -> None:
    acting(parser)
    parser.add_argument(
        "direction",
        choices=("left", "right", "up", "down"),
        help="the way that the finger moves",
    )


def press_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("key", choices=("home", "back", "enter"), help="the key")
    writing(parser)


def open_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "target",
        metavar="PACKAGE|LINK",
        help="the package of an app, or a link with its scheme, such as https:",
    )
    parser.add_argument("--package", help="the app that opens the link")
    writing(parser)


def wait_arguments(parser: argparse.ArgumentParser) -> None:
    selecting(parser)
    parser.add_argument(
        "--gone", action="store_true", help="wait until no node matches"
    )
    parser.add_argument(
        "--idle", action="store_true", help="wait until the screen comes to rest"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=WAIT,
        metavar="SECONDS",
        help=f"how long to wait (default: {WAIT})",
    )


def capture_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("file", type=Path, metavar="FILE", help="the JPEG to write")
    parser.add_argument("--force", action="store_true", help="replace the file")


def no_arguments(parser: argparse.ArgumentParser) -> None:
    pass
