# The audio link

The audio link brings the audio of a call that an adapter answered to the owner
over Bluetooth. This document is the design for K4b of
[call-plan.md](call-plan.md#k4b-the-helper-and-the-bond), which has the order of
the units. The owner's end is built, and
[design.md](design.md#the-audio-of-a-call) describes it. The rest is designed here
and not built.

A device declares the link. The owner then keeps the phone's Bluetooth on and
keeps the phone bonded to its host. The link itself is down. The owner brings it
up when an adapter asks to answer a call, and takes it down when no adapter holds
a call any more. A person who answers or dials on the phone has the audio on the
phone, because the host's radio is off.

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
| `puppetroid serve`, the owner | `puppetroid` | Decides: when the link is up, which call has audio, when to pair, whether the passkeys match | No |
| `puppetroid-audio.service`, the helper | `puppetroid-audio` | Keeps the link as the owner wants it, answers BlueZ's pairing questions, and moves samples | No |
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
Its unit allows the address family `AF_UNIX` only. The bus policy does not allow
it `org.bluez.ProfileManager1`, which hands out an AT channel, or
`org.bluealsa.RFCOMM1`, which sends any AT command. The bus also refuses a call to
them that names no interface. BlueALSA itself sends the commands of the handshake,
the volume, the codec, and the battery level. It has code for no other command.
Read in its source.

## When the link is up

The owner wants the link up when all of these hold:

- The companion's link is up and has listed the calls.
- No call belongs to a person: none that is being dialed, and none that is active
  and that no adapter answered. A call counts as a person's when the owner does
  not know who answered it.
- An adapter has asked to answer a ringing call, or an adapter holds a call, or
  the owner tests the link and knows of no call.

Otherwise the owner wants it down. It computes this anew from all known calls
after each change, and keeps no memory of single events. So whatever the owner
does not know means down.

Down means that the helper turns the controller off. SCO then closes, and Android
moves the call to the phone. The phone cannot connect by itself, and the next
start of the radio begins without a stuck attempt of the last one.

### An adapter answers

`call.answer` waits for the link:

1. The owner refuses at once as today, with `unknown_call`, `not_ringing`, `busy`,
   or `not_connected`. It answers `no_audio_link` when no helper is connected or
   the helper reports no bond.
2. It wants the link up. The call rings on.
3. When the helper reports `idle`, the owner sends the answer to the companion.
4. After 10 seconds without `idle`, the op fails with `no_audio_link` and the owner
   wants the link down. The call still rings, so a person can take it, or an
   adapter can ask again.

| While the link comes up | `call.answer` | The link |
| --- | --- | --- |
| A person picks up | `not_ringing` | Down |
| The caller gives up | `unknown_call` | Down |
| USB is lost | `not_connected` | Down |
| A person takes or dials another call | `busy` | Down |
| The adapter closes its connection | Withdrawn. The phone got no answer | Down |
| The adapter sends `call.end` for it | Withdrawn. The owner then declines the call | Down |

Once the answer is on its way to the companion, the rules of
[design.md](design.md#call-ops) hold as before.

**The caller hears more ringing and no silence.** The wait is added to the ring. It
took 1.6 to 2.5 seconds with Android 14 on the emulator, and a real radio is not
measured. SCO opened 0.2 to 0.6 seconds after the answer, a time that a link that
is always up has too. A phone that does not hear the host costs 5.12 seconds for
each attempt, by the kernel's source, so 10 seconds hold one lost attempt. The
limit also has to be shorter than the ring. U7 measures how long this phone rings
before the carrier gives up.

**The clocks of the call service do not see the wait.** The owner's 10 seconds
without audio and without an audio connection count from `active`. The service's 5
seconds for the WebSocket and its `longestCall` count from the result of
`call.answer`. A client's request to answer takes up to 10 seconds longer, and a
client that asks the service to end the call meanwhile waits for that result.

### During a held call

| What happens | The link | The held call |
| --- | --- | --- |
| Another call rings | Stays up | Goes on. `call.answer` for the other one is `busy` |
| A person picks up or dials another call | Down until that call is over | Android puts it on hold. The adapter hears silence, and what it sent waits with its marks |
| That call is over | Up again | Goes on when Android takes it off hold, which Android 14 did. Otherwise it ends after 10 seconds without audio |
| The companion's link is lost | Down | The companion ends it after 30 seconds. When the owner is back sooner, the call goes on |
| The owner restarts | Down. The helper exits with it | Nobody holds it any more, and it ends after 10 seconds without an audio connection |
| No adapter holds a call any more | Down | |

This extends the rule for a second call in
[design.md](design.md#the-audio-of-a-call): while the owner wants no link, a `stop`
or a silent link ends no call, and the 10 seconds begin again when it wants the
link again. A link that drops while the owner wants it still ends the held call.

A held call that Android takes off hold, or that goes on without USB, is on the
phone's own speaker and microphone until the link is back or the call ends. The
other party then hears the room.

**The companion has to report a call that a person dials**, from the moment Android
hands it over. Today it says nothing before the call is active. A call dialed
beside a held one would then sound on the host for as long as it rings. The new
state is `dialing`, and an adapter gets no event for it. The versions of the
companion and of its link rise.

SCO does not say whose audio it carries. Until the owner knows of a person's call
beside a held one, that audio reaches the holder. In the check `calls` the
companion reported a change within 0.2 seconds.

### Testing the link

A link that is only used in a call hides a fault until somebody calls. The owner
therefore wants the link up for a test, without a call, until the helper reports
`idle` or 10 seconds passed. These are the wait and the limit of an answer.

- A test is due after a bond, after a start of the phone, the helper, or the owner,
  after an answer that failed with `no_audio_link`, and 24 hours after the last
  test or call that had the link.
- A run of reconcile starts a due test when the companion's link is up and no call
  is known. The test takes no write turn.
- A call that rings or is dialed ends the test without a result, and the test stays
  due.
- A failed test gives the finding `NO_LINK`. Each run tests again until one
  passes, so the finding goes away by itself.

A test shows that the radio, the bond and the hands-free handshake work. It does
not show that samples flow, because only the phone can open SCO.

**A person who dials during a test misses the start of the ringing tone.** On the
emulator SCO opened 0.3 to 1.1 seconds after the dial, and closed 0.05 to 0.28
seconds after the owner let go. Between the two lies the time that the companion
needs to report the call. A test took as long as the wait of an answer, once a day.

## The states of the link

The helper holds one state, and tells the owner each change.

| State | Meaning | Left when |
| --- | --- | --- |
| `starting` | Waits up to 10 seconds for the bus names of BlueZ and BlueALSA | Both are there: `unbonded` or `down`. Otherwise the helper exits |
| `unbonded` | No phone is bonded, and the controller is off | The owner asks for a pairing: `pairing` |
| `pairing` | The host is pairable for at most 120 seconds | BlueZ reports the bond: `down`. A refusal, an error or the time: `unbonded` |
| `down` | Bonded, and the controller is off. The owner wants no link | The owner wants it: `away` |
| `away` | The controller is on, and the profile is not connected | BlueALSA has a PCM: `handshake` |
| `handshake` | Connected, and the phone has not answered on the AT channel | It answered: `idle` |
| `idle` | Ready for a call | SCO starts: `carrying` |
| `carrying` | Samples go both ways | SCO stops: `idle`. The phone leaves: `away` |

The owner's wish for `down` ends each of the last four, whatever is under way.

- In `away` the helper connects at once and again 1 second after each failure. It
  needs no other repair, because the controller goes off after 10 seconds.
- An answer of `ConnectProfile` proves nothing. BlueZ also answers with success
  while an older attempt is still under way, so the helper waits for the PCM.
- It connects the profile by its UUID and not the device, so the phone picks no
  other profile.
- BlueALSA sends no signal when the phone answers on the AT channel. The helper
  reads the property `Features` of BlueALSA's `RFCOMM1` object every 20
  milliseconds until it is not empty. The bus policy allows the reading.
- `idle` does not wait for the codec. BlueALSA asks for one when the AT channel has
  been quiet for 2.5 to 5 seconds. A phone that opens SCO sooner chooses it then,
  as Android does. The helper opens the pipes when the codec is known.
- The helper never marks the phone as trusted, so BlueZ asks its agent about each
  connection that the phone starts. The agent refuses while the owner wants no
  link. This can happen only in a pairing window, and was not tried.

The helper learns the rest from bus signals:

| Signal | Meaning |
| --- | --- |
| `InterfacesAdded` with `org.bluealsa.PCM1` | The phone connected the hands-free profile |
| `PropertiesChanged` with `Codec` | A codec is chosen. `Open` fails before that |
| `PropertiesChanged` with `Running` | SCO started or stopped. The link carries audio when `Running` is true for both directions |
| `InterfacesRemoved` | The phone is gone. A late `PropertiesChanged` for the same path may still follow, and the helper ignores it |
| `PropertiesChanged` with `Bonded` | The bond was made or removed |
| `NameOwnerChanged` | BlueZ or BlueALSA went away |

### Samples

`org.bluealsa.PCM1.Open` returns the end of a pipe and a control socket for each
direction.

The owner holds the audio that has not left. The helper writes one chunk for each
chunk that it reads and sets the pipe towards BlueALSA to 4096 bytes, so little
waits behind the owner. When the owner sent silence in place of a tone, the last
sound arrived at the phone at most 31 milliseconds later. `clear` of an adapter
therefore needs no call to BlueALSA.

The helper gathers 20 milliseconds of samples before it sends a chunk, because
BlueALSA hands out 7.5 milliseconds at a time with mSBC. In a call of 60 seconds it
used 1.3 to 2.8 seconds of CPU time.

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
| Owner to helper | `{"link": "up"}` or `{"link": "down"}` | The state that the owner wants. The owner sends it first on each connection, so the helper needs no memory. It is down until the first one comes |
| Owner to helper | `{"pair": 120}` | Remove the old bond and open a window of that many seconds |
| Owner to helper | `{"confirm": "123456"}` or `{"refuse": "123456"}` | The answer to the question about this passkey. It changes nothing when BlueZ asks about another one or about none |

The owner takes one helper. A second connection of the same user is closed, as
today.

## The bond

The owner converges the bond in a reconcile run, because it reads and writes the
phone. Each run of a device with an audio link reads:

- `settings get global bluetooth_on`.
- The lines after `Bonded devices:` in `dumpsys bluetooth_manager`. A name may
  carry U+200E marks, so the owner compares addresses.
- The controller's address and the bonded phone, from the helper.

| Found | Action or finding |
| --- | --- |
| Bluetooth is off | Action: `cmd bluetooth_manager enable`. The next run reads the bonds |
| The bonds of either side could not be read | Finding `COMMAND_FAILED`. The owner starts no pairing and removes no bond |
| Both sides were read, and the phone and the host are not bonded to each other | Action: pair |
| The phone is bonded to another device | Finding `OTHER_BOND`, with the count. The owner removes nothing, because the bond may be a person's |
| The phone allows the host contacts or messages | Finding `ACCESS` |
| No helper is connected, or the last test failed | Finding `NO_LINK` |

The bonds could not be read when no helper is connected, when the output has no
line `Bonded devices:`, or when a line below it holds no address. Android prints no
such line while Bluetooth is off. The address `02:00:00:00:00:00` counts as none,
because Android's API gives it in place of one that it hides. The emulator's
simulated radio gives the same address to a controller that names none, so a check
there names one.

The host offers the hands-free service only, so the phone has nothing to connect
contacts or messages to. `dumpsys` shows a policy for each profile, `PBAP` and
`MAP` among them. Whether the switches on the phone's details screen change these
values is not checked, so K4b reads the screen once after the pairing.

### Pairing

Pairing is the last action of a run and stays in the run's write turn. It drives
the screen, so it runs after the others are applied, with the uiautomator server
that a lease uses, and stops the server before the turn ends. It does not start
while a call is known.

1. The owner sends `{"pair": 120}`. The helper turns the controller on, because
   BlueZ removes no bond while it is off, and removes the host's old bond. It sets
   `PairableTimeout` and `DiscoverableTimeout` to 120, and makes the host pairable
   and discoverable.
2. The owner opens `android.settings.BLUETOOTH_SETTINGS`, and the page for a new
   device where the build has one. It waits for the host's radio name and taps it.
3. The phone shows a dialog with six digits, and BlueZ asks the helper with its
   own six. The owner reads the dialog and finds exactly one number of six digits
   on it, beside the host's radio name. Each part that it reads or taps belongs to
   the package `com.android.settings`.
4. The owner compares the two. When they are equal and the box for contacts is
   off, it sends `confirm` with this passkey and taps the button that confirms.
   Otherwise it sends `refuse` and taps the button that cancels.
5. The helper closes the window in either case.
6. The owner presses home and reads the bonds again. A test of the link is then
   due.

- **An answer counts for the passkey that it names.** The helper drops any other
  answer. A person in range who asks after the phone gave up therefore gets no
  answer that was meant for the phone.
- **The helper takes one question at a time**, none outside a window, and none
  without a passkey. BlueZ's `Cancel` ends the question and closes the window, and
  closing a window refuses the open question. BlueZ otherwise refuses the next
  pairing as busy.
- **A bond counts when BlueZ sets `Bonded`**, and not when the pairing succeeds.
  While the host is not pairable, a pairing that the host starts ends well with
  equal passkeys and leaves no bond.
- **BlueZ closes the window** when the helper dies and does not come back. It ends
  the pairing as soon as it has no agent, by its source, and the discovery by its
  timer. The next helper turns the controller off before it registers its agent,
  because BlueZ makes the host pairable for a new agent.
- **The buttons are found by ID**, `android:id/button1` and `android:id/button2`,
  with the package of the ID, because AOSP's page for a bonded device has a button
  `button1` that forgets it. The texts of a page before the dialog belong to a
  build, and the owner knows those of AOSP and of One UI. A screen that shows
  anything else is the finding `UNKNOWN_SCREEN` with what was expected, and the
  owner taps nothing on it. Whether One UI uses the two IDs and
  `com.android.settings` is not checked.
- **A failed pairing is tried again** at the next run, at most three times in a
  row. After that the item is held like any other
  [revert](design.md#reverts), so the phone's screen does not open its settings
  every five minutes.
- **A locked screen** gives the finding `LOCKED`. The owner knows no PIN.

## When a part dies or hangs

A held call that lost its audio ends, as [design.md](design.md#the-audio-of-a-call)
says: at once when the link drops, and after 10 seconds when it stays up and
brings nothing. The table says how the link is there for the next answer.

| What happens | Who notices | What follows |
| --- | --- | --- |
| The phone leaves, or its Bluetooth goes off | BlueALSA removes the PCMs, and the helper sends `stop` | `away`, and the owner ends the call |
| The phone stops sending samples and SCO stays open | The owner, after 10 seconds without a chunk | The owner ends the call and wants the link down |
| The phone stops answering in the handshake | The owner, after its 10 seconds. BlueALSA waits on | The controller goes off |
| The phone forgets the bond | The next run, which reads the phone's list | The owner pairs again |
| The helper dies | systemd, and the owner by the closed socket | BlueALSA is bound to the helper and stops too, which closes SCO. Both start again |
| The helper hangs | The owner after 10 seconds, and systemd's watchdog after 10 | As above |
| BlueALSA dies | The helper, by `NameOwnerChanged` | The helper exits, and both start again |
| BlueALSA takes no more samples | The helper, when the pipe has been full for 3 seconds. The other party hears nothing, and the owner still gets audio. Not tried | As above |
| BlueALSA or BlueZ hangs | The helper. It asks each for a property every 3 seconds and exits after 5 seconds without an answer | As above. BlueZ knows systemd's watchdog. Its unit leaves `WatchdogSec=` and `Restart=` off, and the module sets both |
| BlueZ dies or restarts | The helper, by `NameOwnerChanged` | The helper exits. The bond is on disk |
| The owner restarts | The helper, by the closed socket | The helper exits and connects again |

The helper repairs nothing in place. It exits, and the next one starts from what
BlueZ and the owner say, with the controller off.

BlueALSA has `BindsTo=` on the helper and not the other way round. A unit that
systemd stopped because of `BindsTo=` is not started again by `Restart=`. A helper
that was bound to BlueALSA stayed down in an early run of the prototype.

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
removes it.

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

**A local user outside a sandbox reaches the phone only while the link is up.** The
kernel gives any user a Bluetooth socket and needs no key from him.

| A user with no privilege | Link down | Link up |
| --- | --- | --- |
| Opens an RFCOMM socket to the phone and dials | `No route to host` | `Device or resource busy` |
| Opens an L2CAP socket to PSM 3, which carries RFCOMM | `No route to host` | Connected |
| Turns the controller on | `Operation not permitted` | |

The second row stays open. Whoever speaks RFCOMM over such a socket himself may
send the phone a dial command while a call, a test or a pairing is on. This was not
tried. [Choices](#choices) has a way to close it.

## What the audit holds

| Record | Written when | Holds |
| --- | --- | --- |
| `audio_link` | The helper connects or closes, the owner changes its wish, the link is ready or lost | `event`, and `why`: `answer`, `test`, `call over`, `person`, `unknown calls`, or what failed |
| `audio_link` with `event` `audio` | SCO starts and stops | The rate, the milliseconds, the bytes each way, and the ID of the call or null |
| `pairing` | A pairing starts and ends | `outcome`: `bonded`, `passkeys differ`, `refused`, `unknown screen`, `timeout`, or `failed` |

- No record, log line or `status.json` holds a passkey, a Bluetooth address, or
  audio. The adb commands of a run are recorded already, and the owner cuts the
  output of `dumpsys bluetooth_manager` before it reaches an error text.
- SCO is the second observation of a call. An `audio` event without a call, and a
  held call without audio, are the two ways in which it can disagree with the
  companion. Android opens SCO for its ring tone too, so an `audio` event may come
  before the answer. The owner answers it with silence and gives it to nobody.
- BlueALSA hands out the ring signal and the caller's number only over `RFCOMM1`,
  which also sends commands, so the owner does not take them.

## What moves out of dots

| From dots | To |
| --- | --- |
| BlueZ on, not powered at boot, every plugin excluded, no pairing by default | The module |
| The bus policy for `org.bluez` and the check of its order | The module, as the table above |
| BlueALSA with mSBC, and its unit | The module, with a user of its own in place of root, and no `CAP_NET_RAW` |
| The policy that lets root call `org.bluealsa` | Nowhere. Root reads the link with `puppetroid observe` |
| The device tree overlay that sends SCO to the host, and its check | Stays in dots. It belongs to that board |

## What the prototype showed

The prototype in [`prototype/audio-link`](../prototype/audio-link) is thrown away
when K4b's checks replace it. Its helper and its owner are the size of a test. Two
NixOS VMs ran it with BlueZ 5.87, BlueALSA 4.3.1 without a capability, the bus
policy, and the helper in its sandbox.
[Its README](../prototype/audio-link/README.md) has the commands and each trial.

| Phone | Shows | Cannot show |
| --- | --- | --- |
| A program that speaks the audio gateway role over virtual controllers | The audio both ways, each part that dies or hangs, strangers in a pairing window, local users | How Android behaves |
| Android 14 on the emulator, in the same simulated radio space as the host | The pairing dialog, the bond, the route of each call, the time that an answer waits | Audio. A few hundred bytes a second came through |

After each fault the link was ready for the next call within 0.4 seconds on the
fake phone, once the parts ran again. That took at most 12 seconds, for a BlueZ
that hangs.

Neither can show the timing of a real chip, One UI's screens, or drops on the air.
A person who dials beside a held call was tried. A person who picks up a second
incoming call was not, because no second call rang on the emulator.

## The models

Two small models hold the rules, and the flake check `spec` runs both with TLC over
all of their states.

[`spec/audio_link.qnt`](../spec/audio_link.qnt) has two calls, which adapters
answer and which persons answer and dial, the answer that waits for the link, the
test, and an owner that notices each change late. The helper and its stack die and
hang, the link drops, the bond is lost, USB is lost, and the owner restarts. At
most three of these happen in one run, which gives 14108 states.

| Property | Meaning |
| --- | --- |
| `theLinkHasAReason` | The link comes up only for an adapter's call or a test. So a person's call has no audio on the host when neither is on |
| `noAnswerWithoutTheLink` | The phone gets an answer only while the link is up |
| `aPersonGetsTheCall` | When a person's call has its audio on the host, the owner notices and the audio goes back to the phone |
| `anAnsweredCallHasAudioOrEnds` | A call that an adapter answered has audio, waits for a person's call to end, or ends |
| `theHostIsReadyAgain` | After each fault the link can come up again |
| `aReadyHostTakesTheAnswer` | The link comes up for an answer when nothing is broken |
| `aFaultIsFound` | A fault that lasts becomes a finding, also when nobody calls |

[`spec/pairing.qnt`](../spec/pairing.qnt) has the window, the phone, and a stranger
who asks before the phone, after it, or between the two sides. The phone gives up,
and the owner's answer arrives late. It has 1955 states.

| Property | Meaning |
| --- | --- |
| `noStrangerIsBonded` | Only the phone is bonded |
| `theWindowCloses` | An open window closes, whatever dies or hangs |
| `aMissingBondIsMade` | A missing bond is made in the end |

The two test files show a trace for each rule left out. The properties that promise that something happens rest on these assumptions, and
TLC finds a counterexample without any one of them:

- Every process goes on. The owner notices each change that it can see, the helper
  does what the owner wants, systemd starts what died and kills what hangs, and
  BlueZ's timers run while BlueZ answers.
- USB comes back.
- Again and again there is a moment without a call. The owner pairs and tests only
  then.
- A pairing that is tried again and again is finished once before its window
  closes. This one is the strongest. A screen that the owner does not know breaks
  it, and then the finding is all that the operator gets.

These are built into the models:

- Faults stop at some point. A phone whose link drops again and again has no link.
- 10 seconds are enough for the link to come up when nothing is broken. The models
  have no times, so the owner refuses an answer only when something is broken or
  the call is no longer the adapter's to take.
- The companion reports each call as soon as Android hands it over, a dialed one
  among them.
- While the link is up, Android sends the audio of each call that is active or
  dialed to the host, and of none that is on hold.
- Two pairings never show the same passkey. By chance, one in a million does.

The models leave out the samples, the marks and the holder's audio connection,
which `spec/call.qnt` has, and the write turn, which `spec/write_turn.qnt` has.

## Tests

| Needs | What it checks |
| --- | --- |
| Nothing but Python | The helper's states against a fake bus. The owner's wish for the link for each set of known calls, the answer that waits, and each row of its table. The passkey comparison, the reading of the dialog and of `dumpsys`, from hand-made texts. The records, and that no address or passkey reaches a log |
| The VM check `audio-link`, with the fake phone | Each row of the fake phone's table, against the product's helper and the owner, and who is refused by the bus and the sandbox |
| The VM check `audio-bond`, with the Android 14 emulator | The owner pairs a phone with no bond by itself, and again after the host lost its bond. It answers a call through the link, and leaves a call that a person answers or dials on the phone |
| The real phone, one session of about 15 minutes | One UI's pages, button IDs and package, the bond made by the owner, and the details screen for contacts and messages |
| The real phone, a few calls | The time from `call.answer` to audio, and how long the phone rings. The operator hears a tone of a test adapter. A call answered by hand, and one dialed by hand during a held call, have their audio on the phone |
| The real phone, an hour | Drops on the air. See below |

An hour long call decides whether BlueALSA stays. It does not, when the call drops
or when the delay spoils a conversation. Five gaps in 30 seconds were logged in the
first call on the phone. If the hour shows more, the first step is
`CPUSchedulingPolicy=rr` on BlueALSA's unit, which systemd sets and which needs no
capability.

The first run on the host times the start of the controller. The kernel's driver
keeps the chip's firmware while the controller is off, by its source, so the start
should be short.

## Choices

Each has a default, and nothing waits for an answer.

| Choice | Default | The other way |
| --- | --- | --- |
| The link between calls | Down, and the radio off. Each answer waits for the link, and a fault shows in a test and not at once | Up all the time. An answer waits for nothing. A person's call then sounds on the host until the owner notices it, which never happens for a call that it cannot see, and a dialed call, an emergency call among them, begins there |
| The link when USB is lost in a held call | Down at once. The other party hears the room for up to 30 seconds, until the companion ends the call | Up for those 30 seconds. The adapter goes on, and so does the audio of a call that a person takes meanwhile |
| The held call when a person takes another one | It waits on hold and goes on | The owner ends it. Its other party does not wait |
| The limit of an answer | 10 seconds | Longer, once the phone's ring is measured. A person then has less time after a refusal |
| Down | The controller is off | The controller stays on and only the profile is disconnected. A start is saved, and any local user can then dial through the bonded phone at any time |
| Who asks for the pairing | The phone, as decided: the host opens a window and the owner picks the host on the phone | The host. It worked with Android 14: the owner opens the phone's page for new devices, the helper searches for the phone's own address, which adb reads, and asks. The host is then never discoverable and pairable only while it asks, and the owner has no list to read. It needs one fact from the real phone, that One UI is visible while that page is open. Recommended once that is known |
| Other bonds of the phone | A finding | Remove them on the screen. A person's earphones would be lost |
| Raw Bluetooth sockets of people on the host while the link is up | Left open, and written in [boundary.md](boundary.md) | `RestrictAddressFamilies=~AF_BLUETOOTH` on the host's `sshd` closes them for each login over SSH. It reaches past puppetroid, so the operator decides |
| The ring signal and the caller's number over Bluetooth | Not taken | A patch to BlueALSA that hands them out without the way to send |
