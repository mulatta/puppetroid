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

## Kinds of argument

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `boolean` | a JSON boolean |
| `array` | a JSON array |
| `object` | a JSON object |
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

- Peers: `hello`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `adapter` | `string` | `plain` |
| `protocol` | `integer` | `plain` |

### `device.wait_ready`

- Peers: `adapter`
- Claim: none
- Turn: `none`

It takes no arguments.

### `health.report`

- Peers: `adapter`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `findings` | `array` | `count` |

### `notifications.subscribe`

- Peers: `notifications`
- Claim: none
- Turn: `none`

It takes no arguments.

### `notifications.ack`

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `session` | `string` | `plain` |
| `seq` | `integer` | `plain` |

### `notifications.reply`

- Peers: `notifications`
- Claim: `notifications`
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `session` | `string` | `plain` |
| `key` | `string` | `private` |
| `action` | `integer` | `plain` |
| `text` | `string` | `text` |

### `notifications.act`

- Peers: `notifications`
- Claim: `notifications`
- Turn: `takes`

| Argument | Kind | Audit |
| --- | --- | --- |
| `session` | `string` | `plain` |
| `key` | `string` | `private` |
| `action` | `integer` | `plain` |

### `notifications.media`

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `session` | `string` | `plain` |
| `seq` | `integer` | `plain` |
| `media` | `string` | `plain` |
| `offset` | `integer` | `plain` |

### `sms.read`

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `after` | `object` | `plain` |
| `limit` | `integer` | `plain` |

### `sms.media`

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `part` | `integer` | `plain` |
| `offset` | `integer` | `plain` |

### `sms.subscribe`

- Peers: `sms`
- Claim: none
- Turn: `none`

It takes no arguments.

### `sms.send`

- Peers: `sms`
- Claim: `sms`
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `address` | `string` | `private` |
| `text` | `string` | `text` |

### `call.subscribe`

- Peers: `calls`
- Claim: none
- Turn: `none`

It takes no arguments.

### `call.answer`

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `call` | `string` | `plain` |

### `call.end`

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `call` | `string` | `plain` |
| `held` | `boolean` | `plain` |

### `call.audio`

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `call` | `string` | `plain` |

### `lease.open`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Audit |
| --- | --- | --- |
| `device` | `string` | `device` |
| `script` | `string` | `plain` |
| `grant` | `string` | `plain` |
| `timeout` | `integer` | `plain` |
| `wait` | `integer` | `plain` |

### `lease.close`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease`

It takes no arguments.

### `app.start`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `package` | `string` | `plain` |
| `url` | `string` | `private` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `screen.read`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Audit |
| --- | --- | --- |
| `within` | `selector` | `selector` |
| `all` | `boolean` | `plain` |

### `screen.wait`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Audit |
| --- | --- | --- |
| `selector` | `selector` | `selector` |
| `until` | `string` | `plain` |
| `timeout` | `integer` | `plain` |

### `screen.info`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

### `screen.toast`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

### `screen.scroll`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `container` | `selector` | `selector` |
| `target` | `selector` | `selector` |
| `direction` | `string` | `plain` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `input.tap`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `selector` | `selector` | `selector` |
| `x` | `integer` | `plain` |
| `y` | `integer` | `plain` |
| `long` | `boolean` | `plain` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `input.text`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `selector` | `selector` | `selector` |
| `text` | `string` | `text` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `input.key`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `key` | `string` | `plain` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `input.swipe`

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Audit |
| --- | --- | --- |
| `selector` | `selector` | `selector` |
| `direction` | `string` | `plain` |
| `from` | `point` | `plain` |
| `to` | `point` | `plain` |
| `ms` | `integer` | `plain` |
| `seen` | `integer` | `plain` |
| `then` | `string` | `plain` |
| `rest` | `integer` | `plain` |

### `device.observe`

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `device` | `string` | `device` |
| `packages` | `array` | `plain` |

### `device.plan`

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `device` | `string` | `device` |

### `device.reconcile`

- Peers: `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Audit |
| --- | --- | --- |
| `device` | `string` | `device` |

### `device.shell`

- Peers: `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Audit |
| --- | --- | --- |
| `device` | `string` | `device` |
| `argv` | `array` | `plain` |
| `stdin` | `string` | `plain` |

### `access.list`

- Peers: `cli`
- Claim: none
- Turn: `none`

It takes no arguments.

### `audit.verify`

- Peers: `cli`
- Claim: none
- Turn: `none`

It takes no arguments.

### `audit.find`

- Peers: `cli`
- Claim: none
- Turn: `none`

| Argument | Kind | Audit |
| --- | --- | --- |
| `value` | `string` | `private` |

## Frames

After `call.audio` the connection carries frames. A frame is the byte of its kind, two bytes of the payload's length in network order, and the payload.

| Frame | Byte |
| --- | --- |
| `start` | 1 |
| `audio` | 2 |
| `mark` | 3 |
| `clear` | 4 |
| `stop` | 5 |
