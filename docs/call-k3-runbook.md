# Runbook: K3 on the real phone

This runbook turns the rows P1 to P11 of
[K3](call-plan.md#k3-the-prototype-on-the-real-phone) into steps. The
prototype is BlueALSA 4.3.1 in the hands-free role, on the host's BlueZ
5.87 with every BlueZ plugin excluded, as K2 left it. The prototype is
deleted when K3 ends, and so is this runbook.

Nothing below has run on the host or the phone. Every command is untested.
The host's configuration with the prototype on was built, and its
contents were read from the build: the service, the tools on the path, and
the bus policy.

## Who does what

Each step names its actor.

- **Operator** runs the commands of the host as root, deploys, places calls from another
  phone, changes the carrier's forwarding, and handles the phone
  physically. Only the operator does these.
- **Claude** acts on the phone through the owner, and nowhere else. It runs
  `puppetroid shell` for a shell command on the phone and `puppetroid run`
  for screen ops in a lease, as the operator's user on the host, for
  example `ssh <host> 'puppetroid run --lease 120 -f /dev/stdin' < script.py`.
  It never uses adb directly, the owner's adb socket, or root on the host.
  It runs no command on the host that needs root.

The commands below say `sudo`. The operator's user has no `sudo` on the host, so
the operator logs in as root and leaves the word out. BlueZ and BlueALSA answer
root and the owner's user only, because whoever holds the link can dial.

Pairing, test calls and the dialer role need the operator's approval. The
operator gave it for K3. The table under [Approvals](#approvals) shows which
row uses which one.

## Before the first row

1. **Operator.** In dots, turn the prototype on with one line in the host's
   configuration, then deploy the host.

   ```nix
   mulatta.hfpPrototype.enable = true;
   ```

   The deploy adds the bus policy and starts `bluealsa`. It does not power
   the controller.

2. **Operator.** On the host, check the service and the bus policy.
   Untested.

   ```sh
   systemctl status bluealsa
   sudo busctl get-property org.bluealsa /org/bluealsa org.bluealsa.Manager1 Profiles
   busctl get-property org.bluealsa /org/bluealsa org.bluealsa.Manager1 Profiles
   ```

   The second command lists `hfp-hf` and no other profile. The third,
   without `sudo`, fails with `Access denied`.

3. **Operator.** Make a private directory for the results. The captured
   audio holds a person's voice, so it stays in this directory, and the
   directory is deleted when K3 ends. Untested.

   ```sh
   umask 077
   mkdir -p ~/k3
   ```

4. **Claude.** Turn the phone's Bluetooth on and read it back. This also
   answers the measure of K3 that asks which command does it. Untested.

   ```sh
   puppetroid shell -- cmd bluetooth_manager enable
   puppetroid shell -- settings get global bluetooth_on
   puppetroid shell -- sh -c 'dumpsys bluetooth_manager | grep -m 3 -i -E "enabled|state"'
   ```

   `bluetooth_on` reads `1`. K3 does not declare Bluetooth in the device's
   `settings`. That is K4's change.

## Pairing: P11, then P2

1. **Operator.** Power the controller on and open a pairing window, in
   `sudo bluetoothctl`, which stays open through the pairing. Untested.

   ```text
   power on
   agent DisplayYesNo
   default-agent
   pairable on
   discoverable on
   show
   ```

   `show` prints the controller's `Alias`, which the phone lists. BlueZ
   ends `discoverable` after 180 seconds, as K2 set it.

2. **Claude.** Open the phone's Bluetooth settings, and in a lease tap the
   host's alias and read the pairing dialog. The script prints every text
   on the screen and the texts that hold a six-digit number, then holds the
   lease until that text is gone, so no restore of the screen closes the
   dialog. Run it with `--lease 300`. Untested.

   ```sh
   puppetroid shell -- am start -a android.settings.BLUETOOTH_SETTINGS
   ```

   ```python
   import re

   ALIAS = "<the alias that show printed>"
   d(text=ALIAS).wait(timeout=60)
   d(text=ALIAS).click()
   d.wait_idle()
   texts = [n["text"] for n in d.nodes() if n["text"]]
   codes = [t for t in texts if re.search(r"\b\d{6}\b", t)]
   print(texts)
   print(codes)
   if codes:
       d(text=codes[0]).wait_gone(timeout=200)
   ```

   Claude taps nothing in the dialog. If the dialog offers access to
   contacts or call history, Claude reports that box and its state.

3. **Operator.** Compare three numbers: the one `bluetoothctl` shows in
   `Confirm passkey`, the one on the phone's screen, and the one Claude
   read. If all three match, answer `yes` in `bluetoothctl` and tap the
   phone's pair button, with the contacts box off. If they differ, answer
   `no`.

4. **Operator.** Close the window and trust the phone, still in
   `bluetoothctl`. Untested.

   ```text
   devices Paired
   trust <phone address>
   pairable off
   discoverable off
   show
   ```

   `show` lists the host's own profiles under `UUID`. P2 wants `Handsfree`
   and no audio sink, phonebook or message profile. Generic Access and
   Generic Attribute are BlueZ's own and are expected. Keep the phone's
   address in a shell variable on the host, never in this repository.

   ```sh
   PHONE=<phone address>
   DEV=/org/bluealsa/hci0/dev_${PHONE//:/_}
   ```

5. **Claude.** P2 on the phone: open the details of the paired host in
   Bluetooth settings and print the screen's texts with `d.nodes()`. P2
   passes when only the call profile is on, and contacts and messages are
   off or absent.

**Record.** P11: whether Claude read the phone's passkey, and whether it
matched. P2: the host's `UUID` list and the toggles that the phone showed.

## P3: the hands-free handshake

The phone connects the hands-free profile after the pairing. BlueALSA logs
each AT command at debug level.

1. **Operator.** Read the handshake from BlueALSA's log. Untested.

   ```sh
   journalctl -u bluealsa -b -o short-precise | grep -E 'AT message|Sending AT|state transition'
   ```

   The response to `+BRSF` is the phone's feature bits. The responses to
   `+CIND` are its indicators. A `state transition` line that ends in `9`
   is `HFP_SLC_CONNECTED` in BlueALSA's `src/hfp.h`, so the handshake
   finished.

2. **Operator.** Start a capture of the controller's traffic for the
   calls that follow, with SCO packets, in its own terminal. Untested.

   ```sh
   sudo btmon -S -w ~/k3/p3.btsnoop
   ```

3. **Caller ID.** BlueALSA 4.3.1 never sends `AT+CLIP=1`, so the phone sends
   no caller number over the link until something does. The only tool that
   can send it is `bluealsa-rfcomm`, which can send any AT command, a dial
   among them. The operator decides whether to use it once for this. If
   yes, **Operator**, untested:

   ```sh
   sudo bluealsa-rfcomm "$DEV"
   ```

   Type `AT+CLIP=1`, wait for `OK`, and type nothing else. Leave it open
   for the call in step 4, which prints `RING` and `+CLIP: ...` there.

4. **Operator.** Call the phone from another phone, let it ring three
   times, and hang up on the calling side.

**Record.** The phone's feature bits and indicators, and whether a `+CLIP`
line arrived with a number. Write the number's form, such as national or
international, and never the number.

## P1, P4 and P5: the first answered call

1. **Operator.** Read the SCO counters before the call. Untested.

   ```sh
   sudo hciconfig hci0 | grep -E 'RX bytes|TX bytes'
   ```

2. **Operator.** Call the phone from another phone.

3. **Claude**, or a person at the phone. Answer on the phone's screen. Claude
   does it in a lease: read the ringing screen with `d.nodes()`, then tap or
   swipe the answer control it names. Before the operator's call, Claude
   writes and shows that script.

4. **Operator.** During the call, find the PCMs and their rate. Untested.

   ```sh
   sudo bluealsa-cli list-pcms
   sudo bluealsa-cli info "$DEV/hfphf/source"
   ```

   `info` gives `Codec` and `Rate`. CVSD runs at 8000 Hz and mSBC at
   16000 Hz. Set `RATE` to the rate it printed.

5. **Operator.** P4: capture 30 seconds of the other party's voice and send
   30 seconds of tone. The person on the other phone talks the whole time
   and says whether the tone is heard. Untested.

   ```sh
   sudo timeout 35 bluealsa-cli open "$DEV/hfphf/source" > ~/k3/p4-in.raw &
   sox -n -t raw -r "$RATE" -e signed -b 16 -c 1 - synth 30 sine 440 vol 0.3 \
     | sudo bluealsa-cli open "$DEV/hfphf/sink"
   wait
   ```

6. **Operator.** P1: read the counters again before hanging up. Both `sco`
   counters must have risen. Untested.

   ```sh
   sudo hciconfig hci0 | grep -E 'RX bytes|TX bytes'
   ```

7. **Operator.** Hang up, copy `p4-in.raw` to the operator's own machine,
   play it, and delete the copy. Untested.

   ```sh
   play -t raw -r "$RATE" -e signed -b 16 -c 1 p4-in.raw
   ```

8. **Operator.** P5: if the codec was mSBC, run one more call with CVSD
   only. Stop the service, run BlueALSA in the foreground without mSBC,
   repeat steps 2 to 5, then stop it with Ctrl-C and start the service
   again. Untested.

   ```sh
   sudo systemctl stop bluealsa
   sudo bluealsa --loglevel=debug -p hfp-hf -c -msbc
   sudo systemctl start bluealsa
   ```

**Record.** P1: the `sco` counters before and after, and that the overlay
of K2 was in place. Whether the overlay was needed is known only from a
call without it, which needs a deploy without the overlay. That is the
operator's choice. P4: whether the voice was clear and whether the tone was
heard. P5: the codec of the first call, whether bit 9 of the phone's
`+BRSF`, codec negotiation, was set, and whether CVSD alone carried the
call.

## P6: an hour

1. **Operator.** Read the SCO counters, call the phone, and Claude or a
   person answers, as in the call above.

2. **Operator.** For the length of the call, count the bytes received and
   send a quiet tone, each in its own terminal. Untested.

   ```sh
   sudo bluealsa-cli open "$DEV/hfphf/source" | wc -c > ~/k3/p6-bytes
   sox -n -t raw -r "$RATE" -e signed -b 16 -c 1 - synth 3600 sine 440 vol 0.05 \
     | sudo bluealsa-cli open "$DEV/hfphf/sink"
   ```

3. **Claude.** Keep the access point and adb busy for the hour: six runs of
   600 seconds, each of which reads the screen every 2 seconds, and one
   long download or video on the phone, opened with `d.app_start(url=...)`.
   Untested.

   ```python
   import time

   end = time.monotonic() + 590
   while time.monotonic() < end:
       d.nodes()
       time.sleep(2)
   ```

4. **Operator.** After 60 minutes, hang up on the other phone and read the
   counters again.

**Record.** Bytes expected are `RATE × 2 × seconds of the call`, against
the number in `p6-bytes`. SCO drops are the SCO disconnects in the btmon
capture and in `journalctl -u bluealsa` during the call. AT errors are the
`ERROR` lines on the AT channel. This row also covers K2's open check that
the phone keeps its network and the owner keeps USB while the controller
is powered.

## P7: audio after an answer

1. **Operator.** Call the phone. **Claude** answers through the screen, as
   above.

2. **Operator.** Read from the btmon capture the time of the phone's
   call-active indicator, a `+CIEV` line, and of the first SCO packet.
   Untested.

   ```sh
   btmon -t -r ~/k3/p3.btsnoop | grep -n -E 'CIEV|Synchronous Connect Complete|SCO Data'
   ```

The run in which the companion answers with `call.answer` needs `calls` on
the device, which gives the companion the dialer role, and an adapter on
the host that claims `calls` and sends the op. The host has no such
adapter. That run waits for one.

**Record.** Whether SCO came up with no tap beyond the answer, and the time
from the indicator to the first SCO packet.

## P8: the link comes back

For each case, take the time from the event to the next `state transition`
line that ends in `9` in `journalctl -u bluealsa -o short-precise`.

1. **Claude**, or the operator by hand. Restart the phone. Untested.

   ```sh
   puppetroid shell -- svc power reboot
   ```

2. **Operator.** Restart BlueZ, then power the controller on again, since
   K2 keeps it off at start. Untested.

   ```sh
   sudo systemctl restart bluetooth
   sudo bluetoothctl power on
   ```

3. **Operator.** Reboot the host, then power the controller on. Read the
   controller's address with `bluetoothctl show`. It must be the same as
   before, which is K2's open address check.

4. **Operator.** Take the phone out of range. The phone is on USB, so this
   needs a longer cable or a shield, and the operator decides how.

**Record.** Each time, and whether the host or the phone reconnected.
BlueZ's reconnecting plugin is excluded, so the phone may be the only side
that does.

## P9: an adapter's user is refused

While the link is up. **Operator.** Run each check as an adapter's user
with the unit's address families. Each must fail. Untested.

```sh
U=$(systemctl show -p User --value puppetroid-sms)
run() { sudo systemd-run --wait --pipe --quiet --uid="$U" -p RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6" -- "$@"; }
run scotest -n "$PHONE"
run rctest -n "$PHONE"
run busctl call org.bluez / org.freedesktop.DBus.ObjectManager GetManagedObjects
run busctl get-property org.bluealsa /org/bluealsa org.bluealsa.Manager1 Profiles
```

**Record.** Each error. The two socket checks fail at the socket's
creation. The two bus checks fail with `Access denied`.

## P10: the link drops in a call

1. **Operator.** Call the phone, and Claude or a person answers.

2. **Operator.** Turn the controller off during the call. Untested.

   ```sh
   sudo bluetoothctl power off
   ```

3. **Operator.** Listen at the phone and on the other phone.

**Record.** Where the phone sends the audio, and whether the call stays up.
The owner ending the call through the companion is built in K4, so this run
records that the call stayed up or what ended it.

## Measures beside the rows

- **Claude.** Whether reconcile could read the phone's list of bonds.
  Untested.

  ```sh
  puppetroid shell -- sh -c 'dumpsys bluetooth_manager | grep -i -A 5 bonded'
  ```

  Record whether the list is there and how many entries it has, never the
  addresses.

- **Operator**, then **Claude.** The operator sets the carrier's forwarding
  and calls the operator's own number from another phone, and declines it
  there. Claude reads the forwarded call's ringing screen with `d.nodes()`,
  and the btmon capture shows its `+CLIP` if step 3 of P3 ran. Record the
  number's form and any mark of forwarding.

## Approvals

| Approval | Rows |
| --- | --- |
| Bluetooth on for the phone | Every row |
| The bond | P11 and P2 make it. Every later row uses it |
| The dialer role | The run of P7 in which the companion answers, which waits for an adapter |
| Each test call | P1, P3, P4, P5, P6 for an hour, P7, P10 |
| The carrier's forwarding | The forwarded-number measure |

## After K3

1. Write each row's result and each measure into
   [call-plan.md](call-plan.md) with the date and the stack, BlueALSA 4.3.1
   on BlueZ 5.87, without addresses or numbers.
2. **Operator.** Delete `~/k3` on the host and every copy of the captures.
3. **Operator.** Power the controller off, remove the prototype's module
   and its import from dots, and deploy. The bond stays.
4. Delete this runbook.
