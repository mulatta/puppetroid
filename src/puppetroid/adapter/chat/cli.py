import argparse
import asyncio
import fcntl
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from collections import Counter
from collections.abc import Collection, Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from puppetroid.adapter import COMMAND_FD, SOCKET
from puppetroid.adapter.chat import api
from puppetroid.adapter.chat.channel import Adapter, Link
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import MAX_FILE, MAX_TOTAL, Files
from puppetroid.adapter.chat.model import (
    ALIAS,
    CHAT_ID,
    CLIENT,
    OPERATOR,
    Access,
    Arrived,
    ChatSender,
    Item,
    Operator,
    Query,
    StoredMessage,
)
from puppetroid.adapter.chat.outbox import LIFETIME_S, clock_ms, enqueue, held
from puppetroid.adapter.chat.service import Limits, Service
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Schema, Store
from puppetroid.adapter.stderr import STDERR

log = logging.getLogger(__name__)

KEY_START = 8
WATCH_S = 0.5
INTERRUPTED = 130
ESCAPES = {code: f"\\x{code:02x}" for code in (*range(32), *range(127, 160))} | {
    ord("\t"): "\\t",
    ord("\n"): "\\n",
    ord("\r"): "\\r",
    ord("\\"): "\\\\",
}


def database(state_dir: Path) -> Path:
    return state_dir / "state.db"


def files(state_dir: Path) -> Files:
    return Files(state_dir / "files")


@contextmanager
def alone(state_dir: Path) -> Generator[bool]:
    with (state_dir / "state.lock").open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def parser(app: Adapter) -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog=f"puppetroid-{app.name}")
    root.add_argument(
        "--state-dir",
        type=Path,
        default=Path(f"/var/lib/puppetroid-{app.name}"),
        help="the directory of the adapter's database and files (default: %(default)s)",
    )
    commands = root.add_subparsers(dest="command", required=True)
    serve = commands.add_parser(
        "serve", help="receive messages through the owner, send replies, serve the API"
    )
    serve.add_argument(
        "--listen",
        type=_address,
        required=True,
        metavar="HOST:PORT",
        help="the address of the API, which has no TLS",
    )
    serve.add_argument(
        "--client",
        action="append",
        type=_declared,
        required=True,
        dest="clients",
        metavar="NAME=sha256:HEX",
        help="a client of the API: its name and the SHA-256 hash of its token."
        " Give it once for each client",
    )
    serve.add_argument(
        "--reply-lifetime",
        type=_seconds,
        default=LIFETIME_S,
        metavar="SECONDS",
        help="how long a queued reply may wait before it fails as expired"
        " (default: %(default)s)",
    )
    serve.add_argument(
        "--max-file-bytes",
        type=_bytes,
        default=MAX_FILE,
        metavar="BYTES",
        help="the largest received picture that is kept (default: %(default)s)",
    )
    serve.add_argument(
        "--max-total-bytes",
        type=_bytes,
        default=MAX_TOTAL,
        metavar="BYTES",
        help="the bytes of received pictures that are kept in all, the oldest"
        " going first (default: %(default)s)",
    )
    serve.add_argument(
        "--socket",
        type=Path,
        default=SOCKET,
        help="the owner's socket (default: %(default)s)",
    )
    serve.add_argument(
        "--adapter",
        default=app.name,
        help="the name that puppetroid registers this adapter under"
        " (default: %(default)s)",
    )
    chats = commands.add_parser(
        "chats", help="list the chats and choose which ones the API covers"
    ).add_subparsers(dest="action", required=True)
    chats.add_parser(
        "list", help="print each chat's ID, state, kind, alias, client, and name"
    )
    chats.add_parser(
        "senders",
        help="print who wrote in a chat: the start of each sender's key, the"
        " state, the number of messages, the time of the last one, and the name",
    ).add_argument("chat_id", type=_chat_id)
    allow = chats.add_parser(
        "allow", help="let the API cover a chat, or only some of its senders"
    )
    allow.add_argument("chat_id", type=_chat_id)
    who = allow.add_mutually_exclusive_group()
    who.add_argument(
        "--sender",
        action="append",
        type=_key_start,
        default=[],
        dest="senders",
        metavar="KEY",
        help="restrict the chat to its allowed senders and allow this one, named"
        " by the start of the key that `chats senders` prints. Give it once for"
        " each sender",
    )
    who.add_argument(
        "--everyone",
        action="store_true",
        help="open a restricted chat to every sender again",
    )
    deny = chats.add_parser(
        "deny", help="take a chat away from the API, or one of its allowed senders"
    )
    deny.add_argument("chat_id", type=_chat_id)
    deny.add_argument(
        "--sender",
        action="append",
        type=_key_start,
        default=[],
        dest="senders",
        metavar="KEY",
        help="take this sender away from a restricted chat and leave the others",
    )
    alias = chats.add_parser(
        "alias", help="give a chat a name that the API takes in place of its ID"
    )
    alias.add_argument("chat_id", type=_chat_id)
    named = alias.add_mutually_exclusive_group(required=True)
    named.add_argument(
        "alias",
        nargs="?",
        type=_alias,
        help="a lower-case letter and up to 31 more lower-case letters, digits"
        " and hyphens",
    )
    named.add_argument(
        "--clear", action="store_true", help="take the alias away from the chat"
    )
    client = chats.add_parser(
        "client", help="give a chat to the one client of the API that is served it"
    )
    client.add_argument("chat_id", type=_chat_id)
    whose = client.add_mutually_exclusive_group(required=True)
    whose.add_argument(
        "client",
        nargs="?",
        type=_client,
        help="the name of a client that the service declares with `serve --client`",
    )
    whose.add_argument(
        "--clear", action="store_true", help="take the chat away from its client"
    )
    messages = commands.add_parser(
        "messages",
        help="print the messages that the store holds: the time, the chat, the"
        " sender and the text of each, the newest last",
    )
    _filters(messages)
    messages.add_argument(
        "--since",
        type=_time,
        metavar="TIME",
        help="only messages written at this time or later, as 2026-12-01 or"
        " 2026-12-01T09:00, in the time zone of this machine unless it names one",
    )
    messages.add_argument(
        "--until",
        type=_time,
        metavar="TIME",
        help="only messages written before this time",
    )
    messages.add_argument(
        "-q",
        dest="text",
        metavar="TEXT",
        help="only messages whose text holds TEXT, in upper or lower case",
    )
    messages.add_argument(
        "--limit",
        type=_count,
        default=api.PAGE,
        metavar="N",
        help="how many messages to print, counted from the newest"
        " (default: %(default)s)",
    )
    _filters(
        commands.add_parser(
            "watch",
            help="print each message as the store takes it, until interrupted",
        )
    )
    send = commands.add_parser(
        "send",
        help="queue a text for a chat in the outbox, as a client's reply is, and"
        " print the item's ID and state",
    )
    send.add_argument(
        "--chat",
        type=_chat,
        required=True,
        metavar="CHAT",
        help="the chat, named by its ID or its alias. It needs no client and"
        " need not be allowed",
    )
    send.add_argument(
        "text", nargs="?", help="the text. Without it, standard input is the text"
    )
    commands.add_parser(
        "outbox", help="read the replies that the clients and the operator queued"
    ).add_subparsers(dest="action", required=True).add_parser(
        "show",
        help="print an item's ID, chat, client, state, reason, and text, such as"
        " the one that an audit record's ref outbox:<id> names",
    ).add_argument("item_id", type=int)
    account = commands.add_parser(
        "account", help=f"start again after the phone changed its {app.title} account"
    ).add_subparsers(dest="action", required=True)
    account.add_parser(
        "reset",
        help="empty the store, the allowlist and the files included, while the"
        " service is stopped",
    )
    return root


def _filters(reads: argparse.ArgumentParser) -> None:
    reads.add_argument(
        "--chat",
        type=_chat,
        metavar="CHAT",
        help="only this chat, named by its ID or its alias",
    )
    reads.add_argument(
        "--sender",
        type=_key_start,
        metavar="KEY",
        help="only this sender, named by the start of the key that `chats"
        " senders` prints",
    )
    reads.add_argument(
        "--json",
        action="store_true",
        help="print each message as a line of JSON, as the API sends it",
    )


def command(root: argparse.ArgumentParser, args: argparse.Namespace) -> str:
    names: list[str] = []
    level = root
    while found := [
        action
        for action in level._actions
        if isinstance(action, argparse._SubParsersAction)
    ]:
        name = getattr(args, found[0].dest, None)
        if not isinstance(name, str) or name not in found[0].choices:
            break
        names.append(name)
        level = found[0].choices[name]
    return " ".join(names)


def main(app: Adapter, argv: Sequence[str] | None = None) -> int:
    root = parser(app)
    args = root.parse_args(argv)
    if COMMAND_FD in os.environ:
        os.write(int(os.environ[COMMAND_FD]), command(root, args).encode())
    match args.command:
        case "serve":
            if args.max_file_bytes > args.max_total_bytes:
                root.error("--max-file-bytes is above --max-total-bytes")
            clients = dict(args.clients)
            if len(clients) < len(args.clients):
                root.error("--client names one client twice")
            if len(set(clients.values())) < len(clients):
                root.error("--client gives two clients the same token")
            return _serve(app, args)
        case "account":
            return _reset(args.state_dir, app.schema)
    store = Store(database(args.state_dir), app.schema)
    try:
        match getattr(args, "action", args.command):
            case "messages":
                return _messages(app, store, args)
            case "watch":
                return _watch(app, store, args)
            case "send":
                return _send(store, args.chat, args.text)
            case "list":
                _list(store)
            case "senders":
                _senders(store, args.chat_id)
            case "allow":
                status = _allow(store, args.chat_id, args.senders, args.everyone)
                if status == 0 and args.chat_id not in store.assigned():
                    print(
                        "this chat has no client, so the API serves it to nobody."
                        f" `chats client {args.chat_id} <client>` gives it one.",
                        file=sys.stderr,
                    )
                return status
            case "deny":
                return _deny(store, args.chat_id, args.senders)
            case "alias":
                return _name(store, args.chat_id, args.alias)
            case "client":
                return _assign(store, args.chat_id, args.client)
            case "show":
                return _show(store, args.item_id)
    finally:
        store.close()
    return 0


def _allow(store: Store, chat_id: str, starts: list[str], everyone: bool) -> int:
    chat = store.chat(chat_id)
    if starts:
        sender_keys = _sender_keys(store, chat_id, starts)
        if sender_keys is None:
            return 1
        store.allow_senders(chat_id, sender_keys)
        if chat is not None and chat.access is Access.ALLOWED:
            print(
                "this chat was open to every sender. It now serves only the"
                " senders that it allows.",
                file=sys.stderr,
            )
        return 0
    if chat is not None and chat.access is Access.RESTRICTED and not everyone:
        print(
            "this chat stays restricted to its allowed senders."
            " `chats allow --everyone` opens it to every sender.",
            file=sys.stderr,
        )
        return 0
    store.allow(chat_id)
    if chat is None:
        print(
            "no message has arrived in this chat yet,"
            " so check the ID with `chats list` once one has",
            file=sys.stderr,
        )
    return 0


def _deny(store: Store, chat_id: str, starts: list[str]) -> int:
    if not starts:
        store.deny(chat_id)
        return 0
    chat = store.chat(chat_id)
    if chat is not None and chat.access is Access.ALLOWED:
        print(
            "this chat is open to every sender, so no single sender can be"
            " denied. `chats allow --sender` restricts it to the senders named.",
            file=sys.stderr,
        )
        return 1
    sender_keys = _sender_keys(store, chat_id, starts)
    if sender_keys is None:
        return 1
    was_allowed = store.allowed(chat_id)
    store.deny_senders(chat_id, sender_keys)
    if was_allowed and not store.allowed(chat_id):
        print(
            "no sender of this chat is allowed anymore, so the API does not"
            " cover the chat.",
            file=sys.stderr,
        )
    return 0


def _name(store: Store, chat_id: str, alias: str | None) -> int:
    if store.chat(chat_id) is None:
        print(
            "no message has arrived in this chat yet, so it takes no alias."
            " `chats list` prints the chats that have one.",
            file=sys.stderr,
        )
        return 1
    if alias is None:
        store.set_alias(chat_id, None)
    elif not store.set_alias(chat_id, alias):
        print(
            f"another chat has this alias. `chats alias {store.resolve(alias)}"
            " --clear` takes it away there.",
            file=sys.stderr,
        )
        return 1
    return 0


def _assign(store: Store, chat_id: str, client: str | None) -> int:
    if client is None:
        store.unassign(chat_id)
        return 0
    declared = sorted(store.declared())
    if client not in declared:
        print(
            f"the service declared no client {client} at its last start. It"
            f" declared {', '.join(declared) or 'none'}. `serve --client` declares"
            " a client.",
            file=sys.stderr,
        )
        return 1
    former = store.assign(chat_id, client)
    if former is not None:
        print(
            f"this chat was the chat of {former}. {client} is served what arrives"
            f" from now on, and nothing from before. A reply of {former} that"
            " still waits is not sent.",
            file=sys.stderr,
        )
    if not store.allowed(chat_id):
        print(
            "this chat is not allowed, so the API serves it to nobody."
            f" `chats allow {chat_id}` allows it.",
            file=sys.stderr,
        )
    return 0


def _sender_keys(
    store: Store, chat_id: str | None, starts: list[str]
) -> list[str] | None:
    sender_keys = []
    for start in starts:
        found = store.sender_keys(start, chat_id)
        if len(found) != 1:
            where = "the store" if chat_id is None else "this chat"
            print(
                f"{len(found)} senders of {where} have a key that starts with"
                f" {start}. `chats senders` prints the start of each key.",
                file=sys.stderr,
            )
            return None
        sender_keys += found
    return sender_keys


def _named(store: Store, chat: str) -> str | None:
    chat_id = store.resolve(chat)
    if CHAT_ID.fullmatch(chat_id):
        return chat_id
    print(
        f"no chat has the alias {chat}. `chats list` prints the alias of each chat.",
        file=sys.stderr,
    )
    return None


def _read(store: Store, args: argparse.Namespace) -> Query | None:
    chat = None if args.chat is None else _named(store, args.chat)
    if args.chat is not None and chat is None:
        return None
    if args.sender is None:
        return Query(chat=chat)
    sender_keys = _sender_keys(store, chat, [args.sender])
    return None if sender_keys is None else Query(chat=chat, sender=sender_keys[0])


def _messages(app: Adapter, store: Store, args: argparse.Namespace) -> int:
    read = _read(store, args)
    if read is None:
        return 1
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    page = store.find(
        Operator(),
        replace(
            read,
            since_ms=args.since,
            until_ms=args.until,
            text=args.text,
            limit=args.limit,
        ),
    )
    try:
        for stored in reversed(page.messages):
            print(_shown(app, stored, args.json))
        sys.stdout.flush()
    except BrokenPipeError:
        _drop_output()
    return 0


def _watch(app: Adapter, store: Store, args: argparse.Namespace) -> int:
    if COMMAND_FD in os.environ:
        print(
            "watch prints until it is interrupted, and the CLI socket hands over"
            " what a command printed only when the command ends. Run watch as"
            " root or as the adapter's user.",
            file=sys.stderr,
        )
        return 1
    read = _read(store, args)
    if read is None:
        return 1
    after = store.position(Operator())
    try:
        while True:
            page = store.find(
                Operator(), replace(read, order=Arrived(after), limit=api.BATCH)
            )
            for stored in page.messages:
                print(_shown(app, stored, args.json))
            sys.stdout.flush()
            after = page.position
            if not page.more:
                time.sleep(WATCH_S)
    except KeyboardInterrupt:
        return INTERRUPTED
    except BrokenPipeError:
        _drop_output()
        return 0


def _drop_output() -> None:
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _send(store: Store, chat: str, given: str | None) -> int:
    chat_id = _named(store, chat)
    if chat_id is None:
        return 1
    text = sys.stdin.read().removesuffix("\n") if given is None else given
    if not text:
        print(
            "a send needs a text, as an argument or on standard input",
            file=sys.stderr,
        )
        return 1
    queued = enqueue(
        store,
        OPERATOR,
        chat_id,
        text,
        secrets.token_hex(16),
        clock_ms(),
        LIFETIME_S * 1000,
    )
    assert isinstance(queued, Item)
    print(queued.id, queued.state.value, sep="\t")
    if queued.reason is not None:
        print(
            f"this chat cannot take a send now ({queued.reason}), so the item"
            f" waits for up to {LIFETIME_S} seconds. `outbox show {queued.id}`"
            " prints its state.",
            file=sys.stderr,
        )
    return 0


def _shown(app: Adapter, stored: StoredMessage, as_json: bool) -> str:
    if as_json:
        return json.dumps(api.message(app, stored), ensure_ascii=False)
    said = stored.message
    at = datetime.fromtimestamp(said.time_ms / 1000).astimezone()
    return "\t".join(
        (
            at.isoformat(timespec="seconds"),
            said.chat_id,
            said.sender.translate(ESCAPES),
            said.text.translate(ESCAPES),
        )
    )


def _keys(senders: Iterable[ChatSender]) -> list[str]:
    return [sender.sender_key for sender in senders if sender.sender_key is not None]


def _reset(state_dir: Path, schema: Schema) -> int:
    with alone(state_dir) as stopped:
        if not stopped:
            print(
                "the service runs on this state directory. Stop it, reset,"
                " and start it again.",
                file=sys.stderr,
            )
            return 1
        store = Store(database(state_dir), schema)
        try:
            allowed = sorted(store.allowlist(), key=_order)
            store.reset()
        finally:
            store.close()
        files(state_dir).keep_only(())
    if allowed:
        print(*allowed, sep="\n")
        print(
            "these chats were allowed and are not anymore. Allow a chat again"
            " with `chats allow` when the account is the one that may answer there.",
            file=sys.stderr,
        )
    return 0


def _serve(app: Adapter, args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s: %(message)s", stream=STDERR
    )
    with alone(args.state_dir) as only:
        if not only:
            log.error("another process serves or resets this state directory")
            return 1
        path = database(args.state_dir)
        clients = dict(args.clients)
        _declare(path, app.schema, clients.keys())
        feed, wake = Feed(), threading.Event()
        board = Board(Status(Down(clock_ms())))
        kept = files(args.state_dir)
        served = api.Api(
            path,
            app,
            clients,
            feed,
            wake,
            board,
            kept,
            lifetime_ms=args.reply_lifetime * 1000,
        )
        server = api.Server(args.listen, served)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("the API listens on port %d", server.server_address[1])
        service = Service(
            path,
            app,
            Link(args.socket, args.adapter),
            feed,
            wake,
            board,
            kept,
            Limits(args.max_file_bytes, args.max_total_bytes),
        )
        try:
            asyncio.run(_until_sigterm(service))
        except (asyncio.CancelledError, KeyboardInterrupt):
            log.info("stopped")
        finally:
            server.shutdown()
            server.server_close()
    return 0


def _declare(path: Path, schema: Schema, clients: Collection[str]) -> None:
    store = Store(path, schema)
    try:
        store.declare(clients)
        chats = Counter(store.assigned().values())
    finally:
        store.close()
    for client in sorted(chats.keys() - clients):
        log.warning(
            "%d chats have the client %s, which this service does not declare,"
            " so the API serves them to nobody",
            chats[client],
            client,
        )


async def _until_sigterm(service: Service) -> None:
    task = asyncio.current_task()
    assert task is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    await service.run()


def _list(store: Store) -> None:
    known = {chat.chat_id: chat for chat in store.chats()}
    allowed = store.allowlist()
    assigned = store.assigned()
    for chat_id in sorted(known.keys() | allowed | assigned.keys(), key=_order):
        chat = known.get(chat_id)
        if chat is not None:
            state = chat.access
        elif chat_id in allowed:
            state = Access.ALLOWED
        else:
            state = Access.DENIED
        kind = "unknown" if chat is None else "group" if chat.is_group else "direct"
        alias = "-" if chat is None or chat.alias is None else chat.alias
        name = "" if chat is None else chat.name
        client = assigned.get(chat_id, "-")
        print(chat_id, state.value, kind, alias, client, name, sep="\t")
    for client in sorted(set(assigned.values()) - store.declared()):
        print(
            f"the service declared no client {client} at its last start, so the"
            f" API serves the chats of {client} to nobody.",
            file=sys.stderr,
        )


def _show(store: Store, item_id: int) -> int:
    found = held(store, item_id, clock_ms())
    if found is None:
        print(f"the outbox keeps no item {item_id}", file=sys.stderr)
        return 1
    client, kept = found
    reason = kept.reason or "-"
    print(kept.id, kept.chat_id, client, kept.state.value, reason, kept.text, sep="\t")
    return 0


def _senders(store: Store, chat_id: str) -> None:
    senders = store.senders(chat_id)
    known = _keys(senders)
    for sender in senders:
        key = "-" if sender.sender_key is None else _start(sender.sender_key, known)
        state = Access.ALLOWED if sender.allowed else Access.DENIED
        last = datetime.fromtimestamp(sender.last_ms / 1000).astimezone()
        print(
            key,
            state.value,
            sender.messages,
            last.isoformat(timespec="seconds"),
            sender.name,
            sep="\t",
        )


def _start(sender_key: str, known: Collection[str]) -> str:
    for length in range(KEY_START, len(sender_key)):
        start = sender_key[:length]
        if sum(other.startswith(start) for other in known) == 1:
            return start
    return sender_key


def _address(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    if not host or not port.isascii() or not port.isdigit():
        raise argparse.ArgumentTypeError("an address is HOST:PORT")
    return host.removeprefix("[").removesuffix("]"), int(port)


def _seconds(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("a lifetime is a whole number of seconds")
    return int(value)


def _bytes(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("a limit is a whole number of bytes")
    return int(value)


def _count(value: str) -> int:
    if (
        not value.isascii()
        or not value.isdigit()
        or len(value) > api.MAX_DIGITS
        or int(value) == 0
    ):
        raise argparse.ArgumentTypeError("a limit is a whole number of messages")
    return int(value)


def _time(value: str) -> int:
    try:
        return int(datetime.fromisoformat(value).astimezone().timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        raise argparse.ArgumentTypeError(
            "a time is a date, or a date and a time, such as 2026-12-01 or"
            " 2026-12-01T09:00"
        ) from None


def _chat(value: str) -> str:
    if not CHAT_ID.fullmatch(value) and not ALIAS.fullmatch(value):
        raise argparse.ArgumentTypeError("a chat is a chat ID or an alias")
    return value


def _key_start(value: str) -> str:
    if not value:
        raise argparse.ArgumentTypeError("a sender is the start of a key")
    return value


def _alias(value: str) -> str:
    if not ALIAS.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "an alias starts with a lower-case letter and has up to 32 lower-case"
            " letters, digits and hyphens"
        )
    return value


def _declared(value: str) -> tuple[str, bytes]:
    name, _, token_hash = value.partition("=")
    return _client(name), api.read_token_hash(token_hash)


def _client(value: str) -> str:
    if not CLIENT.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "the name of a client starts with a lower-case letter and has up to 32"
            " lower-case letters, digits and hyphens"
        )
    return value


def _chat_id(value: str) -> str:
    if not CHAT_ID.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "a chat ID is a number, which may start with +, or several joined by commas"
        )
    return value


def _order(chat_id: str) -> tuple[int, str]:
    return len(chat_id), chat_id
