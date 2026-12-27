# The API of the call service

This page is generated from [`contract/public/calls-api.json`](../../contract/public/calls-api.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## What a client does

1. Get the address of the service and a token from the operator. Send `Authorization: Bearer <token>` with every request, also for the event stream and the WebSocket. The service speaks HTTP/1.1 without TLS. Programs that share a token are one client.
2. Open `GET /v1/events` and keep it open. The first event, `calls`, lists the calls that are on and brings `run`. A `call` event follows for each change. For each call, keep what has the larger `run` and `rev`, as [Revisions](#revisions) says. When the stream ends or its request fails, open it again, but not after `unauthorized`.
3. To answer a call whose `state` is `ringing` and whose `held_by` is null, make up a `client_key` and send `POST /v1/calls/{id}/answer` with `run` and the key. Read on in the events while you wait. You hold the call when the newest that you know of it shows your key as `hold_key`, a `hold` that is not null, and a `state` that is not `ended`. For another try, make up a new key.
4. Open the WebSocket `GET /v1/calls/{id}/audio` with `run` and that `hold` at once, also while the call still rings. You have [`reopen_seconds`](#limits). When the service refuses or closes the WebSocket, follow [the rule for opening it again](#when-to-open-it-again).
5. Wait for `start`. Then send audio at its `rate`, and read what arrives without a pause.
6. To hang up, send [`mark`](#message-mark-to-the-service) after your last audio. When it comes back, wait about half a second, because that audio is still on its way to the other party. Then send `end`, and read on until `ended`. Stop waiting for the mark when the WebSocket closes. Without a WebSocket, send `POST /v1/calls/{id}/end` with `run` and your `hold`.
7. To give up an `answer` or a take whose `hold` you do not know, send `POST /v1/calls/{id}/end` with `run` and its `client_key`. [To give up a request](#to-give-up-a-request) says which answer means that you are done.
8. To turn away a call that rings and that nobody holds, send `POST /v1/calls/{id}/decline` with `run`.
9. To place a call, when the operator lets your client dial, make up a `client_key` and send `POST /v1/dials` with the number and the key. When no reply reaches you, send the same request again. The call that shows your key as `dial_key` is the call of your dial. You hold it while it shows the key as `hold_key` too, with a `hold` that is not null. Open its WebSocket then, and go on as with a call that you answered.

## How the API may grow

- The version of the API is `/v1` in each path. Until the first release, `/v1` may change in any way. The service, its clients and the program that owns the phone are deployed together from one revision, and the copy of this page in that revision is the one that holds.
- From the first release on, the service may get new routes, fields, events, message types, errors, close codes, and values of `state`, `held_by`, `why` and `caller` under `/v1`. A limit changes under `/v1` only so that a client that keeps to this page still works. A removed or renamed name, another meaning, or a new demand on a request comes under `/v2`.
- Ignore a field, an event and a message type that you do not know.
- A call in a `state` that you do not know is not ringing, and you cannot answer it. It is not over either. Wait for its next event.
- A dial in a `state` that you do not know is not over. Read it again later. Take a `reason` that you do not know for `rejected`.
- Take a `held_by` that you do not know for `another`, a `why` that you do not know for `other`, and a `caller` that you do not know for `stranger`.
- Take an error that you do not know by its status. After a status below 500, do not repeat the request unchanged. After 500 or above, the phone may have acted, so look before you go on. Take the call that the error brings, or read it with `GET /v1/calls/{id}`. After a `POST /v1/dials` you may know no call yet, so send it again, or read `GET /v1/dials` with its `client_key`. Do the same after a status of 400 or more that has no JSON body. The event stream is an exception: ask for it again after any status but 401. A refused WebSocket and a close code that you do not know have [a rule of their own](#when-to-open-it-again).
- When a request failed or its connection ended, wait about half a second before you send it again. This holds for the event stream and the WebSocket too. Where this page gives another time, use that one.
- The service ignores a field that it does not know, in a body, in a query and in a message. It answers a newer route with `not_found` or `method_not_allowed`, and closes the WebSocket with 1008 for a newer message.
- The service may record a call: the audio that you sent, or both sides, as its host set it for your token. No route serves a recording, no field says whether a call is recorded, and a client cannot turn it on or off. Ask the operator of the service.

## Revisions

- `run` names one start of the service, and a later start has a larger one. Since its last start, the service counts the changes of all calls in `rev`. Each change of a call takes the next `rev`, and the call carries the `run` and the `rev` of its last change. Order two pairs by `run` first and by `rev` then. The `rev` of a call can grow by more than one, and a change need not change what you see of the call. So never count events.
- An event, a reply, an error, the list of the calls and the message `held` each show a call with its pair, as it was at the moment of that pair. For each call, keep what has the larger pair and drop the other, in whatever order the two reach you. A reply can be older than an event that came before it, so the status of a reply says nothing of the call as it is now.
- The same pair shows your client the same call. Another client can see the call otherwise at that pair, because `held_by`, `number` and the keys depend on who asks.
- What you see of a call changes only with a new `rev`. That holds for `caller`, for `number`, and for whether you see the call at all, which the operator's list of numbers can change. The service notices a change of that list when it next handles a request for the call, lists the calls, or changes the call. When it notices a change for several calls at once, each takes a `rev` of its own. An event that waits for you still shows what it showed when it was made.
- A call is on for you while you may see it and its `state` is neither `ended` nor `withdrawn`. The list of the calls, in `GET /v1/calls` and in the event `calls`, has every call that is on for you. It carries the `run` and the `rev` of the service at that moment. Each call in it has its own pair, which is not larger. Keep the call by that one.
- The list is complete for its pair. A call that it lacks was not on for you at that pair, also a call that you have never seen. Remember the list with the largest pair. When it lacks a call, drop whatever shows the call as on with a pair that is not larger, whether that came before the list or comes after it. What shows the call with a larger pair is newer than the list, so keep it.
- A list does not say how a call ended. What showed a call as `ended` stays true under a later list, so keep it as history. `GET /v1/calls/{id}` says how a call ended for as long as the service remembers the call and you may see it. A call that ended with `owner` may ring again under its `id`, with a larger pair. What you knew of its end is then history too.
- An error carries the `run` and the `rev` of the service at the moment of the refusal. That pair is the pair of no call. When the error brings the call, keep the call by the call's own pair. An error whose `call` is null says nothing of a call, unless it is `not_found`.
- `not_found` for a call says that the service had no call of this `id` that you might see, at the pair of the error. Order it as a list that lacks this one call. It does not say why, or how the call ended. It says nothing of any other call. A `not_found` for a dial or for a path says nothing of any call.
- A `run` that is larger than the one you know says that the service started again, whatever brings it. [What outlives a restart](#what-outlives-a-restart) says what to drop then. Ignore whatever comes with a smaller `run`. `unauthorized` has null as `run`, and says nothing of the service.

## Holds and keys

- A hold is the right of one request to hear and to end one call. A call has one hold or none. An `answer`, a take and a dial each make one. A hold is over when another request takes the call, when the phone does not take the `answer`, when the call ends, and when the service starts again.
- The service gives each hold a value, `hold`, that no other hold has, in this run or in another. Only the client that holds the call sees it, and the service takes it from no other client. A request with an earlier `hold` ends nothing and hears nothing, also when your client holds the call again.
- You hold a call when the newest that you know of it says three things: its `state` is not `ended`, its `hold` is not null, and its `hold_key` is the key of a request that your program sent. Nothing else says so. A reply with the status 200, the message `held`, the error `unknown` and a dial can each be older than what you know. `held_by` is `you` for every program with your token. On a call that ended, `held_by` and `hold_key` say who held it last.
- A `client_key` is a name that your program makes up for one request: one try to answer a call, one take, or one dial. Make it up at random, for example as a UUID, so that no other program with your token makes up the same one. Send an `answer`, a take or a dial again only when no reply reached you, and then unchanged, with the same key and the same `run`.
- The service reads a key together with your client and, for an `answer` and a take, with the call. Two requests with one key for one call are one request that came twice, also when one is an `answer` and the other a take. The key of a dial counts as a key of the call that the dial placed. The same key for another call or for another dial is another request.
- The service makes at most one hold for a key. While that hold is the hold of the call, the same request returns it and changes nothing. After that the key is used up, and the request makes no hold, however late it arrives. A request that the service refused before it made a hold has not used up its key. The service remembers the used keys of a call for as long as it runs, also after it forgot the call and when the call rings again.
- A request that acts on a call carries the `run` of what you know of the call: `answer`, `end`, `decline`, and the request for the audio. In any other run the service answers `another_run` and does nothing. So a request from before a restart does nothing after it. A dial carries no `run`, because the dials and their keys outlive a restart.
- The call of a dial shows the key of the dial as `dial_key` to the client that sent the dial, whoever holds the call later. Nothing else says that a call is the call of your dial. The dial makes the first hold of the call, with the same key as `hold_key`. When another request takes the call, `hold_key` changes and `dial_key` stays. So `dial_key` never says who holds the call.
- A dial is no call. It has no `rev`, so nothing orders it against what you know of its call. Its `hold` was the hold of the call when the service wrote the answer. Use it, with the `run` of the dial, to open the WebSocket before an event showed you the call. When that hold is over, the service refuses it with `not_held`, and nothing happens. Once you know the call, go by the call.
- A second program with your token sees what your program sees, also each `hold` and each key. Do not use a `hold` beside a `hold_key` that your program did not send. To go on with a call that another program with your token holds, take the call with a key of your own. That needs no right from the operator. The earlier hold is then over, and its WebSocket closes with 4005.

## Ends

### To give up a request

An `end` with a `client_key` ends the hold that the key made, whether an `answer`, a take or a dial brought it. When the key holds nothing, the service uses it up, so that the request that you gave up makes no hold when it arrives later. This cancels no dial that has placed no call yet. The answer says what is left to do:

| Answer | What it says |
| --- | --- |
| `not_held` | The key holds nothing, and never will. You are done. |
| 200, and the call is over | You are done. The key makes no hold when the call rings again. |
| 200, and the call goes on, or `unknown` | You are done. The service asks the phone again until the call is over, and nobody gets the call meanwhile. The call shows the key as its `hold_key` until then, or until the phone says that it never took the `answer`. The key makes no second hold. |
| `another_run` | The service started again, and refuses the request that you gave up. You are done. |
| `not_found` | The service shows you no such call, and has used up no key. It refuses the request that you gave up in the same way for as long as that lasts. When the call shows again, send the `end` again. |
| Any other error, or no reply | Nothing is certain. Send the `end` again. |

### When a take and an end meet

The service handles the requests for one call one after the other. When a take comes before an `end`, the `end` names an earlier hold and gets `not_held`, and the phone hears nothing of it. When the `end` comes first, the service refuses the take, because an `end` that the phone already has would end the call of the new holder. An end belongs to the call and not to its hold. So a `decline` counts as an `end` here, an `answer` is refused as a take is, and a call that rings is no exception:

| The `end` | An `answer` or a take |
| --- | --- |
| Waits for the phone's word on the `answer` that made its hold | Gets `ending` until that word comes. The service then judges the `end` again. When the phone did not take the `answer`, the hold is over, the `end` gets `not_held`, and the call is free again |
| Is on its way to the phone | Gets `ending` until the service has the phone's word |
| Brought an error other than `unknown`, and no earlier one brought 200 or `unknown` | Is free again at once |
| Brought 200 or `unknown` | Gets `ending` until the call is over, because the service asks the phone again until then. The hold does not matter: this holds also when the phone says meanwhile that it never took the `answer`, and when the call ends with `owner` and rings again in the same run |
| Came over the WebSocket, or from the service itself, such as when the time is over | Gets `ending` until the call is over, because the service asks the phone again until then. The call is free again only when the phone says that it never took the `answer`, and has refused each of these ends too |

## What outlives a restart

- The service keeps `run`, the operator's list of numbers, and each dial with its `client_key` and what became of it on its disk. These outlive a restart. For the operator alone, it also keeps who held which call, and what its host has it record of calls. No route serves that.
- A restart ends everything else: the calls and their `rev`, each hold, each `client_key` of an `answer` or of a take, and every WebSocket and event stream.
- `run` rises at each start, and no two starts show the same one. So you may keep the largest `run` that you saw, also while your own program starts again, and order by it. One case breaks this: the operator lost the disk of the service while the clock of its host was wrong. A later `run` can be smaller then. So when your program keeps the `run` on a disk, give the operator a way to make it forget.
- When you learn a larger `run`, drop every call and every `hold` that you knew, and stop waiting for each `answer`, take, `end` and `decline` that you sent. The service refuses them in the new run, so do not send them again. Decide anew from what the new run shows. Keep the `client_key` of a dial whose reply you still wait for, because the same request still returns that dial.
- After a restart, the service answers `not_found` for a call until it has learned of the call from the phone. A call that still rings then shows without a holder, and can be answered. A call that a client held before is not served any more, and the service ends it. Until it learns that a client had answered that call, it may show the call as `ringing` without a holder. An `answer` to it gets `busy`, and a `decline` ends it. A dial that was `sent` is `unknown`, and so is one whose result the disk had not taken. A dial that was `placed` keeps the `id` of its call, which the service may no longer know.
- An `end` and a `decline` do not outlive a restart in the service, but the phone may still have one. It then ends the call also after a client answered the call in the new run, with `other` as `why`.

## The order of the checks

The service goes through this table from the top, and the first row that fits a request gives its answer. So a request that would fail several checks has one answer, and the same request gets the same answer while nothing changed. A take is a request for the audio with `take=true`.

|  | Requests | When | Answer |
| --- | --- | --- | --- |
| 1 | every | The token is missing, or the service does not know it | `unauthorized` |
| 2 | every | The service has no such path | `not_found` |
| 3 | every | The path has no such method | `method_not_allowed` |
| 4 | audio | The request is no WebSocket handshake | `upgrade_required` |
| 5 | every | The body, the query or a field is not what the route takes | `invalid_request` |
| 6 | `answer`, `end`, `decline`, audio | `run` is not the `run` of the service | `another_run` |
| 7 | every one with the `id` of a call | The service knows no call of this `id` that you may see | `not_found` |
| 8 | `end`, `decline` | The call is over | 200 with the call, and the phone is asked nothing |
| 9 | `answer`, audio | The call is over | `ended` |
| 10 | `answer` | Its key made the hold that the call has | The answer of the first request. While that one is under way, this one waits for it and brings the very same answer. After that it brings the same status or error, with the call as it is now |
| 11 | take | Its key made the hold that the call has | It takes nothing, and opens the WebSocket of that hold |
| 12 | `answer`, take | Its key is used up | `not_held` |
| 13 | `answer`, take | The call is [being ended](#when-a-take-and-an-end-meet) | `ending` |
| 14 | `end` with a `client_key` | Its key did not make the hold that the call has | `not_held` |
| 15 | `answer`, `decline` | The call does not ring | `not_ringing` |
| 16 | `answer`, `decline` | A client holds the call or is answering it | `held_by_another` |
| 17 | `end` and audio with a `hold` | The call has another hold or none, or another client has the hold | `not_held` |
| 18 | take | Nobody holds the call | `not_held` |
| 19 | take | Another client holds the call, and yours may not take calls | `held_by_another` |
| 20 | take | The call is not `active`, or the phone has not said yet whether it took the `answer` | `not_active` |
| 21 | `POST /v1/dials` | Your client has a dial with this key | That dial, or `idempotency_conflict` when its number is another |
| 22 | `POST /v1/dials` | Your client may not dial | `dial_not_allowed` |
| 23 | `POST /v1/dials` | The service cannot read the number | `invalid_number` |
| 24 | `POST /v1/dials` | Your client may not dial this number | `number_not_allowed` |
| 25 | `POST /v1/dials` | The service does not reach the program that owns the phone | `not_connected` |
| 26 | `POST /v1/dials` | The service knows of a call that is not over, or sends another dial | `busy` |
| 27 | `POST /v1/dials` | The clients dialed as often in 24 hours as the operator lets them | `dial_limit` |
| 28 | `GET /v1/dials`, `GET /v1/dials/{id}` | Your client has no such dial | `not_found` |
| 29 | `answer`, `end`, `decline`, audio | The phone, the program that owns it, or the audio link does not do what was asked | `not_connected`, `busy`, `no_audio_link`, `rejected`, `unknown`, `not_ringing` for an `answer` or a `decline`, or `not_held` for an `end` or the audio |

- An `end` with a `client_key` uses up its key once the service has found the call, whatever row gives the answer.
- The last row comes after the service has acted. An `answer` made its hold, and loses it with each of these errors but `unknown`. You may then answer again with a new `client_key`, while the call rings and nobody holds it. A take made its hold, and keeps it.
- An error of `POST /v1/dials` made no dial, and nothing was dialed. One more error is in no row: when the disk of the service does not take the dial, the request gets 500 without a JSON body, after at most some seconds. You may send it again.
- When the call ended while a request waited for the phone, the rows for a call that is over give the answer.
- The answer to a request that waited shows the call as it was when the service decided that answer: when the phone's word reached the service, or when the time to wait for it was over.
- Two `end` requests for one hold, or two `decline` requests for one call, are two requests. Each gets an answer of its own, and the phone ends the call once.

## Routes

| Route | Needs a token | Answers |
| --- | --- | --- |
| [`GET /v1/events`](#get-v1events) | yes | 200 |
| [`GET /v1/calls`](#get-v1calls) | yes | 200 |
| [`GET /v1/calls/{id}`](#get-v1callsid) | yes | 200 |
| [`POST /v1/calls/{id}/answer`](#post-v1callsidanswer) | yes | 200 |
| [`POST /v1/calls/{id}/end`](#post-v1callsidend) | yes | 200 |
| [`POST /v1/calls/{id}/decline`](#post-v1callsiddecline) | yes | 200 |
| [`GET /v1/calls/{id}/audio`](#get-v1callsidaudio) | yes | 101 |
| [`POST /v1/dials`](#post-v1dials) | yes | 200 |
| [`GET /v1/dials`](#get-v1dials) | yes | 200 |
| [`GET /v1/dials/{id}`](#get-v1dialsid) | yes | 200 |

### `GET /v1/events`

Streams the calls as server-sent events and stays open. Read the name of an event before its data. The first event is `calls`, the list of the calls as `GET /v1/calls` returns it. After it comes every change since the pair of that list, so no change falls between the two. A `call` event carries the whole call. The stream does not repeat what you missed, and it reads no `Last-Event-ID`. When your own `answer` for a call failed and an event shows the call without a holder again, wait half a second before you answer it again. Two clients would otherwise answer in turn without a pause.

The request needs `Authorization: Bearer <token>`.

Answers 200 with server-sent events, as `text/event-stream`:

| Event | `data` |
| --- | --- |
| `calls` | [`calls`](#shape-calls) |
| `call` | [`call`](#shape-call) |

The `data` of the event `calls`, for example:

```json
{
  "run": 1767225600,
  "rev": 41,
  "calls": [
    {
      "id": "c7",
      "run": 1767225600,
      "rev": 41,
      "number": "+821000000001",
      "caller": "listed",
      "state": "ringing",
      "held_by": null,
      "hold": null,
      "hold_key": null,
      "dial_key": null,
      "why": null
    }
  ]
}
```

The `data` of the event `call`, for example:

```json
{
  "id": "c7",
  "run": 1767225600,
  "rev": 42,
  "number": "+821000000001",
  "caller": "listed",
  "state": "ringing",
  "held_by": "you",
  "hold": "9f3c1e7a5b2d4c68a0e1f2d3c4b5a697",
  "hold_key": "b1f0c3a2-7d4e-4a19-9c55-0e6f2a8d3b71",
  "dial_key": null,
  "why": null
}
```

### `GET /v1/calls`

Lists the calls that are on for you.

The request needs `Authorization: Bearer <token>`.

Answers 200 with [`calls`](#shape-calls).

### `GET /v1/calls/{id}`

Returns one call as it is at the moment of the answer, also one that ended, for as long as the service remembers it.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |

Answers 200 with [`call`](#shape-call).

### `POST /v1/calls/{id}/answer`

Answers a ringing call that nobody holds, and makes [a hold](#holds-and-keys) for your `client_key`. Set the timeout of the request to a minute, because the phone may be slow. The hold begins when the service takes the request, before the phone has answered, and the events show it from then on. A 200 says that the phone took the request. The call may still be `ringing`, and an event says when it is `active`. When the phone does not take the request, the hold is over, and the request answers an error. When no reply reached you, send the request again, unchanged. [The order of the checks](#the-order-of-the-checks) says what it answers then.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `run` | body | `integer` | yes | at least 1 | The `run` of what you know of the call. |
| `client_key` | body | `string` | yes | at least 1 character | The key that your program gives this one try, of at most `client_key_characters`. |

Answers 200 with [`call`](#shape-call).

### `POST /v1/calls/{id}/end`

Hangs up a call that you hold. Set the timeout of the request to a minute. Name the hold by its `hold`, or by the `client_key` of the request that made it. The service acts only when that hold is the hold of the call at the moment it handles the request. So an `end` that names an earlier hold declines no call that rings, which [`decline`](#post-v1callsiddecline) does. A 200 says that the phone took the request, or that the call is over already. An end is not taken back. After a 200, and after the error `unknown`, the service asks the phone again until the call is over, and no request gets the call any more. That holds also when the phone then says that it never took your `answer`. The hold is over then, and the call that rings on is declined for everybody. An event says when the call is over. After `rejected` or `not_connected`, the call goes on as before, and you may send the request again. When an earlier `end` brought 200 or `unknown`, that one still stands. When no reply reached you, send it again too. [Ends](#ends) says how to give up a request, and what a take does beside an `end`.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `run` | body | `integer` | yes | at least 1 | The `run` of what you know of the call. |
| `hold` | body | `string` | no | at least 1 character | The `hold` of the call. Leave it out with `client_key`. |
| `client_key` | body | `string` | no | at least 1 character | The key of the `answer`, the take or the dial that made the hold. Leave it out with `hold`. |

Answers 200 with [`call`](#shape-call).

### `POST /v1/calls/{id}/decline`

Declines a call that rings and that no client holds. Set the timeout of the request to a minute. The service passes the request on only while the call rings without a holder, so it ends no call that a client holds. An `answer` that comes after this request gets `ending`, unless the phone refuses this one. A call that becomes active on the way ends all the same. A 200 says that the phone took the request, or that the call is over already. After a 200, and after the error `unknown`, the service asks the phone again until the call is over. An event says when, with `client` as `why`. When no reply reached you, send the request again. The request names no one time that the call rings: when a call that ended with `owner` rings again, a `decline` that is late declines it.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `run` | body | `integer` | yes | at least 1 | The `run` of what you know of the call. |

Answers 200 with [`call`](#shape-call).

### `GET /v1/calls/{id}/audio`

Opens the WebSocket that carries the audio of a call. With `hold`, it carries the audio of the hold that you have. With `take=true` and a `client_key`, the request first takes the call from its holder and makes a new hold for your key. You then hold the call as if you had answered it, and the other party stays connected. You take a call from another client only when the operator gave your client that right, and from another program with your token without that right. Take a call only when a person or your program decides to, and once.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `run` | query | `integer` | yes | at least 1 | The `run` of what you know of the call. Write it in digits. |
| `hold` | query | `string` | no | at least 1 character | The `hold` whose audio you open. Leave it out with `take`. |
| `take` | query | `boolean` | no |  | `true` takes the call. Leave it out with `hold`. No other value is taken. |
| `client_key` | query | `string` | no | at least 1 character | With `take=true`, the key that your program gives this one take, of at most `client_key_characters`. Leave it out with `hold`. |

Answers 101 with [the WebSocket](#the-websocket).

### `POST /v1/dials`

Places a call. Set the timeout of the request to a minute. The service writes the dial down before it sends anything to the phone, and then waits for the phone. A 200 brings the dial in the state `placed`, `failed` or `unknown`. A dial that is `placed` made a hold for your `client_key` on its call, which is `dialing` until the other party picks up. The first event of the call can reach you before this reply. When no reply reached you, send the request again with the same `client_key`. It waits for the first one and gets the same dial, also after the operator took your right to dial or changed the list, and the phone dials at most once for the key. When the request that you sent again brings `unauthorized` or `invalid_request`, the service did not look for the key, and the error says nothing of a dial. After any other error than `idempotency_conflict`, the key had no dial at that moment. The first request can still be on its way, and can still dial when it arrives. End its call when you no longer want it. Only your program knows that a request never left it, because no connection was made. Such a request dialed nothing. That is true of this one request. When you had sent it before, read `GET /v1/dials` with its `client_key` to learn what became of the earlier one.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `number` | body | `string` | yes | at least 1 character | The number to dial, of at most `dial_number_characters`. Write it with its country code, as in `+82 10 0000 0001`. You can also write it in the national form of the operator's country, as in `010-0000-0001`, when the service knows the prefix of that form. The operator sets the prefix where the service knows none. Spaces, hyphens, dots and brackets do not count. With its country code, the number has at most 15 digits. Any other number that has no country code and starts with no `0`, such as `1588-0000`, is dialed as it is written, and only for a client that dials allowed numbers only. |
| `client_key` | body | `string` | yes | at least 1 character | The key that your program gives this one call, of at most `client_key_characters`. With a key that your client used before, the service compares the numbers. It reads the new one with the country and the national prefix that the operator had set when the dial was written, so another way to write the same number is the same number. The service did not always keep them, and compares a dial from before that with the ones that are set now. When such a dial brings `idempotency_conflict`, send the `number` that `GET /v1/dials` shows for the key. |

Answers 200 with [`dial`](#shape-dial).

For example:

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "number": "+821000000001",
  "state": "placed",
  "call": "c9",
  "hold": "41d07c9e2ab35f68c1d4e0b7a2963f5d",
  "run": 1767225600,
  "reason": null
}
```

### `GET /v1/dials`

Returns the dial that your client sent with this `client_key`, at once and without dialing. Use it to learn what became of a dial whose reply did not reach you, when you do not want the call placed now. After `not_found`, a request with the key that is still on its way can make that dial later.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `client_key` | query | `string` | yes | at least 1 character | The `client_key` of the dial, of at most `client_key_characters`. |

Answers 200 with [`dial`](#shape-dial).

### `GET /v1/dials/{id}`

Returns one dial that your client sent, at once. The service keeps a dial across its restarts.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the dial. |

Answers 200 with [`dial`](#shape-dial).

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
| `run` | `integer` | yes | at least 1 | The run of the service that shows the call. [Revisions](#revisions) says how to order by it. |
| `rev` | `integer` | yes | at least 1 | The `rev` of the last change of the call that a client can see, in that run. |
| `number` | `string` or `null` | yes |  | The number of the other party, with its country code as in `+821000000001`, or a number that has none, such as `15880000`. It is null in the state `withdrawn`, and may be null in any state when the phone shows no number that the service can read. It can also be null for the call of a [`stranger`](#values-of-caller) that another client holds. A caller can forge a number, so it does not prove who speaks. When it is not null for a call that a client placed, it is the number that was dialed. |
| `caller` | [`caller`](#values-of-caller) or `null` | yes |  | Whether the operator allowed the number, as of this `rev`. It is null in the state `withdrawn`. |
| `state` | [`state`](#values-of-state) | yes |  | Where the call is now. |
| `held_by` | [`held_by`](#values-of-held_by) or `null` | yes |  | Which client holds the call now, or null when no client does. On a call that ended, it says who held it last, and gives no right. |
| `hold` | `string` or `null` | yes |  | The value of the hold when your client holds the call. It is null for every other client, when nobody holds the call, and when the call is over. Send it as it is, read nothing from it, and keep it out of your logs. |
| `hold_key` | `string` or `null` | yes |  | The `client_key` of the request that made the hold, when your client holds the call or held it when it ended. It is null for every other client and when nobody holds the call. |
| `dial_key` | `string` or `null` | yes |  | The `client_key` of the dial that placed the call, for the client that sent that dial. It is null for every other client, and for a call that no dial placed. |
| `why` | [`why`](#values-of-why) or `null` | yes |  | What ended the call. It is null until the call ended. |

### Shape `calls`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `run` | `integer` | yes | at least 1 | The run of the service. |
| `rev` | `integer` | yes | at least 0 | The `rev` of the service at the moment of the list: that of the last change of any call. It is 0 when no call changed since the service started. [Revisions](#revisions) says what it tells you of a call that the list lacks. |
| `calls` | list of [`call`](#shape-call) | yes |  | Every call that is on for you: each one that you may see and that is not over. |

### Shape `dial`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `id` | `string` | yes |  | The name of the dial in `GET /v1/dials/{id}`. The service makes it up. |
| `number` | `string` | yes |  | The number that the service dials, with its country code as in `+821000000001`, however the request wrote it. A number that has no country code, such as `15880000`, is here without one. |
| `state` | [`dial_state`](#values-of-dial_state) | yes |  | What became of the dial. It turns from `sent` into one of the other three once, and then stays for the run. It outlives a restart once the disk of the service took it. A service that stops before that, for example because the disk was full, says `unknown` in its next run in place of `placed` or `failed`. So when an answer with `sent` reaches you after one of the others, it is older. When the disk does not take the dial at all, `POST /v1/dials` gets a 500, and a dial that was `sent` before is `not_found`. |
| `call` | `string` or `null` | yes |  | The `id` of the call in the state `placed`, and null in every other state. |
| `hold` | `string` or `null` | yes |  | The `hold` that the dial made on its call, when the state is `placed` and that hold was still the hold of the call as the service wrote this answer. It is null in every other case, so also once another request took the call, once the call is over, and after a restart. |
| `run` | `integer` | yes | at least 1 | The run of the service that wrote this answer. Send it with the `hold` of this dial. |
| `reason` | [`dial_reason`](#values-of-dial_reason) or `null` | yes |  | Why no call was placed in the state `failed`, and null in every other state. |

### Shape `error`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `error` | `string` | yes |  | The name of the error, one of [the errors](#errors). |
| `run` | `integer` or `null` | yes |  | The run of the service. It is null in `unauthorized`, so that a request without a token learns nothing of the service. |
| `rev` | `integer` or `null` | yes |  | The `rev` of the service at the moment of the refusal, which is the `rev` of no call. It is null in `unauthorized`. |
| `call` | [`call`](#shape-call) or `null` | yes |  | The call of the request as you might see it at the moment of the refusal, with its own `run` and `rev`. It is there when the service found the call and refused the request because of the call or of the phone. It is null in every other case. |

### Values of `caller`

| Value | Meaning |
| --- | --- |
| `listed` | The operator allowed the number of the other party. |
| `stranger` | The operator did not allow the number, or took it off the list or blocked it, or the service cannot read a number. You see such a call only where the operator lets clients have the calls of strangers, or while a client holds it. When that client held the call until it ended, you also see the call after its end. Where the operator does not let clients have the calls of strangers, only the client that holds the call, or that held it last, gets its `number`, and each other client gets null. |

### Values of `state`

| Value | Meaning |
| --- | --- |
| `dialing` | A client placed the call, and the other party has not picked up. The client that placed it holds it. |
| `ringing` | The phone rings. The call can be answered or declined when `held_by` is null. While somebody declines it, an `answer` gets `ending`. |
| `active` | The two sides are connected. When `held_by` is null, no client has the call, and the service ends it. |
| `ended` | The call is over, and `why` says what ended it. Only a call that ended with `owner` may ring again under the same `id`, with a larger pair. |
| `withdrawn` | You may no longer see the call, for example because the operator denied or blocked its number. Every field but `id`, `run`, `rev` and `state` is null, because this says nothing of the call or of its holder. The event comes when the service notices the change of the list. You may see the call again later, and that is a change of the call too. |

### Values of `held_by`

| Value | Meaning |
| --- | --- |
| `you` | Your client holds the call, and `hold` and `hold_key` stand beside it. [Holds and keys](#holds-and-keys) says whether your program does. The holder alone can hear and end the call. While the call is `active`, a client that the operator lets take calls can take it, and so can another program with your token. Until the phone has taken your `answer`, and after the error `unknown`, the hold can also be over because the phone did not take it. `held_by` is then null. On a call that ended, your client held it at the end, and `hold` is null. |
| `another` | Another client holds the call or is answering it. While the call rings, the phone may still refuse that client. An event then shows `held_by` null, and you may answer the call. While the call is `active`, a client that the operator lets take calls can take it, with `take=true`. |

### Values of `dial_state`

| Value | Meaning |
| --- | --- |
| `sent` | The service writes the dial down and sends it to the phone, and has no result yet. You read this state with either `GET` for a dial, while the request that placed the dial waits. |
| `placed` | The phone placed the call, and `call` names it. The state stays, also when another request took the call and when the call is over. [`state`](#shape-dial) says when a restart can turn it into `unknown`. |
| `failed` | No call was placed, and `reason` says why. The service does not try again. You may place a new dial with a new `client_key`. |
| `unknown` | No word came from the phone, or the service started again before it came or before its disk took it. The phone may have placed the call, or may place it later. The service never dials for this dial again, and from then on this dial gets no call. When the phone places the call late, the service ends it and no event tells you of it, or it becomes the call of a newer dial to the same number, also of another client. The `state` of the newer dial does not say which. Only a call that shows the key of the newer dial as `dial_key` is its call. Do not place the same call again without a person or a new reason, because the other party's phone may ring twice. |

### Values of `dial_reason`

| Value | Meaning |
| --- | --- |
| `busy` | The phone had a call, which may be one that no event tells you of, or the operator's host was updating the program on the phone. Place a new dial later. |
| `not_connected` | The service or the program that owns the phone did not reach the phone. |
| `no_audio_link` | The audio of the phone does not reach the host. |
| `not_enabled` | The operator did not let this phone place calls. |
| `rejected` | The phone, or the program that owns it, refused to dial, such as for an emergency number. |

### Values of `why`

| Value | Meaning |
| --- | --- |
| `client` | A client ended the call, with a request or over the WebSocket, or declined it. |
| `remote` | The other party hung up, or gave up ringing. |
| `unattended` | The client that held the call had no WebSocket in time. |
| `time_limit` | The time of the client that held the call was over. `seconds_left` counts it down. For a call that a client placed, the other party may also not have picked up in the time that the operator gives a call to ring. |
| `audio_link` | The audio between the phone and the host was lost, or none came for too long. |
| `link` | The link between the phone and the host was lost. |
| `owner` | The service lost the program that owns the phone. A call that still rings comes back with an event in the state `ringing`, also when you had sent an `answer` for it. A call that is connected, and one that a client dialed, does not come back, and the service ends it. |
| `other` | Something else ended the call, such as the service when the call was `active` and nobody held it. |

## The WebSocket

- The service speaks no subprotocol and no compression. It refuses the handshake with an HTTP status and [an error](#errors) in place of 101, in [the order of the checks](#the-order-of-the-checks).
- A WebSocket belongs to one hold: the one that `hold` names, or the one that the take made. It never carries the audio of another hold, also not of a later hold of your own.
- You have one WebSocket for a hold. When you open a second one, the service closes the first with 4001. That changes neither the hold nor the call nor its `rev`. So after a change of your network you need not wait for the old connection to die.
- A take is done the moment the service takes the call, and the call shows the new hold from then on, with a new `rev`. From that moment on, the service passes no audio of the earlier WebSocket on to the phone, and sends it no audio of the call. It closes that WebSocket with 4005, and then opens yours. When the phone or the audio link then refuses your handshake, the call is still yours.
- When a hold is over and its call goes on, its WebSocket carries no audio from that moment on, in either direction. It closes with 4005 when another request took the call, and with 4006 in any other case.
- The first message, `held`, shows the call as it was when the service took the handshake. It can be older than what you know. When you send the same take again, it shows the call at the second handshake, with the hold that the first one made.
- The message `ended` and the close codes speak of this WebSocket and of its hold, and they have no `rev`. Stop the work of this WebSocket on them, and take from them nothing else about the call.

### When to open it again

- Stop the work of this WebSocket after a handshake that was refused with 401, 404 or 426 or with `invalid_request`, `another_run` or `ended`, after the message `ended`, and after the close codes 4001, 4005 and 4006. After 4001, the newer WebSocket carries on the hold, or the task that opened it follows this rule. The old task opens none, or the two would close each other without end. A handshake of yours that brought no reply is the exception. It can arrive after you gave it up, and it then takes the place of the WebSocket that you opened since. So count the handshakes for this hold that brought no reply, and after 4001 open the WebSocket again, once for each of them. Some HTTP libraries send a request again by themselves when the connection breaks before the reply. Turn that off for the handshake, because you cannot count what you do not see.
- After any other refusal or close code, also one that you do not know, after a handshake without a reply, and after a connection that broke without a code, look at the call. A refusal may bring it. Otherwise read it with `GET /v1/calls/{id}`, and send that request again when no reply comes. Wait at most two seconds for each reply, also for that of the handshake, because `reopen_seconds` run on.
- While the newest that you know of the call shows the `hold` of this WebSocket and a `state` that is not `ended`, open the WebSocket again with that `hold`. In any other case, stop. Do not count `reopen_seconds` yourself, because only the service knows when they began. When you have tried for longer than that, the phone may be out of reach. Go on with a pause of one second, for as long as the call shows your `hold`. To give the call up, stop. The service then ends it.
- A take whose handshake was refused with `not_connected`, `busy`, `no_audio_link`, `rejected` or `unknown` has taken the call. Open the WebSocket again with the `hold` that the error brings. After `not_active` and `ending`, [the errors](#errors) say when to try again. After any other error, this handshake left you no hold. An earlier copy of it may still have taken the call, or may do so when it arrives.
- After a take without a reply, send the same handshake again, because a key takes a call once. When you do not want the call any more, [give the request up](#to-give-up-a-request) by its `client_key`. When the call shows another key, that says only that your take had not come by then.
- A WebSocket that you open again begins anew. Wait for its `start`, take its `rate`, and send again what the other party still has to hear. What the other party said while you had no WebSocket is lost.
- To notice a connection that died without a sign, send WebSocket pings of your own, which the service answers. Missing audio alone is no proof, because the audio can pause.

### Audio

- A binary message is audio in both directions: signed 16-bit little-endian samples of one channel, without a header. The number of samples a second is the `rate` of `start`.
- A message holds whole samples, so its number of bytes is even. Its length is free below `message_bytes`.
- You may send audio faster than it is spoken, up to `unsent_audio_seconds` ahead. The service plays it in order, and plays silence when it has none.
- Audio that has not left for the phone when the WebSocket closes is lost, and so are its marks.
- The audio can pause, for example while the service does not reach the phone for some seconds. The WebSocket then stays open. What you send waits, with its marks, and `seconds_left` runs on.

### Messages

A text message is a JSON object. Its `type` is the name of the message, and the fields listed stand beside it.

#### Message `held` to the client

The first message of each WebSocket. After a take, it is the reply that gives your program its `hold`.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `call` | [`call`](#shape-call) | yes |  | The call as it was when the service took the handshake, with the `hold` and the `hold_key` of this WebSocket. |

#### Message `start` to the client

The call carries audio from now on. It comes on each WebSocket, unless the call ends or the WebSocket closes first. Wait for it before you send anything but `end`. `held` comes before it, and a message that you do not know may come before it too. When the call ends while its first audio is on its way to you, `start` still comes, with `seconds_left` 0. That audio follows it, and then `ended`.

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `rate` | `integer` | yes |  | The samples a second, in both directions, such as 8000 or 16000. The call decides it, so read it from each `start`. |
| `seconds_left` | `integer` | yes | at least 0 | The whole seconds, rounded down, after which the service hangs up, as they were when this `start` was sent. They count from the answer of the call, whoever holds it: from the phone's word on the `answer`, or from the state `active` when that came first. The time runs on while you have no WebSocket, and the newest `start` counts. The first take of a call can add time, as much as the operator set, and no later one does. 0 says that less than a second is left or that the service is hanging up. While the phone has not said yet whether it took the `answer`, the service does not hang up, and does so as soon as the phone has said it. The call can also end sooner for another reason. |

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

Hangs up the call. It ends the hold of this WebSocket alone, so it needs no `hold`, and it does nothing when that hold is over. It does not wait for audio that has not left. The service asks the phone until the call is over, and then sends `ended`.

```json
{
  "type": "end"
}
```

### Close codes

| Code | Reason | What happened, and what you do |
| --- | --- | --- |
| 1000 | `ended` | The call is over, and `ended` came before. When you closed the WebSocket yourself, the code only confirms that. It then has no reason, and the hold goes on for `reopen_seconds`. |
| 1002 |  | You sent a frame that breaks the WebSocket protocol. Correct the client. |
| 1007 |  | You sent a text message that is not UTF-8. Correct the client. |
| 1008 |  | You sent a message that is not listed here, a mark whose name is over `mark_name_bytes`, an odd number of bytes, or something other than `end` before `start`. The reason is a sentence for a person. Do not repeat the message. |
| 1009 |  | You sent a message of `message_bytes` or more. A client that still sends may see a broken connection in place of the code. Send shorter messages. |
| 4001 | `replaced` | A newer WebSocket for the same hold took the place of this one, even if the service then refused the newer one. It may be a handshake of your own that you gave up, as [the rule for opening it again](#when-to-open-it-again) says. The hold, the call and its `rev` are as before. |
| 4002 | `too_much_audio` | More of your audio than `unsent_audio_seconds` has not left. Send less ahead. |
| 4003 | `audio_lost` | The audio of the call broke off, and the service knows of no end of the call or of your hold. You may have sent more marks than `waiting_marks`, the rate of the call may have changed, or the phone may be out of reach. |
| 4004 | `too_slow` | You did not take a message for `slow_reader_seconds`. The code may not reach you, because the connection is full. Read without a pause. |
| 4005 | `taken` | Another request took the call: another client, or another program with your token. The other party stays connected to the new holder. Your audio that had not left is dropped, and its marks do not come back. Do not take the call back without a person or a new reason, because two programs would take it from each other without end. |
| 4006 | `released` | The hold of this WebSocket is over, and no request took the call. The phone did not take your answer. When the call rings and nobody holds it, you may answer it again with a new `client_key`. |

## Errors

A request that fails has a status of 400 or more. Its body is an object of [the shape `error`](#shape-error) with one of these errors. A malformed request and other failures of HTTP itself can have another status and no such body.

| Error | Status | What it means |
| --- | --- | --- |
| `invalid_request` | 400 | The body, the query or a field is not what the route takes: it is missing, empty, too long, of another kind, or given twice in a query. The audio takes `hold`, or `take=true` with a `client_key`, and `end` takes `hold` or `client_key`. Neither takes both or none. Correct the client. |
| `unauthorized` | 401 | The request has no token, or one that the service does not know. The answer has the header `WWW-Authenticate: Bearer`, and the connection closes. Do not repeat the request with the same token. |
| `dial_not_allowed` | 403 | The operator did not let your client place calls. |
| `number_not_allowed` | 403 | The service does not dial this number for your client, and does not say why. The operator blocked the number or the numbers that start as it does. Or your client dials allowed numbers only, and this is none. Or the number has the code of another country than the operator's. Or it has no country code, and your client is not one that dials allowed numbers only. |
| `not_found` | 404 | There is no such path, no such dial of your client, or no call of this `id` that you may see. [Revisions](#revisions) says what the error tells you of a call. The service remembers `remembered_calls` calls that ended, and forgets the oldest of them when one more call ends. |
| `method_not_allowed` | 405 | The path has no such method. |
| `another_run` | 409 | The `run` of your request is not the run of the service, which started again since you learned that `run`. Nothing was done. [What outlives a restart](#what-outlives-a-restart) says what to drop. Do not send the request again with the new `run`, because you made it for a call and a hold of the run before. |
| `held_by_another` | 409 | The call rings, and a client holds it or is answering it. That can be your own client with another `client_key`. [`another`](#values-of-held_by) says what you can do. For a take, another client holds the call, and the operator did not let your client take calls from another client. Do not repeat that take. |
| `not_held` | 409 | The `hold` of your request is not the hold of the call, the `client_key` holds nothing any more, or nobody holds the call that you asked to take. After an `answer` that brought `unknown`, it can also say that the phone did not take that `answer`. The error brings the call, which says who holds it. |
| `not_ringing` | 409 | The call does not ring, so it can be neither answered nor declined. |
| `not_active` | 409 | You cannot take the call yet. It rings, or the phone has not said yet whether it took the `answer` of the client that holds it. An event comes when that changes. Try again then, with a new `client_key` or with the same. |
| `ending` | 409 | You can neither answer nor take the call, because a client or the service is [ending it](#when-a-take-and-an-end-meet). An event says when it is over. The phone can still refuse an `end` or a `decline` that is on its way to it, and no event says that. So when the call is still on some seconds later, you may try again, with an `answer` while it rings and with a take while it is `active`. |
| `ended` | 409 | The call is over, and you asked to answer it, to take it or to hear it. The error brings the call, which says why it ended. |
| `busy` | 409 | For `answer`, the phone is busy with a call, which may be one that no event tells you of, or with an update of the program on it. Try again every few seconds, and no sooner when an event shows the call. For the audio, an earlier connection for the call has not closed yet. For a dial, the service knows of a call that is not over, or sends another dial. Try again when that call is over. |
| `idempotency_conflict` | 409 | Your client used this `client_key` before to dial another number. Make up a new `client_key` for a new call. |
| `invalid_number` | 422 | The service cannot read `number` as a phone number. |
| `dial_limit` | 429 | The clients together placed as many calls in the last 24 hours as the operator lets them. Each dial counts from the moment the service wrote it down, unless it `failed`. |
| `upgrade_required` | 426 | The request for the audio is no WebSocket handshake that the service can take. |
| `rejected` | 502 | The phone, or the program that owns it, did not do what you asked. After `end` and after `decline`, you may send the request again. An earlier one that brought 200 or `unknown` still stands. |
| `no_audio_link` | 503 | The audio of the phone does not reach the host. |
| `not_connected` | 503 | The service does not reach the phone now, or does not know yet who answered the call. The phone did nothing. Try again after a second. |
| `unknown` | 504 | No word came from the phone, and it may have acted. After `answer`, you held the call at the moment of the error, and the error brings that call with your `hold`. The hold is over when something newer shows the call without it. After `end` and after `decline`, the service asks the phone again until the call is over, as after a 200. |

## Limits

The name of a limit ends with its unit, or says what the limit counts.

| Limit | Value | Meaning |
| --- | --- | --- |
| `reopen_seconds` | 5 | The time to open the WebSocket. It runs from the moment at which the service has the phone's word on your `answer`, or decides that none came, and from the end of the last WebSocket of the call. For a call that you placed, it begins when the other party picks up. A take does not begin it anew, so when the call had no WebSocket, you have only what is left. Only an open WebSocket stops the time. When it is over, the service asks the phone to end the call, with `unattended`. While the phone is out of reach, the service repeats that and the call stays as it is. A call that is `active` for 10 seconds without a WebSocket ends in the same way, also while the word on your `answer` is still missing. |
| `mark_name_bytes` | 64 | The most bytes of UTF-8 in the name of a mark. |
| `waiting_marks` | 1000 | The most marks that may wait for their audio to leave. |
| `message_bytes` | 1048576 | A message to the service has fewer bytes than this. |
| `unsent_audio_seconds` | 50 | The most audio that may wait to leave for the phone. |
| `slow_reader_seconds` | 3 | The longest time that a message to you may wait for room in the connection. |
| `ping_seconds` | 5 | The service sends a WebSocket ping when nothing came from you for this time. Most libraries answer it while the program reads. |
| `pong_seconds` | 2.5 | The time in which something must come from you after a ping. The service then drops the connection without a close code. |
| `keep_alive_seconds` | 15 | The time without an event after which the event stream sends the comment line `: keep-alive`. A stream that brings nothing for much longer is lost. Open it again. |
| `unread_events` | 100 | The `call` events that may wait for a client that does not read them. When so many wait and one more comes, the service ends the stream after those that wait, without the one more. The first event `calls` does not count. |
| `remembered_calls` | 100 | The calls that ended and that `GET /v1/calls/{id}` still knows. The service forgets the oldest when one more call ends. |
| `idle_connection_seconds` | 60 | The service closes an HTTP connection that brings no whole request for this time. For a request with a body, the time begins again once the head is there. |
| `dial_number_characters` | 40 | The most characters in the `number` of a dial, with its spaces and hyphens. |
| `client_key_characters` | 200 | The most characters in a `client_key`. |
