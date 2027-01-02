# Run a chat service

A chat adapter stores the messages of one app and serves them to clients.
You declare the adapter on the host, and you decide on the host which chats
each client gets. [The chat core](../design/chat.md) describes how the
service works. A client reads [the chat API](../reference/chat-api.md), and an
agent [the chat tools](../reference/chat-mcp.md).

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
      send = "listed";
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
[Adapter options](../design/adapters.md#adapter-options) and
[the options reference](../reference/options.md).

## Setting how many messages the service sends

By default the service has no limit on the messages that it sends in a
minute. The phone takes one message at a time, so the pace is what the phone
and the app take. The service knows no limit of an app, and so none of
KakaoTalk. To slow the service for an account, set a number with
`chat.sendsPerMinute`:

```nix
puppetroid.adapters.example.chat.sendsPerMinute = 20;
```

- With a number, the service sends at most that many messages within any 60
  seconds. One count covers all chats and all clients, and the operator's
  [`send`](#reading-and-sending-on-the-host) counts too.
- The number is from 1 to 60000, in the option and in
  `serve --sends-per-minute`. The service keeps the time of a send in whole
  milliseconds, and 60000 a minute is one send per millisecond, which is
  more than a phone sends.
- A message that waits longer than its lifetime is not sent and fails with
  the reason `expired`. `chat.replyLifetime` sets the lifetime of a client's
  reply, and its default is 600 seconds. A message of the operator's `send`
  always has 600 seconds, whatever the option says.
- With a limit of N messages a minute, the service sends at most N in any
  60 seconds. So of the messages that expire at the same moment, at most N
  leave for each minute of their lifetime that has begun, possibly fewer when the
  minute before was already used, and the rest expire. With the lifetime of
  600 seconds, that is at most 100 messages at 10 a minute and 300 at 30.
  Without a limit, the service holds no message back for its pace.
- Among the messages that can leave, the service sends the oldest first. A
  message can leave when its chat can take a send, which a chat without a
  reply target cannot, and no earlier message waits for the same chat. A
  message that cannot leave does not hold back a message of another chat, so
  a later message can leave before an earlier one. When
  every message can leave and all expire at the same moment, the last
  messages of a backlog that is larger than the limit lets through expire.
- A client can store a long reply as several messages in one request. Each
  of them counts toward the limit. A later one leaves only after the one
  before it, and its lifetime starts when that one is sent, so a reply can
  hold more messages than leave within one lifetime. When one of them fails
  or expires, the later ones of that reply that still wait fail with the
  reason `predecessor_not_executed`. So the service sends the messages of a reply in
  their order, and after one that fails it sends no later one of that reply.
  The service knows that the phone's app took a message. It does not know
  that the other person received it.
- A new number applies when the service starts again, also to the messages
  that wait. The sends of the minute before the restart still count.

## Chats, aliases, and clients

The `chats` command on the host decides what the API serves. From another machine, a client
with [`services`](../reference/options.md) runs it as `puppetroid admin <name> chats list`.

| Command | Does |
| --- | --- |
| `chats list` | Prints each chat's ID, state, kind, alias, the client that answers in it, its other clients, the clients that `chats deny --client` closed it to, and its name. Several clients are joined by commas |
| `chats allow <chat>` | Serves the chat from now on to the clients that it has. A chat ID is a number, which may start with `+`, or several joined by commas |
| `chats allow <chat> --send <client>` | Also lets this client read the chat and answer in it. The client that answered before stays a reader |
| `chats allow <chat> --read <client>` | Also lets this client read the chat and not answer in it, even when it answered before. `--read` can be given several times, and beside `--send` |
| `chats allow <chat> --alias <alias>` | Also gives the chat this alias, as `chats alias` does |
| `chats deny <chat>` | Takes the chat away from every client, and forgets its clients |
| `chats deny <chat> --client <client>` | Takes the chat away from this client. The others keep it |
| `chats senders <chat>` | Prints who wrote in the chat |
| `chats alias <chat> <alias>` | Gives the chat a name that the API takes in place of its ID |
| `chats alias <chat> --clear` | Takes the alias away from the chat |
| `messages [--chat <chat>] [--sender <key>] [--since <time>] [--until <time>] [-q <text>] [--limit <n>] [--json]` | Prints the newest messages that pass the filters |
| `watch [--chat <chat>] [--sender <key>] [--json]` | Prints each message as the store takes it, until interrupted |
| `send --chat <chat> [<text>]` | Queues a text for the chat in the outbox and prints the item's ID and state. Without `<text>`, standard input is the text |
| `outbox show <item>` | Prints an outbox item's ID, chat, client, state, reason, and text, such as the item that an audit record's `ref` names. The text of a file is empty, and the file's name follows it |
| `account reset` | Empties the store and the files while the service is stopped |

Any number of clients may read a chat, and at most one of them answers in it.
The one that answers is always a reader too. A reader with `send = "any"` on the
host [sends to the chat beside it](../design/chat.md#two-clients-that-send-to-one-chat).

A client is served a message when the chat is allowed, the client is a reader
of the chat, and the message arrived after both. Nothing from before a chat was
allowed or given to a client is ever served. A client with
[`read = "any"`](#a-client-that-reads-every-chat) also reads the chats that
nobody allowed. A lookup, the stream and a file follow
this one rule, so giving a chat to a client does not open the chat's earlier
messages to it.

- The host states with `send` of each client where it may send, and passes it to
  `serve` as `--send <client>=<value>`:

  | `send` | The client sends to |
  | --- | --- |
  | `"none"` | No chat. It can be a reader of any chat and is refused by `chats allow --send` |
  | `"listed"` | Each chat in which `chats allow --send` lets it answer |
  | `"any"` | Every chat that it reads, whichever client answers there |

- When the host sets `send = "none"` for a client that answers in a chat, the
  service starts, says so in its log, and fails the client's queued replies.
  No client answers in the chat then. The chat keeps the client as the one that
  answers, so it answers again when the host gives `send` back.
- Give `"any"` to the client of a person's own commands, and `"listed"` to a bot:

  ```nix
  puppetroid.adapters.example.chat.clients.laptop = {
    tokenHash = "sha256:<hex>";
    send = "any";
  };
  ```

  Then `chats allow <chat> --read laptop` lets it read the chat and send to it.
- A client keeps the message from which it reads for as long as it is a
  reader of the chat. `--send` and `--read` for a client that already
  reads the chat change only whether it answers.
- A client that is taken off a chat gets nothing of it from then on, neither
  new messages nor the ones that it was served before. When the chat is given
  to it again, it reads from that moment on.
- `--read` for the client that answers leaves the chat without a client
  that answers, until `--send` names one.
- `chats deny <chat>` forgets the clients of the chat. `chats allow` after it
  serves the chat to nobody until the command names a client. A store from an
  earlier version can hold a closed chat that kept its clients, and
  `chats allow` names the ones that get it back.
- `chats allow` with several options changes the chat in one transaction, so no
  client is ever served it, or answers in it, half way.
- `chats allow` changes nothing when it refuses a client or the alias.

The rules live in the store and not in the host's configuration. A chat's ID can
be a phone number, a configuration can be public, and for most apps an ID is known
only after the first message. A chat also closes at once and not at the next deploy.

### A client that reads every chat

A client with `read = "any"` on the host reads each chat that `chats deny` did
not close. The first message of a new chat reaches it, and no command is needed:

```nix
puppetroid.adapters.example.chat.clients.laptop = {
  tokenHash = "sha256:<hex>";
  read = "any";
  send = "any";
};
```

- **It reads everything that arrives**, such as codes to sign in, messages of a
  bank, and what a stranger writes to make an agent do something.
- It is served nothing that the service stored before it first started with `any`
  for this client. A new store of the SMS adapter first takes all the messages
  that the phone kept, so on a new store the client is served those too.
  When the host takes `any` back, it keeps only the chats that `chats allow`
  gave it. When the host gives `any` again, it reads from that start on.
- `chats deny <chat>` closes the chat to it too, and
  `chats deny <chat> --client <client>` closes it to this client alone, also
  after the chat is allowed again. `chats allow <chat> --read <client>` opens it.
  Both can name a chat that has no message yet. The command then says so, and
  `chats list` prints the chat, so a wrong number shows.
- What arrived while a chat was denied is not served later.
- The other clients read none of these chats.
- With `send = "any"` it sends to each of these chats too. A chat that has no
  message yet needs `chats allow <chat> --read <client>` first.
- `chats list` names the client among the readers of each chat.
- After an upgrade from a version that kept no denials, deny the chats again that
  were denied before.

### What a chat serves

An allowed chat is served with every message in it, whoever wrote it. In a group
an answer needs what the others said, so the service does not choose among the
senders. A program that answers only some people decides that itself, by the
`sender_key` of each message. The key counts for one chat, and it is null for a
sender that the app gives none.

`chats list` prints one of three states for each chat:

| State | Means |
| --- | --- |
| `unlisted` | Nobody decided on the chat. Only a client with `read = "any"` reads it |
| `allowed` | The clients of the chat read it |
| `denied` | `chats deny` closed the chat. No client reads it |

A token is the whole identity of a client. The clients of one service still share
three things: the account of the app,
[the sends of a minute](#setting-how-many-messages-the-service-sends) when
the host limits them, and the bytes of the kept files. `seq` and the IDs of the items count for the
whole store, so a client sees gaps in both.

The rule binds clients only. `messages` and `watch` read every chat and all
its history, and `send` reaches a chat that has no client and is not
allowed. The allowlist bounds what a client may see, and the operator owns
the phone.

## Updating the service and its clients

Update the service before the programs that send through it.

- The client's command `puppetroid NAME send` names the store in each request,
  and a service from before that check takes the request for whichever store it
  has. The command also reads the store before each request and stops when it
  changed, so an older service gets no text a second time either. Only the
  newer service refuses a request whose store was replaced between that read
  and the request.
- The MCP tool `send` is called in another way than before. It needs `store`,
  which `messages` returns beside `position`, and it takes the chat by the
  `chat_id` that `messages` returns in `chat`, and no alias. The tools have no
  version. An agent that lists the tools when it starts gets the new call from
  the list. A program that calls `send` with fixed arguments is refused with a
  sentence that names what to change, and sends nothing until then.
- The [Hermes plugin](../../hermes/README.md) hands a reply over with
  `POST /v1/replies` and names the store in the request. A service from before
  that route refuses each reply.

## Reading and sending on the host

`messages` prints one line for each message: the time, the chat ID, the
sender's name and the text, with tabs between them and the newest message
last.

```sh
puppetroid-sms messages --chat +821000000001 --since 2026-12-01 -q 택배
```

- `--chat` takes a chat ID or an alias.
- `--sender` takes the start of a sender key, as `chats senders` prints it. It must name one sender of `--chat`, or one sender of the store
  without `--chat`.
- `--since` and `--until` take a date, or a date and a time, such as
  `2026-12-01` or `2026-12-01T09:00`. The time is in the machine's time zone
  unless the value names one. `--since` is the first time that is printed,
  and `--until` is the first one that is left out.
- `-q` finds a text as [`q` of a lookup](../design/chat.md#lookups) does.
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
client's reply: after the operator's earlier items for the chat, within
[the sends of a minute](#setting-how-many-messages-the-service-sends) when
the host limits them, and with the `ref` `outbox:<id>` in the owner's
[audit record](../design/audit.md#the-audit).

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
- A send needs the [claim](../design/owner.md#the-socket) of the adapter. The service sends
  the operator's item on its own connection, so the owner sees the adapter as the
  peer. Through an adapter that only reads the channel, the item ends as `failed`
  with `refused`.

An operator who reaches the CLI through
[the CLI socket](../design/adapters.md#adapter-options) gets a command's output when the
command ends, and the command reads no standard input there. `watch`
refuses to run through the socket, and `send` takes its text as an argument.
Root and the adapter's user have neither limit.
