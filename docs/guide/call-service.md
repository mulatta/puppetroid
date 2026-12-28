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
`puppetroid-calls serve` as the service `puppetroid-calls`. The service makes
[its store](#the-store) when it finds none.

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

The numbers are in [the store](#the-store), in clear. No log line holds a number or
audio.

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
  emergency services that call back. An empty list declines every call.
- Allow the numbers first and let each of them call once with `ring`. The log says
  `call <id> rings` for a call that is allowed, and `a call rings that no client is
  served` for one that `decline` would decline. A wrong `country` makes an allowed
  number look like another one.
- The phone tells the number once, when the call begins to ring. If Android learns
  the number only later, the call counts as hidden. Nobody checked whether that
  happens on a phone.
- A call that is connected all the same is ended, as each call is that
  [no client holds](../design/call-service.md#who-ends-a-call).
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
[the owner's audit](../design/audit.md#the-audit) the call ends with `adapter` as `why`,
as after a client's decline, and the request `call.end` has the `ref` `not_allowed`. The
audit has the number only as a hash.

The audit names the client that answered a call, placed one, opened its audio, or
ended it, as `client:<name>` in the `ref` of `call.answer`, `call.dial`, `call.audio`
and `call.end`. A `call.end` without a `ref` comes from the service itself, such as
after `unattended`, or for a connected call that no client holds. The audit holds no
word of what anybody said.

The log of the service has one line for each call that a client held, once the call is
over and its audio has closed. The line says when the audio of the call opened and
closed, for how many seconds the audio that the clients sent was not silent, and how
many samples of the other party arrived after the end of the call. It has no number and
no audio:

```text
call c9 audio: opened 2026-01-01T09:00:05+00:00, closed 2026-01-01T09:01:05+00:00, the client sent 12.5 s that were not silent, 320 samples arrived after the end with remote
call c7 audio: never opened
```

The samples after the end are what the owner had sent before it told the end. The
service passes them on for up to 2 seconds, and drops the rest when it loses the owner
in that time. After an end with `owner` the service drops
the audio of the call at once, because it does not follow the call any more, so that
count is 0. Any other number after `owner` is a fault of the service, because audio
passed while it did not control the call.

## The store

The service keeps one SQLite file, `state.db` in `/var/lib/puppetroid-calls`, that only
its user can read. It makes the file when there is none, and refuses a file that is not
its store. The service or the command that made it says so in one line:

```text
/var/lib/puppetroid-calls/state.db is a new store: no number is allowed or blocked, and no dial is known
```

On a host whose service ran before, that line means that [the store was
lost](#a-lost-store). The service writes it to its journal, and a command prints it. One
service at a time uses the directory, and a second one stops and says `another service
runs on`. The commands work beside the service.

| What | Kept |
| --- | --- |
| The allowed and the blocked numbers, in clear | Until you deny or unblock them |
| One row for each [dial](#placing-a-call) that the service did not refuse: the number in clear, the client, its `client_key`, the time, and what became of the dial with the id of its call | For good |
| One row for each time that a client held a call | For good |
| The `run` of the last start | Always |

The calls that ring or are on are only in memory, because the service learns them from
the phone again.

An update of the service that needs another form of the store changes the store when
the service or a command first opens it. The service before the update cannot read it
then.

### Copying the store

While the service runs, a part of the store is in the file `state.db-wal` beside
`state.db`. A copy of `state.db` alone lacks that part. The copy of a store that was made
a short time ago can lack everything. So do not copy `state.db` alone, and do not copy
the files one after the other while the service runs.

Let SQLite make the copy. It works beside the running service, stops no call, and writes
one whole file:

```sh
install -d -m 0700 -o puppetroid-calls -g puppetroid-calls /var/backup/puppetroid-calls
nix shell nixpkgs#sqlite -c setpriv --reuid puppetroid-calls --regid puppetroid-calls --clear-groups \
  sqlite3 /var/lib/puppetroid-calls/state.db ".backup /var/backup/puppetroid-calls/state.db"
```

Without `sqlite3`, stop the service, copy the whole directory `/var/lib/puppetroid-calls`
with `cp -a`, and start the service again. A call that is on ends with the service.

Check the copy by its numbers, with `puppetroid-calls --state-dir <directory> list` as
root. The user of the service has to be able to write the directory of the copy. When the
command says that the copy [is a new store](#the-store) and prints no number, the copy was
empty, and the command has made a store of it. Make the copy again. A copy that is not
empty but lacks the last changes prints its older numbers and says nothing.

The copy names everybody whom a client called, in clear.

### Who held a call

`puppetroid calls holds` prints the holds that are over, one on a line, in
the order in which they began:

```text
c7 first incoming answer 2026-01-01T09:00:05+00:00 2026-01-01T09:00:41+00:00 taken 576000 192000
c7 second incoming take 2026-01-01T09:00:41+00:00 2026-01-01T09:01:05+00:00 remote 384000 0
```

A line has the id of the call, the client, `incoming` or `outgoing`, and whether an
`answer`, a `take` or a `dial` began the hold. Then come its start and its end in UTC,
why it ended, and how many samples of the other party the client got and how many it
sent. The times and the samples are those that the service saw. Audio that was still on its
way to the client when the hold ended is not counted.

| Why | The hold ended because |
| --- | --- |
| `taken` | Another request took the call |
| `refused` | The phone did not take the client's answer |
| Any other word | The call ended, with that word as its [`why`](../reference/calls-api.md#values-of-why). `owner` also stands for a service that stopped during the call. With `owner` the call may have gone on at the phone, and nothing of it reached the client after that moment |

`--client <name>` prints the holds of one client, and `--since <time>` and
`--until <time>` those that began in a period, such as
`--since 2026-01-01 --until 2026-02-01`. A row has no number. The id of the call leads
to [the owner's audit](../design/audit.md#the-audit), which has the hash of the number.

The service writes a row when the hold is over, also while the call goes on with another
client. It keeps a row that the disk refuses, and writes it as soon as the disk takes it.
A service that is killed loses the holds that were open, and what the disk had not taken
yet. No route of the API shows a row.

### A lost store

A service that finds no `state.db` starts with an empty one, and
[says so](#the-store). An older copy that you put back lacks what came after it, and
nothing says so. Both lose this:

| Lost | Until you act |
| --- | --- |
| The dials and their keys | A client that repeats a dial from before rings the other party again. `GET /v1/dials` answers `not_found` for it. The dials of the last 24 hours do not count for `dialsPerDay` |
| The allowed and the blocked numbers | No number is allowed and none is blocked. With `others = "decline"` every call is declined, and with `others = "serve"` the clients see the calls of the blocked numbers |
| The rows of `puppetroid calls holds` | They are gone |

A client goes on with its token. It orders what it learns by the `run` of the service,
which is the time of the start in seconds since 1970, or one more than the `run` before
when that is larger. So the `run` grows also when the store is lost, as long as the
clock of the host is right at each start. When the clock was wrong, a client can take
the new `run` for an old one, and has to forget what it kept.

Do not remove or replace `state.db` while the service runs. The service goes on with the
old file, so a command such as `block` then changes a store that the service does not read.

1. Stop the service.
2. Stop each client from repeating a dial from before. The author of a client knows
   where it keeps the `client_key` of a dial whose reply it still waits for. When the
   clock of the host was wrong, make each client forget the `run` too.
3. When you have an old copy, print its numbers with
   `puppetroid calls --state-dir <directory> list`, and with `list --blocked`.
4. Allow and block the numbers again. The commands make a store that is missing too.
5. Start the service.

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
of strangers too. One request holds a call: the first `answer`, the dial that placed the
call, or the last [take](#taking-a-call-over). The service gives its client a value,
`hold`, and only a request with that value ends the call or opens its audio. So an `end`
that arrives late does nothing to the next holder. Treat a `hold` as a password. The
service writes none to its log.

The phone is for the clients alone. The service ends a connected call that no client
holds, also one that somebody dialed or answered on the phone. Stop the service before
you use the phone by hand.

### The events

```text
event: calls
data: {"run": 1767225600, "rev": 41, "calls": []}

event: call
data: {"id": "c7", "run": 1767225600, "rev": 42, "number": "+821000000001", "caller": "listed", "state": "ringing", "held_by": null, "hold": null, "hold_key": null, "dial_key": null, "why": null}
```

The stream begins with the calls that ring or are on. After it, an event carries the
whole call each time something in it changed. `run` counts the starts of the service, and
`rev` counts the changes of all calls since the last start, so a client can tell which of
two views is newer, however they reached it. The stream does not repeat what a client
missed. A client that lost its stream during a call reads how the call ended from
`GET /v1/calls/<id>`. A comment line comes every 15 seconds when nothing else does. The
service ends a stream whose client left 100 events unread, and the client connects again.

A call whose number was blocked while nobody held it is gone for the clients. So is
one whose number was denied, unless `others` is `serve`. The service reads the list at
each request for the call, at each list of the calls, and at each change of the call. The
request gets `not_found`, and each stream that had shown the call gets one event for it:

```json
{"id": "c7", "run": 1767225600, "rev": 43, "number": null, "caller": null, "state": "withdrawn", "held_by": null, "hold": null, "hold_key": null, "dial_key": null, "why": null}
```

It says nothing of the call itself, which may still ring, be on, or be over. Any
other stream gets no event for the call. When the operator allows the number again
before the service forgot the call, the clients see the call again.

### Taking a call over

A client with `take = true` can take a call from the client that holds it, for example
to let a person at a computer go on with a call that a program answered. The other party
stays connected and hears [a short silence](../design/call-service.md#the-gap-of-a-take).

```nix
puppetroid.adapters.calls.calls.clients = {
  first.tokenHash = "sha256:<hex>";
  second = {
    tokenHash = "sha256:<hex>";
    take = true;
  };
};
```

The client opens the WebSocket with `take=true` and a key that it makes up. From that
moment the client that had the call can no longer hear or end it, and the service closes
its WebSocket with 4005. `take` is off by default. Without it, a program can still take a
call from another program with the same token.

- A client with the right can take each call that a client holds, also from a client
  that has the right too. Nobody is asked first, and only the events say that it
  happened.
- A call that still rings, that nobody holds, or that somebody is ending is not taken.
- An `end` and a `decline` are not taken back. Once the phone has one, or may have it, no
  client can take or answer the call, and the service asks the phone again until the call
  is over. A call that rings then ends for every client. Only when the phone refuses the
  request is the call free again.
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
- The service writes a dial to [its store](#the-store) before it sends anything to the
  phone. A request that comes again with the same `client_key` gets the dial that is
  there, and the phone dials once.
- When no answer comes from the phone, or the service starts again while it waits,
  the dial is `unknown`. The service never sends it again. When the call of such a
  dial shows up, also after a restart, the service ends it. When a client dialed the same
  number again meanwhile, the call can become the call of that newer dial and go on.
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

- The client has 5 seconds to open the WebSocket once the phone took its answer, and 5
  seconds to open it again after it closed. The service then ends the call. `start` comes
  again on each WebSocket.
- The client may open the WebSocket as soon as it has the `hold`. The first message,
  `held`, shows the call. `start` comes once the call carries audio. Before it, a client
  may send `end` and nothing else.
- `longestCall` counts from the answer, and so does
  [`longestTaken`](#taking-a-call-over). A WebSocket that is opened again gets in
  `seconds_left` what is left then, or 0 once the service hangs up. While the phone has not
  said that it took the answer, the service does not hang up. A `longestCall` of a few
  seconds can therefore end late, at most 30 seconds after the phone was asked.
- A client may send audio faster than it is spoken, up to 50 seconds ahead. The
  service closes the WebSocket of one that sends more. A client sends `mark` after
  a sentence to learn when it has left for the phone, and `clear` when the other
  party interrupts.
- Audio that has not left is lost when the WebSocket closes, so a client waits
  for a `mark` before it closes or sends `end`.
- A second WebSocket with the same `hold` takes the place of the first one, so a
  client whose network changed need not wait for the old connection to die.
- The service pings a client that sent nothing for 5 seconds, and closes when
  nothing comes in the next 2.5. Most libraries answer a ping by themselves while
  the program reads.

While an app on the phone has a call, such as a messenger, Android puts the held call on
hold, and nothing of the app's call reaches the client. The WebSocket stays open and
brings no audio, and what the client sends waits, with its marks. `longestCall` counts
on. A call that only rings in the app changes nothing.

The owner disconnects Bluetooth for the app's call. The audio resumes when the held call
comes off hold and Bluetooth has reconnected.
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
Bluetooth link that drops during the app's call ends nothing. The client gets no event
of the app's call.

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

A part of the app's call may still reach the client, and the client's audio that call,
in three cases:

- The owner takes a USB link that falls silent for lost after 6 seconds.
- The link is up when the app's call begins, and the phone reports the call a moment
  after it began. The line that says so passes the
  files of messages that wait in the companion, and not what USB already carries.
  See [The audio of a call](../design/calls.md#the-audio-of-a-call).
- An app may use no Telecom, the part of Android that knows of calls, and play its
  voice as another kind of sound. The companion does not see such a call.

When something is wrong, the service closes the WebSocket with one of
[the close codes](../reference/calls-api.md#close-codes). After any of
them but 1000, 4001, 4005 and 4006, the call stays the client's for 5 seconds.

## An example client

[`calls-client.py`](calls-client.py) answers each call that it sees, plays
a tone of 10 seconds, stops it with `clear` when the other party speaks, and
hangs up. It needs Python and `aiohttp`:

```sh
CALLS_URL=http://10.0.0.1:7443 CALLS_TOKEN=<token> python3 docs/guide/calls-client.py
```

A test runs it against the service.
