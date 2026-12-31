import argparse
import asyncio
import contextlib
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from puppetroid.adapter import COMMAND_FD, SOCKET
from puppetroid.adapter.chat import api
from puppetroid.adapter.chat.channel import Adapter, Link, Sharing
from puppetroid.adapter.chat.feed import Feed
from puppetroid.adapter.chat.files import MAX_FILE, MAX_SENT, MAX_TOTAL, Files
from puppetroid.adapter.chat.model import (
    ALIAS,
    CHAT_ID,
    OPERATOR,
    Access,
    Arrived,
    ChatClients,
    ChatSender,
    Item,
    Operator,
    Query,
    Read,
    Rights,
    Send,
    StoredMessage,
)
from puppetroid.adapter.chat.outbox import (
    LIFETIME_S,
    MAX_SENDS_PER_WINDOW,
    clock_ms,
    enqueue,
    held,
    recover,
)
from puppetroid.adapter.chat.payload import File, Text
from puppetroid.adapter.chat.service import Limits, Service
from puppetroid.adapter.chat.status import Board, Down, Status
from puppetroid.adapter.chat.store import Schema, Store
from puppetroid.adapter.clients import (
    client_name,
    declared_client,
    listen_address,
)
from puppetroid.adapter.screen import Selector
from puppetroid.adapter.selector import SelectorError, parse_selector
from puppetroid.adapter.state import alone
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


def bodies(state_dir: Path) -> Files:
    return Files(state_dir / "outgoing")


def parser(app: Adapter, files: bool = False) -> argparse.ArgumentParser:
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
        help="a client of the API: its name and the SHA-256 hash of its token. Give"
        " it once for each client, with a --send that names the client",
    )
    serve.add_argument(
        "--read",
        action="append",
        type=_reader,
        default=[],
        dest="readers",
        metavar="NAME=listed|any",
        help="which chats this client reads: those that `chats allow` gave it, or"
        " every chat that `chats deny` did not take away (default: listed)",
    )
    serve.add_argument(
        "--send",
        action="append",
        type=_sender,
        default=[],
        dest="senders",
        metavar="NAME=none|listed|any",
        help="where this client sends: nowhere, to the chats in which `chats allow"
        " --send` lets it answer, or to every chat that it reads",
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
        "--max-sent-file-bytes",
        type=_size,
        default=MAX_SENT,
        metavar="BYTES",
        help="the largest file that a client sends, which is the device's"
        " share.maxBytes (default: %(default)s)",
    )
    if files:
        serve.add_argument(
            "--sent-file-shown",
            action="append",
            type=_node,
            default=[],
            metavar="JSON",
            help="a node that the app shows in a conversation for a file that it just"
            ' sent, as one step of a selector, such as {"res_id": "…"}. Give it once'
            " for each such node. Without it the service takes no files",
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
        " it, its other clients, and its name",
    )
    chats.add_parser(
        "senders",
        help="print who wrote in a chat: the start of each sender's key, the number"
        " of messages, the time of the last one, and the name",
    ).add_argument("chat_id", type=_chat_id)
    allow = chats.add_parser(
        "allow",
        help="let the API cover a chat, and name the clients that are served it",
    )
    allow.add_argument("chat_id", type=_chat_id)
    allow.add_argument(
        "--read",
        action="append",
        type=client_name,
        default=[],
        dest="readers",
        metavar="CLIENT",
        help="let this client of the API read the chat from now on and not answer in"
        " it, also when it answered before. Give it once for each client",
    )
    allow.add_argument(
        "--send",
        type=client_name,
        dest="answers",
        metavar="CLIENT",
        help="let this client read the chat from now on and answer in it. The client"
        " that answered before goes on reading",
    )
    allow.add_argument(
        "--alias",
        type=_alias,
        metavar="ALIAS",
        help="give the chat this name, as `chats alias` does",
    )
    deny = chats.add_parser(
        "deny",
        help="take a chat away from every client of the API, or from one of them",
    )
    deny.add_argument("chat_id", type=_chat_id)
    deny.add_argument(
        "--client",
        action="append",
        type=client_name,
        default=[],
        dest="clients",
        metavar="CLIENT",
        help="take the chat away from this client and leave the others. Give it"
        " once for each client",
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
        " the one that an audit record's ref outbox:<id> names. The text of a file"
        " is empty, and the file's name follows it",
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


def main(
    app: Adapter, argv: Sequence[str] | None = None, sharing: Sharing | None = None
) -> int:
    root = parser(app, files=sharing is not None)
    args = root.parse_args(argv)
    if COMMAND_FD in os.environ:
        os.write(int(os.environ[COMMAND_FD]), command(root, args).encode())
    match args.command:
        case "serve":
            if args.max_file_bytes > args.max_total_bytes:
                root.error("--max-file-bytes is above --max-total-bytes")
            if not args.clients:
                root.error("serve needs a client, as --client")
            named = [name for name, _ in args.clients]
            if len(set(named)) < len(named):
                root.error("--client names one client twice")
            if len({token for _, token in args.clients}) < len(named):
                root.error("--client gives two clients the same token")
            sending = [name for name, _ in args.senders]
            reading = [name for name, _ in args.readers]
            for option, names in (("--send", sending), ("--read", reading)):
                if len(set(names)) < len(names):
                    root.error(f"{option} names one client twice")
                for name in sorted(set(names) - set(named)):
                    root.error(f"{option} names {name}, which no --client declares")
            for name in sorted(set(named) - set(sending)):
                root.error(f"no --send says where {name} sends")
            if sharing is not None and args.sent_file_shown:
                app = sharing(args.sent_file_shown)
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
                if args.answers in args.readers:
                    root.error(f"--read and --send both name {args.answers}")
                with store.transaction():
                    return _allow(store, args)
            case "deny" if args.clients:
                with store.transaction():
                    return _take_off(store, args.chat_id, args.clients)
            case "deny":
                store.deny(args.chat_id)
                _tell_of_no_message(store, args.chat_id)
            case "alias":
                return _name(store, args.chat_id, args.alias)
            case "show":
                return _show(store, args.item_id)
    finally:
        store.close()
    return 0


def _allow(store: Store, args: argparse.Namespace) -> int:
    named = ChatClients(args.answers, frozenset(args.readers))
    if not _fit(store, args.chat_id, named):
        return 1
    if args.alias is not None and _name(store, args.chat_id, args.alias) != 0:
        return 1
    if not store.allowed(args.chat_id):
        _tell_of_kept(store, args.chat_id, named)
    _open(store, args.chat_id)
    if args.answers is not None:
        former = store.assign(args.chat_id, args.answers)
        if former is not None:
            _tell_of_former(store, args.chat_id, former)
    for reader in args.readers:
        if store.add_reader(args.chat_id, reader):
            _tell_of_former(store, args.chat_id, reader)
    if not store.is_read(args.chat_id):
        print(
            "this chat has no client, so the API serves it to nobody."
            f" `chats allow {args.chat_id} --send <client>` names one that reads"
            " it and answers, and `--read <client>` one that only reads it.",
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
    if clients.answers is not None and declared[clients.answers].send is Send.NONE:
        print(
            f"the service lets {clients.answers} only read, so it cannot answer in"
            f" a chat. `chats allow {chat_id} --read {clients.answers}` lets it"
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
        f"does not now. The host lets {client} send to every chat that it reads, so"
        f" {client} still sends to it."
        if store.may_send(client, chat_id)
        else f"only reads it now. A reply of {client} that still waits is not sent."
    )
    print(f"{client} answered in this chat and {now}", file=sys.stderr)


def _open(store: Store, chat_id: str) -> None:
    store.allow(chat_id)
    _tell_of_no_message(store, chat_id)


def _tell_of_no_message(store: Store, chat_id: str) -> None:
    if store.chat(chat_id) is None:
        print(
            "no message has arrived in this chat yet,"
            " so check the ID with `chats list` once one has",
            file=sys.stderr,
        )


def _take_off(store: Store, chat_id: str, clients: list[str]) -> int:
    kept = store.assigned().get(chat_id, ChatClients())
    known = sorted(kept.names() | store.declared().keys())
    for client in clients:
        if client not in known:
            print(
                f"no client {client} is known. The service and this chat know"
                f" {', '.join(known) or 'none'}.",
                file=sys.stderr,
            )
            return 1
    for client in clients:
        store.unassign(chat_id, client)
    _tell_of_no_message(store, chat_id)
    if kept.answers in clients:
        print(
            f"{kept.answers} answered in this chat, and no client does now. A reply"
            f" of {kept.answers} that still waits is not sent.",
            file=sys.stderr,
        )
    if not store.is_read(chat_id):
        print(
            "no client reads this chat now, so the API serves it to nobody.",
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
        Text(text),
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
        bodies(state_dir).keep_only(())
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
        reads = dict(args.readers)
        _declare(
            path,
            app.schema,
            {
                name: Rights(send, reads.get(name, Read.LISTED))
                for name, send in args.senders
            },
        )
        sent = bodies(args.state_dir)
        with contextlib.closing(Store(path, app.schema)) as store:
            recover(store, sent)
        feed, wake = Feed(), threading.Event()
        board = Board(Status(Down(clock_ms())))
        kept = files(args.state_dir)
        served = api.Api(
            path,
            app,
            dict(args.clients),
            feed,
            wake,
            board,
            kept,
            sent,
            lifetime_ms=args.reply_lifetime * 1000,
            max_sent=args.max_sent_file_bytes,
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
            sent,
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


def _declare(path: Path, schema: Schema, clients: Mapping[str, Rights]) -> None:
    store = Store(path, schema)
    try:
        store.declare(clients)
        kept = store.assigned().values()
    finally:
        store.close()
    answered = Counter(chat.answers for chat in kept)
    for client in sorted(clients):
        if clients[client].send is Send.NONE and answered[client]:
            log.warning(
                "%d chats have %s as the client that answers, which this service"
                " lets only read, so no client answers there",
                answered[client],
                client,
            )
    chats = Counter(client for chat in kept for client in chat.names())
    for client in sorted(chats.keys() - clients.keys()):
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
    denied = store.denied()
    assigned = store.assigned()
    reading = store.reading_any()
    closed_to = store.closed_to()
    for chat_id in sorted(
        known.keys() | allowed | denied | assigned.keys() | closed_to.keys(),
        key=_order,
    ):
        chat = known.get(chat_id)
        if chat_id in allowed:
            state = Access.ALLOWED
        elif chat_id in denied:
            state = Access.DENIED
        else:
            state = Access.UNLISTED
        kind = "unknown" if chat is None else "group" if chat.is_group else "direct"
        alias = "-" if chat is None or chat.alias is None else chat.alias
        name = "" if chat is None else chat.name
        clients = assigned.get(chat_id, ChatClients())
        answers = clients.answers or "-"
        read = clients.names() | reading.get(chat_id, set())
        readers = ",".join(sorted(read - {clients.answers})) or "-"
        closed = ",".join(sorted(closed_to.get(chat_id, ()))) or "-"
        print(
            chat_id,
            state.value,
            kind,
            alias,
            answers,
            readers,
            closed,
            name,
            sep="\t",
        )
    declared = store.declared()
    answering = {clients.answers for clients in assigned.values()}
    for client in sorted(declared):
        if declared[client].send is Send.NONE and client in answering:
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


def _show(store: Store, item_id: int) -> int:
    found = held(store, item_id, clock_ms())
    if found is None:
        print(f"the outbox keeps no item {item_id}", file=sys.stderr)
        return 1
    client, kept = found
    reason = kept.reason or "-"
    match kept.payload:
        case Text(text=text):
            sent = (text,)
        case File(name=name):
            sent = ("", name)
    print(kept.id, kept.chat_id, client, kept.state.value, reason, *sent, sep="\t")
    return 0


def _senders(store: Store, chat_id: str) -> None:
    senders = store.senders(chat_id)
    known = _keys(senders)
    for sender in senders:
        key = "-" if sender.sender_key is None else _start(sender.sender_key, known)
        last = datetime.fromtimestamp(sender.last_ms / 1000).astimezone()
        print(
            key,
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


def _reader(value: str) -> tuple[str, Read]:
    name, _, read = value.partition("=")
    if read not in Read:
        raise argparse.ArgumentTypeError("a client reads as NAME=listed or NAME=any")
    return client_name(name), Read(read)


def _sender(value: str) -> tuple[str, Send]:
    name, _, send = value.partition("=")
    if send not in Send:
        raise argparse.ArgumentTypeError(
            "a client sends as NAME=none, NAME=listed or NAME=any"
        )
    return client_name(name), Send(send)


def _node(value: str) -> Selector:
    try:
        node = json.loads(value)
        parse_selector(node, "the node")
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not JSON") from None
    except SelectorError as e:
        raise argparse.ArgumentTypeError(str(e)) from None
    if "within" in node:
        raise argparse.ArgumentTypeError("the node has no field 'within'")
    return node


def _seconds(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) == 0:
        raise argparse.ArgumentTypeError("a lifetime is a whole number of seconds")
    return int(value)


def _size(value: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("a limit is a whole number of bytes")
    return int(value)


def _bytes(value: str) -> int:
    if _size(value) == 0:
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
