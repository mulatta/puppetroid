# The chat core

`puppetroid.adapter.chat` is the part of an adapter that does not
depend on the app, for an app that posts conversation notifications. A
conversation notification uses `MessagingStyle` and is tied to a conversation
shortcut. It carries the recent messages of one chat and a reply action whose
`RemoteInput` takes text. The core ships in the `puppetroid-adapter` package
beside `puppetroid.adapter`. An adapter gives it an `App` and gets a service,
an HTTP API for its clients, a store, and a CLI.

The core reads each message from the notification that the owner forwards when
it arrives, and it answers through that notification's reply action. It never
uses the screen. Sending through an app's share intent is a different path,
[C6](contract-plan.md#c6-files-and-shares), and the core does not use it.

```text
client --HTTP--> adapter (App + core) --owner.sock--> owner --USB--> phone
```

## What an app supplies

```python
App(name, title, parse, kind, truncated)
```

| Field | Is |
| --- | --- |
| `name` | The adapter's name. The CLI is `puppetroid-<name>`, its default state directory is `/var/lib/puppetroid-<name>`, and it says `hello` to the owner under this name unless `serve --adapter` names another |
| `title` | The app's name for people. The CLI's help and the finding of a changed account use it |
| `parse` | Turns a `posted` event into a `Parsed` or a `ParseFailure`. An event that holds no message, such as a summary, is an empty `Parsed` |
| `kind` | Names the kind of a message from its text, such as `text` or a kind of picture that the app posts as a fixed phrase. The API sends it as `message_kind` |
| `truncated` | Tells whether the app cut a message's text. The API sends it as `truncated` |

`Parsed` holds the messages of one notification in the order in which they
are stored, the reply target, the entries that the parser left out by reason,
and the files that the entries offer, by message ID. Each `Message` carries a
chat ID, an account ID or none, a message ID, a sender, a sender key or none,
the text, the time in milliseconds, whether the chat is a group, and the
chat's name. IDs are strings.

`puppetroid.adapter.chat.notification` reads the parts of a `posted` event that
puppetroid defines and the app does not: `reply_target` finds the action that
takes free-form text, and `offered_file` reads the `media` of an entry. The
app's parser decides which fields name the chat, the account, and the
message.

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
  chat = {
    enable = true;
    listen = "127.0.0.1:7441";
    clients.first.tokenHash = "sha256:<hex>";
  };
};
```

The module makes the user `puppetroid-example`, the service
`puppetroid-example` with the state directory `/var/lib/puppetroid-example`,
and the command `puppetroid-example` that runs the CLI as that user. An
adapter's own NixOS module, when it has one, only sets `package` and
`requires` and leaves the rest to the host. See
[Adapter options](design.md#adapter-options).

## The service

`puppetroid-<name> serve` runs three things in one process. The service
connects to the owner, waits for the device, subscribes to notifications,
and stores each `posted` event before it acknowledges it. A thread sends the
outbox through the owner's `notifications.reply`. The API serves the clients.

- A message is stored once per `(chat ID, message ID)`, and a store `seq`
  numbers the stored messages.
- The first account ID that a notification carries is the store's account.
  A notification with another one stops storing and sending, and the service
  reports it with `health.report` until `account reset`.
- A notification that cannot be read, entries that were left out, and events
  that the owner dropped are counted and reported with `health.report`
  without their text or IDs.
- A `removed` event for the notification that a chat's replies go through
  takes that reply target away, so replies to the chat wait with
  `no_reply_target` until its next notification instead of going to a
  notification that the phone no longer shows. A removal while the owner link
  is down is not seen, and replies then still go to the old notification.
- A file that an entry offers is read from the owner only for an allowed chat
  and sender, only when it is a picture within `--max-file-bytes`, and kept
  by its SHA-256 under `files` in the state directory. Over
  `--max-total-bytes` the oldest files go and their messages say `evicted`.

## Chats, senders, aliases, and clients

The `chats` command on the host decides what the API serves.

| Command | Does |
| --- | --- |
| `chats list` | Prints each chat's ID, state, kind, alias, client, and name |
| `chats allow <chat>` | Serves the chat from now on |
| `chats allow <chat> --sender <key>` | Restricts the chat to chosen senders, named by the start of their sender key |
| `chats allow <chat> --everyone` | Opens a restricted chat to every sender again |
| `chats deny <chat> [--sender <key>]` | Takes the chat, or one allowed sender, away |
| `chats senders <chat>` | Prints who wrote in the chat |
| `chats alias <chat> <alias>` | Gives the chat a name that the API takes in place of its ID |
| `chats client <chat> <client>` | Gives the chat to one client of the API |
| `account reset` | Empties the store and the files while the service is stopped |

A client is served a message when the chat is allowed, the chat is the
client's, the message arrived after both, and a restricted chat allows its
sender. Nothing from before a chat was allowed, restricted to a sender, or
given to a client is ever served.

## API

Every request but `GET /healthz` carries `Authorization: Bearer <token>`. The
service hashes the token with SHA-256 and compares it with each client's hash
from `serve --client <name>=sha256:<hex>`.

| Request | Does |
| --- | --- |
| `GET /v1/events?after=<seq>` or with `Last-Event-ID: <seq>` | Streams the client's messages and the state changes of its items with a higher `seq` as server-sent events and stays open |
| `POST /v1/messages` with `chat_id`, `text`, `client_key` | Queues a reply and returns the item. `chat_id` is a chat ID or an alias |
| `GET /v1/messages/<id>` | Returns an item of the client |
| `GET /v1/files/<id>` | Returns the kept file of the message with that `seq` |
| `GET /v1/chats` | Lists the client's allowed chats |
| `GET /v1/chats/<id>` | Returns one of them, by chat ID or alias |
| `GET /v1/health` | Returns the state of the service and the client's part of the store and the outbox |
| `GET /healthz` | Answers 200 while the owner link is up and the account is not stopped, and 503 otherwise |

The stream has two kinds of event, named by `event:`. A `message` event
carries a message:

```text
event: message
id: 12
data: {"seq": 12, "chat_id": "2002", "chat_alias": null, "chat_name": "…", "chat_kind": "direct", "message_id": "3001", "sender": "…", "sender_key": null, "text": "…", "message_kind": "text", "truncated": false, "time_ms": 0, "file": null}
```

`file` is null, `{"state": "ready", "id", "mime", "size"}`, or
`{"state": "failed", "reason", "mime", "size"}`.

An `item` event carries an outbox item of the client after its state
changed. Like `GET /v1/messages/<id>`, it reaches only the item's client:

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
next stream that wakes, which an open stream does at least every 15
seconds. `message` is
the default event of server-sent events, so a browser's `onmessage` still
gets only messages.

A stream starts after the `seq` in the `Last-Event-ID` header when the request
carries one, and after `after` otherwise. The header wins over `after`
because a browser's `EventSource` reconnects to the URL that it first
opened, with its first `after`, and puts the `id` of the last event it read
in the header. A value that is not a `seq`, in either place, is refused with
`invalid_request`.

The response carries `Store-Generation`. A client keeps it beside its `seq`
and starts again at `after=0` when it changes.

An outbox item is `{"id", "chat_id", "client_key", "state", "reason"}`. Its
state is `queued`, `sending`, `executed`, `failed`, or `unknown`. `unknown`
means the reply was written to the owner and no outcome came back, so it may
have reached the phone. A reply that the service could not write, because
the owner connection had already ended, goes back to `queued` with
`not_connected` and leaves again later. A reply that the owner did not send
because the companion restarted, `session_ended`, goes back to `queued` too,
and it waits with the other replies of that session for its chat's next
notification. A repeated
`client_key` with the same chat and text returns the existing item, and an
alias counts as its chat's ID. The same `client_key` with another chat or
text is refused with `idempotency_conflict`, so a client never takes the
old item for its new text. An item that waits longer than
`--reply-lifetime` fails as `expired`, and one for a chat without a reply
target says `no_reply_target`. At most 10 replies leave per minute.

An item stays its client's after the client loses its chat. When a chat is
denied, loses its last allowed sender, or goes to another client or to none,
the queued replies of the client that loses it fail as `chat_not_allowed` in
the same change. A reply that was already leaving keeps its outcome. The
client still reads each of its items, through `GET /v1/messages/<id>` and
the stream, because an item holds what the client sent and nothing that
arrived in the chat. A chat that comes back does not send a failed reply.

A chat that is not allowed, not the client's, or of another client looks like
a chat that does not exist. Errors are a status and `{"error": …}`:
`invalid_request` (400), `unauthorized` (401), `chat_not_allowed` (403),
`not_found` (404), `method_not_allowed` (405), `idempotency_conflict` (409),
`too_large` (413), and `unavailable` (503).

## Store

The store is SQLite at `<state dir>/state.db`, with `PRAGMA user_version = 11`.
A store at version 0 is created at version 11. One at version 9 gains the
`seq` of its outbox when it opens, and one at version 10 moves the reply
target of each chat into `notification_targets`. A store at any other
version is refused. A lock file beside it keeps a second `serve` or a `reset` out.

| Table | Holds |
| --- | --- |
| `store` | The generation, which `account reset` changes |
| `account` | The account ID and whether another one was seen |
| `chats` | Each chat's name, kind, and alias |
| `notification_targets` | The notification whose reply action answers each chat |
| `messages` | Each message by `seq` |
| `files` | Each message's file: a kept hash or the reason it is not kept |
| `allowlist`, `allowed_senders` | Allowed chats and senders, with the `seq` from which they are served |
| `clients`, `chat_clients` | The clients that `serve` declared, and each chat's client with its `seq` |
| `outbox` | Each reply, its client, key, state, and expiry |
| `cursor` | The last notification `seq` of the owner's session that is stored |
