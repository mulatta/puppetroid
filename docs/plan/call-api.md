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

The plan ends before a voice model is attached. Two plugins for
[Hermes](https://github.com/NousResearch/hermes-agent) use the API. With
`puppetroid-call`, an agent answers a call and places one, and the API is judged stable
with this plugin. With `puppetroid-asterisk`, which comes later, a person takes a call
over on a softphone. The first plugin needs nothing of the second.
[`puppetroid-call`](../../hermes/call/README.md) places calls and does not answer them
yet. The second is not designed. What an
agent says, asks, notes and announces is a matter of the agent's own settings, and not
of this repository.

[The plan for calls](calls.md) brings the audio of a call to the host, and its first
call on the phone carried the audio both ways. K5 and K7 to K13 are here, and the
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
- **The call service records calls, and no API hands a recording out.** The operator
  decided it. [K12](#k12-recordings-of-calls) has the options.
- **Plugins for Hermes use the API.** The operator decided that two plugins take the
  place of a small command, which an earlier form of this plan had.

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
| K11 | The runs of the model against the service | K6 | |
| K7 | `/v1/dials` in the service | `call.dial`, K6, and K11 | Reviews before the merge |
| K12 | Recordings of calls | `/v1/dials` | Chooses the format after the prototype. Reviews before the merge |
| K9 | The module `Line` for clients | | |
| K9 | The plugin `puppetroid-call` | `Line`, and K12 | Reviews it. Approves the test calls |
| K9 | The check that the API is stable | The plugin, and a deployment | Judges the result |
| K13 | The plugin `puppetroid-asterisk`. Not designed | The check that the API is stable | |
| K8 | Announcements that the service plays. Put off | K7 | Approves the test calls |
| K10 | Numbers for each client. Put off | K5, and a second agent | Says which agent gets which number |

When the trial of K7 fails, `call.dial` and `/v1/dials` are not built. The operator then
places the calls of the last check of K9 to the phone.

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
- [ ] Builds, in the service: a log line for each call that says when its audio opened
      and closed, and how long it was not silent. The log holds no number and no audio.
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
- [ ] Live, on the phone with approval for each call: a test client dials the
      operator's own second phone and plays a tone. The phone rings, and each side hears
      the other.

## K11: the runs of the model against the service

Today a person compares [`spec/call_service.qnt`](../../spec/call_service.qnt) with the
code. K11 replays runs of the model against the real service, so that a difference
between the two fails a check. It comes before `/v1/dials`, which changes the same model.

- [ ] Depends on: K6, which changes the same model.
- [ ] Builds: a test that takes runs that Quint makes from a seed, and replays each
      against the real service, its API and a fake phone. After each step it compares
      what a client can observe with what the model says.
- [ ] Builds: an observation for each main action of the model, and a count of the runs
      that reach it.
- [ ] Proves: the replay fails for the code with one rule taken out, for each rule. It
      also fails for the model with one rule taken out.
- [ ] Keeps: the code of the service. When the replay shows that the code is wrong, K11
      stops and says so.
- [ ] Reports: the number of runs, the actions that they held, and each order of steps
      that the test cannot replay.

## K12: recordings of calls

The chat adapters keep each text that a client sent, and the `ref` of the audit's
record names it. A call has no such store. The audit names the client of each request,
and nothing on the host holds what that client sent into the call. K12 makes the call
service record it.

| Setting | Default | Other values |
| --- | --- | --- |
| `record` of a client | The audio that this client sent | Both sides, or none |
| How long a recording is kept | 30 days | The host sets another time |

- [ ] Depends on: `/v1/dials` of K7, which changes the same code.
- [ ] First, a prototype that compares FLAC and Opus on speech with silence in between.
      It measures the size of a minute, the processor time on the host, the delay that
      it adds to the audio of the call, what is left of a file when the service dies
      while it writes, and whether the decoded file gives the samples that went in. The
      operator then chooses the format.
- [ ] Builds: `record` of a client in Nix. It holds for the time in which that client
      holds the call.
- [ ] Builds: the time that a recording is kept. The service deletes an older one.
- [ ] Builds: a recording in the state directory of the service, which only the user of
      the service reads. The audit and the log hold no audio. The operator finds the
      recording of a call from the audit's records of that call.
- [ ] Builds: a recording as long as the time that it covers, also where the client
      sent nothing. After a call was taken over, the recording says which client held
      each part.
- [ ] Builds: a command of the operator that hands a recording out. No route of the API
      does.
- [ ] Designs: what the service does when the disk is full, and what is left of a
      recording when the service dies while it records.
- [ ] Measure: the delay of the audio of a call with a recording and without one. A
      slow disk does not delay the audio.

## K8: announcements

K8 is put off. It is for a client that places a call with one request and cannot hold a
WebSocket.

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

K9 proves that a program can use the whole API over the network. The program is the
plugin `puppetroid-call` for Hermes.

### `Line`

- [ ] Builds: `src/puppetroid/call_client`, a package with the client's side of the
      contract: opening the event stream again, an answer that comes late or gets lost,
      opening the WebSocket again, the pauses, `mark`, `clear` and hanging up. It needs
      only the standard library and `aiohttp`, so that a client that does not import
      puppetroid can copy the directory.
      [Write a program that talks on calls](../guide/calls-line.md) says how to use it.
- [ ] Builds: `take` and the close code 4005, once K6 is built.
- [ ] Unit: the answer is lost and the event is late, each close code, one that the
      module does not know, and a service that starts again.
- [ ] Live, against a fake phone: two programs with one token want the same call. The one
      that gets 4001 does not open the WebSocket again.

### The plugin `puppetroid-call`

With [this plugin](../../hermes/call/README.md), an agent in Hermes places a call that a
chat asked for. Answering a call is not designed yet.

- It lies beside `hermes/puppetroid-sms` and `hermes/puppetroid-kakaotalk`, see
  [the Hermes plugin](../../hermes/README.md).
- It speaks [the API of the voice program](../reference/voice-api.md), which uses only
  the routes under `/v1`, through `Line`.
- It does not let a person take a call over, and it needs nothing of
  [`puppetroid-asterisk`](#k13-a-call-on-a-softphone).
- The voice model and what the agent says are settings of the agent. This plan does not
  set them.

### The API is stable

- [ ] Depends on: the plugin, and a deployment.
- [ ] Live: an agent in Hermes answers calls and places them through `puppetroid-call`.
- [ ] Builds: a script that counts from the logs and the audit: the calls, the calls left
      without a client, the numbers dialed twice, each `unknown` with its cause, and the
      calls without sound. It prints no number.
- [ ] Live, on the phone with approval: during a call, the service restarts, USB is lost,
      Bluetooth is lost, or the client ends. The call ends within its limit each time.
- [ ] Live, on the phone with approval: a second client takes a call over, and the other
      party stays on the line.
- [ ] Decides: the operator sets the measure, reads the counts, and says whether the API
      is stable. It gets no new feature until then.

## K13: a call on a softphone

`puppetroid-asterisk` is the second plugin for Hermes. With it, a person takes over on a
softphone a call that an agent holds. It is not designed, and its design does not start
before the API is stable.

- The API gets no new route for it. The events show a call that another client holds,
  and `take=true` of K6 takes it over.
- The API is the same with `puppetroid-call` and without it.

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
- **The format of a recording.** The operator chooses it after the prototype of
  [K12](#k12-recordings-of-calls). How the service stores a recording and its index is
  open as well.
- **Where the softphone's side of K13 runs.** When a call that a person took over has
  to last through a restart of Hermes, the program that joins the softphone to the API
  has to run outside Hermes. Not decided.
