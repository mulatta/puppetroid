# The owner

`puppetroid-owner serve` is the owner. It runs as one systemd service for the host
and does these things:

- Starts one adb server as its child, on the unix socket
  `/run/puppetroid/adb/adb.sock`, in a directory that only the owner can
  open. No other process connects to adb. The server runs with
  `ADB_LIBUSB=1`. adb's own Linux USB code scans `/dev/bus/usb` once at
  start and then opens each new phone on the kernel's uevent, before udev
  gives the group `puppetroid` access, and never tries that phone again. A
  phone plugged in again was lost until a restart. libusb, built with
  libudev, reports a phone after udev has run its rules. This was checked
  on a real phone unplugged and plugged in while the owner ran.
- Reads `adb track-devices` and matches each serial against the
  `serial-<name>` credentials. A phone whose serial matches no declared device
  gets no run and no lease. The owner only logs how many such phones are
  connected.
  The write turn of a device holds the serial that adb last listed as plugged in, also
  after a new config left the device out. The owner asks the turn whether a phone is
  there, and each adb command finds its phone by the credential. A lease or an op that
  began before such a config may still work on the phone.
- Runs reconcile when a phone connects, when the config changes, and every
  `interval` seconds, and when the CLI asks with `device.reconcile`. For
  each device with `panel = "off"`, it also reads
  the panel every 10 seconds and runs reconcile when the panel is on,
  because the phone turns the panel on again whenever it wakes. A device
  whose last run left the panel on waits for the next scheduled run. A request
  that arrives during a run, a lease or
  [a hold](screen.md#the-hold-of-an-agent) of the same device adds one run after
  it, however many arrive. A config that fails to parse
  on `SIGHUP` leaves the last one in use, and each `status.json` names the
  error until a config parses. A config that gives one serial two names fails
  too, and a device that is renamed needs a restart of the owner, so one phone
  never has two write turns. A serial that is one of adb's selectors, such as
  `model:`, fails as well. On `nixos-rebuild switch`, systemd sends `SIGHUP`
  through `reloadTriggers`, and the owner reads the config again without a
  restart.
- Serves adapters on `/run/puppetroid/owner.sock`, and the helper of an
  [audio link](calls.md#the-audio-of-a-call) on `/run/puppetroid/audio.sock`.
- Serves the persons and agents with a token on
  [the client socket](#the-client-socket), `/run/puppetroid/client.sock`.
- Opens the link to the companion of each connected device with an app that
  declares `notifications`, or that declares `sms` or `calls`, and opens it
  again after it breaks.
- Writes each device's `status.json`.
- Records each request on its socket, each lease, each companion link, each
  reconcile run, and each adb command it runs. See [The audit](audit.md#the-audit).

## The socket

The socket takes one JSON object per line in each direction. A request is
`{"id", "op", "args"}`, and a response is `{"id", "ok", "result"}` or
`{"id", "ok": false, "error"}`. An error that a caller handles by itself also
has `reason`, a fixed code, and `puppetroid.adapter.Refused` carries it.
[`sms.read` and `sms.media`](messages.md#sms-ops) have such codes. A request may also
carry `ref`, a string of 1 to 128 characters that the owner does not read and
copies into the request's [audit record](audit.md#the-audit). A caller
puts there the ID of the item in its own store that the request concerns, such as `outbox:57`. Any other `ref` is an
error. `call` of `puppetroid.adapter` sends it as `ref`, and
[the chat core](chat.md) sends `outbox:<id>` with each reply.
[The call service](call-service.md) sends `client:<name>`, the client of its API that
asked, with `call.answer`, `call.audio` and `call.end`.
[`puppetroid run`](cli.md#run) and `puppetroid-owner run` send `run:<id>`, the id of the
record that holds the script.

A request may also carry `protocol`, the version of the socket's contract
[`contract/public/owner.json`](../../contract/public/owner.json). The CLI sends it
with each request.
A request whose `protocol` is not the owner's gets an error that names both
versions, whatever its op. A CLI request without `protocol` counts as
protocol 1, which the CLIs before the field spoke. The owner speaks 2, so
such a CLI gets that error. An adapter names its version in `hello` instead,
and its later requests need no `protocol`.

The owner reads the peer's uid with `SO_PEERCRED`. It accepts root, its own
user, the users in `operators`, and the `user` of each registered adapter.
The first request of an adapter is `hello` with its
registered name and the protocol version that it speaks. The owner refuses a
name whose `user` is not the peer's, a `hello` without a version, and a
version that it does not know. Root and the owner's user are not an adapter's
user, so they cannot say `hello` either. The connection can then act on that
adapter's device only. A connection without `hello` is the CLI, and only root,
the owner's user, and the operators may open one.

One gate decides who may call an op. At each request the owner works out
which peers of [`contract/public/owner.json`](../../contract/public/owner.json)
the connection is: a
connection before its `hello`, an adapter, an adapter with `notifications`,
with `sms`, with `calls`, or with `screen`, the CLI, or a client with one of
[its rights](#the-client-socket). It answers when the
op's `peers` names one of them. No handler checks the peer again, so the file
is the whole rule, and an op that the file does not list is refused to every
peer. An adapter is `screen` when its `requires` sets `screen`, when it has
[`grants`](adapters.md#adapter-options), or when it has a list of apps, whether
or not its device has a companion. The
lease and the [phone ops](screen.md#phone-ops) list `screen` and the CLI, so an adapter
with neither gets `adapter '<name>' requires no screen`, and nothing reaches
the phone. For an adapter with grants the gate then checks the op and its
arguments against the grant of the lease, see
[The screen of a macro](screen.md#the-screen-of-a-macro). For an adapter with a
list of apps it checks them against the list, see
[The apps of an adapter](screen.md#the-apps-of-an-adapter).

The gate is the function `decide` in
[`access.py`](../../src/puppetroid/adapter/access.py) of the adapter package. It
takes the rules of the file, the peer, the op with its arguments, a lookup of
the posted notifications, and the macro of the connection's lease, and returns
an allowance or a refusal with its error. It does no I/O. The adapter package
ships the file and the function, because its
[fake owner](adapters.md#testing-an-adapter) decides with them too, and no second list of
the rules exists.

Any number of adapters may read a channel, but only the adapter that holds
its claim, in [`claims`](adapters.md#adapter-options), may act on it. The ops that act
carry `claim` in the file: `notifications.reply`, `notifications.act` and
`share.send` need `notifications/<package>`, `sms.send` needs `sms`, and `call.answer`,
`call.dial`, `call.end`, `call.audio` and `call.recording` need `calls`. After the check of the peers, the
gate refuses such an op to an adapter that lacks the claim, with
`adapter '<name>' holds no claim <key>`, and nothing reaches the phone. It
reads the claims at each request, so after a reload that moves a claim the
next op meets the new claims. The CLI is not subject to claims.

The screen is a capability and not a claim. A claim keeps two adapters from
acting on one inbound channel, so that one message does not get two answers. The
screen has no inbound channel, and [the write turn](write-turn.md#the-write-turn) orders its
writes, so several adapters may share it. A claim changes nothing on the phone,
and its rule is the opposite of the merge of `requires`, so it is an option of
its own.

For `share.send` the package is the one that the request names. For a
notification it is the one that the companion posted with
the request's `key` in its `session`. The owner keeps that package for the
500 keys that the companion posted last, for the session of the link that is
up, also after the notification was removed. The companion states the keys that
were not removed at the start of each link, and the owner starts its map from
them, so a reply to a notification that was
acknowledged long ago runs also after the owner restarted. It does not read the
package from the request or from the key. When the key is outside the map, the
link is down, or `session` is not the session of the link that is up, the
owner names no package and sends nothing. The op answers `unknown_key`,
`not_connected`, or `session_ended` to an adapter with the claim and to one
without it.

The owner turns each `user` and each operator into a uid when it reads the
config. A user that the host lacks, an adapter's user that is root or the
owner's own, one that two adapters share, and an operator who is an adapter's
user are config errors. The owner does not read the peer's groups. One table
of uids decides every peer, and a reload that drops an operator ends that
operator's ops at the next request, even when an old login of theirs still
holds the group.

The group `puppetroid-operators` lets an operator open the socket. The
socket's group is `puppetroid-adapters`, so after the owner signals that it is
ready, an `ExecStartPost=` step of the unit adds an ACL entry for
`puppetroid-operators` with `setfacl`. It checks the peer again on every request and every
event, so an adapter whose `user` changed at a reload loses its open
connections' ops at once.

An adapter cannot go around the owner. The adb server's socket and the
companion's socket lie in directories that only the owner's user can open, and
the udev rule gives the phone to the group `puppetroid`, which no adapter
joins.

| Op | What it does |
| --- | --- |
| `device.wait_ready` | Returns when the phone is connected and the adapter's `requires` items have no finding for the current config |
| `notifications.subscribe` | Streams the notifications of the apps with `notifications` in the adapter's `requires`, starting with those that this adapter has not acknowledged |
| `notifications.ack` | Says that the adapter stored every notification up to a number, so the companion can drop them |
| `notifications.reply` | Runs the reply action of one notification with a text. It needs no lease, because it does not touch the screen |
| `notifications.act` | Runs an action of one notification that takes no text, such as marking a chat as read. It needs no lease, and takes [the write turn](write-turn.md#the-write-turn), because an action may open an app. See [An action in the write turn](screen.md#an-action-in-the-write-turn) |
| `notifications.media` | Returns the bytes of a file that a message of one notification carries, a piece at a time. See [Media of a message](messages.md#media-of-a-message) |
| `files.put`, `share.send` | Puts a file on the phone, and shares it to one conversation of an app inside a lease. See [Files and shares](share.md) |
| `sms.read`, `sms.media`, `sms.subscribe`, `sms.send` | Reads the phone's SMS store, reads a part of an MMS a piece at a time, follows the store's new rows, and sends an SMS. They need no lease. See [SMS ops](messages.md#sms-ops) |
| `call.subscribe`, `call.answer`, `call.dial`, `call.end`, `call.audio` | Follows the phone's calls, answers one, places one, ends or declines one, and carries the audio of one. They need no lease. See [Call ops](calls.md#call-ops) |
| `call.recording` | Writes the hashes of a recording that the adapter keeps of a call into the audit. It reaches no phone. See [Recordings of a call](calls.md#recordings-of-a-call) |
| `health.report` | Stores the adapter's findings about state inside its app. The owner writes them to `status.json` with the reason `UNHEALTHY` |
| `lease.open`, `lease.close` | Takes and gives back the device's write turn, with a timeout, for the CLI and for an adapter whose `requires` sets `screen` or that has `grants` or a list of apps. With `unless_in_use` it is refused in place of a wait while another party uses the screen. See [The write turn](write-turn.md#the-write-turn), [A lease that does not wait](screen.md#a-lease-that-does-not-wait) and [A lease of the CLI](#a-lease-of-the-cli) |
| `screen.done` | Ends the hold that the phone ops of the adapter or the client outside a lease began. See [The hold of an agent](screen.md#the-hold-of-an-agent) |
| `device.info` | Planned. Reads the OS state of the phone: battery level and temperature, whether the screen is on, and the app in front. It needs no lease |
| `screen.capture` | Returns a picture of the screen, for an adapter or a client with the whole screen or a list of apps, of the apps that the host names. See [A picture of the screen](screen.md#a-picture-of-the-screen) |
| `handoff.request`, `handoff.take`, `handoff.return` | Planned. Moves the write turn between an adapter and an operator. See [Handoff](../plan/handoff.md#handoff) |
| `app.start`, `screen.read`, `screen.wait`, `screen.info`, `screen.toast`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` | Reads and writes on the screen inside a lease, for the peers of `lease.open`. An adapter whose `requires` sets `screen` may also run one of them outside a lease, a write with `seen`, and a client always does. See [Phone ops](screen.md#phone-ops), [A phone op outside a lease](screen.md#a-phone-op-outside-a-lease), and [The screen of a macro](screen.md#the-screen-of-a-macro) |
| `device.observe`, `device.plan`, `device.reconcile` | Reads the phone's state, reads what a run would change, and runs reconcile now, for the CLI and for a client with `configure`. See [Device ops for the CLI](#device-ops-for-the-cli) |
| `device.shell` | Runs one command in the phone's shell, for the CLI and for a client with `shell`. See [Maintenance ops](#maintenance-ops) |
| `script.open` | Keeps the text of a script of a client and returns its id. See [A script of a client](#a-script-of-a-client) |
| `service.run` | Runs one command of a service of the host, for a client with `services`. See [The commands of a service](#the-commands-of-a-service) |
| `device.take`, `device.give_back` | Takes the phone from whoever has it and cuts off what runs, and gives it back, for a client with `take`. See [A person takes the phone](write-turn.md#a-person-takes-the-phone) |
| `access.list` | Returns the rights of each registered adapter and of each client, for the CLI and for a client with `audit`. See [The rights of the adapters](#the-rights-of-the-adapters) and [The rights of the clients](#the-rights-of-the-clients) |
| `audit.verify`, `audit.find`, `audit.content` | Checks the chain of the audit files, finds the records that name a number or a text, and returns what the caller of one op got to see, touched and typed, for the CLI and for a client with `audit`. See [Checking the audit](audit.md#checking-the-audit) |
| `status` | Returns a device's `status.json`. Deferred, see [Open decisions](../plan/open-decisions.md#open-decisions) |

[`contract/public/owner.json`](../../contract/public/owner.json) lists each op
with what it does, the peers that may call it, and whether it needs a lease or
takes the write turn. It lists each argument with what it means, its kind, its
limits, its default and its audit rule, each field of the result with what it
means and its kind, and the cases of its own in which the op answers an error.
The owner reads the audit rules from it, and `tests/test_contract_owner.py`
checks the owner's answers against it.
[The README of the contracts](../../contract/README.md#ownerjson) says what
that test checks.

A request line is at most 262144 bytes before its newline. The owner answers
each request when it is done, so the responses to requests on one connection
may come in another order than the requests. A malformed request gets
`"ok": false` with `"id": null`, and the connection stays open. A result that
would make a response line longer than 524288 bytes becomes an error, because
a client reads no longer line. A `screen.read` of a screen with long texts can
be that large, and reading `within` a selector makes it smaller. A write
whose `screen` from `then` makes the line too long keeps its outcome: the
owner leaves `screen` out and sets `unread` to `too_large`, because the write
already ran and an error would hide that.

A request that breaks the owner's own code, such as an answer of the phone
that does not decode, gets the error `the owner failed:` and the name of the
exception's class. The exception's text goes only to the owner's log. A write
may have run before that error, so its caller reads the screen before it
repeats the write. A request whose arguments cannot be recorded, such as a
selector that is nested 2000 deep, gets the same error and a record without
arguments.

[The reference of the owner's ops](../reference/owner.md) lists `hello`,
`device.wait_ready`, the ops on notifications, `health.report` and the lease
ops: who may call each, its claim, its write turn, its arguments, its result
and the refusals of its own.

An event line has `event` and no `id`, so a client tells it from a response.
`notifications.subscribe` sends one event per notification:

```json
{"event": "posted", "session": "…", "seq": 12, "package": "com.example.messenger", "key": "…", "tag": null, "post_time": 0, "title": "…", "text": "…", "messages": [], "is_group": false, "shortcut_label": null, "shortcut_id": null, "truncated": 0, "extras": {}, "actions": []}
```

A messenger was seen to need four of these fields:

| Field | Content | Why |
| --- | --- | --- |
| `extras` in each entry of `messages` | The entry's own extras, under the same rule as the notification's | An app that lists every unread message in one notification puts each message's ID there. Without it an adapter cannot tell a repeated message from a new one |
| `sender_key` in each entry of `messages` | The key of the sender's `Person`, or null | A display name can change, so it cannot carry a permission |
| `shortcut_id` | The ID of the notification's conversation shortcut, or null | [A share](share.md) names its conversation by this ID |
| `truncated` | The number of entries that the companion removed from the front of `messages` to keep the line under its limit | Otherwise the oldest entries go without a trace |

`shortcut_id` and `shortcut_label` come from the conversation shortcut that
Android ranks the notification with. Both fields are null on API 30, where
Android does not expose the shortcut to the listener. They are also null
when the app names a shortcut without publishing it.

The stream also tells an adapter when a notification of its packages goes
away:

```json
{"event": "removed", "session": "…", "key": "…", "reason": "app"}
```

`reason` is `app` when the app took the notification away, `user` when a person
or a listener dismissed it, and `other` for the rest. A `removed` event has no
`seq` and is not kept. An adapter gets it only through a subscription that is
open when it happens, and a removal while the link is down is lost. A
reply through the `key` of a removed notification still runs until the link
closes, because an app may remove its notification when it takes the first
reply. When the app no longer takes it, the owner answers `unknown_key`.
`notifications.act` answers `unknown_key` as soon as the notification is
gone. An adapter learns from the event
that an app handled a reply whose outcome was only `executed`. An app also removes a notification
when its conversation opens on the screen, so an adapter that opened the
conversation itself must not read that as a deleted message.

Every field after `session` is the companion's `posted` message without its
`type`, except that the owner settles the `media` of each entry of `messages`.
See [Media of a message](messages.md#media-of-a-message). The stream starts with the notifications of the adapter's packages that
it has not acknowledged, in the order they arrived, and continues with new ones.
One connection holds one subscription, and closing the connection ends it. An
event line can be longer than 262144 bytes by the two fields that the owner
adds, so a client reads lines of up to 524288 bytes.

The stream also tells an adapter when notifications of its packages were lost:

```json
{"event": "dropped", "where": "owner", "session": "…", "count": 1}
```

- `where` is `owner` when the owner dropped them from its memory, and `phone`
  when the companion dropped them before it sent them.
- `session` is the companion session that the lost notifications belonged to.
- `count` is the number lost since the last `dropped` event that this adapter
  received for the same `where` and `session`. It is never a running total.
- The owner holds at most 500 notifications per device in memory, the same
  limit as the companion. When one more arrives, the owner drops the oldest and
  treats it as acknowledged, so its `ack` to the companion moves past it. Each
  adapter that reads that notification's package and has not acknowledged it
  gets a `dropped` event with `where` set to `owner` and `count` 1.
- The companion's `hello` carries `dropped`, the number it dropped so far in its
  session. When that number is higher than in the last `hello` of the same
  session, every adapter of the device that reads notifications gets a `dropped`
  event with `where` set to `phone` and the difference as `count`. The companion
  does not say which packages it dropped, so the owner tells every such adapter.
- An adapter that has no subscription when a loss happens gets the sum per
  `where` and `session` at the start of its next subscription, before the
  notifications that it has not acknowledged.

`status.json` keeps the device's totals under `dropped`. See
[One reconcile run](reconcile.md#one-reconcile-run). The ops on notifications
need `hello` with an adapter whose `requires` has an app with `notifications`,
the [SMS ops](messages.md#sms-ops) need one whose `requires` sets `sms`, and the
[call ops](calls.md#call-ops) need one whose `requires` sets `calls`.

A lease belongs to one connection, and a connection holds or awaits one lease
at a time. When the connection closes or the timeout passes, the owner ends the
lease and restores `idleScreen`. A crashed adapter cannot keep the phone. A
request that still waits when its connection closes never gets a lease.

An op that needs a lease gets an error without one. After a timeout, the error
says that the lease timed out. A config that no longer registers the adapter
ends its lease and refuses its waiting request. A lower `leaseTimeout` or `cliLeaseTimeout`
applies to every lease that has not started yet. The ops of one lease run one at a time, in the
order of their requests. An op that was running when the lease ended still gets
its result.

## The client socket

A client is a person or an agent that works on one phone with a token. The
host names it in [`puppetroid.clients`](../reference/options.md) with its phone,
the hash of its token and its rights. Clients send the same ops as adapters, in
the same lines, over a socket of their own, `/run/puppetroid/client.sock`.

Only the user `puppetroid-gateway` can open this socket. The owner closes a
connection of any other user, root included. [The gateway](gateway.md) runs as it and
brings the requests of the clients from the network. The user is no adapter and no operator, so
`owner.sock` refuses it.

A connection belongs to one client, after `hello` with `token` and `protocol`.
Before that the owner answers no other op. It compares the hash of the token
with each hash of the config in constant time. A token that no client has gets
an error with the `reason` `unknown_token`. The gateway opens a connection for
each request, so the owner keeps nothing of a client on its connection. The
client's [hold](screen.md#the-hold-of-an-agent) and [the screens that it
got](#the-screens-of-a-client) stay when the connection closes.

These rights open these ops:

| Right | Ops |
| --- | --- |
| `apps` | `screen.read`, `screen.wait`, `screen.info`, `screen.toast`, `screen.done`, `script.open` |
| `apps` without `readOnly` | `app.start`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` |
| `capture` | `screen.capture` |
| `shell` | `device.shell` |
| `configure` | `device.observe`, `device.plan`, `device.reconcile` |
| `audit` | `audit.verify`, `audit.find`, `audit.content`, `access.list` |
| `services` | `service.run` |
| `take` | `device.take`, `device.give_back` |

- Every other op is refused to every client. A client opens no lease, because a
  lease belongs to a connection. It runs each phone op
  [outside a lease](screen.md#a-phone-op-outside-a-lease), and each write names
  [the screen](#the-screens-of-a-client) that it acts on.
- `take` is a right of its own. A client that has it and no `apps` can stop the others and
  sees nothing of the phone.
- A list of `apps` holds a client as
  [it holds an adapter](screen.md#the-apps-of-an-adapter). `shell` goes past the
  list, because a command can do anything on the phone.
- Each op runs on the phone of the client. A request whose `device` is another
  phone is refused.
- `audit.find` and `audit.content` give a client the records of its phone, with
  their pictures and outputs. A record of another phone, or of none, is no record
  to it. `audit.verify` checks the whole chain, which has no part for one phone,
  and answers whether it holds and whether the retention deleted records before it,
  with ids and no record.

The owner checks the right when the request comes. When the op waited for the
write turn, the owner compares the client's rights with those at the request.
When they differ in anything, it runs nothing and says so, and the client asks
again. The same check stands after the start of the uiautomator server. An op
that already writes to the phone goes on. `device.reconcile` shares its run with
every other request for one, and each reload asks for a run too, so the run
goes on without the client, which gets no findings.

A reload that drops the client, or changes its token or its phone, closes its
connections, and the ops that wait on them never run. A reload that
changes anything of a client also drops [the screens that it
got](#the-screens-of-a-client). When the client is gone, on another phone or without
`apps`, its hold ends too. A phone that it took goes back when it has no right to `take`
any more.

The token itself is in no record, no log line and no error. Before its `hello`
worked, a connection leaves no record of its own. The owner counts the requests
that it refused there in [one record for each minute](audit.md#the-audit).

### The screens of a client

Each answer that shows a client a screen gives the screen a `name` of five random
letters. A client sends the name back as `screen` with each write, over any of its
connections. It sends no version and no record ID. The owner finds both from the name.

```json
{"id":2,"op":"screen.read","args":{"all":true}}
{"id":2,"ok":true,"result":{"name":"gvkqt","package":"org.example.notes","nodes":[{"text":"Send","element":1}]}}
{"id":2,"op":"input.tap","args":{"screen":"gvkqt","element":1,"then":"read"}}
```

The nodes above leave out their other fields. The owner keeps one table for each client,
with the last 64 screens that the client got. A screen that an answer could not hold, or
that the audit did not keep, is none of them:

- The `name`, the `version` that it stands for, and the ID of the record that holds
  what the client saw. That record becomes the `saw` of the write.
- The number of each node that acts, its `element`. A write names a node by
  `element` in place of `selector`. The owner turns the number into a selector that
  named this node alone on the screen that showed it. MCP shows this number as
  [the ref of the node](mcp.md). A node keeps its number while one
  of the 64 screens shows it, and a number never goes to another node. So a number of an
  earlier screen still finds its node. Two reads that overlap may number one node twice,
  and both numbers find it.
- The nodes, when the client got the whole screen: a `screen.read` with `all` and
  without `within`, or the `screen` after a write. The `screen` after the next write then
  has them as `before`, so that the client can show only what changed. When the line
  would be too long with `before`, the owner leaves `before` out.
- For a picture, the window in front and the cut. A tap with `at` names the picture by
  `screen` and gives `x` and `y` alone. Each picture in the table takes a tap
  while nothing wrote to the phone and [the window is the
  same](screen.md#a-tap-at-a-point-of-a-picture).

While an app is in front that the client may not use, the answer has a `name` and
nothing of the screen. The client can press home on that screen. That holds for
`screen.wait` and `screen.info` too. They name no screen otherwise, and neither does a
`stale` answer without a popup.

The owner refuses a write with the `reason` `unknown_screen` and runs nothing when the
table of the client has no screen of this name. That is so for a name that another client
got, that came from an earlier start of the owner, or that 64 newer screens pushed out.
It is also so for each name from before a reload that changed anything of the client: a
right, the phone, or the token. The owner then starts an empty table. A read that began
before the reload puts its screen into the old one. `unknown_element` and `no_picture`
say that no screen in the table has the number, and that the named screen is no picture.

A write on a known screen is `stale` when something wrote to the phone through the owner
since then. The owner does not notice an app that redraws its own window.

The owner keeps the nodes compressed. A screen of 1000 nodes takes about 530 kB as
objects and 12 kB compressed.

With `then` `name`, a write reads nothing and still answers a `name`. It stands for the
phone as that write left it, and no screen of the client shows it. A client that sends each
write on the name of the one before makes a chain. When anything else writes to the phone in
between, the next write is `stale`. A `failed` write goes on with the chain. So does a
`stale` one with a `popup`, which the owner closed. Any other `stale` answer and one with the
outcome `unknown` have no name.

### A script of a client

A client runs a script on its own machine, such as the one of
[`puppetroid run`](cli.md#run). Before the first op of the script, it sends the whole text
with `script.open`:

```json
{"id":1,"op":"script.open","args":{"script":"d(text=\"New\").click()"}}
{"id":1,"ok":true,"result":{"record":57}}
```

- The owner writes a `maintenance` record with the keyed hash of the text. The text itself
  is in [the content](audit.md#the-content-of-an-op) of that record, in clear, with any
  password that is written in it. The text has at most 16 KiB in UTF-8.
- The answer comes when both are on the disk. When the owner cannot keep them, it answers
  `audit unavailable:`, and the client runs nothing.
- The client sends `run:<record>` as the `ref` of each op of the script. One value then finds
  each record of one run, also while two scripts of the client run at once.
- The op takes no turn. The first op of the script on the phone waits for it and begins
  [the hold](screen.md#the-hold-of-an-agent) of the client.
- The owner does not run the script and does not check the ops against it. The records of
  the ops say what happened on the phone.

### The commands of a service

A service of the host has commands for the person who looks after it, such as `chats allow`
of a [chat service](chat.md). A client with `services` runs one with `service.run`, the name
of the service and the words of the command. The service has to work on the phone of the
client.

```text
client ──▶ owner ──/run/puppetroid-commands/<service>.sock──▶ the program, as the user of the service
```

systemd listens on the socket, and only the owner's user can open it. For each command
it starts the relay as the user of the service. The relay runs the program with the words,
without standard input, and answers the status and the output. The socket exists for each
service that the module runs, whether `operators` names anybody or not.

The command reaches no phone by itself and takes no turn. The owner records it as it
records `device.shell`. The record has the name of the service and a keyed hash of the words.
The words and the output are in the content. When the owner cannot keep the output, it
answers the `status` with `unread` `not_recorded`. A command that the client gives up goes
on to its end.

## Maintenance ops

An operator looks at a phone and fixes it by hand with `settings`, `dumpsys`,
and `getprop`. A maintenance op does that through the owner, so the operator
needs neither root nor the adb server's socket, and the audit records the
command.

[The reference of the owner's ops](../reference/owner.md) lists
`device.shell`: who may call it, its claim, its write turn, its arguments and
its result.

- Only a CLI peer and a client with `shell` get an answer. An adapter gets an
  error, so no adapter has a shell on the phone.
- The op was named `phone.shell` before it joined the other `device.` ops.
  The owner no longer takes that name. Records written before the rename
  keep it, and `audit find` and `audit verify` read them as any other line.
- The command takes the device's [write turn](write-turn.md#the-write-turn), as
  `lease.open` does. It waits while a lease, a reconcile run, or the return
  to `idleScreen` holds the turn, and during
  [the hold of an agent](screen.md#the-hold-of-an-agent). A lease or a run asked
  for meanwhile waits for the command. On a device whose uiautomator server may
  still run, the owner stops the server first, as a reconcile run does. A command that
  waits gives up its place when its CLI disconnects, and gets an error when
  the owner stops.
- The command takes the turn because it can write anything. Without the turn,
  the write turn model finds two writers on one device: a shell beside a
  lease's tap, beside a reconcile run, and beside the return to `idleScreen`.
  The module `as_today` of `spec/write_turn_test.qnt` keeps those traces. A
  shell waits up to a lease's timeout, which an operator who repairs a phone
  can afford.
- Output that is not UTF-8 is an error, and output longer than a response
  line is an error too. `dumpsys` without a service name is that long.
- Without `device`, the owner runs the command on its only device, and
  the record names that device. With several devices, or none, it refuses
  and its error names the declared devices. The owner picks the device and
  not the CLI, because the owner's config is the one in force, and the CLI
  then needs no config.
- `puppetroid shell -- <argv>` sends the op and exits with
  `status`.
- A script goes on standard input. `puppetroid shell < check.sh`, or
  a here-document, runs `sh` on the phone with the script as its input,
  and `puppetroid shell -i -- sh -s arg1 < check.sh` gives the input to
  the command after `--`. Without a command, the CLI sends `argv` `["sh"]`.
  The CLI reads standard input only when it is not a terminal, and an
  empty input is no input. Without a command and without input, it stops
  with a hint instead of waiting. A command after `--` gets standard input
  only with `-i`, so a pipe that never closes, such as the one an agent's
  tool or the loop of `while read` leaves open, does not hold it back.
  Input over 16 KiB, or input that is not UTF-8, stops the CLI before it
  reaches the owner, and the owner refuses such input too.
- The `maintenance` record holds `argv` and `stdin` as keyed hashes. Its `adb`
  record holds the same hash of `argv` and nothing of `stdin`. [The content](audit.md#the-content-of-an-op)
  holds both in clear, with the output. The owner answers after the output is on
  the disk. When it cannot keep the output, it answers the `status` alone with
  `unread` `not_recorded`, and the CLI says so and exits 1.
- A secret never goes through `puppetroid shell`. The content keeps `argv` and
  `stdin` in clear on the host for `puppetroid.audit.contentDays` days. A screen unlock that needs a password is planned as a path of
  its own, which reads the password on standard input and records only its
  keyed hash. See the tasks of [the control plan](../plan/screen.md#tasks).
  Until it lands, a person unlocks the phone by hand.

## A lease of the CLI

An operator drives the screen through the same ops as an adapter. The CLI
opens a lease and calls [the phone ops](screen.md#phone-ops) inside it.
[`puppetroid-owner run`](cli.md#a-script-inside-a-lease) does this for a script.

- `lease.open` from the CLI takes `device`, as `device.shell` does: a
  declared device, or none when the owner declares one device. An adapter's
  lease is on its own device, so an adapter that names one is refused.
- The lease waits for the [write turn](write-turn.md#the-write-turn) in the same queue as
  an adapter's lease, a reconcile run, and a shell command, in the order in
  which they asked. It passes them only during
  [the hold of an agent](screen.md#the-hold-of-an-agent), which it ends.
- It ends as an adapter's lease does: with `lease.close`, with its
  connection, or at its timeout. The owner then stops the server and restores
  `idleScreen`. A reload that drops the user from `operators` ends it too.
- Its `lease` records name the peer `cli:<uid>`, and the record of each op
  inside it names the lease's device.
- `script` is the text of the script that the lease is for, at most 16 KiB in
  UTF-8. A `lease.open` that brings one is written as a `maintenance` record
  that holds the keyed hash of the script, like the `stdin` of `device.shell`.
  [The content](audit.md#the-content-of-an-op) of that record holds the script
  in clear, with any message or password that is written in it. When the owner
  cannot keep the script, it ends the lease and answers `audit unavailable:`, so
  the script does not run.
- The answer names that record's id in `record`. The caller sends
  `run:<id>` as the `ref` of each op that follows, so one value finds every
  record of a run.
- The owner does not run the script and does not check the ops against it.
  The op records say what happened on the phone.
- The CLI gets no notification op and no SMS op. Those ops read the
  adapter's name, which owns the acknowledgements of the notification feed,
  and its `requires`, which picks the packages. An operator has neither.
  Whether a run may reply to a notification or send an SMS is open in
  [the control plan](../plan/screen.md#open).

## Device ops for the CLI

`puppetroid observe`, `plan`, and `apply` send these ops, so a person
checks and fixes drift on a host where the owner runs, and the audit records
who asked.

[The reference of the owner's ops](../reference/owner.md) lists
`device.observe`, `device.plan` and `device.reconcile`: who may call each, its
claim, its write turn, its arguments and its result.

- Only a CLI peer and a client with `configure` get an answer. Without `device`,
  the owner picks its only device, and for a client the client's.
- `device.observe` and `device.plan` only read the phone. They do not take
  the write turn, so they can run during a lease or a run. Their `op` record
  lists their `adb` records, which have no parent.
- `device.reconcile` asks for a run as the schedule does, through the
  device's [write turn](write-turn.md#the-write-turn), and answers when that run ends.
  The turn grants one run at a time, so the requested run and a scheduled one
  never overlap. A request during a run gets the next run, which starts when
  the current one ends. A request during a lease or a hold waits until that
  ends. Requests that wait for the same run share it, and so does a
  scheduled request that waits beside them.
- The run is recorded like any run: `run` records for its start and end, and
  `adb` records whose parent is the start. It writes `status.json` and
  applies held items, as a run after a reload does. The op's `op` record
  names the run's start in `run`.
- When the owner stops before the run ends, the op answers with an error.

## The rights of the adapters

`access.list` takes no argument and returns `adapters`, an object with one
entry for each adapter that the owner runs with. `puppetroid access` prints it.

| Field of an entry | Content |
| --- | --- |
| `device` | The device that the adapter may use |
| `reads` | The channels that it may read: `calls`, `sms`, and `notifications/<package>` |
| `claims` | The channels that it may act on |
| `screen` | Whether it has the whole screen |
| `apps` | The packages of [its list of apps](screen.md#the-apps-of-an-adapter), or an empty list |
| `capture` | The packages of the apps that [it may capture](screen.md#a-picture-of-the-screen), `"all"` for every app, or an empty list |
| `grants` | For each macro, `app`, `tap` and `text`, with the IDs as [the adapter's file](adapters.md#the-adapters-file) writes them |

The owner answers from the config that it runs with. The file on the host can
be newer than that, when the owner refused it at a reload.

## The rights of the clients

`access.list` also returns `clients`, an object with one entry for each client.
`puppetroid access` prints them after the adapters, each line with `client` in
front.

| Field of an entry | Content |
| --- | --- |
| `device` | The phone of the client |
| `screen`, `apps`, `capture` | As for an adapter |
| `readOnly` | Whether it may only look |
| `powers` | Which of `take`, `shell`, `configure`, `audit` and `services` it has |

A client with `audit` gets the adapters and the clients of its own phone.

## Several phones

A host owns every phone that its configuration declares, through one owner
and one adb server. Everything else is per device: the declaration, the
serial, the write turn, `status.json`, and the findings.

- Reconcile runs per device, in parallel, and each adb command has a timeout,
  so a phone that stops responding does not hold up the others. A timeout
  kills the adb client, which stops the command on the phone. A request to the
  uiautomator server is not an adb command. See [The write turn](write-turn.md#the-write-turn).
- Each planned handoff gets its own scrcpy port, which `handoff.take`
  returns and `view` forwards, so two handoffs on one host do not both want
  port 27183.
- A connected phone whose serial matches no declared device is reported in
  the log as unmanaged, without its serial. The owner does not touch it.
- An adapter uses one device. Two accounts on two phones are two adapter
  registrations, and an adapter module may create one service per instance.
- A Raspberry Pi cannot supply enough current to charge several phones from
  its own ports. Use a powered USB hub.
