import argparse
import json
import sys
from typing import Any

from .drawing import drawing
from .failure import Exit, Failure, Unsure, WrongUse
from .http import Api, Body
from .output import note
from .phone import Phone, Refused
from .printed import applied, planned, rights
from .typed import piped, secret

DIFFERS = 2


def observe(api: Api, args: argparse.Namespace) -> int:
    packages = {"packages": args.package} if args.package else {}
    state = Phone(api).ask("device.observe", **packages)
    print(json.dumps(state, indent=None if args.json else 2))
    return Exit.DONE


def plan(api: Api, args: argparse.Namespace) -> int:
    result = Phone(api).ask("device.plan")
    _print(args, result, planned(result))
    return DIFFERS if result["actions"] or result["findings"] else Exit.DONE


def apply(api: Api, args: argparse.Namespace) -> int:
    result = Phone(api).ask("device.reconcile")
    _print(args, result, applied(result))
    return DIFFERS if result["findings"] else Exit.DONE


def access(api: Api, args: argparse.Namespace) -> int:
    for right in rights(Phone(api).ask("access.list")):
        print(right)
    return Exit.DONE


def take(api: Api, args: argparse.Namespace) -> int:
    result = Phone(api).ask("device.take")
    cut = result["cut"]
    print(f"the phone is yours{'' if cut is None else f', and {cut} was cut off'}")
    print(f"it goes back after {result['left']} s without an action, or with give-back")
    if not result["stopped"]:
        note(
            "the owner cannot know whether the old action stopped on the phone, so read"
            " the screen first"
        )
    return Exit.DONE


def give_back(api: Api, args: argparse.Namespace) -> int:
    Phone(api).ask("device.give_back")
    return Exit.DONE


def shell(api: Api, args: argparse.Namespace) -> int:
    given = piped("the input") if args.input or not args.passed else None
    if not args.passed and given is None:
        raise WrongUse(
            "give the command after --, or a script on standard input, as in"
            " puppetroid shell < check.sh"
        )
    stdin = {} if given is None else {"stdin": given}
    argv = args.passed or ["sh"]
    return _ran(Phone(api).ask("device.shell", argv=argv, **stdin))


def admin(api: Api, args: argparse.Namespace) -> int:
    try:
        ran = Phone(api).ask("service.run", service=args.service, argv=args.passed)
    except Refused as e:
        if e.reason == "unknown":
            raise Unsure(str(e)) from None
        raise
    return _ran(ran)


def audit(api: Api, args: argparse.Namespace) -> int:
    return args.audit(Phone(api), args)


def verify(phone: Phone, args: argparse.Namespace) -> int:
    result = phone.ask("audit.verify")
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
    return Exit.DONE if result["intact"] else DIFFERS


def find(phone: Phone, args: argparse.Namespace) -> int:
    def found(event: Body) -> None:
        print(event["line"])

    result = phone.ask("audit.find", found, value=secret())
    note(f"audit: records that name {result['hash']}: {result['found']}")
    return Exit.DONE


def show(phone: Phone, args: argparse.Namespace) -> int:
    record, result = _content(phone, args.id)
    if args.picture and "saw" in record and "picture" not in result.get("content", {}):
        _, pictured = _content(phone, record["saw"])
        _held(record["saw"], pictured)
        missing = None
        if "content" in record and not result["found"]:
            missing = f"the place of this touch is not drawn: {result['why']}"
            note(f"audit: id {args.id}: {missing}")
        touch = result.get("content", {})
        print(_drawn(record["saw"], pictured, touch, missing))
        return Exit.DONE
    _held(args.id, result)
    if args.picture:
        print(_drawn(args.id, result, {}))
        return Exit.DONE
    shown = {"record": record, "content": result["content"]} | {
        name: result[name] for name in ("output", "lost") if name in result
    }
    print(json.dumps(shown, ensure_ascii=False, indent=2))
    return Exit.DONE


def _print(args: argparse.Namespace, result: Body, lines: list[str]) -> None:
    print(json.dumps(result) if args.json else "\n".join(lines))


def _ran(result: dict[str, Any]) -> int:
    if "unread" in result:
        raise Failure(
            f"the command ran and gave status {result['status']}, but the audit could"
            " not keep its output, so it is not shown"
        )
    sys.stdout.write(result["stdout"])
    sys.stdout.flush()
    sys.stderr.write(result["stderr"])
    return result["status"]


def _content(phone: Phone, id: int) -> tuple[Body, Body]:
    sent: Body = {"record": {}}
    result = phone.ask("audit.content", sent.update, record=id)
    output = {"output": sent["output"]} if "output" in sent else {}
    return sent["record"], result | output


def _held(id: int, result: Body) -> None:
    if not result["found"]:
        raise Failure(f"audit: id {id}: {result['why']}")


def _drawn(id: int, result: Body, touch: Body, missing: str | None = None) -> str:
    if "lost" in result:
        raise Failure(f"audit: id {id}: {result['lost']}")
    if "picture" not in result:
        raise Failure(f"audit: id {id}: the record has no picture, only nodes or text")
    return drawing(result["content"]["picture"], result["picture"], touch, missing)


def observe_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--package",
        action="append",
        help="also print the runtime permissions of this package; repeat it for more",
    )
    _json(parser, "print the JSON on one line")


def plan_arguments(parser: argparse.ArgumentParser) -> None:
    _json(parser, "print the actions and findings as JSON")


def apply_arguments(parser: argparse.ArgumentParser) -> None:
    _json(parser, "print the findings as JSON")


def shell_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-i",
        dest="input",
        action="store_true",
        help="give standard input to the command after --",
    )


def admin_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "service",
        metavar="SERVICE ...",
        help="a service of the host, and then its command",
    )


def audit_arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(required=True, metavar="ACTION")
    verified = actions.add_parser(
        "verify", help="check the hash chain and name the first bad id"
    )
    _json(verified, "print the result as JSON")
    found = actions.add_parser(
        "find",
        help="read a number or a text on standard input and print the records that"
        " name it",
    )
    shown = actions.add_parser(
        "show", help="print the record of an op and what its caller sent and got"
    )
    shown.add_argument("id", type=int, help="the id of the record")
    shown.add_argument(
        "--picture",
        action="store_true",
        help="print an SVG of the picture that it gave, or that it acted on with the"
        " touch drawn over it",
    )
    for action, run in ((verified, verify), (found, find), (shown, show)):
        action.set_defaults(audit=run)


def _json(parser: argparse.ArgumentParser, help: str) -> None:
    parser.add_argument("--json", action="store_true", help=help)
