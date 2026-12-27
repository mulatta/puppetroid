import argparse
import asyncio
import fcntl
import json
import logging
import os
import re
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
    OPERATOR,
    Access,
    Arrived,
    ChatClients,
    ChatSender,
    Item,
    Known,
    Operator,
    Query,
    RuledChat,
    Rules,
    StoredMessage,
)
from puppetroid.adapter.chat.outbox import (
    LIFETIME_S,
    MAX_SENDS_PER_WINDOW,
    clock_ms,
    enqueue,
    held,
)
from puppetroid.adapter.chat.service import Limits, Service
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Schema, Store
from puppetroid.adapter.clients import (
    CLIENT,
    client_name,
    declared_client,
    listen_address,
)
from puppetroid.adapter.stderr import STDERR

log = logging.getLogger(__name__)

KEY_START = 8
WATCH_S = 0.5
INTERRUPTED = 130
KEY = re.compile(".+", re.DOTALL)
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
        type=listen_address,
        required=True,
        metavar="HOST:PORT",
        help="the address of the API, which has no TLS",
    )
    serve.add_argument(
        "--client",
        action="append",
        type=declared_client,
        default=[],
        dest="clients",
        metavar="NAME=sha256:HEX",
        help="a client of the API that may send: its name and the SHA-256 hash of"
        " its token. Give it once for each client",
    )
    serve.add_argument(
        "--reader",
        action="append",
        type=declared_client,
        default=[],
        dest="readers",
        metavar="NAME=sha256:HEX",
        help="a client of the API that never sends, whatever `chats allow` said",
    )
    serve.add_argument(
        "--interject",
        action="append",
        type=client_name,
        default=[],
        metavar="NAME",
        help="let this client, which --client declares, also send to the chats that"
        " it only reads. Give it once for each client",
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
        "--sends-per-minute",
        type=_sends,
        metavar="COUNT",
        help="at most how many messages the service sends in a minute, for all"
        f" chats and all clients together, from 1 to {MAX_SENDS_PER_WINDOW}"
        " (default: no limit)",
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
        "list",
        help="print each chat's ID, state, kind, alias, the client that answers in"
        " it, the clients that only read it, and its name",
    )
    chats.add_parser(
        "senders",
        help="print who wrote in a chat: the start of each sender's key, the"
        " state, the number of messages, the time of the last one, and the name",
    ).add_argument("chat_id", type=_chat_id)
    allow = chats.add_parser(
        "allow",
        help="let the API cover a chat, or only some of its senders, and name the"
        " clients that are served it",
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
    allow.add_argument(
        "--client",
        type=client_name,
        metavar="CLIENT",
        help="let this client of the API read the chat from now on and answer in"
        " it. The client that answered before goes on reading",
    )
    allow.add_argument(
        "--reader",
        action="append",
        type=client_name,
        default=[],
        dest="readers",
        metavar="CLIENT",
        help="let this client read the chat from now on and not answer in it, also"
        " when it answered before. Give it once for each client",
    )
    allow.add_argument(
        "--alias",
        type=_alias,
        metavar="ALIAS",
        help="give the chat this name, as `chats alias` does",
    )
    deny = chats.add_parser(
        "deny",
        help="take a chat away from every client of the API, or take away one of"
        " its clients or allowed senders",
    )
    deny.add_argument("chat_id", type=_chat_id)
    whom = deny.add_mutually_exclusive_group()
    whom.add_argument(
        "--client",
        action="append",
        type=client_name,
        default=[],
        dest="clients",
        metavar="CLIENT",
        help="take the chat away from this client and leave the others. Give it"
        " once for each client",
    )
    whom.add_argument(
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
    chats.add_parser(
        "export",
        help="print the allowed chats and senders, the aliases and the clients as"
        " JSON for `chats import`. It names people and their chats, so keep it"
        " private",
    )
    chats.add_parser(
        "import",
        help="read what `chats export` printed from standard input and serve its"
        " chats from now on. It changes no chat that this store has rules for",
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
            declared = [*args.clients, *args.readers]
            if not declared:
                root.error("serve needs a client, as --client or --reader")
            if len(dict(declared)) < len(declared):
                root.error("--client and --reader name one client twice")
            if len(set(dict(declared).values())) < len(declared):
                root.error("--client and --reader give two clients the same token")
            for name in args.interject:
                if name not in dict(args.clients):
                    root.error(f"--interject names {name}, which no --client declares")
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
                if args.client in args.readers:
                    root.error(f"--client and --reader both name {args.client}")
                with store.transaction():
                    return _allow(store, args)
            case "deny" if args.clients:
                with store.transaction():
                    return _take_off(store, args.chat_id, args.clients)
            case "deny":
                return _deny(store, args.chat_id, args.senders)
            case "alias":
                return _name(store, args.chat_id, args.alias)
            case "export":
                _export(store)
            case "import":
                return _import(store)
            case "show":
                return _show(store, args.item_id)
    finally:
        store.close()
    return 0


def _allow(store: Store, args: argparse.Namespace) -> int:
    named = ChatClients(args.client, frozenset(args.readers))
    if not _fit(store, args.chat_id, named):
        return 1
    sender_keys = _sender_keys(store, args.chat_id, args.senders)
    if sender_keys is None:
        return 1
    if args.alias is not None and _name(store, args.chat_id, args.alias) != 0:
        return 1
    if not store.allowed(args.chat_id):
        _tell_of_kept(store, args.chat_id, named)
    _open(store, args.chat_id, sender_keys, args.everyone)
    if args.client is not None:
        former = store.assign(args.chat_id, args.client)
        if former is not None:
            _tell_of_former(store, args.chat_id, former)
    for reader in args.readers:
        if store.add_reader(args.chat_id, reader):
            _tell_of_former(store, args.chat_id, reader)
    if not store.has_client(args.chat_id):
        print(
            "this chat has no client, so the API serves it to nobody."
            f" `chats allow {args.chat_id} --client <client>` names one that reads"
            " it and answers, and `--reader <client>` one that only reads it.",
            file=sys.stderr,
        )
    return 0


def _fit(store: Store, chat_id: str, clients: ChatClients) -> bool:
    declared = store.declared()
    for client in sorted(clients.names()):
        if client not in declared:
            print(
                f"the service declared no client {client} at its last start. It"
                f" declared {', '.join(sorted(declared)) or 'none'}. The options of"
                " `serve` declare a client.",
                file=sys.stderr,
            )
            return False
    if clients.answers is not None and not declared[clients.answers]:
        print(
            f"the service lets {clients.answers} only read, so it cannot answer in"
            f" a chat. `chats allow {chat_id} --reader {clients.answers}` lets it"
            " read this one.",
            file=sys.stderr,
        )
        return False
    return True


def _tell_of_kept(store: Store, chat_id: str, named: ChatClients) -> None:
    kept = store.assigned().get(chat_id, ChatClients())
    others = sorted(kept.names() - named.names())
    if not others:
        return
    answers = (
        f" {kept.answers} answers in it."
        if kept.answers in others and named.answers is None
        else ""
    )
    print(
        f"this chat was closed and kept its clients, so {', '.join(others)}"
        f" gets it again too.{answers} `chats deny {chat_id} --client <client>`"
        " takes one off.",
        file=sys.stderr,
    )


def _tell_of_former(store: Store, chat_id: str, client: str) -> None:
    now = (
        f"does not now. The host lets {client} interject, so {client} still sends to it."
        if store.may_send(client, chat_id)
        else f"only reads it now. A reply of {client} that still waits is not sent."
    )
    print(f"{client} answered in this chat and {now}", file=sys.stderr)


def _open(store: Store, chat_id: str, sender_keys: list[str], everyone: bool) -> None:
    chat = store.chat(chat_id)
    if sender_keys:
        store.allow_senders(chat_id, sender_keys)
        if chat is not None and chat.access is Access.ALLOWED:
            print(
                "this chat was open to every sender. It now serves only the"
                " senders that it allows.",
                file=sys.stderr,
            )
        return
    if chat is not None and chat.access is Access.RESTRICTED and not everyone:
        print(
            "this chat stays restricted to its allowed senders."
            " `chats allow --everyone` opens it to every sender.",
            file=sys.stderr,
        )
        return
    store.allow(chat_id)
    if chat is None:
        print(
            "no message has arrived in this chat yet,"
            " so check the ID with `chats list` once one has",
            file=sys.stderr,
        )


def _take_off(store: Store, chat_id: str, clients: list[str]) -> int:
    kept = store.assigned().get(chat_id, ChatClients())
    known = sorted(kept.names())
    for client in clients:
        if client not in known:
            print(
                f"this chat has no client {client}. It has"
                f" {', '.join(known) or 'none'}.",
                file=sys.stderr,
            )
            return 1
    for client in clients:
        store.unassign(chat_id, client)
    if kept.answers in clients:
        print(
            f"{kept.answers} answered in this chat, and no client does now. A reply"
            f" of {kept.answers} that still waits is not sent.",
            file=sys.stderr,
        )
    if not store.has_client(chat_id):
        print(
            "this chat has no client anymore, so the API serves it to nobody.",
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
        clients = dict([*args.clients, *args.readers])
        _declare(
            path,
            app.schema,
            set(dict(args.clients)),
            set(dict(args.readers)),
            set(args.interject),
        )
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
            args.sends_per_minute,
            args.reply_lifetime * 1000,
        )
        try:
            asyncio.run(_until_sigterm(service))
        except (asyncio.CancelledError, KeyboardInterrupt):
            log.info("stopped")
        finally:
            server.shutdown()
            server.server_close()
    return 0


def _declare(
    path: Path,
    schema: Schema,
    clients: set[str],
    readers: set[str],
    interjecting: set[str],
) -> None:
    store = Store(path, schema)
    try:
        store.declare(clients, readers, interjecting)
        kept = store.assigned().values()
    finally:
        store.close()
    answered = Counter(chat.answers for chat in kept)
    for client in sorted(readers):
        if answered[client]:
            log.warning(
                "%d chats have %s as the client that answers, which this service"
                " lets only read, so no client answers there",
                answered[client],
                client,
            )
    chats = Counter(client for chat in kept for client in chat.names())
    for client in sorted(chats.keys() - clients - readers):
        log.warning(
            "%d chats have the client %s, which this service does not declare,"
            " so the API does not serve them to it",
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
        clients = assigned.get(chat_id, ChatClients())
        answers = clients.answers or "-"
        readers = ",".join(sorted(clients.readers)) or "-"
        print(chat_id, state.value, kind, alias, answers, readers, name, sep="\t")
    declared = store.declared()
    answering = {clients.answers for clients in assigned.values()}
    for client in sorted(name for name, send in declared.items() if not send):
        if client in answering:
            print(
                f"the service lets {client} only read, so no client answers in the"
                f" chats where {client} is the one that does.",
                file=sys.stderr,
            )
    named = {client for clients in assigned.values() for client in clients.names()}
    for client in sorted(named - declared.keys()):
        print(
            f"the service declared no client {client} at its last start, so the"
            f" API serves no chat to {client}.",
            file=sys.stderr,
        )


def _export(store: Store) -> None:
    chats = []
    for chat in sorted(store.ruled(), key=lambda chat: _order(chat.chat_id)):
        known, rules = chat.known, chat.rules
        chats.append(
            {
                "chat_id": chat.chat_id,
                "name": None if known is None else known.name,
                "kind": None if known is None else api.kind(known.is_group),
                "alias": rules.alias,
                "senders": "everyone"
                if rules.senders == "everyone"
                else sorted(rules.senders),
                "client": rules.clients.answers,
                "readers": sorted(rules.clients.readers),
            }
        )
    print(json.dumps({"chats": chats}, ensure_ascii=False, indent=2))


def _import(store: Store) -> int:
    if COMMAND_FD in os.environ:
        print(
            "import reads standard input, and the CLI socket hands over none. Run"
            " import as root or as the adapter's user.",
            file=sys.stderr,
        )
        return 1
    try:
        found = json.load(sys.stdin)
        json.dumps(found, ensure_ascii=False).encode()
        chats = _exported(found)
    except (ValueError, RecursionError) as error:
        print(
            f"standard input is not what `chats export` prints: {error}",
            file=sys.stderr,
        )
        return 1
    if not all(_fit(store, chat.chat_id, chat.rules.clients) for chat in chats):
        return 1
    restored = store.restore(chats)
    if restored.refused:
        print(
            "nothing was imported, because this store has other rules for these"
            f" chats or gives their alias to another: {', '.join(restored.refused)}."
            " `chats deny` and `chats alias --clear` take the rules of a chat away.",
            file=sys.stderr,
        )
        return 1
    if restored.new:
        print(*restored.new, sep="\n")
        print(
            "these chats have the rules of the file from now on.",
            file=sys.stderr,
        )
    return 0


def _exported(found: object) -> list[RuledChat]:
    match found:
        case {"chats": list(entries), **rest} if not rest:
            pass
        case _:
            raise ValueError("it has no list of chats")
    chats = [_ruled(entry) for entry in entries]
    aliases = [chat.rules.alias for chat in chats if chat.rules.alias is not None]
    for name, values in (("chat", [c.chat_id for c in chats]), ("alias", aliases)):
        if len(set(values)) < len(values):
            raise ValueError(f"it names one {name} twice")
    return chats


def _ruled(entry: object) -> RuledChat:
    match entry:
        case {
            "chat_id": str(chat_id),
            "name": str() | None as name,
            "kind": "direct" | "group" | None as kind,
            "alias": str() | None as alias,
            "senders": senders,
            "client": str() | None as client,
            "readers": readers,
            **rest,
        } if (
            not rest
            and CHAT_ID.fullmatch(chat_id)
            and (name is None) == (kind is None)
            and (alias is None or ALIAS.fullmatch(alias))
            and (client is None or CLIENT.fullmatch(client))
        ):
            allowed = "everyone" if senders == "everyone" else _names(senders, KEY)
            clients = ChatClients(client, _names(readers, CLIENT))
            known = None if name is None else Known(name, kind == "group")
            storable = known is not None or (
                alias is None and (allowed == "everyone" or not allowed)
            )
            if storable and client not in clients.readers:
                return RuledChat(chat_id, known, Rules(alias, allowed, clients))
    raise ValueError("a chat in it is not one that the command wrote")


def _names(found: object, form: re.Pattern[str]) -> frozenset[str]:
    if isinstance(found, list):
        names = {name for name in found if isinstance(name, str)}
        if len(names) == len(found) and all(map(form.fullmatch, names)):
            return frozenset(names)
    raise ValueError("a chat in it has something else than a list of names")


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


def _sends(value: str) -> int:
    highest = str(MAX_SENDS_PER_WINDOW)
    if (
        not value.isascii()
        or not value.isdigit()
        or len(value.lstrip("0")) > len(highest)
        or not 1 <= int(value) <= MAX_SENDS_PER_WINDOW
    ):
        raise argparse.ArgumentTypeError(
            f"the sends of a minute are a whole number from 1 to {highest}"
        )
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


def _chat_id(value: str) -> str:
    if not CHAT_ID.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "a chat ID is a number, which may start with +, or several joined by commas"
        )
    return value


def _order(chat_id: str) -> tuple[int, str]:
    return len(chat_id), chat_id
