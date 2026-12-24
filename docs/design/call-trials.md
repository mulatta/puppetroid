# What each step of the calls proved

The calls were built in steps, K0 to K5. Each step says what it proves and
what it does not, and its list holds the checks that passed.
[The plan for calls](../plan/calls.md) and
[the plan for the call API](../plan/call-api.md) hold the steps that are
left.

## K0: the boundary says what the plan does

K0 proves nothing about hardware. It makes the documents say what the
operator decided before any radio is turned on. If K3 finds no Bluetooth
path that works, K0 is taken back together with the plan for calls.

- [x] Depends on: nothing.
- [x] Edits: rule 2 of `docs/design/boundary.md`, in the words under
      [Decisions](calls.md#decisions).
- [x] Edits: the consequences under the rules. The host still has no spare
      path to the phone, and a lost USB cable now also ends an agent's call.
- [x] Edits: "Other radios" under "The phone acts without the host". A phone
      that declares calls has Bluetooth on. The items that stay open under
      [Who can reach a hands-free link](audio-link.md#who-can-reach-a-hands-free-link)
      become items of "What the host does not control".
- [x] Edits: in the audit's plan, a page since removed, the row "A call over
      Bluetooth to the phone" and the Open item about it point to the plan for calls.
      The call goes through the owner and is recorded, once K4b lands.
- [x] Edits: every sentence about a part that is not built says "planned".
- [x] Live: none. `nix build .#checks.<system>.formatting` passes.

## K1: call ops through the companion

K1 proves that the owner sees, answers and ends a call over USB on the
Android 14 emulator, and that the dialer role can be declared. It proves
nothing about audio, because the check has no Bluetooth link. It does not
prove that the real phone's vendor build gives the companion the role and
leaves it there, or what number a forwarded call shows.

| Op | Arguments | Result |
| --- | --- | --- |
| `call.subscribe` | None | `{}`, followed by an event each time a call rings, becomes active, or ends. A `ringing` event carries the call's ID and its number, or null |
| `call.answer` | `call`: the ID from a `ringing` event | `outcome`: `executed`, `failed` with a reason, or `unknown`, as a reply has. The adapter then holds the call |
| `call.end` | `call`, and `held` to end only a call that the adapter holds | `outcome`. On a ringing call it declines. An end names one call, so a repeated end ends nothing else |

The ops need `hello` with an adapter whose `requires` sets `calls`, as the
SMS ops need `sms`.

- [x] Depends on: nothing.
- [x] Builds: in the companion, the service through which Android hands a
      default dialer its calls, and whatever else Android asks of an app
      before it grants the role. K1 records that list. The companion draws
      as little of a call screen as Android allows.
- [x] Builds: link messages for a call's state, for answer and for end, with
      one result line for each request. The link's `version` rises, and
      `contract/internal/companion.json` gains an example of each line.
- [x] Builds: the device option `calls` and a resource for a default role.
      With `calls`, the owner installs the companion and gives it the dialer
      role. Without it, the owner takes the role away. How adb reads and
      sets the role is checked on the emulator first.
- [x] Builds: the three ops in `contract/public/owner.json`, with a peer class for
      adapters that require `calls`, and no write turn.
- [x] Builds: the `call` record of [The record](calls.md#the-record), without the
      audio counts. The number reaches neither sink in clear.
- [x] Builds: the owner refuses `call.answer` while another call of the
      device is active.
- [x] Builds: the companion ends an answered call once its link has been
      down for the grace time.
- [x] Builds: `puppetroid.adapter.calls`, a library over the ops with typed
      events, beside `adapter.sms`. It knows nothing of audio or of a model.
- [x] Edits: the design gains the call ops, the `calls` option, the
      role resource and the `call` record.
- [x] Unit: a fake companion drives each op and each outcome. An adapter
      without `requires.calls` is refused by every call op. The contract checks
      pass on both sides. A module evaluation test shows that `calls = false`
      takes the role away. A hand-made number appears in neither sink. A
      second answer is refused.
- [x] Live, in a VM check `calls` on the emulator: the emulator console's
      `gsm call` places an incoming call. The test adapter gets `ringing`
      with the number, answers, gets `active`, ends, and gets `ended`. A
      call that the console cancels ends with the other party as `why`. A
      ringing call is declined. A link that the check breaks during a call
      ends the call after the grace time.
- [x] Live: during a ringing call and an active call, the taps of another
      adapter's lease still reach the app under the lease.
- [x] Live: with `dnd = "none"`, a call still reaches the companion.
- [x] Measure: the time from the console's call to the `ringing` event, and
      from `call.answer` to `active`. In the check `calls`, the median of 5
      calls was 0.187 seconds from the console's call to `ringing`, and 0.145
      seconds from `call.answer` to `active`.

## K2: the host's Bluetooth, without the phone

K2 proves that NixOS can bring the onboard chip up by declaration, with an
address of its own and SCO routed to the host. It does not prove that audio
flows, which needs a peer. It does not prove how the chip and the access
point share the radio under load. No phone takes part, and nothing pairs.

- [x] Depends on: K0.
- [x] Builds, in dots: BlueZ's service on the phone's host, not
      discoverable and not pairable, with every built-in plugin excluded.
      The controller stays powered off at boot; whoever pairs in K3 powers
      it on.
- [x] Builds: the controller address. The chip comes up with its own
      public address, which the firmware sets, so no file and no
      management command at boot is needed. Whether it stays the same
      across reboots is not yet read.
- [x] Builds: a device tree overlay that sets `brcm,bt-pcm-int-params` to
      `01 02 00 01 01`, so that SCO goes to the host, with a build check
      that every device tree of the host carries it.
- [x] Builds: a D-Bus policy that lets only root and the owner's user call
      `org.bluez`. An added policy file read after BlueZ's own closes what
      BlueZ's file opens, since in dbus-broker the last matching rule wins;
      a build check holds that order.
- [x] Live: the deployed host shows the controller, unblocked and powered
      off, and the overlay's value in the running device tree.
- [x] Live: a user that is neither root nor the owner's gets `Access denied`
      for any call to `org.bluez`, and the adapters' units allow only
      `AF_INET`, `AF_INET6` and `AF_UNIX`, so they cannot create a Bluetooth
      socket.
- [x] Measure: none. K3 measures.

If the onboard chip takes no address or no routing, K2 is done again for a
USB dongle, and the rest of the plan uses the dongle.

## K3: the prototype on the real phone

K3 answers the hardware questions with the fastest existing stack. It proves
what its table lists, for one phone and one host. It proves nothing about
the product's code, and nothing about how well an
agent talks. Each row needs the real phone and the operator's approval.

The prototype's stack has a dial API: BlueALSA's `RFCOMM1` interface, and
`bluealsa-rfcomm` over it, send any AT command to the phone. Only a bus
policy that lets root alone reach BlueALSA fences it. So the operator is
present for each run, and nothing dials through that API. The prototype is
not packaged in puppetroid.

K3 is closed after its first call. The product's stack replaces the prototype, so
[U7](#k4b-the-helper-and-the-bond) runs P6 and P8 to P10 on that stack and measures
the time of P7.

The operator approves each of these before its row runs:

- Bluetooth on for the phone, which changes its declaration.
- The bond, which stays on the phone and on the host.
- The dialer role on the real phone.
- Each test call over the SIM, the hour-long one among them.
- The carrier's forwarding setting.

The table is the prototype's pass list. K2 comes before every row. K1 comes
before P10, and before the run of P7 in which the companion answers.

| ID | Question | Passes when |
| --- | --- | --- |
| P1 | Does SCO reach the host on this chip under NixOS | The controller's SCO counters rise in both directions during a call. The row records whether K2's overlay was needed |
| P2 | Does the phone pair with the host as a hands-free device and nothing more | The phone's settings for the host show the call profile only. No contact or message access is on |
| P3 | Does the hands-free handshake finish | The features the phone reports, its indicators, and one caller's number are recorded |
| P4 | Does audio flow both ways | Thirty seconds of the other party's voice are captured and played back. A tone that the host sends is heard on the other party's phone |
| P5 | Which codec | The call works with the narrowband codec. The row records whether the phone offers codec negotiation, and so the wideband codec |
| P6 | Is an hour stable | Over a 60 minute call: the count of SCO drops, the frames received against the frames expected, and the errors on the AT channel. Measured while the access point and adb are in use |
| P7 | Does the audio come to the host when the companion answers | After `call.answer`, SCO comes up without a tap on the phone. The row records the time from the answer to the first frame. Before K1 lands, a person answers on the screen |
| P8 | Does the link come back | After a restart of the phone, of the host, and of BlueZ, and after the phone was out of range: the time until the handshake finishes again |
| P9 | Is an adapter's user refused | As an adapter's user, in its unit: a SCO socket, an RFCOMM socket, a call to `org.bluez` and a call to the prototype stack's own API each fail while the link is up |
| P10 | What happens when the link drops in a call | The host's Bluetooth is turned off during a call. The row records where the phone sends the audio, and that the owner ends the call through the companion |
| P11 | Can the owner check the pairing | The owner reads the passkey on the host and the one on the phone's pairing dialog, in a lease, and compares them |

- [x] Depends on: K1 and K2.
- [x] Builds: nothing that is kept.
- [x] Live: P1 to P5 and P11, with the results and the gaps under
      [What the first call showed](#what-the-first-call-showed).
- [x] Measure: whether reconcile can read the phone's list of bonds, and
      which command turns the phone's Bluetooth on and reads it back.
      `dumpsys bluetooth_manager`, `cmd bluetooth_manager enable`, and
      `settings get global bluetooth_on`, all three on Android 14.
- [x] Result: the stack is chosen, in [The stack](audio-link.md#the-stack).

## The first call of K3 decides

P11, P2, P3, P1, P4 and P5 need one pairing and one short call. They say
whether the onboard chip carries the audio at all, and at which rate. K4b
started after them. The hour of P6, the restarts of P8 and the carrier's
forwarding moved to U7.

### What the first call showed

One call of 30 seconds, on BlueALSA 4.3.1 and BlueZ 5.87 with K2's overlay in
place. The other party counted aloud and then listened.

| ID | Result |
| --- | --- |
| P11 | Passed. The passkey was read from the pairing dialog in a lease, and it matched the host's |
| P2 | Passed. The phone shows the call profile only, and no contact or message access |
| P3 | The handshake finished. The caller's number was not recorded, because BlueALSA does not ask for it |
| P1 | Passed. The SCO counters rose both ways. A call without the overlay was not tried |
| P4 | Passed. The other party's voice arrived, with silence while they only listened. They heard three spoken sentences clearly. Only levels were recorded, so the received voice was not listened to |
| P5 | The phone offered codec negotiation and the call used mSBC at 16 kHz. CVSD alone was not tried |

The host received 30 seconds of samples in the 30 seconds, and five gaps in
the numbering of the mSBC packets were logged. Two rows are answered in part.
For P7, SCO came up without a tap when a key event answered the call. For P8,
the link was still down when it was looked at after a restart of the phone, and
a connect from the host brought it back. The helper has to connect by itself.

### Why not over adb

A program in the phone's adb shell can open Android's tracks for call audio,
but on this phone they do not work.

- In the normal call mode the program's sound played to the telephony device
  without an error, and the other party did not hear it. The recording mixes
  the other party with the phone's microphone.
- `MODE_CALL_REDIRECT` during a call broke the phone's voice device. The audio
  layer logged that the device was busy, no voice left the phone, and the
  carrier ended the call after about 10 seconds. Each later call failed the same
  way until the phone was restarted.

So nothing in puppetroid sets `MODE_CALL_REDIRECT`.

## The audio of a call in the owner

An adapter that answered a call opens a second connection to `owner.sock`,
says `hello`, and sends `call.audio` with the ID of the call. After the
answer `executed` the connection carries frames and no JSON lines. Two other
shapes were left out. Audio as base64 in the JSON lines makes each 20
milliseconds of a call an op, and holds up the answers beside it. A socket pair
whose end the owner hands over needs file descriptors in the protocol, which an
adapter in another language may not be able to take.

A frame is one byte of kind, two bytes of length in network order, and the
payload.

| Kind | Direction | Payload |
| --- | --- | --- |
| `start` | Owner to adapter | The rate as JSON, `{"rate": 8000}`. The first frame, sent when the audio link carries the call |
| `audio` | Both | 16-bit little-endian samples, one channel, a whole number of samples |
| `mark` | Both | A name of at most 64 bytes. The owner sends it back when the audio before it has left |
| `clear` | Adapter to owner | Empty. Drops the audio that has not left, and sends back each mark in it |

- The owner sends the audio link one chunk for each chunk that it gets from it,
  of the same size, and silence where the adapter gave nothing. The link is the
  clock, so the owner keeps no timer for audio.
- The owner holds at most 60 seconds of audio that has not left. An adapter that
  sends more loses the connection. No audio is dropped in silence.
- An adapter that reads too slowly loses the connection too.
- `call.audio` fails with `unknown_call`, with `not_holder` when another
  adapter answered the call or nobody did, with `busy` when the call has an
  audio connection already, and with `no_audio_link` when no helper is
  connected.
- The connection closes when the call ends. When the adapter closes it, the call
  goes on, and the adapter has 10 seconds to open another one. The owner then ends
  the call as `unattended`.
- The owner ends an answered call when the audio link drops, and when the link
  carries no audio for 10 seconds while the call is active. This holds on a device
  that declares the audio link. Without it, a call keeps today's rules.

The helper is the other end. It connects to a socket of its own that only its
user may open, and speaks the same frames: `start` when SCO is up, `audio` both
ways, and a `stop` frame when SCO is down. The owner checks the peer's user. K4a
builds the owner's side and a fake helper for the tests. K4b builds the helper.

## K4a: `call.audio` in the owner

- [x] Depends on: K1.
- [x] Builds: the frames, `call.audio` in `contract/public/owner.json`, the helper's
      socket, and the end of a call without audio, as the section above says.
- [x] Builds: `puppetroid.adapter.calls` opens the audio of a call and reads and
      writes frames.
- [x] Builds: the bytes of each direction in the `call` record. No record and no
      log line holds audio.
- [x] Builds: a model of a call in `spec/`: ringing, active, ended, with the
      exits for a lost link. Audio flows only to the holder of an active call,
      and an active call without an audio link ends.
- [x] Unit: against a fake helper. Another adapter is refused. What each side
      sent arrives whole and in order. `clear` ends a long tone, and each mark
      comes back once. A dropped audio link sends one `end` to the companion. A
      hand-made byte pattern in the audio appears in neither sink of the audit.
- [x] Measure: the delay that the owner adds in each direction, and its CPU time
      during a call. [The audio of a call](calls.md#the-audio-of-a-call) has
      the numbers, which are not from the phone's host.

## K4b: the helper and the bond

K4b proves that the audio of a call reaches an adapter through the owner and
by no other way, on the one phone and the one host. It does not prove that
a voice model understands the audio, or that another phone model behaves the
same. [The audio link](audio-link.md) is its design.

Each unit below is one change that ends in a check. U1 to U6 need no phone.

- [x] Depends on: K4a, and the first call of K3.
- [x] Decides: the stack, in [The stack](audio-link.md#the-stack). The helper depends on
      `dbus-fast` and is a unit of its own.
- [x] Builds: a model of the link in `spec/audio_link.qnt` and one of the
      pairing in `spec/pairing.qnt`. The [prototype trials](audio-link.md#what-the-prototype-showed)
      tested the stack before U1.

U1 to U3 bring the link up.

- [x] U1, the VM check `audio-link`: the fake phone and `btvirt` as packages of
      the checks. The check pairs the fake phone with BlueZ by hand and hears a
      tone through BlueALSA, so the later units have something to run against.
- [x] U2, the module: `audioLink.enable`, BlueZ and BlueALSA with their sandbox
      and the D-Bus policy, moved from dots into puppetroid's module. The check
      shows that every user but the helper's is refused by BlueALSA, that
      `RFCOMM1` is closed to all, and that the helper opens no Bluetooth socket.
      `sandbox.nix` gets `~io_uring_setup:EPERM`, and the check shows that a unit
      with it opens no Bluetooth socket through `io_uring` either.
- [x] U3, the helper: the states of the link, the samples, the frame `tell` and
      the watchdog. It sends no command, and a second instance does not start. It
      exits when BlueZ goes away, and systemd starts it again. The controller is
      off while the owner wants no link, 10 seconds after the owner last said that
      it wants one, and whenever no helper runs. The owner of this unit repeats
      the wish that it holds and does not compute it anew. No product code may
      want the link up before U5 compares the bonded address with the phone's own,
      because until then the bond of a stranger that a dead helper left is taken
      for the phone. A window takes the confirmed phone only. The check runs the
      handshake against the fake phone, with a link that drops, with a phone that
      stops answering in the handshake, and with each part killed and stopped. The
      link comes up for the next call after each of them.

U4 to U6 give the link to the owner.

- [x] U4a, the calls of a person. The companion reports a call that a person dials,
      one that is on hold and whether a person's call explains it, and the calls of
      apps, and it answers and ends none of an app. It takes a call off hold when the
      listed call of a person is gone for 2 seconds and the audio mode did not
      change. Its lines about calls pass the files that wait in the queue of the
      link. The owner carries nothing for a held call that waits or is on hold, ends
      one that is left on hold, and ends none because the link stops during a person's
      call. Unit tests check the owner's part, and `spec/call.qnt` has the dialed call
      and the hold. The VM checks `companion` and `calls` show each of these:
      - A dialed call and the call of a test app are reported before they are active.
      - A call on hold with chunks that go on ends 10 seconds after the person's
        call, and so does one without chunks and one whose link the owner keeps
        down.
      - A call that comes off hold within the 10 seconds goes on, and has 10 seconds
        again for its first chunk.
      - No clock runs while a person's call is listed or an app's voice plays, and
        an audio mode alone does not stop it.
      - The companion takes the call off hold after the call of a test app that
        Telecom lists. It leaves the hold alone after one that hides, while the test
        app still has its call, and when a hidden call begins within the 2 seconds.
      - A tone within 2 seconds after a phone call is reported as no app's call, and
        a voice that goes on is.
- [x] U4b, the wish for the link from all known calls, repeated and computed anew
      every 3 seconds, `call.answer` that reserves the call and waits for the link, a
      `call.end` that withdraws it, the test of the link, and the records of the audio
      link and its audio. A host gets U4b only together with U5. Unit tests check
      each, and `spec/call.qnt` models the wait.
- [x] U5, the declaration: a device that declares the audio link has Bluetooth on
      and is bonded to its host. The declaration says that a bond exists and never
      holds its key. Both sides make the key when they pair, and the phone takes
      none from outside without root. The key stays in BlueZ's state on the host.
      Reconcile turns Bluetooth on. It reports a missing bond, bonds that it could
      not read, a host without a controller among them, a bond with any device but
      the host, and contact or message access that is on for the host. The owner
      compares the address of the helper's phone with the phone's own, and wants no
      link while they differ or the bonds of either side cannot be read. A new
      `tell` says that the helper removed the bond of a stranger, and the audit
      records it. Unit tests check each finding.
- [x] U6, the pairing, as an action of reconcile that runs only when the bond is
      missing. The owner makes the host pairable for a limited time, opens the
      phone's Bluetooth settings under the write turn, picks the host, and
      confirms on both sides only when the passkeys match, as P11 did by hand.
      The host is not pairable at any other time. The texts of the settings
      screen belong to the vendor's build, so a screen that does not match is a
      finding and not a guess. Unit tests show that a passkey that differs is
      refused on both sides, that a dialog without a node for the passkey is
      refused whatever name it shows, that a dialog that changed before the tap is
      refused, that an answer for one passkey confirms no
      other, and that a bond that exists or that could not be read starts no
      pairing. The VM check `audio-bond` pairs with the Android 14 emulator
      twice, once with no bond and again after only the host loses its bond.
      A nearby device has the host's name followed by six digits. The check
      verifies the route when a person answers or dials, when the adapter
      answers and when an app call puts the adapter's call on hold.

## K5: the call service

- [x] Builds: an adapter with its own user, the claim `calls`, and a token for
      each client. It follows `call.subscribe`, and answers and ends calls.
- [x] Builds: `calls allow <number>`, `calls deny` and `calls list` on the host. A
      call from a number that is not allowed reaches no client.
- [x] Builds: the longest time of a call as a host option, 3 minutes by default.
- [x] Builds, in the owner: the end of a call that has no audio connection, as
      [the WebSocket](../plan/call-api.md#the-websocket) says, with a `why` of its own, and in
      `spec/call.qnt`.
- [x] Builds: the WebSocket, with every message of [the table](../plan/call-api.md#the-websocket)
      but `answered`, which K7 builds, because the client of an incoming call
      answers it itself.
- [x] Decides: which WebSocket library the service depends on. It is `aiohttp`,
      for the reasons in [The library](call-service.md#the-library). The owner and the chat
      adapters stay without a dependency.
- [x] Unit: another client gets neither the audio nor the call. A WebSocket that
      closes ends the call after the time to open it again, and one that opens in
      time keeps it. A full buffer closes the WebSocket.
- [x] Unit: a log and an audit record hold no audio and no number in clear.
