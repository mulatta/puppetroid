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
| The service dies | The owner, `unattended` in its audit | 10 seconds without an audio connection, for a connected call. A call that was dialed and that nobody picked up yet rings on until the device's `dial.ring` is over, or until 10 seconds after somebody picks up |
| The service hangs | The owner, `unattended` in its audit | About 18 seconds at 16 kHz and 23 at 8 kHz, measured on Linux. The audio connection stays open until the owner holds 160000 bytes that the service does not read, and only then do the 10 seconds begin. While audio of a recorded client still leaves, the owner sends twice the bytes, and that first part is shorter |
| The owner dies | The companion on the phone | 30 seconds |
| The USB link to the phone breaks and stays away | The companion on the phone | 30 seconds. The WebSocket closes after 32 |
| The service lost the owner and finds it again | The service | At once |
| The service lost the owner and does not find it | The owner, `unattended` in its audit | 10 seconds for a connected call, because the audio connection of the call ends with the connection to the owner. A call that a client dialed and that nobody picked up yet has no audio to count from. It rings until the device's `dial.ring` is over, and the 10 seconds begin when somebody picks up before that |
| The owner starts anew | The service, or the owner itself when the service is gone too | At once, or after 10 seconds without an audio connection |
| No client holds a call that is connected or that was dialed | The service | At once |
| The phone took an `end`, or may have, and the call goes on | The service asks the owner again every second | Until the call is gone |
| The phone refuses an `end` | The client that sent it as a request asks again. For every other end, the service does | Until the call is gone |

The phone belongs to the service, so a connected call that nobody holds is a call that
nobody attends, whatever made it. A service that starts during a call finds one, because
it does not know who answered. So does a service that finds the owner again, that gets
the call of a dial that it gave up, or that is told of an outgoing call without a
`request`. An answer that the phone refused leaves one when the call connects all the
same. One rule covers them all, and it does not ask which it was. A call that rings is
no such call. It rings on for whoever answers it.

Until the service hears that such a call is active, it shows the call as ringing
and without a holder, and it passes on the `decline` of any client. The phone gets that
`decline` as an end of the call, which declines a call that rings and hangs up any
other. So the call ends also when the phone took the answer of the service that died.

An `end` waits for the `answer` that made its hold and that is still on its way. The
phone may refuse the answer. The hold is then over, the `end` gets `not_held`, and the
call rings on. The time limit waits in the same way, so with a `longestCall` of a few
seconds a call whose answer the phone confirms late ends late, at most 30 seconds after
the phone was asked.

After `unknown` the service takes the call for the client's, because the phone may have
taken the answer. When it did not, the call rings on, and the owner gives the call no
holder once the phone has said so. From then on the owner refuses each `end` of the hold
while the call rings, and it refuses the audio of the hold also when the call is active.
The first refusal ends the hold. Another client can then answer a call that still rings,
unless the phone may have [an `end`](#an-end-belongs-to-the-call) from before. The
service ends one that is active, because nobody holds it. The 5 seconds without a
WebSocket bring an `end` when no client sends one. When the call was active before the
phone's word came, the owner keeps the client as its holder.

### An end belongs to the call

Nobody gets a call that somebody is ending. An `end` or a `decline` that travels to the
phone would otherwise end the call of the next holder. The service cannot call it back,
and no time says when it is spent: the companion confirms an `end` when it asks Android
to hang up, and the call is over some time later. So an end that the phone took, or may
have taken, stands until the call is over. The service takes it for its own, asks the
phone again until then, and refuses each `answer` and each take with `ending`. Only the
phone's word that it did not take the request frees the call.
[The reference](../reference/calls-api.md#when-a-take-and-an-end-meet) has each case.

The service keeps the ends of a call in one list by the `id` of the call, and that list
is the whole rule: while it has an entry, nobody gets the call. A hold has no such list,
because an end can outlive the hold. The replies to an `answer` and to its `end` can both
be lost, and the phone can then say that the call rings and that it never took the
`answer`. The hold is over, and the `end` may still arrive. The list also outlives the
connection to the owner, after which the call rings again under its `id`. It does not
outlive the service. An end from before a restart can still reach the call of a client
that answered in the new run.

The price is a call that rings and that nobody can answer any more. The service declines
it for everybody, also when a client gave up its own `answer` only. The phone may do the
same at any moment, so no answer of the service could promise the call to another client.

Several requests can ask for the end of one call, and the owner says only that the
adapter ended it. The list has them in the order in which the service sent them, with the
client or the reason that each stands for. A request that the phone refused leaves the
list. An end that the service itself wants, such as when the time is over, stays and goes
to the back. The `why` of the call is that of the first one that the phone may have. So a
`decline` that the phone refused is no reason for a later end, and a hold that the phone
never took hides no `end`.

These rules leave two cases open:

- Without `audioLink` the owner ends no call for want of an audio connection. A
  service that dies within the 5 seconds after an answer, and does not start again,
  leaves that call to the other party.
- When Android kills the companion's process during a held call, the client gets `ended`
  with `other`. The companion ends the call
  [once it runs again](calls.md#when-the-companion-loses-a-call). Until something starts
  it, the call goes on until the other party ends it.

## How it is built

The code is in `puppetroid.adapter.call_service`:

| Module | Holds |
| --- | --- |
| `store` | `state.db`: its schema with a version and the steps to it, the `run` of a start, and the one thread that writes |
| `numbers` | The allowed and the blocked numbers, and the one form of a number |
| `dials` | The dials on the disk |
| `holds` | The holds that are over |
| `call` | What a call, a hold and a request are, the one judgement of a request in the order of the contract, and the one view that a client gets of a call. It keeps nothing |
| `desk` | The calls that are on: which hold each has, the times after which one ends, and what the phone answered to whom. It knows nothing of HTTP |
| `talk` | One WebSocket and one `call.audio` connection, joined |
| `recordings` | [The recordings](#the-recording): the thread and the encoder of each, their files, and their rows |
| `api` | The routes, the tokens, and the errors |
| `cli` | The lock of the state directory, and `serve`, `holds`, `recordings`, `allow`, `deny`, `block`, `unblock` and `list` |

A call moves only forward, from `ringing` to `active` to `ended`, and either of the
first two may end. Beside its state it has a holder or none, and a held call has a
WebSocket or a timer that ends it.

A call is a value with its revision. A change makes the next value, and the views for
every open event stream are made from it before anything else runs. So a view, an answer
and an error show one moment, whatever happens while they travel. What the phone answers
comes back to the hold that asked, and changes nothing once that hold is over.

A take changes the hold at once and in one step. From that moment the earlier WebSocket
passes nothing on in either direction, although it closes only later. The owner gives a
call one audio connection, so the new one opens after the old one closed.

A take, a refused `answer` and the end of the call end a hold in the same step, `_part` in
`desk.py`. It writes the row of the hold. From then on, no message of the client goes to
the phone. No recording begins after that either, with one exception: a first `start`
that comes behind an end that the owner told still [begins one](#the-recording).

A hold ends in one of three ways, and they differ in what the audio connection may still
bring:

| The hold | Why | The call | The audio connection of the hold |
| --- | --- | --- | --- |
| `taken` | Another request took the call | Goes on with the next hold, and the service controls it | The service ends its sending side and reads up to 2 seconds for the owner's count, for [the recording](#the-recording). The WebSocket passes nothing on |
| `released` | The phone did not take the answer, or the owner says that the client does not hold the call | Rings on, or ends because nobody holds it | The owner has closed it or refuses it. The WebSocket passes nothing on |
| `ended` | The owner told the end of the call | Is over for the owner, which closed the audio connection before it told the end | The service reads what the owner had sent, for up to 2 seconds, passes it on and records it, also when its `start` is among it. It is audio from before the end |

These are ends that the service decided or that the owner told while the service follows
the call. Losing the owner is none of them, and it is no state of a hold. An audio
connection lasts only as long as the connection to the owner through which the service
follows its calls. When the service gives that connection up, because it broke or because
the service stops, `_forsake` in `desk.py` does two things in one step:

- It drops every audio connection that the service has. The desk keeps them in one set,
  `_seats`. A connection is in the set from the request for its WebSocket until its
  reader is done. So the step also finds a connection whose hold ended before, in any of
  the three ways, one whose call left the list of the last 100 ended calls, and one
  whose WebSocket left or was cancelled.
- It ends every call that is not over with `owner`. Such a call may go on at the phone.
  The clients see it as `ended`, because the service can say nothing more about it.

A dropped connection reads nothing more, also not what had arrived. What the service had
read and not yet sent on the WebSocket is dropped too. Its recording is `cut` and has no
count, also when the owner's count had been read already, because the service did not see
the end of the connection. So an end that the owner told loses the rest of its 2 seconds
when the service loses the owner in that time. What the service had already written to a
WebSocket still reaches a client that reads it later, because the service cannot take it
back without breaking the WebSocket before `ended`.
[The owner drops the connection too](calls.md#the-audio-of-a-call) from its side, so
neither end depends on the other to notice.

The line of the log about [the audio of a call](../guide/call-service.md#calls-of-others)
counts the samples that arrived after the end. After `owner` that count is 0. Any other
number there means that audio passed while the service did not control the call.

### Order and identity

A client learns of a call from events, from replies and from the WebSocket, each
over a connection of its own. It has to order what it learned, and to tell one hold
from the next. [The reference](../reference/calls-api.md#revisions) says what a client
does with the fields below, and this section says why they have this form.

Each change of a call that a client can see takes the next `rev`, and a client keeps
what has the larger one. The service counts once for all calls and not once for each
call, because a client must also order what shows no call:

| What reaches the client | With a counter for each call | With one counter of the service |
| --- | --- | --- |
| A list that lacks a call that the client knows | Nothing to compare. The call may be over, or the list may be older than the event that showed the call | The list has the counter. The call is over when the client knows it with a number that is not larger |
| `not_found` for a call | Nothing to compare | The error has the counter |
| A call that ended with `owner` and rings again under its id | The service makes the call anew and would count from 1, below what the client knows | The next number is larger |

A client sees `rev` grow by more than one, because other calls take numbers too. It
never counts events, so it loses nothing. The service notices a change of the
operator's list only when it handles the call, and that change takes a `rev` too.
`caller` and `number` would otherwise differ between two answers with one `rev`.

A list is complete for its counter: it denies every call that it lacks, also one
that the client never saw. A client that applied a list only to the calls it knew
would show a call again when an older reply for it arrived after the list. So the
client remembers the counter of the newest list, and drops what shows a call as on
with a counter that is not larger. The list says nothing of how a call ended. A
client keeps the end that it was shown, also under a later list, and
`not_found` speaks of its one call only. The service forgets an ended call in the
change that ends another one, so the `not_found` for a forgotten call has a larger
counter than all that showed the call.

Every answer shows the call of one moment, the moment of its `rev`. The service
makes an event when the call changes, fixes the `held` of a WebSocket when it takes
the handshake, and fixes a reply when it decides the request. It sends each as it
was made. A `held` or a 200 that says "you hold the call" can therefore be older
than an event that shows the call without that hold, and the client keeps the
event. A program holds a call only when the newest it knows shows its own key. No
status proves a hold.

The counter is in memory, as the calls are, and begins anew with the service. A
client would then take a call of the new run for older than the last one it knew. So
the service keeps `run` in `state.db`, and a client orders by `run` first. A client
may assume that `run` is never used twice and never goes back. A start raises the
stored `run` by one, or to the seconds since 1970 when those are more, and commits it
before it takes the first request. A start that dies early has used a number up and has
not shown one twice. The clock keeps the promise when the store is lost: the new store
begins above every `run` that the lost one gave out.

Two services on one store would both write the dials of the other as `unknown` at their
start, and would count one after the other. So a service locks its state directory for as
long as its process lives. The order of a start is the lock, the port, the `run`, and
then the first request. A service that cannot have the lock or the port has written
nothing. One moment is left: a program that begins to listen on the port after the
service bound it and before the service listens stops a service that has already counted
its `run`. A process that the service starts does not inherit the lock, so one that
outlives the service does not keep the next service out.

### Writing to the disk

The event loop carries the audio, so it never waits for the disk to take a write. A
command of the operator or a backup can lock `state.db`, and a writer waits up to 5
seconds for such a lock. A thread of the store has a connection of its own and does all
writes, one after the other, in the order in which they came:

- `do` gives the thread a write and waits for it. The row of a dial goes this way, in a
  thread of its own, before the phone is asked. The request waits, and the loop does
  not. A dial whose row the disk refuses is not sent, and its request gets a 500.
  Until the row is there, `GET /v1/dials` shows the dial from memory, as `sent`. The
  row of a recording goes this way too, from the thread of the recording.
- `keep` gives the thread a write and does not wait. The result of a dial, the row of
  a hold, and the length and the gaps of a recording go this way, because nobody can do
  anything about a refusal. The thread keeps
  what the disk refuses, tries it again every second, and lets no later write go ahead.

A store that closes writes what it was given before, and refuses what comes later. A `do`
gets an error then and does not wait for a thread that has gone.

Several programs can open the store at once, and the first ones make it or change its
form. Each reads the version and the tables in one transaction, so none takes a store that
another is making for the file of another program. SQLite refuses the change to the
write-ahead log at once when another program has the file open, so an opening that finds the
file locked begins again for up to 5 seconds.

The loop reads with the first connection. With the write-ahead log of SQLite, a read
waits for no writer. The desk keeps the result of each dial of its run in memory, so a
request sees it before the disk has it. `test_locked.py` locks the store during a call
and during a dial. Before the thread, a lock of 6 seconds stopped the audio for 5.06
seconds. With it, the longest pause between two chunks was 0.07.

`held_by` says which client holds a call, and a client is a token. Two programs with
one token look alike to it, and so do two holds of one program. A request that a
program sent for its first hold ended its second, or the call of the other program.
So the service gives each hold a value, `hold`, and `end` and the WebSocket carry it.
The service makes the value and no client does, so that no client can use one twice,
and so that the value of an earlier run never fits a hold of this one.

A program must also know its own hold before the reply of its request arrives,
because the 5 seconds to open the WebSocket begin at the phone. So `answer` and a
take carry a `client_key`, as a dial does, and the call shows the holder that key as
`hold_key`. The service makes one hold for a key. A request that arrives twice, or
after its hold is over, holds nothing again. The call of a dial shows the key of the
dial as `dial_key` to the client that sent it, whoever holds the call later.
`dial_key` says who placed a call and `hold_key` says who holds it, and a program
reads them apart: the call of its dial may be held by another program with its
token.

The keys of `answer` and of a take are in memory, and a restart forgets them. The
same request would then hold a call a second time in the next run. The service
could keep every used key on its disk. It asks for less: each request that acts on
a call carries the `run` that the program knows, and the service refuses any other
with `another_run`. A request from before a restart then does nothing after it,
whatever it names, and the service keeps no key across a restart. A dial carries no
`run`, because the dials and their keys are on the disk.

A program that gives up an `answer` cannot call the request back. The request may
still be on its way, and it would answer the call when it arrives. So `end` also
takes the `client_key` in place of the `hold`. It ends the hold of that key, and a
key that holds nothing is spent: the service adds it to the keys of the call, and
the late request finds it used. The set is the one that makes one hold for a key,
so nothing new is stored, and `run` covers the restart. The set belongs to the `id` of
the call and lives as long as the run. The service forgets the record of a call that
ended after a hundred more, but a call that ended with `owner` can ring again under its
`id` after that, and a key that was given up before must still hold nothing. A dial has
no such request. Its key would have to be refused on the disk for good, and the contract
says instead what a program cannot know: an error for a dial that was sent again
does not rule out that the first request still arrives and dials.

An `id` whose end the owner told of does not ring again. The service keeps those ids for
as long as the run, and a `ringing` that comes late for one of them reaches no client. A
client orders by `rev`, so it would otherwise take the call for one that it can answer.

A program takes a call from another program with its token without the right `take`.
A program that starts again has no hold, and must be able to go on with the call of
its token within the 5 seconds. Before, it opened a second WebSocket, which needed no
right either. The take ends the hold of the other program, so the two never act on
the call together. From the moment of the take the service passes no audio of the
earlier WebSocket in either direction, also while that WebSocket is still closing.

`end` used to do two things. It ended the call of its holder, and it declined a
ringing call that nobody held, and the service chose between them when the request
arrived. A client that asked to end its call, and lost the hold while the request
travelled, declined the call for everybody. `end` now names a hold and does nothing
without it. `decline` is a request of its own, and acts only on a ringing call
without a holder.

A request can fail several checks at once: an `end` with an old `hold` for a call
that is over, or a `decline` for an active call that another client holds. The
contract gives the checks
[one order for all routes](../reference/calls-api.md#the-order-of-the-checks), so each
request has one answer and a request that is sent again gets the same one. The end of
the call comes before the hold, so that an `end` that worked answers 200 when it is
sent again, and not `not_held`. It also comes before the key, so a second copy of an
`answer` that arrives after the call ended gets `ended`, while a copy that already
waits for the first one gets the answer of the first.

A 200 for an `end` does not say that the hold is over. The phone took the request, and
the call says when it ends. A program that gives a request up by its key gets the same
200, and it is done only once the call is over. What the 200 does promise is that the
key makes no second hold.

### Android versions

The checks `companion`, `companion-calls` and `companion-dials` run the full
suite on API 34, a part each. To test the dialer with notification access on
the three emulator images, run this from the repository root.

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
the right to take the call from its holder. The answer, the end and the decline travel. The
phone takes the answer or refuses it and may say so late, an end that it took or may have
taken works at any later time,
a call connects without a holder, the owner connection breaks and comes back or stays
away, the service dies and may start again, and the operator denies the number during
the call. The model begins with a call that rings, or with a free line on which a client
with the right dials.
The phone dials or refuses, the answer of a dial arrives, never comes, or is lost with
the owner connection or the service, and the call of a dial may show after the service
gave it up. TLC checks in 181714 states, in 12 seconds, that:

- one client holds the call, and no other client ends it, also not with an `end`
  that it sent before it lost the call, or before the phone took the answer of
  the holder;
- an end or a decline that the phone may have ends no call of a client that got the call
  after it, also when the hold of the end is over, and also when the owner connection was
  lost meanwhile;
- an `end` of a client that holds nothing declines no call;
- a WebSocket that a client opened for an earlier hold ends nothing, also when that
  client holds the call again;
- no other client hears the call, also not while the WebSocket of a client that
  lost the call is still closing;
- no client has the audio of the call while the service has no connection to the
  owner;
- nothing that an audio connection still had to bring when its hold or its WebSocket
  ended is read while the service has no connection to the owner;
- only a client with the right takes a call, and only from a client that holds it;
- a take without audio does not stop the timer of a call without a WebSocket, and
  a WebSocket whose audio is not open yet does not keep that timer from starting;
- an `end` and a `decline` end the call, or the phone refuses them and the call can be
  answered or taken again;
- a held call without a WebSocket has the timer that ends it;
- a connected call gets an audio connection or ends;
- every connected call ends, also one that nobody answered or holds, also when the
  service or the owner connection is gone for good, and also when clients take it from
  each other without a pause;
- a dial is sent to the phone at most once, also by a service that starts again, and
  only for a client with the right;
- a dial that failed placed no call;
- a dialed call that still rings there is held by the client that dialed it, and has
  no timer of a call without a WebSocket.

`spec/call_service_test.qnt` shows the trace that breaks one of them for each rule
that is left out. The model takes the rules of the owner from
[its own model](write-turn.md#the-write-turn): a connected call without an audio
connection ends. It assumes that the phone hangs up at some point when it is asked
without end, and that the device has an `audioLink`. It leaves out the audio, the
length of each wait, a second call, the USB link, and the two cases above. Of the audio
it knows who hears the call, and whether a closed audio connection still has something
to bring. It does not tell what the service has read from what it has sent, and it has
no list of ended calls, so the tests hold those. It also
leaves out the declines by the service, of a blocked number and of `others`, which
the owner and the phone treat as the decline of a client that the model has. A service
that starts again does not know the ends of the one before, and the model leaves out that
such an end may still work.

The check `calls-replay` plays runs of the model against the service.
[`spec/call_service_replay.qnt`](../../spec/call_service_replay.qnt) records which
action ran. It adds a take by another program of the holder's client, and a dialed call
that the phone loses and shows again under another `id`. Quint writes 40
runs that begin with a ringing call, 40 that begin in an answered call with audio, 40
that begin with a free line, 40 that begin in a dialed call, and the 53 of
`spec/call_service_replay_test.qnt`. Each of the 53 must play to its end. The replay
drives the service with three clients over HTTP and WebSocket, the real owner, and a
fake phone. It holds what the service and the owner say to each other until the model
says that it arrives.

`tests/adapter/call_service/belief.py` makes from the state of the model what each
client must see of the call: every field of the contract, with `run` and `rev`. The
replay keeps a book of the revisions. A revision is bound to one state of the call when
the first client sees it, and shows that state from then on. After each step, the replay
holds these against the book:

- every event of the stream that each client keeps open, in its order. An event that is
  missing, that comes when nothing changed, or that is set right by the next one fails;
- the calls that a new stream begins with, the list, and `GET /v1/calls/{id}`;
- the call in each reply, in each error, and in the message `held`;
- the dial, for its client and for the others;
- `start` with the seconds that are left, `ended`, and the close code of each WebSocket;
- each sample that a client hears, and whose samples the phone gets.

A second call rings beside the first one, so that a list has two. After each step the
replay also sends some requests that the contract refuses or answers without an effect:
with an earlier hold, with a used key, with the run of before. It reads the expected
answer from the order of the checks.

Time is the clock of the test loop, and it moves only when the replay turns it. All
connections are Unix sockets in one process, so what one end wrote is there for the
other at once. When the loop has no work, no ready socket and no thread, nothing is
under way. The model says which requests still wait for the phone. Every other request
must have its reply by then, and a request that waits must have none. A process of its
own plays the runs. When one run takes 60 seconds of real time, a watchdog thread ends
the process and prints the step and the stack of each thread.

The replay lets no difference between the service and the contract pass. An `end` counts
once the fake phone received it.

`tests/adapter/call_service/replay_breakages.py` breaks the service in 137 ways, and the
runs must notice each: the 53 written ones first, and all of them when those do not. Only
a difference from the contract counts, or a service that stands still. A run that breaks off
with any other error, such as after a crash of the service, does not.
It also makes 11 changes that the contract allows, such as a new field, an event that
comes twice, or a reply that takes a moment, and the written runs must pass. The list
`UNSEEN` in it names the breakages of `calls-breakages` that the replay cannot see, each
with the reason.

A sampled run may stop where the test cannot make the service follow the model:

- The model has no clock. It may let a thing happen after another whose time came first.
- The model lets a later request reach the owner before an earlier one.
- The owner ends an active call after 10 seconds without audio, also while the result of
  the answer is still missing. The model waits for the result.

The replay found one place where the model was wrong, and the model follows the service
and the owner there now. A service that dies with an answer on its way leaves the call
with the owner. The owner refuses every other answer with `busy` until the phone says who
answered. A phone that took nothing frees the call for the next answer. A phone that took
the call keeps it, and the owner ends it because no client carries its audio.

### The breakages

A test that passes for a broken service guards nothing.
[`tests/adapter/call_service/breakages.py`](../../tests/adapter/call_service/breakages.py)
lists small breakages of the service, such as a take that needs no right, each with
the one test that has to fail for it. `calls-breakages` breaks a copy of the
service, runs that test, and does so for each of them. It fails when the test passes, when
the test runs out of time and so says nothing, or when the text that it breaks is no
longer in the service. A change of the service
therefore brings its line of the list along. It runs 8 of them at once.

No pull request runs it. nixbot builds it once a day from `main`, with
`calls-line-breakages`, `voice-session-breakages` and `voice-api-breakages`, and lists
the runs under the schedule `breakages`. After a change of a list or of what it breaks,
run it by hand, such as with `nix build .#calls-breakages`.

### The models of the contract

Three smaller models hold what the contract promises a program. They leave out the
owner and the phone, which `call_service.qnt` has. They have what that model lacks:
programs that share a token, requests that arrive late or twice, and answers that
arrive in any order.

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
`start` of the owner each close the stretch and begin the next. So no row has
to say when a holder changed inside a file.

A recording belongs to one hold, the one of its `call` and its `client` that
was on when it `started`. A hold has a recording for each `start` that its client
was told, and none when no `start` was told: an audio connection that opens
and gets no sound before the call ends leaves no recording. The row does not point at the row of the
hold, because [that row](#writing-to-the-disk) is written when the hold is
over, and the recording begins before. A first `start` that comes with the
end of a call begins its recording right after that end, and the recording
belongs to that last hold.

A recording begins with a `start` that the service tells its client, and with
no other one. Told has one meaning here: the task that sends to the WebSocket
gave the `start` to the send of the WebSocket, `send_json`. That task opens the
recording in the same step, right before it gives the `start` over, and nothing
else of the service runs between the two. So the two cannot come apart, whatever
happens to the owner or to the WebSocket around them:

- A `start` that was told has a recording.
- A `start` that was not told has no file and no row.

The reader of the audio connection stops at a `start` until then, and reads the
audio behind it into that recording. It closes the recording, so it has to wait
for each `start` that is told and for no other. Both tasks therefore ask the
same question, `_records` in `talk.py`, whose answer never turns back to yes.
Two tasks that each did one of the two
steps could not keep both lines. When the recording was opened first, a file was
left that no client had been told. When the `start` was sent first, a client had
read it and the owner was lost before the other task opened the file.

Told does not mean that the client read the `start`. The service cannot see
that. So one case remains: a `start` that the service gave to a WebSocket whose
client had already gone, or whose connection broke before the bytes left, still
leaves its recording. It holds what the phone got until the service noticed, and
it is `failed` when that is nothing. A thread of the recorder writes the row and
the file, so a service that dies right behind a `start` can leave a client that
read it without a row. What [can go wrong](../guide/call-service.md#recordings)
with a recording can go wrong with this one too.

| The `start` comes | A recording begins | Why |
| --- | --- | --- |
| While the hold is on | Yes, in the step that gives the `start` to the WebSocket | |
| While the task that sends still waits for an earlier message to leave, because the client does not read | No | The WebSocket closes with `too_slow`, and then nobody is there to be told. A `start` that was given to the WebSocket before the client stopped reading has its recording |
| After an end of the call that the owner told | Yes. It begins after its hold ended, and belongs to the last hold of the call | The first sound of a short call can still be on its way when the call ends. The client gets it, so the file holds it |
| After a take or a refused answer | No | That client is told nothing more, and the next holder has an audio connection and a recording of its own |
| Once the WebSocket has left | No | Nobody is there to be told |
| Before the service loses the owner, and it was not given to the WebSocket by then | No | The service dropped the audio connection, and sends nothing that it had read |
| Before the service loses the owner, and it was given to the WebSocket just before | Yes | The client may have read it. The recording is `cut`, or `failed` when no audio came behind the `start` |
| After the service lost the owner | No | The service dropped the audio connection, and reads nothing more |

What the phone got until the end of a stretch that has a recording is still
written, also after a take.

```python
type Sides = Literal["sent", "both"]
type State = Literal["open", "closed", "cut", "failed"]

class Recording:  # one row of `recordings`, and the file `recordings/<id>.flac`
    id: int; call: str; client: str; sides: Sides; rate: int
    started: float; ended: float | None
    state: State; reason: str | None
    frames: int | None; gaps: tuple[tuple[int, int], ...]
    told: int | None  # the owner's count of the stretch, in samples of one channel
    pcm: str | None; sha: str | None; size: int | None
    noted: float | None
```

| State | The file | Hashes | Becomes |
| --- | --- | --- | --- |
| `open` | Is written, or was left by a run that died and is not measured yet | None | `closed`, `cut` or `failed`, at the close, at the next start or in an hourly round. Deleted after the retention when none of these came |
| `closed` | Holds the whole stretch: `told` is `frames` | Both | Deleted after the retention |
| `cut` | Is not as long as the stretch, holds something else than was recorded, or the owner gave no final count | Both, of what the file holds | Deleted after the retention |
| `failed` | None, an empty one, or one that decodes to no sample | None | Deleted after the retention |

For each row with hashes, `flac -d` of the file gives samples with the hash
`pcm`, and the file has the hash `sha`. `recordings verify` checks exactly
that, also for a `cut` row.

A row says what it does not know. `told` is the count that the owner sent
as the last frame of the audio connection. It is null when the owner sent
none, when a frame came behind it, when the reader was stopped before the
end of the connection, and when the service dropped the connection because
it lost the owner or stopped, also when it had read a count by then. A
recording that had closed before that moment keeps its row as it is. What
the phone got and the file lacks is `told` less
`frames`. `closed` is written only when the two are equal. A row without
`told` is `cut` even when its file is whole, because nothing shows that it
is. A file that holds more than `told` is `cut` too, and then how much is
missing is not known, because one of the two numbers is wrong.

One function sets the state of a row, `_settle` in `recordings.py`, for the
close of a stretch, for a retry and for a start. It holds the lock of the file,
reads the row after it has the lock, decodes the file, and decides from what
it finds then:

| Fact | Where it is read |
| --- | --- |
| The owner's count | `told` of the row |
| The length of the file | The samples that `flac -d` gives for the file |
| The audio that was dropped | `gaps` of the row, cut off at the length of the file |

The end of a stretch first writes what only this moment knows into the row,
which is still `open`: the count, the time, the reason of a failure, and as
`pcm` the hash of what the encoder was given, when it was given all. Only
then does it settle the row. So a close that cannot read the file loses
nothing, and the retry has the same facts and gives the same answer. While
`state.db` takes no write, the service holds these values in memory and
leaves the row `open`. They are lost when the service ends before
`state.db` takes them, and the row then becomes `cut` without a count.

The hash is there because two files can be equally long. A file whose samples
have another hash than what was recorded is `cut`, and so is one that its
decoder reports as damaged. A row that was closed after the service died has
no such hash, and it is `cut` anyway, for it has no count.

The clock of a file is the audio that comes from the phone. Only the owner
knows which samples of the client the phone was given, so the service asks
[the owner to say it](calls.md#the-audio-of-a-call) when it opens the audio
of a client that it records. Before each chunk of the phone the owner then
sends the samples of the client that the audio link got in exchange, in a
`given` frame. `talk.py` hands the recorder the two together, and the
recorder writes the given samples and silence behind them, up to the length
of the chunk. The recorder keeps nothing that the client sent. A sample of
the client is in the file only when the owner said that it left, so audio
that the client cleared, or that still waited when the WebSocket closed, is
not.

```python
class Given:  # a frame of the owner, before the `audio` of the same chunk
    samples: bytes  # the client's samples that left, at most as many as the chunk has

class Tape:  # the recorder of one stretch
    def exchanged(self, given: bytes, heard: bytes) -> None: ...  # once for each chunk
```

One task of `talk.py` reads the owner's audio connection and gives each chunk
to the recorder when it arrives. A second task passes the chunks on to the
WebSocket. The first waits for the second at a `start`, until that `start` is
given to the WebSocket. It also waits once 3 seconds of audio or 1000 marks
stand before the WebSocket, until the client reads again or the WebSocket
closes as `too_slow`. A chunk is with the recorder before the reader waits for
room, so a client that stops reading keeps nothing out of the file that the
phone got before its WebSocket closed.

The task that reads the owner belongs to the desk and not to the handler of
the WebSocket, so it outlives a WebSocket that ends or is cancelled. When the
WebSocket ends, by a take, the end of the call or a slow client, the
service shuts down its sending side of the audio connection
and goes on reading. The owner then exchanges nothing more for that
connection, sends what was on its way and, as the last frame, `carried` with
its count. The reader gives those chunks to the recorder without passing
them to anyone, takes the count, and only then closes the connection and the
recording. The next client of a take opens its audio after that. A reader
that has not reached the end after 2 seconds is stopped, and its row is
`cut` without a count. The service then drops what the owner has not read of
the client's audio and closes the connection at once, so an owner that stopped
reading does not hold up the next WebSocket. A stop of the service and a lost
owner do not wait for the count. They [drop the connection](#how-it-is-built)
at once, also while this reading goes on, and the row is `cut`.

A message that waits for the client longer than `slow_reader_seconds` closes
the WebSocket with `too_slow`. Its wait begins when it arrived. When the task
of the WebSocket had nothing to pass on and took up work only after that, the
wait begins there. A message that arrives while that task still waits for
the client counts from its arrival, so a client that falls further behind
with each message loses the WebSocket too. The wait is counted on a clock
that leaves out the time in which the event loop of the service did not run.
A task sleeps in steps of a twentieth of `slow_reader_seconds`, takes the
time by which a step came late off that clock, and closes the WebSocket when
the message in hand has waited too long on it. So a standstill of the
service, also one in the middle of a write, is not counted against a client
that reads.

Between the two tasks the service holds at most `slow_reader_seconds` of
audio, counted in samples at the rate of the call, and at most 1000 marks,
which is what the owner holds. The task that reads the owner waits until
the next chunk fits, so the bound holds with that chunk counted. A single
chunk that is longer than the bound passes when nothing else waits. Audio
arrives as fast as it is spoken, so when that much waits, its oldest chunk
has waited that long for the client, and the rule above closes the
WebSocket. When the owner's frames arrive faster, as after a time in which
the service stood still, the reader stops at the bound until the WebSocket
took a chunk. The frames then wait in the owner, under
[its limit of unread frames](calls.md#the-audio-of-a-call). A chunk is
given to the recorder before the reader waits, and the chunks behind it
reach the file when the reader goes on or when the WebSocket ends.

What the file cannot show lies behind the owner. The service does not see
what the helper, the Bluetooth link and the phone do with a sample after the
owner wrote it to the helper's connection. When the owner dies, or drops an
audio connection that left too much unread, no count arrives, and the row
is `cut` and says that the length of what is missing is not known. The
service still counts the client's unsent audio by itself, to refuse a client
that sends too much, and that count plays no part in the file.

Nothing of the recorder waits in the event loop. A message costs one append to
a queue. A thread per stretch writes the row, starts `flac`, and feeds it. The
queue holds 5 seconds. When it is full, the chunk is dropped and the thread
later writes silence of the same length, so the file keeps its length and
`gaps` names the silence. The thread makes that silence in pieces of 64 kB
and outside the lock of the queue, so a drop of any length costs neither
memory nor a wait in the event loop. The row is settled and the file hashed in
a thread too, because a write to `state.db` waits for the disk, and at a take
the old stretch closes while the new one opens.

The thread of a stretch waits for `state.db` once, for the row that names the
file. Until that row is committed, no byte goes into the file, so no file with
audio is without an owner. While `state.db` refuses the row, as when another
connection holds its lock, the audio stays in the queue and the thread asks
again. The file then begins with the audio that waited, and what the queue had
no room for is a gap. When the stretch ends first, the thread asks for up to
10 seconds more. Then the audio is lost, and the log says so.

Behind the row, nothing of `state.db` is on the way of the audio. The gaps and
the count go to [the thread of the store](#writing-to-the-disk) with `keep`,
which tries again when `state.db` refuses. An earlier build wrote both on the
thread of the stretch, and a refused write made it drop the audio that waited,
up to a whole short call. The price is that a service that dies while
`state.db` refuses writes can leave silence in a file that the row does not
name. Such a row has no count, because one statement writes the count and the
gaps, so it is `cut` and never `closed`.

Nothing but the retention deletes a file. To settle a row, the service opens
the file once, hashes it, and gives the same open file to the decoder as its
input.

| The file | The decoder | The row |
| --- | --- | --- |
| Is gone, or is empty | Not run | `failed` |
| Has bytes | Ends well with as many samples as the owner counted, also when that is none | `closed` |
| Has bytes | Gives other samples, or gives samples and fails | `cut`, with the hashes of those samples |
| Has bytes | Ends well with no sample | `failed` |
| Has bytes | Fails with no sample, is killed, or cannot be started | Stays `open` for the next round |
| Cannot be opened | Not run | Stays `open` for the next round |

An earlier build let a decoder that had read the file to its end and given
nothing decide that the file was worthless, and deleted it. `flac` 1.5.0
reads a file with a damaged first frame to its end and gives nothing, where
`flac -F` still finds audio, so how far a decoder read says nothing about
what the file holds. A decoder that fails with no sample has therefore not
measured the file. The file of a `failed` row stays until the retention too.

The retention counts for a row of any state. For an `open` row it counts
from the last write to the file, and it skips a file that somebody still
locks, so a row that is never measured goes with its file after the same
time as the others. A file that cannot be opened is no file in use. The
service gives itself the permission to read an expired file and then asks
for the lock. When it cannot open the file even so, the age of the last write
decides, which is at least a day, and a file can be deleted without being
read. A file that it can open stays while the system does not say whether it
is locked, whatever the error. A file without a row goes at that age as well. A new
recording never takes the id of such a file: when the next id of `state.db`
has a file with bytes, as after a `state.db` that was lost, the service
moves on past the highest id among the files.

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
closed file once to hash it and decodes it once to count what it holds.

systemd stops a unit with SIGTERM to each of its processes, the encoder
included, and the encoder would die before the service closed its input. The
VM check showed it: a stop during a call left a recording `failed`. So the
thread that starts the encoder blocks SIGTERM and SIGINT first, and the
encoder inherits that. A SIGKILL to the whole unit still kills it, and then
the file holds what the encoder had written.

A start of the service closes the recordings that an earlier run left `open`,
and so does each hourly round after it. Neither may touch a file that is still
written. The lock of the state directory keeps a second service away, but it
says nothing about an encoder. The encoder outlives a service that was killed,
and it does not inherit that lock, or it would keep the next service out. So
each file has a lock of its own. The service creates the file of a
recording itself, takes `flock` on it, and hands the open file to the encoder,
which writes the same file with `--force`. Such a lock belongs to the open
file and not to a process. It lasts until the service closed the recording and
the encoder is gone, and the kernel drops it when both died. No file with a
process ID has to be cleaned up, and no lock outlives its holders. To close
an `open` row, the service asks for the lock without waiting and leaves the
row alone when it does not get it. The row and its locked file appear in one
transaction of `state.db`, so a round never sees a row before its lock. That
transaction does not wait for the lock, because every other write waits for the
transaction. When an encoder from before a lost `state.db` still holds the file
of the next id, the recording asks again, as it does for a refused row.

The owner cannot write a recording into its audit by itself, because it never
sees the file. The service sends both hashes with `call.recording` and marks
the row `noted` when the owner answered. It sends what is not `noted` after
each close, when the owner connects, and once an hour. A lost answer can leave
two records of one recording, and never none. The owner answers only for a
record that its audit file took, so a row is never `noted` without one.

`recordings export` opens the file once and keeps it open while it checks
it, while the owner writes the record of the export, and while it prints.
A round that deletes the expired file in between takes its name away and
not what the open file reads, so the record never names a file that was not
printed.

The service speaks version 2 of the owner's protocol, which came with these
frames. An owner of version 1 would read over `given` and send neither
frame, and the file would hold silence for the client. Such an owner refuses
the `hello` of the service, the log names both versions, and the service
serves no call until the owner is new.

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

A dial over the API takes about 5 milliseconds longer than `call.dial` at the owner,
from the request to the word that the phone dials. On the same machine, with a fake
phone that answers at once, the owner alone took 5.6 to 8.6 milliseconds in the median of
three runs of 200 dials, and `POST /v1/dials` to the event of the `dialing` call took 9.6
to 14.3, with 18.8 at the 95th percentile. The service writes the dial to its disk before
it sends it, and that write is most of the time: with the state on a disk in memory, the
API adds 2.3 milliseconds. `tests/adapter/call_service/dial_performance.py` measures it
and fails above 50 milliseconds. The phone's host has a slower disk, and that is not
measured yet.

Recording adds less than a tenth of a millisecond to a chunk. On the same machine, in
one process with the owner and a fake link, a chunk of 20 milliseconds went each way,
and three kinds of call took turns: one that is not recorded, one with the client's
side, one with both sides. The service from before the recordings ran at the same time
on another core, and the two swapped cores after each of four runs. A run has 1200
chunks of each kind:

| A chunk from the link to the client | Medians of the runs | 99th percentiles of the runs |
| --- | --- | --- |
| The service before the recordings | 0.12 to 0.21 ms | 0.22 to 0.33 ms |
| Not recorded | 0.12 to 0.22 ms | 0.24 to 0.34 ms |
| The client's side | 0.17 to 0.29 ms | 0.42 to 1.27 ms |
| Both sides | 0.17 to 0.29 ms | 0.42 to 1.00 ms |

Within a run, recording added 0.02 to 0.07 milliseconds to the median. Other work ran on
the machine. Without it, in three runs, the 99th percentile was 0.34 to 0.45 milliseconds
with recording and 0.21 to 0.26 without. A second core for the encoder changed that by
less than the runs differ.

The task that reads the owner's audio connection hands each chunk to the task of the
WebSocket, also in a call that is not recorded. The first two rows say that this costs
less than the runs differ.

`tests/adapter/call_service/record_performance.py` compares the three kinds of call and
fails when recording adds more than 5 milliseconds to the median or 20 to the 99th
percentile. It runs with the debug mode of asyncio, as the tests do, where a chunk takes
about a millisecond. The phone's host is slower, and that is not measured yet.

### The gap of a take

`tests/adapter/call_service/take_performance.py` compares every sample at both ends
while two clients take a call from each other 100 times. Each holder and the other
party have a signal of their own, and each holder is half a second ahead with its
audio, so an old sample would show. The check fails on a sample of another signal,
on a sample that is missing or repeated within the time of one holder, and on a gap
above 100 milliseconds. On the machine above, in 5 runs with a chunk every
20 milliseconds, with the clients, the service, the owner and a stand-in for the helper
in one process:

| What | Median of each run | Longest of 500 |
| --- | --- | --- |
| Silence at the phone between the two holders | 20 or 40 ms | 40 ms |
| Audio of the other party that no client got | 0 or 20 ms | 20 ms |
| Time from the last chunk at the old holder to the first at the new one | 20 to 40 ms | 42 ms |

No sample of the old holder reached the phone after the first one of the new holder,
and no client got a sample twice. A client that opens its own WebSocket again has the
same gap, also before the service could take calls. The chunk of the link sets the
number: with chunks of 7.5 milliseconds the longest silence was 22.5, and with 40 it was
80. The numbers leave out Bluetooth and the network. The new holder sends its first
audio after `start`, so the phone is silent for one more round trip to the client.

A take waits until the service has read what the phone got from the old holder, and the
owner's count of it. That does not show in the gap: with both sides of each hold
recorded, three runs beside the service from before the recordings had the same median
silence of 20 milliseconds and the same longest of 40.

A slow disk makes the gap longer. The new audio connection waits until the audit has
two records on the disk, its `hello` and its `call.audio`. With 40 milliseconds more
for each write to the disk, the median silence was 100 milliseconds. In the VM check
`calls-service`, where each part is a process of its own beside an emulator, ten takes left 2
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
- **One counter of the service orders all calls, and `run` orders the counters.** A
  counter for each call cannot order a list or an error that shows no call, and it
  begins anew when a call rings again under its id.
- **The API changes in place until its first release.** The service, its clients and the
  owner come from one revision until then, so a second path beside `/v1` would serve
  nobody. A client of another revision meets the differences one request at a time, and
  nothing tells it why.
- **A request that acts on a call names its `run`.** The other way to keep a request
  from acting twice across a restart is to store every used key on the disk.
- **An `end` is not taken back.** The service once let a take through 5 seconds after an
  `end` that had shown no effect. A slow phone then ended the call of the client that had
  taken it. A client whose `end` had no effect now cannot hand the call on either. It
  asked to end the call, and the service sees to that.
- **An end belongs to the call and not to its hold.** The rule was once read from the hold,
  so it did not cover a `decline`, which has none, nor an `end` whose hold was over. The
  end of the one then ended the call of the next client that answered. The other way is to
  let that client answer and to tell it why its call ended. It would lose a call that it
  had, and a person at the other end would hear it.
- **`end` takes the key of a request in place of the `hold`.** A program can then
  give up a request whose reply it never got. A request to cancel that the service
  would have to remember apart, or a hold that the client names itself, would do the
  same with more state or with a value that the service did not make.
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
- **The national prefix of `country` is a setting.** `nationalPrefix` names the
  digits that the service takes off a number without a `+`. Without the setting, the
  service uses a table from libphonenumber of the calling codes whose prefix is `0`
  and whose numbers never start with `0`. For every other code it changes no number,
  because a `0` that is right for one country is part of the number in another.
  [The SMS channel](chat.md#the-sms-channel) uses the same table.
  The service refuses a `0` after the country code only for a code of that table. A
  prefix that the host names proves no such thing: `8` is the prefix of `+7`, and
  numbers of `+7` start with 8.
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
  dial, and the decision is its own. The late call can then
  [become the call of the new dial](calls.md#dialing), when both have the same number.
- **A refusal of the service is an error, and a failure at the phone is a dial.** What
  the service decides itself answers at once and writes nothing. What the owner or the
  phone refuses comes after the dial was written, so it is a dial that `failed`.
- **A repeated dial is compared in the country of the first one.** The row has the
  `country` and the national prefix that were set when the dial was written. The service
  would otherwise read the same national number as another one after the operator changed
  one of them, and refuse the client the result of its own dial. A row from before the
  columns existed has none, and is compared in the country that is set now. That can read
  the number of the row itself as another one, so the number as the API shows it is
  always the one of the dial. A row that has a country and is from before the prefix was
  a setting gets `0`, which the service took off for every country then.
- **A result that the disk refuses is still the result.** The phone has placed the call,
  whatever the disk says. The service answers each later request with what it knows, and
  [tries the disk again](#writing-to-the-disk). A service that is killed before the disk took it finds the
  dial as `sent` when it starts again. It calls such a dial `unknown`, as any other whose
  result it does not have.
- **A recording names its client, and not its hold.** The value of a hold is a secret of
  its client, and the row of a hold comes after the recording began. The call, the client
  and the start of the recording lead to one hold.
- **A hold that is over leaves a row at once, and an open one leaves none.** The phone is
  the source of the calls that are on, and a copy of them on the disk could only be
  wrong. The rows were once written when the call was over, so that no write came between
  two holders. A crash then lost every hold of a call that had passed through several
  clients. The row now goes to the thread of the store, and the take does not wait for it.
- **The commands read a number with the country of the service.** `allow`, `block` and a
  dial turn a number into its one form with one function, `written`. The commands are
  programs of their own and do not have the options of the service, so the service writes
  its `country` and its national prefix into the store when it starts. A command that read
  `1 202 555 0123` without them took it for a number without a country code. The block then
  held for no call, and nothing said so.
- **A number is allowed, blocked, or neither.** One table has one row for each number.
  Two lists could both have a number, and each reader would have to know which one
  wins.
