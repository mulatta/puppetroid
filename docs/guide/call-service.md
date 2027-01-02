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
number whose calls the service declines. These commands run on the host. From another machine, a
client with [`services`](../reference/options.md) writes `puppetroid admin calls allow <number>`. A number is allowed, blocked, or neither.
No request of the API changes or shows the numbers.

| Command | Does |
| --- | --- |
| `puppetroid-calls allow <number>` | Serves the calls of this number from the next one on. A blocked number is blocked no more |
| `puppetroid-calls deny <number>` | Takes the number off the list, so its caller is a stranger. A call that rings right now is served no more, unless [`others`](#calls-of-others) is `serve`, and a call that a client holds goes on |
| `puppetroid-calls block <number>` | Declines the calls of this number from the next one on, and takes it off the list. A call that rings right now is served no more, but rings on, and a call that a client holds goes on |
| `puppetroid-calls unblock <number>` | Declines the calls of this number no more. The number does not go back on the list |
| `puppetroid-calls list` | Prints each allowed number, or with `--blocked` each blocked one |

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
| `1 555 010 0123`, with `country = "+1"` and `nationalPrefix = "1"` | `+15550100123` |
| `010-0000-0001`, without `country` | Nothing. The caller counts as a stranger |
| `06 0000 0001`, with `country = "+39"` | Nothing. The caller counts as a stranger |
| `1588-0000`, a number of 3 to 15 digits that starts with no `0` and is not in the national form | `15880000` |
| `00821000000001`, a number of more than 15 digits with its country code, a word, or no number | Nothing. The caller counts as a stranger |

- The commands read a number as a dial does, with the `country` and the
  `nationalPrefix` of the last start of the service. With `country = "+82"` they take
  `+82 10-0000-0001`, `010-0000-0001` and `1588-0000`. Without `country` they refuse a
  number with a leading `0`, because it does not say its country.
- On a store with which no service has started yet, the commands take only numbers with a
  country code.
- The commands and the dials refuse `+82 010-0000-0001`, because no Korean number has that
  `0` after the country code and no call would match. The service knows 102 calling codes
  with this rule, and takes a `0` after any other one, such as `+39 06 0000 0001`. It takes
  the `0` after `country` too when `nationalPrefix` is set to something other than `0`.
- `deny` and `unblock` also take a number exactly as `list` prints it, whatever `country`
  is now.
- `nationalPrefix` names the digits that the national form has in place of the
  country code. The service takes them off and puts `country` there, when a digit
  from 1 to 9 and at least 5 more digits follow them. A number with a `+` stays as
  it is.
- Without `nationalPrefix`, the service uses `0` for those 102 calling codes, and
  no prefix for each other code. So it gives the country code to no number of `+39`,
  where the `0` belongs to the number, and to none of `+1` or `+7`, where the
  prefix is `1` or `8`. Set `nationalPrefix = "1"` or `"8"` for such a country.
  `nationalPrefix = ""` says that the country has no prefix, also for one of the
  102 codes. Evaluation fails for a `nationalPrefix` that is not 0 to 3 digits, and
  for one without `country`.
- With a prefix other than `0`, a number without a country code that starts with
  the prefix is in the national form when it is long enough. With `"1"`, the
  service compares `1588-0000` as `+15880000`.
- With no prefix, a number without a `+` gets no country code. The service compares
  it as it is, and cannot read one that starts with `0`.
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
  served` for one that `decline` would decline. A wrong `country` or
  `nationalPrefix` makes an allowed number look like another one.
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
its user can read, as it does the recordings. It makes the file when there is none, and
refuses a file that is not its store. The service or the command that made it says so in
one line:

```text
/var/lib/puppetroid-calls/state.db is a new store: no number is allowed or blocked, and no dial or recording is known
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
| One row for each [recording](#recordings), and its file in `recordings/` beside `state.db` | `calls.keepRecordings` days after its end |
| The `run`, the `country` and the `nationalPrefix` of the last start | Always |

The calls that ring or are on are only in memory, because the service learns them from
the phone again.

An update of the service that needs another form of the store changes the store when
the service or a command first opens it. The service before the update cannot read it
then.

### Copying the store

While the service runs, a part of the store is in the file `state.db-wal` beside
`state.db`. A copy of `state.db` alone lacks that part. The copy of a store that was made
a short time ago can lack everything. So do not copy `state.db` alone, and do not copy
these two files one after the other while the service runs.

Let SQLite make the copy. It works beside the running service, stops no call, and writes
one whole file. That file has the rows of the [recordings](#recordings) and not their
audio, so copy the files of the recordings too, once before it and once after it:

```sh
install -d -m 0700 -o puppetroid-calls -g puppetroid-calls /var/backup/puppetroid-calls
cp -a /var/lib/puppetroid-calls/recordings /var/backup/puppetroid-calls/
nix shell nixpkgs#sqlite -c setpriv --reuid puppetroid-calls --regid puppetroid-calls --clear-groups \
  sqlite3 /var/lib/puppetroid-calls/state.db ".backup /var/backup/puppetroid-calls/state.db"
cp -a /var/lib/puppetroid-calls/recordings /var/backup/puppetroid-calls/
```

Both copies of `recordings` are needed. The first one has the files that the service
deletes after `calls.keepRecordings` days while you copy. The second one has the files that
were still written during the first one. `cp` says `No such file or directory` for a file
that the service deletes at that moment. Go on with the next command then. The three
commands together have to take less than a day.

A recording that is still written when SQLite makes its copy is `open` there, and its file
can lack the end of the audio.

Without `sqlite3`, stop the service, copy the whole directory `/var/lib/puppetroid-calls`
with `cp -a`, and start the service again. That copy has the recordings too. A call that
is on ends with the service.

Check the copy by its numbers, with `puppetroid-calls --state-dir <directory> list` as
root. The user of the service has to be able to write the directory of the copy. When the
command says that the copy [is a new store](#the-store) and prints no number, the copy was
empty, and the command has made a store of it. Make the copy again. A copy that is not
empty but lacks the last changes prints its older numbers and says nothing. Check the
recordings of the copy with `recordings verify` in place of `list`. It prints `missing`
for each closed recording whose file is not there. The store of the service has such a row
too while [the audit does not hold the hashes](#recordings) of a recording that is past its
days.

The copy names everybody whom a client called, in clear, and has the audio of the calls.
`calls.keepRecordings` deletes nothing from it.

### Who held a call

`puppetroid-calls holds` prints the holds that are over, one on a line, in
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
| The rows of `puppetroid-calls holds` | They are gone |
| The rows of the recordings | They are gone, and the service cannot tell whose the files are. It keeps each file until its retention and gives no new recording its number. The audit still has the hashes of each recording that it had noted |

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
   `puppetroid-calls --state-dir <directory> list`, and with `list --blocked`.
4. Allow and block the numbers again, each with its country code. The commands make a store
   that is missing too.
5. Start the service, and then allow and block the numbers that have no country code, such
   as `15880000`.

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

- The service turns the number into the one form with the country code, as
  [Numbers](#numbers) says, and then looks it up and dials it. So `010-0000-0001`
  and `+82 10 0000 0001` are the same number here. Evaluation fails for a client
  with `dial` when `country` is not set.
- No client dials a blocked number or a number with the code of another country.
- A number without a country code, such as `15880000`, is dialed as it is written.
  Only a client with `"listed"` dials it, and only when `allow` allowed it. A client
  with `"any"` dials none.
- `neverDial` lists how the numbers start that no client dials, also when `allow`
  allowed them. An entry is a `+`, the country code and the digits after it, without
  the national prefix. `"+8260"` keeps each client from 060 in
  South Korea, where the caller pays by the minute. The list is empty by default: the
  service knows no such number of any country, so list them for the country of this
  host. Evaluation fails for an entry that is not a `+` and 1 to 15 digits. The
  service does not start with an entry that keeps the `0` after one of the 102
  calling codes, such as `+82060`, unless `nationalPrefix` names another prefix for
  `country`.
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
held the call, and so does a client that opens the audio again. The hold of a
recording is the line of [`holds`](#who-held-a-call) with its call and its
client in whose time the recording began. A call that ends as its first sound
arrives has a recording that begins a moment after the end, and it belongs to
the last hold of the call. A placed call is recorded from the
moment the other party picks up, because that is when `start` comes. The
ringing before it is not recorded. The service begins a recording in the step
in which it gives `start` to the WebSocket. So each `start` that a client
reads has a recording, and a `start` that the service never gave to a
WebSocket has none. The service cannot see whether the client read it, so a
`start` given to a client that had just gone leaves a recording too. Up to 5
seconds can lie between two stretches of a call, and no file holds them.

The audio of the phone is the clock of a file. Each sample that came from the
phone adds one sample to the file, so a time in which the client sent nothing
is silence of the same length, and the two channels of `both` line up. The
client's audio is what the owner gave the audio link: with each packet of the
phone the owner tells the service which samples of the client left for it,
and the service writes those and nothing else. How fast the client reads does
not move it. Audio that the client took back with `clear` before it left is
not in the file. When the stretch ends, the owner tells the service how many
samples it exchanged, and the service reads what was still on its way before
it closes the file. A recording is `closed` only when that count is the
length of the file, and the file holds what was recorded. A stretch that is
still open when the service loses the owner or stops has no such count. The
service drops every audio connection at that moment, also the one of a call
that had just ended, and the recording is `cut`. A recording that had closed
before stays as it is. [The
design](../design/call-service.md#the-recording) says what the service cannot
see.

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
| `started`, `ended` | When the stretch began and ended, in seconds since the epoch. For a stretch that the service did not live to close, `ended` is the last write to its file, and a stretch of which no file is left has none |
| `state` | `open` while it is written or not measured yet, `closed` for a file that holds the whole stretch, `cut` for one that does not or whose stretch has no known length, `failed` when the file holds no audio |
| `frames` | The length of the file in samples of one channel |
| `told` | The length of the stretch in samples, as the owner counted it. Empty when the owner gave no final count. `told` less `frames` is what the phone got and the file lacks |
| `gaps` | The parts of the file that are silence in place of audio that was dropped, each as its first sample and its length. The service writes them while it records, so a recording that was closed after the service died has them too |
| `pcm`, `sha`, `size` | The SHA-256 of the samples that the file decodes to, the SHA-256 of the file, and its bytes |
| `reason` | Why a recording is `cut` or `failed` |
| `noted` | When the owner wrote the hashes into its audit |

No row, no log line and no record of the audit holds audio or a number. The
number of a call is in the `call` records of the audit as its keyed hash, so
`puppetroid audit find` leads from a number to the ID of its calls, and
`recordings list --call` from there to the files.

When a file is closed, the service logs both hashes and sends them to the owner
with [`call.recording`](../design/calls.md#recordings-of-a-call). The record of
the audit names the recording as `recording:<id>` in its `ref`, and says
whether the recording is `closed` or `cut` and how many samples it lacks, so
the audit still tells the two apart when the file and its row are gone. While
the owner is away or its audit takes no record, the row waits without `noted`,
and the service sends the hashes when the owner is back, and at the next start.

After `calls.keepRecordings` days, 30 by default, the service deletes a
recording, its file and its row. It looks once an hour, and never deletes one
that is still written. A file that the service may not read is deleted like any
other, as long as the directory lets it. Nothing else deletes a file: one that
holds no audio, one that the decoder fails on and one that has no row all stay
until that day. The retention counts for a row of any state. For a row that is
still `open`, because its file could never be measured, it counts from the last
write to the file. The record in the audit stays. While the audit does not hold
the hashes of a recording, because the owner was away all that time, only the
file goes. The row stays, `verify` prints `missing` for it, and the service
deletes it once the owner took the hashes.

No route of the API serves a recording. These commands read them, as root, as
the user of the service, or as one of `puppetroid.operators`:

```console
$ puppetroid-calls recordings list
57 c7 first sent 2026-01-01T09:00:00+00:00 42.0 0.0 0.0 closed noted
$ puppetroid-calls recordings verify 57
57 ok
$ puppetroid-calls recordings export 57 | base64 -d > call.flac
```

- `list` prints the ID, the call, the client, the sides, the start in UTC, the
  seconds in the file, the seconds of it that were dropped, the seconds that
  the phone got and the file lacks, the state, and `noted` once the audit
  holds the hashes. A time shorter than 0.05 seconds is `<0.1`, and `0.0` is
  none. The seconds in the file are `?` until the file is measured. The
  seconds that the file lacks are `?` when nobody knows them: the owner gave
  no final count, it counted less than the file holds, or the file is not
  measured yet.
  `--call <id>` keeps the recordings of one call.
- `verify` opens each file once, hashes it, and compares the hash with the row.
  A file whose hash is not the row's is `file differs`, and the decoder is not
  asked. Otherwise it decodes the file, hashes the samples, and compares them
  with the row. It prints `ok`, `file differs`, `pcm differs` or `missing` for
  each, or `not checked` when it could not open the file or run the decoder, or
  when the decoder failed and gave no sample. It exits with 1 unless all are
  `ok`. `ok` says that the file is the one that the service closed, and not
  that the recording is whole. Behind the result of a recording that is `cut`
  or has dropped audio stands what it lacks, such as `58 ok, cut short (the
  owner exchanged 641 samples, and the file holds 481), 0.0 s dropped, <0.1 s
  missing`. A recording that has no hashes, because it is `open` or `failed`,
  is printed with its state. It makes `verify` exit with 1 when you named it,
  and not when you named none. To check a file against the audit, compare the
  hashes of its `call.recording` record with the row.
- `export` checks the file as `verify` does, and prints nothing unless it is
  `ok`. Then it asks the owner to write a `call.recording` record with the
  event `exported` and the hashes of the file, and prints nothing when the
  owner does not take it or its audit file does not take the record. For a
  recording that is `cut` or has dropped audio it says on standard error what
  the recording lacks, also when it then prints no file. Last it prints the file in base64, because the socket of
  an operator's command carries text. It reads the file that it checked and
  keeps it open all the while, so a recording that expires in between is still
  printed whole. That record names the adapter.
  An operator cannot send it to another owner than the service's: through
  that socket `export` refuses the options that name one.
  The line of the command in `journalctl -t puppetroid-calls-cli` names the
  user who ran it. For an operator the whole file passes through the memory of
  that socket's relay, about 120 MB for an hour of both sides.

What can go wrong, and what is left:

| Fault | The call | The recording |
| --- | --- | --- |
| The disk is slow or stands still | Goes on without delay. The audio does not pass through the disk | The service keeps up to 5 seconds for the encoder. What comes after that is dropped, the file gets silence of the same length, and `gaps` names it. A disk that does not take the end of a file within 20 seconds leaves the row `open`. The service closes it in an hourly round once the file is written, or at the next start, and it is `closed` when the file then holds the whole stretch |
| The disk is full | Goes on | `cut`, with the hashes of what the file holds, or `failed` when it holds nothing |
| `state.db` takes no write, because another program holds its lock or its disk is full | Goes on | A recording that has its row goes on, and the row gets its count and its `gaps` later. A new one keeps up to 5 seconds of audio until `state.db` takes its row, and drops what comes after that, as for a slow disk. When there is still no row 10 seconds after the stretch ended, the recording is lost, and the log says so |
| The system gives the service no thread for a recording | Goes on | There is no recording and no row, and the log says so |
| `flac` dies | Goes on | `cut` at that point, and the list shows how many seconds the file lacks. The next stretch starts a new encoder |
| The WebSocket ends, by a take, an end of the call that the owner told, or a client that is too slow | | The service reads what the phone got until that moment and the owner's count, and then closes the file. `closed` when the count is the length of the file |
| The service loses the owner during a call | The clients see it end with `owner`. The owner ends a connected call at the phone after 10 seconds. A call that a client dialed and that nobody picked up yet rings on until the device's `dial.ring` is over, or until 10 seconds after somebody picks up | The service drops every audio connection at once, so each file that is still written ends there and holds nothing that the service read later. That includes the last 2 seconds of a call that had just ended. `cut`, with the hashes of what the file holds. The list shows `?` for the seconds that the file lacks |
| The owner gives no final count: it died, it dropped an audio connection with too much unread, it sent something behind its count, or the service could not read to the end within 2 seconds | | `cut`, with the hashes of what the file holds. The list shows `?` for the seconds that the file lacks |
| The owner is older than the service and speaks protocol 1 | No client gets a call. The log names both versions | None. Such an owner would not say what the phone got, and the file would hold silence |
| `flac` is missing | The service does not start, and says so, unless every client has `record = "off"` | |
| The process of the service dies | The owner ends the call | The encoder writes the file itself, so it finishes the file with all that the service gave it. The next start hashes the file and sets the row to `cut`, with the last write to the file as its end, so the retention counts from there. The row keeps its gaps. It has no count, so the list shows `?` for what the file lacks, unless the stretch had ended: the service stores the count before it waits for the file. A file without a row stays until the retention |
| The service starts while an encoder of the last run still writes | | The start leaves each file that is still written, and its row stays `open`. The service looks again each hour and closes the row once the encoder is gone. A round leaves a recording alone that the service itself still closes |
| The service cannot read or lock a file or run the decoder when it closes a recording, or the decoder fails and gives no sample | | The file stays as it is and the row stays `open`, with the count of the owner. The log names the recording. The service tries again each hour and at the next start, and the row then becomes what it would have become. It deletes both at the retention |
| A file is not what was recorded when the service closes it, because something changed it | | `cut`, with the hashes of what the file holds then |
| A file is damaged in its middle | | `cut`, with the hashes of the samples before the damage. The file stays as it is until the retention |
| The whole unit is killed, as by `systemctl kill -s KILL` or a stop that runs out of time | The owner ends the call | The encoder dies too. The file lacks what the encoder had not written, up to 8192 bytes of FLAC, which is half a second of speech or minutes of silence. The next start sets the row to `cut`. A file that is empty makes it `failed`, and one from which nothing decodes leaves it `open` until the retention |
| The system cannot say whether a file is locked at the retention | | The file and its row stay, and the log names the file. The service asks again each hour |
| A file cannot be deleted at the retention | | The log names the file, and its row stays. The service goes on with the other recordings and tries again each hour |
| The service is stopped or restarted | The owner ends the call | As when the service loses the owner, a file that is still written ends at the stop and its recording is `cut`. A recording that had closed before the stop stays `closed`. The encoder does not take the signal of the stop, so it ends the file. The service waits until the file is closed, and the next start sends the hashes |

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
