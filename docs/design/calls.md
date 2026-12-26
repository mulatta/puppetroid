# Calls

An adapter sees, answers, places and ends the calls of a phone through the owner,
and gets the audio of a call that it answered or placed.
[The audio link](audio-link.md) brings that audio to the host, and
[the call service](../guide/call-service.md) is the adapter that ships in
this repository.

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

The events of a call that an adapter placed carry the `request` of its
`call.dial`, and no number:

```json
{"event": "dialing", "call": "c9", "request": "0123456789abcdef0123456789abcdef"}
{"event": "active", "call": "c9", "request": "0123456789abcdef0123456789abcdef"}
{"event": "ended", "call": "c9", "why": "remote", "request": "0123456789abcdef0123456789abcdef"}
```

| Field | Content |
| --- | --- |
| `call` | An ID that the companion gives the call when Android hands it over. It holds no number, and a later call never has it again |
| `number` | The other party's number as Android shows it, or null when the call has none, such as a withheld number |
| `request` | The ID that the adapter gave `call.dial`. Only a call that the phone placed for the owner has it |
| `why` | Who ended the call. `adapter` after `call.end`, `remote` when the other party hung up or gave up ringing, `link` when a call that an adapter answered or placed ended because the link between the companion and the owner was down for the grace time, `audio_link` when the owner ended a call that [had lost its audio](#the-audio-of-a-call), `unattended` when the owner ended a call that [no adapter had the audio of](#the-audio-of-a-call), `limit` when the owner ended a placed call that [rang or lasted too long](#dialing), and `other` for any other end, such as a person at the phone or a call that a new link no longer lists |

Every adapter of the device that requires `calls` gets the events. No event tells
of a call that a person dials on the phone, or of a call in an app such as a
messenger, and `call.answer`, `call.end` and `call.audio` know neither. A call that
goes on hold and comes off it stays `active` for the adapters. One
connection holds one call subscription, beside its other subscriptions. An
event is not kept, so an adapter that subscribes late learns of a call that
is on from the first events of its subscription and of nothing that ended
before. A placed call is among them as `dialing` or `active`, with its
`request`.

`call.answer` and `call.end` have the outcomes of a reply: `executed` when
Android took the request, `failed` with a `reason`, and `unknown` when the
link broke, or 30 seconds passed, before the companion's result. `executed`
does not say that the call is active or ended. The adapter waits for the
event.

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

An adapter holds a call once its `call.answer` was not refused. A person may
pick up on the phone while the answer is on its way. The companion then refuses
it, the call has no holder, and the owner carries none of its audio. The answer
goes on when the adapter that asked closes its connection, so the owner learns
of a call that the phone took for an adapter that died.

After `unknown` the adapter holds the call, because the phone may have taken the
answer. When the link broke, the owner carries no audio of the call until the
next link says who answered it. If a person did, the adapter does not hold the
call any more, and `call.audio` answers `not_holder`. A companion that stays
silent for 30 seconds on a link that is up counts as one that took the answer.

`call.end` ends no call that a person answered on the phone. An adapter that takes
a call for its own sends `held`, so that it does not decline one whose answer
never reached the phone. The op waits for an answer of the same call that is on
its way. When the link broke before the answer's result, it gets `not_connected`
until the next link says who answered.

A person may also pick up while an `end` that means to decline is on its way. The
owner says in its request that it declines, and the companion does nothing when
the call does not ring any more or has an answer of the owner. The adapter gets
`not_holder`.

| `reason` | Who decided | What happened |
| --- | --- | --- |
| `not_connected` | The owner | No link to the companion was up, or the link that is up has not said yet who answered the call |
| `unknown_call` | The owner | The owner knows no call of that ID that rang for the adapters, or the call ended. A repeated `call.end` gets this, so it ends nothing else |
| `not_ringing` | The owner | `call.answer` named a call that is already active |
| `not_holder` | The owner | `call.end` named a call that a person answered, or with `held` one that rings and that nobody answered. No call ends |
| `busy` | The owner | `call.answer` named a call while the device has another call that does not only ring, or while another answer or a dial is on its way. A call that a person dials, one on hold, and one of an app count. `call.dial` came while the device has any call, one that rings included, or while an answer or another dial is on its way. The owner sends nothing |
| `no_audio_link` | The owner | The helper stayed absent, the two ends do not report a matching bond, or the link took too long. `call.dial` also gets it on a device without `audioLink` |
| `not_declared` | The owner | `call.dial` came for a device that does not declare `dial` |
| `rejected` | The owner | A `call.end` withdrew the answer before the owner sent it. The `detail` is `withdrawn` |
| `rejected` | The companion | The companion got the request and did not act. `detail` holds its text, such as `unknown call` or `not ringing` |

A call ends whatever happens to the owner. The companion ends a call that an
adapter answered once its link to the owner has been down for 30 seconds,
`call_grace` in
[`contract/internal/companion.json`](../../contract/internal/companion.json). A link that
comes back within that time keeps the call. The companion asks Android again
every 30 seconds while such a call is still on. A call that ended while the link
was down reaches the owner when the next link comes up, with its `why`. The
companion keeps up to 16 such ends. When a new link lists the calls that are
on, the owner ends each call that it knew and that the list leaves out, with
`why` set to `other`. The list also says of each call whether the phone took an
answer of the owner for it, in `answered`.

`puppetroid.adapter.calls` wraps the call ops for an adapter in Python.
`event` returns a `Ringing`, an `Active`, or an `Ended`, and `answer` and
`end` return `Executed`, `Failed`, or `Unknown`. `events` subscribes and
yields the events. `event` and `events` tell of the calls that came in and
skip a placed call, so an adapter that only answers reads what it read
before. `any_event` and `all_events` also return a `Dialing`, a
`DialedActive`, or a `DialedEnded` for a placed call, each with its
`request`. `dial` returns a `Dialed` with the call's ID, a `Failed`, or an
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
| The companion | It looks for another call again, because a person can pick one up after the owner looked. The detail is then `busy` |
| The companion | It checks the shape of the number and of the request again, and that it holds `CALL_PHONE`. The details are `not a number`, `not a request` and `no permission` |

The adapter makes a `request` for each dial: 32 hex digits from a random
source. The companion puts it into the call as a mark, in the bundle
`EXTRA_OUTGOING_CALL_EXTRAS` of `TelecomManager.placeCall`, and Android hands
the bundle back with the call. The companion reports a call with a valid mark
as `dialing` with `request`, and the owner takes a dialed call for its own
only by that mark. A person can dial on the phone a moment before the owner
does. Android then has one call, the person's, and `placeCall` still returns
without an error, so neither the time nor the number tells whose call it is.
On the Android 14 emulator the person's call showed 28 milliseconds after
the dial. The mark reaches the phone's radio software, so a request must say
nothing about the call.

| Outcome of `call.dial` | Meaning |
| --- | --- |
| `executed` with `call` | The phone reported a call with the mark of the request. The adapter holds the call |
| `failed` with a `reason` | No call was placed |
| `unknown` | The link broke, or 10 seconds passed, before a call with the mark showed. The phone may still place the call |

**The owner never dials again by itself.** After `unknown` the adapter must
not send the request again either, because the first one may still become a
call. A call that shows later carries the request, so the adapter knows it
from the `dialing` event and can end it. The owner remembers the last request
that it sent, and a call with that request is held by the adapter that asked.
A call with any other request has no holder: it is one of the owner before
this one, or of an earlier request. Nobody can open its audio, and the owner
ends it as it ends [an answered call of the last owner](#the-audio-of-a-call).

A placed call is `dialing` until Android reports it `active`, and the two
events keep the states apart. **Whether `active` is the moment at which the
other party picks up is not proved.** On the Android 14 emulator `active`
came by itself 2 seconds after the dial, also for a call that nobody picked
up. AOSP's IMS code reports `active` when the network says that the call
started. [The trial on the real phone](../plan/call-api.md) has to show it.
Until then an adapter must not take `active` for a person who listens.

The owner carries the audio of a placed call from `active` on, as for an
answered call, and the clocks of [the audio of a call](#the-audio-of-a-call)
start then. While the call is `dialing`, the adapter may open `call.audio`
and gets no frame. Whether the ringing tone before the pickup reaches the
host on a real phone is not known either.

The device sets two limits, and the owner ends the call with `why` set to
`limit` at each:

| Option | Default | The owner ends the call |
| --- | --- | --- |
| `dial.ring` | 60 seconds | When it has been `dialing` that long |
| `dial.longest` | 3600 seconds | That long after it became `active` |

The companion ends a placed call once its link to the owner has been down
for 30 seconds, as it ends an answered one, also while the call still rings
at the other party.

### When the companion dies during a call

Android binds the in-call service of the default dialer when a call begins,
and it does not bind it again when the service's process dies. This was tried
on the Android 14 emulator with a second app in the dialer's place, and
`InCallController.shouldHandleReconnect` of AOSP says the same. The companion
that starts again therefore lists no call, although the phone still has one.
The owner then does what it does for every call that a list leaves out: it
tells the adapters `ended` with `why` set to `other`, closes the audio, and
records the end. It cannot end the call. The other party hears silence until
he hangs up. An answered call has the same gap.

By AOSP's `InCallController`, Android hands every call to the service again
when it binds the service for the next call. The placed call then shows a
second time, with a new ID and the same `request`, and the owner holds it and
ends it like any placed call. This was not tried.

`spec/call.qnt` has this step for a placed call. Each property that says
that a call ends excuses a call that the companion lost, and without the
excuse the checker finds the call that goes on. Two ways to close the gap
are proposed and not built:

- A second in-call service without a screen, with the app op
  `MANAGE_ONGOING_CALLS`. Android binds such a service again after it died.
  The trial saw the call come back about 70 milliseconds later, with its
  mark. Android 11 has no such service.
- `input keyevent KEYCODE_ENDCALL` over adb, when a new link lists no call
  and the owner knew one of its own. The check `companion` already ends a
  person's call that way. It ends the call in front, whoever placed it, so
  the owner must be sure that the phone has no call of a person.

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

| `reason` | What happened |
| --- | --- |
| `unknown_call` | The owner knows no call of that ID |
| `not_holder` | Another adapter answered the call, or nobody did through the owner |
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
  seconds at 16 kHz, beside what the kernel holds.
- It sends a frame before `start`, or one that is not `audio`, `mark` or
  `clear`.
- A reload takes the claim `calls` from it, moves it to another device, or gives
  it another user. The owner asks [the gate](owner.md#the-socket) for each open audio
  connection when it takes a new config. The audio that has not left is dropped
  at once.

An adapter that closes the connection drops its audio that has not left, so it
waits for a `mark` first. It may open another connection to the call.

The owner ends a call that an adapter holds once the call has had no audio
connection for 10 seconds, so that no call goes on after its adapter died. The
time counts from the moment the call became active, or from the moment its last
audio connection closed. The `ended` event and the audit then say `unattended`.
The rule needs an audio link: a device without `audioLink` keeps such a call.
A call that a person answered on the phone has no holder and is left alone.

An owner that starts during a call learns from the companion's list that the
last owner answered it, and not for which adapter. No adapter can hold that call
again, so it ends after the same 10 seconds. The owner does not give the call
back to the adapter: its audio connection broke with the last owner, and
[the call service](call-service.md#who-ends-a-call) ends such a call by itself.

The audio of a call is in one of three states, which
[`audio.py`](../../src/puppetroid/audio.py) holds:

| State | Meaning | Left when |
| --- | --- | --- |
| No audio yet | The call is not active, or the link brought nothing since it became active | The first `audio` of the link in the active call, a link that drops while the call is active, 10 seconds after the call became active, 10 seconds that it is [left on hold](#a-call-of-a-person-beside-a-held-one), 10 seconds without an audio connection, 30 seconds without the companion's link, or the end of the call |
| Carrying | Audio goes both ways, unless the call waits for a person's call or is on hold | The link drops or brings no `audio` for 10 seconds, the call is left on hold for 10 seconds, 10 seconds pass without an audio connection, the companion's link stays away for 30 seconds, or the call ends |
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
listed the calls, and no call is a person's, also when nobody calls.
[Why the link stays up](audio-link.md#why-the-link-stays-up) has the reason, and says
what happens when somebody uses the phone by hand.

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
connection and ends the call through the companion, as `call.end` does. It does
so only for a call that an adapter holds, so a call that a person answered on
the phone goes on, and not while the call [waits for a person's
call](#a-call-of-a-person-beside-a-held-one). A link that stays up and brings no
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
closed the connection. `play` takes samples of any length, and `mark` and
`clear` send their frames. A write to a closed connection raises
`ConnectionError`.

### A call of a person beside a held one

A person may have a call of his own on the phone while an adapter holds one. He
picks up a second call, dials one, or takes one in an app. The phone then sends the
audio of that call over the same link. A call counts as a person's when it does not
only ring and the owner knows of no adapter that answered it. The companion reports
each kind as soon as Android tells it, see [Calls of a person](#calls-of-a-person).

The owner does one of three things with the call that an adapter holds:

| The held call | When | Audio | What ends it for want of audio |
| --- | --- | --- | --- |
| Carries | The owner knows the calls, none is a person's, the two ends have a bond, and the held call is not on hold | Both ways | A link that drops, or 10 seconds without a chunk |
| Waits | The companion's link is down, a call of a person explains the hold, a person has a call and the held one is not on hold, or the owner knows of no bond that both ends share, because the last run found none or could not read them, or because the helper no longer reports it | None. The holder hears nothing, the link gets silence, and what the adapter sent waits with its marks | Nothing. A link that stops or drops ends no call |
| Is left on hold | It is on hold, and no call of a person explains it any more, also beside an app that only the audio mode shows | None. A chunk does not count, because Android sends some for a call on hold too | 10 seconds in this state |

The 10 seconds begin anew each time the held call goes from one row to another. So a
call that comes off hold has 10 seconds for its first chunk. The lack of an audio
connection ends a held call in each row. The `ended` event says `audio_link` for a
call that was left on hold.

A link that stopped may come back at another rate. The owner then closes the audio
connection, and the adapter opens another one and gets a new `start`.

While the companion's link is down, the owner cannot know whose call is active,
and the audio link may bring the call of a person. So the held call waits from the
moment the owner loses the link until the next link has listed the calls. A short
break leaves the held call up. After 30 seconds without that list, when the companion
ends the call by itself, the owner takes the audio of the call for lost and closes its
audio connection. The adapter then gets `no_audio_link` when it opens another one. If
the next link still lists the call as one that the phone took for an adapter, the
owner ends it, with `why` set to `link`.

The owner knows less than the phone in four cases:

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
- A person's tap comes before Android says that the call is active. A `call.end`
  that arrives in between still finds a ringing call and declines it.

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
  requests `READ_SMS`, `RECEIVE_SMS`, `SEND_SMS` and `CALL_PHONE` only, so it
  gets these four, with the flag `GRANTED_BY_ROLE`, and loses them when the
  role goes. It holds `CALL_PHONE` also on a device that does not declare
  `dial`, and the owner then refuses each `call.dial`.
  On the emulator, a `pm revoke` of the three held after another app was
  installed and one removed.
- Android allows the app op `RUN_ANY_IN_BACKGROUND` for the holder, and makes
  its `DIAL` activities the preferred ones.
- Telecom binds the companion's service for each call. On the emulator,
  `dumpsys telecom` showed Telecom holding the system dialer's in-call
  service apart, as the connection for an emergency call.

Whether a person can still place a call on the phone, an emergency call
among them, and whether a vendor's build gives the role back to its own
dialer, is not checked.

### Calls of a person

The companion reports every call of the phone, so that the owner can keep the audio
of a person's call away from an adapter. It answers, ends, mutes and reroutes none
of an app's, and shows nothing for it.

| Call | How the companion learns of it | What it reports |
| --- | --- | --- |
| Rings, or a person picked it up | Telecom hands it over | `ringing`, then `active` |
| A person dials it | Telecom hands it over when he dials | `dialing`, then `active`, with `dialed` |
| The companion places it for the owner | Telecom hands it over with the mark | `dialing`, then `active`, with `dialed` and `request` |
| Of an app that uses Telecom, which most apps for calls do | Telecom hands it over, because the companion declares `INCLUDE_SELF_MANAGED_CALLS` | The same states, with `app` |
| Of an app that hides its calls from dialers, or uses no Telecom | The audio mode is `MODE_IN_COMMUNICATION`, or a player with the usage `USAGE_VOICE_COMMUNICATION` plays | One call for all of them, `active` with `app` and no number, until neither holds |

The companion looks at the mode and the players only while it is the dialer. Beside a
call that Telecom lists they show the same app a second time, as a call of its own.
Android plays a tone of its own with that usage for about a second after a phone
call. A voice that begins within 2 seconds after one therefore counts only when it
still plays after them.

A `held` line says in `explained` whether a call of a person explains the hold: another
call of Telecom that does not only ring, or a voice that plays. The audio mode does
not, because Android leaves it at the app's while a phone call is on hold.

Android takes a call off hold by itself after a dialed one. After the call of an app,
and after a second incoming one of another account, it did not on the emulator. The
companion then does it with `Call.unhold()`, for a call that it answered for the
owner, when all of this holds for 2 seconds:

- The call that put it on hold was in Telecom's list, and no other call is there.
- No voice plays.
- The audio mode did not change since that call ended. It changes when the call of an
  app that hides begins to ring, and to take the held call off hold would then put
  the app's call on hold, or end it. The companion tries it once and not again.

Android tells of a change of the mode since version 12. On Android 11 the companion
leaves each hold alone.

In the check `companion` on the Android 14 emulator, the answered call was active
2.07 seconds after the call of an app that Telecom listed. The call of an app that
hides, which a person took within the 2 seconds, went on.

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
- `peer` is the adapter that holds the call. A call that nobody answered or
  placed through this owner has none.
- `why` says who ended the call: `adapter`, `remote` for the other party,
  `audio_link` for the owner after the audio link dropped, `unattended` for the
  owner when no adapter took the audio, `link` for the companion after its link
  dropped, or `other`.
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
{"id":2052,"time":1800000004.120,"prev":"sha256:…","kind":"op","peer":"adapter:calls","device":"phone","op":"call.recording","args":{"call":"c7","event":"closed","pcm":"sha256:5f1c…","file":"sha256:9be0…"},"ref":"recording:57","result":"ok","ms":0,"claim":"calls"}
```

- `event` is `closed` when the adapter closed the file, and `exported` each
  time it hands the file to an operator.
- `pcm` is the SHA-256 of the samples that the file decodes to, and `file` the
  SHA-256 of the file. The owner takes `sha256:` and 64 hex digits in lower
  case and refuses anything else. It cannot check either hash, because it
  never sees the file.
- `ref` names the recording in the adapter's store, as the `ref` of an
  `sms.send` names the item of the outbox.

The record is a line of [the audit](audit.md#the-audit), so the chain of the
audit covers the hashes: a file that was changed or swapped later no longer
has the hash of its record, and a record that was removed breaks the chain.
The op touches neither the phone nor a call of the owner, so it answers while
the link to the phone is down, and it names a call that the owner may have
forgotten. It needs the claim `calls`, and the owner refuses it like every op
with a claim [while the audit file takes no record](audit.md#when-the-file-cannot-be-written),
so the adapter sends it again later. A request that got no answer may leave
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
  the link down itself during a person's call, and that ends nothing. See
  [When the link is up](audio-link.md#when-the-link-is-up).
- **The phone serves adapters only.** Nobody takes or places calls on it by hand,
  so the phone stays connected to the host between calls. This was decided after U6.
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
