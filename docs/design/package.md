# Package

The package `puppetroid` holds the owner and [the gateway](gateway.md). Its program is `puppetroid-owner`. The owner runs every effect on the phone: it starts adb, reads and
writes the phone, schedules reconcile, serves the socket, and writes
`status.json`. The other adapters, the call service and the helper of the
audio link are packages of their own, see [the contract](overview.md#the-contract). The
Nix module writes what the owner needs, and [systemd and
udev](#systemd-and-udev) lists the rest:

- `/etc/puppetroid/config.json`
- the `puppetroid.service` unit, whose `ExecStart` runs `puppetroid-owner serve`,
  and whose `ExecStartPre` applies the udev rule to the phones that are
  plugged in and signs the companion when a keystore is set
- the udev rule that gives the owner's user access to Android USB devices

The package wraps its executable so that `PATH` starts with the external tools
it calls. On the phone's host it needs no other tool. On an operator's
machine, [Hosts](cli.md#hosts) needs that machine's own `ssh`.

A second package, `puppetroid-client`, holds [the client](cli.md#the-client) `puppetroid` for a
person or an agent with a token. It is Python without a dependency and imports nothing of
the owner. What both programs print, and the functions of a script, stand once in the source. The
client has symbolic links to these files, and its package holds copies.

| Package | Tools on `PATH` | Used on |
| --- | --- | --- |
| `puppetroid` | adb | The phone's host, where the NixOS module uses it, and the operator's machine, for [Hosts](cli.md#hosts) |
| `puppetroid-client` | none | Any machine of a person or an agent with a token |

scrcpy brings SDL and FFmpeg, which a headless host does not need. The
host package carries only scrcpy's server jar, for the panel.
[Remote view](../plan/handoff.md#remote-view), which is planned, needs adb and scrcpy on the person's
machine. The host and the client can run different versions, so the client sends the version
of the owner's protocol with each op, and the owner refuses one that it does not speak.

## systemd and udev

| Piece | What it does |
| --- | --- |
| `puppetroid.service` | Runs `puppetroid-owner serve` as the user `puppetroid`, with `PUPPETROID_UIAUTOMATOR_APK`, `Type=notify`, `RuntimeDirectory=puppetroid`, `StateDirectory=puppetroid`, and `reloadTriggers` on the config JSON. `LoadCredential=` loads each file of [Secrets and credentials](../guide/host-and-phone.md#secrets-and-credentials). Before each start, an `ExecStartPre=` step runs `udevadm trigger` as root for the Android devices that are plugged in, so that the udev rule below holds for them too. With a companion keystore, another one signs the companion |
| `puppetroid-gateway.service` | With `gateway.enable`, runs `puppetroid-owner gateway` as the user `puppetroid-gateway`, in the sandbox of the adapters. It starts after `puppetroid.service` and goes on while that one stops or starts again. See [The gateway](gateway.md) |
| `puppetroid-<name>.service` | Runs a chat adapter or the call service as its user, after and with `puppetroid.service`. See [Adapter options](adapters.md#adapter-options) |
| udev rule | Gives the group `puppetroid` access to every Android USB device. The serial is unknown at build time, so one rule matches every Android device, and the owner matches serials at run time. It matches `ID_DEBUG_APPLIANCE=="android"`, which systemd's `70-uaccess.rules` sets from the adb, fastboot and DbC interface classes since systemd 258, so the module keeps no vendor list. The rule goes in `services.udev.extraRules`, which lands after that file. An assertion fails evaluation when `systemd.package` is older than 258 |
| `/run/puppetroid/owner.sock` | Owned by `puppetroid:puppetroid-adapters` with mode 0660. The group holds the adapters' users and nothing else. The owner sets the group itself, from `serve --adapters-group`, and holds it as a supplementary group. With `operators`, an ACL entry also gives the group `puppetroid-operators` read and write. The runtime directory has mode 0751, so a member of either group can pass through it and cannot list it |
| `/run/puppetroid/client.sock` | Owned by `puppetroid:puppetroid-gateway` with mode 0660. The module makes the user and the group `puppetroid-gateway`, and only the gateway runs as it. The owner sets the group itself and holds it as a supplementary group. See [The client socket](owner.md#the-client-socket) |
| `/run/puppetroid/audio.sock` | Owned by `puppetroid:puppetroid` with mode 0600. With `audioLink.enable`, an `ExecStartPost=` step of the unit adds an ACL entry that gives the helper's user read and write. See [The audio of a call](calls.md#the-audio-of-a-call) |
| `puppetroid-audio.service`, `puppetroid-bluealsa.service` | With `audioLink.enable`, the helper and BlueALSA, each with a user of its name, the sandbox of an adapter without the internet, and no capability. BlueALSA also gets the address family `AF_BLUETOOTH`. The helper keeps the controller on while the owner wants the link, which is most of the time, and off otherwise and when it starts. An `ExecStopPost=` step turns it off when the helper ends in any way. Without a controller it waits for one. When BlueZ answers only that it is busy, the helper exits with the status 75, and one more step then restarts BlueZ. Neither unit nor `bluetooth.service` writes a core dump. A deployment that changes BlueZ or BlueALSA restarts the helper too, which would otherwise start them again from their old units |
| `bluetooth.service` | With `audioLink.enable`, on. The controller is not powered at boot, because the helper turns it on. BlueZ runs without Low Energy, with every plugin excluded, `Restart=on-failure` and a watchdog. BlueZ does not search the services of a phone by itself, and an `ExecStopPost=` step turns off each controller that is there. The bus policy lets root, BlueALSA and the helper call BlueZ, and only the helper call BlueALSA, beside the calls of BlueZ to its profile. The same users hear the signals, and nobody else does: root and BlueALSA those of BlueZ, the helper those of both. The build fails when another package of the host names either in a bus policy |
| `puppetroid-<name>-cli.socket`, `puppetroid-<name>-cli@.service` | With `operators`, the CLI socket of a chat adapter or of the call service, and the unit that serves one connection as the adapter's user. It logs each command to the journal as `puppetroid-<name>-cli`. See [Adapter options](adapters.md#adapter-options) |
| `puppetroid-<name>-command.socket`, `puppetroid-<name>-command@.service` | The socket `/run/puppetroid-commands/<name>.sock` of each chat adapter and of the call service, owned by `puppetroid` with mode 0600, and the unit that runs one command for the owner as the service's user. See [The commands of a service](owner.md#the-commands-of-a-service) |
| polkit rule | With `operators`, lets the group `puppetroid-operators` start, stop and restart the `puppetroid-<name>.service` of each chat adapter and of the call service, and nothing else |
| `/run/puppetroid/handoff/<device>.sock` | Planned. Exists only during a handoff. Owned by `puppetroid:puppetroid-operators` with mode 0660 |
