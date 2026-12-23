# The prototype of the audio link

This is the prototype of [the audio link](../../docs/audio-link.md). It is thrown
away when K4b's checks replace it. Its helper and its owner are the size of a test
and not the product. Two NixOS VMs ran BlueZ 5.87, BlueALSA 4.3.1 without a
capability, the bus policy, and the helper in its sandbox. Neither has a radio.

These commands run them on a builder with KVM, and the result holds
`results.txt`:

```console
$ nix build --impure -f prototype/audio-link
$ nix build --impure -f prototype/audio-link --arg emulator true
```

The prototype differs from the design in words: the owner opens and closes a
window with `window`, and removes a bond with `forget`. The program `owner.py`
decides nothing. The scripts of the trials do, in `audio.nix` and `bond.nix`.

## A fake phone

`btvirt`, BlueZ's emulator, makes a virtual controller for the kernel and more of
them for programs. One program is a phone in the audio gateway role, about 300
lines over the Bluetooth library Bumble. A second one is a stranger. The whole
path works this way, audio included. The times are the shortest and the longest of
all runs, on a builder with other work.

| Trial | Result |
| --- | --- |
| Pair with equal passkeys | Bonded on both sides |
| Pair with different passkeys, or with a "no" on the phone | Bonded on neither side |
| The phone gives up, and a stranger asks before the owner's yes for the phone arrives | The window was closed, and the stranger got no connection. In a new window the helper dropped the yes, because it named the phone's passkey. Nobody was bonded |
| A stranger asks while the phone's question is open | The stranger was refused, and the owner heard of the phone's passkey only. A yes for a third passkey did nothing. The phone was then bonded |
| A stranger hides simple pairing, shows it again, claims no input and output, and opens the hands-free channel in a window | BlueZ bonded him and asked nobody. The helper removed the bond, and the link never came up with him |
| The same while the helper is stopped | The bond stayed, and the next helper found it. So the owner has to compare the address. A helper that took the last of two bonds then never reached the phone again, so two count as none |
| A stranger asks with no window, with the link down and with the link up | The host did not answer the stranger's page. No connection came up, so no question reached the helper |
| From wanting the link to a call with audio | `idle` after 0.07 to 0.16 seconds, and the first audio at the owner after 0.13 to 0.28 |
| The same with a phone that opens SCO without choosing a codec first | The first audio after 2.7 seconds, when BlueALSA had asked for the codec |
| A call with mSBC, and one with CVSD | A tone of each side arrived at the other. The phone could not connect once the link was down |
| A call of 60 seconds with mSBC | 60.1 seconds of audio each way in 60.1 seconds |
| The owner takes the link down in a call | SCO closed after 0.10 to 0.24 seconds |
| The phone does not answer in the handshake | No `idle` and no error in 20 seconds. After down and up, ready within 0.4 seconds |
| The link drops in a call | `stop` after 0.04 to 0.19 seconds |
| The helper is killed in a call | SCO closed after 0.03 to 0.12 seconds. Ready again after 0.6 to 2.4 |
| BlueALSA is killed in a call | SCO closed within 0.04 seconds. Ready again after 0.4 to 1.9 |
| BlueZ is killed in a call | SCO closed within 0.04 seconds. Ready again after 0.7 to 2.0 |
| The helper is stopped with `SIGSTOP` in a call | systemd killed it after 7 to 11 seconds. Ready within 1 second of that |
| BlueALSA is stopped in a call | The helper exited after 5.1 to 7.0 seconds. Ready again after 6.8 to 8.1 |
| The owner is stopped in a call | SCO closed after 7.9 to 10.0 seconds. When the owner went on, `idle` came after 0.06 to 0.10 |
| The owner is stopped for good | The controller was off after 4 seconds and stayed off for 17. Another user who dialed got `No route to host`. Ready 0.13 seconds after the owner was back and wanted the link |
| Another user dials again and again while the link comes up | He dialed each time, 3 to 214 times, until BlueALSA had the AT channel. Then he got `Device or resource busy`. `idle` came after 0.12 to 2.2 seconds |
| The same while the helper is killed or stopped, BlueALSA is killed, or the owner restarts | He dialed each time, 3 to 424 times, until the controller was off. Then he got `No route to host`. The link was ready after up to 4.7 seconds |
| The same while the owner takes the link down | The phone heard nothing |
| A unit with the adapters' sandbox dials | `socket()` failed with `Address family not supported by protocol`. A socket from `io_uring` worked, and the phone heard it dial. With `~io_uring_setup:EPERM` in the unit's `SystemCallFilter=` it failed |
| A login over SSH, and a service of that user, open the socket | Both can. `RestrictAddressFamilies=~AF_BLUETOOTH` on `sshd.service` stopped the login and not the service, and on `user@.service` it stopped the service. Both could still use `io_uring`, until the sysctl `kernel.io_uring_disabled` was 2 |
| BlueZ is stopped in a call | The helper exited after 5.1 to 7.9 seconds, and the audio went on until then. Ready again after 7 to 12 |
| The phone stops sending samples | SCO stayed open, no chunk came, and nothing reported it |
| The phone is gone while the owner wants the link | No `idle`. After down, and with the phone back, up took 0.11 to 0.17 seconds |
| Another user on the host | [Who can reach the link](../../docs/audio-link.md#who-can-reach-the-link) has the table. The bus refused him, and root at BlueALSA |
| The fake phone's list of what it heard | The handshake, volume, codec and battery commands, and no other |

The link was ready for the next call within 0.4 seconds after each of these
faults.

`btvirt` does less than a controller. It always showed passkey 0, so a patch gives
it a random one. It reports no lost connection when one side disappears, so the
fake phone hangs up before it is stopped. In one run of five the direction to the
phone stood still from the third call over one link on. `btvirt` takes one SCO
packet at a time and may lose that count when a call ends with a packet under way,
by its source. So this is probably the emulator, and a radio that starts anew for
each call clears it. The helper's rule for a full pipe came out of this.

## Android 14 itself

The emulator of the other checks has a Bluetooth controller in Google's `netsim`.
A bridge of 20 lines gives the host's kernel one in the same simulated radio
space, with an address that we choose. BlueZ then pairs with a real Android. An
incoming call of the emulator's console and a call from Android's own dialer take
the place of the two parties.

| Trial | Result |
| --- | --- |
| A stranger asks the host, and has the host's name and the passkey as his radio name | The owner may tap one row only, the host's. A tap on the stranger's row showed a dialog without a node for a passkey, and the owner's rule refused it. Nobody was bonded |
| The same with exactly the host's name | The list had two equal rows, so the owner may tap none. A tap on the stranger's showed the host's name in the title and no node for a passkey, and the rule refused it |
| Pair with the owner's steps | The dialog has the IDs, the box for contacts, and the package `com.android.settings`. `dumpsys` lists the bond with its full address |
| The answer waits for the link, 30 calls | `idle` after 1.6 to 2.5 seconds, while the phone rang on. SCO opened 0.2 to 0.6 seconds after the answer |
| The link is up while the phone rings, and nobody answers | Android opened SCO by itself, for its ring tone, and closed it when the caller gave up |
| A person answers, or dials, with the link down | The call was on the phone's speaker. No SCO opened |
| A person dials during a test | SCO opened 0.3 to 1.1 seconds after the dial. When the link went down, SCO closed after 0.05 to 0.28 seconds, and the call was on the phone's speaker |
| A person dials during a held call | Android put the held call on hold, and the dialed one had its audio on the host. It moved to the speaker within 0.1 seconds of the link going down. When it was over, the held call became active by itself, and had SCO 2 seconds after the owner wanted the link |
| The phone's Bluetooth is off | `dumpsys` prints no line `Bonded devices:`. The link does not come up, and is ready in the usual time once Bluetooth is on |
| The phone forgets the bond on its settings page | `dumpsys` lists no bond, and the host keeps its own. The link does not come up, and the phone shows no dialog. The owner's steps then make a new bond |
| The host loses its bond, and the phone asks | The first tap only removed the phone's old bond, within 3 to 8 seconds. A second tap in the same window brought the dialog and the bond |
| The host loses its bond and asks for the pairing | The dialog comes up on the page for new devices, the phone replaces its old bond, and the link is ready in the usual time |

Two small apps try the calls of apps. `dialer` takes the place of the companion
and only logs, and `voip` has a call in one of three ways.

| The call of the app | With the link down, or in a test | Beside a held call |
| --- | --- | --- |
| Telecom knows it | The dialer got it when it rang, and as active within 0.1 seconds of the tap | The dialer got it within 0.1 seconds, and the phone's call as held. The app's call had its route over Bluetooth until the link went down |
| It asks Telecom to hide it | `MODE_IN_COMMUNICATION` after 0.2 seconds, and no call | The phone's call as held after 0.13 seconds, and the mode after 0.35 |
| It uses no Telecom | `MODE_IN_COMMUNICATION` after 0.2 seconds | The mode stayed that of the phone's call, which went on. The playback callback named the voice within 0.1 seconds |

The route went to the speaker within 0.35 seconds of the link going down.

After an app's call the held one stayed on hold, so `dialer` takes it off hold.

| Trial | Result |
| --- | --- |
| The app's call that Telecom knows is over, and `dialer` waits 2 seconds and calls `Call.unhold()` | The mode was still `MODE_IN_COMMUNICATION`. The held call was active 2.13 seconds after the end, and the mode was that of a phone call at 2.15. SCO opened 1.95 seconds after the owner wanted the link |
| The same with an app that hides from dialers | `dialer` cannot see the end and leaves the call alone. It stayed on hold |
| `dialer` leaves the hold alone, and the link comes up | SCO opened, and chunks came for 18 seconds, until the trial ended. The call stayed on hold |
| A dialed call is over, beside `dialer` | Android took the held call off hold itself |
| The caller hangs up | The playback callback named a voice from 0.64 to 1.51 seconds after the end. It is Android's own tone, and `dialer` did not take it for an app's call |

It stops at the samples. SCO opened with CVSD, but a few hundred bytes a second
came through in place of 16000, and mSBC was refused. So the emulator checks the
bond, the dialog and the route, and the fake phone checks the audio. A second
incoming call did not ring there, so a person who picks up a second call was not
tried. Every pairing there shows the passkey 000027, so a late answer, and a
stranger whose dialog has a passkey too, can be tried with the fake phone only.

What neither can show: the timing of a real chip, One UI's screens, and drops on
the air.
