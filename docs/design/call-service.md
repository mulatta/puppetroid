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
| The service hangs | The owner, `unattended` in its audit | About 18 seconds at 16 kHz and 23 at 8 kHz, measured on Linux. The audio connection stays open until the owner holds 160000 bytes that the service does not read, and only then do the 10 seconds begin |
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
| `api` | The routes, the tokens, and the errors |
| `cli` | The lock of the state directory, and `serve`, `holds`, `allow`, `deny`, `block`, `unblock` and `list` |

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
the phone.

A hold ends in one of three ways, and they differ in what the audio connection may still
bring:

| The hold | Why | The call | The audio connection of the hold |
| --- | --- | --- | --- |
| `taken` | Another request took the call | Goes on with the next hold, and the service controls it | The service closes it. The WebSocket passes nothing on |
| `released` | The phone did not take the answer, or the owner says that the client does not hold the call | Rings on, or ends because nobody holds it | The owner has closed it or refuses it. The WebSocket passes nothing on |
| `ended` | The owner told the end of the call | Is over for the owner, which closed the audio connection before it told the end | The service reads what the owner had sent, for up to 2 seconds, and passes it on, also when its `start` is among it. It is audio from before the end |

These are ends that the service decided or that the owner told while the service follows
the call. Losing the owner is none of them, and it is no state of a hold. An audio
connection lasts only as long as the connection to the owner through which the service
follows its calls. When the service gives that connection up, because it broke or because
the service stops, `_forsake` in `desk.py` does two things in one step:

- It drops every audio connection that the service has. The desk keeps them in one set,
  `_seats`. A connection is in the set from the request for its WebSocket until the
  service has closed it. So the step also finds a connection whose hold ended before, in
  any of the three ways, and one whose call left the list of the last 100 ended calls.
- It ends every call that is not over with `owner`. Such a call may go on at the phone.
  The clients see it as `ended`, because the service can say nothing more about it.

A dropped connection reads nothing more, also not what had arrived. What the service had
read and not yet sent on the WebSocket is dropped too. So an end that the owner told loses
the rest of its 2 seconds when the service loses the owner in that time. What the service
had already written to a WebSocket still reaches a client that reads it later, because the
service cannot take it back without breaking the WebSocket before `ended`.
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
  Until the row is there, `GET /v1/dials` shows the dial from memory, as `sent`.
- `keep` gives the thread a write and does not wait. The result of a dial and the row of
  a hold go this way, because nobody can do anything about a refusal. The thread keeps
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

### The breakages

A test that passes for a broken service guards nothing.
[`tests/adapter/call_service/breakages.py`](../../tests/adapter/call_service/breakages.py)
lists small breakages of the service, such as a take that needs no right, each with
the one test that has to fail for it. The check `calls-breakages` breaks a copy of the
service, runs that test, and does so for each of them. It fails when the test passes, when
the test runs out of time and so says nothing, or when the text that it breaks is no
longer in the service. A change of the service
therefore brings its line of the list along. The check runs 8 of them at once and takes
less than a minute.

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

A dial over the API takes about 5 milliseconds longer than `call.dial` at the owner,
from the request to the word that the phone dials. On the same machine, with a fake
phone that answers at once, the owner alone took 5.6 to 8.6 milliseconds in the median of
three runs of 200 dials, and `POST /v1/dials` to the event of the `dialing` call took 9.6
to 14.3, with 18.8 at the 95th percentile. The service writes the dial to its disk before
it sends it, and that write is most of the time: with the state on a disk in memory, the
API adds 2.3 milliseconds. `tests/adapter/call_service/dial_performance.py` measures it
and fails above 50 milliseconds. The phone's host has a slower disk, and that is not
measured yet.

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
  `country` that was set when the dial was written. The service would otherwise read the
  same national number as another one after the operator changed `country`, and refuse
  the client the result of its own dial. A row from before the column existed has none,
  and is compared in the country that is set now.
- **A result that the disk refuses is still the result.** The phone has placed the call,
  whatever the disk says. The service answers each later request with what it knows, and
  [tries the disk again](#writing-to-the-disk). A service that is killed before the disk took it finds the
  dial as `sent` when it starts again. It calls such a dial `unknown`, as any other whose
  result it does not have.
- **A hold that is over leaves a row at once, and an open one leaves none.** The phone is
  the source of the calls that are on, and a copy of them on the disk could only be
  wrong. The rows were once written when the call was over, so that no write came between
  two holders. A crash then lost every hold of a call that had passed through several
  clients. The row now goes to the thread of the store, and the take does not wait for it.
- **A number is allowed, blocked, or neither.** One table has one row for each number.
  Two lists could both have a number, and each reader would have to know which one
  wins.
