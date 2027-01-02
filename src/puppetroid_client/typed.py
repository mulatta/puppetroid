import argparse
import getpass
import sys

from .failure import Failure, WrongUse

MAX_TYPED = 16384


def checked(what: str, given: bytes) -> str:
    if len(given) > MAX_TYPED:
        raise Failure(f"{what} is over {MAX_TYPED} bytes")
    try:
        return given.decode()
    except UnicodeDecodeError:
        raise Failure(f"{what} is not UTF-8") from None


def piped(what: str) -> str | None:
    if sys.stdin is None or sys.stdin.isatty():
        return None
    return checked(what, sys.stdin.buffer.read(MAX_TYPED + 1)) or None


def script(args: argparse.Namespace) -> str:
    given: str | None
    if args.code is not None:
        given = checked("the script", args.code.encode(errors="surrogateescape"))
    elif args.file is not None:
        try:
            with args.file.open("rb") as file:
                given = checked("the script", file.read(MAX_TYPED + 1))
        except OSError as e:
            raise Failure(f"cannot read {args.file}: {e.strerror}") from None
    else:
        given = piped("the script")
    if not given:
        raise WrongUse(
            "give the script with -c, in a file with -f, or on standard input, as in"
            " puppetroid run < tap.py"
        )
    return given


def secret() -> str:
    if sys.stdin.isatty():
        value = getpass.getpass("number or text: ")
    else:
        value = sys.stdin.read().removesuffix("\n")
    if not value:
        raise WrongUse("give a number or a text on standard input")
    return value
