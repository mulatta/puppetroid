# The write turn

Each device has one write turn, held by at most one party at a time. The
owner keeps it as a state machine per device, and every state other than
`idle` has an exit for success and an exit for failure, so no crash, timeout,
or unplugged cable can leave a phone held forever. The owner has the states
`idle`, `reconciling`, `leased`, `draining`, and `single`. The states
`handoff` and `returning`, and every exit that names a handoff, are planned
with [Handoff](../plan/handoff.md#handoff). `spec/write_turn.qnt` already models them.
[A client that takes the phone](#a-person-takes-the-phone) leaves every state at once.

| State | Who may write | Entered by | Left by |
| --- | --- | --- | --- |
| `idle` | Nobody | Start, or the end of any other state | A reconcile run, `lease.open`, `device.shell`, `notifications.act`, a phone op outside a lease, or the stop of a warm server. Planned: `handoff.request` or `handoff.take` |
| `reconciling` | Reconcile | A scheduled or triggered run while `idle` | The run ends or fails: `idle` |
| `leased` | The holder of the lease, an adapter or a CLI peer, one op or `notifications.act` at a time | `lease.open` while `idle` | `lease.close`, the connection closes, the lease timeout, or a new config that drops the operator or no longer registers the adapter on the device: `draining` toward `idle`. Planned: `handoff.request` from the holder, or `handoff.take`, leads to `draining` toward `handoff`, and the adapter loses its lease |
| `draining` | The adapter's commands that were already running, and no new one | The end of a lease | The last running command ends or reaches its timeout: `idle`, after the server is stopped and `idleScreen` is restored. Planned: `handoff` after a drain toward it, and `handoff.take` turns a drain toward `idle` into one toward `handoff` |
| `handoff`, planned | One operator, through the relay | `handoff.request`, or `handoff.take` from `idle`, `leased`, or `draining` | `handoff.return` or the handoff timeout: `returning` |
| `returning`, planned | Reconcile | The end of a handoff | One reconcile run ends or fails: `idle`, without restoring `idleScreen` |
| `single` | One `device.shell` command, one `notifications.act`, one [phone op outside a lease](screen.md#a-phone-op-outside-a-lease), the stop of a warm server, or the stop of what a take cut off | `device.shell` while `idle`, after the server is stopped, `notifications.act`, after an abandoned call is stopped, the op, which starts the server unless a warm one runs, or the end of [the hold](screen.md#the-hold-of-an-agent) or of `serverIdle`, whichever comes last, while `idle` | The command, the action, the op or the stop ends or fails: `idle`, after the op's server is stopped, unless it stays warm |

A request that the state does not allow waits for `idle`, up to its own
limit. `device.take` is the exception, and so is the planned `handoff.take`. The turn goes to the
parties in the order in which they asked. An adapter that leases again at once
therefore waits behind a reconcile run that was requested during its first
lease. [A lease of the CLI](owner.md#a-lease-of-the-cli) waits in the same order.

Beside the state, the owner keeps one value for who uses the screen: nobody, a lease,
[the hold of an agent](screen.md#the-hold-of-an-agent), or a client that took the phone.
A hold covers the time between
two phone ops outside a lease, when the state is `idle`. During a hold only two kinds of
parties get the turn, whoever asked before them: first a lease of the CLI, which ends
the hold, and then the ops of the holder. When a hold ends, those of the holder that
still wait go behind everyone else who waits. Otherwise an agent with several calls at
once would begin its next hold before a run that waited for the last one.

## A person takes the phone

`device.take` gives the phone to a client with the right `take`, whatever another party
does. Nobody has to agree. The owner does this in one step, before it waits for
anything:

- The lease or the hold of the other party ends. What still waits stays in the queue.
- The phone is the taker's, by the name of its client.
- The count of writes moves, so every screen from before the take is old, also the
  taker's own.
- The running action is cut off, unless it is the taker's own. See [What a take
  stops](#what-a-take-stops). An op of the taker that runs goes on, and the answer comes
  after it.

The op answers when the owner knows that the old action has stopped, or after 10 seconds.
The answer has `stopped`, which is false when the owner cannot know. Then the phone is the
taker's all the same, and the taker decides whether to look first. `cut` names the op that was
cut off, and `left` has the seconds until the phone goes back.

On the emulator of the `share` check, 20 takes during a swipe answered in 0.30 to 0.68
seconds. Before this op, a client waited 34 to 35 seconds there, until the same swipe had
ended. The time of a take is that of five adb commands, one after the other, each of 40 to
70 ms. The last but one releases the touch, and its first run took 410 ms.

What was cut off tells its own party:

| Cut | Its caller gets |
| --- | --- |
| A write that may have reached the phone, `share.send` or `notifications.act` | The `outcome` `unknown`. [The chat service](chat.md#a-file) then calls the message `unknown` and never sends it again |
| A read, a `device.shell`, or a write that had not reached the phone | The error `the phone was taken` |
| A reconcile run | `device.reconcile` answers an error. The run has no findings and changes no `status.json`, and the owner runs it again when the phone is back |
| A lease | Each later op of it gets `the phone was taken`. Its end does not return to `idleScreen`, because that would be a write beside the taker |

While a client has taken the phone:

- Only its ops get the turn. A lease of the CLI waits too, and so does the taker's own
  `device.reconcile`.
- A lease with [`unless_in_use`](screen.md#a-lease-that-does-not-wait) is refused.
- What takes no turn goes on: calls, notifications and replies to them, SMS, and the
  files that an adapter puts on the phone.

The phone goes back when the first of these happens:

- The taker sends `device.give_back`. `screen.done` does not give it back, because a
  script sends that after each piece of work.
- The taker did nothing on the phone for 300 seconds. Each write, each `device.shell` and
  another `device.take` of the taker starts this time again, and it does not run while
  they do. A read does not count, so a page that only shows the phone cannot keep it.
- Another client with `take` takes it.
- A reload takes the right `take`, the phone or the client away.
- The owner restarts.

No connection of the taker has to stay open. Whoever waited then gets the turn in the order
in which they asked. The screen stays as the taker left it.

[The audit](audit.md#the-audit) has a `hold` record with the taker, the party that had the
phone and the op that was cut off.

### What a take stops

Each thread that works for the running action is cut off where it waits, and runs no next
command. So an op that looks for a node and then taps it sends no tap after the cut.

| What runs | What stops it | How the owner knows |
| --- | --- | --- |
| A tap, a swipe, a read | The owner ends the uiautomator server, as after a timeout, and releases the touch. See [below](#an-abandoned-command) | The phone lists no process of the server |
| `app.start`, and each command of a reconcile run | The command has 0.5 seconds to end and is then killed. No next one runs | It ended by itself. When it was killed, Android may go on with it, and `stopped` is false |
| `device.shell` | The command is killed at once. So is each process that any earlier `device.shell` left on the phone. The owner finds them by a variable in their environment | Never. Android may do what the command asked of it, such as an `input swipe`. So `stopped` is false |
| `share.send`, and a file that an app has not read to its end | [The companion withdraws the files](share.md#a-share-that-was-cut-off) | The companion says so |
| `notifications.act` | Nothing calls an action back. The owner waits no longer for its outcome | The companion reads its lines in order, so its answer to the next one comes after the action |
| A warm server | Nothing. It runs no call, and the taker's first op uses it | |

`stopped` is false too when the phone is away or does not answer, and when the companion's
link is down and it may still give a file to an app. When the server may still run, the
device stays unconfirmed, and the next op stops the server first.

A process that the shell command started as another user, such as with `su`, is not found.

## An abandoned command

A command that the owner stops waiting for may still run on the phone. Closing
a request to [the uiautomator server](screen.md#the-uiautomator-server) does not stop
its tap or swipe. So after a timeout, a lost connection, or a restart of the
owner, nobody starts to write the device, whatever its state, until the owner
has stopped the server:

1. It ends the `adb shell` that runs the server. adbd then sends the server
   `SIGHUP`.
2. It waits until the phone lists no process of the server. After 5 seconds it
   kills one that stays with `SIGKILL`, and waits 5 seconds more. This also
   finds a server that an earlier owner started. The owner searches the output
   of `ps -A -o PID,ARGS` on the host. A `pgrep -f` on the phone could find the
   shell that runs it.
3. It sends `input motionevent CANCEL 0 0`. A server that dies during a swipe
   leaves the touch down, and the home key does not release it. Without a touch
   down, the event changes nothing on the screen.
4. It removes the forward.

A device is unconfirmed from the owner's start, from each disconnect, and from
each start of a server, until this stop succeeds. A phone that reconnects
during the stop or the start of a server is stopped again. A reconcile run, a
phone op that has no server from its own lease and finds no warm one, and the
return to `idleScreen` each do the stop first on an unconfirmed device. When a step fails, they write
nothing. A reconcile run then records `COMMAND_FAILED`, and an op returns an
error.

A reconcile run that has passed the stop and read the config goes on when the
phone disconnects and reconnects, without another stop. It still holds the
turn, and no server has started since the last stop, so no tap or swipe can run
beside it. The same holds for a return to `idleScreen`, which the owner then
does again after a new stop. The device stays unconfirmed, so the next writer
does the stop first.

The lease may go on after an op that timed out. Its next op stops the old
server and starts a new one.

The end of a lease waits for the op that runs on the phone, even when the
connection that asked for it is closed. The op's own timeout bounds that wait.
When the stop or the home key fails on a connected phone, the owner logs it and
the turn goes to `idle`. The device stays unconfirmed if the stop failed, so
the next writer tries the stop again.

These failures have fixed exits:

- **The owner restarts.** An owner that stops starts no new run, op, or
  return home, and leaves the phone to the first run of the next owner. It waits
  up to 10 seconds for a `notifications.act` or a `share.send` that runs, because
  a message that is cut off stays `unknown`. It [cuts off](#what-a-take-stops) any
  other op and the run that runs, and then
  [stops the server](screen.md#the-uiautomator-server). It waits no longer than 10
  seconds for what does not end when it is cut off. So a write that had reached the
  phone answers `unknown`. systemd starts the next owner only after it
  ended every process of the last one. Leases and holds end with their
  connections.
  The planned handoff stores a handoff, a drain toward one, and `returning`
  in the state directory with their deadlines, so the owner resumes them
  after a restart. An adapter then does not write while an operator works,
  and does not get a lease before the reconcile after a handoff. The relay
  socket opens again, and the operator's `view` reconnects.
- **The phone is unplugged.** The state and a hold stay, and their timeouts
  keep running.
  A lease, or a planned handoff, whose timeout passes while the phone is away
  ends as usual. The reconcile of the planned `returning` waits for the phone
  and starts again each time the phone reconnects, until one run ends. A drain
  toward `idle` waits for the phone too, so `idleScreen` is restored before
  anyone else gets the turn. A config without the device ends that wait, and
  so will the planned `handoff.take`. Nothing waits when the lease ran no op,
  no warm server ran when it opened, and the device has no `idleScreen`.
- **An adapter dies.** Its connection closes, and its lease or hold ends. With the
  planned handoff, a handoff that it requested continues, and the adapter,
  once restarted, reads the state and waits.

The owner keeps one state machine per device, so these properties must hold
for every order of events:

- At most one party writes a device. A party writes while one of its commands
  runs on the phone, not while it holds the turn, so a lease that ends waits in
  `draining` for the commands that it started. Restoring `idleScreen` is a
  write too.
- A write with `seen` runs only when no write ran on the device, and the
  phone did not go away, since the read that returned that version.
- After a handoff, no adapter gets a lease before one reconcile run ends.
  The owner has no handoff yet, and the model holds this for the planned one.
- A warm server runs only while nobody holds the turn, on a connected phone
  whose last stop succeeded, and while no write runs on the phone.
- Every state other than `idle` reaches `idle`, provided that each timeout
  passes, each running adb command ends, the uiautomator server can be stopped,
  and an unplugged phone comes back and stays long enough for one return to
  `idleScreen`.
- A party that waits gets the turn before every party that asked after it, or
  gives up its place, provided that each party before it gives the turn back. During a
  hold, a lease of the CLI and the ops of the holder pass it.
- During a hold nobody else writes the device.
- After a take whose answer has `stopped` true, only the taker writes the device until it
  no longer has the phone.
- Every hold ends, also when the ops of its adapter never stop. Whoever waited then gets
  the turn before that adapter does.
- A lease that asked with [`unless_in_use`](screen.md#a-lease-that-does-not-wait) is
  refused only while another party uses the screen, and it neither waits nor opens then.

`spec/write_turn.qnt` models the write turn in Quint: reconcile runs, the scheduled ones
and those `device.reconcile` asks for, adapters' leases and their ops, `device.shell`,
`notifications.act`, a handoff, an operator who holds a lease as an adapter does,
adapters that read outside a lease and write with `seen`, their holds, leases with
`unless_in_use`, a take, and the warm server. A write of a lease or with `seen` may first tap a
[known popup](screen.md#known-popups). An action in the adapter's own lease is one of
its ops there.

The model keeps the owner's count as whether the version of the last read is
still current, and apart from it whether any write started, or still ran on
the phone, or the phone went away, since that read. A read has a start and
an end, so that something can happen in between. The invariant
`seenOnItsVersion` says that no write with `seen` starts after such a write
or unplug, and `warmOnlyWhenIdle` holds the property of the warm server.
`onlyTheTakerWrites` and `nobodyPassesATaker` hold the property of a take. In the model an
adapter takes the phone as a client does.
Which ops take the turn comes from `spec/owner.qnt`, and a unit test compares
that set with the ops whose `turn` is `takes` in `contract/public/owner.json`.

The flake check `spec` checks these properties with TLC for two devices, two adapters on
one of them, and an operator, in 303807 distinct states. It checks that every state
reaches `idle` and that every hold ends for one device, two adapters and an operator, in
2553 states, because the check did not end within 10 minutes for two devices. It also
fails when the simulator cannot reach a state that a `reached…` value of the model
names, because an invariant holds for free over states that no step reaches.

`spec/wait_queue.qnt` models the queue alone, with a run, a lease of an
adapter, a lease of the CLI and two ops of an agent, in 3088 states. It
checks the order, and that everyone who waits gets the turn. The order of five
waiting parties would multiply the states of the write turn by up to 326.

`spec/shown_screen.qnt` models what lies between a client and that count: two
conversations on one client and one on another, the owner's [table of named
screens](owner.md#the-screens-of-a-client), calls that overlap, answers that never
arrive, another writer, a right that goes away, a screen that drops out of the table, and
a restart of the owner. A conversation may name a screen of the other client, as if it
had guessed the name. `writesOnAGottenScreen` says that a write runs only when its
conversation got a screen of the current version, so no other write followed that screen.
`writesOnNoScreenFromBeforeALoss` says that the client got that screen under the rights
that it has now. TLC checks both in 1707364 distinct states, with two writes, three
screens and one loss for each client.
`spec/shown_screen_test.qnt` shows the trace that breaks one of them when a write takes
the last screen of its client and names none, when all clients share a table, when the
names are a counter that starts again with the owner, when a loss keeps the table, and
when a read that began before the loss puts its screen into the new table.

`spec/write_turn_test.qnt` shows the traces that break the properties when
`draining`, the stored `returning`, the stop of the server, or the turn of
`device.shell` or `notifications.act` is left out, and when a read does not
wait for the stop of an abandoned op, or when a warm server whose call got no
answer serves the next op. It shows them too when the owner goes on after a
popup tap without an answer, when an unplug does not move the count, when
a read takes its version after it read the phone, when a take answers before the old op
has stopped, and when a lease of the CLI passes a taker. With the count left out of
the return to `idleScreen`, TLC finds a write with `seen` over the restored
screen.

Neither model has a clock. A hold may end at any moment between two ops, and
its longest time may pass at any moment.

The model leaves these out: what Android goes on with after the owner killed a command, an action of the adapter that has the hold, an action that
still runs on the phone after the owner stopped waiting for it, a version that a read
inside a lease returned, the start of a server, the owner's check of `seen` after it,
and every op that takes no turn, such as `notifications.reply` and the call ops.

`spec/call.qnt` models [the calls of the phone](calls.md#whose-calls-these-are) and
[their audio](calls.md#the-audio-of-a-call): a call that rings or goes out, with or
without an answer or a dial of the owner, is active, and ends, a request that names it,
gets lost, or comes to a call of another number or after `unknown`, two adapters, a claim that a reload moves, an answer that the phone
refuses, an end that the phone refuses or that has no effect, an audio link that drops
or falls silent, a second call, also while the companion link is down, a hold that
nothing ends, a companion link that breaks, an owner that starts anew, and a companion
that dies or loses the call and may get it back.
With an audio link, the owner reserves the call while it rings. In the model's
`linkIdle` step, the helper reports that the link is ready and the owner sends
the answer. This step covers both `idle` and `carrying`, since SCO can carry
the ring tone before the answer. The model does not say whether the link was up
before the call, so it holds for a link that stays up and for one that comes up.
Without an audio link, the owner sends the answer at once.

TLC verified the following properties.

- While the owner waits for the link, the call still rings and the owner has
  sent no answer.
- Only the adapter that holds an active call hears it, and only while it has the
  claim does it speak.
- **Something can end every call that is connected or goes out**, in each state: an
  adapter, the companion after the grace time, also when a link comes up and the owner
  never reads its list, or the companion that finds a call which it lost. `everyCallCanBeEnded` says so of each state, and `noCallThatNothingEnds`
  that a call without an audio connection ends.
- A dial gives its name to no call of another number, and to none after `unknown`.
- An `end` with `held` declines no call.
- The owner tells the adapters of every outgoing call, also of one without a request.
- The holder of a call hears nothing of the second call, nor of the time that it is
  dialed.
- No audio link that drops or falls silent during the second call ends the first.
- If the first call stays on hold after the second ends, the owner ends the
  first call even if audio keeps arriving.
- An audio connection does not stay open over a companion link that stays away.
- An answer on its way has its holder.
- At most one end is on its way.
- A call ends when it has no audio link and gets none, also when the owner never comes
  back.

`spec/call_test.qnt` leaves out one rule at a time and shows the trace that
breaks a property without it. That each call ends assumes four things: the phone
ends a call at some point when it is asked without end, it decides about each
answer, the companion ends the call after its grace time and also one that it lost, and
the second call is over at some point. The model leaves out the frames,
the length of each wait, a third call, and an install of the companion.

The check `spec` looks at the whole of two cases. A break is a break of the
companion link, a start of the owner, or a loss of the call.

| Module | Adapters | Breaks in one call | Properties | Distinct states |
| --- | --- | --- | --- | --- |
| `call_as_coded` | 2 | 2 | Of each state | 3788452 |
| `call_with_one_break` | 1 | 1 | Of each state and over time | 370172 |

Between them they find each rule that is left out. The properties over time take TLC more
than ten times as long in the larger case, so the check does not look at them there. Run
them by hand when a rule about a break or about an adapter changes:

```sh
cd spec
nix run .#quint -- verify call.qnt --main call_as_coded --backend tlc \
	--invariants $(grep -oE '^  val [a-z]\w+: bool' call.qnt | grep -v reached | sed 's/  val //; s/: bool//') \
	--temporal noCallThatNothingEnds,noCallWithoutALink,noCallIsLeftOnHold,noConnectionWithoutThePhone,noRingWithoutAnEnd
```

`spec/call_service.qnt` models [the call service](call-service.md#the-model) on top of
these rules. `spec/call_order.qnt`, `spec/call_identity.qnt` and
`spec/call_handover.qnt` model [what its API promises a
program](call-service.md#the-models-of-the-contract) about order, holds and a
take.

`spec/audio_link.qnt` models when the audio link is up, and
`spec/pairing.qnt` how its bond is made.
[The models](audio-link.md#the-models) has their properties and what they assume.
