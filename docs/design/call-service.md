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
| `store` | `state.db`: its schema with a version and the steps to it, and the one thread that writes |
| `numbers` | The allowed and the blocked numbers, and the one form of a number |
| `dials` | The dials on the disk |
| `holds` | The holds that are over |
| `call` | What a call, a hold and a request are, the one judgement of a request in the order of the contract, and the one view that a client gets of a call. It keeps nothing |
| `desk` | The calls: their state, which client holds each, and the times after which one ends. It knows nothing of HTTP |
| `talk` | One WebSocket and one `call.audio` connection, joined |
| `api` | The routes, the tokens, and the errors |
| `cli` | The lock of the state directory, and `serve`, `allow`, `deny`, `block`, `unblock` and `list` |

A call moves only forward, from `ringing` to `active` to `ended`, and either of the
first two may end. Beside its state it has a holder or none, and a held call has a
WebSocket or a timer that ends it.

A take changes the holder at once and in one step, and then closes the WebSocket of
the client that had the call. The owner gives a call one audio connection, so the new
one opens after the old one closed. The take looks at the state of the call and not at
the `answer` that began it, because a call can have a holder without one.

### Writing to the disk

Two services on one store would both write the dials of the other as `unknown` at their
start. So a service locks its state directory for as long as its process lives. The order
of a start is the lock, the port, the dials that the service before had sent, and then the
first request. A service that cannot have the lock or the port has written nothing. A
process that the service starts does not inherit the lock, so one that outlives the
service does not keep the next service out.

A command of the operator or a backup can lock `state.db`, and a writer waits up to 5
seconds for such a lock. A thread of the store has a connection of its own and does all
writes, one after the other, in the order in which they came:

- `do` gives the thread a write and waits for it. The row of a dial goes this way, before
  the phone is asked. A dial whose row the disk refuses is not sent, and its request gets
  a 500.
- `keep` gives the thread a write and does not wait. The result of a dial goes this
  way, because nobody can do anything about a refusal. The thread keeps what the disk
  refuses, tries it again every second, and lets no later write go ahead.

A store that closes writes what it was given before, and refuses what comes later. A `do`
gets an error then and does not wait for a thread that has gone.

Several programs can open the store at once, and the first ones make it or change its
form. Each reads the version and the tables in one transaction, so none takes a store that
another is making for the file of another program. SQLite refuses the change to the
write-ahead log at once when another program has the file open, so an opening that finds the
file locked begins again for up to 5 seconds.

The loop reads with the first connection. With the write-ahead log of SQLite, a read
waits for no writer. The service keeps the result of each dial since its start in memory,
so a request sees it before the disk has it.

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

### The models of the contract

Three smaller models hold what the contract promises a program. They leave out the
owner and the phone, which `call_service.qnt` has. They have what that model lacks:
programs that share a token, requests that arrive late or twice, and answers that
arrive in any order. The service does not follow these rules yet.

[`spec/call_order.qnt`](../../spec/call_order.qnt) has the counters of the service,
two calls, and one program that learns. A call shows, changes, ends and comes back,
the operator's list changes what a client sees, and the service starts again. An
event and a reply each carry one call, the list of the calls, or `not_found` for a
call, as the service showed it when they left, and they arrive in either order. TLC
checks in 4987692 states, in 20 seconds, that:

- a larger pair of `run` and `rev` is a later change;
- a program that keeps the larger pair knows of each call whether it is on, by the
  newest of all that reached it. That holds across a restart, for a call that came
  back, for a call that a list lacks and that the program never saw, and for a call
  beside the one that a `not_found` names;
- the program keeps the newest end that it was shown, also under a later list.

These bounds hold two runs. A trace of its own has three: a fact of the first run
arrives when the program knows the third, and it is dropped because no run is used
twice.

[`spec/call_identity.qnt`](../../spec/call_identity.qnt) has one call, two programs
with one token, and a third with another token and the right to take. A program
answers, takes, dials, hangs up, gives a key up, declines and opens the audio. Each
request names the run in which it was made, and arrives at any later time, also
after a restart, with any hold that a request of the program made before. One
function judges every request in the order of the contract, and an action runs only
when that function lets it. The phone refuses an answer, a call connects without a
hold, the other party hangs up, the call ends with `owner` and rings again, and the service
starts again. TLC checks in 1931424 states, in 43 seconds, that:

- a request with the value of an earlier hold ends nothing and opens no audio. That
  holds against a later hold of the same program, a hold of the other program with
  its token, and a hold of a later run;
- the audio of a call is on the WebSocket of its hold alone;
- an `end` declines nothing;
- a key makes one hold, also across a restart, and also when the call rings again
  under its id;
- a request acts only in the run that it names;
- a key that was given up holds nothing later, in the same two cases;
- an `end` that worked says that the call is over when it is sent again;
- a program that sends only the holds of its own keys ends and hears only its own
  hold;
- a program takes a call for the call of its dial only when its own dial placed it,
  also when another program with its token, or another client with the same key, is
  dialing.

[`spec/call_handover.qnt`](../../spec/call_handover.qnt) has what the two models
above have apart: one call, two programs with one token, two holds, and answers that
arrive late. One program dials or answers, and the other takes the call. Each
program has an event stream, the reply of its request, and the `held` of its
WebSocket, and each of these arrives at any later time. A WebSocket stays open at
the service until it is closed, also after its hold is over, and audio may come on it
in both directions. An `end` and a `decline` travel to the phone, which refuses them or
ends the call at any later time, also after it gave the hold up. TLC checks in 888153
states, in 10 seconds, that:

- a program takes for its own only the hold that the newest it knows shows with its
  key, also when a `held`, a 200 or the reply of its dial arrives after the event of
  the take;
- a program sends only a hold of its own key, also for the call of its own dial that
  the other program took;
- after a take, no audio of the earlier WebSocket reaches the phone and no audio of
  the call reaches that WebSocket;
- an `end` and a `decline` end no call that another request answered or took;
- a `held` and a reply that say "you hold the call" show the hold that they speak of,
  also when the call changed before they were written.

The test file of each model shows the trace that breaks one of these for each rule
that is left out. Nineteen of the rules are the service's. It keeps `run`, uses no
`run` twice, counts once for all calls, counts each change, and gives a list or an
error the counter too. It compares the value of a hold and not its client, gives no
value twice across runs, makes one hold for a key, spends a key that was given up,
keeps the used keys of a call when the call is over, acts on a request only in its
run, and judges the end of a call before its hold. It closes the WebSocket of a hold
that is over, passes no audio on it from that moment, shows in `held` and in a reply
the call of the moment it decided, lets no `end` decline, takes no `end` back, counts an
end for the call and not for its hold, and shows the key of a dial to its client alone. Ten are a program's. It keeps the larger pair, drops every call
at a larger `run`, remembers
the newest list, keeps the end of a call under a list, takes `not_found` for one
call, sends only a hold of its own key, knows the call of its dial by the key, reads
a hold from the newest that it knows, takes the hold of a dial for a way to the
WebSocket only, and takes no `dial_key` for a hold. The models assume that two
programs with one token never make up the same key. They leave out the length of
every wait, and none of them plays its traces against the service yet.

### The audio

The service holds no audio of its own. It passes each message on in both directions
and counts how much of the client's audio has not left. It reads the client's next
message once the owner took the last one, so a client that sends too fast is slowed
down by its connection, and `clear` waits only for the bytes in front of it. The owner
[drops what has not left](calls.md#the-audio-of-a-call).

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
- **A repeated dial is compared in the country of the first one.** The row has the
  `country` that was set when the dial was written. The service would otherwise read the
  same national number as another one after the operator changed `country`, and refuse
  the client the result of its own dial. A row from before the column existed has none,
  and is compared in the country that is set now.
- **A result that the disk refuses is still the result.** The phone has placed the call,
  whatever the disk says. The service answers each later request with what it knows, and
  [tries the disk again](#writing-to-the-disk). A service that is killed before the disk took it finds the
  dial as `sent` when it starts again. It calls such a dial `unknown`, as any other whose
  result it does not have.
- **A number is allowed, blocked, or neither.** One table has one row for each number.
  Two lists could both have a number, and each reader would have to know which one
  wins.
