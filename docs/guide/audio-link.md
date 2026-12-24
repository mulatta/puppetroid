# Pair the audio link

The audio link carries the audio of a call between the phone and the host
over Bluetooth. You declare it, and the owner pairs the phone by itself in
a reconcile run. [The audio link](../design/audio-link.md) describes the
design, and [Pairing](../design/audio-link.md#pairing) each step that the
owner takes on the phone.

## Declare the link

```nix
puppetroid.devices.phone1 = {
  serialFile = "/run/secrets/phone1-serial";
  calls = true;
  audioLink.enable = true;
};
```

| Option | Rule |
| --- | --- |
| `audioLink.enable` | `true` declares the link and everything that [the design](../design/audio-link.md) describes. It needs `calls`. An adapter's `requires` cannot set it. One device of a host may set it |
| `audioLink.name` | The radio name that the phone shows. `puppetroid` by default, so that the host's own name is not sent over the radio |
| `audioLink.wideband` | `true` by default, for mSBC at 16 kHz. `false` leaves CVSD at 8 kHz only |

`audioLink.enable` replaced `audioLink = "<user>"`, which no host had set. The
module makes the user, so nobody names it. The config file of the
owner keeps the helper's user in `audioLink` and the host's name in `radioName`.

The declaration names no key. Both sides make the bond key when they pair, and it
stays in BlueZ's state under `/var/lib/bluetooth`. A host that loses that state
pairs again by itself.

With `audioLink.enable = false` the units are gone and the phone keeps its bond
and its Bluetooth. Android gives adb no command to remove a bond, so a person
removes it.

## Let the owner pair the phone

Unlock the phone. The owner pairs it in a reconcile run. Scheduled runs are
300 seconds apart by default, and `puppetroid apply` asks for a run now.

When `audioLink` is enabled and the bond is missing, the owner opens
Bluetooth settings on the unlocked phone to [pair it](../design/audio-link.md#pairing).
It looks for `audioLink.name`, which defaults to `puppetroid`. Give nearby
hosts distinct names. The owner recognizes the Android 14 emulator screens in
English and Korean. On an unfamiliar screen it stops and reports `UNKNOWN_SCREEN`.

On a device with `audioLink`, the owner keeps the phone connected to the host between
calls, so an answer goes to the phone at once. If the link is down at that moment, the
phone rings for up to 10 more seconds while the owner waits for it. If the link does
not come up, `answer` returns `no_audio_link` and the call keeps ringing. You can try
again. Declare `audioLink` for a phone that nobody uses for calls by hand.
[Why the link stays up](../design/audio-link.md#why-the-link-stays-up) says what happens
otherwise.
