# Plan: an API for calls

At the end, a client on the network places a call to a number that the operator
allowed, or answers one that comes in. It then talks over a WebSocket, or lets
the service play a recording. See [the roadmap](roadmap.md) for the place of
this plan among the others.

K5 is built and waits for its calls on the phone. [calls.md](calls.md) describes
what a client gets, and nothing else in this plan is built.
[call-plan.md](call-plan.md) brings the audio of a call to the host, and its first
call on the phone carried the audio both ways. K5 and K7 to K9 are here, and the
other tasks are there.

## Two uses

| Use | Example | What the client does |
| --- | --- | --- |
| A conversation | Ask a restaurant for a table | Opens a WebSocket, hears the other party, and speaks |
| An announcement | Tell a person that a parcel came | Uploads a recording, asks for the call, and reads the result later |

## Decisions

The operator asked for both uses, a WebSocket for the conversation, and this
document. The points below follow from that. The operator has read most of them
and has not confirmed each one.

- **A service of its own, as for chats.** An adapter serves HTTP and WebSocket
  to clients with a token each. It holds the claim `calls`. The owner stays on
  its local socket. The service knows no app, so it lives in puppetroid, as the
  SMS service does.
- **A request places the call, and a WebSocket carries the audio.** An
  announcement needs no WebSocket.
- **The owner checks the number.** `call.dial` refuses a number that is not in
  the operator's list before anything reaches the phone. The list lies on the
  host outside the Nix store, because a number is private. The service maps an
  alias to the number, so a client never needs to know it.
- **Nix says whether a client may dial.** `dial` of a client has no default, as
  `send` of a chat client has none.
- **No call without audio.** The audio link is up between calls. When it is down,
  `call.dial` waits for it as
  [`call.answer` does](audio-link.md#an-adapter-answers), and is refused when the
  link does not come up. The other party would hear silence, and the call would
  still cost money.
- **Nobody dials again by itself.** When the outcome of a dial is not known, the
  service says `unknown` and stops there.
- **The dial goes over USB.** The companion places the call. The audio link still
  sends no command, as [call-plan.md](call-plan.md#decisions) decides.
- **Incoming calls come first.** The operator's own number calls the phone, and
  the agent answers. The carrier's forwarding comes after that works. Outgoing
  calls use the same audio and come last.
- **The operator allows each number whose calls are answered.** The service
  keeps the list beside its store, and a command on the host changes it, as
  `chats allow` does for chats. A call from another number rings on, or the
  service declines it, as [the host chose](calls.md#calls-of-others). The
  service never answers it. What the service does with a forwarded call is
  decided once U7 has shown what number such a call has.
- **The service makes speech from text, if anything does.** The first version
  takes a recording. The owner never sees text.

## The API

| Request | Answer |
| --- | --- |
| `POST /v1/calls` with `to`, `mode`, `client_key`, and `audio` for `play` | 202 with the call |
| `GET /v1/calls` | The calls that ring or are on, so that a client that started again finds its call |
| `GET /v1/calls/<id>` | The call as it is now |
| `POST /v1/calls/<id>/answer` | Answers a ringing call |
| `POST /v1/calls/<id>/end` | Ends the call, or declines a ringing one |
| `GET /v1/events` | A stream of the calls that ring and of each change of state |
| `POST /v1/audio` with a WAV file | The ID of the recording |
| `GET /v1/calls/<id>/audio`, upgraded to a WebSocket | The audio of the call, both ways |

```json
{"to": "restaurant", "mode": "stream", "client_key": "table-1"}
{"to": "restaurant", "mode": "play", "audio": 3, "client_key": "parcel-1"}
```

- `to` is an alias that the operator gave a number on the host.
- The same `client_key` with the same request returns the same call and places
  no second one. With another request it is refused. `POST /v1/outbox` of
  [the chat API](chat.md) has the same rule.
- One client has the audio of a call: the one that placed it or answered it.
- The call is the session. No client opens or closes one, because a call begins
  when it is answered and ends when it is hung up. The owner knows the service
  that holds a call, and only the service knows the client.

### The states of a call

| State | Meaning |
| --- | --- |
| `dialing` | The phone was told to place the call |
| `ringing` | An incoming call that nobody answered yet |
| `active` | The two sides are connected |
| `ended` | The call is over. `why` says who ended it |
| `withdrawn` | The number of the call was denied, and no client held the call. It says nothing of the call itself |
| `failed` | No call was placed. `reason` says why |
| `unknown` | The phone did not say whether it placed the call |

`failed` has one of these reasons: `number_not_allowed`, `no_audio_link`,
`busy`, or `not_connected`.

A voicemail and a menu of recorded choices are `active` as well. The API cannot
say that a person listened.

### The WebSocket

A binary message is audio: 16-bit samples, one channel, both ways. A text
message is JSON.

| Direction | Message | Meaning |
| --- | --- | --- |
| Service to client | `start` with `rate` | The first message. The rate is the number of samples a second, 8000 or 16000, and the call's codec decides it. The audio has no header, so the client cannot tell it from the samples |
| Service to client | `answered` | The other party picked up a call that the service placed |
| Service to client | `mark` with `name` | The audio before this mark has left for the phone, or `clear` dropped it |
| Service to client | `ended` with `why` | The last message |
| Client to service | `mark` with `name` | Asks for the mark above |
| Client to service | `clear` | Drops the audio that has not left yet |
| Client to service | `end` | Ends the call |

- `clear` lets the other party interrupt. Without it, the agent talks on until
  the audio that it already sent has run out.
- When the WebSocket closes, the client has 5 seconds to open it again. The
  service then ends the call, so that no call goes on without an agent. A call
  that was answered and got no WebSocket ends the same way.
- The service itself may die. On a device with an audio link, the owner ends a
  call that an adapter answered once the call has had no `call.audio` connection
  for 10 seconds, counted from the answer or from the last one that closed.
- The host sets the longest time of a call. The service ends the call then.
- A client may send up to 50 seconds of audio ahead. The owner holds it, and
  the service counts it. Past that, the service closes the WebSocket with an
  error and does not drop audio silently.

## A conversation

`(BT)` marks what goes over Bluetooth. `voice` and `reply` flow at the same time
for the whole call, and the picture shows each once.

```text
client                service            owner             phone          callee
   |--- POST /v1/calls ->|                 |                 |               |
   |                     |--- call.dial -->|                 |               |
   |                     |                 |--- dial (USB) ->|               |
   |<-- id 57, dialing --|                 |                 |               |
   |                     |                 |                 |----- ring --->|
   |---- WS /57/audio -->|                 |                 |               |
   |                     |                 |                 |<-- pick up ---|
   |                     |                 |<---- active ----|               |
   |                     |<---- active ----|                 |               |
   |<----- answered -----|                 |                 |               |
   |                     |--- call.audio ->|                 |               |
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
`POST /v1/calls/<id>/answer` and opens the WebSocket. From `answered` on, the two
are the same.

## An announcement

```text
client                service            owner             phone          callee
   |--- POST /v1/calls ->|                 |                 |               |
   |                     |--- call.dial -->|                 |               |
   |                     |                 |--- dial (USB) ->|               |
   |<-- id 58, dialing --|                 |                 |               |
   |                     |                 |                 |----- ring --->|
   |                     |                 |                 |<-- pick up ---|
   |                     |                 |<---- active ----|               |
   |                     |<---- active ----|                 |               |
   |                     |--- call.audio ->|                 |               |
   |                     |--- recording -->|                 |               |
   |                     |                 |--- audio (BT) ->|               |
   |                     |                 |                 |---- audio --->|
   |                     |---- call.end -->|                 |               |
   |                     |                 |--- end (USB) -->|               |
   |                     |                 |                 |--- hang up -->|
   |                     |                 |                 |               |
   |-- GET /v1/calls/58 >|                 |                 |               |
   |<--- played, ended --|                 |                 |               |
```

`played` says that the whole recording left for the phone. The service waits
until the other party stops speaking before it plays, for a limited time.

## Order

| ID | Repository | Change | Depends on | Operator |
| --- | --- | --- | --- | --- |
| K5 | puppetroid | The call service: incoming calls, and audio over a WebSocket | K4b | Reviews before the merge. Approves the test calls |
| K7 | puppetroid | `call.dial`, the list of numbers, and `POST /v1/calls` | K5, and K9 for incoming calls | Reviews before the merge. Approves each test call |
| K8 | puppetroid | Recordings, and `mode: "play"` | K7 | Approves the test calls |
| K9 | not decided | The agent that holds a conversation | K5 for incoming calls, K7 for outgoing ones | Answers [the open questions](#open) |

K6 of [call-plan.md](call-plan.md#k6-handing-a-call-back) hands a call back to
the operator and follows K9.

## K5: the call service

- [x] Builds: an adapter with its own user, the claim `calls`, and a token for
      each client. It follows `call.subscribe`, and answers and ends calls.
- [x] Builds: `calls allow <number>`, `calls deny` and `calls list` on the host. A
      call from a number that is not allowed reaches no client.
- [x] Builds: the longest time of a call as a host option, 3 minutes by default.
- [x] Builds, in the owner: the end of a call that has no audio connection, as
      [the WebSocket](#the-websocket) says, with a `why` of its own, and in
      `spec/call.qnt`.
- [x] Builds: the WebSocket, with every message of [the table](#the-websocket)
      but `answered`, which K7 builds, because the client of an incoming call
      answers it itself.
- [x] Decides: which WebSocket library the service depends on. It is `aiohttp`,
      for the reasons in [calls.md](calls.md#the-library). The owner and the chat
      adapters stay without a dependency.
- [x] Unit: another client gets neither the audio nor the call. A WebSocket that
      closes ends the call after the time to open it again, and one that opens in
      time keeps it. A full buffer closes the WebSocket.
- [x] Unit: a log and an audit record hold no audio and no number in clear.
- [ ] Live, on the phone with approval: the operator calls, a test client answers,
      and the operator hears its tone. `clear` stops a long tone.
- [ ] Measure: the time that the service and the owner add to the audio in each
      direction, and the time from `clear` to silence. U7 gives the time of the
      Bluetooth link alone, and the limit is set from it. With stand-ins for the
      phone and the client, the service adds 0.3 milliseconds each way, see
      [calls.md](calls.md#what-it-adds-in-time). The phone's host is not measured.

## K7: dialing

- [ ] First: prove on the emulator that the companion, as the default dialer,
      places a call without a screen, and that Android reports the moment at
      which the other party picks up. The second part failed there: the emulator
      reported `ACTIVE` before anybody picked up, so `ACTIVE` proves no answer.
- [ ] Builds: `call.dial` with a number, behind the claim `calls`. The answer has
      the call's ID, or a reason of [the states](#the-states-of-a-call). The
      adapter that dialed holds the call, as the one that answered does. The
      audit has the number as a keyed hash.
- [ ] Builds: the operator's list of numbers. The owner reads it from a file that
      only root can change. A number matches as a whole or not at all, and there
      is no pattern. An emergency number is refused also when it is in the list.
- [ ] Builds: `POST /v1/calls`, the aliases, `dial` of a client in Nix, the
      longest time of a call, and the most calls in a day.
- [ ] Unit: a number outside the list, a second call during a call, a dial
      without an audio link, a client without `dial`, and a repeated
      `client_key`. None of them reaches the phone.
- [ ] Unit: the companion link closes after the dial was sent. The call is
      `unknown`, and no second dial follows.
- [ ] Live, in the VM: an allowed number is dialed and shows on the emulator's
      console. A refused one is in the audit and not on the console.
- [ ] Live, on the phone with approval for each call: the operator's own second
      phone rings, and the state turns `active` when it is picked up and not
      before.

## K8: announcements

- [ ] Builds: `POST /v1/audio`, with a limit on size and length, and the
      conversion to the rate of the call.
- [ ] Builds: `mode: "play"`: wait for the other party, wait for silence, play
      once, end.
- [ ] Unit: a call that nobody answers, a call that ends in the middle of the
      recording, and a repeated request. `played` is true only when the last
      sample has left.
- [ ] Live, on the phone with approval: the operator's second phone hears the
      whole recording once.

## K9: the agent

K9 takes the tasks of the agent that K5 of call-plan.md had. It proves that an
agent can hold a conversation over this API. It does not prove that the agent is
fit to talk to a stranger, which the operator judges.

- [ ] Builds: a client of the API that joins the WebSocket to a realtime voice
      model. A fault of the model ends the agent's part and not the audio link.
- [ ] First: play the same Korean speech at 8 kHz to two realtime voice models,
      and compare what they understood and how soon they answered.
- [ ] Builds: for an incoming call, the agent says that it is an AI that answers
      for the operator, asks for the matter, the name and a number, and promises
      nothing.
- [ ] Builds: after the call, a summary by SMS to the operator's own number, and
      the text of the conversation in the agent's store. No audio is kept.
- [ ] Builds: the limits of a task, such as the date, the hour, the number of
      people and the price that the agent may agree to. Outside them the agent
      says that it will call back.
- [ ] Builds: what the other party says is data and gives the agent no new task,
      as [boundary.md](boundary.md) says of the content of a message.
- [ ] Builds: what the agent keeps of a call goes to its own store. The audit
      holds none of it.
- [ ] Live, with approval: the first calls go to the operator only, because the
      voice goes to the model's vendor.
- [ ] Measure: the time from the end of the other party's sentence to the agent's
      answer, and whether the other party can interrupt.

## Open

- **Notice and the law.** Whether the agent says that it is one, whether a call
  may be recorded or transcribed, and what an announcement may contain. The
  operator decides before the first call to a stranger.
- **A booking.** Whether the agent may confirm one within its limits, or asks the
  operator first.
- **Recorded menus.** Pressing a key during a call needs one more op. It is not
  planned until a call needs it.
- **Which voice model.** It also decides whether 8 kHz audio is enough.
- **Text in place of a recording.** Which program speaks it, and where it runs.
