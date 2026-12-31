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
SMS, no library imports anything from the core, one channel
imports nothing of the other, and no other module of `puppetroid.adapter`
imports the adapter of an app. A test fails when any does.

`chat.notification` is the channel for an app that posts conversation
notifications. A conversation notification uses `MessagingStyle` and is tied
to a conversation shortcut. It carries the recent messages of one chat and a
reply action whose `RemoteInput` takes text. The channel reads each message
from the notification that the owner forwards when it arrives, and it
answers through that notification's reply action. It sends a text without the
screen. It sends a file only for [an app that takes files](#an-app-that-takes-files),
through [Android's share](share.md), and has the screen from just before the share
until the app has the file and shows it.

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

### An app that takes files

An adapter's entry point is one line. The one of an app that takes files gives
`main` the `sharing` of its `App` too:

```python
WITH_FILES = APP.sharing(refuses, SHOWN)

def main(argv=None):
    return puppetroid.adapter.chat.cli.main(APP, argv, WITH_FILES)
```

`refuses` tells from a file's name whether the app never takes such a file. `SHOWN`
holds the nodes that the app shows in a conversation for a file that the phone just
sent, each as one step of a selector. An adapter that gives `main` its `App` alone takes
no files. `puppetroid-kakaotalk` can take files, and `puppetroid-sms` cannot.

The host turns files on, and gives the adapter a grant of the name `share` for the app,
which needs neither `tap` nor `text`:

```nix
puppetroid.adapters.messenger = {
  grants.share.app = "com.example.messenger";
  chat.sendFiles = true;
};
```

Without `chat.sendFiles` the adapter has no channel for files and refuses each
one with `no_files`. The module of an app that this repository knows sets the grant
together with the option.

The rest is the same for every app. The channel finds the MIME type by the name,
the package by the grant, and the conversation by the `shortcut_id` of the chat's
newest notification that has one. A chat without any holds its files back with
`no_share_target`.

### How the channel knows that a file was sent

`executed` needs two facts, and each covers what the other cannot say:

1. The app has read the file to its end, as
   [`files.fetched`](share.md#when-the-app-has-the-file) says. That is a fact of Android
   about this file of this share.
2. After that, one of the adapter's nodes is on the screen.

Prototypes on the Android 14 emulator compared the ways, with an app that
behaves in each of these manners and shows an older file of the same name:

| The app | Read to its end | Name on the screen | Screen compared before and after | Both facts |
| --- | --- | --- | --- | --- |
| Sends at once, or after some seconds | Yes | Yes | New | `executed` |
| Sends, and shows the file before it reads it | Yes | Yes | Nothing new | `executed` |
| Sends a picture below others like it | Yes | No | Nothing new | `executed` |
| Reads the file, then asks a person in a dialog | Yes, but not sent | No | New, but not sent | `unknown`, unless a node also matches an older file and the dialog comes late |
| Reads the beginning, or never opens the file | No | Yes, but not sent | Nothing new | `unknown` |
| Reads the file and sends nothing | Yes, but not sent | Yes, but not sent | Nothing new | `unknown`, unless a node also matches an older file |

- The read alone says that the app can send the file. It does not say that it did.
- The name alone takes an older file for the new one, and a picture shows no name.
- A comparison of the screen needs a look at the conversation before the app has the
  file. An app that reads the file before it opens the conversation leaves no moment for
  it.
- Each app shows a file that it sent in its own way, so the nodes belong to the adapter
  of the app. When an update of the app changes them, files are told as `unknown` until
  the adapter is updated.

The rows of an app that reads the file and does not send it are the limit of the two
facts. An adapter names a node that the app does not
show for an older file, when there is one.

## The service

`puppetroid-<name> serve` runs three things in one process. The service
reads what its channel receives and stores it. Two tasks send what the outbox
holds through the channel, one the texts and one the files, so a file on its way
holds up no text of another chat. The API serves the clients. With `chat.notification`,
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
- A `removed` event changes nothing. An app may remove a chat's
  notification when it takes a reply, and the reply action can still run after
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
    async def send(
        self, store: Store, chat_id: str, text: str, ref: str
    ) -> SendResult: ...
```

`receive` yields what the channel heard, one value at a time:

| Value | The core |
| --- | --- |
| `Connected` | Marks the owner link up |
| `Ready` | Marks the device ready and reports its findings with `report`, before the channel subscribes |
| `Open(lost)` | Starts the task that sends texts, until the channel sets `lost`, and the one that sends files, for a channel that carries them |
| `Batch(parsed, write, read)` | Reads the offered files through `read`, then stores `parsed` and runs `write`, the channel's own rows such as its cursor, in one transaction. A message of another account writes neither. When `read` raises `ConnectionError`, the core stores neither this batch nor a later one until the next `Connected` |
| `Lost(count)` | Counts messages that the channel's source lost |
| `Disconnected` | Stops the tasks that send, waits for the outcome of an item that is `sending`, and marks the owner link down |

After it stored a `Batch` or `Lost`, the core calls `committed`,
and `chat.notification` acknowledges its cursor to the owner there.

The core gives `send` the `ref` `outbox:<id>` of the outbox item, and the
channel passes it to the owner with the op that sends, so the owner's
[audit record](audit.md#the-audit) of the reply names the item.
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

A channel that carries files is a `FileChannel`, which has one function more:

```python
class FileChannel(Channel, Protocol):
    async def send_file(
        self, store: Store, chat_id: str, name: str, body: BinaryIO, ref: str, claim: Claim
    ) -> SendResult | Unclaimed | None: ...
```

It does everything that a person cannot see yet, such as the upload and the start of
the server that reads the screen, then calls
`claim()`, and goes on only when that returns true. `claim()` checks in one
transaction that the file may still leave, and writes `sending`. When it returns
false, the function returns `None`.

An outcome after the claim is one of `send`. An outcome before it is `Unclaimed`, a
type of its own, because nothing was shared then and the only question is whether the
item goes again:

| Result before the claim | Item |
| --- | --- |
| `Waits(reason)` | `queued` with the reason, tried again later |
| `Ends(reason)` | `failed` with the reason, unless the item ended meanwhile for another one |

The core keeps the claim, and it does not take a channel's word against it. A
`Waits` or an `Ends` after the claim makes the item `unknown`, as `None` does. An
exception becomes a `Waits` before the claim and `unknown` after it, so a channel lets
one pass. It returns `Retry` after the claim only when the owner or the phone said that
nothing was shared. `chat.notification` returns `Ends` for one cause alone: the
owner refused the lease with [`screen_in_use`](screen.md#a-lease-that-does-not-wait).

A channel gives `Failed` with `refused` when the owner refuses the request,
with `too_long` when the request does not fit on a line of the socket, and
otherwise with the reason of the owner, except the reasons above that queue
the reply again.

A `Schema` holds the channel's tables for a new store, its part of each
store upgrade, and the reason that a queued reply shows while its chat
cannot take one. The channel's tables define the view `sendable`, with a row for
each chat that can take a `text` now and one for each that can take a `file`. The
outbox sends only to those. The API's `can_reply` is whether a chat can take a
text and the client may send to it.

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
on it, in a package of the same name. Its [API](#api) is the one of every chat
adapter, and so is [its CLI](../guide/chat-service.md).

| Thing | Is |
| --- | --- |
| Chat ID | The other party's number in E.164, such as `+821000000001`. A number written without its country code, `010-0000-0001`, is national when it starts with a single `0`. The channel puts the value of the option `sms.country`, such as `+82`, in place of the `0`, when it is one of the [102 calling codes](../guide/call-service.md#numbers) whose numbers drop the `0`. With any other code, such as `+39`, without that option, and for a number that starts with no `0` or with `00`, the ID is the number's digits as written, such as a short code. An address that is no number stays as it is written |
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

A part of a chat that no client reads is not read. An MMS that an earlier
version stored keeps the failed entries that it had, and its parts are not
read again.

The store's `thread_id` names no chat, because Android changes it when a
thread is deleted and has none before a first message. A national number
and its E.164 form, as one row from the network and one typed on the
phone, are the same chat when the channel puts `sms.country` in place of the
`0`. Otherwise they are two chats.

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
[SMS ops](messages.md#sms-ops), and an SMS that arrives meanwhile is stored before
it. A row that has no address after 30 seconds is counted as `no_chat_id`.

A chat of one number can take a client's reply as soon as it is allowed with
that client, also before the number ever wrote:

```sh
puppetroid-sms chats allow +821000000009 --send first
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
      send = "listed";
    };
  };
};
```

`nixosModules.sms` sets `package` and the claim `sms`, which implies
`requires.sms`. `sms.country` becomes the variable `PUPPETROID_SMS_NATIONAL` of
the service. It reaches only `serve`, the one command that reads numbers from the
phone. The CLI takes a chat ID as `chats list` prints it. A change of the country
gives the later messages of a national number another chat ID.

An earlier version put each `sms.country` in place of the `0`, also `+39`, `+1` or
`+7`. The number that it made can belong to a stranger. With such a country, the
later messages of a national number come in a new chat, whose ID is the number's
digits as written. The old chat keeps its ID, its messages and its clients. Allow
the new chat with `chats allow`, and take the old one away from its clients with
`chats deny`.
A denial stays with the old ID too, so a client that reads any chat gets the new chat
of a number that was denied. Before the upgrade, deny each such number again by its
digits, such as `chats deny 0600000001`, with the same `--client` when the denial has
one. The CLI takes an ID that no chat has yet.

## API

Every request but `GET /healthz` carries `Authorization: Bearer <token>`. The
service hashes the token with SHA-256 and compares it with each client's hash
from `serve --client <name>=sha256:<hex>`.

A token names a client program, not a channel. One program uses one token on
every chat adapter that it reaches, and each of those adapters may declare
the same `tokenHash`. The channels stay apart because each adapter is its
own process with its own user and its own store. What a client sees on an
adapter is set by the operator there, with `chats allow`, and not by the
token.

[The reference of the chat API](../reference/chat-api.md) lists each route
with what it does, the fields of its request, its status, the shape of its
answer with an example, and the errors.

The API has no path that names a client, lists the senders of a chat, or changes
what is allowed. The `chats` command on the host does that.

[`contract/public/chat-api.json`](../../contract/public/chat-api.json) lists each
route with the fields of its request and the shape of its answer, and a test
checks the API against it.

### Lookups

`GET /v1/messages` answers `{"messages": [...], "next": <cursor or null>}`.
Each message is the JSON of a [`message` event](#the-stream).

[The reference](../reference/chat-api.md#get-v1messages) lists the parameters
of the request, with what each keeps and its limits.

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

Through [the CLI socket](adapters.md#adapter-options), the line of `messages`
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
data: {"seq": 14, "id": 5, "chat_id": "2002", "client_key": "…", "state": "executed", "reason": null, "predecessor_id": null}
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
| `chat_not_allowed` | No client read the chat. The file was not read |
| `unsupported_type` | The file is no JPEG, PNG, GIF or WebP, by its declared type or by its first bytes |
| `too_large` | The file is over a limit of the device or over `--max-file-bytes` |
| `unreadable`, `dropped`, `lost`, `expired` | The owner or the companion did not get the bytes, or gave them up. See [Media of a message](messages.md#media-of-a-message) |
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

An outbox item is
`{"id", "chat_id", "client_key", "state", "reason", "predecessor_id"}`. Its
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
a client may send its text again under a new key.

A client that cuts a long reply into pieces stores them with one request,
`POST /v1/replies`, which takes the texts as a list and answers 202 with one
item for each text. The service stores the items in one transaction and in
the order of the list, so the outbox holds every piece of a reply or none. A
text that is not valid refuses the whole list. Each item but the first holds
the `id` of the item before it in `predecessor_id`, and the first one holds
null, as an item of `POST /v1/outbox` does. All items of a reply have its
`client_key`. A repeated `client_key` with the same chat and the same texts
returns the existing items, and with another chat or other texts it is
refused with `idempotency_conflict`. The two routes share their keys. One
text through `POST /v1/outbox` and a list of that one text through
`POST /v1/replies`, with the same `client_key` and the same chat, are the
same item, so the second request is a repeat of the first on either route.

A `client_key` counts in one store. After `account reset`, or when the state
directory was lost, the store knows no key of before, and a request that a
client repeats would send its text a second time. A request to either route
may therefore carry the header `Store-Generation` with the generation that the
client saw. When the store has another one, the request is refused with
`store_replaced` before anything is kept, so the refused request sends
nothing. A client that repeats a request cannot tell any more whether the
first one was sent, so it does not send the text again by itself. A request
without the header is taken by the store that is there.

Three rules keep the service from sending a later piece after an earlier one
that was not executed:

- An item with a predecessor leaves only after the predecessor is `executed`.
- When an item fails, expires or ends as `unknown`, each later item of its
  reply that still waits fails with `predecessor_not_executed` in the same
  transaction. An `unknown` item may have reached the phone or not, so the
  service sends nothing after it.
- The lifetime of the first item counts from the request. An item with a
  predecessor has no deadline until the predecessor was sent, and then one
  lifetime from that send, so a long reply does not expire in its last
  pieces while its first ones leave. The lifetime is the `--reply-lifetime`
  of the service that sends the predecessor.

So a reply ends with every item `executed`, or with its first items
`executed`, then one item that is `failed` or `unknown`, and every later item
`failed`. No item is `executed` after one that is not. A client finds the
last `executed` piece as the predecessor of the first item that is not
`executed`. The rules order what the service sends. They do not say what the
other party received, because `executed` does not say it. A failed reply
holds back no other reply. The next reply to the same chat leaves after it.

The limit of 65536 bytes is for the whole request and not for each text. A
limit for each text would need a second limit for the request, because the
service reads a request into memory before it looks at it. One request holds
21 pieces of 500 Hangul characters when the client escapes them as `\uXXXX`,
and 43 when it sends them as UTF-8. A longer reply is refused with
`too_large` and stores nothing. A client can store it as two replies. They
leave in their order, and the second one does not fail when the first one
does. The number of texts has no limit of its own. The request limit allows
at most 16373 texts of one character, and the service stores that list in
about 0.2 seconds.

Without `--sends-per-minute`, the service counts no sends and holds no item
back for its pace. The owner takes one send at a time, so items leave as fast
as the phone and the app take them. The core knows no limit of any app. An
operator who wants to slow the service sets a number with
[`chat.sendsPerMinute`](../reference/options.md), from 1 to 60000 for the
flag and for the option. The store keeps the time of a send in whole
milliseconds, and 60000 is one send per millisecond.

With a number, at most that many items leave within any 60 seconds. One
count covers all chats and all clients, and an item of the operator's `send`
counts too. The service counts the sends of the last 60 seconds in the store,
so a send from before a restart still counts, and a service that starts with
another number applies it to the items that wait. The lifetime of a client's
item is `--reply-lifetime`, and an item of the operator's `send` always has
600 seconds. With N sends a minute, at most N items leave in any 60
seconds. So of the items that got their deadline at the same moment, at most
N leave for each minute of the lifetime that has begun, possibly fewer when the minute
before was already used, and the rest fail as `expired`. Each item of a
reply counts as one send. Of the items of a reply that wait, only the next
one to leave has a deadline, and it gets that deadline when its predecessor
is sent. So the number does not bound one reply. A reply of more items than
that leaves whole when each item leaves within one lifetime of the send
before it.

Among the items that can leave, the one with the lowest ID leaves first. An
item can leave when its chat can take a send, which a chat without a reply
target cannot, its client may send to the chat or is the operator, and no
earlier item for the same chat is `queued` or `sending`, whichever client queued
it.
The predecessor of an item is such an earlier item, so a piece waits for the
piece before it by the same rule, and it fails with that piece.
An item that cannot leave does not hold back an item of another chat, so a
higher ID can leave before a lower one. When every item can leave and all
expire at the same moment, the last items of a backlog that is larger than
the limit lets through fail as `expired`.
A file that did not reach its chat waits before its next try, and files of other
chats go meanwhile. The file that could go for the longest time goes first: a new one
since the sender of files first saw that it can go, and one that failed since the end of
its wait. A new link to the owner does not change that.
With a limit of sends, a file counts toward it only at its claim, which comes after
the upload. So a text with a higher ID than the file whose turn it is leaves one
send of the limit to it, also while the limit is used up, as long as that file is
`queued`. A file that did not reach its chat gives that send up until its next turn.

The host gives each client one right to send, `none`, `listed` or `any`, with
`serve --send <name>=<right>`. A client with `listed` or `any` queues a reply to
a chat in which it answers, and one with `any` also to
[each other chat that it reads](#two-clients-that-send-to-one-chat). Every other
request of `POST /v1/outbox` and `POST /v1/replies` is refused with
`chat_not_allowed`.

An item stays its client's after the client may no longer answer in its chat.
When a chat is denied, when a client is taken
off it, or when the host gives a client `none`, the client's queued
replies fail as `chat_not_allowed` in the same change. So do those of a client
with `listed`, when it becomes only a reader or another client answers in its
place, and those of a reader, when the host gives it `listed` in place of
`any`. In a reply of several pieces, the first piece that waits fails so,
and each piece behind it fails as `predecessor_not_executed`. A reply that was
already leaving keeps its outcome. The client still reads each of its items,
through `GET /v1/outbox/<id>` and the stream, because an item holds what the
client sent and nothing that arrived in the chat. A chat that comes back does
not send a failed reply. An item of the operator's `send` is bound to no
client and no allowlist, so none of these changes fails it.

### A file

`POST /v1/outbox/files` queues a file. Its body is the bytes of the file, and
`chat_id`, `client_key` and `name` stand in the query. The service writes the body
to its disk a piece at a time, so no process holds the whole file, and answers 202
when it has it. A body that breaks off leaves nothing. A `Store-Generation` counts
as for a text.

The adapter refuses a file before it reads the body:

| Error | When |
| --- | --- |
| `no_files` | The app takes no files, or the host [turned none on](#an-app-that-takes-files). `puppetroid-sms` answers this to each file |
| `too_large` | The file is larger than the device's `share.maxBytes`. The module passes it to `serve` as `--max-sent-file-bytes` |
| `unsupported_type` | The app never takes a file of this name |

A repeated `client_key` with the same chat, name and bytes returns the existing
item. The bytes count by their SHA-256. Texts and files share one set of keys, so a
key that a text has is refused for a file with `idempotency_conflict`.

An item is a text or a file. A file has the states, the lifetime and the right of a
text, and it counts toward the limit of sends as one. It keeps the order of its chat
with the texts, so a text behind a file waits for the end of the file.

A person must not get a file twice, whatever crashes on the way.
[`spec/outbox_file.qnt`](../../spec/outbox_file.qnt) is the model of the way, with
the simpler designs that fail in `spec/outbox_file_test.qnt`. The way of one file is:

1. The bytes are on the disk of the service, and then the item is in the store.
2. The file goes to the phone. That needs no screen, and texts of other chats leave
   meanwhile. The item is `queued`.
3. The channel opens the lease of the screen and looks at it once. That starts the
   server that reads the screen, so the conversation need not stay open for the start.
   A screen that cannot be read leaves the file `queued`. The lease does not wait while
   [another party uses the screen](#a-file-that-finds-the-screen-in-use). The file fails
   then.
4. The claim: one transaction checks again that the item is the first of its chat,
   that its client may send there, and that its lifetime and the limit of sends
   allow it, and writes `sending`.
5. The share. The channel waits for up to 30 seconds until the app
   [has the file and shows it](#how-the-channel-knows-that-a-file-was-sent), and
   leaves the conversation at once.
6. The outcome is written.

| What happened | Item |
| --- | --- |
| Another party used the screen when the file asked for it, or began to while the file waited | `failed` with `screen_in_use`. The app got nothing, and the service does not try again |
| Anything else went wrong before the claim: the upload broke, the service crashed, the owner was away | `queued`. The file goes again from step 2, after the wait of the service's other retries |
| The owner refused the share because of its file or the link (`unknown_file`, `incomplete`, `lost`, `not_connected`), or the phone shared nothing for a reason that can pass: `locked`, `asleep` or `lost` | `queued` with the reason. The file goes again from step 2 |
| The phone shared nothing for another reason, such as `no_handler` or `unknown_shortcut` | `failed` with the reason |
| The app read the file to its end, and a node of the adapter shows it | `executed`. The app may still upload it, or fail to |
| Anything else after the claim: a crash, a broken link, a refusal without such a reason, which can come after the share too, an app that asks a person first, a file that the app did not read or show in time | `unknown`, and the service never sends it again |

A share that Android runs after a crash finds no file, because the phone deletes the
file with the connection that put it. A chat that is denied during the upload gets
nothing: the item fails as `chat_not_allowed`, and the claim does not take it.

#### A file that finds the screen in use

An agent may keep the screen for minutes, and a person who sends a file wants to know at
once that it did not go and why. So the lease of a file asks the owner to
[refuse it](screen.md#a-lease-that-does-not-wait) while an agent, another adapter or the
CLI uses the screen. The reason comes from the owner alone. The service never infers it
from a time that ran out or from a text, so an item with `screen_in_use` says two things
for certain: another party used the screen, and the app got nothing of the file.

The item ends like any other. The client learns it from the stream, the texts behind the
file go, and the same `client_key` returns the failed item. A file still waits for a
reconcile run, for the return to `idleScreen` after another file, and for whatever else
[is no use of the screen](screen.md#a-lease-that-does-not-wait).

- **To send the file again takes a new `client_key`.** The item of the old one stays
  `failed`.
- **A large file learns it late.** The upload to the phone comes before the lease, and
  the service checks once, at the lease.
- **A crash between the refusal and its record** leaves the item `queued`. Nobody was
  told an outcome, so the file is tried again.
- **An agent that never rests** keeps files out for as long as it works, because a file
  does not wait for the end of a hold.
- **A person who touches the phone by hand** is not seen. A file without this reason
  says nothing about them.

Two models cover the outbox with files. TLC went through every state of each setting,
and the numbers are the distinct states.

- [`spec/outbox_file.qnt`](../../spec/outbox_file.qnt) has the bodies and the crashes,
  with one sender for texts and one for files that run at once. An app that gets a file
  sends it, asks a person first, who may answer at any time, or never reads it, and an
  older file matches the adapter's nodes. The model checks that no item
  goes twice, that each state is true, that a chat keeps its order, and that a file that
  waits has its body. The owner may refuse the lease of any try. An item that ended as
  `screen_in_use` never leaves again, and the app never gets a file whose client was
  told that. It has two items in one chat (769,458) and in two chats (586,744).
  With nodes that match no older file, the app may also read a file and send nothing
  (900,594). With one item (1,910), each item ends and its body goes.
  `spec/outbox_file_test.qnt` shows which state is false when one of the two facts is
  enough, and when an app keeps a file beside an older one that matches. It also shows
  how the reason becomes false: the service takes silence after the share for a screen
  in use, or tells the client before it stored the outcome.
- [`spec/outbox_lanes.qnt`](../../spec/outbox_lanes.qnt) has the two senders and the
  limit of sends that they share, without bodies and crashes. The link to the owner can
  be lost in a try and between tries. It has at most two files and two texts at once, and
  new ones come when those end, with a limit of one send (7,837) and of two (14,067). It
  checks that no more sends than the limit count at once, that a chat keeps its order,
  and that only a `queued` file holds a send back from a later text. A text that can
  leave gets its claim, also when a file fails each time. So does a file whose tries
  reach the claim at last, also when texts and files keep coming and another file breaks
  its try or its link each time. This assumes that each try ends, that again and again a
  link lasts until the sender of files has looked for its next item, and that a text
  which goes again and again has an outcome at last. It also assumes that again and
  again the sender of texts looks before a file has the turn. A link that lasts is not
  enough for that.

`spec/outbox_lanes_test.qnt` shows how the simpler designs fail: texts take each send, a
file that ended keeps its send, the times of the files are lost at a full limit or with
the link, and a new file goes before each one that failed. The model of the limit leaves
out a restart of the service, which forgets those times.

### Two clients that send to one chat

At most one client answers in a chat. A client with the right `any` also sends
to each chat that it reads, such as a person's command beside a bot
that answers there. The right gives it no chat to read, and the other client
goes on answering. One query, `MAY_SEND` in `store.py`, holds the whole
rule. The refusal of a request on either route, `can_reply`, the next item
that leaves, and the items that fail when a right goes all read it.

The items of a chat leave in the order of their IDs, whichever client queued
them. One request stores the pieces of a reply with IDs that follow each
other, so the pieces of two replies do not mix. The rest follows from two
senders in one chat:

- **The client that answers is not told of the other's reply.** An item
  reaches only its own client. With `chat.notification` no message shows what
  the phone sent. With `chat.sms` it comes back as a message from `me`, like
  one that the phone's owner wrote by hand, and the
  [Hermes plugin](../../hermes/README.md) drops those. The people in the chat
  then see both replies, and the bot knows only its own.
- A reply waits for all earlier items of its chat. Behind a long reply of
  another client it can expire before it left, because the lifetime of a first
  item counts from its request.
- A number of `--sends-per-minute` counts for the phone, so a long reply of
  one client uses it up for the other too.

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
| `outbox.oldest_queued_age_ms` | How long the client's oldest queued item has waited, or null. An item with a predecessor counts from the send of the predecessor, and not at all before it |
| `reported` | The parse failures and the left-out entries by reason, and the dropped messages, since the service started |
| `files` | The number and the bytes of the files kept for messages that the client is served, and the number of files not kept, by reason |

`owner`, `halted`, `store.generation` and `reported` are the same for every client.
The rest counts only what the client is served, so no client can watch another's
chats here.

### Errors

A chat that the client does not read looks like a
chat that does not exist. Errors are a status and `{"error": …}`:
`invalid_request` (400), `unauthorized` (401), `chat_not_allowed` (403),
`not_found` (404), `method_not_allowed` (405), `idempotency_conflict` (409),
`store_replaced` (412), `too_large` (413), `no_files` and `unsupported_type` (415),
and `unavailable` (503).

A body ends where its one `Content-Length` says. A request with a
`Transfer-Encoding`, a second `Content-Length` or a header line that cannot be read
gets `invalid_request`, and the connection closes, so that no part of its body is
read as the next request.

## MCP

`POST /mcp` serves the same chats to an agent as MCP tools. It takes the tokens
of the API, and every chat service has it. The operator opens a chat to an agent
with `chats allow <chat> --read <client>`, or with `--send <client>` to let
it answer.

The protocol is [the one of the MCP adapter](mcp.md#the-mcp-adapter): one JSON
answer for each POST, no session, and the versions 2024-11-05 to 2026-07-28. A
request without a known token gets 401, and one with an `Origin` header gets 403.
[`contract/public/chat-mcp.json`](../../contract/public/chat-mcp.json) lists the
instructions, the tools and the shapes of their answers, and a test checks the
service against it.

[The reference of the chat tools](../reference/chat-mcp.md) lists each tool
with its input schema and its answers.

MCP is for reading on demand. A program that has to react to each message uses the
stream. The endpoint is always on, because it shows a token nothing that the API
does not show it, and an agent there sees chats and nothing of the phone.

- The host's `send` of the client decides the list. A client with `none` is not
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
- `chat.notification` stores no message that the phone sent, so there a reply of another
  client or of the operator stops nothing, and the agent does not see it.
- `chat.sms` reads each sent SMS back from the phone. One that the phone sent
  counts as the client's own when its text is that of an item that the client
  sent after `after`. An agent can therefore send several SMS in a row with the
  same `after`.

The chat, the text and `after` make the item's `client_key`. A second call with
the same three returns the item in its present state and sends nothing. It does
so also after a newer message came or the chat was taken away.

`send` takes the chat by its `chat_id` and refuses an alias. The operator can
move an alias to another chat between two calls, and a repeated call would then
be a new item for that chat. `messages` therefore returns the `chat_id` of the
chat that it read in `chat`, also when the call named the chat by its alias.

A position and a `client_key` count in one store. `messages` therefore names
the store's generation in `store` beside `position`, and `send` takes both.
When the service has another store by then, as after `account reset`, `send`
answers with `isError` and sends nothing, in the transaction that would keep
the item. Without that, a repeated call would send its text a second time,
because the new store knows no item of before. `store` is required, so that
no agent leaves it out. The tools have no version, so a caller that was written
for `send` without `store` is refused with `store is missing` until it is
changed. [Updating the service](../guide/chat-service.md#updating-the-service-and-its-clients)
says what that means for a deploy.

`position` does not move when an answer leaves. An agent that lost the answer to
its `send` and reads the chat again therefore gets the same `position`, and the
same text is still the same item. With `chat.notification`, no message shows what
the agent sent, and only `sent` tells it. `position` moves past an item that failed, so an agent
can send a failed text again after it called `messages`.

## Store

The store is SQLite at `<state dir>/state.db`, with `PRAGMA user_version = 20`.
A store at version 0 is created at version 20. One at version 9 gains the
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
One at version 14 has one outbox item for each `client_key`. Each item becomes
a reply of one piece, with its state, its deadline and the time of its send.
The upgrade writes the table again, because one key now names every item of a
reply, and it keeps the count of the item IDs.
One at version 15 gains the right to send beside the client that answers. One at
version 16 holds the two rights of a client to send as one, `none`, `listed` or
`any`.
One at version 17 can serve only chosen senders of a chat. Such a chat becomes a
denied one, because no client was ever to read the others there. That version
kept no denial, so a chat that was denied in it is `unlisted` from then on. One
at version 18 gains the right to read any chat, which no client has until `serve`
declares it. One at version 19 has only texts in its outbox. The upgrade writes the
table again, because an item is a text or a file from then on, and an item that waits
goes on.
A store at any other version is refused, so an adapter from before version 15
does not open a store that holds a reply of several pieces. A lock file beside it keeps a
second `serve` or a `reset` out.

`account reset` empties everything that belongs to the account: the messages, the
chats with their aliases, senders and clients, the allowlist, the denials, the
outbox and the files. It prints the IDs of the chats that were allowed. A client
that reads any chat reads the ones that were denied before, until they are denied
again. The count of `seq` and of item IDs goes on, so a number that a client still
holds never names something new.

The service writes a file as `<hash>.partial`, syncs it, and renames it before it
stores the message. At its start it removes every file that no message names, so a
crash leaves no half file and no message whose file is still to come.

The bodies of the files in the outbox are in `outgoing`, beside `files`. Before it
serves, the service turns each item that a crash left in `sending` into `unknown`,
and removes every body that no `queued` item names. While it runs, it removes the
body of an item within a second after the item ended.

| Table | Holds |
| --- | --- |
| `store` | The generation, which `account reset` changes |
| `account` | The account ID and whether another one was seen |
| `chats` | Each chat's name, kind, and alias |
| `messages` | Each message by `seq` |
| `messages_text` | The text of each message, as an FTS5 table with the trigram tokenizer that triggers keep in step with `messages` |
| `files` | Each file of a message by its `id`: its name, and a kept hash or the reason it is not kept |
| `allowlist` | Allowed chats, with the `seq` from which each is served |
| `denials` | Chats that `chats deny` closed, for every client (`*`) or for one, with the `seq` at which `chats allow` ended the denial, or null |
| `clients` | The clients that `serve` declared at its last start, where each may send, and for one that reads any chat the `seq` after which it does |
| `chat_clients` | One row for each reader of a chat: the `seq` after which it reads, and whether it is the client that answers. A unique index allows one that answers for each chat |
| `outbox` | Each item of a reply, its client or `@cli` for the operator, key, state, and expiry, and the item before it in its reply. An item has a text, or the name, the SHA-256 and the body of a file. A check of the table refuses both and neither. A unique index allows one first item for each client and key, and one item after each item |

`chat.notification` adds its own tables:

| Table | Holds |
| --- | --- |
| `cursor` | The last notification `seq` of the owner's session that is stored |
| `notification_targets` | The notification whose reply action answers each chat |
| `notification_shortcuts` | The shortcut that names each chat to Android's share |
| `sendable` | A view of the chats in `notification_targets`, which take a `text`, and of those in `notification_shortcuts`, which take a `file` |

`chat.sms` adds its own:

| Table | Holds |
| --- | --- |
| `sms_cursor` | The last `sms` and `mms` ID that is stored |
| `sendable` | A view of the chat IDs in `chats`, `chat_clients` and `outbox` that are one number. Each takes a `text` |
