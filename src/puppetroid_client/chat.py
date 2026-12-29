import argparse
import re
import signal
import sys
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from .command import Command, table
from .failure import Exit, Failure, Unsure, WrongUse
from .feed import NAME, Place, follow, generation, newest, place, placed
from .http import Api, Body, NotTheApi, Refused, as_body, part
from .outbox import (
    Interrupted,
    NotQueued,
    find,
    outcome,
    queue,
    store_at_start,
    until_done,
)
from .output import discard, note, read_or_not
from .save import check_place, save
from .show import as_json, as_time, row

PAGE = 500
SHOWN = 50
ID = re.compile("0{0,17}[1-9][0-9]{0,17}")
EPOCH = datetime.fromtimestamp(0, UTC)
MICROSECOND = timedelta(microseconds=1)
FINER_THAN_A_MICROSECOND = re.compile(r"[.,][0-9]{6}([0-9]+)")
WATCHING = """\
The columns are those of messages. A lost connection is opened again, and no
message is left out or repeated.

watch prints the place where it starts, and --json gives the place of each
message as place. With --after, watch also waits for a service that cannot be
reached at the start. Without --after it ends with 1 then, because it has no
place to start from. After the place of a store that the service has replaced
since, it starts at the first message and says so."""
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*", re.ASCII)
OUTCOMES = (
    ("0", "the phone took all of it"),
    ("1", "it failed, and the service does not try it again"),
    ("2", "the command or the configuration cannot be read"),
    ("3", "nobody knows whether it was sent"),
    ("4", "it still waits"),
)
STOPPED = (
    ("130", "Ctrl-C came before the text was complete, and this send sent nothing"),
    ("143", "SIGTERM came then, and this send sent nothing"),
)
SENDING = """\
After 3, look at the chat before you send the text again. send prints a key and
the store of the service when it got no answer: the same chat and the same text
or file with --key KEY --store STORE go on with that message, and without --key
they are a new one. With --key, a send that the service refuses ends with 3 too,
because an earlier one with that key may have arrived. 2, 130 and 143 say nothing
about an earlier send.

Ctrl-C ends the wait and does not take the message back. While the service keeps
its store, it sends the message once for each key, however often send runs. Every
send names a store, the one of --store or the one that the service has when send
starts, before it asks for the text. A service that got a new store since then
knows no key, so it gets nothing. send looks at the store before each request,
and the service refuses a request that names another one."""
SENT = """\
examples:
  puppetroid NAME send CHAT 'on my way'
  git log -1 | puppetroid NAME send CHAT
  puppetroid NAME send CHAT --file report.pdf
  puppetroid NAME send CHAT -- '-1 from me'"""
READS_ONLY = (
    "this token only reads that chat. One client answers in a chat, and the operator"
    " of the service names it with chats allow on the phone's host. The host's"
    " configuration can let another client send to every chat that it reads. chats"
    " lists the chats where this token sends"
)
KEY_USED = (
    "a message to another chat, or with another text or file, has this key already."
    " Leave --key out to send a new message"
)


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


def _outbox(api: Api, args: argparse.Namespace) -> Exit:
    item = find(api, args.item)
    if item is None:
        raise Unsure("there is no such item of this token, so its outcome is not known")
    return _tell(item, args.json, _item_rows)


def _send(api: Api, args: argparse.Namespace) -> Exit:
    key = args.key or uuid.uuid4().hex
    used_before = args.key is not None
    store = args.store
    if args.file is not None:
        sent = args.file
    elif args.text is None:
        if store is None:
            started = store_at_start(api, used_before)
            store = _taken(api, args.chat, key, started)
        sent = _typed()
    else:
        sent = args.text
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    item = None
    try:
        queued = queue(
            api,
            args.chat,
            lambda: part(_chat(api, args.chat), "chat_id", str),
            sent,
            key,
            used_before=used_before,
            store=store,
        )
        if isinstance(queued, NotQueued):
            store = queued.store
        at, item = _taken(api, args.chat, key, queued)
        if args.wait:
            for seen in until_done(api, at, item):
                item = seen
    except KeyboardInterrupt:
        if item is None:
            raise Unsure(f"interrupted. {_go_on(key, store)}") from None
        if outcome(item) is Exit.WAITING:
            note(
                f"interrupted, which does not take the message back. It is item"
                f" {item['item']}, last seen as {item['state']}, and the command outbox"
                f" {item['item']} tells what becomes of it"
            )
    return _tell(item, args.json, _item_rows if args.wait else _item_id)


def _taken[Found](api: Api, chat: str, key: str, found: Found | NotQueued) -> Found:
    if not isinstance(found, NotQueued):
        return found
    if isinstance(found.cause, Unsure):
        raise found.cause
    why = _why_not(api, chat, found.cause)
    if found.sure:
        raise Failure(f"nothing was sent: {why}")
    if isinstance(found.cause, Interrupted):
        raise Unsure(f"{why}. {_go_on(key, found.store)}")
    if isinstance(found.cause, Refused):
        why += ". That says nothing about an earlier send with the same key"
    raise Unsure(f"{why}. Repair that first. {_go_on(key, found.store)}")


def _why_not(api: Api, chat: str, cause: Failure) -> str:
    match cause:
        case Refused(status=403):
            try:
                _chat(api, chat)
            except Failure as e:
                return str(e)
            return READS_ONLY
        case Refused(status=409):
            return KEY_USED
        case Refused(status=413):
            return "the text is too long for the service, or the file is too large"
        case Refused(code="no_files"):
            return "this service takes no files"
        case Refused(code="unsupported_type"):
            return "the app never takes a file of this kind"
    return str(cause)


def _go_on(key: str, store: str | None) -> str:
    named = f"--key {key}" if store is None else f"--key {key} --store {store}"
    return (
        "Whether the message was sent is not known. While the service keeps its store,"
        " the same chat and text or file with the same key are not sent twice. To go on,"
        f" give them again with {named}"
    )


def _typed() -> str:
    if sys.stdin is None:
        raise WrongUse("there is no text to send")
    if sys.stdin.isatty():
        note("Type the text, and end it with Ctrl-D on a line of its own.")
    try:
        text = sys.stdin.buffer.read().decode()
    except UnicodeDecodeError:
        raise WrongUse("the text is not UTF-8") from None
    except OSError as e:
        raise WrongUse(f"cannot read the text: {e.strerror}") from None
    try:
        return _text(text.removesuffix("\n").removesuffix("\r"))
    except argparse.ArgumentTypeError as e:
        raise WrongUse(str(e)) from None


def _tell(item: Body, whole: bool, line: Callable[[Body], str]) -> Exit:
    code = outcome(item)
    try:
        with read_or_not(sys.stdout):
            _say([item], whole, line)
    except KeyboardInterrupt:
        discard(sys.stdout)
        note(
            "interrupted while the result was printed. The state of the message is"
            f" {row(item['state'])}, and the command outbox {item['item']} tells it again"
        )
    if code is Exit.UNKNOWN:
        note("the phone may have sent it. Look at the chat before you send it again")
    return code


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
        "sends" if chat.get("can_reply") else "reads",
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


def _item_rows(item: Body) -> str:
    rows = [
        row("item", part(item, "item", str)),
        row("chat", item.get("chat_id")),
        row("state", part(item, "state", str)),
        row("reason", item.get("reason")),
    ]
    return "\n".join(rows)


def _item_id(item: Body) -> str:
    return part(item, "item", str)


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


def _item(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "item",
        type=_sent_item,
        metavar="ITEM",
        help="the item of the message, such as 12@STORE, as send prints it",
    )


def _message(parser: argparse.ArgumentParser) -> None:
    _named_chat(parser)
    message = parser.add_mutually_exclusive_group()
    message.add_argument(
        "--file",
        type=_sent_file,
        metavar="FILE",
        help="send this file in place of a text, under the name that it has on the disk",
    )
    message.add_argument(
        "text",
        nargs="?",
        type=_text,
        metavar="TEXT",
        help="the text (default: read it from the standard input, without the last"
        " line end). Write -- before a text that starts with a hyphen",
    )
    parser.add_argument(
        "--no-wait",
        dest="wait",
        action="store_false",
        help="do not wait: print the item of the message, such as 12@STORE, for the"
        " command outbox, and end with 4 while it waits",
    )
    parser.add_argument(
        "--key",
        type=_key,
        metavar="KEY",
        help="go on with the send that had this key, or choose a key before the first"
        " try (default: a new key)",
    )
    parser.add_argument(
        "--store",
        type=_store,
        metavar="STORE",
        help="send only while the service has this store, as send printed it beside"
        " the key (default: the store that the service has when send starts)",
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


def _text(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("there is no text to send")
    if not _is_unicode(value):
        raise argparse.ArgumentTypeError("the text is not UTF-8")
    return value


def _sent_file(value: str) -> Path:
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"there is no file {value}")
    if path.stat().st_size == 0:
        raise argparse.ArgumentTypeError(f"the file {value} is empty")
    return path


def _key(value: str) -> str:
    if not KEY.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "a key is one word of ASCII letters, digits and ._@-, and starts with a"
            " letter or a digit, so that a shell leaves it whole"
        )
    return value


def _store(value: str) -> str:
    if not re.fullmatch(NAME, value):
        raise argparse.ArgumentTypeError(
            "a store is one word of ASCII letters, digits and ._-, as send prints it"
        )
    return value


def _is_unicode(value: str) -> bool:
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


def _place(value: str) -> Place:
    found = place(value)
    if found is None:
        raise argparse.ArgumentTypeError(
            "a place is 0, or a number and its store, such as 12@STORE. A number alone"
            " does not say which store of the service it counts in"
        )
    return found


def _sent_item(value: str) -> Place:
    found = place(value)
    if found is None or found.store is None or found.seq == 0:
        raise argparse.ArgumentTypeError(
            "an item is a number and its store, such as 12@STORE, as send prints it. A"
            " number alone does not say which store of the service it counts in"
        )
    return found


def _number(value: str) -> int:
    if not ID.fullmatch(value):
        raise argparse.ArgumentTypeError("an ID is a whole number above 0")
    return int(value)


def _time(value: str) -> int:
    try:
        since_1970 = datetime.fromisoformat(value).astimezone() - EPOCH
    except (ValueError, OverflowError, OSError):
        raise argparse.ArgumentTypeError(
            "a time is a date, or a date and a time, such as 2026-12-01 or"
            " 2026-12-01T09:00"
        ) from None
    if since_1970 < timedelta(0):
        raise argparse.ArgumentTypeError("a time is in 1970 or later")
    finer = FINER_THAN_A_MICROSECOND.search(value)
    microseconds = since_1970 // MICROSECOND + bool(finer and finer[1].strip("0"))
    return -(-microseconds // 1000)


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
                    ("RIGHT", "sends when the token can send there now, else reads"),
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
        "send",
        "send a text or a file to a chat once, and wait until the phone took it",
        _send,
        _message,
        (table("exit codes", (*OUTCOMES, *STOPPED)), SENDING, SENT),
    ),
    Command(
        "outbox",
        "show the state of a message that this token sent",
        _outbox,
        _item,
        (table("exit codes", OUTCOMES),),
        failure=Exit.UNKNOWN,
    ),
    Command(
        "file",
        "write a file of a message to disk",
        _file,
        _wanted_file,
        ("example:\n  puppetroid NAME file 7 -o picture.jpg",),
    ),
)
