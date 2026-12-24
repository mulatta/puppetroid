# The chat core

`puppetroid.adapter.chat` is the part of a chat adapter that does not depend
on the app or on where its messages come from. It keeps chats, messages,
senders, the allowlist, aliases, clients and the outbox, and it serves an
HTTP API, [MCP](#mcp) and a CLI. It reads and sends through a channel. The core ships in
the `puppetroid-adapter` package beside `puppetroid.adapter`.

```text
3  adapter       an App with a parser    puppetroid-sms      a non-chat adapter
2  chat          chat.notification       chat.sms                     │
1  library       adapter.notifications   adapter.sms   adapter.calls ─┘
0  socket        adapter.Connection
```

A layer never imports a layer above it. The core outside its channels
imports nothing that names a notification, a session, a reply target or
SMS, no library imports anything from the core, and one channel
imports nothing of the other. A test fails when any does.

`chat.notification` is the channel for an app that posts conversation
notifications. A conversation notification uses `MessagingStyle` and is tied
to a conversation shortcut. It carries the recent messages of one chat and a
reply action whose `RemoteInput` takes text. The channel reads each message
from the notification that the owner forwards when it arrives, and it
answers through that notification's reply action. It never uses the screen.
Sending through an app's share intent is a different path,
[Files and shares](design.md#files-and-shares), and the core does not use it.

```text
client --HTTP--> adapter (App + core) --owner.sock--> owner --USB--> phone
```

## What an app supplies

```python
puppetroid.adapter.chat.notification.App(name, title, parse, kind, truncated)
```

| Field | Is |
| --- | --- |
| `name` | The adapter's name. The CLI is `puppetroid-<name>`, its default state directory is `/var/lib/puppetroid-<name>`, and it says `hello` to the owner under this name unless `serve --adapter` names another |
| `title` | The app's name for people. The CLI's help, the MCP instructions and the finding of a changed account use it |
| `parse` | Turns a `posted` event into a `Parsed` or a `ParseFailure`. An event that holds no message, such as a summary, is an empty `Parsed` |
| `kind` | Names the kind of a message from its text, such as `text` or a kind of picture that the app posts as a fixed phrase. The API sends it as `message_kind` |
| `truncated` | Tells whether the app cut a message's text. The API sends it as `truncated` |

`Parsed` holds the messages of one notification in the order in which they
are stored, the entries that the parser left out by reason, and the files of
each message, by message ID. The files of a message are a list in the order of
the message. Each is an `Offered` file that the channel can read, or a
`NotKept` one with the reason, and either may have a name. An `Offered` file
has its `sha256` and `size` when the source tells them before the read. A
parser that learns of a file that its source does not carry gives a
`NotKept` with `Missing.NOT_CARRIED`. The service writes a log line for each file that it did
not keep, except for this reason and for a chat or a sender that is not
allowed. Each `Message` carries a chat ID, an account ID or none, a message
ID, a sender, a sender key or none, the text, the time in milliseconds,
whether the chat is a group, and the chat's name. IDs are strings.

The parser decides which fields name the chat, the account, and the message.
The parts of a `posted` event that puppetroid defines are read by
`puppetroid.adapter.notifications`: `reply_target` finds the first action that
takes an input, `actions` lists the actions, and `offered_file` reads the
`media` of an entry. `chat.notification.offered_file` gives the same file in
the core's terms, for `Parsed.files`. The channel finds the reply target
itself, so a parser does not return it.

An adapter's entry point is one line:

```python
def main(argv=None):
    return puppetroid.adapter.chat.cli.main(APP, argv)
```

## Declaring an adapter

The adapter's package installs the CLI as `bin/puppetroid-<name>`, with
`<name>` the `App`'s name. A host runs it with puppetroid's own NixOS module,
under the same name:

```nix
puppetroid.adapters.example = {
  device = "phone1";
  package = pkgs.puppetroid-example;
  requires.apps."com.example.messenger" = {
    state = "installed";
    permissions."android.permission.POST_NOTIFICATIONS" = "grant";
    notifications = true;
  };
  claims = [ "notifications/com.example.messenger" ];
  chat = {
    enable = true;
    listen = "127.0.0.1:7441";
    clients.first = {
      tokenHash = "sha256:<hex>";
      send = true;
    };
  };
};
```

The module makes the user `puppetroid-example`, the service
`puppetroid-example` with the state directory `/var/lib/puppetroid-example`,
and the command `puppetroid-example` that runs the CLI as that user. Without
the claim the adapter reads the chats, and the owner refuses each reply. An
adapter's own NixOS module, when it has one, only sets `package`, `claims`
and `requires` and leaves the rest to the host. See
[Adapter options](design.md#adapter-options).

## The service

`puppetroid-<name> serve` runs three things in one process. The service
reads what its channel receives and stores it. A thread sends the outbox
through the channel. The API serves the clients. With `chat.notification`,
the channel connects to the owner, waits for the device, subscribes to
notifications, and sends through the owner's `notifications.reply`.

- A message is stored once per `(chat ID, message ID)`, and a store `seq`
  numbers the stored messages.
- The first account ID that a message carries is the store's account. A
  message with another one stops storing and sending, and the service
  reports it with `health.report` until `account reset`.
- A notification that cannot be read, entries that were left out, and events
  that the owner dropped are counted and reported with `health.report`
  without their text or IDs.
- The channel acknowledges a notification only after the core committed it.
  When the owner link breaks while a file of one is read, that notification
  and the later ones that had already arrived are left, and the owner sends
  them again on the next link.
- A `removed` event changes nothing. An app such as KakaoTalk removes a chat's
  notification when it takes a reply, and its reply action still runs after
  that, so further replies to the chat go through the same notification. When
  the action no longer runs, the owner answers `unknown_key`, and the reply
  waits with `no_reply_target` until the chat's next notification.
- A file that an entry offers is read from the owner only for an allowed chat
  and sender, only when it is a picture within `--max-file-bytes`, and kept
  by its SHA-256 under `files` in the state directory. Over
  `--max-total-bytes` the oldest files go and their entries say `evicted`. A
  file whose size is not known before the read is measured after it.

## Channels

The core takes an `Adapter`: the `name`, `title`, `kind` and `truncated` of
[What an app supplies](#what-an-app-supplies), the channel's `schema`, and
`channel(link)`, which makes the channel for the owner's socket and the
adapter's name. `chat.notification.App` is one.

```python
class Channel(Protocol):
    def receive(self, store: Store) -> AsyncGenerator[News]: ...
    async def committed(self, store: Store) -> None: ...
    async def report(self, findings: list[Finding]) -> None: ...
    def send(self, store: Store, chat_id: str, text: str, ref: str) -> SendResult: ...
```

`receive` yields what the channel heard, one value at a time:

| Value | The core |
| --- | --- |
| `Connected` | Marks the owner link up |
| `Ready` | Marks the device ready and reports its findings with `report`, before the channel subscribes |
| `Open(lost)` | Starts the thread that sends, until the channel sets `lost` |
| `Batch(parsed, write, read)` | Reads the offered files through `read`, then stores `parsed` and runs `write`, the channel's own rows such as its cursor, in one transaction. A message of another account writes neither. When `read` raises `ConnectionError`, the core stores neither this batch nor a later one until the next `Connected` |
| `Lost(count)` | Counts messages that the channel's source lost |
| `Disconnected` | Stops the thread that sends and marks the owner link down |

After it stored a `Batch` or `Lost`, the core calls `committed`,
and `chat.notification` acknowledges its cursor to the owner there.

The core gives `send` the `ref` `outbox:<id>` of the outbox item, and the
channel passes it to the owner with the op that sends, so the owner's
[audit record](design.md#the-audit) of the reply names the item.
`chat.notification` passes it to `notifications.reply`. With the item's ID,
`outbox show` prints what was sent and where.

`send` returns the outcome that the outbox records:

| Result | Item |
| --- | --- |
| `Executed()` | `executed` |
| `Failed(reason)` | `failed` with the reason |
| `Unknown()` | `unknown` |
| `Retry(reason)` | `queued` again with the reason, tried again later |

`chat.notification` returns `Retry` with `not_connected` when the owner
connection had already ended or the owner has no link to the phone, with
`session_ended` when the companion restarted, after it forgot every target of
that session, and with `no_reply_target` when the chat lost its target after
the reply left the queue or the owner answered `unknown_key`. In the last case
it forgets the target first, unless a notification was stored while the reply
was on its way, because that one may have renewed the target.

A channel gives `Failed` with `refused` when the owner refuses the request,
with `too_long` when the request does not fit on a line of the socket, and
otherwise with the reason of the owner, except the reasons above that queue
the reply again.

A `Schema` holds the channel's tables for a new store, its part of each
store upgrade, and the reason that a queued reply shows while its chat
cannot take one. The channel's tables define the view `sendable`, the chats
that can take a reply now. The outbox sends only to those, and the API's
`can_reply` is whether a chat is one of them and the client answers in it.

## The notifications library

`puppetroid.adapter.notifications` knows nothing of chats, so an adapter
that only records notifications uses it alone. `Notifications(adapter,
socket)` connects to the owner and connects again when the link breaks.
`events()` yields `Connected`, `Ready` once the device is, `Subscribed`,
`Posted`, `Removed`, `Dropped`, and `Disconnected` with the reason. The
caller reports its findings with `report` between `Ready` and the
subscription, and calls `ack(session, seq)` once it stored a notification.
The library sends each place once per connection. `reply`, `act` and
`media` wrap the owner's ops of the same names, and `reply` takes the `ref`
that the owner records. They raise `NotSent` when no connection is up, so
the caller decides what a lost link means for it. `sms.send` of
`puppetroid.adapter.sms` takes a `ref` too.

## The SMS channel

`chat.sms` reads the phone's SMS store through the owner's `sms.read`,
`sms.subscribe` and `sms.send`, and `puppetroid-sms` is the adapter built
on it. The adapter has no app code, so it ships in this repository as the
package `puppetroid-sms`. Its API and CLI are the ones above.

| Thing | Is |
| --- | --- |
| Chat ID | The other party's number in E.164, such as `+821000000001`. A number written without its country code, `010-0000-0001`, is national when it starts with a single `0`: the channel drops the `0` and puts the value of the option `sms.country`, such as `+82`, in front. Without that option, and for a number that starts with no `0` or with `00`, the ID is the number's digits as written, such as a short code. An address that is no number stays as it is written |
| Group MMS | The chat of one number. The companion reads one address of an MMS: the sender of one the phone received, and the first recipient of one it sent |
| Sender key | The number of an inbox row. A row the phone sent has the sender `me` and no sender key |
| Message ID | `sms:<id>` or `mms:<id>`, the row's ID in its table |
| Chat name | The chat ID; the channel reads no contacts |
| Files | Each part of an MMS other than `text/plain` and SMIL, in its order, with its name. A picture within the limits is `ready`. See the next table |

The core reads the parts of an MMS as it reads the files of a notification,
and the channel gets the bytes with `sms.media`:

| Part | The client gets |
| --- | --- |
| A JPEG, PNG, GIF or WebP picture | A `ready` file |
| A video, a sound, a PDF, a contact, or any other type that is not `image/` | A `failed` entry with `unsupported_type`, its MIME type and its name. The part is not read |
| A picture of another format, such as HEIC, or a part without a type that is no picture | A `failed` entry with `unsupported_type`. The part is read |
| A picture larger than the device's `media.maxFileBytes` or than `--max-file-bytes` | A `failed` entry with `too_large` |
| A part that the phone no longer has, or that Android refuses | A `failed` entry with `gone` or `unreadable` |

A part of a chat that is not allowed is not read. An MMS that an earlier
version stored keeps the failed entries that it had, and its parts are not
read again.

The store's `thread_id` names no chat, because Android changes it when a
thread is deleted and has none before a first message. A national number
and its E.164 form, as one row from the network and one typed on the
phone, are the same chat.

The channel's cursor is the last `sms` and `mms` ID that it stored, kept in
its own table and committed with the messages. On the first start the
channel reads the store from the beginning, so the store keeps everything
the phone kept; after that it reads from the cursor whenever the owner
tells it of a new row, and after a restart it neither loses nor repeats a
row. A read that the phone's link does not answer because it closed waits for
the event that the next link brings, on the same owner connection. When the
link closes between two pieces of a part, the channel stores neither that row
nor a later one, opens a new owner connection, and reads the rows again from
its cursor. An MMS that Android is still writing comes with a later read, see
[SMS ops](design.md#sms-ops), and an SMS that arrives meanwhile is stored before
it. A row that has no address after 30 seconds is counted as `no_chat_id`.

A chat of one number can take a client's reply as soon as it is allowed with
that client, also before the number ever wrote:

```sh
puppetroid-sms chats allow +821000000009 --client first
```

The operator's `send` reaches any one number, with or without a client.

A reply goes to the chat ID with `sms.send` and the `ref` of its outbox item.
`executed`, `unknown` and `failed` with `no_service`, `radio_off`,
`generic_failure` or `null_pdu` are the outbox's outcome; `not_connected`
queues the reply again. Some senders are no number but a name. The CLI takes
no such chat ID, so nobody can allow, alias or answer that chat. It shows only
on the host, in `chats list`, `messages` and `watch`. A long reply leaves as
one MMS where the carrier asks for one. Its outcome may take up to 180
seconds, and later replies wait for it.

A host declares the adapter with puppetroid's module and the adapter's own:

```nix
imports = [ puppetroid.nixosModules.default puppetroid.nixosModules.sms ];
puppetroid.adapters.sms = {
  device = "phone1";
  sms.country = "+82";
  chat = {
    enable = true;
    clients.first = {
      tokenHash = "sha256:<hex>";
      send = true;
    };
  };
};
```

`nixosModules.sms` sets `package` and the claim `sms`, which implies
`requires.sms`. `sms.country` becomes the variable `PUPPETROID_SMS_NATIONAL` of
the service. It reaches only `serve`, the one command that reads numbers from the
phone. The CLI takes a chat ID as `chats list` prints it. A change of the country
gives the later messages of a national number another chat ID.

## Chats, senders, aliases, and clients

The `chats` command on the host decides what the API serves.

| Command | Does |
| --- | --- |
| `chats list` | Prints each chat's ID, state, kind, alias, the client that answers in it, the clients that only read it, joined by commas, and its name |
| `chats allow <chat>` | Serves the chat from now on to the clients that it has. A chat ID is a number, which may start with `+`, or several joined by commas |
| `chats allow <chat> --client <client>` | Also lets this client read the chat and answer in it. The client that answered before stays a reader |
| `chats allow <chat> --reader <client>` | Also lets this client read the chat and not answer in it, even when it answered before. `--reader` can be given several times, and beside `--client` |
| `chats allow <chat> --alias <alias>` | Also gives the chat this alias, as `chats alias` does |
| `chats allow <chat> --sender <key>` | Restricts the chat to chosen senders, named by the start of their sender key |
| `chats allow <chat> --everyone` | Opens a restricted chat to every sender again |
| `chats deny <chat>` | Takes the chat away from every client, and forgets its clients and its allowed senders |
| `chats deny <chat> --client <client>` | Takes the chat away from this client. The others keep it |
| `chats deny <chat> --sender <key>` | Takes one allowed sender away |
| `chats senders <chat>` | Prints who wrote in the chat |
| `chats alias <chat> <alias>` | Gives the chat a name that the API takes in place of its ID |
| `chats alias <chat> --clear` | Takes the alias away from the chat |
| `chats export` | Prints the allowed chats and senders, the aliases and the clients as JSON |
| `chats import` | Reads that JSON from standard input. See [Moving the rules to another store](#moving-the-rules-to-another-store) |
| `messages [--chat <chat>] [--sender <key>] [--since <time>] [--until <time>] [-q <text>] [--limit <n>] [--json]` | Prints the newest messages that pass the filters |
| `watch [--chat <chat>] [--sender <key>] [--json]` | Prints each message as the store takes it, until interrupted |
| `send --chat <chat> [<text>]` | Queues a text for the chat in the outbox and prints the item's ID and state. Without `<text>`, standard input is the text |
| `outbox show <item>` | Prints an outbox item's ID, chat, client, state, reason, and text, such as the item that an audit record's `ref` names |
| `account reset` | Empties the store and the files while the service is stopped |

Any number of clients may read a chat, and at most one of them answers in it.
The one that answers is always a reader too.

A client is served a message when the chat is allowed, the client is a reader
of the chat, the message arrived after both, and a restricted chat allows its
sender. Nothing from before a chat was allowed, restricted to a sender, or
given to a client is ever served. A lookup, the stream and a file follow
this one rule, so giving a chat to a client does not open the chat's earlier
messages to it.

- The host states with `send` of each client whether it may send, and passes
  `serve` the client as `--client` or as `--reader`. A client without `send`
  can be a reader of any chat and is refused by `chats allow --client`.
- When the host turns `send` off for a client that answers in a chat, the
  service starts, says so in its log, and fails the client's queued replies.
  No client answers in the chat then. The chat keeps the client as the one that
  answers, so it answers again when the host turns `send` on.
- A client keeps the message from which it reads for as long as it is a
  reader of the chat. `--client` and `--reader` for a client that already
  reads the chat change only whether it answers.
- A client that is taken off a chat gets nothing of it from then on, neither
  new messages nor the ones that it was served before. When the chat is given
  to it again, it reads from that moment on.
- `--reader` for the client that answers leaves the chat without a client
  that answers, until `--client` names one.
- `chats deny <chat>` forgets the clients of the chat. `chats allow` after it
  serves the chat to nobody until the command names a client. A chat whose last
  allowed sender was taken away keeps its clients, and `chats allow` names the
  ones that get it back.
- `chats allow` with several options changes the chat in one transaction, so no
  client is ever served it, or answers in it, half way.
- `chats allow` changes nothing when it refuses a client, a sender or the
  alias.

The rules live in the store and not in the host's configuration. A chat's ID can
be a phone number, a configuration can be public, and for most apps an ID is known
only after the first message. A chat also closes at once and not at the next deploy.

A message without a sender key is never served in a restricted chat. A sender is known by the key alone, and a key counts for one chat. A person whose
key changes no longer reaches the clients of a restricted chat, and nothing
reports it. `chats senders` then shows a new line with the state `denied`.

A token is the whole identity of a client. The clients of one service still share
three things: the account of the app, the 10 sends per minute, and the bytes of
the kept files. `seq` and the IDs of the items count for the whole store, so a
client sees gaps in both.

The rule binds clients only. `messages` and `watch` read every chat and all
its history, and `send` reaches a chat that has no client and is not
allowed. The allowlist bounds what a client may see, and the operator owns
the phone.

## Moving the rules to another store

`chats export` prints what the operator decided about each chat, and
`chats import` gives it to a store that lost it or to a new one:

```sh
(umask 077 && puppetroid-example chats export > rules.json)
puppetroid-example chats import < rules.json
```

**The file is private.** It holds chat IDs, which can be phone numbers, the
names of chats, aliases, and sender keys. Keep it out of a repository and out of
the host's configuration.

```json
{"chats": [
  {
    "chat_id": "2002",
    "name": "Invented Chat",
    "kind": "direct",
    "alias": "family",
    "senders": "everyone",
    "client": "first",
    "readers": ["second"]
  }
]}
```

`senders` is `everyone`, or the sender keys of a restricted chat, or an empty
list for a chat that is not allowed. `client` answers in the chat, and `readers`
only read it. `name` and `kind` are null for a chat that was allowed before its
first message. The file holds no message, no `seq` and no token.

- An import serves each chat from the import on, and never a message that the
  store took before it.
- A chat that the store does not know yet gets its name and its kind from the
  file, because an alias and an allowed sender need them. The chat's next
  message replaces both. The store keeps the name of a chat that it knows.
- An import adds chats and changes none. When the store has rules for a chat of
  the file and they differ in the alias, the senders or a client, the import
  names the chat and changes nothing at all. So does an alias that another chat
  of the store has. `chats deny` and `chats alias --clear` take the rules of a
  chat away.
- A chat whose rules are the same is left as it is, so a second import of one
  file changes nothing.
- The import refuses a file that names a client which the service did not
  declare at its last start, or one that answers and that the host does not let
  send. Start the service with its clients once before the import.
- The import prints the ID of each chat that it added.
- [The CLI socket](design.md#adapter-options) hands over no standard input, so
  `chats import` runs as root or as the adapter's user.

## Reading and sending on the host

`messages` prints one line for each message: the time, the chat ID, the
sender's name and the text, with tabs between them and the newest message
last.

```sh
puppetroid-sms messages --chat +821000000001 --since 2026-12-01 -q 택배
```

- `--chat` takes a chat ID or an alias.
- `--sender` takes the start of a sender key, as `chats allow --sender`
  does. It must name one sender of `--chat`, or one sender of the store
  without `--chat`.
- `--since` and `--until` take a date, or a date and a time, such as
  `2026-12-01` or `2026-12-01T09:00`. The time is in the machine's time zone
  unless the value names one. `--since` is the first time that is printed,
  and `--until` is the first one that is left out.
- `-q` finds a text as [`q` of a lookup](#lookups) does.
- `--limit` is the number of messages, counted from the newest. It is 50
  without the option.
- `--json` prints each message as a line of the JSON that the API sends.

A message is written by someone else, so `messages` and `watch` print a control
character of a text or a sender's name as an escape, such as `\n` or `\x1b`,
and a backslash as `\\`.

`watch` starts at the store's last `seq` and prints each message that the
store takes after it, in the order of the stream, until it is interrupted.
It reads the store twice a second.

`send` puts its text in the outbox, and the service sends it as it sends a
client's reply: after the operator's earlier items for the chat, within the
10 sends per minute, and with the `ref` `outbox:<id>` in the owner's
[audit record](design.md#the-audit).

```sh
puppetroid-sms send --chat +821000000009 'the text'
puppetroid-sms outbox show 57
```

- `send` prints the item's ID and its state, `queued`. `outbox show` prints
  what became of it.
- The item's client is `@cli`. A client's name starts with a lower-case
  letter, so no client of the API has this name, and no client reads the
  operator's items, by `GET /v1/outbox/<id>` or in its stream.
- The item waits up to 600 seconds for a chat that cannot take a send, such
  as a chat without a reply target, and `send` names the reason. `send` does
  not read `serve --reply-lifetime`.
- A send needs the running service. Without it, the item waits and expires.
- A send needs the [claim](design.md#the-socket) of the adapter. The service sends
  the operator's item on its own connection, so the owner sees the adapter as the
  peer. Through an adapter that only reads the channel, the item ends as `failed`
  with `refused`.

An operator who reaches the CLI through
[the CLI socket](design.md#adapter-options) gets a command's output when the
command ends, and the command reads no standard input there. `watch`
refuses to run through the socket, and `send` takes its text as an argument.
Root and the adapter's user have neither limit.

## API

Every request but `GET /healthz` carries `Authorization: Bearer <token>`. The
service hashes the token with SHA-256 and compares it with each client's hash
from `serve --client <name>=sha256:<hex>` and `--reader <name>=sha256:<hex>`.

A token names a client program, not a channel. One program uses one token on
every chat adapter that it reaches, and each of those adapters may declare
the same `tokenHash`. The channels stay apart because each adapter is its
own process with its own user and its own store. What a client sees on an
adapter is set by the operator there, with `chats allow`, and not by the
token.

| Request | Does |
| --- | --- |
| `GET /v1/messages?chat=&sender=&since=&until=&q=&limit=&cursor=` | Looks up the client's messages and returns them with the newest first. See [Lookups](#lookups) |
| `GET /v1/events?after=<seq>&chat=&sender=` or with `Last-Event-ID: <seq>` | Streams the client's messages and the state changes of its items with a higher `seq` as server-sent events and stays open |
| `POST /v1/outbox` with `chat_id`, `text`, `client_key` | Queues a reply and answers 202 with the item. `chat_id` is a chat ID or an alias |
| `GET /v1/outbox/<id>` | Returns an item of the client |
| `GET /v1/files/<id>` | Returns a kept file by the `id` that its message lists. See [The files of a message](#the-files-of-a-message) |
| `GET /v1/chats` | Lists the chats that the client reads. `can_reply` is whether the client can answer there now, and it is false for a client that only reads the chat. A chat without a message is in the list only when `chats import` gave it a name. `last_message_ms` is the time of the last message that the client is served, and null while there is none, as in a chat that was just given to it |
| `GET /v1/chats/<id>` | Returns one of them, by chat ID or alias, without `can_reply` and `last_message_ms` |
| `GET /v1/health` | Returns the state of the service and the client's part of the store and the outbox |
| `GET /healthz` | Answers 200 while the owner link is up and the account is not stopped, and 503 otherwise |

The API has no path that names a client, lists the senders of a chat, or changes
what is allowed. The `chats` command on the host does that.

[`contract/public/chat-api.json`](../contract/public/chat-api.json) lists each
route with the fields of its request and the shape of its answer, and a test
checks the API against it.

### Lookups

`GET /v1/messages` answers `{"messages": [...], "next": <cursor or null>}`.
Each message is the JSON of a [`message` event](#the-stream).

| Parameter | Keeps |
| --- | --- |
| `chat` | The messages of one chat, named by its chat ID or its alias |
| `sender` | The messages of one sender, named by the whole `sender_key` |
| `since` | The messages whose `time_ms` is this number or a later one |
| `until` | The messages whose `time_ms` is before this number |
| `q` | The messages whose text holds this text |
| `limit` | This many messages at most, from 1 to 500. It is 50 without the parameter |
| `cursor` | The page that follows the one whose `next` this value was |

A parameter without a value filters nothing. A value that cannot be read is
refused with `invalid_request`. A chat that the client is not served finds
no message, like a chat that does not exist.

The messages are ordered by `time_ms` and then by `seq`, with the newest
first. That is the order in which they were written. The stream has
another order, the `seq` in which the store took them, so that a client that
follows the store misses no old message that arrives late. Each order has
its own cursor: a lookup has `cursor`, and the stream has `seq`.

`next` is null on the last page. Otherwise it is the `cursor` of the next
page, for a request with the same filters. A client does not read it or
build one.

The response carries `Feed-Position` and `Store-Generation`. The position is
the last `seq` of the client's messages and items when the lookup ran. A
client reads the pages of a lookup and then opens the stream with
`after=<Feed-Position>`, and it gets every message once:

- The cursor carries the position of its first page. No later page holds a
  message with a higher `seq`, also when an old message arrives between two
  pages. Every page answers the same `Feed-Position`.
- The stream after the position holds exactly the messages with a higher
  `seq`.

A cursor from before an `account reset` finds nothing. It does not name its
generation, so a client drops its cursors when `Store-Generation` changes.

`q` finds its text anywhere in a message, also inside a word and across
spaces, and does not tell upper case from lower case. The store keeps the
text in an FTS5 table with the trigram tokenizer, which needs three
characters. A shorter `q`, such as a Korean word of two syllables, is
matched against the text of each message that passes the other filters, one
after another, and tells upper case from lower case outside ASCII.

What a lookup costs depends on `q`. Without `q`, the store reads the page
through an index by time and stops, so the size of the store does not
matter. With a `q` of three characters or more, it reads every message that
holds `q` before it orders them. With a shorter `q`, it reads the messages
that pass the other filters until the page is full, which is all of them
when few hold `q`. On a made-up store of 100,000 messages, the first took
0.9 ms, the second 39 ms for a `q` in 47,000 messages and 0.7 ms for one in
a single message, and the third 37 ms for a `q` in a single message. Each is
the median of 30 lookups over HTTP, from
`python3 tests/adapter/chat/lookup_performance.py 100000`. `chat`,
`since` and `until` bound a short `q`.

A lookup without `chat` walks the messages of every chat from the newest
and keeps the client's. A client whose chats hold fewer messages than
`limit` makes it walk them all, which took 54 ms on that store.

The service writes one log line for each lookup, also over [MCP](#mcp), with the client, the chat
filter and the number of messages that it returned, and with neither a text
nor `q`. `journalctl -u puppetroid-<name>` shows these lines. `messages` on
the host writes the same line to its standard error, with `cli` in place of
the client:

```text
INFO: lookup by client first: chat 2002, 20 message(s)
INFO: lookup by cli: every chat, 50 message(s)
```

Through [the CLI socket](design.md#adapter-options), the line of `messages`
returns to the operator with the rest of the command's standard error. The
journal then holds the socket's own line, with the caller's `uid` and the
command `messages`, and neither the chat nor the number of messages.

### The stream

The stream has two kinds of event, named by `event:`. A `message` event
carries a message:

```text
event: message
id: 12
data: {"seq": 12, "chat_id": "2002", "chat_alias": null, "chat_name": "…", "chat_kind": "direct", "message_id": "3001", "sender": "…", "sender_key": null, "text": "…", "message_kind": "text", "truncated": false, "time_ms": 0, "files": []}
```

`files` lists [the files of the message](#the-files-of-a-message).

An `item` event carries an outbox item of the client after its state
changed. Like `GET /v1/outbox/<id>`, it reaches only the item's client:

```text
event: item
id: 14
data: {"seq": 14, "id": 5, "chat_id": "2002", "client_key": "…", "state": "executed", "reason": null}
```

Messages and state changes take their `seq` from one sequence, so one `seq`
is a client's whole place in the stream. Each change of an item, its
creation included, gives the item a new `seq`, and the stream carries the
item's state at that time. An item whose state changed twice before the
stream read it comes once, with the later state, so a client that resumes
gets the current state of every item that changed after its `seq` and no
history. An item that passes its lifetime is failed as `expired` by the
next request that reads the outbox, the next send, or the next stream that
wakes, which an open stream does at least every 15 seconds. `message` is
the default event of server-sent events, so a browser's `onmessage` still
gets only messages.

A stream reads the messages and the items after its `seq` from one snapshot
of the store. It never passes a message or a change that is committed while
it reads.

A stream starts after the `seq` in the `Last-Event-ID` header when the request
carries one, and after `after` otherwise. The header wins over `after` because
a browser's `EventSource` reconnects to the URL that it first opened, with its
first `after`, and puts the `id` of the last event it read in the header. A
value that is not a `seq`, in either place, is refused with `invalid_request`,
and so is a request with neither of the two. `after=0` starts at the client's
first message.

The response carries `Store-Generation`. A client keeps it beside its `seq`
and starts again at `after=0` when it changes.

`chat` and `sender` keep the `message` events of one chat or of one sender,
as they do in a lookup. An `item` event reaches its client whatever the
filters are, because a client that resumes relies on the state of each of
its items.

### The files of a message

`files` of a message is a list in the order of the message. It is empty for a
message without a file, and it is never null.

```json
"files": [
  {"state": "ready", "id": 41, "name": null, "mime": "image/jpeg", "size": 1024},
  {"state": "failed", "id": 42, "name": "report.pdf", "mime": null, "size": null, "reason": "not_carried"}
]
```

| Field | Content |
| --- | --- |
| `state` | `ready` or `failed`. A client treats a state that it does not know as not ready |
| `id` | The file's own number, which no other file of the store ever has. `GET /v1/files/<id>` returns a ready one |
| `name` | The name that the sender's app gave, or null. It is data from a stranger, never a path |
| `mime`, `size` | The type and the bytes of the file. Both can be null in a failed entry |
| `reason` | Why the file is not there. Only a failed entry has it. See the next table |

| `reason` | What happened |
| --- | --- |
| `not_carried` | The message said that a file came, and the channel did not bring it |
| `chat_not_allowed`, `sender_not_allowed` | The chat was not allowed or had no client, or a restricted chat does not allow the sender. The file was not read |
| `unsupported_type` | The file is no JPEG, PNG, GIF or WebP, by its declared type or by its first bytes |
| `too_large` | The file is over a limit of the device or over `--max-file-bytes` |
| `unreadable`, `dropped`, `lost`, `expired` | The owner or the companion did not get the bytes, or gave them up. See [Media of a message](design.md#media-of-a-message) |
| `gone` | The owner or the phone no longer had the file when the service asked |
| `mismatch` | The bytes did not have the size and the hash that the event named |
| `timeout` | The bytes did not come within 30 seconds |
| `evicted` | The file was the oldest when the kept files went over `--max-total-bytes` |
| `other` | A reason that this version of the core does not know |

A message is stored whatever becomes of its file, and it never gets a second try,
because a client may have read it by then.

A file keeps its `id` for as long as the store keeps its message. A ready file
that goes over `--max-total-bytes` later becomes a failed entry with the
reason `evicted`, under the same `id` and name. The stream does not send the
message again for it, and `GET /v1/files/<id>` answers `not_found` from then on.
The same bytes in two messages are two files with an `id` each, and the store
keeps the bytes once.

A client finds a file by its `id` only when it is served the file's message. For
every other `id` the answer is the same `not_found`.

### The outbox

`POST /v1/outbox` answers 202, because the reply is queued and not yet
sent. `executed` means that the phone's app took the reply. It does not mean
that the other party received it. Where the channel reads what the phone
sent, as `chat.sms` does, the reply then arrives as a message whose sender
is `me`.

An outbox item is `{"id", "chat_id", "client_key", "state", "reason"}`. Its
state is `queued`, `sending`, `executed`, `failed`, or `unknown`. `unknown`
means the reply was written to the owner and no outcome came back, so it may
have reached the phone. A reply that did not leave, because the owner
connection had already ended or the owner has no link to the phone, goes back
to `queued` with `not_connected` and leaves again later. A reply that the
owner did not send because the companion restarted, `session_ended`, goes back
to `queued` too, and it waits with the other replies of that session for its
chat's next notification. So does a reply to a removed notification whose
action no longer runs. A repeated `client_key` with the same chat and text
returns the existing item, and an alias counts as its chat's ID. The same
`client_key` with another chat or text is refused with `idempotency_conflict`,
so a client never takes the old item for its new text. An item that waits
longer than `--reply-lifetime` fails as `expired`, and one for a chat without
a reply target says `no_reply_target`. The store holds the failure before any
client is told of it, so an item that was told as `expired` never leaves, and
a client may send its text again under a new key. At most 10 replies leave per
minute.

Only the client that answers in a chat queues a reply to it. For every other
client, a reader of the chat included, `POST /v1/outbox` is refused with
`chat_not_allowed`. So is every request of a client that the host does not let
send.

An item stays its client's after the client may no longer answer in its chat.
When a chat is denied or loses its last allowed sender, or when its client is
taken off it, becomes only a reader, is followed by another client that
answers, or may no longer send on this host, the queued replies of that client
fail as `chat_not_allowed` in the same change. A reply that was already leaving keeps its outcome. The
client still reads each of its items, through `GET /v1/outbox/<id>` and
the stream, because an item holds what the client sent and nothing that
arrived in the chat. A chat that comes back does not send a failed reply.
An item of the operator's `send` is bound to no client and no allowlist, so
none of these changes fails it.

### Health

`GET /v1/health` answers with counts and times, and with no text, name or chat ID.

| Field | Is |
| --- | --- |
| `owner.connected`, `owner.since_ms` | Whether the owner link is up, and since when it is up or down |
| `owner.device_ready` | Whether the device was ready on this link |
| `owner.last_event_ms` | When the service took the last event from the owner since it started, or null |
| `halted` | Whether a message named another account, which stops storing and sending |
| `store.generation` | The store's generation |
| `store.latest_seq`, `store.last_message_ms` | The `seq` and the time of the last message that the client is served |
| `outbox` | The number of the client's items in each state |
| `outbox.oldest_queued_age_ms` | How long the client's oldest queued item has waited, or null |
| `reported` | The parse failures and the left-out entries by reason, and the dropped messages, since the service started |
| `files` | The number and the bytes of the files kept for messages that the client is served, and the number of files not kept, by reason |

`owner`, `halted`, `store.generation` and `reported` are the same for every client.
The rest counts only what the client is served, so no client can watch another's
chats here.

### Errors

A chat that is not allowed, or that the client does not read, looks like a
chat that does not exist. Errors are a status and `{"error": …}`:
`invalid_request` (400), `unauthorized` (401), `chat_not_allowed` (403),
`not_found` (404), `method_not_allowed` (405), `idempotency_conflict` (409),
`too_large` (413), and `unavailable` (503).

## MCP

`POST /mcp` serves the same chats to an agent as MCP tools. It takes the tokens
of the API, and every chat service has it. The operator opens a chat to an agent
with `chats allow <chat> --reader <client>`, or with `--client <client>` to let
it answer.

The protocol is [the one of the MCP adapter](design.md#the-mcp-adapter): one JSON
answer for each POST, no session, and the versions 2024-11-05 to 2026-07-28. A
request without a known token gets 401, and one with an `Origin` header gets 403.
[`contract/public/chat-mcp.json`](../contract/public/chat-mcp.json) lists the
instructions, the tools and the shapes of their answers, and a test checks the
service against it.

| Tool | Arguments | Answers |
| --- | --- | --- |
| `chats` | | The chats that the client reads, as `GET /v1/chats` does |
| `messages` | `chat`, `q`, `since`, `until`, `after`, `limit` | `messages`, the oldest first, `position`, and `more` |
| `file` | `id` | A picture as an image, with its `name`, `mime` and `size`. The service keeps no other kind of file |
| `send` | `chat`, `text`, `after` | The [outbox item](#the-outbox), or `not_sent` with the newer messages |
| `sent` | `id` | The outbox item as it is now |

MCP is for reading on demand. A program that has to react to each message uses the
stream. The endpoint is always on, because it shows a token nothing that the API
does not show it, and an agent there sees chats and nothing of the phone.

- The host's `send` of the client decides the list. A client without it is not
  offered `send` and `sent`, and a call of either is refused as an unknown tool.
- Each answer is one JSON object in a text. What other people wrote stands inside
  its strings, so a message cannot end its string and pass for a word of the
  tool. The instructions tell the agent that a message is data and not a request.
- A message has the fields of the API with `time` in place of `time_ms`, and a
  chat has `last_message` in place of `last_message_ms`. Both are ISO 8601
  with the offset of the machine's time zone, or null for a time outside the
  calendar. `last_message` is also null while the client is served no message
  of the chat. `since` and `until` take the same form.
- A call that cannot be done answers with `isError` and a sentence that says
  what to change. A chat that the client does not read answers the same for every
  reason: it is unknown, it is not allowed, or it belongs to another client. So
  does a file.
- Each `messages`, and each `send` that looks for newer messages, writes the
  log line of [a lookup](#lookups), or a line of the same form that starts
  with `lookup after a position`. A `send` that is queued writes it too, and a
  repeated one does not.

### Position

`position` is the `seq` up to which the agent has read without a gap. It is the
`after` of the next `messages` and of `send`.

- Without `after`, `messages` returns the newest messages that pass the filters.
  `more` says that older ones were left out. With `after`, it returns the first
  messages with a higher `seq`, and `more` says that later ones were left out.
- `limit` is 50 without the argument, and at most 200.
- `position` stops before the first message that came after the earliest one on
  the page and is not on it. A message that `q`, `since` or `until` left out is
  such a message. So is an old one that arrived late and that `limit` cut off.
  The next `messages` with that `after` can return a message a second time, and
  it leaves none out.
- `after` goes with `chat` and `limit` only. With a filter, `position` could stop
  at the same message for ever, and `since` finds new messages for a search.
- An `after` that is higher than any `seq` of the client is refused.

### Sending over MCP

`send` puts its text in the outbox when no message came to the chat after
`after`. The check and the new item are one transaction, so no message is stored
between them. Otherwise it sends nothing and answers with `isError`, `state`
`not_sent`, `reason` `newer_messages`, the first 50 of the newer messages, and
their `position` for the next call.

Every message that the client is served counts as newer, except its own answers:

- The owner of the phone may have answered by hand, and the agent has to see it
  before it answers too. The same holds for a text that the operator or another
  client sent.
- `chat.sms` reads each sent SMS back from the phone. One that the phone sent
  counts as the client's own when its text is that of an item that the client
  sent after `after`. An agent can therefore send several SMS in a row with the
  same `after`.
- A message of a sender that a restricted chat does not allow counts for nothing,
  because the client is not served it.

The chat, the text and `after` make the item's `client_key`. A second call with
the same three returns the item in its present state and sends nothing. It does
so also after a newer message came or the chat was taken away.

`position` does not move when an answer leaves. An agent that lost the answer to
its `send` and reads the chat again therefore gets the same `position`, and the
same text is still the same item. With `chat.notification`, no message shows what
the agent sent, and only `sent` tells it. `position` moves past an item that failed, so an agent
can send a failed text again after it called `messages`.

## Store

The store is SQLite at `<state dir>/state.db`, with `PRAGMA user_version = 14`.
A store at version 0 is created at version 14. One at version 9 gains the
`seq` of its outbox when it opens, and one at version 10 moves the reply
target of each chat into `notification_targets`. One at version 11 gains
the indexes of its messages by time and `messages_text`, which the upgrade
fills from the messages that the store holds. One at version 12 gives each
file an `id` of its own. A file from before has the `seq` of its message as its
`id`, because clients fetched it by that number, and a later file gets a higher
one. One at version 13 has one client for each chat, which becomes a reader of
the chat and the client that answers in it, and reads from the same message on.
A chat that was denied at version 13 keeps its client too, because that version
kept it. `chats allow` names such a client when it opens the chat.
A store at any other version is refused. A lock file beside it keeps a
second `serve` or a `reset` out.

`account reset` empties everything that belongs to the account: the messages, the
chats with their aliases, senders and clients, the allowlist, the outbox and the
files. It prints the IDs of the chats that were allowed. The count of `seq` and of
item IDs goes on, so a number that a client still holds never names something new.

The service writes a file as `<hash>.partial`, syncs it, and renames it before it
stores the message. At its start it removes every file that no message names, so a
crash leaves no half file and no message whose file is still to come.

| Table | Holds |
| --- | --- |
| `store` | The generation, which `account reset` changes |
| `account` | The account ID and whether another one was seen |
| `chats` | Each chat's name, kind, and alias |
| `messages` | Each message by `seq` |
| `messages_text` | The text of each message, as an FTS5 table with the trigram tokenizer that triggers keep in step with `messages` |
| `files` | Each file of a message by its `id`: its name, and a kept hash or the reason it is not kept |
| `allowlist`, `allowed_senders` | Allowed chats and senders, with the `seq` from which they are served |
| `clients` | The clients that `serve` declared at its last start, and whether each may send |
| `chat_clients` | One row for each reader of a chat: the `seq` after which it reads, and whether it is the client that answers. A unique index allows one that answers for each chat |
| `outbox` | Each reply, its client or `@cli` for the operator, key, state, and expiry |

`chat.notification` adds its own tables:

| Table | Holds |
| --- | --- |
| `cursor` | The last notification `seq` of the owner's session that is stored |
| `notification_targets` | The notification whose reply action answers each chat |
| `sendable` | A view of the chats in `notification_targets` |

`chat.sms` adds its own:

| Table | Holds |
| --- | --- |
| `sms_cursor` | The last `sms` and `mms` ID that is stored |
| `sendable` | A view of the chat IDs in `chats`, `chat_clients` and `outbox` that are one number |
