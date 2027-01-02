import argparse
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .failure import Exit
from .http import Api

SCRIPTS = "With --json, each line is one JSON object with every field of the service."


def table(title: str, rows: Iterable[tuple[str, str]]) -> str:
    cells = list(rows)
    width = max(len(name) for name, _ in cells)
    lines = [f"  {name:{width}}  {text}" for name, text in cells]
    return "\n".join((f"{title}:", *lines))


class _Parser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        parsed, left = self.parse_known_args(args, namespace)
        if left:
            options = [
                word.split("=")[0] if word.startswith("--") else word[:2]
                for word in left
                if word.startswith("-")
            ]
            self.error(
                f"there is no option {', '.join(options)}"
                if options
                else "there are more words than this command takes"
            )
        return parsed


def new_parser(prog: str, description: str, *about: str) -> argparse.ArgumentParser:
    return _Parser(
        prog=prog,
        description=description,
        epilog="\n\n".join(about),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    help: str
    run: Callable[[Api, argparse.Namespace], int]
    arguments: Callable[[argparse.ArgumentParser], None]
    about: tuple[str, ...] = ()
    failure: Exit = Exit.FAILED
    lines: bool = True
