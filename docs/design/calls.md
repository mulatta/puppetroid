# Calls

An adapter sees, answers, places and ends the calls of a phone through the owner,
and gets the audio of a call that it answered or placed.
[The audio link](audio-link.md) brings that audio to the host, and
[the call service](../guide/call-service.md) is the adapter that ships in
this repository.

## Whose calls these are

Every call of the phone's SIM is the owner's, incoming or outgoing. Nobody uses the
phone's own dialer, because the phone serves adapters only. So the owner and the
companion ask of a call only which adapter holds it, and never who else may have
made or answered it:

- Every call can be ended at any time, and the end does not depend on how the call
  came to be.
- A call that no adapter holds ends by itself, 10 seconds after it goes out or stops
  ringing. Such a call is one that somebody took on the screen, one that another
  app placed, one of an owner before this one, or one whose answer or dial got lost
  on the way.
- An outgoing call also ends at the limits of [dialing](#dialing).
- Every call that does not only ring ends when the companion's link stays down for
  the grace time.

When the owner takes something wrong, a call ends that could have gone on, and not one
goes on that nothing can end. What Android may still leave behind is in [When the
companion loses a call](#when-the-companion-loses-a-call). The call of an app is no call
of the SIM: a call that a messenger makes, or one of a phone account that has no SIM, as
a SIP account. The owner and the companion never answer or end one.

## Call ops

An adapter sees the phone's calls, answers one, places one, and ends one through
[the companion](companion.md#the-companion), which holds Android's default dialer role
while the device declares `calls`. They need no lease and take no write turn, because a call does not touch the screen, so a
lease or a reconcile run goes on beside a call. They need `hello` with an
adapter whose `requires` sets `calls`. Any other adapter gets the error
`adapter '<name>' requires no calls` from each of them. Several adapters may
follow the calls, but only the adapter that claims `calls` may call
`call.answer`, `call.dial`, `call.end`, `call.audio`, and `call.recording`.
Another one gets `adapter '<name>' holds no claim calls`, and the call does not
change. [Dialing](#dialing) describes `call.dial`, and
[Recordings of a call](#recordings-of-a-call) describes `call.recording`.

[The reference of the owner's ops](../reference/owner.md) lists
`call.subscribe`, `call.answer`, `call.dial`, `call.end`, `call.audio` and
`call.recording`: who may call each, its claim, its write turn, its arguments
and its result.

The events of a call that came in:

```json
{"event": "ringing", "call": "c7", "number": "5550100"}
{"event": "active", "call": "c7"}
{"event": "ended", "call": "c7", "why": "adapter"}
```

The events of an outgoing call carry a `request`, and no number:

```json
{"event": "dialing", "call": "c9", "request": "0123456789abcdef0123456789abcdef"}
{"event": "active", "call": "c9", "request": "0123456789abcdef0123456789abcdef"}
{"event": "ended", "call": "c9", "why": "remote", "request": "0123456789abcdef0123456789abcdef"}
```

| Field | Content |
| --- | --- |
| `call` | An ID that the companion gives the call when Android hands it over. It holds no number, and a later call never has it again |
| `number` | The other party's number as Android shows it, or null when the call has none, such as a withheld number |
| `request` | The ID that the adapter gave `call.dial`, or null for an outgoing call that is [not the one of a dial](#dialing). A call that came in has no such field |
| `why` | Who ended the call. `adapter` after `call.end`, `remote` when the other party hung up or gave up ringing, `link` when the link between the companion and the owner was down for the grace time, `audio_link` when the owner ended a call that [had lost its audio](#the-audio-of-a-call), `unattended` when the owner ended a call that no adapter held or [had the audio of](#the-audio-of-a-call), `limit` when the owner ended an outgoing call that [rang or lasted too long](#dialing), and `other` for any other end, such as a call that a new link no longer lists |

Every adapter of the device that requires `calls` gets the events. No event tells
of a call in an app such as a messenger, and `call.answer`, `call.end` and
`call.audio` do not know it. A call that goes on hold and comes off it stays `active` for the adapters. One
connection holds one call subscription, beside its other subscriptions. An
event is not kept, so an adapter that subscribes late learns of a call that
is on from the first events of its subscription and of nothing that ended
before. An outgoing call is among them as `dialing` or `active`, with its
`request`. While the companion's link is down, these are the calls that the owner knew
last. The first event of a call may also be its `active`, or its `ended`.

`call.answer` and `call.end` have the outcomes of a reply: `executed` when the
companion took the request, `failed` with a `reason`, and `unknown` when the
link broke, or 30 seconds passed, before the companion's result. `executed`
does not say that the call is active or ended. The adapter waits for the
event. After an `end` that is `executed` the companion asks Android, and asks again
every 5 seconds until the call is gone, also on a phone that sleeps.

Android drops a call that it has not yet given to the modem, and the modem may go on
with it. So the companion holds the end of such a call back until the modem has it, for
5 seconds at most. **The phone of the other party may therefore ring after an `end`
right behind a dial.** When the 5 seconds pass, the companion ends the call at Telecom,
and the modem may keep a call that nothing here ends.

With `audioLink`, the owner reserves one ringing call and sends the answer once the
helper has reported `idle` or `carrying`. The link is up between calls, so that is
usually at once. When the link is down, the owner waits up to 10 seconds for it, and
the phone keeps ringing.
A second answer gets `busy`, even for the same call. If the adapter disconnects
before the owner sends the answer, the owner withdraws it. A `call.end` for the
reserved call also withdraws the answer. With `held`, the end gets `not_holder`
and the call keeps ringing. Without `held`, the owner asks the phone to decline it.
[The wait for the link](audio-link.md#an-adapter-answers) lists the outcomes.
Without `audioLink`, the owner sends the answer at once.

An adapter holds a call once its `call.answer` was not refused. When the companion
refuses the answer, the call has no holder, and the owner carries none of its audio.
A call that became active before the answer reached it is such a call, and it ends
as each call without a holder does. The answer goes on when the adapter that asked
closes its connection, so the owner learns of a call that the phone took for an
adapter that died. Such a call gets [no audio connection](#the-audio-of-a-call)
any more.

After `unknown` the adapter holds the call, because the phone may have taken the
answer. When the link broke, the next link says whether the call still rings and
whether the phone took an answer for it. A call that rings without one lost its
answer: the adapter does not hold it any more, and it can be answered again. A
companion that stays silent for 30 seconds on a link that is up counts as one that
took the answer.

An adapter that takes a call for its own sends `held` with `call.end`, so that it
does not decline a call whose answer the phone refused or lost. The op waits for an
answer of the same call that is on its way. While the call rings and the link broke
before the answer's result, it gets `not_connected` until the next link has listed
the calls. A call that rings and that the adapter holds is declined: the phone took its
answer and has not carried it out yet, or the companion stayed silent for 30 seconds.

| `reason` | Who decided | What happened |
| --- | --- | --- |
| `not_connected` | The owner | No link to the companion was up, or the link that is up has not listed the calls yet |
| `unknown_call` | The owner | The owner knows no call of the SIM with that ID, or the call ended. A repeated `call.end` gets this, so it ends nothing else |
| `not_ringing` | The owner | `call.answer` named a call that is already active |
| `not_holder` | The owner | `call.end` with `held` named a call that rings and that nobody answered. No call ends |
| `busy` | The owner | `call.answer` named a call while the device has another call that does not only ring, or while another answer or a dial is on its way. A call that no adapter holds, one on hold, and one of an app count. `call.dial` came while the device has any call, one that rings included, or while an answer or another dial is on its way. Either one also gets it while the owner installs a new companion and the link is up. The owner sends nothing |
| `no_audio_link` | The owner | The helper stayed absent, the two ends do not report a matching bond, or the link took too long. `call.dial` also gets it on a device without `audioLink` |
| `not_declared` | The owner | `call.dial` came for a device that does not declare `dial` |
| `rejected` | The owner | A `call.end` withdrew the answer before the owner sent it, or a reload took the claim `calls` from the adapter before the owner sent its answer or its dial. The `detail` is `withdrawn` |
| `rejected` | The companion | The companion got the request and did not act. `detail` holds its text, such as `unknown call` or `not ringing` |

A call ends whatever happens to the owner. The companion ends every call that does
not only ring once its link to the owner has been down for 30 seconds,
`call_grace` in
[`contract/internal/companion.json`](../../contract/internal/companion.json). The time
counts from the moment the link broke, or from the start of a companion that has had
none, and an alarm keeps it while the phone sleeps. A link that comes back within
that time keeps the call. It counts as back once the owner has read the companion's list
of calls, which the first `ping` of the owner says. A link that breaks before that
starts no new time. A call that only rings has nobody on it and ends by itself.
When it becomes active after that time, it ends at once. A call that ended
while the link was down reaches the owner when the next link comes up, with its
`why`, also when the companion saw the call only after it was over. The companion
keeps up to 16 such ends until an owner has read them. When a new link lists the calls that are on, the owner
takes each call that it knew and that the list leaves out for ended, with `why` set
to `other`. The list also says of each call whether the phone took an answer of the
owner for it, in `answered`.

`puppetroid.adapter.calls` wraps the call ops for an adapter in Python.
`event` returns a `Ringing`, an `Active`, or an `Ended`, and `answer` and
`end` return `Executed`, `Failed`, or `Unknown`. `events` subscribes and
yields the events. `event` and `events` tell of the calls that came in and
skip an outgoing call, so an adapter that only answers reads what it read
before. `any_event` and `all_events` also return a `Dialing`, a
`DialedActive`, or a `DialedEnded` for an outgoing call, each with its
`request`, which may be `None`. `dial` returns a `Dialed` with the call's ID, a `Failed`, or an
`Unknown`, and `new_request` makes a request. `audio` opens the audio of a
call, see [The audio of a call](#the-audio-of-a-call). The module knows
nothing of a model.

In the check `calls` on the Android 14 emulator, a call that the
emulator's console placed reached the adapter as `ringing` 0.187 seconds
later, and a call became `active` 0.145 seconds after the adapter sent
`call.answer`, each the median of 5 calls. With Do Not Disturb at `none`, a
call still reached the adapter. While a call rang and while it was active,
the taps of another adapter's lease reached the app under the lease. A call
that the adapter answered ended 30.8 seconds after the owner began to stop,
and its record says `link`. The real phone's vendor build is not checked,
and neither is what number a call that the carrier forwarded shows.

## Dialing

`call.dial` places a call to a number. The device must declare
[`dial.enable`](../reference/options.md), and the adapter must claim `calls`.
The owner knows no list of numbers and counts no calls. The adapter decides
whom it calls and how often, as it decides whom it sends an SMS. The owner
and the companion keep the phone safe:

| Who | Rule |
| --- | --- |
| The owner | The number is up to 32 digits after one `+` or none. A `*` or a `#` can change a setting of the carrier, so the owner refuses the request with an error and sends nothing |
| The owner | One call at a time. A dial beside any call of the phone, one that rings included, gets `busy` |
| The owner | No call without audio. The dial waits for the audio link as [an answer does](audio-link.md#an-adapter-answers), up to 10 seconds, and gets `no_audio_link` otherwise |
| The owner | No dial while the audit file takes no record, as for [every op with a claim](audit.md#when-the-file-cannot-be-written) |
| The companion | It refuses an emergency number, by `TelephonyManager.isEmergencyNumber`, right before it places the call. The outcome is `failed` with `rejected` and the detail `emergency number` |
| The companion | It looks for another call again, because one can begin after the owner looked. It also asks Android whether it has a call that it did not hand over. The detail is then `busy` |
| The companion | It checks the shape of the number and of the request again, and that it holds `CALL_PHONE`. The details are `not a number`, `not a request` and `no permission` |
| The companion | It names the account of the SIM when it places the call, so that no call goes out over the account of an app. With two SIMs it takes the one that the phone's settings name for calls. The detail is `no default SIM for calls` when they name none, and `no SIM` when the phone has none or has only just started |

The adapter makes a `request` for each dial: 32 hex digits from a random
source. It names the call and decides nothing else: an outgoing call without a request
is told to the adapters, ends in the same ways, and can be ended by each of them. The
audit holds the request in plain, so it must say nothing about the call.

**The owner gives a name only when it is sure.** The first call that goes out after a
dial is the call of that dial when both of these hold:

- The dial still waits for its call. Its outcome is not `unknown` yet, and the owner is
  the one that sent it.
- The call has the number that the owner dialed.

Any other outgoing call has a null `request` and no holder. Nobody can open its audio,
and it ends after 10 seconds. That is the late call of a dial that became `unknown`, one
that another app placed, one that Android took from the companion and gave back, and
one of a companion that started again. A call that is wrongly left without its name ends.
A call with a wrong name would let an adapter speak to a stranger. A call that comes back
to the number of the next dial can still take the name of that dial, and its other party
is the one that the adapter dialed.

The owner compares the two numbers as they are. On Android 14 the number of an outgoing
call is the text of the `tel` address that `placeCall` got: Telecom makes the call with
it, and the telephony service puts the same digits back. Neither one adds a country
prefix, separators or the digits after a pause. A maker's build that shows another form
of the number would leave each dial `unknown`, and each of its calls would end after 10
seconds. This is not checked on a real phone. The log of the owner tells why a call got no
name, without a number:

| Line | Meaning |
| --- | --- |
| `went out after a dial of another number` | The call showed in time with another number. The line gives the length of both numbers, their count of digits, whether each begins with `+`, and how many digits at the end are the same |
| `went out for a dial that does not wait any more` | The call showed after its dial had become `unknown`, or after the owner started again |
| `counts as the call of an app` | The companion took the call for the call of an app, as [What the companion reports](#what-the-companion-reports) says |

| Outcome of `call.dial` | Meaning |
| --- | --- |
| `executed` with `call` | The phone reported the call. The adapter holds it, unless the call is over already |
| `failed` with a `reason` | No call was placed |
| `unknown` | The link broke, or 10 seconds passed after the owner sent the dial to the phone, before the call showed. The phone may still place the call |

**The owner never dials again by itself.** After `unknown` the adapter must
not send the request again either, because the first one may still become a
call. That call then has no holder, and the owner ends it.

Another dial may go out at once. The late call of the first one can then show before the
call of the second one. The companion gives a call its name when Android adds the call: the
`request` of the newest dial that it got and that has no call yet.

- When Android adds the late call before the second dial reaches the companion, the call
  does not have the `request` of the second dial, and the owner ends it. The second dial
  can get `busy` meanwhile.
- When Android adds the late call after that, the call has the `request` of the second dial,
  and the numbers decide. With another number, both calls end. With the same number, the
  late call goes on as the call of the second dial, and the call that shows after it ends.

An outgoing call is `dialing` until Android reports it `active`, and the two
events keep the states apart. **Whether `active` is the moment at which the
other party picks up is not proved.** On the Android 14 emulator `active`
came by itself 2 seconds after the dial, also for a call that nobody picked
up. AOSP's IMS code reports `active` when the network says that the call
started. [The trial on the real phone](../plan/call-api.md) has to show it.
Until then an adapter must not take `active` for somebody who listens.

The owner carries the audio of a held outgoing call from `active` on, as for an
answered call, and the clocks of [the audio of a call](#the-audio-of-a-call)
start then. While the call is `dialing`, the adapter may open `call.audio`
and gets no frame. Whether the ringing tone before the pickup reaches the
host on a real phone is not known either.

The device sets two limits for an outgoing call that an adapter holds, and the
owner ends it with `why` set to `limit` at each:

| Option | Default | The owner ends the call |
| --- | --- | --- |
| `dial.ring` | 60 seconds | When it has been `dialing` that long |
| `dial.longest` | 3600 seconds | That long after it became `active` |

### When the companion loses a call

Android binds the in-call service of the default dialer when a call begins,
and it does not bind it again when the service's process dies. This was tried
on the Android 14 emulator with a second app in the dialer's place, and
`InCallController.shouldHandleReconnect` of AOSP says the same. The companion
that starts again therefore gets no call, although the phone still has one.
Android also takes the calls from the companion while another in-call service has
its place, and may give them back.

The owner then does what it does for every call that a list leaves out: it
tells the adapters `ended` with `why` set to `other`, closes the audio, and
records the end. The companion ends the call on the phone. Every 5 seconds it asks
Android with `TelecomManager.isInManagedCall()` whether the phone has a call that it
did not hand over. When two answers in a row say so, it calls
`TelecomManager.endCall()`, until no such call is left. The other party
therefore hears silence for 10 seconds at most after the companion is back. A
`call.dial` gets `busy` in the meantime. Android does not count a call that it has
not given to the modem yet, so one such answer says nothing about a call that is
over. On a phone that sleeps, an alarm keeps the first two questions after the companion
started or a call was over, and each one while Android has such a call.

`endCall()` needs the permission `ANSWER_PHONE_CALLS`, which the dialer role gives.
It names no call. Android 14 takes the one in front: a call that it connects, then one
that is active or goes out, then one that rings, then one on hold. That leaves these
cases open:

- With the call of an app in front, `endCall()` ends nothing. A lost call behind it goes
  on until the app's call is over.
- A dial that waits for somebody to pick a SIM is a call for `isInManagedCall()` and none
  for `endCall()`. When the companion loses such a dial, it stays, and each `call.dial`
  gets `busy`. The companion places none, because it names the SIM. A dial by hand or by
  another app can wait like that on a phone with two SIMs and no default one for calls.
- The companion asks nothing while it has a call of the SIM. A lost call beside that one
  waits until it is over.
- Two answers may be about two calls. A call that begins to ring in the moment of the
  second question may be declined.
- `isInManagedCall()` also counts a call of a phone account without a SIM. The companion
  leaves such a call alone while Android lists it, and ends it when it is lost.

`endCall()` ends no emergency call. A companion whose process died asks
for nothing until it runs again. Android starts it for its notification listener, the
owner starts it for the next link, and Telecom does for the next call. Neither
`endCall()` nor the end key reaches a call that the modem has and Telecom does not. That
is why the companion holds an `end` back until the call is at the modem. On the Android
14 emulator, 2 of 16 calls that were ended while Telecom still connected them left the
modem off hook, and none of 67 whose end waited.

A call that Android gives back has a new ID and no `request`. It has no holder, and
the owner ends it after 10 seconds. Android may give one back in the middle of an end
that has not worked yet. The companion lists it as `active` and ends it again every 5
seconds.

### No install beside a call

Android stops the old companion when the owner installs a new one, and a call that
is on would lose its audio and its holder. So the owner installs none while the phone
has a call, while an answer is on its way, and for 60 seconds after each dial that it
sent, whatever came of it. The run
reports `COMMAND_FAILED` for the companion, and the next run tries again. While the
install runs, `call.answer` and `call.dial` get `busy`, also when a reload changes the
device meanwhile. AOSP gives no time within
which a call shows after `placeCall`, so the 60 seconds are a choice, six times the
time that the dial itself waits. An owner that starts again within them forgets the
dial. It waits up to 10 seconds for the companion's first list of calls before it installs
one, so a call in that list still holds the install. A call that Android has not made yet
does not. Without a list, as from a companion of another link version or none, the owner
installs when the 10 seconds are over.

The run that installs works in a thread, and the owner takes the reports of the
companion on its loop. So the order of the checks decides which call holds an install:

1. The owner waits for the list of the companion, as above.
2. It asks the phone, with `dumpsys telephony.registry`. That takes a moment.
3. In one step of the loop it looks whether it knows a call, an answer on its way, or a
   dial of the last 60 seconds, and marks the install as running. When a reload made
   another companion since the first step, it begins again with that one.
4. The thread installs.

A report is taken before the third step or after it. Before it, the call holds the
install, also when the report came while the owner asked the phone. After it, the
install has begun, and nothing stops it. A call that the phone has not reported by then,
because Android has not told the companion or the line is still on its way, cannot be
known, and the owner does not try. Such a call loses its audio and its holder.

## The audio of a call

The audio of a call crosses connections as frames. A frame is one byte of
kind, two bytes of length in network order, and the payload:

| Kind | Byte | Payload |
| --- | --- | --- |
| `start` | 1 | The rate as JSON, `{"rate": 8000}`, at most 48000. The audio link carries audio from now on |
| `audio` | 2 | 1 to 32767 samples, 16-bit little-endian, one channel |
| `mark` | 3 | A name of at most 64 bytes of UTF-8 |
| `clear` | 4 | Empty |
| `stop` | 5 | Empty. The audio link carries no audio any more |
| `given` | 7 | 1 to 32767 samples of an adapter that the audio link got. Only the owner sends it, to an adapter that asked for it |
| `carried` | 8 | A count as JSON, `{"samples": 161}`: the samples of all `audio` frames that the owner sent on this connection. Only the owner sends it, as the last frame, to an adapter that asked for `given` |

`puppetroid.adapter.frames` holds the codec. A frame that breaks this table
ends the connection that carried it, and the error names no byte of its
payload.

The audio link is whatever carries the audio between the phone and the
owner. The owner holds it and speaks the same frames with it: `start` when it
begins to carry audio, `audio` both ways, and `stop` when it carries none any
more. Without the device option `audioLink` there is no audio link, a call
keeps the rules of [Call ops](#call-ops), and `call.audio` answers
`no_audio_link`.

An adapter that answered a call opens a second connection to the socket, says
`hello`, and sends `call.audio`. After the answer `executed` that connection
carries frames and no JSON lines. A connection that holds a lease, a
subscription, or a request without an answer gets an error instead. The first
frame is `start`, and it comes with the first audio of the active call.
`audio` then goes both ways. The adapter may send `mark` and `clear`:

- The owner sends a `mark` back when the audio before it has left for the
  audio link. A mark with no audio before it comes back at once.
- `clear` drops the audio that has not left, and sends back each mark in it.

The audio of a call lasts only as long as the connection that took the call,
which is the one that sent its `call.answer` or its `call.dial`. When that
connection closes, the owner drops the audio connection of the call at once.
It drops the audio of the adapter that has not left, and it sends the adapter
nothing more: not the frames that it had not yet written to the connection,
and no `carried`. Only what the kernel had taken before still arrives. The
owner opens no other audio connection for that call,
and `call.audio` gets `not_holder`.

The owner finds what to drop by what is open, and not by the state of a call.
It keeps every audio connection in one set, `talks` of the owner, from the
answer `executed` until its socket is closed, each with the connection that
took its call. A connection that closes in order leaves the call at once and
the set only when its last frame has left, which can be much later for an
adapter that reads slowly. So the drop also reaches a connection that was
already closing: one whose adapter ended its sending side, one whose call
ended, one of the rate before, and one of a device that a reload removed.
Their frames that had not left are dropped like those of an open connection. The adapter is still the holder in the
audit, and a connected call ends after the 10 seconds without an audio connection. A
call that was dialed and not picked up yet rings on until `dial.ring` is over. So
an adapter keeps that connection open for as long as it wants the audio, and
one that lost it cannot hear a call that it no longer follows. An audio
connection names its adapter and its call, and not the connection for which
the adapter opens it. The owner therefore takes the connection that made the
adapter the holder. Another connection of the adapter may close at any time.

An adapter that sends `call.audio` with `given` is told which of its samples
left. Before an `audio` of the audio link the owner then sends `given`, with
the samples of the adapter that the audio link got in exchange for that
chunk. They were the start of what the audio link got, and silence filled the
rest. A chunk that was exchanged for silence alone has no `given`. An adapter
that keeps the audio of a call asks for these frames and writes their
samples, because the audio that it sent can still be cleared or wait. An
adapter that does not ask gets no frame of this kind. The owner sends `given`
only when it wrote the chunk to the connection of the audio link. A link
that is closing takes no chunk, and the adapter is then told of no sample.

The same adapter is told how much the audio link exchanged for it. The last
frame of its connection is `carried`, with the count of the samples in all
`audio` frames that the owner sent on it. The owner sends it when the call
ends, when the audio link comes back at another rate, and when the adapter
ends its sending side and keeps reading. A connection that the owner drops
ends without it. The owner drops a connection when the connection that took
the call closes, and when the adapter may no longer have the audio. Both
reach every connection of the set above, so a connection that was closing in
order behind its `carried` loses the frames and the `carried` that had not
left. That is
how an adapter leaves in order: it
shuts down the writing half of the socket, reads the frames that were on
their way, reads `carried`, and reads the end. From that moment the owner
exchanges nothing more for the connection, so the count and the frames
agree. An adapter that reads the end without a `carried` knows that the
owner did not close in order, and that it cannot say how much the phone got
after the last frame it read. The same holds when a frame follows `carried`,
when a second one comes, and when the adapter stops reading before the end.
A connection that breaks counts as ended: the owner closes at once behind
`carried`, so an adapter that still sends then gets a broken pipe.

| `reason` | What happened |
| --- | --- |
| `unknown_call` | The owner knows no call of that ID |
| `not_holder` | Another adapter holds the call, none does, or the connection that took the call for this adapter has closed |
| `busy` | The call has an audio connection already |
| `no_audio_link` | The device has no audio link, the link is not connected, or the call has lost its audio |

The audio link is the clock. For each chunk that it brings, the owner sends one
of the same size back, with silence where the adapter gave nothing, so the
owner keeps no timer for audio. The owner is the only place that holds audio
that has not left.

An adapter loses its audio connection when it does one of these things. The
log names the reason, and the call goes on as long as the adapter opens another
one in time:

- It sends more than 60 seconds of audio that has not left, or more than 1000
  marks. No audio is dropped in silence.
- It leaves more than 160000 bytes of frames unread in the owner. That is 5
  seconds at 16 kHz, beside what the kernel holds. For an adapter that asked
  for `given` it is half of that while its own audio leaves.
- It sends a frame before `start`, or one that is not `audio`, `mark` or
  `clear`.
- A reload takes the claim `calls` from it, moves it to another device, or gives
  it another user. The owner asks [the gate](owner.md#the-socket) for each open audio
  connection when it takes a new config. The audio that has not left is dropped
  at once, and so are the frames that the owner had not yet written to the
  adapter.

An adapter that closes the connection, or its sending side, drops its audio
that has not left, so it waits for a `mark` first. It may open another
connection to the call.

The owner ends a call that an adapter holds once the call has had no audio
connection for 10 seconds, so that no call goes on after its adapter died. The
time counts from the moment the call became active, or from the moment its last
audio connection closed. The `ended` event and the audit then say `unattended`.
This needs an audio link: a device without `audioLink` keeps such a call.

A call that no adapter holds ends after the same 10 seconds with the same `why`,
also on a device without `audioLink`. The time counts anew each time the call
changes from `dialing` to `active`.

An owner that starts during a call learns of it from the companion's list, and not
for which adapter it is. No adapter can hold that call again, so it ends as a call
without a holder. The owner does not give the call
back to the adapter: its audio connection broke with the last owner, and
[the call service](call-service.md#who-ends-a-call) ends such a call by itself.

The audio of a call is in one of three states, which
[`audio.py`](../../src/puppetroid/audio.py) holds:

| State | Meaning | Left when |
| --- | --- | --- |
| No audio yet | The call is not active, or the link brought nothing since it became active | The first `audio` of the link in the active call, a link that drops while the call is active, 10 seconds after the call became active, 10 seconds that it is [left on hold](#another-call-beside-a-held-one), 10 seconds without an audio connection, 30 seconds without the companion's link, or the end of the call |
| Carrying | Audio goes both ways, unless the call waits for another call or is on hold | The link drops or brings no `audio` for 10 seconds, the call is left on hold for 10 seconds, 10 seconds pass without an audio connection, the companion's link stays away for 30 seconds, or the call ends |
| Ended | The call ended, or lost its audio for good | Never |

The other end of the audio link is a helper, a process of its own that connects
to `/run/puppetroid/audio.sock`. In the owner's config file `audioLink` names
its user, `puppetroid-audio`, and `radioName` names the host in Settings.
The owner compares the peer's uid with that user
when the helper connects, and closes a connection of any other user, and a
second one of the helper. A helper that breaks the rules of the frames, or that
leaves more than 160000 bytes of frames unread, loses its connection, which
drops the link. A reload that names another user or none drops it too.
[`helper.py`](../../src/puppetroid/helper.py) holds the socket and the check, and
the rest of the owner sees a link that takes and gives frames.
[The audio link](audio-link.md) describes the helper, with the Bluetooth stack
behind it and the bond.

The owner wants the link up for as long as both ends have the bond, the companion has
listed the calls, and no app has a call, also when nobody calls.
[Why the link stays up](audio-link.md#why-the-link-stays-up) has the reason.

A run turns on Bluetooth for a phone with an audio link. With Bluetooth already
on, it reads the phone's address and bonds. The owner compares them with the
current helper's report each time it checks the bond. It needs the host in the
phone's list and the phone's own address in the report. A list or an address
that the owner cannot read gives `COMMAND_FAILED`. When a bond is missing and
the companion has listed no calls, [pairing](audio-link.md#pairing) is the
last action in the write turn. If the companion has yet to list calls or a
call is present, the next run checks again.

After it returns the write turn, a run [looks at the link](audio-link.md#a-link-that-does-not-come-up).
When the owner wants the link and it is not ready within 10 seconds, the run reports
`NO_LINK`. The next run that finds the link ready reports none.

The owner and the helper have one more frame, which no adapter sends or gets:
`tell`, byte 6, with a JSON object of at most 1024 bytes. The helper tells the
state of the link with it, the two addresses, and the passkey of a pairing.
It reports each unconfirmed bond that BlueZ removes. The owner records
`stranger removed` in the audit without the addresses or passkey.
The owner tells which link it wants, and answers a passkey. It repeats the wish for a
link every 3 seconds, and the helper takes the link down after 10 seconds without
one, so an owner that hangs leaves no radio on.
[`tell.py`](../../src/puppetroid/tell.py) holds each object. The owner checks
[whether a call keeps the link down](audio-link.md#when-the-link-is-up) each time the
list changes and before each repeat.

A link drops when it sends `stop` or closes. The owner then closes the audio
connection and ends the call through the companion, as `call.end` does, but not
while the call [waits for another one](#another-call-beside-a-held-one). A link that
stays up and brings no
`audio` for 10 seconds during a call counts as dropped. Bluetooth sends silence as
packets too, so a gap is a fault and no pause of a speaker. The limit is the one for
the start of a call: it leaves the link time to come back by itself, and the other party hears
nothing for no longer than after an adapter died.

At most one `end` of a call is on its way. A `call.end` of the adapter and the
owner's own end share it while it runs, and for 5 seconds after it was sent when
the phone `executed` it. An `end` may also be refused, get no answer, or be
`executed` without an effect. The owner asks again 5 seconds after each answer,
for as long as its own rules want the call to end and the call is still there.
It does not repeat a `call.end` of an adapter, which learns the outcome and may
ask again. An adapter that asks no more and closes its audio connection leaves
the call to the rule above. When the companion's link closed before the call
ended, the owner goes on over the next link that still lists the call.

The owner's own share was measured on a Linux machine with a 24-core AMD
Ryzen Threadripper PRO 5965WX, in 5 calls of 60 seconds with a chunk every 20
milliseconds at 16 kHz. Python processes stood in for the helper and the
adapter. The numbers are not from the phone's host, a Raspberry Pi.

| What | Median | 99th percentile | Longest |
| --- | --- | --- | --- |
| A chunk from the helper to the adapter, through the owner | 0.35 to 0.37 ms | 0.73 ms | 2.4 ms |
| The same chunk with no owner between the two processes | 0.14 to 0.15 ms | 0.39 ms | 0.72 ms |
| A chunk of the helper to the chunk that answers it | 0.27 to 0.30 ms | 0.58 ms | 2.1 ms |

So the owner adds about 0.2 milliseconds towards the adapter. In the other
direction the audio waits for the next chunk of the link, so audio that an
adapter sends as soon as it hears a chunk leaves 20 milliseconds later. The
owner used 1.02 to 1.05 seconds of CPU time in a call of 60 seconds, which is
1.7 percent of a core. With chunks that follow each other without a pause, a
chunk took 0.06 milliseconds from the helper and back, so waking three idle
processes for each chunk takes most of the time above, and not the work on
the frames.

`audio` of `puppetroid.adapter.calls` takes a connection that said `hello`,
opens a second one, and returns a `CallAudio`, or `Failed` with the reason.
`read` of the `CallAudio` returns the next frame, or `None` once the owner
closed the connection and each frame before that was read. `play` takes samples
of any length, and `mark` and `clear` send their frames. A write to a closed
connection raises `ConnectionError`, and `read` still returns what arrived
before. `abort` ends the connection at once and drops what arrived and was not
read, and `read` returns `None` from then on.

### Another call beside a held one

The phone may have another call while an adapter holds one: a second call becomes
active, one goes out, or an app takes one. The phone then sends the audio of that
call over the same link, and the holder of the first call must not get it. The owner
ends a second call of the SIM after 10 seconds, because no adapter holds it. The call
of an app stays for as long as it lasts. The companion reports each kind as soon as
Android tells it, see [What the companion reports](#what-the-companion-reports).

The owner does one of three things with the call that an adapter holds:

| The held call | When | Audio | What ends it for want of audio |
| --- | --- | --- | --- |
| Carries | The owner knows the calls, each that does not only ring has a holder, the two ends have a bond, and the held call is not on hold | Both ways | A link that drops, or 10 seconds without a chunk |
| Waits | The companion's link is down, another call explains the hold, another call goes on and the held one is not on hold, or the owner knows of no bond that both ends share, because the last run found none or could not read them, or because the helper no longer reports it | None. The holder hears nothing, the link gets silence, and what the adapter sent waits with its marks | Nothing. A link that stops or drops ends no call |
| Is left on hold | It is on hold, and no other call explains it any more, also beside an app that only the audio mode shows | None. A chunk does not count, because Android sends some for a call on hold too | 10 seconds in this state |

The 10 seconds begin anew each time the held call goes from one row to another. So a
call that comes off hold has 10 seconds for its first chunk. The lack of an audio
connection ends a held call in each row. The `ended` event says `audio_link` for a
call that was left on hold.

A link that stopped may come back at another rate. The owner then closes the audio
connection, and the adapter opens another one and gets a new `start`.

While the companion's link is down, the owner cannot know whose call is active,
and the audio link may bring another call. So the held call waits from the
moment the owner loses the link until the next link has listed the calls. A short
break leaves the held call up. After 30 seconds without that list, when the companion
ends the call by itself, the owner takes the audio of the call for lost and closes its
audio connection. The adapter then gets `no_audio_link` when it opens another one. If
the next link still lists the call, the owner ends it, with `why` set to `link`.

The owner knows less than the phone in three cases:

- A link that falls silent counts as down after 6 seconds. The owner carries audio
  until then.
- A line about a call passes the files of messages that wait in the companion, and
  not what is on its way already: the `piece` that the companion writes, and what
  the sockets and adb hold. The owner carries audio until the line arrives. On the
  emulator, with a file of 16 MiB in the queue and a host that read 2 MiB a second,
  2.9 MB came before the line about a call, in 1.4 seconds. USB to a phone is not
  measured.
- An app may use no Telecom and play its voice as another kind of sound than a
  call's. The companion does not see such a call.

## The dialer role

With `calls`, the companion holds `android.app.role.DIALER`, so Android
hands it every call through Telecom. Android 14 gives the role only to an app
that has these, by `roles.xml` and `DialerRoleBehavior` of PermissionController
on the branch `android14-release`:

- An activity with an intent filter for `android.intent.action.DIAL`, and one
  for `DIAL` with the data scheme `tel`. The companion's `.Dial` has both. It
  uses the theme `Theme.NoDisplay` and finishes at once, so a dial request
  shows nothing.
- A phone permission for `call.dial`: the companion requests `CALL_PHONE`,
  and `placeCall` needs it for a number that is no emergency number.
- A service that requires `android.permission.BIND_INCALL_SERVICE`, handles
  the action `android.telecom.InCallService`, and carries the meta-data
  `android.telecom.IN_CALL_SERVICE_UI` set to true. The role asks this of an
  app that targets SDK 33 or later. The meta-data
  `android.telecom.IN_CALL_SERVICE_CAR_MODE_UI` must not be true. The
  companion's `.Calls` is that service. It draws no call screen.
- A phone that can place voice calls, by `TelephonyManager.isVoiceCapable`.
  Without it, the role does not exist on the phone.

The role does more than hand over calls:

- One app holds it. Giving it to the companion takes it from the phone's own
  dialer. Taking it from the companion gives it back to the package that the
  build names in `config_defaultDialer`, because the role falls back to its
  default holder. On the emulator that is `com.android.dialer`.
- Android grants the holder each permission that it requests from the sets
  phone, contacts, SMS, microphone, camera, and notifications. The companion
  requests `READ_SMS`, `RECEIVE_SMS`, `SEND_SMS`, `CALL_PHONE` and
  `ANSWER_PHONE_CALLS` only, so it gets these five, with the flag `GRANTED_BY_ROLE`, and loses them when the
  role goes. It holds `CALL_PHONE` also on a device that does not declare
  `dial`, and the owner then refuses each `call.dial`.
  On the emulator, a `pm revoke` of the three held after another app was
  installed and one removed.
- Android allows the app op `RUN_ANY_IN_BACKGROUND` for the holder, and makes
  its `DIAL` activities the preferred ones.
- Telecom binds the companion's service for each call. On the emulator,
  `dumpsys telecom` showed Telecom holding the system dialer's in-call
  service apart, as the connection for an emergency call.

Whether a vendor's build gives the role back to its own dialer is not checked.

### What the companion reports

The companion reports every call of the phone, also those of apps, so that the owner
can keep their audio away from an adapter. It answers, ends, mutes and reroutes none
of an app's, and shows nothing for it.

| Call | How the companion learns of it | What it reports |
| --- | --- | --- |
| Comes in | Telecom hands it over | `ringing`, then `active` |
| Goes out | Telecom hands it over | `dialing`, then `active`, with `dialed`, and with `request` when it is the first one after a `dial` |
| Of an app that uses Telecom, which most apps for calls do | Telecom hands it over, because the companion declares `INCLUDE_SELF_MANAGED_CALLS` | The same states, with `app` |
| Of a phone account without a SIM, such as a SIP account | Telecom hands it over, and `TelecomManager.getPhoneAccount()` says that the account has no SIM | The same states, with `app` |
| Of an app that hides its calls from dialers, or uses no Telecom | The audio mode is `MODE_IN_COMMUNICATION`, or a player with the usage `USAGE_VOICE_COMMUNICATION` plays | One call for all of them, `active` with `app` and no number, until neither holds |

The companion looks at the mode and the players only while it is the dialer. Beside a
call that Telecom lists they show the same app a second time, as a call of its own.
Android plays a tone of its own with that usage for about a second after a phone
call, sometimes before Telecom tells the companion that the call is over. A voice that
begins while a phone call disconnects, or within 2 seconds after it, therefore counts
only when it still plays after them.

A `held` line says in `explained` whether another call explains the hold: another
call of Telecom that does not only ring, or a voice that plays. The audio mode does
not, because Android leaves it at the app's while a phone call is on hold.

Android takes a call off hold by itself after an outgoing one. After the call of an app,
and after a second incoming one of another account, it did not on the emulator. The
companion then does it with `Call.unhold()`, when all of this holds for 2 seconds:

- The call that put it on hold was in Telecom's list, and no other call is there.
- No voice plays.
- The audio mode did not change since that call ended. It changes when the call of an
  app that hides begins to ring, and to take the held call off hold would then put
  the app's call on hold, or end it. The companion tries it once and not again.

Android tells of a change of the mode since version 12. On Android 11 the companion
leaves each hold alone.

In the check `companion-calls` on the Android 14 emulator, the answered call was active
2.07 seconds after the call of an app that Telecom listed. The call of an app that
hides, which was taken within the 2 seconds, went on.

A phone whose Do Not Disturb silences the ring keeps the audio mode of an app until a
phone call beside it stops ringing. A `call.answer` for a call that rang during an
app's call therefore gets `busy` until it stops ringing, also when the app's call is
over. This was tried on the emulator with Do Not Disturb at `none`.

## The record

A `call` record is written when a call rings or is dialed, when it becomes
active, whoever answered it, and when it ends. The values below are made by
hand.

```json
{"id":2051,"time":1800000000.000,"prev":"sha256:…","kind":"call","device":"phone","event":"ended","call":"c7","number":"h:a3f9…","peer":"adapter:calls","why":"adapter","ms":184200,"audio_in":2947200,"audio_out":2947200}
```

- `number` is the keyed hash of the other party's number, the same hash that
  `audit find` computes. A call without a number has no `number`.
- `peer` is the adapter that holds the call. A call without a holder has none.
- `why` says who ended the call: `adapter`, `remote` for the other party,
  `audio_link` for the owner after the audio link dropped, `unattended` for the
  owner when no adapter held the call or took its audio, `limit` for the owner
  when an outgoing call rang or lasted too long, `link` for the companion after its
  link dropped, or `other`.
- `ms` is the time from the answer to the end.
- `audio_in` and `audio_out` count the bytes of audio from the phone and to
  it. The narrowband codec, as 16-bit samples at 8 kHz, gives 16,000 bytes a
  second each way.

`call.answer`, `call.dial` and `call.end` are ops, so each also leaves an `op`
record. The one of `call.dial` holds the number as the same keyed hash, and
the request in plain. K4b
adds a record for the audio link coming up and closing, as the companion link
has, one for its audio that starts and stops, and one for each pairing.
[What the audit holds](audio-link.md#what-the-audit-holds) lists them.

## Recordings of a call

The owner records no audio and keeps none. An adapter that records the calls
it holds keeps the files in its own store, as a chat adapter keeps the texts
it sent, and tells the owner of each file with `call.recording`:

```json
{"id":2052,"time":1800000004.120,"prev":"sha256:…","kind":"op","peer":"adapter:calls","device":"phone","op":"call.recording","args":{"call":"c7","event":"closed","pcm":"sha256:5f1c…","file":"sha256:9be0…","state":"cut","dropped":0,"missing":160},"ref":"recording:57","result":"ok","ms":0,"claim":"calls"}
```

- `call` is in plain when this run of the owner has a record of that call,
  and otherwise a keyed hash, as [the audit](audit.md#the-audit) says.
- `event` is `closed` when the adapter closed the file, and `exported` each
  time it hands the file to an operator. It says nothing about what is in
  the file.
- `state` says that. It is `closed` for a file as long as the audio that the
  owner exchanged, and `cut` for one that is not, or whose adapter cannot
  know. `dropped` counts the samples of silence in the file where the
  adapter dropped audio, and `missing` the samples that the file lacks. A
  record without `missing` says that nobody knows how many these are. The
  adapter deletes the file and its own row one day, and then the audit alone
  tells a whole recording from a cut one.
- `pcm` is the SHA-256 of the samples that the file decodes to, and `file` the
  SHA-256 of the file. The owner takes `sha256:` and 64 hex digits in lower
  case and refuses anything else. It cannot check either hash, because it
  never sees the file. The record of a refused request holds the keyed hash
  of such a value and not the value, so that something that was sent in
  place of a hash by mistake, a number for one, does not reach the audit.
- `ref` names the recording in the adapter's store, as the `ref` of an
  `sms.send` names the item of the outbox.

The record is a line of [the audit](audit.md#the-audit), so the chain of the
audit covers the hashes: a file that was changed or swapped later no longer
has the hash of its record, and a record that was removed breaks the chain.
The op touches neither the phone nor a call of the owner, so it answers while
the link to the phone is down, and it names a call that the owner may have
forgotten. It needs the claim `calls`, and the owner refuses it like every op
with a claim [while the audit file takes no record](audit.md#when-the-file-cannot-be-written),
so the adapter sends it again later. The answer is the receipt of the
record. For another op the act is done by the time its record is written,
so its answer stands whatever the file did. Here the record is the act: when
the file did not take this very record, the first that it refuses included,
the owner answers `audit unavailable`. A request that got no answer may leave
its record, and the second request then leaves the same record again.
[The call service](../guide/call-service.md#recordings) is the adapter that
uses it.

## Decisions

The operator made these. [The plan for calls](../plan/calls.md) does not reopen them.

- **The phone's own SIM and number.** The carrier forwards a call to the
  operator's number when it stays unanswered for a while or when the operator
  declines it. The call arrives on this phone as an ordinary incoming call.
  Bluetooth is the audio path.
- **Everything through the owner, with no exception.**
  [hermes-phone-hfp](https://github.com/virusz4274/hermes-phone-hfp) does the
  same job with one daemon that holds the hands-free link and controls the
  call over it. It is not used.
- **Control is ops through the companion over USB.** The companion holds
  Android's default dialer role, and the owner declares that role like other
  device state. With the role, Android tells the companion about each call
  and lets it answer and end one.
- **The audio link carries audio.** A hands-free link also brings a ring
  signal, the caller's number and the call's state, whether the host wants
  them or not. The owner records them as a second observation beside what
  the companion reports. The helper that holds the audio link sends no dial,
  answer or hang-up command. With BlueALSA the owner takes the opening and
  closing of the audio channel only, for the reason in
  [What the audit holds](audio-link.md#what-the-audit-holds). Whether it also
  takes the ring signal and the number is [open](../plan/calls.md#open).
- **A call does not outlive the audio link.** When the audio link drops
  during a call, the owner ends the call through the companion. The owner takes
  the link down itself during the call of an app, and that ends nothing. See
  [When the link is up](audio-link.md#when-the-link-is-up).
- **The phone serves adapters only.** Nobody takes or places calls on it by hand,
  so the phone stays connected to the host between calls, and every call of its SIM
  is the owner's. [Whose calls these are](#whose-calls-these-are) has the rule that
  follows. This was decided after U6.
  [The units up to U6](call-trials.md#k4b-the-helper-and-the-bond) were built with a link that came up for each call.
  [Why the link stays up](audio-link.md#why-the-link-stays-up) has the reason and the
  price.
- **Rule 2 of [the trust boundary](boundary.md) changes.** Its second sentence
  becomes "Every operation on the phone starts on the host and travels over
  USB. Call audio alone travels over a Bluetooth link that the owner holds,
  declares and audits, and no operation is sent over it." K0 makes the
  change.
- **The audit never holds audio.** It holds what the opening lists.
- **BlueALSA on BlueZ is the stack, behind our own helper.** See
  [The stack](audio-link.md#the-stack).
- **BlueZ is shared with the host.** That is preferred to a controller
  that one process takes whole. A dedicated USB Bluetooth dongle is the
  fallback, for stronger isolation and for an onboard chip that fails K2 or
  K3.
- **What an agent says is not decided here.** What it says, asks, notes and announces
  is a matter of the agent's own settings. This repository ends at the API of the call
  service. [K6](../plan/calls.md#k6-taking-a-call-over) plans how one client takes a
  call over from another.

The plan adds these, and the operator has not confirmed them.

- **Call ops take no write turn.** A call lasts minutes, and it does not
  touch the screen. A lease or a reconcile run goes on beside it. This is
  the first case of "one turn per kind of work" in the
  [open decisions](../plan/open-decisions.md#open-decisions) of the design.
- **A call has one holder.** The adapter whose `call.answer` ran holds the
  call. Only the holder gets its audio. One adapter of a device may require
  `calls`, and Nix evaluation fails on a second. K1 did not build that
  check. [A claim](owner.md#the-socket) replaces it: several adapters may
  require `calls`, and the owner's gate refuses `call.answer` and `call.end`
  to every adapter but the one that claims `calls`. Nix evaluation fails
  when two adapters of one device claim it, so a device has one claimant.
- **No op of the plan for calls dials.** The operator asked for outgoing calls later.
  `call.dial` came with [the plan for the call API](../plan/call-api.md). It goes over
  USB through the companion. The owner knows no list of numbers, and the adapter that
  dials decides whom it calls, see [Dialing](#dialing).
- **A call does not outlive the companion link either.** When USB is lost,
  the owner can no longer end a call. The companion then ends a call that
  an adapter answered, once its link to the owner has been down for a grace
  time that K1 sets. The companion already acts alone in one case, for
  [locking on unplug](companion.md#locking-on-unplug).
- **The helper is a process of its own.** It parses what arrives over the
  radio, as the owner parses what the phone sends over adb. A bug in one
  parser then does not run with the other's privileges, which is the reason
  the [access point](../guide/host-and-phone.md#access-point) is no part of the owner.
