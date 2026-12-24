# The call service

`puppetroid-calls` lets a program on the network answer the phone. The program
is a client: it sees a call that rings, answers it, hears and speaks over a
WebSocket, and hangs up. The service is an adapter that holds the claim `calls`
and serves an HTTP API. Placing a call is not built, see
[call-api-plan.md](call-api-plan.md#k7-dialing).

```text
client --HTTP, WebSocket--> call service --owner.sock--> owner --USB--> phone
                                                           │
                                                           └--audio.sock--> helper --Bluetooth--> phone
```

The commands go over USB and the voices over Bluetooth.
[Call ops](design.md#call-ops) and [The audio of a call](design.md#the-audio-of-a-call)
say what the owner does.

## Declaring it

```nix
imports = [ puppetroid.nixosModules.default puppetroid.nixosModules.calls ];
puppetroid.devices.phone1.audioLink.enable = true;
puppetroid.adapters.calls = {
  device = "phone1";
  calls = {
    enable = true;
    listen = "10.0.0.1:7443";
    country = "+82";
    clients.first.tokenHash = "sha256:<hex>";
  };
};
```

| Option of `calls` | Rule |
| --- | --- |
| `enable` | Runs `puppetroid-calls serve` as the service `puppetroid-calls`, with a user and a state directory of its own and the sandbox of a chat adapter |
| `listen` | The address and port of the API, `127.0.0.1:7443` by default. The API has no TLS, and it carries tokens and voices, so the network has to encrypt. The module opens no firewall port |
| `clients.<client>.tokenHash` | The SHA-256 of the client's token, as [the chat API](chat.md#api) has it |
| `longestCall` | The seconds after its answer at which the service ends a call, 180 by default |
| `country` | The calling code of the numbers that the phone shows with a single leading `0`, such as `+82`. `null` by default. See [Numbers](#numbers) |
| `others` | What happens to a call of no allowed number. `ring`, the default, lets it ring on. `decline` declines it and needs `country`. See [Calls of others](#calls-of-others) |

When `audioLink` is enabled and the bond is missing, the owner opens
Bluetooth settings on the unlocked phone to [pair it](audio-link.md#pairing).
It looks for `audioLink.name`, which defaults to `puppetroid`. Give nearby
hosts distinct names. The owner recognizes the Android 14 emulator screens in
English and Korean. On an unfamiliar screen it stops and reports `UNKNOWN_SCREEN`.

On a device with `audioLink`, the owner keeps the phone connected to the host between
calls, so an answer goes to the phone at once. If the link is down at that moment, the
phone rings for up to 10 more seconds while the owner waits for it. If the link does
not come up, `answer` returns `no_audio_link` and the call keeps ringing. You can try
again. Declare `audioLink` for a phone that nobody uses for calls by hand.
[Why the link stays up](audio-link.md#why-the-link-stays-up) says what happens
otherwise.

A device without `audioLink` has no audio. A client can answer a call there, but
the WebSocket is refused with `no_audio_link` and the call ends after 5 seconds.

## Numbers

The operator allows each number whose calls a client may have. No request of the
API changes or shows the list.

| Command | Does |
| --- | --- |
| `puppetroid calls allow <number>` | Serves the calls of this number from the next one on |
| `puppetroid calls deny <number>` | Takes the number off the list. A call that rings right now is served no more, and a call that a client holds goes on |
| `puppetroid calls list` | Prints each allowed number |

A call from any other number, or one that shows no number, reaches no client by
any route. The service does nothing with it, so it rings on, unless
[`others`](#calls-of-others) is `decline`.

The same number has several forms. The list holds one of them, and the service
brings the number of a call to that form and compares it as a whole:

| The phone shows | The service compares |
| --- | --- |
| `+821000000001`, with spaces, dots, hyphens or parentheses in it or not | `+821000000001` |
| `010-0000-0001`, with `country = "+82"` | `+821000000001` |
| `010-0000-0001`, without `country` | Nothing. The call reaches no client |
| `1588-0000`, a number of 3 to 15 digits that starts with no `0` | `15880000` |
| `00821000000001`, a word, or no number | Nothing. The call reaches no client |

- `allow` and `deny` refuse a number with a leading `0`, because it does not say
  its country. They take `+82 10-0000-0001` and `1588-0000`. They also refuse
  `+82 010-0000-0001`, because no Korean number has that `0` after the country
  code and no call would match. They know 102 calling codes with this rule, and
  take a `0` after any other one, such as `+39 06 0000 0001`.
- `country` drops the leading `0`. That is right for Korea, Japan, Germany, France
  and the United Kingdom, and wrong for Italy, where the `0` belongs to the number.
- The network tells the phone the number, and a caller can forge it. The list
  says whose calls ring for an agent. It does not prove who speaks.

The list is the file `state.db` in `/var/lib/puppetroid-calls`. It holds the numbers
in clear and nothing else. No log line holds a number or audio.

### Calls of others

With `others = "decline"`, the service declines a ringing call whose number is
not on the list, is hidden, or cannot be read as a number. It does so as soon as
it hears of the call, also of one that already rings when the service starts. It
asks again every second while the call still rings.

- Everybody who is not on the list is declined, such as a doctor, a courier, or
  emergency services that call back. An empty list declines every call, and so
  does a lost one: the service makes a new list when `state.db` is gone.
- Allow the numbers first and let each of them call once with `ring`. The log says
  `call <id> rings` for a call that is allowed, and `a call rings that no client is
  served` for one that `decline` would decline. A wrong `country` makes an allowed
  number look like another one.
- The phone tells the number once, when the call begins to ring. If Android learns
  the number only later, the call counts as hidden. Nobody checked whether that
  happens on a phone.
- A call that a person answered goes on, also when the person was faster than the
  decline. The last of the [four open cases](#who-ends-a-call) is the exception.
- The service decides when it hears of a call. `deny` lets a call of the number that
  rings right now ring on. `allow` serves the next call of the number. For one that
  rings right now, the service stops asking, but the phone may have declined it
  already. After the service lost the owner, it hears of a ringing call anew.
- Without the USB link or the service, a call rings on. A service that cannot read
  the list stops without declining, and systemd starts it again after 5 seconds.
  For a hidden number, or a call that it already asked about, it only stops asking.
- The phone may ring for a moment before the decline. What the caller hears depends
  on the carrier, and nobody checked it.
- The owner tells the service of no call inside another app, such as a messenger, so
  such a call rings as before.

The log says that a call was declined. In [the owner's audit](design.md#the-audit)
the call ends with `adapter` as `why`, as after a client's decline, and the request
`call.end` has the `ref` `not_allowed`, which a client's does not have. A decline of a
person at the phone ends with `other`. The audit has the number only as a hash.

## API

Every request carries `Authorization: Bearer <token>`. An answer is JSON, and a
refusal is `{"error": <name>}`.

| Request | Does |
| --- | --- |
| `GET /v1/events` | Streams the calls as server-sent events and stays open |
| `GET /v1/calls` | Lists the calls that ring or are on, as `{"calls": [...]}` |
| `GET /v1/calls/<id>` | Returns one call. The service remembers the last 100 that ended, until it starts again |
| `POST /v1/calls/<id>/answer` | Answers a ringing call. The client then holds it. A repeated request of the holder answers 200 and does nothing |
| `POST /v1/calls/<id>/end` | Hangs up a call that the client holds, or declines a ringing one that nobody holds. When a person picks up before the decline arrives, it answers `not_held` and the call goes on. For a call that ended, it answers 200 and does nothing |
| `GET /v1/calls/<id>/audio` | Upgrades to [the WebSocket](#the-websocket) |

`answer` and `end` have no body and return the call as it is then. A 200 says that
the phone took the request. The change of the call comes as an event.

The service closes a connection that sent no whole request for 60 seconds. It
closes one that sent an unknown token at once, or after about 10 seconds when the
request announced a body that did not arrive. It keeps at most 100 connections
that have not sent a whole request with a known token, and closes the oldest of
them when another one comes, so strangers cannot keep a client out by holding
connections open. A client that has sent only a part of its first request counts
among the 100. It may lose the connection and then has to send the request again.

A client with a token is trusted not to flood the service. Nothing limits how many
requests, connections and messages it sends, and one process serves all clients
and the audio. A client that sends without a pause can therefore delay the events,
the requests and the audio of the others.

### A call

```json
{"id": "c7", "number": "+821000000001", "state": "active", "held_by": "you", "why": null}
```

| Field | Content |
| --- | --- |
| `id` | The name of the call in every request. No later call has it again |
| `number` | The number as [the list](#numbers) has it, or null in the state `withdrawn` |
| `state` | `ringing`, `active` once the two sides are connected, `ended`, or `withdrawn` when the number was denied and no client held the call |
| `held_by` | `you`, `another` for another client, or null when no client answered. An `active` call with null was answered by a person at the phone |
| `why` | Null until the call ended |

| `why` | What ended the call |
| --- | --- |
| `client` | A client, with a request or over the WebSocket |
| `remote` | The other party hung up, or gave up ringing |
| `unattended` | The client that held it had no WebSocket in time |
| `time_limit` | It reached `longestCall` |
| `audio_link` | The Bluetooth link to the phone was lost, or brought no audio for 10 seconds |
| `link` | The owner's link to the phone was lost |
| `owner` | The service lost the owner. A call that still rings comes back with a new `ringing` event, and a call that a client held is ended |
| `other` | Anything else, such as a person at the phone |

Each client sees every call of an allowed number. One client holds a call: the one
that answered it first. Another client gets `held_by_another` for `answer`,
`end` and `audio`.

### The events

```text
event: call
data: {"id": "c7", "number": "+821000000001", "state": "ringing", "held_by": null, "why": null}
```

An event carries the whole call each time something in it changed. The stream
begins with the calls that ring or are on, so a client that connects again learns
what is on now. It does not repeat what the client missed. A client that lost
its stream during a call reads how the call ended from `GET /v1/calls/<id>`. A
comment line comes every 15 seconds when nothing else does. The service ends a
stream whose client left 100 events unread, and the client connects again.

A call whose number was denied while nobody held it is gone for the clients. The
service reads the list at each request and at each change of a call, so every
request for that call gets `not_found` at once. A stream that had shown the call
gets one last event for it at the call's next change:

```json
{"id": "c7", "number": null, "state": "withdrawn", "held_by": null, "why": null}
```

It says nothing of the call itself, which may still ring, be on, or be over. Any
other stream gets no event for the call.

### The WebSocket

A binary message is audio: 16-bit little-endian samples, one channel. A text
message is JSON with a `type`.

| Direction | Message | Meaning |
| --- | --- | --- |
| Service to client | `{"type": "start", "rate": 16000}` | The first message. `rate` is the number of samples a second, 8000 or 16000. The call decides it, and the audio does not say it |
| Service to client | `{"type": "mark", "name": "..."}` | The audio before this mark has left for the phone, or `clear` dropped it |
| Service to client | `{"type": "ended", "why": "..."}` | The last message. The service then closes with code 1000 |
| Client to service | `{"type": "mark", "name": "..."}` | Asks for the mark above. A name has up to 64 bytes of UTF-8 |
| Client to service | `{"type": "clear"}` | Drops the audio that has not left yet |
| Client to service | `{"type": "end"}` | Hangs up |

- The client has 5 seconds after its answer to open the WebSocket, and 5 seconds
  to open it again after it closed. The service then ends the call. `start` comes
  again on each WebSocket.
- The client may open the WebSocket as soon as `answer` returned. `start` comes
  once the call carries audio. Before it, a client may send `end` and nothing
  else.
- A client may send audio faster than it is spoken, up to 50 seconds ahead. It
  sends `mark` after a sentence to learn when the other party has heard it, and
  `clear` when the other party interrupts.
- Audio that has not left is lost when the WebSocket closes, so a client waits
  for a `mark` before it closes or sends `end`.
- A second WebSocket of the same client takes the place of the first one, so a
  client whose network changed need not wait for the old connection to die.
- The service pings every 5 seconds, and closes when no answer comes in 2.5. Most
  libraries answer a ping by themselves while the program reads.

While a person at the phone has a call of his own, Android puts the held call on
hold, and nothing of the person's call reaches the client. The WebSocket stays open
and brings no audio, and what the client sends waits, with its marks. `longestCall`
counts on. The same holds for a call that he picks up, one that he dials, from the
moment he dials it, and one that he takes in an app such as a messenger. A call that
only rings changes nothing.

The owner disconnects Bluetooth for the person's call. The audio resumes when the
held call comes off hold and Bluetooth has reconnected.
On API 30, the companion leaves the call on hold after an app call.
Android 11 cannot report changes in audio mode to the companion.

On API 31 and later, the companion can resume a call it answered. It must
have seen another call dialing or active within 2 seconds of the hold.
Once only the held call remains and no app plays voice audio, the companion
waits 2 seconds before it resumes the call.
If Android reports a [change of audio mode](audio-link.md#a-call-on-hold)
after the app call ends, the companion leaves the call on hold because a
second app may be using the phone. The call ends as `audio_link` after 10
seconds on hold without another known call or an app's voice to explain it,
or after 10 seconds without audio once the call resumes. A
Bluetooth link that drops during the person's call ends nothing. The client gets
events of the person's call only when he picked it up and its number is allowed.

An app may hide its calls from the companion. A held call that Android put on hold
for such a call ends after 10 seconds, unless the app's voice plays, because the
companion cannot see when the app's call is over.

The same happens while the USB link to the phone is down, because the owner then
cannot know whose call is active. The audio goes on once the link is back. When
it stays away for 30 seconds, the WebSocket closes 2 seconds later with code
4003, and another one is refused with `no_audio_link`. The phone ends the call
by itself after 30 seconds without the link. The service learns that only over
the next link, so until then it shows the call as `active` and answers `end`
with `not_connected`.

A part of a person's call may still reach the client, and the client's audio
that call, in three cases:

- The owner takes a USB link that falls silent for lost after 6 seconds.
- The link is up when the person's call begins, and the phone reports the call a moment
  after it began. The line that says so passes the
  files of messages that wait in the companion, and not what USB already carries.
  See [The audio of a call](design.md#the-audio-of-a-call).
- An app may use no Telecom, the part of Android that knows of calls, and play its
  voice as another kind of sound. The companion does not see such a call.

The service closes the WebSocket with one of these codes when something is wrong.
The call stays the client's for 5 seconds:

| Code | Reason | What happened |
| --- | --- | --- |
| 1008 | What was wrong | The client sent a message that is not in the table, an odd number of bytes, or audio before `start` |
| 1009 | | The client sent a message of more than 1 MiB. A client that still sends may see the connection reset instead |
| 4001 | `replaced` | The client opened another WebSocket for the call |
| 4002 | `too_much_audio` | The client sent more than 50 seconds of audio that has not left. The service drops no part of it silently |
| 4003 | `audio_lost` | The owner closed the audio and the service knows of no end of the call. This happens after more than 1000 marks that have not come back, when the USB link to the phone stayed away for 30 seconds, or when the Bluetooth link came back at another rate |
| 4004 | `too_slow` | The client did not take audio for 3 seconds. The code may not reach it, because the connection is full |

### Errors

| Status | Error |
| --- | --- |
| 400 | `invalid_request` |
| 401 | `unauthorized` |
| 404 | `not_found`: no such route, or no call that the client may see |
| 405 | `method_not_allowed` |
| 409 | `held_by_another`, `not_held` for a call that no client answered, `not_ringing` for a call that a person answered, `ended`, or `busy` while another call is on |
| 426 | `upgrade_required`: the request for the audio was no WebSocket handshake |
| 502 | `rejected`: the phone or the owner did not act |
| 503 | `not_connected`: the owner has no link to the phone, or does not know yet who answered the call. `no_audio_link`: the phone's audio does not reach the owner |
| 504 | `unknown`: no answer came from the phone, and it may have acted. After `answer`, the client holds the call and watches the events. An event with `held_by` null then says that the call is not the client's |

## Who ends a call

No call goes on without someone who attends it:

| What fails | Who ends the call | After |
| --- | --- | --- |
| The client never opens the WebSocket, or it closes | The service | 5 seconds |
| The client's network vanishes | The service | At most 7.5 seconds until the missed ping, then 5 seconds |
| The client talks on | The service | `longestCall`, counted from the answer |
| The service dies | The owner, `unattended` in its audit | 10 seconds without an audio connection |
| The service hangs | The owner, `unattended` in its audit | About 18 seconds at 16 kHz and 23 at 8 kHz, measured on Linux. The audio connection stays open until the owner holds 160000 bytes that the service does not read, and only then do the 10 seconds begin |
| The owner dies | The companion on the phone | 30 seconds |
| The USB link to the phone breaks and stays away | The companion on the phone | 30 seconds. The WebSocket closes after 32 |
| The service lost the owner and finds it again | The service | At once |
| The service lost the owner and does not find it | The owner, `unattended` in its audit | At most 12 seconds, because the service closes the WebSocket and the audio of the call after 2 |
| The owner starts anew | The service, or the owner itself when the service is gone too | At once, or after 10 seconds without an audio connection |
| The phone refuses to hang up, or does not | Whoever wanted the end asks again | Until the call is gone |

A service that starts during a call does not serve that call, because it does not
know who answered it, and the owner ends the call.

An `end` waits for an `answer` of the same client that is still on its way. The
phone may refuse the answer because a person picked up first. The client then
holds nothing, and the call of that person goes on.

These rules leave four cases open:

- Without `audioLink` the owner ends no call for want of an audio connection. A
  service that dies within the 5 seconds after an answer leaves that call to the
  other party.
- After `unknown` the service takes the call for the client's. When the owner
  learns from the phone that the client's answer did not take the call, it refuses
  the service's end, and the call goes on without a holder. A companion that gives
  no result for 30 seconds while its link stays up never says so. The service then
  ends the call when the client does not come, also when a person has it.
- When Android kills the companion's process during a held call, Android gives the
  call to the phone's own dialer. The companion no longer sees it, nor a call that
  comes before it is over. The client gets `ended` with `other`, and nobody hangs up
  the call. It goes on until the other party or a person at the phone ends it. This
  was tried on the Android 14 emulator.
- Between a person's tap and the moment Android reports the call as active, the
  phone still takes the call for a ringing one. An `end` of a client, or the decline
  of `others`, that arrives then declines the call that the person just answered.

## An example client

[`calls-client.py`](calls-client.py) answers each call of an allowed number, plays
a tone of 10 seconds, stops it with `clear` when the other party speaks, and
hangs up. It needs Python and `aiohttp`:

```sh
CALLS_URL=http://10.0.0.1:7443 CALLS_TOKEN=<token> python3 docs/calls-client.py
```

A test runs it against the service.

## How it is built

The code is in `puppetroid.adapter.call_service`:

| Module | Holds |
| --- | --- |
| `numbers` | The list, and the one form of a number |
| `desk` | The calls: their state, which client holds each, and the times after which one ends. It knows nothing of HTTP |
| `talk` | One WebSocket and one `call.audio` connection, joined |
| `api` | The routes, the tokens, and the errors |
| `cli` | `serve`, `allow`, `deny` and `list` |

A call moves only forward, from `ringing` to `active` to `ended`, and either of the
first two may end. Beside its state it has a holder or none, and a held call has a
WebSocket or a timer that ends it.

### Android versions

The default `companion` check runs the full suite on API 34. To test the
dialer with notification access on the three emulator images, run this from
the repository root.

```sh
nix build --no-link --impure --expr '
  let test = (builtins.getFlake (toString ./.)).checks.x86_64-linux.companion;
  in map (level: test.override { callApiLevel = level; }) [ 30 31 34 ]'
```

The check uses the owner's dialer query before it grants the role, after
the grant, and after it removes the role. Only the holder receives incoming
calls. The check compares the companion's call state with Android Telecom
while an app call is active and after it ends.

On the API 30 and 31 images, `cmd role` lacks `get-role-holders`. When
Android reports that command as unknown, the owner checks that user 0
is active and reads `telecom get-default-dialer`. Telecom reports the
active user's dialer. If another user is active or the query fails, the
owner stops before it changes the role.

The check posts a chat notification before the first call. On API 30,
the companion sends the messages with `shortcut_id` and `shortcut_label`
set to `null`. Android added `Ranking.getConversationShortcutInfo()` in
API 31.

### The model

[`spec/call_service.qnt`](../spec/call_service.qnt) models two clients, one call,
the owner and the phone. A client answers, opens a WebSocket, opens a second one
that takes the place of the first, declines, and hangs up. The answer and the
decline travel while a person picks up, the phone says later who answered, the
owner connection breaks and comes back or stays away, the service dies and may
start again, and the operator denies the number during the call. TLC checks in 11350 states, in 2 seconds, that:

- one client holds the call, and no other client hears or ends it;
- the service ends no call that a person answered;
- a held call without a WebSocket has the timer that ends it;
- an answered call gets an audio connection or ends;
- every answered call ends, also when the service or the owner connection is gone
  for good.

`spec/call_service_test.qnt` shows the trace that breaks one of them for each rule
that is left out. The model takes the rules of the owner from
[its own model](design.md#the-write-turn): an answered call without an audio
connection ends. It assumes that the phone hangs up at some point when it is asked
without end, and that the device has an `audioLink`. It leaves out the audio, the
length of each wait, a second call, the USB link, and the four cases above. It also
leaves out the decline of `others`, which the owner and the phone treat as the
decline of a client that the model has.

### The audio

The service holds no audio of its own. It passes each message on in both directions
and counts how much of the client's audio has not left. It reads the client's next
message once the owner took the last one, so a client that sends too fast is slowed
down by its connection, and `clear` waits only for the bytes in front of it. The owner
[drops what has not left](design.md#the-audio-of-a-call).

### What it adds in time

Measured on a Linux machine with a 24-core AMD Ryzen Threadripper PRO 5965WX that
ran other work, over the loopback address, at 16 kHz with a chunk every 20
milliseconds. Python processes stood in for the Bluetooth helper and the client.
Without the service, an adapter process took the client's place. The numbers leave
out Bluetooth, the network, and the phone's host, which is slower.

| What | Without the service, median and 99th percentile | With it |
| --- | --- | --- |
| A chunk from the helper to the client, 2000 chunks | 0.29 and 0.59 ms | 0.62 and 1.17 ms |
| A chunk from the client to the helper, 400 chunks | 20.25 and 20.66 ms | 19.73 and 21.21 ms |
| `clear` to its mark at the client, 80 times | 0.32 and 0.64 ms | 0.86 and 1.34 ms |
| `clear` to the first silent chunk at the helper, 80 times | 12.36 and 20.61 ms | 12.23 and 20.81 ms |

The service adds about 0.3 milliseconds each way. In the other two rows the wait
for the next chunk of the link takes the time, up to 20 milliseconds, because
[the link is the clock](design.md#the-audio-of-a-call). The time from `clear` to
silence in the ear of the other party also has what the helper, the Bluetooth link
and the phone hold, and that is not measured yet.

### The library

The service serves HTTP, an event stream and WebSockets with `aiohttp`. Only it and
the helper of the audio link, which has `dbus-fast`, have a dependency. The owner,
the chat core and `puppetroid-sms` get none, because the package `puppetroid-calls`
alone has it, and their packages do not contain `call_service`.

| Candidate, version in the flake | Packages it adds | Why or why not |
| --- | --- | --- |
| `aiohttp` 3.14 | 14, 13 MB | Serves all of it in the event loop that carries the audio |
| `websockets` 17.0, its server | 1 | Accepts only `GET` without a body, so the two `POST` routes would need a second HTTP server |
| `websockets` 17.0, the core without I/O | 1 | Leaves the HTTP server, the timers of the ping and the flow control to write and to defend against the network |
| `wsproto` 1.3 | 2, with `h11` | The same, with a parser for HTTP |

`http.server`, which the chat adapters use, gives each connection a thread. A
WebSocket would need two, and each chunk of audio would cross from the loop of
the owner connection to a thread and back. The token check is shared, in
`puppetroid.adapter.clients`.
