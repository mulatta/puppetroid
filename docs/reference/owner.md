# The ops of the owner's socket

This page is generated from [`contract/public/owner.json`](../../contract/public/owner.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

The protocol version is 1. An adapter names it in `hello`, and the CLI sends it as `protocol` with each request.

## Peers

The peers of an op are the callers that the owner answers. An adapter with `notifications`, `sms`, `calls` or `screen` is an `adapter` too.

| Peer | Who |
| --- | --- |
| `hello` | a connection from an adapter's user before its `hello` |
| `adapter` | an adapter after its `hello` |
| `notifications` | an adapter whose `requires` names an app with `notifications` |
| `sms` | an adapter whose `requires` sets `sms` |
| `calls` | an adapter whose `requires` sets `calls` |
| `screen` | an adapter whose `requires` sets `screen`, or one with `grants` |
| `cli` | a connection from root, the owner's user, or an operator, which says no `hello` |

## Claims

An op with a claim acts on a channel. The owner refuses it to an adapter whose `claims` in the owner's config lack the key. The owner does not check a `cli` peer against claims.

| Claim | The key |
| --- | --- |
| `sms` | `sms` |
| `calls` | `calls` |
| `notifications` | `notifications/<package>`, where the package is that of the notification that `session` and `key` name, as the companion posted it |

## The write turn

The turn of an op says how it meets the write turn of its device.

| Turn | The op |
| --- | --- |
| `lease` | needs a lease of its connection, and runs inside that lease's turn |
| `lease or alone` | runs inside a lease of its connection. An adapter with `screen` and no lease may run it alone, and it then waits for the turn and holds it for this op |
| `lease or seen` | runs inside a lease of its connection. An adapter with `screen` and no lease may run it alone with `seen`, and the owner refuses it with `stale` when another write ran since that version |
| `takes` | waits for the turn and holds it. `lease.open` holds it until the lease ends, `device.reconcile` for one run, `device.shell` for one command, and `notifications.act` for one action. When the adapter that calls `notifications.act` holds the lease, the action is an op of that lease |
| `none` | neither waits for the turn nor holds it |

## Answers

The owner answers a request that worked with `{"id", "ok": true, "result"}`. It refuses a request with `{"id", "ok": false, "error"}`, where `error` is a sentence for a person. Some refusals also carry `reason`, a code that a caller can branch on. Each op lists the fields of its result and the refusals of its own. Every op is also refused to a caller that is none of its peers, to an adapter without its claim, without the lease that its turn needs, and for an argument of another kind or outside its limits.

## Kinds

An argument and a field of a result each have a kind.

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `boolean` | a JSON boolean |
| `array` | a JSON array |
| `object` | a JSON object |
| `null` | the JSON null |
| `point` | an object `{"x", "y"}` |
| `selector` | an object that names a node on the screen |

## Audit rules

The audit rule of an argument says what the op's record keeps of it.

| Rule | The record keeps |
| --- | --- |
| `plain` | the value as given |
| `private` | a keyed hash of the value |
| `text` | a keyed hash of the value, and its length in `<name>_len` |
| `selector` | `res_id`, `class`, `package` and `index` as given, and a keyed hash of `text` and `desc` |
| `count` | the number of entries of the list |
| `device` | nothing in `args`, because the record's `device` holds it |

## Ops

| Op | Peers | Claim | Turn |
| --- | --- | --- | --- |
| [`hello`](#hello) | `hello` |  | `none` |
| [`device.wait_ready`](#devicewait_ready) | `adapter` |  | `none` |
| [`health.report`](#healthreport) | `adapter` |  | `none` |
| [`notifications.subscribe`](#notificationssubscribe) | `notifications` |  | `none` |
| [`notifications.ack`](#notificationsack) | `notifications` |  | `none` |
| [`notifications.reply`](#notificationsreply) | `notifications` | `notifications` | `none` |
| [`notifications.act`](#notificationsact) | `notifications` | `notifications` | `takes` |
| [`notifications.media`](#notificationsmedia) | `notifications` |  | `none` |
| [`sms.read`](#smsread) | `sms` |  | `none` |
| [`sms.media`](#smsmedia) | `sms` |  | `none` |
| [`sms.subscribe`](#smssubscribe) | `sms` |  | `none` |
| [`sms.send`](#smssend) | `sms` | `sms` | `none` |
| [`call.subscribe`](#callsubscribe) | `calls` |  | `none` |
| [`call.answer`](#callanswer) | `calls` | `calls` | `none` |
| [`call.end`](#callend) | `calls` | `calls` | `none` |
| [`call.audio`](#callaudio) | `calls` | `calls` | `none` |
| [`lease.open`](#leaseopen) | `screen`, `cli` |  | `takes` |
| [`lease.close`](#leaseclose) | `screen`, `cli` |  | `lease` |
| [`app.start`](#appstart) | `screen`, `cli` |  | `lease or seen` |
| [`screen.read`](#screenread) | `screen`, `cli` |  | `lease or alone` |
| [`screen.wait`](#screenwait) | `screen`, `cli` |  | `lease or alone` |
| [`screen.info`](#screeninfo) | `screen`, `cli` |  | `lease or alone` |
| [`screen.toast`](#screentoast) | `screen`, `cli` |  | `lease or alone` |
| [`screen.scroll`](#screenscroll) | `screen`, `cli` |  | `lease or seen` |
| [`input.tap`](#inputtap) | `screen`, `cli` |  | `lease or seen` |
| [`input.text`](#inputtext) | `screen`, `cli` |  | `lease or seen` |
| [`input.key`](#inputkey) | `screen`, `cli` |  | `lease or seen` |
| [`input.swipe`](#inputswipe) | `screen`, `cli` |  | `lease or seen` |
| [`device.observe`](#deviceobserve) | `cli` |  | `none` |
| [`device.plan`](#deviceplan) | `cli` |  | `none` |
| [`device.reconcile`](#devicereconcile) | `cli` |  | `takes` |
| [`device.shell`](#deviceshell) | `cli` |  | `takes` |
| [`access.list`](#accesslist) | `cli` |  | `none` |
| [`audit.verify`](#auditverify) | `cli` |  | `none` |
| [`audit.find`](#auditfind) | `cli` |  | `none` |

### `hello`

The first request of an adapter, with its registered name and the protocol version that it speaks.

- Peers: `hello`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `adapter` | `string` | no |  | `plain` |  |
| `protocol` | `integer` | no |  | `plain` |  |

### `device.wait_ready`

Returns when the phone is connected and the adapter's `requires` items have no finding for the current config.

- Peers: `adapter`
- Claim: none
- Turn: `none`

It takes no arguments.

### `health.report`

Stores the adapter's findings about state inside its app. The owner writes them to `status.json` with the reason `UNHEALTHY`.

- Peers: `adapter`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `findings` | `array` | no |  | `count` |  |

### `notifications.subscribe`

Streams the notifications of the apps with `notifications` in the adapter's `requires`, starting with those that this adapter has not acknowledged.

- Peers: `notifications`
- Claim: none
- Turn: `none`

It takes no arguments.

### `notifications.ack`

Says that the adapter stored every notification up to a number, so the companion can drop them.

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | no |  | `plain` |  |
| `seq` | `integer` | no |  | `plain` |  |

### `notifications.reply`

Runs the reply action of one notification with a text. It needs no lease, because it does not touch the screen.

- Peers: `notifications`
- Claim: `notifications`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | no |  | `plain` |  |
| `key` | `string` | no |  | `private` |  |
| `action` | `integer` | no |  | `plain` |  |
| `text` | `string` | no |  | `text` |  |

### `notifications.act`

Runs an action of one notification that takes no text, such as marking a chat as read. It needs no lease, and takes the write turn, because an action may open an app.

- Peers: `notifications`
- Claim: `notifications`
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | no |  | `plain` |  |
| `key` | `string` | no |  | `private` |  |
| `action` | `integer` | no |  | `plain` |  |

### `notifications.media`

Returns the bytes of a file that a message of one notification carries, a piece at a time.

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | no |  | `plain` |  |
| `seq` | `integer` | no |  | `plain` |  |
| `media` | `string` | no |  | `plain` |  |
| `offset` | `integer` | no |  | `plain` |  |

### `sms.read`

Reads the phone's SMS store.

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `after` | `object` | no |  | `plain` |  |
| `limit` | `integer` | no |  | `plain` |  |

### `sms.media`

Reads a part of an MMS a piece at a time.

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `part` | `integer` | no |  | `plain` |  |
| `offset` | `integer` | no |  | `plain` |  |

### `sms.subscribe`

Follows the new rows of the phone's SMS store.

- Peers: `sms`
- Claim: none
- Turn: `none`

It takes no arguments.

### `sms.send`

Sends an SMS.

- Peers: `sms`
- Claim: `sms`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `address` | `string` | no |  | `private` |  |
| `text` | `string` | no |  | `text` |  |

### `call.subscribe`

Follows the phone's calls.

- Peers: `calls`
- Claim: none
- Turn: `none`

It takes no arguments.

### `call.answer`

Answers a call.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | no |  | `plain` |  |

### `call.end`

Ends or declines a call.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | no |  | `plain` |  |
| `held` | `boolean` | no |  | `plain` |  |

### `call.audio`

Carries the audio of a call.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | no |  | `plain` |  |

### `lease.open`

Takes the device's write turn, with a timeout.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` |  |
| `script` | `string` | no |  | `plain` |  |
| `grant` | `string` | no |  | `plain` |  |
| `timeout` | `integer` | no |  | `plain` |  |
| `wait` | `integer` | no |  | `plain` |  |

### `lease.close`

Gives back the device's write turn.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease`

It takes no arguments.

### `app.start`

With `package` alone, starts the app's launcher activity in a cleared task and brings it to the front. With `url`, opens the link with a `VIEW` intent of the category `BROWSABLE`, in the app of `package` when it is given, or else in the app that Android picks.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `package` | `string` | no |  | `plain` |  |
| `url` | `string` | no |  | `private` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `screen.read`

Returns the `nodes` of the screen in document order, the `package` of the window that it read, and `version`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `within` | `selector` | no |  | `selector` |  |
| `all` | `boolean` | no |  | `plain` |  |

### `screen.wait`

Waits until the node that `selector` names is `present` or `absent`, or until the screen is `idle`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` |  |
| `until` | `string` | no |  | `plain` |  |
| `timeout` | `integer` | no |  | `plain` |  |

### `screen.info`

Returns the `width` and `height` of the display in pixels, its `rotation` in quarter turns from the natural orientation, the `package` of the window in front, and `version`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

### `screen.toast`

Returns the `text` of the last toast since the server started, or null, and `version`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

### `screen.scroll`

Searches the container for the target and scrolls it in `direction`. `found` says whether the target is in view at the end.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `container` | `selector` | no |  | `selector` |  |
| `target` | `selector` | no |  | `selector` |  |
| `direction` | `string` | no |  | `plain` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `input.tap`

Taps the centre of the node that `selector` names, or the point `x` and `y`. A long press holds for 1 second.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` |  |
| `x` | `integer` | no |  | `plain` |  |
| `y` | `integer` | no |  | `plain` |  |
| `long` | `boolean` | no |  | `plain` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `input.text`

Replaces the content of the field. It does not use the keyboard, so it takes any text.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` |  |
| `text` | `string` | no |  | `text` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `input.key`

Presses the key `back`, `home`, or `enter`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `key` | `string` | no |  | `plain` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `input.swipe`

Swipes from one point to another, or across the node that `selector` names in a `direction`.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` |  |
| `direction` | `string` | no |  | `plain` |  |
| `from` | `point` | no |  | `plain` |  |
| `to` | `point` | no |  | `plain` |  |
| `ms` | `integer` | no |  | `plain` |  |
| `seen` | `integer` | no |  | `plain` |  |
| `then` | `string` | no |  | `plain` |  |
| `rest` | `integer` | no |  | `plain` |  |

### `device.observe`

Reads the phone's state.

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` |  |
| `packages` | `array` | no |  | `plain` |  |

### `device.plan`

Reads what a reconcile run would change.

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` |  |

### `device.reconcile`

Runs reconcile now.

- Peers: `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` |  |

### `device.shell`

Runs one command in the phone's shell.

- Peers: `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` |  |
| `argv` | `array` | no |  | `plain` |  |
| `stdin` | `string` | no |  | `plain` |  |

### `access.list`

Returns the rights of each registered adapter.

- Peers: `cli`
- Claim: none
- Turn: `none`

It takes no arguments.

### `audit.verify`

Checks the chain of the audit files.

- Peers: `cli`
- Claim: none
- Turn: `none`

It takes no arguments.

### `audit.find`

Finds the records that name a number or a text.

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `value` | `string` | no |  | `private` |  |

## Frames

After `call.audio` the connection carries frames. A frame is the byte of its kind, two bytes of the payload's length in network order, and the payload.

| Frame | Byte |
| --- | --- |
| `start` | 1 |
| `audio` | 2 |
| `mark` | 3 |
| `clear` | 4 |
| `stop` | 5 |
