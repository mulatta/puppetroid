# The audio link

The audio link brings the audio of the phone's calls to the owner over
Bluetooth. This document is the design for K4b of
[call-plan.md](call-plan.md#k4b-the-helper-and-the-bond). The owner's end is
built, and [design.md](design.md#the-audio-of-a-call) describes it. The rest is
designed here and not built. The plan has the
[order of the units](call-plan.md#k4b-the-helper-and-the-bond).

A device declares the link. The owner then keeps the phone's Bluetooth on, keeps
the phone bonded to its host and to nothing else, and brings the link back after
a restart of either side. An adapter that answered a call gets its audio. A
person who answered a call on the phone gets the audio on the phone.

Each claim below about BlueZ, BlueALSA, or Android was tried in a VM, unless it
says otherwise. [What the prototype showed](#what-the-prototype-showed) lists the
trials.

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
| `puppetroid serve`, the owner | `puppetroid` | Decides: which call has audio, when to pair, whether the passkeys match | No |
| `puppetroid-audio.service`, the helper | `puppetroid-audio` | Keeps the link as the owner wants it, answers BlueZ's pairing questions, and moves samples | No |
| `puppetroid-bluealsa.service`, BlueALSA 4.3.1 | `puppetroid-bluealsa` | Speaks the hands-free profile, holds the AT channel and SCO, codes mSBC | Yes, with no capability |
| `bluetooth.service`, BlueZ 5.87 | root | Holds the controller, the bond and its key | Yes |

SCO is the Bluetooth channel that carries the samples of a call. The AT channel
carries the hands-free commands.

One host has one audio link, because one controller serves it. Nix evaluation
fails when two devices of a host declare one.

The helper is a unit of its own and no child of the owner. A child would share
the owner's user, and then the owner's user could call BlueZ.

### The helper cannot dial

The helper sends no command to the phone. The sandbox and the bus enforce it:

- Its unit allows the address family `AF_UNIX` only, so it opens no Bluetooth
  socket.
- The bus policy allows it five interfaces of BlueZ and three of BlueALSA.
  `org.bluez.ProfileManager1`, which hands out an AT channel, and
  `org.bluealsa.RFCOMM1`, which sends any AT command, are not among them. The bus
  also refuses a call to them that names no interface.

BlueALSA itself sends the commands of the handshake, the volume, the codec, and
the battery level. It has code for no other command.

### The D-Bus client

The owner has no dependency and needs none here. The helper is a package of its
own, `puppetroid-audio`, and depends on `dbus-fast`. The library adds 3.3 MiB
and needs Python and glibc only. A client of our own would have to pass file
descriptors, serve BlueZ's agent, and parse any signature, and we would keep
that code. `jeepney` is smaller, and its asyncio side was not tried with file
descriptors.

The helper learns everything from bus signals:

| Signal | Meaning |
| --- | --- |
| `InterfacesAdded` with `org.bluealsa.PCM1` | The phone connected the hands-free profile |
| `PropertiesChanged` with `Codec` | The handshake ended and a codec is chosen. `Open` fails before that |
| `PropertiesChanged` with `Running` | SCO started or stopped. The link carries audio when `Running` is true for both directions |
| `InterfacesRemoved` | The phone is gone. A late `PropertiesChanged` for the same path may still follow, and the helper ignores it |
| `PropertiesChanged` with `Bonded` | The bond was made or removed |
| `NameOwnerChanged` | BlueZ or BlueALSA went away |

`org.bluealsa.PCM1.Open` returns the end of a pipe and a control socket for each
direction. The helper opens both as soon as a codec is chosen and keeps them open
across calls. BlueALSA never opens SCO from the host in the hands-free role, so
an open pipe starts nothing.

### Audio that has not left

The owner holds the audio that has not left, as today. The helper writes one
chunk for each chunk that it reads and sets the pipe towards BlueALSA to 4096
bytes, so little waits behind the owner. The owner sent silence in place of a tone
in seven calls, with mSBC and with CVSD. The last sound of the tone left for the phone at
most 17 milliseconds later. `clear` of an adapter therefore needs no call to
BlueALSA. The seconds of audio in the pipes of the hand-made chain on the real
phone came from writing without that pace.

The helper gathers 20 milliseconds of samples before it sends a chunk to the
owner. BlueALSA hands out 7.5 milliseconds at a time with mSBC. In a call of 60
seconds in the VM, the helper used 2.8 seconds of CPU time with a chunk for each
of those, and at most 1.5 seconds with chunks of 20 milliseconds.

## The states of the link

The helper holds one state, and tells the owner each change.

| State | Meaning | Left when |
| --- | --- | --- |
| `starting` | Waits up to 10 seconds for the bus names of BlueZ and BlueALSA | Both are there: `unbonded` or `away`. Otherwise the helper exits |
| `unbonded` | No phone is bonded. The host is neither pairable nor discoverable | The owner asks for a pairing: `pairing` |
| `pairing` | The host is pairable for at most 120 seconds | BlueZ reports the bond: `away`. A refusal, an error or the time: `unbonded` |
| `away` | Bonded, and the profile is not connected | BlueALSA has a PCM, after a connect from either side: `handshake` |
| `handshake` | Connected, and no codec yet | A codec: `idle`. After 15 seconds the helper drops the connection: `away` |
| `idle` | Ready for a call | SCO starts: `carrying` |
| `carrying` | Samples go both ways | SCO stops: `idle`. The phone leaves: `away` |
| `let go` | The owner wants no link, because a person is on a call | The owner wants it again: `away` |

- In `away` the helper connects at once, then after 2, 4, 8 seconds and so on up
  to 60. After a phone restart nobody else connects, as the real phone showed.
  The owner also tells the helper to try at once when the phone appears on USB.
- After three failed attempts in a row the helper drops the device's connection
  before the next one. A connection that died without a word otherwise makes
  BlueZ answer `br-connection-busy` each time.
- An answer of `ConnectProfile` proves nothing. BlueZ also answers with success
  while an older attempt is still under way, so the helper waits for the PCM. An
  attempt that began while the phone was off held up the next ones until BlueZ
  gave it up, and the link came back more than 30 seconds after the phone did.
- It connects the profile by its UUID and not the device, so the phone picks no
  other profile.
- The time limit of `handshake` is needed. BlueALSA waited without end for a
  phone that stopped answering in the handshake.
- BlueALSA chooses the codec about 5 seconds after the profile connected, when
  the AT channel has been quiet. A call in that time chooses it at once.

## Between the owner and the helper

Both speak the frames of [design.md](design.md#the-audio-of-a-call) on
`/run/puppetroid/audio.sock`. `start`, `audio` and `stop` stay as they are. One
kind is new, `tell`, byte 6, with a JSON object of at most 1024 bytes. An unknown
key or a value of the wrong type ends the connection.

| Direction | `tell` | Meaning |
| --- | --- | --- |
| Helper to owner | `{"state": "idle", "why": null}` | The link's state |
| Helper to owner | `{"host": "<address>", "phone": "<address>"}` | The controller's address, and the bonded phone's or null. The owner writes neither anywhere |
| Helper to owner | `{"passkey": "123456"}` | BlueZ asks whether this passkey is right |
| Owner to helper | `{"link": "up"}` or `{"link": "down"}` | The state that the owner wants. The owner sends it first on each connection, so the helper needs no memory |
| Owner to helper | `{"pair": 120}` | Remove the old bond and open a window of that many seconds |
| Owner to helper | `{"confirm": true}` | The answer to the passkey |

The owner takes one helper. A second connection of the same user is closed, as
today.

## Whose call it is

A phone with a hands-free link sends the audio of every call to the host, also of
a call that a person answered on the phone. The owner decides by who answered:

| The call | What the owner does |
| --- | --- |
| An adapter answered it | Nothing. SCO opens by itself, and the holder gets the audio |
| It became active and no adapter holds it | Sends `{"link": "down"}`. The helper disconnects the profile, and Android moves the call to the phone's own speaker |
| It ended | Sends `{"link": "up"}` |
| SCO is open and no call rings or is active, for 5 seconds | Records it, then takes the link down and up once |

On the Android 14 emulator the call stayed on when the link went, and its route
changed from Bluetooth to the phone's speaker. The next call went to the host
again. The source of Telecom of Android 14 says the same: a disconnect from the
Bluetooth side picks a route without Bluetooth, and the end of the call puts it
back. The real phone is not checked.

Closing the pipes is no way to let go. BlueALSA closes SCO without a client in
the audio gateway role only. In the hands-free role SCO stayed open with nobody
listening, and the person heard nothing.

The link stays up between calls. A link that came up only when a call rings would
save radio time and leave a person's call alone, but each call would then wait
for a connect, and a broken link would show only when somebody calls. See
[Choices](#choices).

No audio of such a call reaches an adapter, even before the link is down. The
owner gives a chunk only to the holder of the active call, answers any other
chunk with silence, and counts nothing.

## The bond

The owner converges the bond in a reconcile run, because it reads and writes the
phone. Each run of a device with an audio link reads:

- `settings get global bluetooth_on`.
- The lines after `Bonded devices:` in `dumpsys bluetooth_manager`. A name may
  carry U+200E marks, so the owner compares addresses.
- The controller's address and the bonded phone, from the helper.

| Found | Action or finding |
| --- | --- |
| Bluetooth is off | Action: `cmd bluetooth_manager enable` |
| The phone and the host are not bonded to each other, also when only one of them kept the bond | Action: pair |
| The phone is bonded to another device | Finding `OTHER_BOND`, with the count. The owner removes nothing, because the bond may be a person's |
| The phone allows the host contacts or messages | Finding `ACCESS` |
| No helper is connected, or its link stays in `away` for more than 5 minutes | Finding `NO_LINK` |

The host offers the hands-free service only, and no client for contacts or
messages, so the phone has nothing to connect them to. `dumpsys` shows a policy
for each profile, `PBAP` and `MAP` among them. Whether the switches on the
phone's details screen change these values is not checked, so K4b reads the
screen once after the pairing.

### Pairing

Pairing is the last action of a run and stays in the run's write turn. It drives
the screen, so it runs after the others are applied, with the uiautomator server
that a lease uses, and stops the server before the turn ends. It does not start
while a call rings or is on.

1. The owner sends `{"pair": 120}`. The helper removes the host's old bond, sets
   `PairableTimeout` and `DiscoverableTimeout` to 120, and makes the host pairable
   and discoverable. It then sets both timeouts once more, which starts their
   timers again. A timer of an earlier window otherwise closes this one early.
2. The owner opens `android.settings.BLUETOOTH_SETTINGS`, and the page for a new
   device where the build has one. It waits for the host's radio name and taps it.
3. The phone shows a dialog with six digits, and BlueZ asks the helper with its
   own six. The owner reads the dialog and finds exactly one number of six digits
   on it, beside the host's radio name.
4. The owner compares the two. When they are equal and the box for contacts is
   off, it sends `{"confirm": true}` and taps the button that confirms.
   Otherwise it sends `{"confirm": false}` and taps the button that cancels.
5. The helper closes the window at once in either case, and marks the phone
   trusted when BlueZ reports the bond. Without that mark BlueZ asks at each
   connection.
6. The owner presses home and reads the bonds again.

- **The helper answers no passkey outside a window.** It refuses each one, and
  also each pairing without a passkey. BlueZ starts a pairing by itself when the
  host connects a phone that has no bond, so the helper connects a bonded phone
  only.
- **A bond counts when BlueZ sets `Bonded`**, and not when the pairing succeeds.
  While the host is not pairable, a pairing that the host starts ends well with
  equal passkeys and leaves no bond.
- **BlueZ closes the window**, by its own two timers, when the helper dies and does
  not come back. The next helper closes it as the first thing it does. A BlueZ
  that restarts in a window comes back closed.
- **The buttons are found by ID**, `android:id/button1` and
  `android:id/button2`, which are Android's own for a dialog. The number is found
  by its shape. The texts of a page before the dialog belong to a build, and the
  owner knows those of AOSP and of One UI. A screen that shows anything else is
  the finding `UNKNOWN_SCREEN` with what was expected, and the owner taps
  nothing on it. Whether One UI uses the two IDs is not checked. Its button texts
  are known.
- **A failed pairing is tried again** at the next run, at most three times in a
  row. After that the item is held like any other
  [revert](design.md#reverts), so the phone's screen does not open its settings
  every five minutes.
- **A locked screen** gives the finding `LOCKED`. The owner knows no PIN.

A person in radio range may ask for a pairing while the window is open. The
passkeys then differ, or the dialog names another device, and nothing is bonded.

## When a part dies or hangs

A call that an adapter holds ends in each of these cases, because the owner ends a
held call without audio. The owner gets one new rule for it: a call that carried
audio and got no chunk for 5 seconds has lost its audio. Today only a dropped link
says so.

| What happens | Who notices | What follows |
| --- | --- | --- |
| The phone leaves, or its Bluetooth goes off | BlueALSA removes the PCMs, and the helper sends `stop`, 0.1 seconds later in the VM | `away`, and the helper connects again |
| The phone stops sending samples and SCO stays open | The owner, after 5 seconds without a chunk | The owner ends the call. SCO closes with it |
| The phone forgets the bond | The next run, which reads the phone's list | The owner pairs again |
| The helper dies | systemd, and the owner by the closed socket | BlueALSA is bound to the helper and stops too, which closes SCO, so also a person's call goes back to the phone. Both start again |
| The helper hangs | The owner after 5 seconds, and systemd's watchdog after 10 | As above |
| BlueALSA dies | The helper, by `NameOwnerChanged` | The helper exits, and both start again |
| BlueALSA or BlueZ hangs | The helper. It asks each for a property every 3 seconds and exits after 5 seconds without an answer | As above. BlueZ knows systemd's watchdog. Its unit leaves `WatchdogSec=` and `Restart=` off, and the module sets both |
| BlueZ dies or restarts | The helper, by `NameOwnerChanged` | The helper exits. The bond is on disk, so the link comes back |
| The owner restarts | The helper, by the closed socket | The helper exits and connects again. A held call ends by the companion's rule when the owner stays away |

The helper repairs nothing in place. It exits, and the next one starts from what
BlueZ and the owner say, so there is one way back to a working link.

BlueALSA has `BindsTo=` on the helper and not the other way round. A unit that
systemd stopped because of `BindsTo=` is not started again by `Restart=`, and in
the VM a helper that was bound to BlueALSA stayed down.

## The declaration

```nix
puppetroid.devices.phone1 = {
  serialFile = "/run/secrets/phone1-serial";
  calls = true;
  audioLink.enable = true;
};
```

| Option | Rule |
| --- | --- |
| `audioLink.enable` | `true` declares the link and everything above. It needs `calls`. An adapter's `requires` cannot set it. One device of a host may set it |
| `audioLink.name` | The radio name that the phone shows. `puppetroid` by default, so that the host's own name is not sent over the radio |
| `audioLink.wideband` | `true` by default, for mSBC at 16 kHz. `false` leaves CVSD at 8 kHz only |

`audioLink.enable` replaces today's `audioLink = "<user>"`. No host sets that one
yet. The module now makes the user, so nobody names it. The config file of the
owner keeps its key `audioLink` with the user's name.

The declaration names no key. Both sides make the bond key when they pair, and it
stays in BlueZ's state under `/var/lib/bluetooth`. A host that loses that state
pairs again by itself.

With `audioLink.enable = false` the units are gone and the phone keeps its bond
and its Bluetooth. Android gives adb no command to remove a bond, so a person
removes it. The host's Bluetooth is off again unless something else turns it on.

## Who can reach the link

The module sets the bus policy. The last matching rule wins, and the build checks
that this file is read after the one that BlueZ ships.

| User | `org.bluez` | `org.bluealsa` |
| --- | --- | --- |
| Everybody | Nothing | Nothing |
| root | Everything | Nothing |
| `puppetroid-bluealsa` | Everything. It registers the profile | Owns the name |
| `puppetroid-audio` | `Adapter1`, `Device1`, `AgentManager1`, `Properties`, `ObjectManager` | `PCM1`, `Properties`, `ObjectManager` |

The policy that BlueALSA ships lets the group `audio` call it, so the module takes
only the program from that package.

Both units take the sandbox of [`sandbox.nix`](../nix/modules/sandbox.nix), with
no capability. BlueALSA gets the address family `AF_BLUETOOTH` beside `AF_UNIX`,
and a state directory. Without `CAP_NET_RAW` it cannot read or set the SCO
routing of a Broadcom chip, which it tries at the start. It logs the error and
goes on, by its source. The host's device tree sets the routing, so nothing is
lost. The VM's controller is no Broadcom chip, so the first run on the host
checks it.

**A local user outside a sandbox can still dial.** This was a guess and is now
shown. While the link was down, a user with no privilege opened an RFCOMM socket
to the bonded phone, sent `ATD`, and the fake phone took the call. While the link
was up, the kernel answered `Device or resource busy`. So the link that stays up
also keeps others out, and [Choices](#choices) has a way to close the rest.

## What the audit holds

| Record | Written when | Holds |
| --- | --- | --- |
| `audio_link` | The helper connects or closes, the link comes up or is lost, the owner takes it down | `event`, `why` |
| `audio_link` with `event` `audio` | SCO starts and stops | The rate, the milliseconds, the bytes each way, and the ID of the call or null |
| `pairing` | A pairing starts and ends | `outcome`: `bonded`, `passkeys differ`, `refused`, `unknown screen`, `timeout`, or `failed` |

- No record, log line or `status.json` holds a passkey, a Bluetooth address, or
  audio. The adb commands of a run are recorded already, and the owner cuts the
  output of `dumpsys bluetooth_manager` before it reaches an error text.
- SCO is the second observation of a call. An `audio` event without a call, and a
  held call without audio, are the two ways in which it can disagree with the
  companion. BlueALSA hands out the ring signal and the caller's number only over
  `RFCOMM1`, which also sends commands, so the owner does not take them.

## What moves out of dots

| From dots | To |
| --- | --- |
| BlueZ on, not powered at boot, every plugin excluded, no pairing by default | The module |
| The bus policy for `org.bluez` and the check of its order | The module, as the table above |
| BlueALSA with mSBC, and its unit | The module, with a user of its own in place of root, and no `CAP_NET_RAW` |
| The policy that lets root call `org.bluealsa` | Nowhere. Root reads the link with `puppetroid observe` |
| The device tree overlay that sends SCO to the host, and its check | Stays in dots. It belongs to that board |

## What the prototype showed

The prototype is in [`prototype/audio-link`](../prototype/audio-link). It is
thrown away when K4b's checks replace it. Its helper is the size of a test and
not the product. Two NixOS VMs ran BlueZ 5.87, BlueALSA 4.3.1 without a
capability, the bus policy, and the helper in its sandbox. Neither has a radio.

These commands run them on a builder with KVM, and the result holds
`results.txt`:

```console
$ nix build --impure -f prototype/audio-link
$ nix build --impure -f prototype/audio-link --arg emulator true
```

**A fake phone.** `btvirt`, BlueZ's emulator, makes a virtual controller for the
kernel and a second one for a program. The program is a phone in the audio gateway
role, about 300 lines over the Bluetooth library Bumble. The whole path works
this way, audio included. The times are the shortest and the longest of up to five
runs.

| Trial | Result |
| --- | --- |
| Pair with equal passkeys | Bonded on both sides |
| Pair with different passkeys, or with a "no" on the phone | Bonded on neither side |
| A call with mSBC, and one with CVSD | A tone of the phone arrived at the owner's end, and one of the owner at the phone |
| A call of 60 seconds with mSBC | 60.1 seconds of audio in 60.1 seconds, and no packet missing |
| A person's call: the owner wants the link down | SCO closed after 0.05 to 0.24 seconds. The link stayed away, came back within 0.3 seconds when wanted, and carried the next call |
| The link drops in a call | `stop` after 0.04 to 0.19 seconds. The link was back after 0.3 to 2.1 seconds |
| The helper is killed in a call | SCO closed after 0.03 to 0.12 seconds. The link was back after 1.6 to 2.4 seconds |
| BlueALSA is killed in a call | SCO closed within 0.03 seconds. The link was back after 0.4 to 1.5 seconds |
| The helper is stopped with `SIGSTOP` in a call | systemd killed it after 8 to 11 seconds, and the link was back within 1 second of that |
| BlueALSA is stopped in a call | The helper exited after 6.4 to 6.7 seconds, and the link was back after 8 |
| BlueZ is stopped in a call | The audio went on. The link was back after 8 to 9 seconds |
| The phone stops sending samples | SCO stayed open, no chunk came, and nothing reported it |
| The phone is gone for 12 seconds | The link was back 32 and 34 seconds after the phone |
| The helper dies in a pairing window and does not come back | BlueZ closed the window at its timeouts |
| A stranger asks with no window open | No passkey was asked, and no bond made |
| Another user on the host | Refused by the bus. Over a raw socket, busy while the link was up, and through to the phone while it was down |
| The fake phone's list of what it heard | The handshake, volume, codec and battery commands, and no other |

`btvirt` does less than a controller in three ways. It always showed passkey 0, so
a patch gives it a random one. It reports no lost connection when one side
disappears, so the fake phone hangs up before it is stopped. It let a phone that
had deleted its key connect without a new pairing, so the emulator has to check a
phone that forgot the bond.

**Android 14 itself.** The emulator of the other checks has a Bluetooth controller
in Google's `netsim`. A bridge of 15 lines gives the host's kernel one in the same
simulated radio space. BlueZ then pairs with a real Android: the passkey dialog
has the IDs and the box for contacts named above, `dumpsys` lists the bond, the
handshake finishes, an incoming call of the emulator's console opens SCO, and
Telecom moves the call when the link goes. A host that had lost its bond asked for
the pairing itself, and the phone replaced its old bond. SCO also opened for a
moment right after the first connect, as on the real phone. The 5 seconds of
[Whose call it is](#whose-call-it-is) keep that moment out of the records of a
disagreement.

It stops at the samples. SCO opened with CVSD, but a few hundred bytes a second
came through in place of 16000, and mSBC was refused. So the emulator checks the
bond, the dialog and the route, and the fake phone checks the audio.

What neither can show: the timing of a real chip, One UI's screens, and drops on
the air.

## The model

[`spec/audio_link.qnt`](../spec/audio_link.qnt) models the link: the helper and
the stack that die, hang and start again, a phone that leaves and forgets, the
window, a stranger in range, calls answered by an adapter or a person, and the
adapter's audio connection. The flake check `spec` runs it with TLC over 5552
states, with at most 4 things that break and 3 calls.

| Property | Meaning |
| --- | --- |
| `oneLink` | The owner takes one helper |
| `noStrangerIsBonded` | A bond is made only when the passkeys match |
| `onlyAHeldCallIsHeard` | An adapter hears the call that it holds, and no other |
| `audioNeedsTheBond` | SCO is open to the bonded phone only |
| `windowCloses` | An open window closes, whatever hangs |
| `linkComesBack` | The link comes up again after everything that broke |
| `noHeldCallStaysQuiet` | A held call without audio gets it back or ends |
| `aPersonGetsTheCall` | A call that a person answered does not stay on the host |

The last four hold only under assumptions, and TLC finds a counterexample when one
is left out:

- systemd starts what died and kills what hangs, and BlueZ's timers run while
  BlueZ answers.
- A phone that left comes back, and each call ends.
- Things stop breaking at some point. A phone that leaves again and again, or a
  person who disturbs each pairing, keeps the link down for good.
- A pairing that is tried again and again is finished once before its window
  closes. This one is the strongest. A screen that the owner does not know breaks
  it, and then the finding is all that the operator gets.

`spec/audio_link_test.qnt` shows a trace for each rule left out. The model has no
times, no samples and no write turn, which `spec/write_turn.qnt` holds.

## Tests

| Needs | What it checks |
| --- | --- |
| Nothing but Python | The helper's states against a fake bus. The passkey comparison, the reading of the dialog and of `dumpsys`, from hand-made texts. The owner's 5 seconds, the wish for the link by who answered, the records, and that no address or passkey reaches a log |
| The VM check `audio-link`, with the fake phone | Each row of the first table above, against the product's helper and the owner, and who is refused by the bus and the sandbox |
| The VM check `audio-bond`, with the Android 14 emulator | The owner pairs a phone with no bond by itself. It pairs again after the host lost its bond, and after the phone did. It reports a bond with another device, and gives a person's call back to the phone |
| The real phone, one session of about 15 minutes | One UI's pages and button IDs, the bond made by the owner, and the details screen for contacts and messages |
| The real phone, three calls | The operator hears a tone of a test adapter, a call answered by hand has its audio on the phone, and the link comes back after a phone restart |
| The real phone, an hour | Drops on the air. See below |

An hour long call decides whether BlueALSA stays. It does not, when the call
drops, when the delay spoils a conversation, or when queued speech cannot be
stopped at once. The third is answered above, in the VM. Five gaps in 30 seconds
were logged in the first call on the phone. If the hour shows more, the first
step is `CPUSchedulingPolicy=rr` on BlueALSA's unit, which systemd sets and which
needs no capability.

## Choices

Each has a default, and nothing waits for an answer.

| Choice | Default | The other way |
| --- | --- | --- |
| Who asks for the pairing | The phone, as decided: the host opens a window and the owner picks the host on the phone | The host. It worked with Android 14: the owner opens the phone's page for new devices, the helper searches for the phone's own address, which adb reads, and asks. The host is then never discoverable and pairable only while it asks, and the owner has no list to read. It needs one fact from the real phone, that One UI is visible while that page is open. Recommended once that is known |
| The link between calls | Up | Up only from the ring on. A person's call would never touch the host, and each answered call would wait for a connect |
| How a person gets the call back | The link goes down until the call ends | The companion sets the call's audio route over USB. The link stays, and a vendor's Telecom has to obey |
| Other bonds of the phone | A finding | Remove them on the screen. A person's earphones would be lost |
| Raw Bluetooth sockets of people on the host | Left open, and written in [boundary.md](boundary.md) | `RestrictAddressFamilies=~AF_BLUETOOTH` on the host's `sshd` closes them for each login over SSH. It reaches past puppetroid, so the operator decides |
| The ring signal and the caller's number over Bluetooth | Not taken | A patch to BlueALSA that hands them out without the way to send |
