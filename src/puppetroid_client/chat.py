import argparse
import re
import sys
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from .command import Command, table
from .failure import Exit, Failure
from .feed import Place, follow, generation, newest, place, placed
from .http import Api, Body, NotTheApi, Refused, as_body, part
from .output import note
from .save import check_place, save
from .show import as_json, as_time, row

PAGE = 500
SHOWN = 50
ID = re.compile("0{0,17}[1-9][0-9]{0,17}")
WATCHING = """\
The columns are those of messages. A lost connection is opened again, and no
message is left out or repeated.

watch prints the place where it starts, and --json gives the place of each
message as place. With --after, watch also waits for a service that cannot be
reached at the start. Without --after it ends with 1 then, because it has no
place to start from. After the place of a store that the service has replaced
since, it starts at the first message and says so."""


def _chats(api: Api, args: argparse.Namespace) -> Exit:
    chats = map(as_body, part(api.body("/v1/chats"), "chats", list))
    _say(chats, args.json, _chat_row)
    return Exit.DONE


def _show(api: Api, args: argparse.Namespace) -> Exit:
    _say([_chat(api, args.chat)], args.json, _chat_rows)
    return Exit.DONE


def _messages(api: Api, args: argparse.Namespace) -> Exit:
    chat_id = part(_chat(api, args.chat), "chat_id", str)
    filters = {"since": args.since, "until": args.until, "q": args.text}
    query = {"chat": chat_id} | {
        name: value for name, value in filters.items() if value is not None
    }
    history = _history(api, query, None if args.all else args.limit)
    _say(reversed(history), args.json, _message_row)
    return Exit.DONE


def _watch(api: Api, args: argparse.Namespace) -> Exit:
    named = args.chat

    def chat() -> dict[str, str]:
        nonlocal named
        if named is None:
            return {}
        named = part(_chat(api, named), "chat_id", str)
        return {"chat": named}

    after = args.after or newest(api, chat())
    note(f"watching for messages after {after}")
    for message in follow(api, chat, after):
        _say([message], args.json, _message_row)
        sys.stdout.flush()
    return Exit.DONE


def _file(api: Api, args: argparse.Namespace) -> Exit:
    check_place(args.output, args.force)
    try:
        with api.get(f"/v1/files/{args.file}") as reply:
            size = reply.header("Content-Length")
            if not size.isdecimal():
                raise NotTheApi
            mime = reply.header("Content-Type")
            save(reply.pieces(), int(size), args.output, args.force)
    except Refused as e:
        if e.status != 404:
            raise
        raise Failure(
            "there is no such file, the service no longer keeps it, or this token does"
            " not read its chat"
        ) from None
    written = {"path": str(args.output), "mime": mime, "size": int(size)}
    _say([written], args.json, lambda body: row(*body.values()))
    return Exit.DONE


def health(api: Api) -> Body:
    found = api.body("/v1/health")
    owner = part(found, "owner", dict)
    for name in ("connected", "device_ready"):
        part(owner, name, bool)
    part(found, "halted", bool)
    part(found, "store", dict)
    return found


def trouble(health: Body) -> str | None:
    owner = health["owner"]
    if health["halted"]:
        return "the service stopped, because a message named another account"
    if not owner["connected"] or not owner["device_ready"]:
        return "the service does not reach the phone"
    return None


def last_message(health: Body) -> str | None:
    return _time_or_none(health["store"].get("last_message_ms"))


def _history(api: Api, query: dict[str, str | int], limit: int | None) -> list[Body]:
    found: list[Body] = []
    store = None
    while limit is None or len(found) < limit:
        size = PAGE if limit is None else min(PAGE, limit - len(found))
        with api.get("/v1/messages", query | {"limit": size}) as reply:
            read_from = generation(reply)
            body = reply.body()
        if store not in (None, read_from):
            raise Failure(
                "the service started a new store while its history was read. Run the"
                " command again"
            )
        store = read_from
        found += [
            placed(as_body(message), store) for message in part(body, "messages", list)
        ]
        if body.get("next") is None:
            break
        query = query | {"cursor": part(body, "next", str)}
    return found


def _chat(api: Api, named: str) -> Body:
    return _found(
        api,
        "/v1/chats/" + quote(named, safe="+,", errors="surrogateescape"),
        "there is no such chat, or this token does not read it. A chat is named by its"
        " ID or its alias, and the command chats lists both",
    )


def _found(api: Api, path: str, missing: str) -> Body:
    try:
        return api.body(path)
    except Refused as e:
        if e.status != 404:
            raise
        raise Failure(missing) from None


def _say(bodies: Iterable[Body], whole: bool, line: Callable[[Body], str]) -> None:
    answers = [(line(body), body) for body in bodies]
    for text, body in answers:
        print(as_json(body) if whole else text)


def _chat_row(chat: Body) -> str:
    return row(
        part(chat, "chat_id", str),
        chat.get("alias"),
        chat.get("chat_kind"),
        "answers" if chat.get("can_reply") else "reads",
        _time_or_none(chat.get("last_message_ms")),
        chat.get("name"),
    )


def _chat_rows(chat: Body) -> str:
    return "\n".join(
        (
            row("chat", part(chat, "chat_id", str)),
            row("alias", chat.get("alias")),
            row("name", chat.get("name")),
            row("kind", chat.get("chat_kind")),
            row("senders", "some" if chat.get("restricted") else "all"),
        )
    )


def _message_row(message: Body) -> str:
    notes = [_file_note(as_body(file)) for file in part(message, "files", list)]
    if message.get("truncated"):
        notes.append("cut short by the app")
    return row(
        as_time(part(message, "time_ms", int)),
        message.get("chat_alias") or part(message, "chat_id", str),
        part(message, "sender", str),
        part(message, "text", str),
        ", ".join(notes),
    )


def _time_or_none(time_ms: object) -> str | None:
    return as_time(time_ms) if isinstance(time_ms, int) else None


def _file_note(file: Body) -> str:
    state, file_id = part(file, "state", str), part(file, "id", int)
    if state == "ready":
        return f"file {file_id} {file.get('mime')} {file.get('size')} bytes"
    return f"no file {file_id}: {file.get('reason') or state}"


def _no_arguments(parser: argparse.ArgumentParser) -> None:
    pass


def _named_chat(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("chat", metavar="CHAT", help="the ID or the alias of a chat")


def _filters(parser: argparse.ArgumentParser) -> None:
    _named_chat(parser)
    parser.add_argument(
        "--since",
        type=_time,
        metavar="TIME",
        help="only messages written at this time or later, as 2026-12-01 or"
        " 2026-12-01T09:00, in the time zone of this machine unless it names one",
    )
    parser.add_argument(
        "--until",
        type=_time,
        metavar="TIME",
        help="only messages written before this time",
    )
    parser.add_argument(
        "-q",
        dest="text",
        metavar="TEXT",
        help="only messages whose text holds TEXT, in upper or lower case",
    )
    many = parser.add_mutually_exclusive_group()
    many.add_argument(
        "--limit",
        type=_count,
        default=SHOWN,
        metavar="N",
        help="how many messages to print, counted from the newest"
        " (default: %(default)s)",
    )
    many.add_argument("--all", action="store_true", help="print every message")


def _watched(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "chat",
        nargs="?",
        metavar="CHAT",
        help="the ID or the alias of a chat (default: every chat of the token)",
    )
    parser.add_argument(
        "--after",
        type=_place,
        metavar="PLACE",
        help="start after this place, such as 12@STORE, or at the first message with"
        " 0 (default: start with the next message)",
    )


def _wanted_file(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "file", type=_number, metavar="ID", help="the ID that messages prints"
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        metavar="FILE",
        help="the file to write",
    )
    parser.add_argument(
        "--force", action="store_true", help="replace FILE if it exists"
    )


def _place(value: str) -> Place:
    found = place(value)
    if found is None:
        raise argparse.ArgumentTypeError(
            "a place is 0, or a number and its store, such as 12@STORE. A number alone"
            " does not say which store of the service it counts in"
        )
    return found


def _number(value: str) -> int:
    if not ID.fullmatch(value):
        raise argparse.ArgumentTypeError("an ID is a whole number above 0")
    return int(value)


def _time(value: str) -> int:
    try:
        time_ms = int(datetime.fromisoformat(value).astimezone().timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        raise argparse.ArgumentTypeError(
            "a time is a date, or a date and a time, such as 2026-12-01 or"
            " 2026-12-01T09:00"
        ) from None
    if time_ms < 0:
        raise argparse.ArgumentTypeError("a time is in 1970 or later")
    return time_ms


def _count(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("a limit is a whole number of messages")
    return int(value)


COMMANDS = (
    Command(
        "chats",
        "list the chats that the token reads",
        _chats,
        _no_arguments,
        (
            table(
                "columns",
                (
                    ("ID", "the ID of the chat"),
                    ("ALIAS", "the name that the operator gave it"),
                    ("KIND", "direct or group"),
                    ("RIGHT", "answers when the token can send there now, else reads"),
                    ("LAST", "the time of the last message"),
                    ("NAME", "the name in the app"),
                ),
            ),
        ),
    ),
    Command("show", "show one chat", _show, _named_chat),
    Command(
        "messages",
        "print the messages of a chat, the newest last",
        _messages,
        _filters,
        (
            "columns: the time, the chat, the sender, the text, the files",
            "example:\n  puppetroid NAME messages CHAT --since 2026-12-01 -q invoice",
        ),
    ),
    Command(
        "watch",
        "print each message as it comes, until interrupted",
        _watch,
        _watched,
        (WATCHING,),
    ),
    Command(
        "file",
        "write a file of a message to disk",
        _file,
        _wanted_file,
        ("example:\n  puppetroid NAME file 7 -o picture.jpg",),
    ),
)
