# The API of the call service

This page is generated from [`contract/public/calls-api.json`](../../contract/public/calls-api.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## What a client does

1. Get the address of the service and a token from the operator. Send `Authorization: Bearer <token>` with every request, also for the event stream and the WebSocket. Programs that share a token are one client. The service speaks HTTP/1.1 without TLS.
2. Open `GET /v1/events` and keep it open. When it ends or cannot be opened, open it again.
3. When an event shows a call whose `state` is `ringing` and whose `held_by` is null, send `POST /v1/calls/{id}/answer`, and read on in the events while you wait. Go on when the request answers 200 or when an event shows `you` as `held_by`, whichever comes first. The error `unknown` counts as a 200 for now. Any other error says why you do not hold the call.
4. Open the WebSocket `GET /v1/calls/{id}/audio` at once, also when the call still rings. You have [`reopen_seconds`](#limits).
5. Wait for `start`. Then send audio at its `rate`, and read what arrives without a pause. The service ends the call when `seconds_left` runs out.
6. To hang up, send `mark` after your last audio and wait until it comes back. That audio is then still on its way to the other party, so wait longer. Half a second is an estimate. Then send `end`, and read on until `ended`. Stop waiting for a mark when the call ends or the WebSocket closes.
7. When the service refuses the WebSocket, or when it closes, follow [the rule for opening it again](#when-to-open-it-again).
8. To place a call, when the operator lets your client dial, send `POST /v1/dials` with the number and a `client_key` that you make up for this one call. When no reply reached you, send the same request again with the same `client_key`. A dial in the state `placed` names its call. You hold that call from the start, so open its WebSocket at once and go on as with a call that you answered. `start` comes when the other party picks up.

## How the API may grow

- The version of the API is `/v1` in each path.
- The service may get new routes, fields, events, message types, errors, close codes, and values of `state`, `held_by`, `why` and `caller` under `/v1`. A limit changes under `/v1` only so that a client that keeps to this page still works. A removed or renamed name, another meaning, or a new demand on a request comes under `/v2`.
- Ignore a field, an event and a message type that you do not know.
- A call in a `state` that you do not know is not ringing, and you cannot answer it. It is not over either. Wait for its next event.
- A dial in a `state` that you do not know is not over. Read it again later. Take a `reason` that you do not know for `rejected`.
- Take a `held_by` that you do not know for `another`, a `why` that you do not know for `other`, and a `caller` that you do not know for `stranger`.
- Take an error that you do not know by its status. After a status below 500, do not repeat the request unchanged. After 500 or above, the phone may have acted, so read the call with `GET /v1/calls/{id}` before you go on. Do the same with a failed answer, one with a status of 400 or more, that has no JSON body. A refused WebSocket and a close code that you do not know have [a rule of their own](#when-to-open-it-again).
- When a request failed or its connection ended, wait about half a second before you send it again. This holds for the event stream and the WebSocket too. Where this page gives another time, use that one.
- The service ignores a field that it does not know in a message that it knows. A service that is older than your copy of this page refuses the rest. It closes the WebSocket with 1008 for a newer message, and answers `not_found` or `method_not_allowed` for a newer route.
- The service may record a call: the audio that you sent, or both sides, as its host set it for your token. No route serves a recording, no field says whether a call is recorded, and a client cannot turn it on or off. Ask the operator of the service.

## Routes

| Route | Needs a token | Answers |
| --- | --- | --- |
| [`GET /v1/events`](#get-v1events) | yes | 200 |
| [`GET /v1/calls`](#get-v1calls) | yes | 200 |
| [`GET /v1/calls/{id}`](#get-v1callsid) | yes | 200 |
| [`POST /v1/calls/{id}/answer`](#post-v1callsidanswer) | yes | 200 |
| [`POST /v1/calls/{id}/end`](#post-v1callsidend) | yes | 200 |
| [`GET /v1/calls/{id}/audio`](#get-v1callsidaudio) | yes | 101 |
| [`POST /v1/dials`](#post-v1dials) | yes | 200 |
| [`GET /v1/dials/{id}`](#get-v1dialsid) | yes | 200 |

### `GET /v1/events`

Streams the calls as server-sent events and stays open. Read the name of an event before its data. A `call` event carries the whole call, and comes when something in the call changed. It can repeat what you know, so act on a change, and keep one WebSocket for a call. A new stream begins with a `call` event for every call that you may see and that is not over. It does not repeat what you missed, and it reads no `Last-Event-ID`, so read each call that you still follow with `GET /v1/calls/{id}`. In a new stream, a ringing call that nobody holds counts as a change, even when it looks as it did before. So does the event of a ringing call that comes because the phone refused the `answer` of another client. When your own `answer` for the call failed before, wait after that event as you do after the error. Two clients would otherwise answer in turn without a pause.

The request needs `Authorization: Bearer <token>`.

Answers 200 with server-sent events, as `text/event-stream`:

| Event | `data` |
| --- | --- |
| `call` | [`call`](#shape-call) |

The `data` of the event `call`, for example:

```json
{
  "id": "c7",
  "number": "+821000000001",
  "caller": "listed",
  "state": "ringing",
  "held_by": null,
  "why": null
}
```

### `GET /v1/calls`

Lists the calls.

The request needs `Authorization: Bearer <token>`.

Answers 200 with [`calls`](#shape-calls).

For example:

```json
{
  "calls": [
    {
      "id": "c7",
      "number": "+821000000001",
      "caller": "listed",
      "state": "active",
      "held_by": "another",
      "why": null
    }
  ]
}
```

### `GET /v1/calls/{id}`

Returns one call. The service remembers the last calls that ended, as many as `remembered_calls`, until it starts again.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call, as an event or the list gave it. |

Answers 200 with [`call`](#shape-call).

For example:

```json
{
  "id": "c7",
  "number": "+821000000001",
  "caller": "listed",
  "state": "ended",
  "held_by": "you",
  "why": "remote"
}
```

### `POST /v1/calls/{id}/answer`

Answers a ringing call. The request has no body. Set its timeout to a minute, because the phone may be slow. A 200 says that the phone took the request and that you hold the call. The call may still be `ringing`, and an event says when it is `active`. When no reply reached you, send the request again. While the first one is under way, the second waits for it and gets the same result. When you hold the call already, it changes nothing. When the first one failed and the call still rings, it is a new try.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |

Answers 200 with [`call`](#shape-call).

For example:

```json
{
  "id": "c7",
  "number": "+821000000001",
  "caller": "listed",
  "state": "ringing",
  "held_by": "you",
  "why": null
}
```

### `POST /v1/calls/{id}/end`

Hangs up a call that you hold, or declines a ringing call that nobody holds. The request has no body. Set its timeout to a minute too. A 200 says that the phone took the request, and an event says when the call is over. When the call goes on some seconds after a 200, or when no reply reached you, read the call. Send `end` again if you still want to end it as it is now. For a call that ended, the request answers 200 and does nothing.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |

Answers 200 with [`call`](#shape-call).

For example:

```json
{
  "id": "c7",
  "number": "+821000000001",
  "caller": "listed",
  "state": "active",
  "held_by": "you",
  "why": null
}
```

### `GET /v1/calls/{id}/audio`

Opens the WebSocket that carries the audio of a call that you hold, or of one that you take from another client with `take=true`.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `take` | query | `boolean` | no |  | `true` takes the call when another client holds it and the call is `active`. You then hold the call as if you had answered it, and the other party stays connected. The operator gives this right to each client by itself. When you hold the call already, or when nobody does, `take` changes nothing. Any value but `true` counts as no `take`. Take a call only when a person or your program decides to, and once. |

Answers 101 with [the WebSocket](#the-websocket).

### `POST /v1/dials`

Places a call. Set the timeout of the request to a minute. The service writes the dial down before it sends anything to the phone, and then waits for the phone. A 200 brings the dial in the state `placed`, `failed` or `unknown`. With `placed`, your client holds the call, which is in the state `dialing` until the other party picks up. A request that the service refuses with an error made no dial and dialed nothing. When no reply reached you, send the request again with the same `client_key`. It waits for the first one and gets the same dial, and the phone dials once.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `number` | body | `string` | yes | at least 1 character | The number to dial, of at most `dial_number_characters`. Write it with its country code, as in `+82 10 0000 0001`, or in the national form of the operator's country, as in `010-0000-0001`. Spaces, hyphens, dots and brackets do not count. With its country code, the number has at most 15 digits. A number that has no country code and starts with no `0`, such as `1588-0000`, is dialed as it is written, and only for a client that dials allowed numbers only. |
| `client_key` | body | `string` | yes | at least 1 character | The key that your client gives this one call, of at most `client_key_characters`. A repeated `client_key` with the same number, however it is written, returns the dial that exists and dials nothing. The same `client_key` with another number is refused with `idempotency_conflict`. Another client may use the same key. |

Answers 200 with [`dial`](#shape-dial).

For example:

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "number": "+821000000001",
  "state": "placed",
  "call": "c9",
  "reason": null
}
```

### `GET /v1/dials/{id}`

Returns one dial that your client sent. The service keeps a dial across its restarts.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the dial. |

Answers 200 with [`dial`](#shape-dial).

For example:

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "number": "+821000000001",
  "state": "unknown",
  "call": null,
  "reason": null
}
```

## Kinds

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `null` | the JSON null |

A linked name is a [shape](#shapes) or a string with one of the listed values.

## Shapes

### Shape `call`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | yes |  | The name of the call in every request. No other call gets it. |
| `number` | `string` or `null` | yes |  | The number of the other party, with its country code as in `+821000000001`, or a number that has none, such as `15880000`. It is null in the state `withdrawn`, and may be null in any state when the phone shows no number that the service can read. A caller can forge a number, so it does not prove who speaks. For a call that a client placed, it is the number that was dialed. |
| `caller` | [`caller`](#values-of-caller) or `null` | yes |  | Whether the operator allowed the number, as of now. It is null in the state `withdrawn`. An older service does not send it, and shows only calls of allowed numbers. |
| `state` | [`state`](#values-of-state) | yes |  | Where the call is now. |
| `held_by` | [`held_by`](#values-of-held_by) or `null` | yes |  | Which client holds the call now, or null when no client does. The holder can change. When it is no longer `you`, stop, and end nothing. On a call that ended, it says who held it at the end, and gives no right. After a restart of the service, no client holds the calls from before. One that you held can show up again with null. It is not yours, and it is ended soon. |
| `why` | [`why`](#values-of-why) or `null` | yes |  | What ended the call. It is null until the call ended. |

### Shape `calls`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `calls` | list of [`call`](#shape-call) | yes |  | Every call that you may see and that is not over. |

### Shape `dial`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | yes |  | The name of the dial in `GET /v1/dials/{id}`. The service makes it up. |
| `number` | `string` | yes |  | The number that the service dials, with its country code as in `+821000000001`, however the request wrote it. A number that has no country code, such as `15880000`, is here without one. |
| `state` | [`dial_state`](#values-of-dial_state) | yes |  | What became of the dial. |
| `call` | `string` or `null` | yes |  | The `id` of the call in the state `placed`, and null in every other state. |
| `reason` | [`dial_reason`](#values-of-dial_reason) or `null` | yes |  | Why no call was placed in the state `failed`, and null in every other state. |

### Shape `error`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `error` | `string` | yes |  | The name of the error, one of [the errors](#errors). |

### Values of `caller`

| Value | Meaning |
| --- | --- |
| `listed` | The operator allowed the number of the other party. |
| `stranger` | The operator did not allow the number, or took it off the list, or the service cannot read a number. You see such a call only where the operator lets clients have the calls of strangers, or when you hold it already. The call of a number that the operator blocked never rings for you. |

### Values of `state`

| Value | Meaning |
| --- | --- |
| `dialing` | A client placed the call, and the other party has not picked up. The client that placed it holds it. An older service has no such state. |
| `ringing` | The phone rings. The call can be answered when `held_by` is null. |
| `active` | The two sides are connected. When `held_by` is null, no client has the call, such as when a person at the phone answered it. |
| `ended` | The call is over, and `why` says what ended it. Only a call that ended with `owner` may ring again under the same `id`. |
| `withdrawn` | You may no longer see the call, for example because the operator denied or blocked its number. This says nothing about the call or its holder. The event comes with the next change of the call, so requests can answer `not_found` before it. You may see the call again later, and no event has to say so. |

### Values of `held_by`

| Value | Meaning |
| --- | --- |
| `you` | The client of this token holds the call. It alone can hear and end the call. A client that the operator lets take calls can take it from you while it is `active`. `held_by` then turns into `another`. While you wait for `answer`, and after its error `unknown`, `you` can turn into null again, also when the call is `active`. You then do not hold the call. |
| `another` | Another client holds the call or is taking it. While the call rings, the phone may still refuse that client. An event then shows `held_by` null, and you may answer the call. An older service sends no such event. While the call is `active`, a client that the operator lets take calls can open the audio with `take=true`. |

### Values of `dial_state`

| Value | Meaning |
| --- | --- |
| `sent` | The service wrote the dial down and sent it to the phone. No answer has come yet. You see this state only with `GET /v1/dials/{id}`, while the request that placed the dial waits. |
| `placed` | The phone placed the call, and `call` names it. The state stays, also when the call is over. |
| `failed` | No call was placed, and `reason` says why. The service does not try again. You may place a new dial with a new `client_key`. |
| `unknown` | No answer came from the phone, or the service started again while it waited. The phone may have placed the call, or may place it later. The service never dials for this dial again, and it ends the call of this dial when it shows. Do not place the same call again without a person or a new reason, because the other party's phone may ring twice. |

### Values of `dial_reason`

| Value | Meaning |
| --- | --- |
| `busy` | The phone had a call, which may be one that no event tells you of. |
| `not_connected` | The service or the program that owns the phone did not reach the phone. |
| `no_audio_link` | The audio of the phone does not reach the host. |
| `not_enabled` | The operator did not let this phone place calls. |
| `rejected` | The phone, or the program that owns it, refused to dial, such as for an emergency number. |

### Values of `why`

| Value | Meaning |
| --- | --- |
| `client` | A client ended the call, with a request or over the WebSocket. |
| `remote` | The other party hung up, or gave up ringing. |
| `unattended` | The client that held the call had no WebSocket in time. |
| `time_limit` | The time of the client that held the call was over. `seconds_left` counts it down. For a call that a client placed, the other party may also not have picked up in the time that the operator gives a call to ring. |
| `audio_link` | The audio between the phone and the host was lost, or none came for too long. |
| `link` | The link between the phone and the host was lost. |
| `owner` | The service lost the program that owns the phone. A call that still rings comes back with an event in the state `ringing`. A call that a client held is ended. |
| `other` | Something else ended the call, such as a person at the phone. |

## The WebSocket

- The service speaks no subprotocol and no compression.
- The service refuses the handshake with an HTTP status and [an error](#errors) in place of 101.
- You have one WebSocket for a call. When you open a second one, the service closes the first with 4001. After a change of your network you need not wait for the old connection to die.
- With `take=true`, you hold the call from the moment the service takes it. The service closes the WebSocket of the client that held it with 4005, drops the audio of that client that has not left, and then opens yours. The handshake can still be refused after that, such as with `no_audio_link`. `held_by` then shows `you`, and [the rule for opening it again](#when-to-open-it-again) holds.

### When to open it again

- After a handshake that was refused with 401, 404 or 426, after `ended`, and after the close codes 4001 and 4005, stop. When you closed the WebSocket yourself, the call goes on. Open the next one in the way that follows, unless you have it already.
- After any other refusal or close code, also one that you do not know, after a handshake without a reply, and after a connection that broke without a code, read the call with `GET /v1/calls/{id}`. When no reply comes or the connection is refused, send that request again. Wait at most two seconds for each reply, also for that of the handshake, because `reopen_seconds` run on. While `held_by` is `you` and `state` is not `ended`, open the WebSocket again, without `take`. With it, you would take the call back from a client that took it from you meanwhile. In any other case, stop. Do not count `reopen_seconds` yourself, because the service may not have begun to. When you have tried for longer than that, the phone may be out of reach. Go on with a pause of one second, for as long as the call shows `you`. To give the call up, stop. The service then asks the phone to end it.
- A WebSocket that you open again begins anew. Wait for its `start`, take its `rate`, and send again what the other party still has to hear. What the other party said while you had no WebSocket is lost.
- A handshake with `take=true` that was refused with `not_active` or `ending` took nothing. [The errors](#errors) say when to try it again.
- To notice a connection that died without a sign, send WebSocket pings of your own, which the service answers. Missing audio is no proof, because a call of a person at the phone stops it too.

### Audio

- A binary message is audio in both directions: signed 16-bit little-endian samples of one channel, without a header. The number of samples a second is the `rate` of `start`.
- A message holds whole samples, so its number of bytes is even. Its length is free below `message_bytes`.
- You may send audio faster than it is spoken, up to `unsent_audio_seconds` ahead. The service plays it in order, and plays silence when it has none.
- Audio that has not left for the phone when the WebSocket closes is lost, and so are its marks.
- When a person at the phone has a call of their own, the audio pauses once the program that owns the phone notices it. Some audio can still pass before that. The WebSocket stays open. What you send waits, with its marks, and `seconds_left` runs on.

### Messages

A text message is a JSON object. Its `type` is the name of the message, and the fields listed stand beside it.

#### Message `start` to the client

The call carries audio from now on. It comes on each WebSocket, unless the call ends or the WebSocket closes first. Wait for it before you send anything but `end`. A message that you do not know may come before it.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `rate` | `integer` | yes |  | The samples a second, in both directions, such as 8000 or 16000. The call decides it, so read it from each `start`. |
| `seconds_left` | `integer` | yes | at least 0 | The whole seconds, rounded down, that were left to you as the holder of the call when this `start` was sent. Whoever holds the call, they count from its answer. The first take of a call can add time, and no later one does. 0 says that less than a second is left or that the service is hanging up. The time runs on while you have no WebSocket, and the newest `start` counts. The call can end sooner for another reason. |

```json
{
  "type": "start",
  "rate": 16000,
  "seconds_left": 178
}
```

#### Message `mark` to the client

A mark that you sent comes back. All audio that you sent before it has left for the phone, or `clear` dropped it. The mark does not say that the other party heard the audio. Marks come back in the order in which you sent them.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `name` | `string` | yes |  | The name that you gave the mark. |

```json
{
  "type": "mark",
  "name": "greeting"
}
```

#### Message `ended` to the client

The call is over. It is the last message, and the service then closes the WebSocket with 1000.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `why` | [`why`](#values-of-why) | yes |  | What ended the call. |

```json
{
  "type": "ended",
  "why": "remote"
}
```

#### Message `mark` to the service

Asks the service to send this mark back once the audio before it has left for the phone. Send it after a sentence to learn how much of your audio still waits. A mark without waiting audio before it comes back at once.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `name` | `string` | yes |  | Any text of at most `mark_name_bytes` in UTF-8. Two marks may have the same name. |

```json
{
  "type": "mark",
  "name": "greeting"
}
```

#### Message `clear` to the service

Drops the audio that you sent before it and that has not left for the phone. The marks in that audio come back at once. Send it when the other party interrupts you. Audio that you send after it is played.

```json
{
  "type": "clear"
}
```

#### Message `end` to the service

Hangs up. It does not wait for audio that has not left. The service sends `ended` when the call is over.

```json
{
  "type": "end"
}
```

### Close codes

| Code | Reason | What happened, and what you do |
| --- | --- | --- |
| 1000 | `ended` | The call is over, and `ended` came before. When you closed the WebSocket yourself, the code only confirms that. It then has no reason, and the call goes on for `reopen_seconds`. |
| 1002 |  | You sent a frame that breaks the WebSocket protocol. Correct the client. |
| 1007 |  | You sent a text message that is not UTF-8. Correct the client. |
| 1008 |  | You sent a message that is not listed here, a mark whose name is over `mark_name_bytes`, an odd number of bytes, or something other than `end` before `start`. The reason is a sentence for a person. Do not repeat the message. |
| 1009 |  | You sent a message of `message_bytes` or more. A client that still sends may see a broken connection in place of the code. Send shorter messages. |
| 4001 | `replaced` | A newer WebSocket took the place of this one, even if the service then refused the newer one. The program that opened it goes on. If this one opened another, two programs that share a token would take the call from each other without end. |
| 4002 | `too_much_audio` | More of your audio than `unsent_audio_seconds` has not left. Send less ahead. |
| 4003 | `audio_lost` | The audio of the call broke off, and the service knows of no end of the call. You may have sent more marks than `waiting_marks`, the rate of the call may have changed, the phone may be out of reach, or it may have refused your answer. |
| 4004 | `too_slow` | You did not take a message for `slow_reader_seconds`. The code may not reach you, because the connection is full. Read without a pause. |
| 4005 | `taken` | Another client took the call, and you no longer hold it. The other party stays connected to that client. Your audio that had not left is dropped, and its marks do not come back. Do not take the call back without a person or a new reason, because two programs would take it from each other without end. |

## Errors

A request that fails has a status of 400 or more. Its body is `{"error": "<name>"}` with one of these errors. A malformed request and other failures of HTTP itself can have another status and no such body.

| Error | Status | What it means |
| --- | --- | --- |
| `invalid_request` | 400 | The body of the request is not the JSON object that the route takes, or a field is missing, empty or too long. Correct the client. |
| `unauthorized` | 401 | The request has no token, or one that the service does not know. The answer has the header `WWW-Authenticate: Bearer`, and the connection closes. Do not repeat the request with the same token. |
| `dial_not_allowed` | 403 | The operator did not let your client place calls. Nothing was dialed. |
| `number_not_allowed` | 403 | The service does not dial this number for your client, for one of these reasons. The operator blocked the number. The operator lets no client dial the numbers that start as it does. Your client dials allowed numbers only, and the operator did not allow this one. The number has the code of another country than the operator's. The number has no country code, and your client is not one that dials allowed numbers only. Nothing was dialed. The error does not say which reason it is. |
| `not_found` | 404 | There is no such route, no dial of this `id` that your client sent, or no call of this `id` that you may see. The service forgets old calls. After a restart it does not know a call that was `active` before, and it knows a call that still rings only from the moment an event shows it. You may answer that call then. |
| `method_not_allowed` | 405 | The path has no such method. |
| `held_by_another` | 409 | Another client holds the call or is taking it. [`another`](#values-of-held_by) says what you can do. With `take=true`, the operator did not let your client take calls, the service is older than `take`, or one more client took the call while yours opened. Do not repeat that request. |
| `not_held` | 409 | No client holds the call, so there is nothing that you may end or hear. You did not answer it, the phone refused your answer, or a person at the phone was faster. `held_by` can still show `you` for some seconds. |
| `not_ringing` | 409 | The call does not ring, so it cannot be answered. A person at the phone may have answered it. |
| `not_active` | 409 | You cannot take the call yet. It rings, or the phone has not confirmed the answer of the client that holds it. An event comes when that changes. Try again then. |
| `ending` | 409 | You cannot take the call, because the client that holds it or the service is ending it. An event says when it is over. When the call is still `active` after `ending_seconds`, you may try again. |
| `ended` | 409 | The call is over. `GET /v1/calls/{id}` says why. |
| `busy` | 409 | For `answer`, the phone is busy with a call, which may be one that no event tells you of. Try again every few seconds while this one rings, and no sooner when an event shows it. For the audio, an earlier connection for the call has not closed yet. For a dial, the service knows of a call that is not over or sends another dial, and nothing was dialed. Try again when that call is over. |
| `idempotency_conflict` | 409 | Your client used this `client_key` before for another number. Nothing was dialed. Make up a new `client_key` for a new call. |
| `invalid_number` | 422 | The service cannot read `number` as a phone number. Nothing was dialed. |
| `dial_limit` | 429 | The clients together placed as many calls in the last 24 hours as the operator lets them. Nothing was dialed. A dial that `failed` does not count. |
| `upgrade_required` | 426 | The request for the audio is no WebSocket handshake that the service can take. |
| `rejected` | 502 | The phone, or the program that owns it, did not act on the request. After `answer`, you do not hold the call, and you may try again while it rings and nobody holds it. After `end`, you may try again. |
| `no_audio_link` | 503 | The audio of the phone does not reach the host. After `answer`, you do not hold the call, and you may try again while it rings and nobody holds it. |
| `not_connected` | 503 | The service does not reach the phone now, or does not know yet who answered the call. Nothing was done, and nothing was dialed. Try again after a second. |
| `unknown` | 504 | No answer came from the phone, and it may have acted. After `answer`, you hold the call for now, until an event shows `held_by` null. If the call still rings then, you may answer it again. Before that, `answer` brings the same error while the call rings. After `end`, read the call after some seconds, as after a 200. |

## Limits

The name of a limit ends with its unit, or says what the limit counts.

| Limit | Value | Meaning |
| --- | --- | --- |
| `reopen_seconds` | 5 | The time to open the WebSocket. It runs from the moment the phone took your answer, which can be before the reply reaches you, or from the end of the last WebSocket of the call. For a call that you placed, it does not run while the call is `dialing`, and begins when the other party picks up. After a take, that is the WebSocket of the client that held the call, so you have only what is left when it had closed before. Only an open WebSocket stops the time, not a repeated `answer`, not a take, and not a refused handshake. When it is over, the service asks the phone to end the call, with `unattended`. While the phone is out of reach, the service repeats that and the call stays as it is. |
| `ending_seconds` | 5 | The time after an `end` that brought a 200 or `unknown` in which nobody can take the call. When the call goes on after it, the `end` had no effect. After any other error of an `end`, the call can be taken at once. |
| `mark_name_bytes` | 64 | The most bytes of UTF-8 in the name of a mark. |
| `waiting_marks` | 1000 | The most marks that may wait for their audio to leave. |
| `message_bytes` | 1048576 | A message to the service has fewer bytes than this. |
| `unsent_audio_seconds` | 50 | The most audio that may wait to leave for the phone. |
| `slow_reader_seconds` | 3 | The longest time that a message to you may wait for room in the connection. |
| `ping_seconds` | 5 | The service sends a WebSocket ping when nothing came from you for this time. Most libraries answer it while the program reads. |
| `pong_seconds` | 2.5 | The time in which something must come from you after a ping. The service then drops the connection without a close code. |
| `keep_alive_seconds` | 15 | The time without an event after which the event stream sends the comment line `: keep-alive`. A stream that brings nothing for much longer is lost. Open it again. |
| `unread_events` | 100 | The events that may wait for a client that does not read them. When so many wait and one more comes, the service ends the stream after them. The events with which a stream begins all come, also when they are more. |
| `remembered_calls` | 100 | The calls that ended and that `GET /v1/calls/{id}` still knows. |
| `idle_connection_seconds` | 60 | The service closes an HTTP connection that brings no whole request for this time. |
| `dial_number_characters` | 40 | The most characters in the `number` of a dial, with its spaces and hyphens. |
| `client_key_characters` | 200 | The most characters in the `client_key` of a dial. |
