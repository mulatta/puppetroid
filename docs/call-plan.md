# Plan: calls answered by an agent

At the end, a call to the operator's own number that the operator does not
answer, or declines, is forwarded by the carrier to this phone's number, and
an agent answers it. The agent handles part of the conversation and then ends
the call, continues it, or hands it back to the operator. The phone uses its
own SIM and its own number. No SIP account and no VoIP number takes part.

Every part of a call goes through the owner. An adapter sees a ringing call
with its number, answers it and ends it through ops, and the owner sends each
op to the companion over USB. The audio of the call crosses a Bluetooth
hands-free link between the phone and the host. This plan calls that link the
audio link. The owner holds the audio link, declares it and audits it. An
adapter gets the audio from the owner and never opens the audio link or a
Bluetooth socket. The owner sends no operation over the audio link.

```text
 caller ─▶ carrier ─▶ the operator's number, unanswered or declined
                         └─ forwarded ─▶ this phone's SIM

                                      ┌─ USB ─▶ companion, default dialer:
 call service  ─▶ owner.sock ─▶ owner ┤          see, answer, end
   call.* ops, and the audio          └─ helper ◀─ Bluetooth ─▶ phone:
                                                 audio both ways. No
                                                 call operation
```

The audit holds, for each call, its start and end, its duration, the other
party's number as a keyed hash, the adapter that took it, and how many bytes
of audio went each way. It never holds the audio.

K0, K1 and K4a are built, and K2 is built and deployed with three live checks
left. K3 is closed. Its first call carried the audio both ways over Bluetooth, see
[What the first call showed](#what-the-first-call-showed). K4b is designed in
[audio-link.md](audio-link.md). Its units U1 to U6 are built and checked in VMs.
U7, on the real phone, is next.

[The audit](design.md#the-audit) records every op, so the first call an agent
answers is already audited. The adapter is [the call service](calls.md), with its
own user and its own `requires`. The agent is a client of its API and holds no
lease.

## Decisions

The operator made these. The plan does not reopen them.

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
  takes the ring signal and the number is [open](#open).
- **A call does not outlive the audio link.** When the audio link drops
  during a call, the owner ends the call through the companion. The owner takes
  the link down itself during a person's call, and that ends nothing. See
  [When the link is up](audio-link.md#when-the-link-is-up).
- **The phone serves adapters only.** Nobody takes or places calls on it by hand,
  so the phone stays connected to the host between calls. This was decided after U6.
  The units below up to U6 were built with a link that came up for each call.
  [Why the link stays up](audio-link.md#why-the-link-stays-up) has the reason and the
  price.
- **Rule 2 of [boundary.md](boundary.md) changes.** Its second sentence
  becomes "Every operation on the phone starts on the host and travels over
  USB. Call audio alone travels over a Bluetooth link that the owner holds,
  declares and audits, and no operation is sent over it." K0 makes the
  change.
- **The audit never holds audio.** It holds what the opening lists.
- **BlueALSA on BlueZ is the stack, behind our own helper.** See
  [The stack](#the-stack).
- **BlueZ is shared with the host.** That is preferred to a controller
  that one process takes whole. A dedicated USB Bluetooth dongle is the
  fallback, for stronger isolation and for an onboard chip that fails K2 or
  K3.
- **Hand-back and the agent's behaviour stay open.** Their questions are in
  [Open](#open). The operator decides the legal ones.

The plan adds these, and the operator has not confirmed them.

- **Call ops take no write turn.** A call lasts minutes, and it does not
  touch the screen. A lease or a reconcile run goes on beside it. This is
  the first case of "one turn per kind of work" in the
  [open decisions](design.md#open-decisions) of the design.
- **A call has one holder.** The adapter whose `call.answer` ran holds the
  call. Only the holder gets its audio. One adapter of a device may require
  `calls`, and Nix evaluation fails on a second. K1 did not build that
  check. [A claim](design.md#the-socket) replaces it: several adapters may
  require `calls`, and the owner's gate refuses `call.answer` and `call.end`
  to every adapter but the one that claims `calls`. Nix evaluation fails
  when two adapters of one device claim it, so a device has one claimant.
- **No op of this plan dials.** The operator asked for outgoing calls later.
  [call-api-plan.md](call-api-plan.md) adds `call.dial` in K7. It goes over USB
  through the companion, and only to a number that the operator allowed.
- **A call does not outlive the companion link either.** When USB is lost,
  the owner can no longer end a call. The companion then ends a call that
  an adapter answered, once its link to the owner has been down for a grace
  time that K1 sets. The companion already acts alone in one case, for
  [locking on unplug](design.md#locking-on-unplug).
- **The helper is a process of its own.** It parses what arrives over the
  radio, as the owner parses what the phone sends over adb. A bug in one
  parser then does not run with the other's privileges, which is the reason
  the [access point](design.md#access-point) is no part of the owner.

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
- The chip's default SCO routing is unverified, so this plan does not rely on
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
[Who can reach the link](audio-link.md#who-can-reach-the-link) says what is left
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
[boundary.md](boundary.md).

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
the pairing without the comparison, and this plan does not. The owner can read
the phone's side of the passkey from the pairing dialog in a lease, as P11
showed.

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
[audio-link.md](audio-link.md) has the design, the trials, and the choices that
the operator may take another way.

## Order

| ID | Repository | Change | Depends on | Real phone, with approval |
| --- | --- | --- | --- | --- |
| K0 | puppetroid | Rule 2 of `boundary.md` | | No |
| K1 | puppetroid | Call ops through the companion, with the dialer role | | No. The emulator |
| K2 | dots | The host's Bluetooth on NixOS, without the phone | K0 | No. The operator deploys the host |
| K3 | dots, removed after | The prototype on an existing stack. Closed after its first call | K1, K2 | Yes, every row |
| K4a | puppetroid | `call.audio` in the owner, against a fake audio link | K1 | No |
| K4b | puppetroid | The helper, the bond and the module | K4a, and the first call of K3 | Yes, for U7 |
| K5 | puppetroid | The call service, in [call-api-plan.md](call-api-plan.md) | K4b | Yes |
| K6 | not decided | Handing a call back to the operator | K9 of [call-api-plan.md](call-api-plan.md#order) | Yes |

K0 and K1 branch from trunk and do not wait for each other. K2 waits for K0,
so that the host turns a radio on only after the boundary allows it. K3 needs
K2's host, and K1 for the rows in which the companion answers and ends a
call. Its other rows start once K2 is deployed, with a person who answers on
the phone's screen. K2 changes dots, and the operator deploys it.

## The record

A `call` record is written when a call rings or is dialed, when it becomes
active, whoever answered it, and when it ends. The values below are made by
hand.

```json
{"id":2051,"time":1800000000.000,"prev":"sha256:…","kind":"call","device":"phone","event":"ended","call":"c7","number":"h:a3f9…","peer":"adapter:calls","why":"adapter","ms":184200,"audio_in":2947200,"audio_out":2947200}
```

- `number` is the keyed hash of the other party's number, the same hash that
  `audit find` computes. A call without a number has no `number`.
- `peer` is the adapter that holds the call. A call that nobody answered has
  none.
- `why` says who ended the call: `adapter`, `remote` for the other party,
  `audio_link` for the owner after the audio link dropped, `unattended` for the
  owner when no adapter took the audio, `link` for the companion after its link
  dropped, or `other`.
- `ms` is the time from the answer to the end.
- `audio_in` and `audio_out` count the bytes of audio from the phone and to
  it. The narrowband codec, as 16-bit samples at 8 kHz, gives 16,000 bytes a
  second each way.

`call.answer` and `call.end` are ops, so each also leaves an `op` record. K4b
adds a record for the audio link coming up and closing, as the companion link
has, one for its audio that starts and stops, and one for each pairing.
[What the audit holds](audio-link.md#what-the-audit-holds) lists them.

## K0: the boundary says what the plan does

K0 proves nothing about hardware. It makes the documents say what the
operator decided before any radio is turned on. If K3 finds no Bluetooth
path that works, K0 is taken back together with this plan.

- [x] Depends on: nothing.
- [x] Edits: rule 2 of `docs/boundary.md`, in the words under
      [Decisions](#decisions).
- [x] Edits: the consequences under the rules. The host still has no spare
      path to the phone, and a lost USB cable now also ends an agent's call.
- [x] Edits: "Other radios" under "The phone acts without the host". A phone
      that declares calls has Bluetooth on. The items that stay open under
      [Who can reach a hands-free link](#who-can-reach-a-hands-free-link)
      become items of "What the host does not control".
- [x] Edits: in the audit's plan, a page since removed, the row "A call over
      Bluetooth to the phone" and the Open item about it point to this plan.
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
- [x] Builds: the `call` record of [The record](#the-record), without the
      audio counts. The number reaches neither sink in clear.
- [x] Builds: the owner refuses `call.answer` while another call of the
      device is active.
- [x] Builds: the companion ends an answered call once its link has been
      down for the grace time.
- [x] Builds: `puppetroid.adapter.calls`, a library over the ops with typed
      events, beside `adapter.sms`. It knows nothing of audio or of a model.
- [x] Edits: `docs/design.md` gains the call ops, the `calls` option, the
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
- [ ] Live: the controller shows the same address after two reboots.
- [ ] Live: the SCO routing is read back from the chip, if the chip answers
      such a read. It needs a raw HCI socket, so root. If the chip does not
      answer, K2 says so, and P1 of K3 is the only evidence.
- [x] Live: a user that is neither root nor the owner's gets `Access denied`
      for any call to `org.bluez`, and the adapters' units allow only
      `AF_INET`, `AF_INET6` and `AF_UNIX`, so they cannot create a Bluetooth
      socket.
- [ ] Live: with the controller powered, the phone still reaches the
      network through the access point, and the owner still reaches the
      phone over USB.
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
- [x] Result: the stack is chosen, in [The stack](#the-stack).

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
      during a call. [The audio of a call](design.md#the-audio-of-a-call) has
      the numbers, which are not from the phone's host.

## K4b: the helper and the bond

K4b proves that the audio of a call reaches an adapter through the owner and
by no other way, on the one phone and the one host. It does not prove that
a voice model understands the audio, or that another phone model behaves the
same. [audio-link.md](audio-link.md) is its design.

Each unit below is one change that ends in a check. U1 to U6 need no phone.

- [x] Depends on: K4a, and the first call of K3.
- [x] Decides: the stack, in [The stack](#the-stack). The helper depends on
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

U7 is on the real phone, with approval.

- [ ] U7: the owner makes the bond through the vendor's screens, and the contact
      and message access of the host is off after it.
- [ ] U7: the operator calls the phone from another phone. A test adapter answers
      and plays a tone, which the operator hears. What the operator says is
      checked as byte counts only.
- [ ] U7: P9 and P10 of K3 again, on the product's stack. A call that a person
      answers on the phone has its audio on the phone, and so have one that a person
      dials and one that he takes in an app during a held call.
- [ ] U7, look at what the companion reports on this build: in a phone call alone, and
      when a second call rings, no call of an app. After an app's call, the end of it
      within a second, and the held call off hold.
- [ ] U7, measure: the time from `call.answer` to audio, how long the phone rings
      before the carrier gives up, and the time that the host's controller needs to
      start. They set the limit of an answer. The SCO routing of the host's chip is
      checked after a second start of the controller too.
- [ ] U7, measure: the frames lost over an hour, which decides whether BlueALSA
      stays. The access point and adb are in use during the call.
- [ ] U7: P8 of K3 on the product's stack. After a restart of the phone, of the
      host, and of BlueZ, and after the phone was out of range, the link is ready again
      by itself. Measure the time until it is.
- [ ] U7, measure: a day without calls. Whether the phone or its power saving drops the
      link, how soon it is back, and what the link costs the battery.
- [ ] U7, measure: the time that the Bluetooth link alone adds to the audio in each
      direction. The limit of [K5](call-api-plan.md#k5-the-call-service) is set from
      it.
- [ ] U7, measure: what a forwarded call shows as its number, and whether anything
      marks it as forwarded. The operator sets the carrier's forwarding.

## K5 and K7 to K9: the API, dialing and the agent

These tasks are in [call-api-plan.md](call-api-plan.md). The adapter that holds
the claim `calls` serves an API to clients on the network, and the agent is one
of these clients. The voice model therefore runs outside the adapter.

## K6: handing a call back

K6 is not designed. Its three candidates are in [Open](#open), and the
operator picks one. Only the first needs nothing beyond K9.

- [ ] Depends on: K9, and the operator's choice.

## Open

- **How a call goes back to the operator.** Three candidates:
  - The agent ends the call with a summary for the operator and a promise
    to the caller that the operator calls back. Nothing new on the phone.
    The caller waits.
  - A three-way call through the carrier. The phone calls the operator and
    joins the two calls. It needs `call.dial` of K7, an op that joins two
    calls, and the carrier's conference service on this SIM, which is unverified.
    A call to the operator's number that the operator does not answer would
    itself be forwarded to this phone. Inferred.
  - The adapter bridges the audio to the operator over another channel. The
    call stays on the audio link for the whole conversation, and the
    operator needs a client for that channel.
- **The ring signal and the caller's number over Bluetooth.** BlueALSA hands
  them out only over the interface that also dials, so the owner takes neither.
  See [Choices](audio-link.md#choices).
- **The chip's default SCO routing**, and whether the chip answers a read
  of it.
- **Whether the vendor's build moves a call to the phone when the link goes**, as
  Android 14 does on the emulator.
- **Whether the phone and the chip are patched** against the published
  attacks on classic Bluetooth's session key.
- **Whether the narrowband codec is enough for a voice model.** The phone offers
  the wideband codec, so this matters for another phone only.
- **What the dialer role changes for a person at the phone.** The
  companion's call screen, or none, replaces the vendor's. Whether a person
  can still place a call, an emergency call among them, and whether the
  vendor's build gives the role back to its own dialer, are unverified.
- **A second call during a call.** K1 refuses a second answer. Whether the
  second caller hears a busy signal, rings on, or is forwarded again is the
  carrier's behaviour and is unverified.
- **Where a call goes when this phone does not answer**, such as while the
  owner is down. The carrier decides, and what it does is unverified.
- **Which calls the agent answers.** Whether a forwarded call can be told
  from a call to this phone's own number is measured in U7.
- **The agent.** Which realtime voice model. How the agent's own voice is
  kept from coming back to it as the caller's. How a caller interrupts it.
  What the agent may say and promise.
- **Notice and the law.** Whether and how a caller is told that an agent
  answers, whether the call may be recorded or transcribed, and whether the
  caller's voice may go to a model's vendor. The operator decides.
- **How the operator learns of a call.** By SMS to the operator's own number, as
  [K9](call-api-plan.md#k9-the-agent) says. A KakaoTalk message needs a
  notification to reply to, so it cannot be the first message.
