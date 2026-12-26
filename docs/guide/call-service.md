# Run the call service

`puppetroid-calls` lets a program on the network answer the phone. The program
is a client: it sees a call that rings, answers it, hears and speaks over a
WebSocket, and hangs up. The service is an adapter that holds the claim `calls`
and serves an HTTP API. A client that the host lets dial also
[places a call](#placing-a-call).

```text
client --HTTP, WebSocket--> call service --owner.sock--> owner --USB--> phone
                                                           │
                                                           └--audio.sock--> helper --Bluetooth--> phone
```

The commands go over USB and the voices over Bluetooth.
[Call ops](../design/calls.md#call-ops) and [The audio of a call](../design/calls.md#the-audio-of-a-call)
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

[The options reference](../reference/options.md) lists each option of `calls`
with its type, its default and its rule. With `enable`, the module runs
`puppetroid-calls serve` as the service `puppetroid-calls`.

[Pair the audio link](audio-link.md) says how the phone gets its bond with the
host.

A device without `audioLink` has no audio. A client can answer a call there, but
the WebSocket is refused with `no_audio_link` and the call ends after 5 seconds.

## Numbers

The operator allows each number whose calls a client may have, and blocks each
number whose calls the service declines. A number is allowed, blocked, or neither.
No request of the API changes or shows the numbers.

| Command | Does |
| --- | --- |
| `puppetroid calls allow <number>` | Serves the calls of this number from the next one on. A blocked number is blocked no more |
| `puppetroid calls deny <number>` | Takes the number off the list, so its caller is a stranger. A call that rings right now is served no more, unless [`others`](#calls-of-others) is `serve`, and a call that a client holds goes on |
| `puppetroid calls block <number>` | Declines the calls of this number from the next one on, and takes it off the list. A call that rings right now is served no more, but rings on, and a call that a client holds goes on |
| `puppetroid calls unblock <number>` | Declines the calls of this number no more. The number does not go back on the list |
| `puppetroid calls list` | Prints each allowed number, or with `--blocked` each blocked one |

A call from a blocked number reaches no client by any route. The service declines
it as soon as it hears of the call, whatever [`others`](#calls-of-others) says.

A call from any other number, or one that shows no number, is the call of a
stranger. By default it reaches no client by any route either, and rings on.
[`others`](#calls-of-others) can decline it or show it to the clients.

The same number has several forms. The list holds one of them, and the service
brings the number of a call to that form and compares it as a whole:

| The phone shows | The service compares |
| --- | --- |
| `+821000000001`, with spaces, dots, hyphens or parentheses in it or not | `+821000000001` |
| `010-0000-0001`, with `country = "+82"` | `+821000000001` |
| `010-0000-0001`, without `country` | Nothing. The caller counts as a stranger |
| `1588-0000`, a number of 3 to 15 digits that starts with no `0` | `15880000` |
| `00821000000001`, a number of more than 15 digits with its country code, a word, or no number | Nothing. The caller counts as a stranger |

- The commands refuse a number with a leading `0`, because it does not say
  its country. They take `+82 10-0000-0001` and `1588-0000`. They also refuse
  `+82 010-0000-0001`, because no Korean number has that `0` after the country
  code and no call would match. They know 102 calling codes with this rule, and
  take a `0` after any other one, such as `+39 06 0000 0001`.
- `country` drops the leading `0`. That is right for Korea, Japan, Germany, France
  and the United Kingdom, and wrong for Italy, where the `0` belongs to the number.
- The network tells the phone the number, and a caller can forge it. The list
  says whose calls ring for an agent. It does not prove who speaks.
- A block holds only for a number that the service can read. A blocked caller who
  hides the number counts as a stranger. So does one whose number the phone shows in
  the national form while `country` is not set.

The numbers are in the file `state.db` in `/var/lib/puppetroid-calls`. It holds them
in clear, each with whether it is allowed or blocked, and nothing else. No log line
holds a number or audio.

### Calls of others

`others` says what happens to the call of a stranger, whose number is neither
allowed nor blocked, is hidden, or cannot be read as a number:

| `others` | The call |
| --- | --- |
| `ring`, the default | Rings on and reaches no client |
| `decline` | Is declined and reaches no client |
| `serve` | Reaches each client with `stranger` as its `caller`, and `null` as its `number` when the service can read none |

`decline` and `serve` need `country`, because without it the service takes an
allowed or a blocked number in the national form for that of a stranger.

With `serve`, a client may answer anybody who knows the number of the phone, such as
[the example client](#an-example-client), which answers each call that it sees. A
client that is not for strangers has to look at `caller`. The service reads the
numbers at each request and at each change of a call, so `caller` turns into
`stranger` when you deny the number of a call that rings or is on.

With `others = "decline"`, the service declines a ringing call whose number is
not on the list, is hidden, or cannot be read as a number. It does so as soon as
it hears of the call, also of one that already rings when the service starts. It
asks again every second while the call still rings.

- Everybody who is not on the list is declined, such as a doctor, a courier, or
  emergency services that call back. An empty list declines every call, and so
  does a lost one: the service makes a new list when `state.db` is gone. The
  blocked numbers are then lost too.
- Allow the numbers first and let each of them call once with `ring`. The log says
  `call <id> rings` for a call that is allowed, and `a call rings that no client is
  served` for one that `decline` would decline. A wrong `country` makes an allowed
  number look like another one.
- The phone tells the number once, when the call begins to ring. If Android learns
  the number only later, the call counts as hidden. Nobody checked whether that
  happens on a phone.
- A call that a person answered goes on, also when the person was faster than the
  decline. The last of the [four open cases](../design/call-service.md#who-ends-a-call) is the exception.
- The service decides when it hears of a call. `deny` and `block` let a call of the
  number that rings right now ring on. `allow` serves the next call of the number.
  For one that rings right now, the service stops asking, but the phone may have
  declined it already. After the service lost the owner, it hears of a ringing call anew.
- Without the USB link or the service, a call rings on. A service that cannot read
  the list stops without declining, and systemd starts it again after 5 seconds.
  For a call that it already asked about, it only stops asking.
- The phone may ring for a moment before the decline. What the caller hears depends
  on the carrier, and nobody checked it.
- The owner tells the service of no call inside another app, such as a messenger, so
  such a call rings as before.

The log says that a call was declined, also one of a blocked number. In
[the owner's audit](../design/audit.md#the-audit) the call ends with `adapter` as `why`, as after a client's decline, and the request
`call.end` has the `ref` `not_allowed`. A decline of a person at the phone ends with
`other`. The audit has the number only as a hash.

The audit names the client that answered a call, placed one, opened its audio, or
ended it, as `client:<name>` in the `ref` of `call.answer`, `call.dial`, `call.audio`
and `call.end`. A `call.end` without a `ref` comes from the service itself, such as
after `unattended`. The audit holds no word of what anybody said.

The log of the service has one line for each call that a client held, once the call is
over. The line says when the audio of the call opened and closed, and for how many
seconds the audio that the clients sent was not silent. It has no number and no audio:

```text
call c9 audio: opened 2026-01-01T09:00:05+00:00, closed 2026-01-01T09:01:05+00:00, the client sent 12.5 s that were not silent
call c7 audio: never opened
```

## API

[The reference of the API](../reference/calls-api.md) is all that a client's author
needs. It lists each route, the fields of a call, the messages of the WebSocket, the
close codes, the errors and the limits. It also says how the API may grow, and what a
client does with a value that it does not know. The sections here explain the API to
the operator, who knows the host and its options.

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

The `number` of [a call](../reference/calls-api.md#shape-call) is the one that
[the list](#numbers) has. A call that reached `longestCall` ends with `time_limit` as
`why`, and one whose Bluetooth link was lost, or brought no audio for 10 seconds, with
`audio_link`. `link` says that the owner's link to the phone was lost.

Each client sees every call of an allowed number, and with `others = "serve"` those
of strangers too. One client holds a call: the one
that answered it first, or the one that [took it](#taking-a-call-over) since. Another
client gets `held_by_another` for `answer`, `end` and `audio`.

### The events

```text
event: call
data: {"id": "c7", "number": "+821000000001", "caller": "listed", "state": "ringing", "held_by": null, "why": null}
```

An event carries the whole call each time something in it changed. The stream
begins with the calls that ring or are on, so a client that connects again learns
what is on now. It does not repeat what the client missed. A client that lost its
stream during a call reads how the call ended from `GET /v1/calls/<id>`. A comment
line comes every 15 seconds when nothing else does. When the phone refuses the
answer of a client, the streams of the other clients get an event, so that one of
them may take the call. The service ends a stream whose client left 100 events
unread, and the client connects again.

A call whose number was blocked while nobody held it is gone for the clients. So is
one whose number was denied, unless `others` is `serve`. The
service reads the list at each request and at each change of a call, so every
request for that call gets `not_found` at once. A stream that had shown the call
gets one event for it at the call's next change:

```json
{"id": "c7", "number": null, "caller": null, "state": "withdrawn", "held_by": null, "why": null}
```

It says nothing of the call itself, which may still ring, be on, or be over. Any
other stream gets no event for the call. When the operator allows the number again
before the call is over, the clients see the call again.

### Taking a call over

A client with `take = true` can take a call from the client that holds it, for example
to let a person go on with a call that a program answered. The other party stays
connected and hears [a short silence](../design/call-service.md#the-gap-of-a-take).

```nix
puppetroid.adapters.calls.calls.clients = {
  first.tokenHash = "sha256:<hex>";
  second = {
    tokenHash = "sha256:<hex>";
    take = true;
  };
};
```

The client opens the WebSocket with `?take=true`. The service closes the WebSocket of
the client that had the call with 4005, and that client can no longer hear or end the
call. `take` is off by default, and it changes nothing for the clients without it.

- A client with the right can take each call that a client holds, also from a client
  that has the right too. Nobody is asked first, and only the events say that it
  happened.
- A call that still rings, that a person at the phone answered, or that somebody is
  ending is not taken. After an `end` that had no effect, the call can be taken again
  5 seconds later.
- A client that takes a call and opens no audio ends it, as a client that answers one
  and opens no audio does. When the last WebSocket had closed before the take, the 5
  seconds are not counted anew.
- A call that was taken ends `longestTaken` after its answer, by default an hour,
  when that is later than `longestCall`. Each further take leaves that time as it is.
- The client that lost the call can take it back only when it has the right itself.

### Placing a call

A client places a call only when the host gives it the right, and only on a phone
whose device has [`dial.enable`](../reference/options.md).

```nix
puppetroid.devices.phone1.dial.enable = true;
puppetroid.adapters.calls.calls = {
  country = "+82";
  dialsPerDay = 20;
  neverDial = [ "+8260" ];
  clients.first = {
    tokenHash = "sha256:<hex>";
    dial = "listed";
  };
};
```

`dial` is `"none"` by default. With `"listed"`, the client dials each number that
`puppetroid-calls allow` allowed, when it is a number of `country` or has no country
code. With `"any"`, it dials each number of `country` that is not blocked. The
service decides whom a client may call. The owner and the phone refuse only what is
no number, and the phone refuses emergency numbers.

- The service turns the number into the one form with the country code, and then
  looks it up and dials it. So `010-0000-0001` and `+82 10 0000 0001` are the same
  number. Evaluation fails for a client with `dial` when `country` is not set.
- No client dials a blocked number or a number with the code of another country.
- A number without a country code, such as `15880000`, is dialed as it is written.
  Only a client with `"listed"` dials it, and only when `allow` allowed it. A client
  with `"any"` dials none.
- `neverDial` lists how the numbers start that no client dials, also when `allow`
  allowed them. An entry is a `+`, the country code and the digits after it, without
  the `0` that the national form has there. `"+8260"` keeps each client from 060 in
  South Korea, where the caller pays by the minute. The list is empty by default: the
  service knows no such number of any country, so list them for the country of this
  host. Evaluation fails for an entry that is not a `+` and 1 to 15 digits. The
  service does not start with an entry that keeps the `0`, such as `+82060`.
- The clients together place at most `dialsPerDay` calls in 24 hours. A dial that
  failed does not count.
- The service writes a dial to its state directory before it sends anything to the
  phone. A request that comes again with the same `client_key` gets the dial that is
  there, and the phone dials once.
- When no answer comes from the phone, or the service starts again while it waits,
  the dial is `unknown`. The service never sends it again. When the call of such a
  dial shows up, also after a restart, the service ends it.
- The client that placed the call holds it from the start. The 5 seconds without a
  WebSocket do not run while the call is `dialing`. They begin when the other party
  picks up, and `longestCall` counts from then too. The owner ends a call that
  nobody picks up after the device's `dial.ring`, with `time_limit` as `why`.
- A client with `take` can take the call once the other party picked up.

The service refuses a dial at once, with an error, when it can decide itself: the
client has no right, the number is not allowed for it, the limit is reached, a call
is on, or the owner is away. Nothing is written and nothing is dialed then. A dial
that the phone or the owner did not place is `failed` and has a `reason`.

### The WebSocket

[The reference](../reference/calls-api.md#the-websocket) lists each message with its
fields. These rules say how a client uses them:

- The client has 5 seconds after its answer to open the WebSocket, and 5 seconds
  to open it again after it closed. The service then ends the call. `start` comes
  again on each WebSocket.
- The client may open the WebSocket as soon as `answer` returned. `start` comes
  once the call carries audio. Before it, a client may send `end` and nothing
  else.
- `longestCall` counts from the answer, and so does
  [`longestTaken`](#taking-a-call-over). A WebSocket that is opened again gets in
  `seconds_left` what is left then, or 0 once the service hangs up.
- A client may send audio faster than it is spoken, up to 50 seconds ahead. The
  service closes the WebSocket of one that sends more. A client sends `mark` after
  a sentence to learn when it has left for the phone, and `clear` when the other
  party interrupts.
- Audio that has not left is lost when the WebSocket closes, so a client waits
  for a `mark` before it closes or sends `end`.
- A second WebSocket of the same client takes the place of the first one, so a
  client whose network changed need not wait for the old connection to die.
- The service pings a client that sent nothing for 5 seconds, and closes when
  nothing comes in the next 2.5. Most libraries answer a ping by themselves while
  the program reads.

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
If Android reports a [change of audio mode](../design/audio-link.md#a-call-on-hold)
after the app call ends, the companion leaves the call on hold because a
second app may be using the phone. The call ends as `audio_link` after 10
seconds on hold without another known call or an app's voice to explain it,
or after 10 seconds without audio once the call resumes. A
Bluetooth link that drops during the person's call ends nothing. The client gets
events of the person's call only when he picked it up and the clients see the calls
of its number.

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
  See [The audio of a call](../design/calls.md#the-audio-of-a-call).
- An app may use no Telecom, the part of Android that knows of calls, and play its
  voice as another kind of sound. The companion does not see such a call.

When something is wrong, the service closes the WebSocket with one of
[the close codes](../reference/calls-api.md#close-codes). After any of
them but 4001 and 4005, the call stays the client's for 5 seconds.

## Recordings

The service records a call so that the operator can later say what a client
said in it. A chat adapter keeps the texts that it sent in its outbox. The
recordings are that store for calls.

`calls.clients.<name>.record` says what is recorded while that client holds a
call:

| Value | What the file holds |
| --- | --- |
| `sent` (default) | One channel: the audio that the client sent, where the other party got it |
| `both` | Two channels: the client first, the other party second |
| `off` | Nothing. No file and no row |

A recording covers one stretch: the time in which one client had the audio of
a call open, from the `start` of the WebSocket to its close. A call that a
second client takes therefore leaves two recordings, each with the client that
held the call, and so does a client that opens the audio again. A placed call
is recorded from the moment the other party picks up, because that is when
`start` comes. The ringing before it is not recorded. Up to 5 seconds can lie
between two stretches of a call, and no file holds them.

The audio of the phone is the clock of a file. Each sample that came from the
phone adds one sample to the file, so a time in which the client sent nothing
is silence of the same length, and the two channels of `both` line up. The
client's audio stands where the service passed it on to the owner, which is at
most about one packet of the audio link before the phone played it. Audio that
the client took back with `clear` before it left is not in the file.

The files are FLAC, in `recordings/<id>.flac` under the state directory
`/var/lib/puppetroid-calls`, which only the user of the service reads. The
service runs `flac -5` for each stretch and gives it the samples as they pass.
A second of both sides at 16 kHz takes about 25 kB, and a second of the client
alone about 7 kB.

The table `recordings` in `state.db` has one row for each stretch:

| Column | Content |
| --- | --- |
| `id` | The number in the file's name, and in the `ref` `recording:<id>` of the audit. A number is never used twice |
| `call`, `client`, `sides` | The call's ID, the client that held it, and `sent` or `both` |
| `rate` | Samples in a second |
| `started`, `ended` | When the stretch began and ended, in seconds since the epoch. A stretch that the service did not live to close has no `ended` |
| `state` | `open` while it is written, `closed`, `cut` for a file that holds less than the stretch, `failed` when nothing is kept |
| `frames` | The length of the file in samples of one channel |
| `gaps` | The parts of the file that are silence in place of audio that was dropped, each as its first sample and its length |
| `pcm`, `sha`, `size` | The SHA-256 of the samples that the file decodes to, the SHA-256 of the file, and its bytes |
| `reason` | Why a recording is `cut` or `failed` |
| `noted` | When the owner wrote the hashes into its audit |

No row, no log line and no record of the audit holds audio or a number. The
number of a call is in the `call` records of the audit as its keyed hash, so
`puppetroid audit find` leads from a number to the ID of its calls, and
`recordings list --call` from there to the files.

When a file is closed, the service logs both hashes and sends them to the
owner with [`call.recording`](../design/calls.md#recordings-of-a-call). The
record of the audit names the recording as `recording:<id>` in its `ref`. While
the owner is away or its audit takes no record, the row waits without `noted`,
and the service sends the hashes when the owner is back, and at the next start.

After `calls.keepRecordings` days, 30 by default, the service deletes a
recording, its file and its row. It looks once an hour, and never deletes one
that is still written. The record in the audit stays.

No route of the API serves a recording. These commands read them, as root, as
the user of the service, or as one of `puppetroid.operators`:

```console
$ puppetroid-calls recordings list
57 c7 first sent 2026-01-01T09:00:00+00:00 42.0 0.0 closed noted
$ puppetroid-calls recordings verify 57
57 ok
$ puppetroid-calls recordings export 57 | base64 -d > call.flac
```

- `list` prints the ID, the call, the client, the sides, the start in UTC, the
  seconds in the file, the seconds of it that were dropped, the state, and
  `noted` once the audit holds the hashes. `--call <id>` keeps the recordings
  of one call.
- `verify` hashes each file, decodes it and hashes the samples, and compares
  both with the row. It prints `ok`, `file differs`, `pcm differs` or `missing`
  for each, and exits with 1 unless all are `ok`. To check a file against the
  audit, compare the hashes of its `call.recording` record with the row.
- `export` checks the file as `verify` does, and prints nothing unless it is
  `ok`. Then it asks the owner to write a `call.recording` record with the
  event `exported` and the hashes of the file, and prints nothing when the
  owner does not take it. Then it prints the file in base64, because the
  socket of an operator's command carries text. That record names the adapter.
  The line of the command in `journalctl -t puppetroid-calls-cli` names the
  user who ran it. For an operator the whole file passes through the memory of
  that socket's relay, about 120 MB for an hour of both sides.

What can go wrong, and what is left:

| Fault | The call | The recording |
| --- | --- | --- |
| The disk is slow or stands still | Goes on without delay. The audio does not pass through the disk | The service keeps up to 5 seconds for the encoder. What comes after that is dropped, the file gets silence of the same length, and `gaps` names it. A disk that does not take the end of a file within 20 seconds leaves the row `open` for the next start |
| The disk is full | Goes on | `cut`, with the hashes of what the file holds, or `failed` when it holds nothing. When `state.db` takes no row, there is no recording, and the log says so |
| `flac` dies | Goes on | `cut` at that point. The next stretch starts a new encoder |
| `flac` is missing | The service does not start, and says so, unless every client has `record = "off"` | |
| The process of the service dies | The owner ends the call | The encoder writes the file itself, so it finishes the file with all that the service gave it. The next start hashes the file and sets the row to `cut`, without `ended`. A file without a row is deleted |
| The whole unit is killed, as by `systemctl kill -s KILL` or a stop that runs out of time | The owner ends the call | The encoder dies too. The file lacks what the encoder had not written, up to 8192 bytes of FLAC, which is half a second of speech or minutes of silence. The next start sets the row to `cut`, or to `failed` when nothing decodes |
| The service is stopped or restarted | The owner ends the call | The encoder does not take the signal of the stop, so it ends the file. The service waits until the file is closed, and the next start sends the hashes |

Recording both sides of a call can need the consent of the other party,
depending on where the call takes place. The service plays no notice. What a
client says at the start of a call is the client's.

## An example client

[`calls-client.py`](calls-client.py) answers each call that it sees, plays
a tone of 10 seconds, stops it with `clear` when the other party speaks, and
hangs up. It needs Python and `aiohttp`:

```sh
CALLS_URL=http://10.0.0.1:7443 CALLS_TOKEN=<token> python3 docs/guide/calls-client.py
```

A test runs it against the service.
