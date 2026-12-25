# Plan: an API for calls

At the end, a client on the network answers a call that comes in, places one, or takes
over a call that another client holds. It then hears and speaks over a WebSocket. See
[the roadmap](roadmap.md) for the place of this plan among the others.

The code of K5 is built, except for [the three kinds of numbers](#k5-the-kinds-of-numbers).
Calls were answered on the phone with it, and the boxes of
[K5](#k5-the-calls-on-the-phone) are not ticked off yet. [Run the call service](../guide/call-service.md)
describes what a client gets today, and nothing else in this plan is built.

Agents that are built with several SDKs will use this API. They share one contract:
[`calls-api.json`](../../contract/public/calls-api.json) holds the built part, and
[contract/README.md](../../contract/README.md#calls-apijson) says how the API may
grow. A task below that adds a route, a field or a close code adds it there.

The plan ends at the API and a small command that uses it. What an agent says, asks,
notes and announces is a matter of the agent's own settings, and not of this
repository. A client that joins a softphone to the API comes after this plan and is not
planned here.

[The plan for calls](calls.md) brings the audio of a call to the host, and its first
call on the phone carried the audio both ways. K5 and K7 to K10 are here, and the
other tasks are there.

## Decisions

The operator asked for a WebSocket for the conversation, and for this document. The
points below follow from that. The operator has read most of them and has not
confirmed each one.

- **A request places the call, and a WebSocket carries the audio.**
- **The call service decides whom a call reaches.** The chat adapters do the same
  for SMS and KakaoTalk. The service holds the numbers, the rights of each client and
  the count of the day's calls. The owner knows no list of numbers. It checks the
  adapter's claim and keeps what makes a call safe, as
  [the table](#who-checks-what) says.
- **A number is listed, unknown or blocked.** A number has one of these kinds and never
  two.
- **Nix says what a client may do.** `dial` of a client is `"none"` unless the host sets
  `"listed"` or `"any"`. `take` is false unless the host sets it.
- **No call without audio.** When the audio link or the audit is not ready, the owner
  refuses `call.dial` and nothing reaches the phone. The other party would hear
  silence, and the call would still cost money.
- **Nobody dials again by itself.** When the outcome of a dial is not known, the
  service says `unknown` and stops there.
- **The dial goes over USB.** The companion places the call. The audio link still
  sends no command, as [the decisions about calls](../design/calls.md#decisions) say.
- **Incoming calls do not wait for dialing.** A client can answer a call and take one
  over before K7 is built, and also if K7 is never built.

### Who checks what

| Part | Checks for a call that a client places |
| --- | --- |
| The call service | The client's `dial`, the kind of the number, its country, premium numbers, and the calls of the day |
| The owner | Whether the device allows dialing, the claim `calls`, one call at a time, the longest time to ring, the longest call, and a call without audio. It takes digits with a leading `+` or none, and refuses `*` and `#`, because a code can change the carrier's settings |
| The companion | An emergency number, which it refuses right before it dials |

## The API

The guide describes the routes that are built. K6 and K7 add these:

| Request | Answer | Task |
| --- | --- | --- |
| `POST /v1/dials` with `number` and `client_key` | The dial | K7 |
| `GET /v1/dials/{id}` | The dial as it is now, with its call once there is one | K7 |
| `GET /v1/calls/{id}/audio?take=true`, upgraded to a WebSocket | The audio of a call that another client held until now | [K6](calls.md#k6-taking-a-call-over) |

```json
{"number": "+821000000001", "client_key": "table-1"}
```

- The same `client_key` with the same number returns the same dial and places no second
  call. With another number it is refused. `POST /v1/outbox` of
  [the chat API](../design/chat.md) has the same rule.
- One client holds a call: the one that placed it, answered it, or took it over last.
- The call is the session. No client opens or closes one. The owner knows the service
  that holds a call, and only the service knows the client.

### The states of a call

K7 adds `dialing`. The other states are built.

| State | Meaning |
| --- | --- |
| `dialing` | The phone places the call, and has not reported it as connected |
| `ringing` | An incoming call that nobody answered yet |
| `active` | The two sides are connected |
| `ended` | The call is over. `why` says who ended it |
| `withdrawn` | The number of the call was denied, and no client held the call. It says nothing of the call itself |

A voicemail and a menu of recorded choices are `active` as well. The API cannot
say that a person listened. Whether `active` proves that the other party picked up is a
question of [the trial of K7](#k7-dialing).

### The states of a dial

A dial is not a call. One that fails never becomes a call.

| State | Meaning |
| --- | --- |
| `sent` | The phone was told to place the call |
| `placed` | The call exists, and the dial names it |
| `failed` | No call was placed. The dial has a reason |
| `unknown` | Nobody knows whether the phone placed the call. The service does not dial again |

### The WebSocket

A binary message is audio: 16-bit samples, one channel, both ways. A text
message is JSON.

| Direction | Message | Meaning |
| --- | --- | --- |
| Service to client | `start` with `rate` and `seconds_left` | The call carries audio from now on. The rate is the number of samples a second, 8000 or 16000, and the call's codec decides it. The audio has no header, so the client cannot tell it from the samples. `seconds_left` is how long the call may still last |
| Service to client | `mark` with `name` | The audio before this mark has left for the phone, or `clear` dropped it |
| Service to client | `ended` with `why` | The last message |
| Client to service | `mark` with `name` | Asks for the mark above |
| Client to service | `clear` | Drops the audio that has not left yet |
| Client to service | `end` | Ends the call |

- `clear` lets the other party interrupt. Without it, the client's audio plays on until
  all that it already sent has run out.
- When the WebSocket closes, the client has 5 seconds to open it again. The
  service then ends the call, so that no call goes on without a client. A call
  that was answered and got no WebSocket ends the same way. K7 exempts a call that is
  `dialing`, whose time to ring the owner limits.
- The service itself may die. On a device with an audio link, the owner ends a
  call that an adapter answered once the call has had no `call.audio` connection
  for 10 seconds, counted from the answer or from the last one that closed.
- The host sets the longest time of a call. The service ends the call then.
- A client may send up to 50 seconds of audio ahead. The owner holds it, and
  the service counts it. Past that, the service closes the WebSocket with an
  error and does not drop audio silently.
- K6 adds the close code 4005 `taken`. It tells a client that another one took the call
  over, and that it must not open the WebSocket again.

## A conversation

`(BT)` marks what goes over Bluetooth. `voice` and `reply` flow at the same time
for the whole call, and the picture shows each once.

```text
client                service            owner             phone          callee
   |--- POST /v1/dials ->|                 |                 |               |
   |                     |--- call.dial -->|                 |               |
   |                     |                 |--- dial (USB) ->|               |
   |                     |                 |<--- dialing ----|               |
   |                     |<--- dialing ----|                 |               |
   |<-- event: dialing --|                 |                 |               |
   |                     |                 |                 |----- ring --->|
   |                     |                 |                 |<-- pick up ---|
   |                     |                 |<---- active ----|               |
   |                     |<---- active ----|                 |               |
   |<-- event: active ---|                 |                 |               |
   |---- WS .../audio -->|                 |                 |               |
   |                     |--- call.audio ->|                 |               |
   |<------ start -------|                 |                 |               |
   |                     |                 |                 |               |
   |                     |                 |                 |<--- voice ----|
   |                     |                 |<-- voice (BT) --|               |
   |                     |<---- voice -----|                 |               |
   |<------ voice -------|                 |                 |               |
   |------- reply ------>|                 |                 |               |
   |                     |----- reply ---->|                 |               |
   |                     |                 |--- reply (BT) ->|               |
   |                     |                 |                 |---- reply --->|
   |                     |                 |                 |               |
   |                     |                 |                 |<- interrupts -|
   |                     |                 |<-- voice (BT) --|               |
   |                     |<---- voice -----|                 |               |
   |<------ voice -------|                 |                 |               |
   |------- clear ------>|                 |                 |               |
   |                     |----- clear ---->|                 |               |
   |                     |                 |                 |               |
   |-------- end ------->|                 |                 |               |
   |                     |---- call.end -->|                 |               |
   |                     |                 |--- end (USB) -->|               |
   |                     |                 |                 |--- hang up -->|
   |<------ ended -------|                 |                 |               |
```

An incoming call starts with a `ringing` event. The client then sends
`POST /v1/calls/{id}/answer` and opens the WebSocket. From `start` on, the two
are the same.

## Order

| ID | Change | Depends on | Operator |
| --- | --- | --- | --- |
| K5 | The calls of the built service on the phone | U7 of K4b | Approves the test calls |
| K5 | The three kinds of numbers | | Reviews before the merge |
| K6 | [Taking a call over](calls.md#k6-taking-a-call-over) | The three kinds of numbers of K5 | Reviews before the merge |
| K7 | The trial on the phone | | Approves each test call |
| K7 | `call.dial` in the owner and the companion | The trial | Reviews before the merge. Approves each test call |
| K7 | `/v1/dials` in the service | `call.dial`, and K6 | Reviews before the merge |
| K9 | The module `Line` for clients | | |
| K9 | The command `puppetroid-call` | `Line`, and `/v1/dials` | Reviews how it is used. Approves the test calls |
| K9 | The check that the API is stable | The command, and a deployment | Judges the result |
| K8 | Recordings that the service plays. Put off | K7 | Approves the test calls |
| K10 | Numbers for each client. Put off | K5, and a second agent | Says which agent gets which number |

When the trial of K7 fails, `call.dial`, `/v1/dials` and the command that dials are not
built. The operator then places the calls of the last check of K9 to the phone.

## K5: the calls on the phone

- [ ] Live, on the phone with approval: the operator calls, a test client answers,
      and the operator hears its tone. `clear` stops a long tone.
- [ ] Measure: the time that the service and the owner add to the audio in each
      direction, and the time from `clear` to silence. U7 gives the time of the
      Bluetooth link alone, and the limit is set from it. With stand-ins for the
      phone and the client, the service adds 0.3 milliseconds each way, see
      [What it adds in time](../design/call-service.md#what-it-adds-in-time). The phone's host is not measured.

## K5: the kinds of numbers

Today a number is on the list or it is not. This task tells apart a number that nobody
listed and one that the operator does not want.

| Kind | Its calls |
| --- | --- |
| Listed | Reach the clients |
| Unknown, also a hidden number | Ring on, are declined, or reach the clients, as `others` says |
| Blocked | Are declined at once, whatever `others` says, and reach no client |

- [ ] Builds: `calls block <number>` and `calls unblock <number>`. Blocking a listed
      number takes it off the list. `deny` takes a number off the list, as today.
- [ ] Builds: the value `"serve"` of `others`, which shows the calls of unknown numbers
      to the clients. A call says with `caller` whether it is `listed` or a `stranger`.
- [ ] Builds: an event for the other clients when the phone refuses the `answer` of one
      client.
- [ ] Keeps: the numbers of a store that an older version wrote, and what a client gets
      with the default options.
- [ ] Unit: each kind, a hidden number, one that cannot be read, a `block` while the
      phone rings, and a `block` without `country`.
- [ ] Live, in the VM: calls from three numbers. One reaches the client, one does not,
      and the fake network records that one was declined.

## K7: dialing

- [ ] First, a trial on the real phone with approval, to the operator's own second
      phone. Its code is not merged. It asks whether:
  - the companion can tell a call that it placed from one that a person dialed to the
    same number. When it cannot, the rest of K7 is not built.
  - Android reports the moment at which the other party picks up. The emulator reported
    `ACTIVE` before anybody picked up, so `ACTIVE` proves no answer there. When the real
    phone does the same, K7 stops until a way to tell the ringing tone from a
    voice is tried.
  - the audio comes over Bluetooth, and whether it does before the other party picks up.
- [ ] Builds, in the owner: `call.dial`, behind the claim `calls` and
      [the checks of the owner](#who-checks-what). The adapter that dialed holds the
      call, as the one that answered does. A call that a person dials stays hidden from
      every adapter. The audit has the number as a keyed hash.
- [ ] Builds, in the owner: the events and the answer of `call.subscribe` name the
      request of a dialed call, and tell `dialing` from `active`.
- [ ] Builds, in the companion: the refusal of an emergency number, and the end of a
      dialed call when USB is lost. Today it ends only an answered one.
- [ ] Builds, in the service: `POST /v1/dials`, `GET /v1/dials/{id}` and `dial` of a
      client. With `"listed"`, a client dials listed numbers only. With `"any"`, it
      dials unknown ones too. No client dials a blocked number.
- [ ] Builds, in the service: one international form of a number, which is checked and
      dialed. A host without `country` cannot turn `dial` on. A premium number and one
      outside `country` are refused.
- [ ] Builds, in the service: the most calls in a day. The count and the `client_key`
      are on the disk before the owner is asked.
- [ ] Builds, in the service: a start after a crash. A dial that was `sent` becomes
      `unknown`, and the service ends a dialed call that is still on or appears late.
- [ ] Builds: a client can take a dialed call over once it is `active`, as K6 says.
- [ ] Unit, in the owner: a second call during a call, a dial without an audio link, and
      a number with `*` or `#`. None of them reaches the phone.
- [ ] Unit, in the owner: the companion link closes after the dial was sent. The outcome
      is `unknown`, and no second dial follows.
- [ ] Unit, in the service: a client without `dial`, an unknown number for a client with
      `"listed"`, a blocked number, each spelling of a number, a repeated `client_key`,
      the limit of the day, and a crash in each state.
- [ ] Live, in the VM: a dialed number shows on the emulator's console, and the same
      request sent twice shows there once. USB is lost while the call rings.
- [ ] Live, on the phone with approval for each call: the operator's own second
      phone rings, and both sides hear each other.

## K8: announcements

K8 is put off. It is for a client that places a call with one request and cannot hold a
WebSocket. The command of K9 plays a file as well, but it holds the WebSocket itself.

- [ ] Builds: `POST /v1/audio`, with a limit on size and length, and the
      conversion to the rate of the call.
- [ ] Builds: a dial that names a recording. The service waits for the other party, waits
      for silence for a limited time, plays once, and ends the call.
- [ ] Unit: a call that nobody answers, a call that ends in the middle of the
      recording, and a repeated request. `played` is true only when the last
      sample has left for the phone.
- [ ] Live, on the phone with approval: the operator's second phone hears the
      whole recording once.

## K9: the client's side

K9 proves that a program can use the whole API over the network. It holds no
conversation. The command plays the file that it is given and does not know what is in
it.

### `Line`

- [ ] Builds: `src/puppetroid/call_client/line.py`, one module with the client's side of
      the contract: opening the event stream again, an answer that comes late or gets
      lost, opening the WebSocket again, the pauses, `mark`, `clear` and hanging up. It
      needs only the standard library and `aiohttp`, so that a client that does not
      import puppetroid can copy the file.
- [ ] Builds: `take` and the close code 4005, once K6 is built.
- [ ] Unit: the answer is lost and the event is late, each close code, one that the
      module does not know, and a service that starts again.
- [ ] Live, against a fake phone: two programs with one token want the same call. The one
      that gets 4001 does not open the WebSocket again.

### The command

- [ ] Builds: `puppetroid-call dial <number> --play <file> --record <file>`. It dials,
      plays the file once the other party speaks, records the answer for a set time, and
      hangs up. It prints the result as one line of JSON, and each way to end has an exit
      status of its own. It reads the token from a file.
- [ ] Builds, in the service: a log line for each call that says when its audio opened
      and closed, and how long it was not silent. The log holds no number and no audio.
- [ ] Unit: nobody picks up, the call is refused, the line is busy, the call ends while
      the file plays, the command dies, and it runs again with the same `client_key`. It
      does not dial again after `unknown`.
- [ ] Live, against a fake phone: the frequency of the tone that it played and of the one
      that it recorded are right.
- [ ] Live, on the phone with approval: the operator's own phone rings, the operator hears
      the file, and the answer is recorded.

### The API is stable

- [ ] Builds: a script that counts from the logs and the audit: the calls, the calls left
      without a client, the numbers dialed twice, each `unknown` with its cause, and the
      calls without sound. It prints no number.
- [ ] Live, on the phone with approval: during a call, the service restarts, USB is lost,
      Bluetooth is lost, or the client ends. The call ends within its limit each time.
- [ ] Live, on the phone with approval: a second client takes a call over, and the other
      party stays on the line.
- [ ] Decides: the operator sets the measure, reads the counts, and says whether the API
      is stable. It gets no new feature until then.

## K10: numbers for each client

Today the service shows a call of an allowed number to every client, and the first
one to answer gets it. With two agents, the operator cannot say which of them answers
a number. K10 is put off until a second agent comes. It changes no message of the API,
because a client already sees only the calls that it is served.

- [ ] Builds: `calls allow --client <name> <number>`. Only that client then sees and
      answers the calls of the number. Without `--client`, a number stays open to all
      clients.
- [ ] Unit: a client gets no event for a call of another client's number, and every
      request for that call gets `not_found`.

## Open

- **Recorded menus.** Pressing a key during a call needs one more op. It is not
  planned until a call needs it.
