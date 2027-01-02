# The ops of the owner's socket

This page is generated from [`contract/public/owner.json`](../../contract/public/owner.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

The protocol version is 2. An adapter names it in `hello`, as a client does, and the CLI sends it as `protocol` with each request.

## Peers

The peers of an op are the callers that the owner answers. An adapter with `notifications`, `sms`, `calls` or `screen` is an `adapter` too.

| Peer | Who |
| --- | --- |
| `hello` | a connection from an adapter's user on `owner.sock`, or from the gateway's user on `client.sock`, before its `hello` |
| `adapter` | an adapter after its `hello` |
| `notifications` | an adapter whose `requires` names an app with `notifications` |
| `sms` | an adapter whose `requires` sets `sms` |
| `calls` | an adapter whose `requires` sets `calls` |
| `screen` | an adapter whose `requires` sets `screen`, or one with `grants` |
| `cli` | a connection from root, the owner's user, or an operator, which says no `hello` |
| `client.apps` | a client with `apps` |
| `client.touch` | a client with `apps` and without `readOnly` |
| `client.capture` | a client with `apps` and `capture` |
| `client.shell` | a client with `shell` |
| `client.configure` | a client with `configure` |
| `client.audit` | a client with `audit` |
| `client.services` | a client with `services` |
| `client.take` | a client with `take` |

## Claims

An op with a claim acts on a channel. The owner refuses it to an adapter whose `claims` in the owner's config lack the key. The owner does not check a `cli` peer against claims, and no client may call such an op.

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
| `lease or alone` | runs inside a lease of its connection. A client, and an adapter with `screen` and no lease, may run it alone, and it then waits for the turn and holds it for this op |
| `lease or seen` | runs inside a lease of its connection. A client, and an adapter with `screen` and no lease, may run it alone with `seen`, and the owner refuses it with `stale` when another write ran since that version |
| `takes` | waits for the turn and holds it. `lease.open` holds it until the lease ends, `device.reconcile` for one run, `device.shell` for one command, and `notifications.act` for one action. When the adapter that calls `notifications.act` holds the lease, the action is an op of that lease |
| `cuts` | cuts off what another party does, and takes the turn from whoever has it |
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
| `plain` | the value as given, and a keyed hash of a value of another kind or one that `enum` does not list |
| `private` | a keyed hash of the value |
| `text` | a keyed hash of the value, and its length in `<name>_len` |
| `code` | a keyed hash, and the length in `<name>_len`, both of the line that a shell would read when the value is a list. The value is in [the content](../design/audit.md#the-content-of-an-op) |
| `selector` | `res_id`, `class`, `package` and `index` as given, and a keyed hash of `text` and `desc` |
| `place` | nothing, because the places on a keypad give a password away. The place is in [the content](../design/audit.md#the-content-of-an-op) |
| `count` | the number of entries of the list |
| `digest` | the value as given when it is `sha256:` and 64 hex digits in lower case, and a keyed hash of any other value |
| `call` | the value as given when it is the ID of a call that this run of the owner recorded, and a keyed hash of any other value |
| `request` | the value as given when it is 32 hex digits in lower case, and a keyed hash of any other value |
| `device` | nothing in `args`, because the record's `device` holds it |
| `secret` | nothing, and neither does any other file or log |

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
| [`call.dial`](#calldial) | `calls` | `calls` | `none` |
| [`call.end`](#callend) | `calls` | `calls` | `none` |
| [`call.audio`](#callaudio) | `calls` | `calls` | `none` |
| [`call.recording`](#callrecording) | `calls` | `calls` | `none` |
| [`lease.open`](#leaseopen) | `screen`, `cli` |  | `takes` |
| [`lease.close`](#leaseclose) | `screen`, `cli` |  | `lease` |
| [`script.open`](#scriptopen) | `client.apps` |  | `none` |
| [`files.put`](#filesput) | `screen` |  | `none` |
| [`files.fetched`](#filesfetched) | `screen` |  | `none` |
| [`share.send`](#sharesend) | `screen` | `notifications` | `lease` |
| [`app.start`](#appstart) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`screen.read`](#screenread) | `screen`, `cli`, `client.apps` |  | `lease or alone` |
| [`screen.wait`](#screenwait) | `screen`, `cli`, `client.apps` |  | `lease or alone` |
| [`screen.info`](#screeninfo) | `screen`, `cli`, `client.apps` |  | `lease or alone` |
| [`screen.capture`](#screencapture) | `screen`, `client.capture` |  | `lease or alone` |
| [`screen.toast`](#screentoast) | `screen`, `cli`, `client.apps` |  | `lease or alone` |
| [`screen.done`](#screendone) | `screen`, `client.apps` |  | `none` |
| [`screen.scroll`](#screenscroll) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`input.tap`](#inputtap) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`input.text`](#inputtext) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`input.key`](#inputkey) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`input.swipe`](#inputswipe) | `screen`, `cli`, `client.touch` |  | `lease or seen` |
| [`device.observe`](#deviceobserve) | `cli`, `client.configure` |  | `none` |
| [`device.plan`](#deviceplan) | `cli`, `client.configure` |  | `none` |
| [`device.reconcile`](#devicereconcile) | `cli`, `client.configure` |  | `takes` |
| [`device.take`](#devicetake) | `client.take` |  | `cuts` |
| [`device.give_back`](#devicegive_back) | `client.take` |  | `none` |
| [`device.shell`](#deviceshell) | `cli`, `client.shell` |  | `takes` |
| [`service.run`](#servicerun) | `client.services` |  | `none` |
| [`access.list`](#accesslist) | `cli`, `client.audit` |  | `none` |
| [`audit.verify`](#auditverify) | `cli`, `client.audit` |  | `none` |
| [`audit.find`](#auditfind) | `cli`, `client.audit` |  | `none` |
| [`audit.content`](#auditcontent) | `cli`, `client.audit` |  | `none` |

### `hello`

The first request of an adapter on `owner.sock`, with its registered name, and of a client on `client.sock`, with its token. Both name the protocol version that they speak. See [The client socket](../design/owner.md#the-client-socket).

- Peers: `hello`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `adapter` | `string` | no |  | `plain` | The registered name of the adapter. Required on `owner.sock`. |
| `token` | `string` | no |  | `secret` | The token of the client. Required on `client.sock`. The connection then belongs to this client. |
| `protocol` | `integer` | yes |  | `plain` | The version that the adapter or the client speaks. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `device` | `string` | yes |  | The device of the adapter or the client. |
| `protocol` | `integer` | yes |  | The version that the owner speaks. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_token` | No client of the owner's config has this token. |

### `device.wait_ready`

Answers once the phone is connected and the last reconcile run for the current config left no finding on an item of the adapter's `requires` and none on the whole device.

- Peers: `adapter`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is `{}`.

### `health.report`

Stores the adapter's findings about state inside its app. The list replaces the adapter's last report, and an empty list clears it. `status.json` lists each finding with the path `adapters.<adapter>.<path>` and the reason `UNHEALTHY`.

- Peers: `adapter`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `findings` | `array` | yes |  | `count` | A list of `{"path", "detail"}`. |

The result is `{}`.

### `notifications.subscribe`

Streams the notifications of the apps with `notifications` in the adapter's `requires`, starting with those that this adapter has not acknowledged. The result is followed by events on the same connection.

- Peers: `notifications`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is `{}`.

### `notifications.ack`

Says that the adapter stored every notification up to a number, so the companion can drop them.

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | yes |  | `plain` | The `session` of the events. |
| `seq` | `integer` | yes |  | `plain` | The adapter stored every notification of `session` with a `seq` up to this one. |

The result is `{}`.

### `notifications.reply`

Runs the reply action of one notification with a text. It needs no lease, because it does not touch the screen.

- Peers: `notifications`
- Claim: `notifications`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | yes |  | `plain` | The `session` of the event. |
| `key` | `string` | yes |  | `private` | The `key` of the event. |
| `action` | `integer` | yes |  | `plain` | The `index` of one of the event's `actions`. |
| `text` | `string` | yes |  | `text` | The text of the reply. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed`, `failed` or `unknown`. See [The companion](../design/companion.md#the-companion). |
| `reason` | `string` | no |  | With a `failed` outcome, one of the codes in [The companion](../design/companion.md#the-companion). |
| `detail` | `string` | no |  | With a `failed` outcome, the text that the companion gave, when it gave one. |

### `notifications.act`

Runs an action of one notification that takes no text, such as marking a chat as read. It needs no lease, and takes the write turn, because an action may open an app.

- Peers: `notifications`
- Claim: `notifications`
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | yes |  | `plain` | The `session` of the event. |
| `key` | `string` | yes |  | `private` | The `key` of the event. |
| `action` | `integer` | yes |  | `plain` | The `index` of an action whose `inputs` is empty. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed`, `failed` or `unknown`. See [The companion](../design/companion.md#the-companion). |
| `reason` | `string` | no |  | With a `failed` outcome, one of the codes in [The companion](../design/companion.md#the-companion). |
| `detail` | `string` | no |  | With a `failed` outcome, the text that the companion gave, when it gave one. |

### `notifications.media`

Returns the bytes of a file that a message of one notification carries, a piece at a time.

- Peers: `notifications`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `session` | `string` | yes |  | `plain` | The `session` of the event. |
| `seq` | `integer` | yes |  | `plain` | The `seq` of the event. |
| `media` | `string` | yes |  | `plain` | The `id` in the entry's `media`. |
| `offset` | `integer` | yes | at least 0 | `plain` | The byte to start at, from 0 to the file's size. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `data` | `string` | yes |  | At most 180000 bytes from `offset`, in base64. |
| `last` | `boolean` | yes |  | True when they end the file. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| none | The owner holds no such file for the adapter. |

### `sms.read`

Reads the phone's SMS store.

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `after` | `object` | yes |  | `plain` | `{"sms": id, "mms": id}`, the last row of each table that the adapter holds, 0 for none. |
| `limit` | `integer` | no | from 1 to 1000, 1000 by default | `plain` | The most rows that the read returns. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `rows` | `array` | yes |  | The rows, oldest first. [SMS ops](../design/messages.md#sms-ops) lists the fields of a row. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `not_connected` | The link is down, or it closes before the answer. |
| none | The companion gave no answer within 30 seconds, or it could not read, such as `SecurityException` without `READ_SMS`. |

### `sms.media`

Reads a part of an MMS a piece at a time.

- Peers: `sms`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `part` | `integer` | yes |  | `plain` | The `part` of an entry in a row's `media`. |
| `offset` | `integer` | yes | at least 0 | `plain` | The byte to start at, from 0 to the part's size. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `data` | `string` | yes |  | At most 180000 bytes from `offset`, in base64. |
| `last` | `boolean` | yes |  | True when they end the part. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `not_connected` | The link is down, or it closed before the answer. |
| `gone` | The store has no such part, or the part belongs to a row that `sms.read` leaves out, such as a draft. |
| `too_large` | The part is larger than `media.maxFileBytes`. The companion reads none of it. |
| `unreadable` | Android refused the part or the read broke. The error names the class of the exception, such as `SecurityException` without `READ_SMS`. |
| `lost` | The bytes did not arrive whole. |
| none | The companion did not answer within 30 seconds. |

### `sms.subscribe`

Follows the new rows of the phone's SMS store. The result is followed by a `row` event each time the companion sees a new row, and one for each table that has a row each time the link comes up.

- Peers: `sms`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is `{}`.

### `sms.send`

Sends an SMS.

- Peers: `sms`
- Claim: `sms`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `address` | `string` | yes | at least 1 character | `private` | The number of the recipient. |
| `text` | `string` | yes | at least 1 character | `text` | The text of the SMS. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed`, `failed` or `unknown`. [SMS ops](../design/messages.md#sms-ops) says what each means. |
| `reason` | `string` | no |  | With a `failed` outcome, one of the reasons in [SMS ops](../design/messages.md#sms-ops). |
| `detail` | `string` | no |  | With a `failed` outcome from the companion, the radio's result code or the class of the exception that Android raised. |

### `call.subscribe`

Follows the phone's calls. The result is followed by an event each time a call rings, goes out, becomes active, or ends. A `ringing` event carries the call's ID and its number, or null. A `dialing` event carries the call's ID and a `request`, and so do the `active` and the `ended` event of that call. The `request` is the one of its `call.dial`, or null for any other outgoing call, which no adapter holds. At most one call ever carries a `request`. After a restart of the owner, a call that goes on keeps its ID, but no adapter holds it any more and its `request` is null. When the phone loses a call, the call has ended, and `why` is `other` unless the phone reports an end that somebody had asked for. A call that ended while the link was down can get `other` even then. If the phone gets a lost call back, it is another call, with a new ID and a null `request`. The first event of a call may be its `active` or its `ended`. The calls that the owner knows of when the adapter subscribes come first, each in the state that the phone last told.

- Peers: `calls`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is `{}`.

### `call.answer`

Answers a call. The adapter then holds the call.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | yes |  | `call` | The ID from a `ringing` event. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed` when the companion passed the answer to Android, which does not say that the call is active, `failed` with a `reason`, or `unknown` when the link broke, or 30 seconds passed, before the companion's result. See [Call ops](../design/calls.md#call-ops). |
| `reason` | `string` | no |  | With a `failed` outcome, one of the reasons in [Call ops](../design/calls.md#call-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |

### `call.dial`

Places a call. The adapter then holds the call. The owner refuses a number that holds anything but digits after at most one `+`, so no `*` and no `#`, and the companion refuses an emergency number. See [Dialing](../design/calls.md#dialing).

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `number` | `string` | yes |  | `private` | The number to call: up to 32 digits, after one `+` or none. |
| `request` | `string` | yes |  | `request` | An ID that the adapter makes for this dial: 32 hex digits in lower case, from a random source. The events of the call carry it. The first call that goes out after the dial is that call when it goes to `number` and shows before the outcome is `unknown`. The ID must say nothing about the call, because the audit holds it in plain. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed` when the phone reported the call, which may be over already, `failed` with a `reason` when no call was placed, or `unknown` when the link broke, or 10 seconds passed after the owner sent the dial to the phone, before the call showed. After `unknown` the phone may still place the call, and the owner does not dial again. A call that shows then has a null `request`, no adapter holds it, and the owner ends it. But when the phone got another dial to the same number before it placed the call, the call can have the `request` of that dial and belong to it. The `request` in the events alone says which dial a call belongs to. |
| `call` | `string` | no |  | With `executed`, the ID of the call. |
| `reason` | `string` | no |  | With a `failed` outcome, one of the reasons in [Dialing](../design/calls.md#dialing). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |

### `call.end`

Ends or declines a call. On a ringing call that nobody answered it declines the call. On any other call it hangs up, whoever holds the call, also when nobody does. An end names one call, so a repeated end ends nothing else. After an end right behind a dial, the phone of the other party may still ring.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | yes |  | `call` | The ID of the call. |
| `held` | `boolean` | no | false by default | `plain` | With `held`, the op leaves a call alone that rings and that no adapter holds, and gets `not_holder`. It ends any other call. One whose answer the phone took and that still rings gets declined. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed` when the companion took the request and asks Android until the call is gone, `failed` with a `reason`, or `unknown` when the link broke, or 30 seconds passed, before the companion's result. The `ended` event says when the call is over. See [Call ops](../design/calls.md#call-ops). |
| `reason` | `string` | no |  | With a `failed` outcome, one of the reasons in [Call ops](../design/calls.md#call-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |

### `call.audio`

Carries the audio of a call. After `executed` the connection carries frames, see [The audio of a call](../design/calls.md#the-audio-of-a-call). The audio lasts only as long as the connection that sent the `call.answer` or the `call.dial` of the call. When that one closes, the owner closes this one at once, without the frames that it had not written yet and without `carried`, and the op gets `not_holder` from then on while the call lasts, and `unknown_call` once the call is over. That also holds for a connection that was already closing in order and had frames left to write.

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | yes |  | `call` | The ID of the call. |
| `given` | `boolean` | no | false by default | `plain` | With `given`, the owner tells the adapter which of its samples left: it sends them in a `given` frame before the `audio` that they were exchanged for, and it ends a connection that it closes in order with a `carried` frame that counts the samples of all its `audio` frames. An adapter that keeps the audio of a call asks for it, because it cannot know otherwise what the phone was given. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed` | `executed`, or `failed` with a reason. |
| `reason` | `string` | no |  | With a `failed` outcome, one of the reasons in [Call ops](../design/calls.md#call-ops). |

### `call.recording`

Notes a recording of a call that the adapter keeps in its own store: the hashes of the recording and whether it is whole, once its file is closed, and each time the adapter hands the file out. The owner writes the record and does nothing else, so the op also answers while the link to the phone is down. The answer is the receipt of that record: when the audit file did not take it, the owner refuses the request with `audit unavailable`, also when this record is the first that the file refuses. The `ref` of the request names the recording in the adapter's store. See [Recordings of a call](../design/calls.md#recordings-of-a-call).

- Peers: `calls`
- Claim: `calls`
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `call` | `string` | yes |  | `call` | The ID of the call. |
| `event` | `string` | yes | one of `closed`, `exported` | `plain` | `closed` when the adapter closed the file, `exported` when it hands the file to an operator. |
| `pcm` | `string` | yes |  | `digest` | `sha256:` and the SHA-256 of the samples that the file decodes to, as 64 hex digits in lower case. |
| `file` | `string` | yes |  | `digest` | `sha256:` and the SHA-256 of the closed file, as 64 hex digits in lower case. |
| `state` | `string` | yes | one of `closed`, `cut` | `plain` | `closed` when the file is as long as the audio that the owner exchanged, and `cut` when it is not or when the adapter cannot know. The file of either has its hashes, so a hash that matches does not say that the recording is whole. |
| `dropped` | `integer` | yes | at least 0 | `plain` | The samples of one channel that are silence in the file, because the adapter dropped the audio that belongs there. |
| `missing` | `integer` | no | at least 0 | `plain` | The samples of one channel that the owner exchanged and the file lacks. Left out when the adapter does not know how many these are. |

The result is `{}`.

### `lease.open`

Takes the device's write turn, with a timeout. The request waits for the turn, also while an agent [holds the screen](../design/screen.md#the-hold-of-an-agent). A lease of the CLI does not wait for a hold and ends it.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | From the CLI only. A declared device, optional when the owner declares one device. See [A lease of the CLI](../design/owner.md#a-lease-of-the-cli). |
| `script` | `string` | no |  | `code` | From the CLI only. The text of the script that the lease is for, at most 16 KiB in UTF-8. See [A lease of the CLI](../design/owner.md#a-lease-of-the-cli). |
| `grant` | `string` | no |  | `plain` | From an adapter with grants only, and always. The name of the macro. |
| `timeout` | `integer` | no | at least 1 | `plain` | The seconds until the lease ends, at least 1 and at most the device's `leaseTimeout`, or `cliLeaseTimeout` from the CLI. The default is `leaseTimeout`. |
| `wait` | `integer` | no | from 0 to 86400 | `plain` | The seconds to wait for the turn. Without it the request waits with no limit. |
| `unless_in_use` | `boolean` | no | false by default | `plain` | True refuses the lease with `screen_in_use` in place of a wait while another party uses the screen, at the request or before the lease opens. Another party uses it with an open lease or with [a hold](../design/screen.md#the-hold-of-an-agent). A reconcile run, the end of a lease, `device.shell`, `notifications.act` and the stop of a warm server are no use, and the lease waits for them, because no other party keeps the screen for its own work with them. On a phone that is away, the end of a lease waits until the phone is back. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `timeout` | `integer` | yes |  | The seconds until the lease ends, counted from this response. |
| `app` | `string` | no |  | When the request brought a `grant`, the grant's package. |
| `record` | `integer` | no |  | When the request brought a `script`, the id of its audit record. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| none | The turn was not free within `wait`. |
| `screen_in_use` | The request had `unless_in_use`, and another party used the screen before the lease opened. The lease never opened, so nothing was done under it. No other refusal of the owner has this reason. The owner does not see a person who touches the phone by hand, so a lease that opens does not say that nobody uses it. |

### `lease.close`

Gives back the device's write turn. The owner then restores the phone, and the next `lease.open` waits for that.

- Peers: `screen`, `cli`
- Claim: none
- Turn: `lease`

It takes no arguments.

The result is `{}`.

### `script.open`

Keeps the text of a script that the client runs on its own machine, before the script's first op. The client then sends `run:<record>` as the `ref` of each op of the script, so that the audit tells two scripts of one client apart. The owner runs nothing of the text and does not check the ops against it. See [A script of a client](../design/owner.md#a-script-of-a-client).

- Peers: `client.apps`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `script` | `string` | yes |  | `code` | The text of the script, at most 16 KiB in UTF-8. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `record` | `integer` | yes |  | The id of the audit record that holds the text. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| none | The audit could not keep the text. The client then runs nothing. |

### `files.put`

Appends a piece to a file on the phone, which [`share.send`](#sharesend) can share. It needs no lease, so a file goes to the phone while another party has the screen. The file belongs to the connection, and the phone deletes it when that connection closes. See [Files and shares](../design/share.md).

- Peers: `screen`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `file` | `string` | yes | at least 1 character | `private` | The ID of the file, which the adapter picks. The first piece with an ID starts a file, and each later one goes to its end, so an adapter that starts over takes another ID. The app does not get it. |
| `data` | `string` | yes |  | `count` | The bytes that follow those of the piece before, at most 180000 bytes, in base64. |
| `last` | `boolean` | no | false by default | `plain` | True on the piece that ends the file. |

The result is `{}`.

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `taken` | Another connection of the adapter put a file with this ID. |
| `ended` | The file ended with its `last` piece. |
| `too_large` | The files of all connections of the adapter would be larger together than the device's `share.maxBytes`. The file stays as it was before the piece. |
| `lost` | The phone does not hold what the adapter put, because the link broke, a reload took the adapter from the device, the phone did not answer within 30 seconds, or what it stored differs in its size or its SHA-256. The ID takes no other piece, so the adapter puts the whole file again under another ID. |
| `not_connected` | The companion link is down, and nothing was put. |

### `files.fetched`

Waits until the app that got a file through [`share.send`](#sharesend) has read it to its end, for at most `timeout`. It says nothing of what the app does with the file, which a person may still have to confirm. It needs no lease. Any connection of the adapter may have put the file. See [Files and shares](../design/share.md#when-the-app-has-the-file).

- Peers: `screen`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `file` | `string` | yes | at least 1 character | `private` | The ID that the adapter gave the file with [`files.put`](#filesput). |
| `timeout` | `integer` | yes | at least 0 | `plain` | The whole seconds to wait. With 0 the op answers at once. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `fetched` | `boolean` | yes |  | Whether the app has read every byte of the file. False when it has not within `timeout`, so it may have opened the file, read a part of it, or do so later. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_file` | The adapter put no file of this ID, or the connection that put it closed. A file of another adapter counts as none. |
| `incomplete` | The file has no `last` piece yet. |
| `lost` | The phone does not hold the file any more, as [`files.put`](#filesput) says, or it went while the op waited. |

### `share.send`

Shares files of the adapter to one conversation of an app through Android's share, which brings the app to the front. Any connection of the adapter may have put the files, and it stays open until the app has read them. See [Files and shares](../design/share.md).

- Peers: `screen`
- Claim: `notifications`
- Turn: `lease`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `package` | `string` | yes |  | `plain` | The app. The adapter needs the claim `notifications/<package>`, because a share acts in a conversation as a reply does. |
| `shortcut` | `string` | yes | at least 1 character | `private` | The `shortcut_id` of a notification of that app, which names the conversation. |
| `files` | `array` | yes |  | `count` | At least one `{"file", "name", "mime"}`: a file that the adapter put whole, the name that the app reads, and its type, such as `image/png`, without a wildcard. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `executed`, `failed`, `unknown` | `executed` when Android took the share. It does not say that the app read the files or sent them. `unknown` when the companion did not say within 10 seconds whether it started the share, or the link broke. The caller does not repeat such a share, or a person may get the files twice. |
| `reason` | `string` | no |  | With a `failed` outcome, why Android started no share: `no_handler`, `unknown_shortcut`, `locked`, `asleep`, `lost`, `rejected` or `error`. See [Files and shares](../design/share.md#outcomes). |
| `detail` | `string` | no |  | With the reason `rejected`, the class of the exception that Android raised. With `error`, what the phone's shell said. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_file` | The adapter put no file of such an ID, or the connection that put it closed. A file of another adapter counts as none. |
| `incomplete` | A file has no `last` piece yet. |
| `lost` | The phone does not hold a file any more, as [`files.put`](#filesput) says. |

### `app.start`

With `package` alone, starts the app's launcher activity in a cleared task and brings it to the front. With `url`, opens the link with a `VIEW` intent of the category `BROWSABLE`, in the app of `package` when it is given, or else in the app that Android picks. An adapter with a list of apps names one of them in `package`, also beside `url`.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `package` | `string` | no |  | `plain` | The package of the app. The request brings `package`, `url`, or both. |
| `url` | `string` | no |  | `private` | The link to open. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. `done` comes when Android reports the activity as started. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |

### `screen.read`

Returns the `nodes` of the screen in document order, the `package` of the window that it read, and `version`. While an app is in front that the caller may not use, the op answers the `outcome` `failed`, the `reason` `outside_grant` and `version`, or for a client `name` in place of `version`, and none of its other fields. See [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter).

- Peers: `screen`, `cli`, `client.apps`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `within` | `selector` | no |  | `selector` | A selector. The op then returns the nodes under each node that it matches. |
| `all` | `boolean` | no | false by default | `plain` | Without `all`, the op returns only the nodes that have a text, a description, or a resource ID. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `nodes` | `array` | yes |  | The nodes, in document order. For a client, a node that can be tapped, edited or checked has an `element`, its number, when the owner can name it alone. |
| `package` | `string` | yes |  | The package of the first node, which is the app of the window that the op read, or empty without a node. |
| `version` | `integer` | no |  | The count of the writes that ran on the device. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client gets `name` instead. |
| `name` | `string` | no |  | For a client, in place of `version`: the name of this screen, for its next write. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

### `screen.wait`

Waits until the node that `selector` names is `present` or `absent`, or until the screen is `idle`. While an app is in front that the caller may not use, the op answers the `outcome` `failed`, the `reason` `outside_grant` and `version`, or for a client `name` in place of `version`, and none of its other fields. See [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter).

- Peers: `screen`, `cli`, `client.apps`
- Claim: none
- Turn: `lease or alone`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` | The node to wait for, when `until` is `present` or `absent`. A wait until `idle` takes no selector. |
| `until` | `string` | yes | one of `present`, `absent`, `idle` | `plain` | What the op waits for. |
| `timeout` | `integer` | yes | at least 0 | `plain` | Whole seconds, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `met` | `boolean` | yes |  | Whether the wait was met within `timeout`. |
| `nodes` | `array` | no |  | The matches, when `until` is `present`. |
| `version` | `integer` | no |  | The count of the writes that ran on the device. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client gets none. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`: the name of this screen, for its next write. |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

### `screen.info`

Returns the `width` and `height` of the display in pixels, its `rotation` in quarter turns from the natural orientation, the `package` of the window in front, and `version`. While an app is in front that the caller may not use, the op answers the `outcome` `failed`, the `reason` `outside_grant` and `version`, or for a client `name` in place of `version`, and none of its other fields. See [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter).

- Peers: `screen`, `cli`, `client.apps`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `width` | `integer` | yes |  | The width of the display in pixels. |
| `height` | `integer` | yes |  | The height of the display in pixels. |
| `rotation` | `integer` | yes |  | The rotation in quarter turns from the natural orientation. |
| `package` | `string` | yes |  | The package of the window in front. |
| `version` | `integer` | no |  | The count of the writes that ran on the device. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client gets none. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`: the name of this screen, for its next write. |

### `screen.capture`

Takes a picture of the screen without the status bar, keeps the window in front for a later tap, and returns the `picture` and the ID that `at` of `input.tap` names. The host names each app that the caller may capture, or allows every app that it may use, and allows none by default. The picture is of the app in front, which the owner asks for before and after the shot. Without a picture it answers the `outcome` `failed`, `version` and a `reason`: `capture_not_allowed` when the host does not let the caller capture the app in front, `capture_blocked` when a window on the screen forbids screenshots, `moved` when the window in front changed during the shot, and `outside_grant` as `screen.read` does. See [A picture of the screen](../design/screen.md#a-picture-of-the-screen).

- Peers: `screen`, `client.capture`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `capture` | `string` | no |  | The ID of the picture, for `at` of `input.tap`. Only the newest picture of an adapter takes a tap. A client gets `name` instead. |
| `picture` | `string` | yes |  | The base64 of a JPEG of the screen below the status bar, scaled so that its longer side is at most 1200 pixels. |
| `width` | `integer` | yes |  | The width of the picture in pixels. |
| `height` | `integer` | yes |  | The height of the picture in pixels. |
| `package` | `string` | yes |  | The package of the window in front. |
| `version` | `integer` | no |  | The count of the writes that ran on the device. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client gets `name` instead. |
| `name` | `string` | no |  | For a client, in place of `version`: the name of this screen, for its next write. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

### `screen.toast`

Returns the `text` of the last toast since the server started, or null, and `version`. While an app is in front that the caller may not use, the op answers the `outcome` `failed`, the `reason` `outside_grant` and `version`, or for a client `name` in place of `version`, and none of its other fields. See [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter). The op is refused to an adapter or a client with a list of apps, because the server does not keep which app showed the toast.

- Peers: `screen`, `cli`, `client.apps`
- Claim: none
- Turn: `lease or alone`

It takes no arguments.

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `text` | `string` or `null` | yes |  | The text of the last toast since the server started, or null. |
| `version` | `integer` | no |  | The count of the writes that ran on the device. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client gets none. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`: the name of this screen, for its next write. |

### `screen.done`

Ends the [hold](../design/screen.md#the-hold-of-an-agent) of the adapter or the client on its device, so that who waits for the screen gets it. An op that still runs goes on to its end. Without a hold the op does nothing, so a caller may send it twice. The next phone op outside a lease begins a new hold.

- Peers: `screen`, `client.apps`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is `{}`.

### `screen.scroll`

Searches the container for the target and scrolls it in `direction`. `found` says whether the target is in view at the end. A container that matches no node or several fails the op as a selector of `input.tap` does, and nothing scrolls.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `container` | `selector` | yes |  | `selector` | A selector of the node that scrolls. |
| `target` | `selector` | yes |  | `selector` | A selector of a node under it. |
| `direction` | `string` | no | one of `vertical`, `horizontal`, "vertical" by default | `plain` | `horizontal` is for a container that scrolls sideways. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `found` | `boolean` | no |  | When the outcome is `done`, whether the target is in view at the end. |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |

### `input.tap`

Taps the centre of the node that `selector` names, the point `x` and `y` of the phone, or the point `at` of a picture. With a selector, the owner waits until the screen is at rest. With `at`, it touches nothing and answers `stale` unless the window in front is still the one of the picture. A long press holds for 1 second.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` | The node to tap. The request brings one of `selector`, `x` and `y`, and `at`, or a client `element`. |
| `x` | `integer` | no |  | `place` | The x of the point to tap. |
| `y` | `integer` | no |  | `place` | The y of the point to tap. |
| `at` | `object` | no |  | `place` | A point of a picture: `capture`, the ID that `screen.capture` returned and that a client leaves out, and `x` and `y`, whole numbers of pixels of that picture from its upper left corner. It goes with `seen`, or with the `screen` of a client, and not with `long`. The owner converts the point to the phone's pixels and refuses one outside the picture. Right before the touch it answers `failed` with `stale` when the app in front, a window, the size or the rotation differs from the picture, or when an adapter took a newer one. It does not notice a change inside the same window. See [A tap at a point of a picture](../design/screen.md#a-tap-at-a-point-of-a-picture). |
| `long` | `boolean` | no | false by default | `plain` | True for a long press. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `element` | `integer` | no |  | `plain` | The `element` of a node on a screen that the client got, in place of `selector`. For a client only. |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |
| `unknown_element` | No screen that the client got lately has this `element`. |
| `no_picture` | The client sent `at`, and the `screen` that it named is no picture. |

### `input.text`

Replaces the content of the field. It does not use the keyboard, so it takes any text.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` | The field. Required, unless a client sends `element`. |
| `text` | `string` | yes |  | `text` | The new content of the field. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `element` | `integer` | no |  | `plain` | The `element` of a node on a screen that the client got, in place of `selector`. For a client only. |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |
| `unknown_element` | No screen that the client got lately has this `element`. |

### `input.key`

Presses the key `back`, `home`, or `enter`.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `key` | `string` | yes | one of `back`, `home`, `enter` | `plain` | The key to press. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |

### `input.swipe`

Swipes from one point to another, or across the node that `selector` names in a `direction`. With a selector, the owner waits until the screen is at rest and resolves the node as `input.tap` does. The finger then moves the way `direction` names through the middle of the node, from a fifth of its width or height inside one edge to a fifth inside the other, in 300 ms.

- Peers: `screen`, `cli`, `client.touch`
- Claim: none
- Turn: `lease or seen`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `selector` | `selector` | no |  | `selector` | The node to swipe across. The request brings either `selector` and `direction`, or `from`, `to` and `ms`. |
| `direction` | `string` | no | one of `left`, `right`, `up`, `down` | `plain` | The way that the finger moves across the node. |
| `from` | `point` | no |  | `place` | The point `{"x", "y"}` where the swipe starts. |
| `to` | `point` | no |  | `place` | The point `{"x", "y"}` where the swipe ends. |
| `ms` | `integer` | no | from 0 to 10000 | `plain` | The duration of a swipe from `from` to `to`, in milliseconds. |
| `seen` | `integer` | no |  | `plain` | The `version` of the screen that the caller saw last. Only an adapter with the whole screen or with a list of apps sends it, and only outside a lease. See [A phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease). A client sends `screen` instead. |
| `saw` | `integer` | no |  | `plain` | The `record` of the answer that showed the screen on which the caller acts, or null for none. The audit links the two. Without `saw`, the owner takes the last screen that the connection got. A `record` that this connection did not get is not linked, and the write runs. For a client, the owner knows it from `screen`. |
| `screen` | `string` | no |  | `private` | The `name` of the screen on which a client acts. A client sends it with each write, and the owner finds the version and the record of that screen. Every other caller leaves it out. See [The screens of a client](../design/owner.md#the-screens-of-a-client). |
| `element` | `integer` | no |  | `plain` | The `element` of a node on a screen that the client got, in place of `selector`. For a client only. |
| `then` | `string` | no | one of `read`, `name` | `plain` | With `read`, the owner waits after the write until the screen comes to rest, and then reads every node, as `screen.read` with `all` does. The result then holds `screen`. See [Phone ops](../design/screen.md#phone-ops). With `name`, which a client alone sends, the owner reads nothing, and the result has the `name` of the screen as the write left it. The next write on that name is `stale` when anything else wrote to the phone in between. |
| `rest` | `integer` | no | at least 0 | `plain` | The whole seconds that the owner waits for the screen to come to rest before the read of `then`, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout`. The default is 5, or that limit when it is lower. `rest` without `then` is an error. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `outcome` | `string` | yes | one of `done`, `failed`, `unknown` | `done`, `failed` or `unknown`. |
| `reason` | `string` | no |  | With a `failed` outcome, why the op did not run, such as `no_match`, `ambiguous`, `disabled` or `stale`. See [Phone ops](../design/screen.md#phone-ops). |
| `detail` | `string` | no |  | With a `failed` outcome, a text about it, when there is one. |
| `nodes` | `array` | no |  | With the reason `ambiguous`, the matches of the selector. With `disabled`, the one node that it matches. |
| `version` | `integer` | no |  | With the reason `stale` or `outside_grant`, or with `unread` `outside_grant`, the count of the writes that ran on the device. A client never gets it. |
| `name` | `string` | no |  | For a client, with the reason `outside_grant`, with `unread` `outside_grant`, or for `then` `name`: the name of this screen, for its next write. |
| `popup` | `string` | no |  | With the reason `stale`, the name of the rule of the [known popup](../design/screen.md#known-popups) that the owner closed. It is left out when the caller has a list of apps that lacks the app of the popup. |
| `screen` | `object` | no |  | With `then`, what the owner read after the write: `nodes`, `package`, `version`, and `rested`, which says whether the screen came to rest within `rest`. A client gets `name` in place of `version`, an `element` on each node that has one, and `before`: the `package` and the `nodes` of the screen that it named, when it got all of them and the line has room. |
| `unread` | `string` | no |  | Why the `screen` of `then` is left out. `too_large` when it would make the response line too long. The write already ran, and an error would hide that. `outside_grant` when an app is in front that a caller with [a list of apps](../design/screen.md#the-apps-of-an-adapter) may not use. `not_recorded` when the owner could not write it into [the audit](../design/audit.md#the-content-of-an-op). |
| `record` | `integer` | no |  | For an adapter with the whole screen or a list of apps, when the result shows nodes or a picture: the `id` of its audit record. A write on this screen gives it back as `saw`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| `unknown_screen` | The client sent no `screen`, or no screen that it got lately has this name. |
| `unknown_element` | No screen that the client got lately has this `element`. |

### `device.observe`

Reads the phone's state. The result has the shape of a declaration, as [the CLI](../design/cli.md#cli) prints it for `observe`.

- Peers: `cli`, `client.configure`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | A declared device, optional when the owner declares one device. A client may leave it out or name its own. |
| `packages` | `array` | no |  | `plain` | Optional names of packages whose runtime permissions to read. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `apps` | `object` | yes |  | Each app with its `state`. |
| `permissions` | `object` | yes |  | The runtime permissions of each package that `packages` names. |
| `inputMethod` | `string` or `null` | yes |  | The input method. |
| `settings` | `object` | yes |  | Every setting except `global.zen_mode`, which is `dnd` here, and `global.zen_mode_config_etag`, which changes with it. |
| `panel` | `string` | yes |  | The panel. |
| `dnd` | `string` | yes |  | Do Not Disturb. |

### `device.plan`

Reads what a reconcile run would change.

- Peers: `cli`, `client.configure`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | A declared device, optional when the owner declares one device. A client may leave it out or name its own. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `device` | `string` | yes |  | The device. |
| `actions` | `array` | yes |  | Each with `action`, `path`, `current`, and `desired`. |
| `findings` | `array` | yes |  | Each with `path`, `reason`, `current`, `desired`, and `detail`. |

### `device.reconcile`

Runs reconcile now, and answers when that run ends.

- Peers: `cli`, `client.configure`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | A declared device, optional when the owner declares one device. A client may leave it out or name its own. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `device` | `string` | yes |  | The device. |
| `run` | `integer` | yes |  | The id of the run's `start` record in the audit. |
| `findings` | `array` | yes |  | What the run left, in the shape of `device.plan`. |

### `device.take`

Takes the phone at once. The running action of another party is cut off, and nobody else gets [the write turn](../design/write-turn.md#a-person-takes-the-phone) until the taker gives the phone back or leaves it idle. The answer comes when the old action has stopped, and after 10 seconds at the latest. When the taker has the phone already, the op cuts nothing and starts the idle time again.

- Peers: `client.take`
- Claim: none
- Turn: `cuts`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | The phone of the client, which may leave it out. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `cut` | `string` or `null` | yes |  | The op that was cut off, `device.reconcile` for every reconcile run, or null when none ran. |
| `stopped` | `boolean` | yes |  | True when the owner knows that nothing of the old action runs on the phone. False when it cannot know, and the phone is the taker's all the same. See [What a take stops](../design/write-turn.md#what-a-take-stops). |
| `left` | `integer` | yes |  | The seconds after which the phone goes back by itself when the taker does nothing on it. A read does not count as doing something. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| none | Another client took the phone before the answer. |

### `device.give_back`

Gives a phone back that the client took, so that who waits for it gets it. An op that still runs goes on to its end. When the client has not taken the phone, the op does nothing.

- Peers: `client.take`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | The phone of the client, which may leave it out. |

The result is `{}`.

### `device.shell`

Runs one command in the phone's shell.

- Peers: `cli`, `client.shell`
- Claim: none
- Turn: `takes`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `device` | `string` | no |  | `device` | A declared device, optional when the owner declares one device. A client may leave it out or name its own. |
| `argv` | `array` | yes |  | `code` | The command, a non-empty list of strings. |
| `stdin` | `string` | no |  | `code` | Optional text of at most 16 KiB in UTF-8, which the command reads on its standard input. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `status` | `integer` | yes |  | The exit status. |
| `stdout` | `string` | no |  | The standard output as text. Left out with `unread`. |
| `stderr` | `string` | no |  | The standard error as text. Left out with `unread`. |
| `unread` | `string` | no | one of `not_recorded` | `not_recorded` when the command ran and the audit could not keep what it gave. The owner then gives neither `stdout` nor `stderr`. See [The content of an op](../design/audit.md#the-content-of-an-op). |

### `service.run`

Runs one command of a service of the host, such as `chats allow`, as the user of that service. The owner opens the socket `/run/puppetroid-commands/<service>.sock`, which nobody else may open. See [The commands of a service](../design/owner.md#the-commands-of-a-service).

- Peers: `client.services`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `service` | `string` | yes |  | `plain` | The name of the service, as `puppetroid.adapters` names it. It works on the phone of the client. |
| `argv` | `array` | yes |  | `code` | The words after the name of the service, a list of strings. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `status` | `integer` | yes |  | The exit status. |
| `stdout` | `string` | no |  | The standard output as text. Left out with `unread`. |
| `stderr` | `string` | no |  | The standard error as text. Left out with `unread`. |
| `unread` | `string` | no | one of `not_recorded` | `not_recorded` when the command ran and the audit could not keep what it gave, as for `device.shell`. |

The owner refuses the request with an error in these cases of its own:

| `reason` | When |
| --- | --- |
| none | No service of this name works on the phone of the client, the service takes no commands, or it ended without an answer. In the last case nobody knows whether the command ran. |

### `access.list`

Returns the rights of each registered adapter and of each client. A client gets those of its own phone.

- Peers: `cli`, `client.audit`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `adapters` | `object` | yes |  | One entry for each adapter that the owner runs with. See [The rights of the adapters](../design/owner.md#the-rights-of-the-adapters). |
| `clients` | `object` | yes |  | One entry for each client that the owner runs with. See [The rights of the clients](../design/owner.md#the-rights-of-the-clients). |

### `audit.verify`

Checks the chain of the audit files.

- Peers: `cli`, `client.audit`
- Claim: none
- Turn: `none`

It takes no arguments.

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `intact` | `boolean` | yes |  | Whether the chain holds. |
| `first` | `integer` or `null` | no |  | When the chain holds, the first id in the files. |
| `last` | `integer` or `null` | no |  | When the chain holds, the last id in the files. |
| `deleted_before` | `boolean` | no |  | When the chain holds, whether the first record follows a month that the retention deleted. |
| `id` | `integer` or `null` | no |  | When the chain does not hold, the first id that was removed or changed. |
| `why` | `string` | no |  | When the chain does not hold, why. |

### `audit.find`

Finds the records that name a number or a text. Before the result, the owner sends an event `{"event": "record", "line": …}` for each record, with its line as the file holds it. A client gets the records of its own phone.

- Peers: `cli`, `client.audit`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `value` | `string` | yes |  | `private` | A number or a text. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `hash` | `string` | yes |  | The keyed hash of `value`. |
| `found` | `integer` | yes |  | The number of records that name it. |

### `audit.content`

Returns the content of the record of a screen op, a `device.shell` or a `lease.open` with a `script`: what the caller sent, touched and got. Before the result, the owner sends an event `{"event": "record", "record": …}` with the record, when the files hold one with this `id`, and then, for a `device.shell` whose output it still has unchanged, an event `{"event": "output", "output": {"stdout": …, "stderr": …}}`. An output can fill a line alone. For a client, a record that is not of its own phone is no record. See [The content of an op](../design/audit.md#the-content-of-an-op).

- Peers: `cli`, `client.audit`
- Claim: none
- Turn: `none`

| Argument | Kind | Required | Limits | Audit | Description |
| --- | --- | --- | --- | --- | --- |
| `record` | `integer` | yes |  | `plain` | The `id` of the record. |

The result is a JSON object of these fields:

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `found` | `boolean` | yes |  | Whether the owner still has the content, unchanged. |
| `content` | `object` | no |  | With `found`, the content. |
| `why` | `string` | no |  | Without `found`, why there is no content. |
| `picture` | `string` | no |  | The picture that `screen.capture` answered, as base64 of the JPEG, when the content names one and the owner still has it unchanged. |
| `lost` | `string` | no |  | Why the picture or the output that the content names is not here. |

## Frames

After `call.audio` the connection carries frames. A frame is the byte of its kind, two bytes of the payload's length in network order, and the payload.

| Frame | Byte |
| --- | --- |
| `start` | 1 |
| `audio` | 2 |
| `mark` | 3 |
| `clear` | 4 |
| `stop` | 5 |
| `given` | 7 |
| `carried` | 8 |
