# The owner

`puppetroid serve` is the owner. It runs as one systemd service for the host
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
- Runs reconcile when a phone connects, when the config changes, and every
  `interval` seconds, and when the CLI asks with `device.reconcile`. For
  each device with `panel = "off"`, it also reads
  the panel every 10 seconds and runs reconcile when the panel is on,
  because the phone turns the panel on again whenever it wakes. A device
  whose last run left the panel on waits for the next scheduled run. A request
  that arrives during a run or a lease of the same device adds one run after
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
[`puppetroid run`](cli.md#run) sends `run:<id>`, the id of the record that holds
its script.

A request may also carry `protocol`, the version of the socket's contract
[`contract/public/owner.json`](../../contract/public/owner.json). The CLI sends it
with each request.
A request whose `protocol` is not the owner's gets an error that names both
versions, whatever its op. A CLI request without `protocol` counts as
protocol 1, which the CLIs before the field spoke: such a CLI keeps working
while the owner speaks 1, and gets that error once the version moves on. An
adapter names its version in `hello` instead.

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
with `sms`, with `calls`, or with `screen`, or the CLI. It answers when the
op's `peers` names one of them. No handler checks the peer again, so the file
is the whole rule, and an op that the file does not list is refused to every
peer. An adapter is `screen` when its `requires` sets `screen` or when it has
[`grants`](adapters.md#adapter-options), whether or not its device has a companion. The
lease and the [phone ops](screen.md#phone-ops) list `screen` and the CLI, so an adapter
with neither gets `adapter '<name>' requires no screen`, and nothing reaches
the phone. For an adapter with grants the gate then checks the op and its
arguments against the grant of the lease, see
[The screen of a macro](screen.md#the-screen-of-a-macro).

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
carry `claim` in the file: `notifications.reply` and `notifications.act`
need `notifications/<package>`, `sms.send` needs `sms`, and `call.answer`,
`call.end` and `call.audio` need `calls`. After the check of the peers, the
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

For a notification the package is the one that the companion posted with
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
| `sms.read`, `sms.media`, `sms.subscribe`, `sms.send` | Reads the phone's SMS store, reads a part of an MMS a piece at a time, follows the store's new rows, and sends an SMS. They need no lease. See [SMS ops](messages.md#sms-ops) |
| `call.subscribe`, `call.answer`, `call.end`, `call.audio` | Follows the phone's calls, answers one, ends or declines one, and carries the audio of one. They need no lease. See [Call ops](calls.md#call-ops) |
| `health.report` | Stores the adapter's findings about state inside its app. The owner writes them to `status.json` with the reason `UNHEALTHY` |
| `lease.open`, `lease.close` | Takes and gives back the device's write turn, with a timeout, for the CLI and for an adapter whose `requires` sets `screen` or that has `grants`. See [The write turn](write-turn.md#the-write-turn) and [A lease of the CLI](#a-lease-of-the-cli) |
| `device.info` | Planned. Reads the OS state of the phone: battery level and temperature, whether the screen is on, and the app in front. It needs no lease |
| `screen.capture` | Planned in [the control plan](../plan/screen.md#tasks). Returns an image of the screen with its `version`. Only an adapter whose `requires` sets `screen` calls it |
| `handoff.request`, `handoff.take`, `handoff.return` | Planned. Moves the write turn between an adapter and an operator. See [Handoff](../plan/handoff.md#handoff) |
| `app.start`, `screen.read`, `screen.wait`, `screen.info`, `screen.toast`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` | Reads and writes on the screen inside a lease, for the peers of `lease.open`. An adapter whose `requires` sets `screen` may also run one of them outside a lease, a write with `seen`. See [Phone ops](screen.md#phone-ops), [A phone op outside a lease](screen.md#a-phone-op-outside-a-lease), and [The screen of a macro](screen.md#the-screen-of-a-macro) |
| `device.observe`, `device.plan`, `device.reconcile` | Reads the phone's state, reads what a run would change, and runs reconcile now, for the CLI only. See [Device ops for the CLI](#device-ops-for-the-cli) |
| `device.shell` | Runs one command in the phone's shell, for the CLI only. See [Maintenance ops](#maintenance-ops) |
| `access.list` | Returns the rights of each registered adapter, for the CLI only. See [The rights of the adapters](#the-rights-of-the-adapters) |
| `audit.verify`, `audit.find` | Checks the chain of the audit files and finds the records that name a number or a text, for the CLI only. See [Checking the audit](audit.md#checking-the-audit) |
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
repeats the write.

| Op | Arguments | Result |
| --- | --- | --- |
| `hello` | `adapter`: the registered name. `protocol`: the version that the adapter speaks | `device`: the adapter's device. `protocol`: the version that the owner speaks |
| `device.wait_ready` | None | `{}`, once the phone is connected and the last reconcile run for the current config left no finding on an item of the adapter's `requires` and none on the whole device |
| `health.report` | `findings`: a list of `{"path", "detail"}` | `{}`. The list replaces the adapter's last report, and an empty list clears it. `status.json` lists each finding with the path `adapters.<adapter>.<path>` and the reason `UNHEALTHY` |
| `notifications.subscribe` | None | `{}`, followed by events on the same connection |
| `notifications.ack` | `session`, `seq` | `{}`. The adapter stored every notification of `session` with a `seq` up to this one |
| `notifications.reply` | `session`, `key`, `action`: the `index` of one of the event's `actions`, `text` | `outcome`. A `failed` outcome also has `reason`, one of the codes in [The companion](companion.md#the-companion), and `detail` when the companion gave a text |
| `notifications.act` | `session`, `key`, `action`: the `index` of an action whose `inputs` is empty | The same result as `notifications.reply` |
| `notifications.media` | `session` and `seq` of the event. `media`: the `id` in the entry's `media`. `offset`: the byte to start at, from 0 to the file's size | `data`: at most 180000 bytes from `offset`, in base64. `last`: true when they end the file. An error when the owner holds no such file for the adapter |
| `lease.open` | `timeout`: seconds, at least 1 and at most the device's `leaseTimeout`, or `cliLeaseTimeout` from the CLI. The default is `leaseTimeout`. `wait`: the seconds to wait for the turn, from 0 to 86400. Without it the request waits with no limit. From the CLI only, `device` and `script`. See [A lease of the CLI](#a-lease-of-the-cli). From an adapter with grants only, and always, `grant`: the name of the macro | `timeout`: the seconds until the lease ends, counted from this response. `app`, when the request brought a `grant`: the grant's package. `record`, when the request brought a `script`: the id of its audit record. An error when the turn was not free within `wait` |
| `lease.close` | None | `{}`. The owner then restores the phone, and the next `lease.open` waits for that |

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
| `shortcut_id` | The ID of the notification's conversation shortcut, or null | [A share](../plan/not-built.md#files-and-shares) names its conversation by this ID |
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

## Maintenance ops

An operator looks at a phone and fixes it by hand with `settings`, `dumpsys`,
and `getprop`. A maintenance op does that through the owner, so the operator
needs neither root nor the adb server's socket, and the audit records the
command.

| Op | Arguments | Result |
| --- | --- | --- |
| `device.shell` | `device`: a declared device, optional when the owner declares one device. `argv`: the command, a non-empty list of strings. `stdin`: optional text of at most 16 KiB in UTF-8, which the command reads on its standard input | `status`: the exit status. `stdout`, `stderr`: the output as text |

- Only a CLI peer gets an answer. An adapter gets an error, so no adapter has
  a shell on the phone.
- The op was named `phone.shell` before it joined the other `device.` ops.
  The owner no longer takes that name. Records written before the rename
  keep it, and `audit find` and `audit verify` read them as any other line.
- The command takes the device's [write turn](write-turn.md#the-write-turn), as
  `lease.open` does. It waits while a lease, a reconcile run, or the return
  to `idleScreen` holds the turn, and a lease or a run asked for meanwhile
  waits for the command. On a device whose uiautomator server may still run,
  the owner stops the server first, as a reconcile run does. A command that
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
- `puppetroid shell [<device>] -- <argv>` sends the op and exits with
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
- The `maintenance` record holds `stdin` as given, like `argv`, because the
  operator typed it. Its `adb` record holds only the command, such as
  `["shell", "sh"]`. The `maintenance` record lists that `adb` record's id,
  so the script is recorded once.
- A secret never goes through `puppetroid shell`. The audit file and the
  journal keep `argv` and `stdin` in clear, and the journal's copy leaves
  the host. A screen unlock that needs a password is planned as a path of
  its own, which reads the password on standard input and records only its
  keyed hash. See the tasks of [the control plan](../plan/screen.md#tasks).
  Until it lands, a person unlocks the phone by hand.

## A lease of the CLI

An operator drives the screen through the same ops as an adapter. The CLI
opens a lease and calls [the phone ops](screen.md#phone-ops) inside it.
[`puppetroid run`](cli.md#run) does this for a script.

- `lease.open` from the CLI takes `device`, as `device.shell` does: a
  declared device, or none when the owner declares one device. An adapter's
  lease is on its own device, so an adapter that names one is refused.
- The lease waits for the [write turn](write-turn.md#the-write-turn) in the same queue as
  an adapter's lease, a reconcile run, and a shell command, in the order in
  which they asked. It has no priority.
- It ends as an adapter's lease does: with `lease.close`, with its
  connection, or at its timeout. The owner then stops the server and restores
  `idleScreen`. A reload that drops the user from `operators` ends it too.
- Its `lease` records name the peer `cli:<uid>`, and the record of each op
  inside it names the lease's device.
- `script` is the text of the script that the lease is for, at most 16 KiB in
  UTF-8. A `lease.open` that brings one is written as a `maintenance` record
  that holds the script as given, like the `stdin` of `device.shell`, because
  the operator typed it. A script that types a message therefore puts that
  text into the audit, while the `input.text` record of the same text holds
  only its keyed hash and its length.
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

`puppetroid observe`, `plan`, and `apply` send these ops, so an operator
checks and fixes drift on a host where the owner runs, and the audit records
who asked.

| Op | Arguments | Result |
| --- | --- | --- |
| `device.observe` | `device`, as in `device.shell`. `packages`: optional names of packages whose runtime permissions to read | The state in the shape of a declaration, as [the CLI](cli.md#cli) prints it for `observe` |
| `device.plan` | `device` | `device`. `actions`: each with `action`, `path`, `current`, and `desired`. `findings`: each with `path`, `reason`, `current`, `desired`, and `detail` |
| `device.reconcile` | `device` | `device`. `run`: the id of the run's `start` record in the audit. `findings`: what the run left, in the shape of `device.plan` |

- Only a CLI peer gets an answer, as with `device.shell`. Without `device`,
  the owner picks its only device.
- `device.observe` and `device.plan` only read the phone. They do not take
  the write turn, so they can run during a lease or a run. Their `op` record
  lists their `adb` records, which have no parent.
- `device.reconcile` asks for a run as the schedule does, through the
  device's [write turn](write-turn.md#the-write-turn), and answers when that run ends.
  The turn grants one run at a time, so the requested run and a scheduled one
  never overlap. A request during a run gets the next run, which starts when
  the current one ends. A request during a lease waits until the lease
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
| `grants` | For each macro, `app`, `tap` and `text`, with the IDs as [the adapter's file](adapters.md#the-adapters-file) writes them |

The owner answers from the config that it runs with. The file on the host can
be newer than that, when the owner refused it at a reload.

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
