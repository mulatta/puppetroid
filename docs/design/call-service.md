# How the call service works

[Run the call service](../guide/call-service.md) says how a host declares the
service and what a client gets. This page says who ends a call, how the
service is built, and why.

## Who ends a call

No call goes on without someone who attends it:

| What fails | Who ends the call | After |
| --- | --- | --- |
| The client never opens the WebSocket, or it closes | The service | 5 seconds |
| The client's network vanishes | The service | At most 7.5 seconds until the missed ping, then 5 seconds |
| The client talks on | The service | `longestCall`, counted from the answer. After a take it is `longestTaken`, also counted from the answer, if that is longer |
| A client takes the call and opens no audio | The service | 5 seconds after the last WebSocket closed |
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

Until the service hears that such a call is active, it shows the call as ringing
and without a holder, and it passes on the `end` of any client. The owner counts the
call as the adapter's own, because the answer of the service that died reached the
phone or may have. So it does not ask the phone to decline. It asks the phone to end
the call, and the call ends also when the phone took that answer. Once the phone
says that it took no answer of the adapter, the owner gives the call up, and an
`end` of a client that holds nothing declines again.

An `end` waits for an `answer` of the same client that is still on its way. The
phone may refuse the answer, for example because a person picked up first. The
client then holds nothing and gets `not_held`. The call goes on or rings on.

A client with the right [takes a call](../guide/call-service.md#taking-a-call-over)
only while nobody is ending it. An `end` that travels to the phone would otherwise end
the call of the new holder. The service cannot call it back, so it refuses the take:

| The `end` | A take is refused |
| --- | --- |
| Is on its way | Until it has an answer |
| Failed, and the phone did nothing | No longer |
| Brought a 200 or `unknown`, and the call goes on | For 5 more seconds, the time that the owner waits after a 200 before it sends the phone another `end` |
| Came over the WebSocket, or from the service itself | Until the call is over, because the service asks again until then. When the owner says that a person has the call, no client holds it |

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
  by the service, that arrives then declines the call that the person just answered.

## How it is built

The code is in `puppetroid.adapter.call_service`:

| Module | Holds |
| --- | --- |
| `numbers` | The allowed and the blocked numbers, and the one form of a number |
| `desk` | The calls: their state, which client holds each, and the times after which one ends. It knows nothing of HTTP |
| `talk` | One WebSocket and one `call.audio` connection, joined |
| `api` | The routes, the tokens, and the errors |
| `cli` | `serve`, `allow`, `deny`, `block`, `unblock` and `list` |

A call moves only forward, from `ringing` to `active` to `ended`, and either of the
first two may end. Beside its state it has a holder or none, and a held call has a
WebSocket or a timer that ends it.

A take changes the holder at once and in one step, and then closes the WebSocket of
the client that had the call. The owner gives a call one audio connection, so the new
one opens after the old one closed. The take looks at the state of the call and not at
the `answer` that began it, because a call can have a holder without one.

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

[`spec/call_service.qnt`](../../spec/call_service.qnt) models three clients, one call,
the owner and the phone. A client answers, opens a WebSocket, opens a second one
that takes the place of the first, declines, and hangs up. Two of the clients have
the right to take the call from its holder. The answer and the
decline travel while a person picks up, the phone says later who answered, the
owner connection breaks and comes back or stays away, the service dies and may
start again, and the operator denies the number during the call. The model begins
with a call that rings, or with a free line on which a client with the right dials.
The phone dials or refuses, the answer of a dial arrives, never comes, or is lost with
the owner connection or the service, and the call of a dial may show after the service
gave it up. TLC checks in 30340 states, in 2 seconds, that:

- one client holds the call, and no other client ends it, also not with an `end`
  that it sent before it lost the call, or before the phone took the answer of
  the holder;
- no other client hears the call, but for the moment in which the WebSocket of a
  client that lost the call closes;
- only a client with the right takes a call, and only from a client that holds it;
- a take without audio does not stop the timer of a call without a WebSocket, and
  a WebSocket whose audio is not open yet does not keep that timer from starting;
- no `end` keeps a call from being taken for good;
- the service ends no call that a person answered;
- a held call without a WebSocket has the timer that ends it;
- an answered call gets an audio connection or ends;
- every answered call ends, also when the service or the owner connection is gone
  for good, and also when clients take it from each other without a pause;
- a dial is sent to the phone at most once, also by a service that starts again, and
  only for a client with the right;
- a dial that failed placed no call;
- a dialed call that still rings there is held by the client that dialed it, and has
  no timer of a call without a WebSocket.

`spec/call_service_test.qnt` shows the trace that breaks one of them for each rule
that is left out. The model takes the rules of the owner from
[its own model](write-turn.md#the-write-turn): an answered call without an audio
connection ends. It assumes that the phone hangs up at some point when it is asked
without end, and that the device has an `audioLink`. It leaves out the audio, the
length of each wait, a second call, the USB link, and the four cases above. It also
leaves out the declines by the service, of a blocked number and of `others`, which
the owner and the phone treat as the decline of a client that the model has.

The check `calls-replay` plays runs of the model against the service.
[`spec/call_service_replay.qnt`](../../spec/call_service_replay.qnt) records which
action ran. Quint writes 40 runs that begin with a ringing call, 40 that begin in
an answered call with audio, 40 that begin with a free line, 40 that begin in a
dialed call, and the 28 of `spec/call_service_replay_test.qnt`. Each of the 28 must
play to its end. For a dial, the replay holds the answer of the owner and its event
of the call until the model says that the result arrives.
`tests/adapter/call_service/replay.py` plays each action with three clients over
HTTP and WebSocket, the owner, a fake phone, and a clock that only the test moves.
It holds a request of the service to the owner until the model says that it
arrives. After each step it compares what `GET /v1/calls/{id}` shows each client,
who hears the other party, whose WebSocket is open, and whether the service asks
to end the call. The model also names the requests that the service refuses, and
the replay sends them.

A run stops where the test cannot make the service follow the model:

- The model lets a WebSocket stay after another took its place. The service
  closes it at once.
- The model lets a WebSocket send `end` before its audio is open. The service
  finishes the handshake only once the audio is open.
- The model has no clock, so it lets the time limit pass before the 5 seconds
  without a WebSocket do.

The replay found four places where the model was wrong, and the model follows
the service and the owner there now:

- A service that dies with an answer on its way leaves the call with the owner.
  The owner refuses every other answer with `busy` until the phone says who
  answered. A phone that took nothing frees the call for the next answer. A phone
  that took the call keeps it, and the owner ends it because no client carries
  its audio.
- When the owner refuses the `end` of a holder, because a person answered the
  call, the service still shows the holder. It lets go when the owner refuses
  its own `end`, which it sends after the 5 seconds without a WebSocket or at
  the time limit.
- The owner ends an answered call that no client carries the audio of only once
  the result of the answer has reached it.
- An `end` of a client that holds nothing is no decline for a call that the owner
  counts as the adapter's own while no client holds it. That is the call of a
  service that died after it sent an answer. The model had said that such an `end`
  declines and leaves an answered call alone. The service passes it on, and the
  owner ends the call. For a call that a client holds by the time the `end` is
  judged, the model keeps the decline, because the service sends the `end` before
  that client's answer and the owner judges it when it arrives.

### The audio

The service passes each message on in both directions and counts how much of
the client's audio has not left. It keeps audio only as
[a recording](#the-recording). It reads the client's next
message once the owner took the last one, so a client that sends too fast is slowed
down by its connection, and `clear` waits only for the bytes in front of it. The owner
[drops what has not left](calls.md#the-audio-of-a-call).

### The recording

[The guide](../guide/call-service.md#recordings) says what an operator gets.
This is how it is built, and why.

A recording is one stretch of a call: one client, one open audio connection,
one sample rate, one file. A take, an audio that opens again and a second
`start` of the owner each close the stretch and begin the next. So the rows of
a call, in the order of their IDs, are the history of who held it, and no row
has to say when a holder changed inside a file.

```python
type Sides = Literal["sent", "both"]
type State = Literal["open", "closed", "cut", "failed"]

class Recording:  # one row of `recordings`, and the file `recordings/<id>.flac`
    id: int; call: str; client: str; sides: Sides; rate: int
    started: float; ended: float | None
    state: State; reason: str | None
    frames: int | None; gaps: tuple[tuple[int, int], ...]
    pcm: str | None; sha: str | None; size: int | None
    noted: float | None
```

| State | The file | Hashes | Becomes |
| --- | --- | --- | --- |
| `open` | Is written, or the service died | None | `closed`, `cut` or `failed`, at the close or at the next start |
| `closed` | Holds the whole stretch | Both | Deleted after the retention |
| `cut` | Holds the start of the stretch | Both, of what the file holds | Deleted after the retention |
| `failed` | None | None | Deleted after the retention |

For each row with hashes, `flac -d` of the file gives samples with the hash
`pcm`, and the file has the hash `sha`. `recordings verify` checks exactly
that, also for a `cut` row.

The clock of a file is the audio that comes from the phone. `talk.py` hands the
recorder each message of the client and each chunk of the phone. The recorder
keeps what the client sent and has not left, as the owner does, and for each
chunk of the phone it writes as many samples of it, or silence. `clear` empties
it. The service counts unsent audio with the same model to refuse a client
that sends too much. The model is early by the way from the service to the
link, at most about one packet, because the service cannot see when the phone
plays a sample.

Nothing of the recorder waits in the event loop. A message costs one append to
a queue. A thread per stretch writes the row, starts `flac`, and feeds it. The
queue holds 5 seconds. When it is full, the chunk is dropped and the thread
later writes silence of the same length, so the file keeps its length and
`gaps` names the silence. The row is written and hashed in a thread too,
because a write to `state.db` waits for the disk, and at a take the old
stretch closes while the new one opens.

`flac` writes the file itself. The first build read the encoder's standard
output and wrote the file, as the prototype proposed, so that the hash of the
file could be made in passing. That lost audio when the service died: the
encoder keeps up to 8192 bytes of output, and silence that the client sent as
zeros fills them slowly. With the service killed after 30 seconds of audio, the
file held all but the last 0.6 seconds of noise, all but the last 4.1 seconds
of one second of noise in every five, and nothing of 30 seconds of silence
(two runs each, with the same result). When `flac` writes the file, it reads
what the service gave it to the end and closes the file, and all 30 seconds
were there in the three cases. The file then also has its length in its
header, which a player needs to seek. The price is that the service reads the
closed file once to hash it.

systemd stops a unit with SIGTERM to each of its processes, the encoder
included, and the encoder would die before the service closed its input. The
VM check showed it: a stop during a call left a recording `failed`. So the
thread that starts the encoder blocks SIGTERM and SIGINT first, and the
encoder inherits that. A SIGKILL to the whole unit still kills it, and then
the file holds what the encoder had written.

The owner cannot write a recording into its audit by itself, because it never
sees the file. The service sends both hashes with `call.recording` and marks
the row `noted` when the owner answered. It sends what is not `noted` after
each close, when the owner connects, and once an hour. A lost answer can leave
two records of one recording, and never none.

Recording adds no rule to [the model](#the-model): it changes neither who
holds a call nor when a call ends, and a recording that fails ends nothing.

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
[the link is the clock](calls.md#the-audio-of-a-call). The time from `clear` to
silence in the ear of the other party also has what the helper, the Bluetooth link
and the phone hold, and that is not measured yet.

A dial over the API takes about 10 milliseconds longer than `call.dial` at the owner,
from the request to the word that the phone dials. On the same machine, with a fake
phone that answers at once, the owner alone took 4.9 milliseconds in the median of
200 dials, and `POST /v1/dials` to the event of the `dialing` call took 15.0 to 16.7
in three runs of 200, with 17.9 at the 95th percentile. The service writes the dial
to its disk before it sends it and again when the call is placed, and those two
writes are the time: with the state on a disk in memory, the API adds 1.5
milliseconds. `tests/adapter/call_service/dial_performance.py` measures it and fails
above 50 milliseconds. The phone's host has a slower disk, and that is not measured
yet.

Recording adds less than a tenth of a millisecond. On the same machine, in one
process with the owner and a fake link, a chunk of 20 milliseconds went each
way, and three kinds of call took turns five times, 20 seconds each: one that
is not recorded, one with the client's side, one with both sides.

| A chunk from the link to the client, 5000 chunks each | Median | 99th percentile | Medians of the five calls |
| --- | --- | --- | --- |
| Not recorded | 0.92 ms | 1.24 ms | 0.90 to 0.93 ms |
| The client's side | 0.98 ms | 1.42 ms | 0.76 to 1.00 ms |
| Both sides | 1.00 ms | 1.43 ms | 0.90 to 1.01 ms |

Each tick of the 20 milliseconds was 1.3 to 1.4 milliseconds behind its time in
the median and 2.6 at the 99th percentile, with and without recording. The
calls that the recorder makes in the event loop for one chunk take 3
microseconds for one side and 6 for both, in the median of 2000. The rest of
the 0.06 to 0.08 milliseconds is not measured apart. The thread that feeds the
encoder wakes for each chunk and takes its turn at the interpreter, which
would explain it. A take's gap did not change: 40 milliseconds at most in 100
takes with both sides recorded, as without.
`tests/adapter/call_service/record_performance.py` measures the table and
fails when recording adds more than 5 milliseconds to the median or 20 to the
99th percentile. The phone's host is slower, and that is not measured yet.

### The gap of a take

`tests/adapter/call_service/take_performance.py` compares every sample at both ends
while two clients take a call from each other 100 times. Each holder and the other
party have a signal of their own, and each holder is half a second ahead with its
audio, so an old sample would show. On the machine above, in 5 runs with a chunk every
20 milliseconds, with the clients, the service, the owner and a stand-in for the helper
in one process:

| What | Median of each run | Longest of 500 |
| --- | --- | --- |
| Silence at the phone between the two holders | 20 ms | 40 ms |
| Audio of the other party that no client got | 20 ms | 20 ms |
| Time from the last chunk at the old holder to the first at the new one | 39 ms | 42 ms |

No sample of the old holder reached the phone after the first one of the new holder,
and no client got a sample twice. A client that opens its own WebSocket again has the
same gap, also before the service could take calls. The chunk of the link sets the
number: with chunks of 7.5 milliseconds the longest silence was 22.5, and with 40 it was
80. The numbers leave out Bluetooth and the network. The new holder sends its first
audio after `start`, so the phone is silent for one more round trip to the client.

A slow disk makes the gap longer. The new audio connection waits until the audit has
two records on the disk, its `hello` and its `call.audio`. With 40 milliseconds more
for each write to the disk, the median silence was 100 milliseconds. In the VM check
`calls`, where each part is a process of its own beside an emulator, ten takes left 2
to 5 chunks of silence, and the longest was the one whose records took the longest.

`test_continuity.py` checks the same in the unit tests, where the time of the computer
does not count, with a limit of 100 milliseconds.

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

## Decisions

- **A service of its own, as for chats.** An adapter serves HTTP and WebSocket
  to clients with a token each. It holds the claim `calls`. The owner stays on
  its local socket. The service lives in puppetroid, as the SMS service does.
- **The operator allows each number whose calls are answered.** The service
  keeps the list beside its store, and a command on the host changes it, as
  `chats allow` does for chats. A call from another number rings on, or the
  service declines it, as [the host chose](../guide/call-service.md#calls-of-others). The
  service never answers it. What the service does with a forwarded call is
  decided once U7 has shown what number such a call has.
- **The host says who may take a call, and no client is asked.** The client that has
  the call may be a program that hangs, and the person who takes over cannot wait for
  it. The right belongs to a client and not to a call, as every right of an adapter
  does.
- **A take that is refused for want of the right says `held_by_another`.** A service
  that is older than `take` says the same, so a client needs one rule for both.
- **The service decides whom a client may call, and the owner knows no list.** The
  right belongs to a client, as `take` does: `none`, `listed` or `any`. The service
  turns a number into the one form with the country code before it looks it up, so two
  ways to write a number cannot have two answers. A client with `any` dials only
  numbers of `country`. A client with `listed` dials also an allowed number that has
  no country code, because the operator named that very number.
- **Which numbers of a country no client dials is a setting, and it is empty by
  default.** `neverDial` lists how such numbers start, in the form with the country
  code. The code holds no table of the numbers that a country charges by the minute:
  what is true of one country is no default for a host in another, and a table that
  knows one country reads as if the others had none.
- **A dial is on disk before the phone hears of it.** The row has the client, its
  `client_key`, the number and the time. The request that the owner marks the call
  with is the `id` of the dial, so the service knows the call of a dial by one name,
  also after a restart. The limit of a day counts the rows of the last 24 hours that
  did not fail, so it has no counter of its own that could differ from the dials.
- **`unknown` is final.** A dial whose answer did not come may still ring the other
  party. A second dial could ring twice, so the service never sends one, and it ends
  the call of such a dial when it shows. A client that wants to try again makes a new
  dial, and the decision is its own.
- **A refusal of the service is an error, and a failure at the phone is a dial.** What
  the service decides itself answers at once and writes nothing. What the owner or the
  phone refuses comes after the dial was written, so it is a dial that `failed`.
- **A number is allowed, blocked, or neither.** One table has one row for each number.
  Two lists could both have a number, and each reader would have to know which one
  wins.
