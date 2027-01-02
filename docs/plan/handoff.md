# Handoff

The handoff is planned. The owner has no handoff ops, no `handoff` or
`returning` state, and no relay yet.

Some work on the phone needs a person: a login that expired, an SMS
verification, a captcha, a dialog that no adapter knows. A handoff moves the
write turn from an adapter to an operator and back. It is a lease whose
holder is a person.

A client can already [take the phone](../design/write-turn.md#a-person-takes-the-phone)
with `device.take`, and that cuts off what runs. What is planned here is the request of an
adapter, the relay, and the reconcile run after the return.

1. An adapter calls `handoff.request` with a reason, or an operator runs
   `puppetroid-owner handoff take <device>` without one. An operator's take
   revokes the adapter's lease, the same way a timeout does.
2. The owner records the handoff and its reason in `status.json`. Telling a
   person about it is the job of a consumer that watches the status, such as
   an alert. The owner sends no notifications.
3. While the handoff lasts, reconcile does not write the device, and the
   owner opens the relay socket of [Remote view](#remote-view). The owner
   turns the panel on and stops checking it, so a person at the phone sees
   what the operator sees.
4. The operator runs `puppetroid-owner handoff return <device>`, or the handoff
   timeout passes. The owner closes the relay and every connection through
   it, stops any scrcpy server left on the phone, and runs reconcile once,
   because the operator may have changed declared state.
5. The adapter gets its turn back. It reads the screen again before it acts,
   because it cannot know what the operator did. The owner does not restore
   `idleScreen` on a return, because the operator may have left the screen
   where the adapter must continue.

`handoff.take` and `handoff.return` need a right of a client, which is not designed yet. The start and the end of the relay of
[Remote view](#remote-view) are audit records, like a maintenance op.

## Remote view

Remote view is planned with the handoff.

An operator sees and controls the screen with scrcpy, unchanged, from another
machine. scrcpy needs an adb server: it pushes its server to the phone and
opens a tunnel through adb. The owner's adb server is private, so during a
handoff the owner opens a relay socket,
`/run/puppetroid/handoff/<device>.sock`. Who may open it is open, because no group of the
host stands for the operators anymore. The relay copies bytes to the owner's adb server and
closes when the handoff ends.

`puppetroid view <host> <device>` on the operator's machine opens two SSH
forwards and runs scrcpy through them. It follows scrcpy's tunnel guide
(`doc/tunnels.md`) with a forward tunnel:

```sh
ssh -o ExitOnForwardFailure=yes -N \
  -L 5038:/run/puppetroid/handoff/<device>.sock \
  -L <port>:localhost:<port> <host>
ADB_SERVER_SOCKET=tcp:localhost:5038 \
  scrcpy -s <serial> --force-adb-forward -p <port> -m 1024 --max-fps 15 -b 2M --no-audio
```

`<port>` is the scrcpy port that `handoff.take` returned.

These facts were measured on the test phone with plain adb, before the owner
existed:

- Two scrcpy sessions run on one phone at once, each with its own `scid`.
- `--turn-screen-off` turns off the panel only. Android keeps drawing, and the
  mirror shows the screen at full brightness.
- Over WireGuard from outside, at about 15 ms round trip, a session with the
  options above followed every screen change at once. The first try, with
  scrcpy's defaults of 8 Mbit/s and audio, seemed to hang. That was not
  reproduced.
- scrcpy sends no frames while the screen does not change, so `--print-fps`
  shows 0 on a still screen. That is not a hang.
- At the native 1080x2408, the phone's hardware encoder failed, and scrcpy
  retried at a lower size. `-m 1024` avoids the failure.
- Without a forward through SSH, `ADB_SERVER_SOCKET` makes adb start a local
  server on the forwarded port, and that server then holds the port. The CLI
  checks the forward before it runs adb.

`--stay-awake` changes `global.stay_on_while_plugged_in` while scrcpy runs and
restores it when scrcpy exits, so it fights reconcile over a declared setting.
`puppetroid view` never passes it. Declare
`settings.global.stay_on_while_plugged_in` instead.
