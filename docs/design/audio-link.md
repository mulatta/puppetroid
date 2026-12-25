# The audio link

The audio link brings the audio of a call that an adapter answered to the owner
over Bluetooth. This document is the design for K4b of
[the steps of the calls](call-trials.md#k4b-the-helper-and-the-bond), which has the order of
the units. The owner, module and helper implement
[the audio path](calls.md#the-audio-of-a-call). The companion
[reports calls](#what-the-companion-reports). The owner decides when the link is
up and [pairs the phone](#pairing) when the bond is missing.

A device declares the link. The owner then keeps the phone's Bluetooth on, keeps
the phone bonded to its host, and keeps the link up between calls and in them. A
call therefore does not wait for the radio, the connection, and the hands-free
handshake. The phone serves adapters only, and
[Why the link stays up](#why-the-link-stays-up) says what that assumes. When
somebody takes or places a call on the phone all the same, the owner takes the
link down until that call is over.

Each claim below about BlueZ, BlueALSA, or Android was tried in a VM, unless it
says "read", "inferred", or "not tried".
[What the prototype showed](#what-the-prototype-showed) says how.

## The parts

```text
        USB                                          Bluetooth
 phone ◀────▶ owner ◀── audio.sock ──▶ helper          phone
                                        │  │ D-Bus        ▲
                                        │  └──────▶ BlueZ ┤ bond, link
                                        │ D-Bus, pipes    │
                                        └───────▶ BlueALSA┘ AT channel, SCO
```

| Process | User | Does | Can open a Bluetooth socket |
| --- | --- | --- | --- |
| `puppetroid serve`, the owner | `puppetroid` | Decides: when the link is up, which call has audio, when to pair, whether the passkeys match | Yes. Its unit has no such filter, and it drives the phone over adb anyway |
| `puppetroid-audio.service`, the helper | `puppetroid-audio` | Keeps the link as the owner wants it, answers BlueZ's pairing questions, and moves samples | No, through `io_uring` neither. See [the sandbox](#who-can-reach-the-link) |
| `puppetroid-bluealsa.service`, BlueALSA 4.3.1 | `puppetroid-bluealsa` | Speaks the hands-free profile, holds the AT channel and SCO, codes mSBC | Yes, with no capability |
| `bluetooth.service`, BlueZ 5.87 | root | Holds the controller, the bond and its key | Yes |

SCO is the Bluetooth channel that carries the samples of a call. The AT channel
carries the hands-free commands.

One host has one audio link, because one controller serves it. Nix evaluation
fails when two devices of a host declare one.

The helper is a unit of its own and no child of the owner. A child would share
the owner's user, and then the owner's user could call BlueZ. It is a package of
its own, `puppetroid-audio`, and depends on `dbus-fast`. The owner keeps having no
dependency.

The helper sends no command to the phone, and the sandbox and the bus enforce it.
Its unit allows the address family `AF_UNIX` only, and no `io_uring`. The bus
policy does not allow it `org.bluez.ProfileManager1`, which hands out an AT
channel, or `org.bluealsa.RFCOMM1`, which sends any AT command. The bus also
refuses a call to them that names no interface. BlueALSA itself sends the commands
of the handshake, the volume, the codec, and the battery level. It has code for no
other command. Read in its source.

## When the link is up

The owner wants the link up when all of these hold:

- The helper reports the phone's own address, and the phone lists the helper's
  controller among its bonds.
- The companion's link is up and has listed the calls.
- No call belongs to a person. A call belongs to one when he dials it, when it is
  an app's and does not ring any more, or when it does not ring any more and the
  owner does not know of an adapter that answered it. A dialed call that carries
  the mark of a `call.dial` belongs to the owner, see
  [Dialing](calls.md#dialing).

Otherwise the owner wants it down. It computes this anew from all known calls
after each change, and keeps no memory of single events. So whatever the owner
does not know means down.

**The wish expires.** The owner repeats `up` every 3 seconds for as long as it wants
the link, and computes the wish anew each time. A helper that hears no `up` for 10
seconds goes down by itself. An owner that hangs therefore keeps a person's call on
the host for at most 10 seconds and not for good. It can be less, because the last
`up` is up to 3 seconds old, and because the helper also ends when the owner leaves
64,000 bytes of audio unread. In the check `audio-link-faults`, SCO closed 7.8
seconds after the owner stopped in a call at 8 kHz, and 4.1 seconds after in one at
16 kHz.

Down means that the helper turns the controller off. SCO then closes, and Android
moves the call to the phone. The phone cannot connect by itself, and the next
start of the radio begins without a stuck attempt of the last one.

### Why the link stays up

The phone serves adapters only, and nobody takes or places calls on it by hand.
The operator decided this. The link could therefore stay up, which gives a call
two things:

- **An answer waits for nothing.** The link used to come up for each answer, while
  the phone rang. In the check `audio-bond` the time from `call.answer` to
  `executed` was 1.67 to 1.69 seconds in 5 calls. With the link up it was 0.04 to 0.27
  seconds in 30 calls.
- **A fault shows before a call needs the link.** Each run of reconcile
  [looks at the link](#a-link-that-does-not-come-up).

The assumption is not enforced. When somebody uses the phone by hand all the same:

- The start of his call may reach the host, as
  [What a person's call costs](#what-a-persons-call-costs) measures. The owner then
  takes the link down until the call is over. An adapter that holds a call at that
  moment may hear that start, and no other adapter does.
- For as long as the call's audio is on the host, he and the other party do not hear
  each other, because the owner answers that audio with silence. This is read from
  the owner's code and was not measured.
- An emergency call is a call that he dials, so its start may reach the host too.
- A call that the companion [does not see](#what-the-companion-reports) stays on the
  host for as long as it lasts. That is the call of an app that it cannot see, and
  every call while the companion is [not the default dialer](#without-the-dialer-role).
- `call.answer` gets `busy` during his call, as before.

The price that does not depend on a person is that other users of the host can
[try to reach the phone](#who-can-reach-the-link) at any time, and not only while a
call needs the link.

### An adapter answers

The link is up before a call rings, so `call.answer` usually finds it ready. When
it is down, `call.answer` waits for it:

1. The owner refuses at once with `unknown_call`, `not_ringing`, `busy`,
   or `not_connected`. It answers `no_audio_link` when the two sides do
   not report a matching bond, or when it has not read the phone's bond since USB
   came. A run that could not read the phone changes nothing in what the owner knows
   of the bond. While no helper is connected, the answer waits for one.
2. It reserves the call for this adapter. A second `call.answer`, for this call or
   another one, gets `busy` until the first one has its outcome.
3. Once the helper has reported `idle` or `carrying`, the owner sends the answer to
   the companion. A report counts for the wish that is standing, so an `idle` from
   before a person's call does not send an answer.
4. If the link is still not ready after 10 seconds, the op fails with
   `no_audio_link`. The call still rings and the owner still wants the link, so an
   adapter can ask again.

| While the answer waits | `call.answer` | The owner wants the link |
| --- | --- | --- |
| A person picks up | `not_ringing` | Down |
| The caller gives up | `unknown_call` | Up |
| USB is lost | `not_connected` | Down |
| The helper leaves | Waits on for the next helper, within the same 10 seconds. `no_audio_link` if that one reports no matching bond | Up again once the next helper reports the bond |
| A person takes or dials another call | `busy` | Down |
| The adapter closes its connection | Withdrawn. The phone got no answer | Up |
| The adapter sends `call.end` for it with `held` | Withdrawn. The call rings on | Up |
| The adapter sends `call.end` for it without `held` | Withdrawn. The owner then declines the call | Up |

When `call.end` withdraws an answer, `call.answer` returns `failed` with reason
`rejected` and detail `withdrawn`. With `held`, the end gets `not_holder`.
Without `held`, it gets the result of the decline.

`call.dial` waits for the link in the same way, with the same 10 seconds. It
reserves the phone and not a call, so a `call.answer` or a second `call.dial`
gets `busy` while it waits. A call that begins to ring, a person's call, and
lost USB withdraw it with `busy` or `not_connected`, and the phone gets no
dial. The link stays up for the call that the phone then places.

Once the answer is on its way to the companion, the rules of
[Call ops](calls.md#call-ops) hold as before.

**The phone rings on the host.** While the link is up, Android opens SCO for its
ring tone as soon as a call rings. In the check `audio-bond` it did so 0.2 to 0.4
seconds after the companion reported the call. The owner answers this audio with
silence, gives it to no adapter, and counts it for no call. Whether the phone itself
still rings aloud then was not measured.

**An answer that waits lets the caller hear more ringing and no silence.** A link
that is down took 1.6 to 2.5 seconds to come up with Android 14 on the emulator,
and a real radio is not measured. A phone that does not hear the host costs 5.12
seconds for each attempt, by the kernel's source, so 10 seconds hold one lost
attempt. The limit also has to be shorter than the ring, which U7 measures.

**The clocks of the call service do not see the wait.** The owner's 10 seconds
count from `active`, and the service's from the result of `call.answer`. A
client's request to answer takes up to 10 seconds longer, and its request to end
the call waits for that result.

### During a held call

| What happens | The link | The held call |
| --- | --- | --- |
| Another call rings, or one of an app | Stays up | Goes on. `call.answer` for the other one is `busy` |
| A person picks up or dials another call, or takes one in an app | Down until that call is over | Android puts it on hold, unless the app uses no Telecom. The adapter hears silence, and what it sent waits with its marks |
| That call is over | Up again | Goes on when it comes off hold. A call that stays [on hold](#a-call-on-hold) ends after 10 seconds |
| The companion's link is lost | Down | The companion ends it after 30 seconds. When the owner is back sooner, the call goes on |
| The owner restarts | Down, and up again. The helper exits with it | Nobody holds it any more, and it ends after 10 seconds without an audio connection |
| No adapter holds a call any more | Stays up | |

This extends the rule for a second call in
[The audio of a call](calls.md#the-audio-of-a-call): while the owner wants no link, a
`stop` or a silent link ends no call, and the 10 seconds begin again when it wants
the link again. A link that drops while the owner wants it still ends the held
call. A call on hold has a clock of its own, which the next section describes.

A held call is on the phone's own speaker and microphone when it comes off hold,
when it goes on without USB, and beside the call of an app that uses no Telecom,
because Android does not put it on hold then. The other party hears the room until
the link is back or the call ends.

#### A call on hold

Android keeps SCO open for a call that is only on hold, so chunks go on. They came
for 18 seconds until the trial ended, and for 34 in an earlier one. The owner
therefore counts no chunk as the audio of a call that is on hold.

No clock runs while the call of a person explains the hold. A call in Telecom's
list explains it, and so does the voice of an app that plays. The audio mode does
not. Android leaves it at the app's while a call is only on hold, and it still was
`MODE_IN_COMMUNICATION` 5 seconds after the app's call. The mode still keeps the
link down, because the call of an app that hides may go on.

Android took a held call off hold after a dialed call, and not after the call of an
app. So on Android 12 and later the companion does it with `Call.unhold()` for a call
that it answered, once these hold for 2 seconds:

- The call that put it on hold was in Telecom's list and is gone.
- No other call is there, and no voice of an app plays.
- The audio mode did not change. It does when the call of an app that hides begins
  to ring, and `Call.unhold()` ended such a call that a person took within the 2
  seconds. With this rule the app's call went on, in the check `companion`.

A short app call can end before Android reports the change of mode. In an
Android 14 VM the report arrived 263 milliseconds after the app call ended.
The companion could not tell that late report from a new hidden call, so it
left the phone call on hold. The `audio-bond` check waits for the app's mode
before ending its call and checks that an adapter with an open audio
connection can resume after 12 seconds on hold.

In the prototype the call was active 2.1 seconds after the app's call was over,
and SCO opened 2.0 seconds after the owner wanted the link again. After
the call of an app that hides from dialers the companion leaves the hold
alone. It cannot see that such a call is
over, and by its source Android would put a call that goes on on hold, or end it.

The 10 seconds are for every call that is still on hold. They begin when no call of
a person explains the hold any more, whether the owner wants the link or not. They
stop when the call comes off hold, and it then has 10 seconds again for its first
chunk. A call beside a hidden app that plays no voice therefore ends while the person
still talks in that app.

### What the companion reports

Beside a call that rings, is active, or ended, the companion reports three things.
An adapter gets no event for any of them, and `busy` for a `call.answer` beside one,
unless it is the call of an app that only rings.
[Calls of a person](calls.md#calls-of-a-person) describes what is built.

| Report | When | What the owner does |
| --- | --- | --- |
| `dialing` | From the moment Android hands over a call that a person dials. A mark on each line of the call, `dialed`, says so to an owner that starts later | The call is a person's, unless the line also has the `request` of a `call.dial` |
| `held` | Android put a call on hold, and again when no call of a person explains the hold any more | It carries no audio of this call, also when it knows of no other one. From the second report on the 10 seconds run. The list that a new link begins with says the same of each call on hold |
| `app`, a mark on a call | An app has a call, such as a messenger | While it only rings, the link stays up, with or without a held call. After that the call is a person's. The owner never answers or ends it, and the companion refuses to |

The companion learns of an app's call in three ways, and uses all three all the
time:

1. **From Telecom**, which most apps for calls use. The companion declares
   `METADATA_INCLUDE_SELF_MANAGED_CALLS`. Android 14 then hands it these calls and
   leaves the ringing and the screen to the app, by its source. An answer, an end,
   a mute or a change of the route by the companion would reach the app's call, so
   it does none of them.
2. **From the audio mode.** An app may hide its calls from dialers, or use no
   Telecom. `MODE_IN_COMMUNICATION` shows both, as long as no phone call rings or
   is active. A phone whose Do Not Disturb silences the ring keeps the mode of the
   app until the phone call stops ringing. So `call.answer` gets `busy` for a call
   that rang during an app's call, also after the app's call is over. Tried on the
   emulator, and not solved: a hidden call that goes on would look the same.
3. **From what plays.** Beside a phone call that rings or is active the mode is that
   of the phone call. The playback callback of Android still names a player with
   `USAGE_VOICE_COMMUNICATION`.

Each one came within 0.4 seconds of the tap on the emulator, and none of the last
two during a phone call alone. An app that uses no Telecom and plays its voice as
something else is not seen. Whether the vendor's build plays such a sound in a
phone call is not checked. It would take the link down in every call, so U7 looks.

Android plays a tone of its own with this usage after a phone call, from 0.4 or
0.6 seconds after its end for about a second. So a voice that begins within 2
seconds after the end of a phone call counts only when it still plays after them.
Otherwise a `call.answer` in that second would get `busy`. Any other sound that an
app plays as the voice of a call takes the link down while it plays. A voice
message that a person holds to his ear may be one, which is inferred.

#### Without the dialer role

The companion gets calls because it holds the default dialer role, and one app holds
that role, as [The dialer role](calls.md#the-dialer-role) says. So while another app holds
it, Android hands the companion no call, and the companion reports none. That follows
from the role and was not tried. The companion also looks at the audio mode and at
what plays only while it holds the role. So the owner knows of no call and keeps the
link up, and a call that a person takes or dials by hand then has its audio on the
host for as long as it lasts.

A run of reconcile gives the role back to the companion. Runs are 300 seconds apart by
default. Whether the companion then sees a call that is already under way was not
tried.

### A link that does not come up

Each run of reconcile looks at the link after it gave back the write turn. When the
owner wants the link and it is not ready, the run waits up to 10 seconds for it.
A link that is still not ready gives the finding `NO_LINK`, and the first run that
finds it ready reports none. Runs are 300 seconds apart by default, so a fault is a
finding within about five minutes, also when nobody calls. The owner keeps no
memory of the fault. A run during a person's call wants no link and reports none.

A link that is ready shows that the radio, the bond and the hands-free handshake
work. It does not show that samples flow, because only the phone can open SCO. A
call shows that, and a link that [carried nothing](#a-link-that-carries-nothing) in
one starts afresh.

### What a person's call costs

SCO does not say whose audio it carries. The link is up when a person takes or
dials a call, so the start of that call may reach the host, and the holder of a call
beside it. The owner takes the link down as soon as the companion reports the call.

Until SCO closes, the audio of his call is on the host and not at the phone. The owner
gives what arrives to nobody and sends silence back. An adapter that holds a call at
that moment is the exception. It gets that audio, and what it plays goes back, until
the owner has the companion's report. So for each time in the table below, the person
at the phone and the other party do not hear each other. This follows from the owner's
code and from SCO being open, and nobody measured it at the phone.

These are measurements with Android 14 on the emulator. A real phone and a real radio
are not measured.

- **He answers.** SCO was open already, for the ring tone. It closed 0.28 to 0.32
  seconds after the tap, in 4 calls. Nearly all of that is the time until the
  companion reported the call. SCO closed at most 10 milliseconds after the report.
- **He dials.** The owner took the link down at most 7 milliseconds after the
  companion reported the call, and Android had not opened SCO yet, in 8 calls. The
  other party answered 2.2 seconds later. So nothing of these calls reached the host.

| When | How long | Why |
| --- | --- | --- |
| He picks up, or dials | Up to about 0.5 seconds | The companion reported a change within 0.2 seconds in the check `calls`, and SCO closed 0.05 to 0.28 seconds after the owner let go in the trials of the prototype |
| The same, while the companion sends files of messages | The time that the bytes on their way take. With a file of 16 MiB in the queue and a host that read 2 MiB a second, 2.9 MB came before the line on the emulator, in 1.4 seconds. With one queue the whole file came first, 22.1 MB | A line about a call passes the files that wait. The `piece` under way and what the sockets and adb hold are before it |
| USB falls silent without an error | 6 seconds more | The companion's link counts as down only then |
| The helper, BlueALSA or BlueZ hangs | Up to about 10 seconds | Their watchdogs need that long |
| The owner hangs | At most 10 seconds | The wish has to expire, or 64,000 unread bytes end the helper first |
| He uses an app whose call the companion does not see | As long as the call | Nothing tells the owner |
| He takes or dials a call while the companion is [not the default dialer](#without-the-dialer-role) | As long as the call, by the code. Not tried | Android hands the companion no call |

## The states of the link

The helper holds one state, and tells the owner each change.

| State | Meaning | Left when |
| --- | --- | --- |
| `starting` | Waits up to 10 seconds for BlueZ, then for a controller without a limit, then 10 seconds for the owner, then 10 for the owner's first wish and BlueALSA together. The controller is off from the first step on | All are there: `unbonded` or `down`. Otherwise the helper exits |
| `unbonded` | No phone is bonded, or more than one, and the controller is off | The owner asks for a pairing: `pairing` |
| `pairing` | The host is pairable for at most 120 seconds | BlueZ reports the bond of the confirmed phone: `down`. A refusal, an error, the time, or 30 seconds after a confirmation without a bond: `unbonded` |
| `down` | Bonded, and the controller is off. The owner wants no link | The owner wants it: `away`. The owner asks for a pairing: `pairing`. The bond is gone: `unbonded` |
| `away` | The controller is on, and the profile is not connected | BlueALSA has a PCM: `handshake`. [Nothing answers for 30 seconds or longer](#a-phone-that-is-away-and-a-link-that-is-stuck): `away` again, with a radio that was off |
| `handshake` | Connected, and the phone has not answered on the AT channel | The phone answers the first command, `AT+BRSF`. The helper reports `idle` or, if SCO already carries audio, `carrying`. The rest of the handshake is then under way. The same time is over: `away`, with a radio that was off |
| `idle` | Ready for a call | SCO starts: `carrying`. A call [heard nothing](#a-link-that-carries-nothing): `away`, with a radio that was off |
| `carrying` | SCO is open, and samples go both ways when the phone sends some | SCO stops: `idle`. The phone leaves: `away`. A call heard nothing: `away`, with a radio that was off |

The owner's wish for `down`, or its expiry, ends each of the last four, whatever
is under way.

- In `away` the helper connects at once and again 1 second after each failure, for as
  long as the owner wants the link. A phone that is out of reach has the link again by
  itself when it returns.
- BlueZ refuses a change of a setting with `Busy` while an earlier change of it is
  under way. One of these is its own, because it turns `Pairable` on when the helper
  registers its agent. The helper asks again for up to 10 seconds.
- BlueZ may answer that it is busy, and nothing else, for good. When it does so four
  times in a row, 3 seconds after the first one, the helper has
  [BlueZ started again](#a-bluez-that-is-stuck).
- An answer of `ConnectProfile` proves nothing. BlueZ also answers with success
  while an older attempt is still under way, so the helper waits for the PCM.
- It connects the profile by its UUID and not the device, so the phone picks no
  other profile.
- BlueALSA sends no signal when the phone answers on the AT channel. The helper
  reads the property `Features` of BlueALSA's `RFCOMM1` object until it is not empty,
  every 20 milliseconds in the first second and less often after it. The bus policy
  allows the reading.
- `idle` does not wait for the codec. BlueALSA asks for one when the AT channel
  has been quiet for 2.5 to 5 seconds. A phone that opens SCO sooner chooses it
  then, as Android does. The helper opens the pipes when the codec is known.
- Only the host opens the hands-free profile. The helper never marks the phone as
  trusted, so BlueZ asks its agent about each connection that the phone starts, and
  the agent refuses each one, also while the owner wants the link. In a pairing
  window the question does not even come up, because the kernel refuses an RFCOMM
  connection without encryption first.
- A phone that is let in can cost a call. BlueALSA keeps the first channel of a
  phone and refuses the next one. When the phone opened its channel just before the
  host did, BlueALSA kept the phone's and sent `AT+BRSF` there. Android 14 had gone
  over to the host's channel, which BlueZ then closed, so nobody answered. The link
  stayed in `handshake` in 2 of 83 links for which the phone was told to connect too.
  With the refusal it was `idle` in all of 163, also in the 91 in which the agent
  refused the phone. The host's next try, 1 second later, may be the one that works.
- BlueZ hung for about 40 seconds when the phone left while the link was wanted.
  Down and then up gave `idle` in 0.11 seconds.

The helper learns the rest from the bus signals of BlueZ and BlueALSA.

### A phone that is away, and a link that is stuck

The two look alike to the owner, and the helper treats them differently. What counts
is whether an attempt got an answer.

**A phone that is away.** An attempt to reach it fails. A controller gives up after
5.12 seconds, `ConnectProfile` returns the error, and the helper tries again 1 second
later. So a phone that is away is tried about every 6 seconds, the radio stays on, and
nothing restarts. The helper writes the reason once and not for each try. BlueZ writes
a line for each, and the module drops that line with `LogFilterPatterns=`.

A phone that is off or that reboots has no USB link either, so the owner does not
know its calls and wants the link down. A phone whose Bluetooth is off is away only
until the next run. That run reads no bonds, so the owner wants the link down, and it
turns Bluetooth on. This case is therefore left for a phone whose Bluetooth hangs
while USB is up, and for one whose Bluetooth is off until that run.

**A link that is stuck.** Nothing answers, not even with an error. A phone can connect
and then stay silent, in the handshake or before it. BlueALSA waits without a limit,
and nothing else ends the attempt while the owner wants the link. So one clock runs
over `away` and `handshake`:

- It runs while a `ConnectProfile` is under way, while BlueZ has the phone
  connected, and in the handshake.
- It stops when an attempt fails and the phone is not connected, and when the link is
  ready or no longer wanted. The 5 seconds of a failed attempt never run it out.
- After 30 seconds the helper turns the controller off and on and connects again. It
  tells the owner `away` with the reason. BlueZ and BlueALSA keep running.
- Each further time in a row takes twice as long, up to 300 seconds. So a phone that
  connects and stays silent for good costs one restart of the radio every 5 minutes.
- The row ends, and the next time takes 30 seconds again, when the link is ready, when
  the owner does not want it, and when the phone has been away for 30 seconds. A phone
  that was stuck and then out of reach for an hour therefore does not wait 300 seconds
  when it is stuck once more.
- The phone has been away for 30 seconds when attempts have failed for that long, one
  after the other, since the first of them began. Each of them failed with an answer
  within 30 seconds while BlueZ did not have the phone connected. One failed attempt
  does not end the row. A phone may miss the first attempt after the radio came back
  and be stuck again at the second, and a row that ended there would turn the radio
  off every 35 seconds for as long as the phone stays stuck. A phone that misses each
  first attempt was not tried. The tests have a fake radio that does.
- The 30 seconds begin again after an attempt that the phone answered, after one that
  failed while BlueZ had the phone connected, after the answer that BlueZ is busy,
  which says nothing of the phone, and after a failure that comes after 30 seconds or
  more. Such a failure shows that the short limit would have run out on that attempt,
  as with the controller that never reports the failed attempt in the table below.
  They begin again with each fresh start too.

30 seconds are far more than a phone needs. The longest of 239 handshakes with the
emulator took 0.7 seconds.

| What was tried | With | What happened |
| --- | --- | --- |
| A phone that answers after 20 seconds in the handshake | The fake phone | Its connection stayed, and the link was ready |
| One that never answers in the handshake | The fake phone | Let go after 30.1 to 30.3 seconds. When it heard again, the link was ready at most 0.6 seconds later |
| The same for 100 seconds | The fake phone | 3 tries and 10 lines in the journal |
| One that connects and opens no channel | The fake phone | Let go after 30.1 to 30.3 seconds, and ready at most 0.6 seconds later |
| A phone that is away for 2 minutes | The emulated controller, which reports a failed attempt as a real one does | 20 tries, no change of the radio, and 3 lines |
| The same for 20 minutes | The same controller | The radio stayed on, and nothing restarted. The helper wrote 1 line, and the helper, BlueALSA and BlueZ used 2.7 seconds of CPU time together. The link was ready 7 seconds after the phone returned |
| The same with a controller that never reports the failed attempt | The emulated controller without that patch | The radio went off and on once, after 30 seconds. The next wait was 60 seconds, and BlueZ reported a timeout after about 40, so each further attempt counted as failed. 2 lines, 2.1 seconds of CPU time, and ready 6 seconds after the phone returned |
| A user of the host who holds the phone's channel for commands while the owner wants the link | The fake phone, and a user with no privilege | Let go after 30, 60, 120 and 240 seconds. BlueZ had the phone connected and answered each attempt with `br-connection-create-socket`, and nothing restarted |
| A phone that opens no SCO for a call | The fake phone | The owner ended the call after 10.1 seconds, and the radio went off in the same 0.1 seconds. The link was ready again 0.4 seconds later. A second such call 11 seconds after that left the radio on, and the call after it had its audio |

The clock does not follow the 10 seconds of an answer. An answer that waits for a
stuck link fails, and the next one may find a link that works.

### A link that carries nothing

A link that is ready can still carry nothing. Only the phone opens SCO, and it may
open none for a call, or send no samples over it. The helper cannot tell such a link
from one between calls. The owner can, because a call that it gave to an adapter has
no audio.

- The owner ends the call after 10 seconds without a chunk and tells the helper
  `{"carried": "nothing"}`.
- The helper turns the controller off and on and connects again, as for a link that
  is stuck, and tells the owner `away` with the reason. BlueZ and BlueALSA keep
  running. It does so only for a link that is `idle` or `carrying`. In `away` and
  `handshake` the clock of a stuck link runs already.
- The first time is at once. It counts as one time in the row of the stuck link, so
  the limit doubles in the same way. A further call that heard nothing turns the
  radio off again only when the last time is at least the limit ago, which is 60
  seconds after the first time, then 120, 240, and 300. Sooner than that the radio
  stays on, and the helper writes a line.
- The row ends when the phone sends samples, when the owner does not want the link,
  and when the phone has been away for 30 seconds, as for a link that is stuck. A link
  that is ready again does not end it, because a ready link is what carried nothing.

So a phone that never carries audio costs 4 restarts of the radio in the first 8
minutes of such calls, and at most one every 5 minutes after that, however many calls
come. With a fake radio and a call every 10.2 seconds, the radio went off at the first
call and 61, 184, 428 and 734 seconds after it. That limit holds for a phone that is
in reach again within 30 seconds of each restart. A fake radio that stayed out of
reach for longer after each restart had its radio turned off for each call that heard
nothing, and every 62 to 66 seconds in a stuck handshake, and no real phone was tried.
Before the link stayed up, the radio went off after each call, and each call got a new
link.

### Samples

`org.bluealsa.PCM1.Open` returns the end of a pipe and a control socket for each
direction.

The owner holds the audio that has not left. The helper writes one chunk for each
chunk that it reads. It drops a chunk that would make more than 100 milliseconds
wait in the pipe, and counts it, so little waits behind the owner and `clear` of an
adapter needs no call to BlueALSA. When the owner sent silence in place of a tone, the
last sound arrived at the phone at most 31 milliseconds later. The helper opens
the pipes anew for each call, so no sample of one call reaches the next.

The helper gathers 20 milliseconds of samples before it sends a chunk, because
BlueALSA hands out 7.5 milliseconds at a time with mSBC. In a call of 60 seconds
it used 1.3 to 2.8 seconds of CPU time.

## Between the owner and the helper

Both speak the frames of [The audio of a call](calls.md#the-audio-of-a-call) on
`/run/puppetroid/audio.sock`. `start`, `audio` and `stop` stay as they are. One
kind is new, `tell`, byte 6, with a JSON object of at most 1024 bytes. An unknown
key or a value of the wrong type ends the connection.

| Direction | `tell` | Meaning |
| --- | --- | --- |
| Helper to owner | `{"state": "idle", "why": null}` | The link's state |
| Helper to owner | `{"host": "<address>", "phone": "<address>"}` | The controller's address, and the bonded phone's or null. The owner writes neither anywhere |
| Helper to owner | `{"removed": "stranger"}` | BlueZ removed a new bond that the owner did not confirm |
| Helper to owner | `{"passkey": "123456"}` | BlueZ asks whether this passkey is right |
| Owner to helper | `{"link": "up"}` or `{"link": "down"}` | The state that the owner wants. The owner sends it first on each connection, so the helper needs no memory. It is down until the first one comes, and again 10 seconds after the last `up` |
| Owner to helper | `{"pair": 120}` | Remove the old bond and open a window of that many seconds |
| Owner to helper | `{"pair": "cancel"}` | Close the pairing window and refuse any pending question |
| Owner to helper | `{"confirm": "123456"}` or `{"refuse": "123456"}` | The answer to the question about this passkey. It changes nothing when BlueZ asks about another one or about none |
| Owner to helper | `{"carried": "nothing"}` | The owner ended a call because the link brought no audio for 10 seconds. The helper [starts the link afresh](#a-link-that-carries-nothing), or leaves it when it did so less than the limit ago. It changes nothing while the link is not `idle` or `carrying` |

The owner takes one helper. A second connection of the same user is closed, as
today.

## The bond

The owner converges the bond in a reconcile run, because it reads and writes the
phone. Each run of a device with an audio link reads:

- `settings get global bluetooth_on`.
- The lines after `Bonded devices:` in `dumpsys bluetooth_manager`. A name may
  carry U+200E marks, so the owner compares addresses. One UI puts `(Connected)`
  before the address of a device that is connected, and the emulator does not.
- The controller's address and the bonded phone, from the helper.
- `settings get secure bluetooth_address`, the phone's own address. It worked on
  the emulator and was not tried on the phone.

| Found | Action or finding |
| --- | --- |
| Bluetooth is off | Action: `cmd bluetooth_manager enable`. The next run reads the bonds |
| The bonds of either side, or the phone's own address, could not be read | Finding `COMMAND_FAILED`. The owner starts no pairing and removes no bond. It wants no link while it does not know both sides. The phone's side needs a new run, and the host's side is known again as soon as the helper reports it |
| Both sides were read, and the phone and the host are not bonded to each other | The owner [pairs the phone](#pairing). A missing bond that the run leaves in place gives `DIFFERS` on `audioLink.bond` |
| The host is bonded to a device that is not this phone | The owner wants no link. The pairing removes that bond |
| The phone is bonded to another device | Finding `OTHER_BOND`, with the count. The owner removes nothing, because the bond may be a person's |
| The host's profile policy allows PBAP or MAP | Finding `ACCESS` on `audioLink.access` |
| The owner cannot read the host's profile policies | Finding `COMMAND_FAILED` on `audioLink.access` |
| No helper is connected, or the link [did not come up](#a-link-that-does-not-come-up) | Finding `NO_LINK` |

The bonds could not be read when no helper is connected, when the output has no
line `Bonded devices:`, or when a line below it holds no address. Android prints
no such line while Bluetooth is off. The phone's own address could not be read when
the setting is empty, `null`, or `02:00:00:00:00:00`, which Android's API gives in
place of an address that it hides.

A host without a controller counts as one that could not be read. The helper waits
without one and does not connect to the owner. BlueZ drops the devices of a
controller that went away, so the helper asks BlueZ for the controller before it
reports that a bond is gone.

The host offers only the hands-free service. It has no service for contacts or
messages. When the phone lists the host as bonded, the owner checks the host's
profile policies in `Metadata:` in the same `dumpsys bluetooth_manager` output.
Neither access finding changes the bond or the audio route.

The owner reports `ACCESS` for `PBAP=100` or `MAP=100` in a row that identifies
the host. These values allow connections for contacts or messages. An explicit
grant takes precedence even if another policy is missing or conflicts.

A single row that identifies the host and lists both profiles once with
values of `0` or `-1` gives no access finding. Android uses `0` for a
forbidden connection and `-1` for an unknown policy. The Android 14 emulator
reports `PBAP=-1` and `MAP=-1` after pairing.

Otherwise the owner reports `COMMAND_FAILED`. This includes missing or
unreadable policies and ambiguous addresses. Android 14 masks all but the
last two bytes of each address. If those bytes match two bonds, the owner
cannot identify the host from that row.

A clean run does not confirm that sharing is off. Android 14 stores the
contact and message permissions separately from the connection policies.
The owner does not read those permissions. U7 checks the sharing switches
on the phone after pairing and compares them with the policies in `dumpsys`.

### Pairing

Pairing is the last action of a run and stays in the run's write turn. It drives
the screen, so it runs after the others are applied, with the uiautomator server
that a lease uses, and stops the server before the turn ends.

A phone that lost its bond may do so while the link is up. The run that finds the
bond gone wants the link down and waits up to 10 seconds until the helper says that
it is, so the same run can pair.

The owner needs the helper's report, a readable list of bonds on the phone,
and an empty call list from the companion. If any is missing, a call is in
progress, or this run just enabled Bluetooth, the next run checks again.
Scheduled runs are 300 seconds apart by default. `puppetroid apply` asks for
a run now. The phone must be unlocked.

1. The owner sends `{"pair": 120}`. The helper turns the controller on, because
   BlueZ removes no bond while it is off, and removes the host's old bond. It sets
   `PairableTimeout` and `DiscoverableTimeout` to 120, and makes the host pairable
   and discoverable.
2. The owner opens `android.settings.BLUETOOTH_SETTINGS`, and the page for a new
   device where the build has one. It taps the one row whose whole text is the
   host's radio name. Two such rows are an unknown screen.
3. The phone shows a dialog and BlueZ asks the helper with its own six digits.
   If only the host lost its bond, the first tap can make Android drop its old
   bond. The old list can then show an error or a disabled row. Once the
   phone reports that the bond is gone, the owner opens Bluetooth settings
   again for a fresh scan in the same 120-second window. It selects the host
   at most once more. If the helper already has a passkey, the owner skips
   that tap. If the old bond returns, the pairing fails. The owner never taps an
   error dialog.
4. The owner reads the dialog. The passkey is a node of its own, with AOSP's ID
   `com.android.settings:id/pairing_subhead`, and its whole text is six digits.
   The title is the build's sentence with exactly the host's radio name in it.
   Each part that the owner reads or taps belongs to `com.android.settings`.
5. The owner reads the dialog again. Both reads must show the helper's six
   digits, the same buttons in the same places, and contact sharing off.
   The owner then sends `confirm` with those digits and taps the confirmation
   button. Otherwise it sends `refuse`. It taps cancel only if it recognizes
   the dialog and the cancel button on the second read.
6. The helper closes the window in either case. A confirmed phone has 30 seconds
   to finish the bond.
7. The owner presses home, stops the server, and reads the bonds again.
   When both ends report the expected bond, the owner wants the link.

If the helper leaves, the phone disconnects, the config changes, or a call
arrives during pairing, the owner stops. It closes the window even if BlueZ
has yet to ask a question. A new helper gets no answer to an old question.

- **A radio name is a text that a stranger picks.** One with the passkey in his
  name asked the host, and paired with the phone without a passkey. A dialog of
  that kind has no node for a passkey. The owner that looked for six digits
  anywhere bonded him. A dialog without the node is an unknown screen, so this
  owner refuses him.
- **Only the phone that was confirmed counts.** A stranger can hide that his
  device knows passkeys, open the hands-free channel, and get a bond that BlueZ
  asks nobody about. The helper removes each bond that appears for any other
  device than the confirmed one at once, and never connects to it. A helper that
  dies before the removal leaves the bond to the next one, which does not know who
  was confirmed. So the owner wants no link while the bonded address is not the
  phone's own.
- **An answer counts for the passkey that it names.** The helper drops any other
  answer. A person in range who asks after the phone gave up therefore gets no
  answer that was meant for the phone.
- **A window serves one question.** The helper refuses each further one, one
  outside a window, and one without a passkey. BlueZ's `Cancel` ends the question
  and closes the window, and closing a window refuses the open question. BlueZ
  otherwise refuses the next pairing as busy.
- **A bond counts when BlueZ sets `Bonded`**, and not when the pairing succeeds. A
  host that is not pairable can pair well and keep no bond.
- **BlueZ closes the window** when the helper dies and does not come back. It ends
  the pairing as soon as it has no agent, by its source, and the discovery by its
  timer. BlueZ makes the host pairable for a new agent, so the controller is off
  before a helper registers one. The helper turns the controller off at its start
  and when it stops, and that ends the discovery too.
- **The buttons are found by ID**, `android:id/button1` and `android:id/button2`,
  with the package of the ID, because AOSP's page for a bonded device has a button
  `button1` that forgets it. The owner recognizes the AOSP Android 14 Settings
  pages in English and Korean. One UI is unverified. A different page, or two
  buttons where the owner expects one, is an unknown screen, and the owner taps
  nothing on it. A slow phone shows a page before all of it is drawn, so the owner
  reads an unknown screen again for up to 10 seconds. Then it gives `UNKNOWN_SCREEN`
  with the expected page.
- **A failed pairing is tried again** at the next run, at most three times in a
  row. The second tap for an old bond of the phone is part of the same try. After
  that the item is held like any other [revert](reconcile.md#reverts), so the phone's
  screen does not open its settings every five minutes.
- **A locked screen** gives the finding `LOCKED`. The owner knows no PIN.

## When a part dies or hangs

A held call that lost its audio ends, as
[The audio of a call](calls.md#the-audio-of-a-call) says: at once when the link drops, and
after 10 seconds when it stays up and brings nothing. The table says how the link
is there for the next answer.

| What happens | Who notices | What follows |
| --- | --- | --- |
| The phone leaves, or its Bluetooth goes off | BlueALSA removes the PCMs, and the helper sends `stop` | `away`, and the owner ends the call. The helper tries again 1 second after each failed attempt, which is about every 6 seconds for a phone that does not answer, until the phone is back |
| The phone opens no SCO for a call, or stops sending samples while SCO stays open | The owner, after 10 seconds without a chunk | The owner ends the call and tells the helper. The controller goes off and on, [at most once within the limit](#a-link-that-carries-nothing), and the helper connects again |
| The phone stops answering in the handshake | The helper, after [30 seconds or longer](#a-phone-that-is-away-and-a-link-that-is-stuck). BlueALSA waits on | The controller goes off and on, and the helper connects again |
| Both sides open the connection for RFCOMM at the same moment, and the host's kernel does not answer the phone's | The helper, after the same time. `ConnectProfile` waits on in `away`. Seen in 1 of 246 links for which the phone was told to connect too, below BlueZ, and not explained. The check `audio-link-waits` makes the same wait with a phone that connects and opens no channel | As above |
| The phone forgets the bond | The next run, which reads the phone's list | The owner pairs again |
| The helper dies | systemd, and the owner by the closed socket | BlueALSA is bound to the helper and stops too, which closes SCO. Both start again |
| The helper hangs | The owner after 10 seconds, and systemd's watchdog after 10 | As above |
| The owner hangs | The helper, 10 seconds after the last `up` | The helper goes down and stays connected. It comes up again when the owner goes on. In a call, 64,000 bytes that the owner did not read end the helper first, and it starts again |
| BlueALSA dies | The helper, by `NameOwnerChanged` | The helper exits, and both start again |
| BlueALSA takes no more samples | The helper, when it could write nothing for 3 seconds. The other party hears nothing, and the owner still gets audio | The helper exits. The call ended after 3.2 seconds, and the link was back after 6.8 |
| BlueALSA or BlueZ hangs | The helper. It asks each for a property every 3 seconds and exits after 5 seconds without an answer | As above. BlueZ knows systemd's watchdog. Its unit leaves `WatchdogSec=` and `Restart=` off, and the module sets both |
| BlueZ is stuck, and answers only that it is busy | The helper, after 3 seconds | BlueZ and the helper start again. The link was up 4.1 seconds after the owner wanted it. See [below](#a-bluez-that-is-stuck) |
| The controller goes away | The helper, by the signal of BlueZ | The helper exits. The next one waits for a controller. After 10 seconds it lets BlueALSA start and waits on. When a controller comes then, it exits once more, because BlueALSA takes no controller that came after its own start |
| BlueZ dies or restarts | The helper, by `NameOwnerChanged` | The helper exits. The bond is on disk |
| The owner restarts | The helper, by the closed socket | The helper exits and connects again |

Apart from a [link that is stuck on its way up](#a-phone-that-is-away-and-a-link-that-is-stuck)
and one that [carried nothing](#a-link-that-carries-nothing), the helper repairs
nothing in place. It exits, and the next one starts from what BlueZ and the owner
say.

After each of these the link comes back by itself. In the check `audio-link-faults` it
was there again 0.5 to 1.4 seconds after the phone left or a part was killed, and 6.4
to 10.7 seconds after a part hung. With Android 14 on the emulator, once each:

| What happened | The link was ready after |
| --- | --- |
| The helper, BlueALSA or BlueZ restarted | 3 seconds |
| The owner restarted | 5 seconds |
| The phone's Bluetooth went off. The next run turned it on, and the one after read the bonds. The check runs every 15 seconds | 23 seconds |
| The phone alone lost its bond. The owner paired it again | 21 seconds |
| The phone rebooted. The host's radio was off until USB was back | 40 and 56 seconds, in two trials |

A link without a call stayed up for 11 minutes in the emulator, in two trials. Android
did not drop it, nothing was logged, and the helper, BlueALSA and BlueZ used 1 second of
CPU time together. An adapter's answer after it took 0.4 and 0.02 seconds. A real phone
may do otherwise.

**The controller goes off with the helper.** BlueALSA keeps the only AT channel of
the phone busy. Once it is gone and the controller is still on, any local user can
open that channel and dial. He still can for the moment until the controller is
off, as [Who can reach the link](#who-can-reach-the-link) says. A built helper
that waited for its owner with the controller on let one do so. The helper
therefore turns the controller off before it waits for the owner, and an
`ExecStopPost=` of its unit does so after each end of the helper, a `SIGKILL`
among them. When systemd stops both units, BlueALSA goes first, and the controller
was off 0.07 seconds later. A BlueZ that hangs or died cannot turn it off for the
helper. BlueZ's own unit therefore turns it off too when it stops, with an
`ExecStopPost=` that runs `hciconfig <controller> down` for each controller that is
there. A controller is not always `hci0`. Without that the radio was on after a
hung BlueZ came back.

BlueALSA has `BindsTo=` on the helper and not the other way round, because
`Restart=` starts no unit again that `BindsTo=` stopped.

### A BlueZ that is stuck

BlueZ searches the services of a phone after a pairing. When the radio goes off
before the phone answered, BlueZ may try once more, fail at once, and forget to end
the search. It then answers `br-connection-busy` to each `ConnectProfile`, also after
the radio was off and on. This is BlueZ 5.87, and the code on its main branch is the
same.

- The module sets `ReverseServiceDiscovery = false`, so BlueZ starts no search
  because a phone paired or connected. The search of a `ConnectProfile` stays, and a
  wish that the owner takes back can cut it.
- The module sets `RefreshDiscovery = false` too. Without it, BlueZ searches the
  phone again each time the link came up, and a person's call may take the link down
  at that moment. A radio that went off while BlueZ opened the channel of this search left
  it stuck in 31 of 176 tries, with a fake phone that closes the channel after each
  answer and opens the next one 0.1 seconds late, and in none of 370 with the
  option. A fake phone that keeps the channel open never left it stuck.
- A deployment that changes the config or the unit of BlueZ restarts it, because it
  reads its config only when it starts. A call that is on then loses its audio.
- A helper that hears only `busy` for 3 seconds exits with the status 75. An
  `ExecStopPost=+` step of its unit restarts `bluetooth.service` for this status and
  no other. The helper needs no right for it, and it could cause no more than such
  restarts by lying.
- Nothing else counts. A phone out of reach gives `br-connection-page-timeout`, and
  any other answer starts the count again. A `ConnectProfile` that brings no answer
  at all counts for the [clock of a stuck link](#a-phone-that-is-away-and-a-link-that-is-stuck)
  and not here. The radio goes off between two wishes, which ends an attempt that is
  under way.

The check `audio-link-faults` brings BlueZ into this state with a phone that answers
late, once by a wish and once by the phone, and the link was up after 4.1 seconds.
That timing assumes immediate `busy` replies. In a separate VM trial after
20 quick changes of the request, a `ConnectProfile` stayed without an answer, and
the link took about 24 seconds to come up after the phone returned.
An answer that waits 10 seconds gives up first and leaves the phone ringing. One
that waits when the helper exits is answered through the next helper, if the link
is up in time.

## Who can reach the link

The module sets the bus policy. The last matching rule wins, and the build checks
that this file is read after the one that BlueZ ships.

This is what each user may call:

| User | `org.bluez` | `org.bluealsa` |
| --- | --- | --- |
| Everybody | Nothing | Nothing |
| root | Everything | `org.bluez.Profile1` only. BlueZ runs as root and hands the AT channel to BlueALSA with it |
| `puppetroid-bluealsa` | Everything. It registers the profile | Owns the name |
| `puppetroid-audio` | `Adapter1`, `Device1`, `AgentManager1`, `Properties`, `ObjectManager` | `PCM1`, `Properties`, `ObjectManager` |

The same policy hides the signals: root and `puppetroid-bluealsa` hear those of
BlueZ, `puppetroid-audio` hears those of both, and nobody else hears any.
dbus-broker and the classic daemon both honour it.

The policy that BlueALSA ships lets the group `audio` call it, so the module takes
only the program from that package.

Both units take the sandbox of [`sandbox.nix`](../../nix/modules/sandbox.nix), with
no capability. BlueALSA gets the address family `AF_BLUETOOTH` beside `AF_UNIX`,
and a state directory. Without `CAP_NET_RAW` it cannot read or set the SCO
routing of a Broadcom chip, which it tries at the start. It logs the error and
goes on, by its source. The host's device tree sets the routing, so nothing is
lost. The VM's controller is no Broadcom chip, so the first run on the host
checks it, also after the controller was off and on again.

Neither unit writes a core dump, because it could hold the samples of a call. BlueZ's
unit writes none either, because it could hold the key of the bond.
BlueALSA crashed once in a quick change of the wish. The journal still says that it
did.

**A local user can place calls through the phone.** So can a service on the host
that may open Bluetooth sockets. The phone trusts the host as one device and knows
nothing of its users. The kernel gives any user such a socket and needs no key from
him. A user with no privilege who tried again and again got this:

| Moment | How long it lasts | Opens an RFCOMM socket to the phone and dials |
| --- | --- | --- |
| The link is down | A person's call, a phone that is off or without USB, a missing bond | `No route to host` |
| The link comes up, until BlueALSA has the AT channel | A moment after each of these: a start of the host, the owner, the helper, BlueZ or BlueALSA, a person's call, a return of USB, a return of the phone into reach, and a fresh start of the link. Longer when he keeps the channel, as below | He dialed, in each of 18 starts |
| The link is ready, or carries a call | The rest of the time, day and night | `Device or resource busy` |
| The owner takes the link down | A moment | He did not dial, in 13 tries |
| The helper, BlueALSA or the owner ends while the link is up, until the controller is off | A moment | He dialed, in each of 47 tries |

His tries also delayed the next `idle`, which came after up to 4.7 seconds. He
cannot turn the controller on.

**He can keep the channel once he has it.** A user who opens the channel when the link
comes up and does not close it keeps BlueALSA out. BlueZ has the phone connected then
and answers each `ConnectProfile` with `br-connection-create-socket`. While the owner
wants the link, only the
[clock of a stuck link](#a-phone-that-is-away-and-a-link-that-is-stuck) takes the
channel from him. In a trial with the fake phone, a user with no privilege who tried
in a loop held the channel for 30 seconds, until the helper turned the radio off. He
had it again within 0.1 seconds each time and held it for 60, 120 and 240 seconds
more. From then on the limit is 300 seconds, which the trial did not reach. The link
was never ready in those 500 seconds, and it was ready within 2 seconds after he
stopped. By the code, `call.answer` fails with `no_audio_link` after 10 seconds in
such a time, and a run of reconcile reports `NO_LINK`. A dial over a channel that he
keeps was not tried again, and the table above has it for the moment that he wins.

Before the link stayed up, he could keep the channel for 10 seconds at most. The owner
wanted the link for one answer or one test, and took it down when the link was not
ready after 10 seconds.

The radio of the host is now on day and night, and the phone is connected. Before
the link stayed up, both held only for a call or a test. So the exposure grew in
these places:

- **He can try at any time.** He no longer has to wait for a call to find the radio
  on. While USB is up and the phone's Bluetooth does not answer, the host's radio stays
  on and tries to reach it, and he may be faster than BlueALSA when the phone answers
  again.
- **A channel below the one that BlueALSA holds is open for as long as the link is
  up.** He may open an L2CAP socket to PSM 3, which carries RFCOMM, and speak RFCOMM
  over it himself. The socket connected. A dial over it was not tried. Count it as
  open.
- **SCO and the phone's other services are in reach for as long as the link is up.**
  SCO carries the audio of a call. The phone's services for contacts and messages are
  the phone's to grant or refuse to the host's bond, and the owner
  [reads that setting only in part](#the-bond). The filter of the module's units is by
  address family, and the module sets nothing that looks at the kind, the channel or
  the PSM of another user's Bluetooth socket. No socket to SCO or to one of these
  services was tried. Count them as open.

This was accepted for a phone that serves adapters only. On a host with other users or
other people's code the operator has to [close it himself](#closing-it-on-the-host),
and the settings that were tried there did not close a NixOS host.

What is closed without the operator:

- The bus policy lets no other user call BlueZ or BlueALSA.
- The sandbox of an adapter's unit gives it no Bluetooth socket.
- The kernel gives no Bluetooth socket outside the first network namespace, by
  `bt_sock_create` in `net/bluetooth/af_bluetooth.c`. A unit with
  `PrivateNetwork=yes`, a container with a network of its own, and a Nix build
  without a fixed output get none. The check `audio-link` tries the first.

### Closing it on the host

puppetroid does not close this, because it does not own the sessions and the other
services of the host. The module applies none of the settings below to the host, and
no check of this repository runs with them. [The trust boundary](boundary.md) lists it.

**The units that the module makes for adapters cannot.** The sandbox denies them the
address family, and `socket()` fails. An adapter whose own module defines its
service has to set the same sandbox there. `io_uring` is in `@system-service` and
opens sockets that this filter does not see. systemd's manual says so. In the VM a
unit with the sandbox of that time dialed that way. The sandbox now has
`~io_uring_setup:EPERM` in `SystemCallFilter=`, and the check shows that a unit gets
no Bluetooth socket. Without `:EPERM` systemd kills a program that only looks
whether the host has `io_uring`.

**On a host with other users, or with services that run other people's code, the
operator should close it**, with two settings:

- `RestrictAddressFamilies=~AF_BLUETOOTH` on each unit that runs their code. A
  process hands the filter on to its children.
- `kernel.io_uring_disabled=2` as a sysctl, which turns `io_uring` off for the whole
  host. `SystemCallFilter=~io_uring_setup:EPERM` on the same units does it for them
  alone, and was tried on the unit above only.

| Unit | Covers | Does not cover |
| --- | --- | --- |
| `sshd.service`, or `sshd@.service` where each connection starts one, which was not tried | A login over SSH and all that it starts. systemd moves the login to a scope of its own, and the filter stays | A service of the user, which `systemd-run --user` also starts. The user's manager is no child of the login |
| `user@.service` | The user's manager and each of his services | The login |
| `nix-daemon.service` | The builds that a user starts. With the rows above closed, a user still dialed from a derivation with a fixed output. The setting on this unit was not tried | |
| `getty@.service`, cron, a CI runner, and each other service of that kind | Itself and what it starts, a login at the console among it. Read, not tried | |

With the first two units and the sysctl, neither a login over SSH nor a user
service got a Bluetooth socket. Neither had `NoNewPrivs`, which would stop `sudo`.
A session and a user's manager that run already keep what they had until they
start again. On x86-64 a 32-bit program gets past the filter, by the manual, and
`SystemCallArchitectures=native` on the same units stops it.

**These settings did not close the NixOS host.** With the first two units and the
sysctl set, a user still dialed from the build of a derivation with a fixed output,
which the Nix daemon starts for him. The same setting on `nix-daemon.service` was not
tried, and the last row of the table is read and not tried. So the settings narrow who
reaches the phone. Count a host with other users as open until each service that runs
their code was tried with them.

## What the audit holds

| Record | Written when | Holds |
| --- | --- | --- |
| `audio_link` | The helper connects or closes, the owner changes its wish, the link is ready or lost | `event`, and `why`. `up` has none, because the owner wants the link whenever nothing speaks against it. For `down` it is `person`, `unknown calls`, `no bond`, or `config changed`. For `ready` and `lost` it is the helper's reason, or the state of the link |
| `audio_link` with `event` `audio` | SCO starts and stops | `why`, which is `start` or `stop`, the rate, the ID of the call or null, and the milliseconds and the bytes each way, which are 0 at the start |
| `pairing` | A pairing starts and ends | `outcome`: `started`, `bonded`, `passkeys differ`, `refused`, `unknown screen`, `timeout`, or `failed`. The owner records `stranger removed` each time the helper reports such a removal |

- No record, log line or `status.json` holds a passkey, a Bluetooth address, or
  audio. The adb commands of a run are recorded already, and the owner cuts the
  output of `dumpsys bluetooth_manager` before it reaches an error text.
- SCO is the second observation of a call. An `audio` event without a call, and a
  held call without audio, are the two ways in which it can disagree with the
  companion. Android opens SCO for its ring tone too, so an `audio` event comes
  before the answer of nearly every call. The owner answers it with silence and gives
  it to nobody. Android 14 also opened SCO for 22 milliseconds without a call, 2.8
  seconds after the link was ready, when BlueALSA asked it for a codec.
- BlueALSA hands out the ring signal and the caller's number only over `RFCOMM1`,
  which also sends commands, so the owner does not take them.

## What moves out of dots

| From dots | To |
| --- | --- |
| BlueZ on, not powered at boot, every plugin excluded, no pairing by default | The module |
| BlueZ without Low Energy. With it, Android makes keys for Low Energy right after a pairing, over the same connection. When the radio goes off meanwhile, Android drops the whole bond, and only the host keeps one | The module |
| The bus policy for `org.bluez` and the check of its order | The module, as the table above |
| BlueALSA with mSBC, and its unit | The module, with a user of its own in place of root, and no `CAP_NET_RAW` |
| The policy that lets root call all of `org.bluealsa` | Nowhere. The owner's journal has each state of the link, and the audit has when it was ready or lost |
| The device tree overlay that sends SCO to the host, and its check | Stays in dots. It belongs to that board |

## What the prototype showed

The [prototype README](https://github.com/mulatta/puppetroid/blob/4131a49301ee33d140879a4fc44565d8c4e00b53/prototype/audio-link/README.md)
records the commands and each trial. The `audio-link` checks now run the
helper against a simulated phone. The `audio-bond` check runs the owner,
helper and companion with the Android 14 emulator.

A program that speaks the audio gateway role over virtual controllers shows the
audio both ways, each part that dies or hangs, strangers, and local users. Android
14 on the emulator, in the same simulated radio space as the host, shows the
pairing dialog, the route of each call, calls of apps, and the time that an answer
waits. The emulator does not give a steady stream of samples. Two runs of
`audio-bond` counted 0 and 320 bytes in each direction during the adapter's
call. The check verifies the route. U7 checks what a caller hears.

Neither can show the timing of a real chip, One UI's screens, or drops on the air.

## The models

Two small models hold the rules, and the flake check `spec` runs both with TLC
over all of their states.

[`spec/audio_link.qnt`](../../spec/audio_link.qnt) has two calls, which adapters answer
and which persons answer and dial, the link between calls, the answer that waits for
a link that is down, the run that looks at the link, calls of apps, and an owner
that notices each change late or not at all. A call may stay on hold for good, with
chunks that go on and an audio mode that still is the app's. The helper and its
stack die and hang, the link drops, the phone connects and stays silent, the bond is
lost, USB is lost, a run cannot read the phone, and the owner hangs and restarts. At
most three of these happen in one run, which gives 28386 states. The phone may open
the hands-free profile before the host does. The host refuses it, so in the designed
model this step changes nothing. It changes something only in the test that leaves
the rule out.

| Property | Meaning |
| --- | --- |
| `theLinkIsUpUnlessAPersonCalls` | The link comes up whenever the owner has the bond and the calls and no person has a call, with or without a call of an adapter. A phone that stays silent does not keep it down |
| `theLinkComesUpOnlyWhenWanted` | The link never comes up while the last wish that the helper heard is down. It says nothing of a call that a person begins before the owner has taken its wish back. The link can still come up in that call, and `aPersonGetsTheCall` is the property for it |
| `noAnswerWithoutTheLink` | The phone gets an answer only while the link is up |
| `aHeldCallOutlivesAPersonsCall` | The owner ends no held call while a person has one |
| `noPairingStartsInACall` | No pairing starts while a call is known |
| `noAnswerIsRefusedInHaste` | An answer that waits while the helper starts, or after a run that could not read the phone, is not refused before its time is up |
| `aPersonGetsTheCall` | When a person's call has its audio on the host, the audio goes back to the phone, also when the owner hangs |
| `anAnsweredCallHasAudioOrEnds` | A call that an adapter answered has audio, waits for a person's call to end, or ends |
| `theHostIsReadyAgain` | After each fault the link can come up again |
| `aFaultIsFound` | A fault that lasts becomes a finding, also when nobody calls |

[`spec/pairing.qnt`](../../spec/pairing.qnt) has the window, the phone, which may
hold an old bond, and a stranger. He asks before the phone, after it, or between
the two sides, he may carry the passkey in his name, and he may get a bond that
nobody was asked about. The phone gives up, and the owner's answer arrives late.
The host and the phone each keep the bond, and either can lose it alone. A bond
that only the host keeps counts as missing, so the owner pairs again. It has 6406
states.

| Property | Meaning |
| --- | --- |
| `noStrangerGetsTheLink` | The link is used with the phone only |
| `noStrangerStaysBonded` | The bond of a stranger is removed |
| `theWindowCloses` | An open window closes, whatever dies or hangs |
| `aMissingBondIsMade` | A bond that either side lacks is made in the end |

The two test files show a trace for each rule left out, and the check runs these
traces. It runs TLC on the designed models only, so it does not show that TLC finds a
broken property when a rule is left out. The expiry of the wish replaces none of these
rules. An owner that lives and has lost USB repeats its wish, so it has to want no link
as soon as it does not know the calls. The properties that promise that something
happens rest on these assumptions:

- Every process goes on, except for `aPersonGetsTheCall`, which needs nothing of
  the owner. The helper does what the owner wants and counts the age of the wish,
  systemd starts what died and kills what hangs, and BlueZ's timers run while
  BlueZ answers.
- USB comes back.
- Again and again there is a moment without a call. The owner pairs only then, and a
  run finds no fault of the link during a person's call.
- A pairing that is tried again and again is finished once before its window
  closes. This one is the strongest. A screen that the owner does not know breaks
  it, and then the finding is all that the operator gets.

These are built into the models:

- Faults stop at some point. A phone whose link drops again and again has no link.
- 10 seconds are enough for the link to come up when nothing is broken. The models
  have no times, so the time of an answer is up only while the host is broken or the
  phone is silent. The owner refuses an answer before that only without USB, without
  a bond that it read, or when the call is no longer the adapter's to take.
- A silent phone stands for each way in which a link gets stuck on its way up. The
  helper lets go of it at some point, which stands for the clock of 30 to 300 seconds.
- The phone is always in reach. The helper can connect whenever the owner wants the
  link, the host works, the bond is there, and the phone is not silent. A phone that is
  away, and what ends a row of fresh starts, are not in the models.
- A link that is up carries the audio of an adapter's call whenever the host works. A
  link that is ready and [carries nothing](#a-link-that-carries-nothing), and the fresh
  start after it, are not in the models.
- The companion reports each call as soon as Android hands it over, a dialed one
  and one of an app among them. A call that it cannot see is not in the models.
- A pairing starts and ends in one step of `audio_link.qnt`.
- While the link is up, Android sends the audio of each call that is active or
  dialed to the host, and of none that is on hold.
- Two pairings never show the same passkey, whatever a name says. By chance, one
  in a million does.

The models leave out the samples, the marks and the holder's audio connection,
which `spec/call.qnt` has, and the write turn, which `spec/write_turn.qnt` has.

## Tests

| Needs | What it checks |
| --- | --- |
| Nothing but Python | The helper's states against a fake bus. The owner's wish for the link for each set of known calls, the answer that waits, and each row of its table. The passkey comparison, the reading of the dialog and of `dumpsys`, from hand-made texts. The records, and that no address or passkey reaches a log |
| The VM check `audio-link`, with the fake phone | The pairing and the strangers, the link that is up without a call and down for a person's, a tone in each direction with each codec, and who is refused by the bus and the sandbox, against the product's helper and owner |
| The VM check `audio-link-classic-bus` | The bus policy again, for calls and for signals, with the classic bus daemon in place of dbus-broker |
| The VM check `audio-link-faults`, with the fake phone | Each part that is killed or hangs in a call, a phone that leaves, a BlueZ that is stuck, a radio that is off while no helper or no owner runs, and a crash that leaves no memory on the disk |
| The VM check `audio-link-waits`, with the fake phone | A phone that answers late or never in the handshake or opens no channel, a phone that opens no SCO for a call, a phone that opens the profile before the host does, a phone that leaves 100 times as soon as the profile is open, which crashes a BlueALSA without the patch of `nix/packages/bluealsa-rfcomm-thread.patch`, and a phone that is away for two minutes |
| The VM check `audio-bond`, with the Android 14 emulator | The owner pairs a phone with no bond by itself, and again after the host lost its bond. It picks the host and not a nearby device whose name is the host's name and six digits. The link is up while nobody calls. An adapter answers five calls through it, and the check prints how long each answer took. A call that a person answers, dials, or takes in an app is on the phone, and the check prints when its audio left the host |
| The real phone, one session of about 15 minutes | One UI's pages, the IDs of the buttons and of the passkey, and the package, the bond made by the owner, and the details screen for contacts and messages |
| The real phone, a few calls | The time from `call.answer` to audio, and how long the phone rings. The operator hears a tone of a test adapter. A call answered by hand, one dialed by hand and one taken in a messenger during a held call, have their audio on the phone. Whether the build plays `USAGE_VOICE_COMMUNICATION` in a phone call |
| The real phone, a day | Whether the phone or its vendor's power saving drops the link while nobody calls, and how soon it is back. What the link that stays up costs the battery |
| The real phone, an hour | Drops on the air. See below |

An hour long call decides whether BlueALSA stays. It does not, when the call drops
or when the delay spoils a conversation. Five gaps in 30 seconds were logged in
the first call on the phone. If the hour shows more, the first step is
`CPUSchedulingPolicy=rr` on BlueALSA's unit, which systemd sets and which needs no
capability.

## Choices

Each has a default, and nothing waits for an answer.

| Choice | Default | The other way |
| --- | --- | --- |
| The link between calls | Up. An answer waits for nothing, and a fault shows within a run of reconcile. [Why the link stays up](#why-the-link-stays-up) has the reason and the price | Down, and the radio off. A person's call that begins while no adapter has one never reaches the host, not even one that the companion cannot see, and other users of the host reach the phone only around a call. Each answer then waits while the phone rings, for 1.7 seconds on the emulator, and each of the radio, the connection and the handshake can fail in those 10 seconds. A fault shows only in a test of the link |
| A link that is stuck on its way up | The radio goes off and on after 30 seconds without any answer, and after up to 300 when that did not help | No limit. A phone that stays silent has no link until a person calls or a part restarts |
| A link that is ready and carried nothing in a call | The radio goes off and on after that call, and after a further one only when the same limit of up to 300 seconds has passed | Left up. Each call then ends after 10 seconds until a person calls or a part restarts |
| The link when USB is lost in a held call | Down at once, or after the 6 seconds that a silent USB link takes. The other party hears the room for up to 30 seconds, until the companion ends the call | Up for those 30 seconds. The adapter goes on, and so does the audio of a call that a person takes meanwhile |
| The held call when a person takes another one | It waits on hold and goes on | The owner ends it. Its other party does not wait |
| A held call after the call of an app | The companion takes it off hold after 2 seconds, and one that stays on hold ends after 10 | It always ends after 10 seconds. The companion then never touches a hold |
| The limit of an answer | 10 seconds | Longer, once the phone's ring is measured. A person then has less time after a refusal |
| A BlueZ that is stuck | The helper exits and systemd starts BlueZ again. It is a clean start whatever BlueZ holds, and the link takes about 4 seconds instead of 0.2 | The helper calls `Device1.Disconnect`, which ended the search in one trial. It is quicker and restarts nothing, and it trusts the program that is stuck |
| Who opens the hands-free profile | The host alone. It tries again 1 second after each failed attempt, so a phone that comes back needs no way in | Either side. A phone that opens it at the same moment as the host leaves a link without anybody at the other end |
| Down | The controller is off | The controller stays on and only the profile is disconnected. A start is saved. Any local user can then dial through the bonded phone during a person's call, because nobody holds the channel then |
| Who asks for the pairing | The phone, as decided: the host opens a window and the owner picks the host on the phone | The host. It worked with Android 14, and the host is then never discoverable. It is unsafe as it is: BlueZ bonds a device that says it has no screen without asking its agent, so whoever answers with the phone's address was bonded and nobody was asked. The rule that only a confirmed phone counts should drop him, which was not tried this way round |
| The phone's microphone and speaker when the link is lost in a call | Left on. The other party hears the room until the call ends | The companion mutes the phone. A companion that dies while it is muted leaves the next call of a person muted, and this phone has no screen of a call to unmute it |
| Other bonds of the phone | A finding | Remove them on the screen. A person's earphones would be lost |
| Bluetooth sockets of other users and services of the host, who can try to reach the phone at any time and dial when the link comes up or a part dies | Left open, and written in [the trust boundary](boundary.md). It reaches past puppetroid, so the operator decides, and the module sets none of it | Narrowed with `RestrictAddressFamilies=~AF_BLUETOOTH` on `sshd.service`, `user@.service` and the other services that run other people's code, and `kernel.io_uring_disabled=2`. Recommended for a host with other users, and more so since the link stays up. On the NixOS host that was tried, these left the builds of the Nix daemon open. See [Who can reach the link](#who-can-reach-the-link) |
| The ring signal and the caller's number over Bluetooth | Not taken | A patch to BlueALSA that hands them out without the way to send |

## The stack

The operator chose BlueALSA 4.3.1 in the hands-free role on BlueZ, behind a
helper of our own. It carried the first call, codes mSBC, and shares BlueZ with
the host. Two other shapes were left out:

- **Our own hands-free stack over BlueZ.** No code in it could dial. We would
  write and keep the handshake, the SCO loop and the codec. It takes BlueALSA's
  place only if a measurement shows a call that drops within an hour, a delay that
  spoils a conversation, or queued speech that cannot be stopped at once. The
  owner's side does not change then.
- **A controller held whole through an HCI user channel.** No other local process
  could reach it. The host's BlueZ would lose the controller, and the helper would
  need `CAP_NET_ADMIN`.

BlueALSA's `RFCOMM1` interface sends any AT command, a dial among them. The bus
policy closes it to every user, root and the helper among them.
This page has the design, the trials, and the choices that the operator may
take another way.

## What is known

### The host

The phone's host is a Raspberry Pi that runs NixOS. The facts below were
read on it, except where a line names another source.

- The kernel recognises the onboard Bluetooth chip and loads its firmware. The
  chip comes up with a public address of its own.
- BlueZ runs since K2, not powered at boot, not pairable and not discoverable.
- The kernel's Broadcom driver reads the device tree parameter
  `brcm,bt-pcm-int-params`. Its first byte says whether SCO, the Bluetooth
  channel that carries call audio, goes to the chip's PCM pins or to the host.
  Read in the kernel's source and its binding document. K2's overlay sets it to
  the host, and the first call had audio both ways.
- The chip's default SCO routing is unverified, so the design does not rely on
  the default.
- The access point that serves the phone runs on the host at 5 GHz, on the
  same chip. Bluetooth uses 2.4 GHz. Whether the two disturb each other is
  unverified.

### Who can reach a hands-free link

Whoever holds a hands-free link to a phone can place a call, answer one, end
one, redial, send keypad tones, and switch between calls, each with one AT
command. The phone does not know which process sent the command. None of
these commands is an op of the owner, and none reaches the audit.

On Linux, user separation does not keep the link with the owner. In a VM with
virtual controllers, a user with no privilege dialed the fake phone that was
bonded to the host, while the host's radio was on and the link was down.
[Who can reach the link](#who-can-reach-the-link) says what is left
of that.

- The kernel creates a SCO socket and an RFCOMM socket, the serial channel
  that carries the AT commands, for any user. It asks for no capability.
  Read in the kernel's source.
- The link key of a bonded phone is held by the kernel and by BlueZ. A
  process that opens such a socket to the bonded phone therefore needs no
  key of its own.
- The D-Bus policy that BlueZ ships lets every local user call `org.bluez`.
  That covers the calls that register a profile, register a pairing agent,
  make the host pairable, and remove a device. Read in BlueZ's policy file.

So "only the owner holds the link" needs each of these. K2 and K4b add them.

- The units that the module makes for adapters allow no `AF_BLUETOOTH` in
  `RestrictAddressFamilies`, and no `io_uring`, which opens sockets past that
  filter. The chat adapters' units already allow `AF_UNIX`, `AF_INET` and `AF_INET6`
  only.
- A D-Bus policy lets only root, the stack's user, and the helper's user call
  `org.bluez`, and only the helper's user call the stack. BlueZ, which runs as
  root, calls back into the stack for its profile and nothing else.
- The helper takes a connection of the one bonded phone only. The bond in
  BlueZ's state says which phone that is, so no file holds an address. The owner
  compares it with the phone's own address.
- The host is not pairable and not discoverable. The owner opens a pairing
  window for a limited time, when the declared bond is missing.
- The host offers no contact and no message profile. The owner confirms a pairing
  only while contact sharing is off in the phone's dialog, and reports `ACCESS` when
  the phone allows the host its contacts or messages.

These stay open after all of that, and K0 writes them into
[the trust boundary](boundary.md).

- Root on the host.
- A local user or a service outside a sandboxed unit, such as an operator, who can
  still open a Bluetooth socket. He can try to reach the phone at any time, and he can
  place calls through it each time the link comes up or a part of it dies.
- The bond key on the host's disk. Whoever reads it can pose as the host.
- Anyone in radio range, who may try to connect, and who may bond first
  while a pairing window is open. Attacks that weaken the session key of
  classic Bluetooth are published. Whether the phone and the chip's firmware
  are patched against them is unverified.
- Another hands-free device bonded to the phone, which has the same
  commands. `dumpsys bluetooth_manager` lists the bonds, so reconcile reports
  one and removes none.
- Another process on the host while the audio link is up. The kernel refuses it
  the serial channel only while BlueALSA has it, and lets it connect one layer
  below. The link is up day and night, except during a person's call. Only while it is
  down is the host's radio off, and then nobody reaches the phone.

Pairing compares the passkey that both sides show. hermes-phone-hfp accepts
the pairing without the comparison, and puppetroid does not. The owner can read
the phone's side of the passkey from the pairing dialog in a lease, as P11
showed.
