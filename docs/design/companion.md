# The companion

adb cannot run a notification's reply action with a text, so a small app on the
phone does it. The companion is an Android app in `android/companion/`. It
holds a notification listener and knows no specific app. It also reads the SMS
store and sends SMS for the [SMS ops](messages.md#sms-ops), and holds the default dialer
role for the [call ops](calls.md#call-ops).

`adb reverse` connects the companion to the owner. For each link the owner
creates a token and a name, runs `adb reverse localabstract:<name> ...`, and
starts the companion with both. The command depends on what
[keeps the companion running](#what-keeps-the-companion-running):

| The device declares | The owner runs |
| --- | --- |
| `notifications` for an app, or `lockOnUnplug` | `am broadcast -n puppetroid.companion/.TokenReceiver --es token <token> --es address localabstract:<name>` |
| Only `sms`, `calls`, or both | `am start-foreground-service -n puppetroid.companion/.LinkService --es token <token> --es address localabstract:<name>` |

Each start drops the companion's current link and connects once. The
companion never reconnects on its own, so the owner starts it again with a new
token after a link breaks. The companion takes only a `localabstract` address.

Every app may connect to the `localabstract` socket that `adb reverse`
creates, and may bind a name while no reverse holds it. The name is new for
each link and secret, so an app has nothing to connect to or bind.
[What apps can reach](boundary.md#what-apps-can-reach) says what such an app
can and cannot do to the link.

Each line is one JSON object in UTF-8 and at most 262144 bytes before its
newline. A peer closes the link on a longer line:

| Direction | Message | Fields |
| --- | --- | --- |
| Phone to host | `hello` | `token`, `session`, `version`, `dropped` |
| Phone to host | `keys` | `keys`: each notification that the companion posted in this session and that was not removed since, as `key` and `package`. `last`: false when another `keys` line follows. Sent on each link right after `hello` |
| Phone to host | `posted` | `seq`, `package`, `key`, `tag`, `post_time`, `title`, `text`, `messages`, `truncated`, `is_group`, `shortcut_id`, `shortcut_label`, `extras`, `actions` |
| Phone to host | `piece` | `stream`, `data`, and on the last one `last` and `sha256`. See below |
| Phone to host | `result` | `id`, `outcome`, and `reason` when it is `failed` |
| Phone to host | `removed` | `package`, `key`, `reason`. The owner uses `package` to find the adapters and does not pass it on |
| Phone to host | `rows` | `id`, and `rows` or `error`. See [SMS ops](messages.md#sms-ops) |
| Phone to host | `part` | `id`, and `size`, the bytes of the whole part, or `reason` and maybe `detail`. With `size` it names the stream whose name is `id`. See [SMS ops](messages.md#sms-ops) |
| Phone to host | `row` | `table`, `id`: the newest row of a table of the SMS store, when it is newer than the last that the companion sent on this link, or when an MMS that a read left out can be read |
| Phone to host | `sent` | `id`, `outcome`, and when it failed `reason` and maybe `detail` |
| Phone to host | `stored` | `id`, and `size` and `sha256`, those of the file that the companion holds, or `reason`, the class of the exception |
| Phone to host | `fetched` | `stream`: an app has read each byte of this file of an adapter. See [When the app has the file](share.md#when-the-app-has-the-file) |
| Phone to host | `withdrawn` | `id`, and `streams`, those of the files that `withdraw` took from the apps |
| Phone to host | `shared` | `id`, the one that the owner gave to the screen `.Share`, `outcome`, and when it failed `reason` and maybe `detail`. See [A share](share.md#a-share) |
| Phone to host | `call` | `call`, `state` (`ringing`, `dialing`, `active`, `held`, or `ended`), `number` or null, `dialed`, `app`, `request` on the first call that goes out after a `dial`, on `held` `explained`, and on `ended` `cause` (`host`, `remote`, `link`, or `other`) and `ms`, the time since the call became active or null. See [What the companion reports](calls.md#what-the-companion-reports) |
| Phone to host | `calls` | `calls`: each call that is on, with the fields of a `call` line and `answered`, which is true when the companion took an `answer` for it. Sent once on each link, after the ends that no owner has read yet |
| Phone to host | `pong` | None. The answer to each `ping` |
| Host to phone | `ack` | `seq` |
| Host to phone | `reply` | `id`, `key`, `action`, `text` |
| Host to phone | `act` | `id`, `key`, `action` |
| Host to phone | `limits` | `file`, `total`: the device's `media.maxFileBytes` and `media.maxTotalBytes` |
| Host to phone | `read` | `id`, `after`, `limit`, as `sms.read` takes them |
| Host to phone | `part` | `id`, `part`, `offset`, as `sms.media` takes them |
| Host to phone | `send` | `id`, `address`, `text` |
| Host to phone | `answer`, `end` | `id`, `call`. The companion answers each with one `result` |
| Host to phone | `dial` | `id`, `number`, `request`. The companion answers with one `result`, which says only whether Android took the request. See [Dialing](calls.md#dialing) |
| Host to phone | `ping` | None. The first when the owner has read `calls`, then one every 2 seconds. The companion's link is up from the first one on |
| Host to phone | `piece` | `stream`, `data`, `last`, and on the last one `id`: bytes of a file that an adapter put. The companion answers the last one with one `stored`. See [Files and shares](share.md) |
| Host to phone | `clear` | `streams`. The companion deletes the files of these streams, those that are not whole too |
| Host to phone | `withdraw` | `id`. The companion deletes each file that a share offered, and an app that has one open gets no more of it. It answers with one `withdrawn`. See [A share that was cut off](share.md#a-share-that-was-cut-off) |

- The companion sends every extra whose value is a number, a boolean, or a short
  string. An adapter can then follow a format change of its app without a new
  APK.
- Other apps on the phone may reach the socket. The owner creates a token for
  each connection and passes it to a receiver or a service of the companion
  that requires `android.permission.DUMP`. The adb shell holds that
  permission, and ordinary apps cannot get it.
- The companion keeps up to 500 notifications in memory until the owner
  acknowledges them, and counts those that it drops. The owner keeps up to 500
  notifications per device that an adapter has not acknowledged, in memory only,
  never on disk, so an adapter that subscribes again receives them. Both sides
  drop their oldest notification first, and adapters learn of each loss through
  a `dropped` event. See [The socket](owner.md#the-socket). Its `ack` names the
  highest `seq` up to which every adapter whose `requires` gives a
  notification's app `notifications` acknowledged that notification. A notification that no
  adapter reads counts as acknowledged at once.
- A reply action cannot leave the phone. The companion keeps the latest action
  of each notification `key` in memory. `session` changes when the companion
  restarts, and every older `key` is then invalid. Notifications that are still
  shown are sent again under the new session.
- The actions of the 500 keys that were posted last are kept. `keys` states
  those of them whose notification was not removed, also when the owner
  acknowledged it before, on as many lines as they need.

Bytes cross the link as a stream of `piece` messages, because a line is too
short for a file:

| Field | Content |
| --- | --- |
| `stream` | The name of the stream, which the sender picks and uses once on a link |
| `data` | At most 180000 bytes in base64 |
| `last` | True on the final piece, which may carry no bytes. A stream without bytes is one final piece |
| `sha256` | On the final piece, the SHA-256 of all the bytes of the stream, in hex |

- The pieces of a stream arrive in order. Other messages, and the pieces of
  another stream, may come between them.
- The companion has one queue for the link and one ahead of it, for `hello`, `keys`,
  `calls`, `call`, and the `result` of an `answer`, a `dial` or an `end`. It empties the one
  ahead before each line, so news of a call waits for one line at most and not for
  the files.
- A stream means nothing alone. A later message names it and says what the
  bytes are. For [the media of a message](messages.md#media-of-a-message) that is the
  `posted` line, whose entry names the stream in `media.id`. The companion
  sends the pieces of a notification's files ahead of that line. For a part of
  an MMS it is the `part` line. Each `part` request gets a stream of its own,
  which is one final piece.
- The receiver joins the pieces and compares the hash. It stops keeping a
  stream that passes its limit for one file, and gives up the oldest stream
  that no message has named yet when those streams pass its total. Neither
  closes the link. The message that names the stream reports it, as `lost`,
  `too_large`, or `dropped`.
- A piece that is malformed, and a piece for a stream after its final one,
  close the link.
- Streams that no message named when the link ends are thrown away.

A file that an adapter puts crosses the link the other way, as pieces of the same
size. Only the last one has an answer, `stored`, which carries the size and the
hash, so the owner's `piece` has no `sha256`. The owner sends the next piece when
the socket took most of the one before, so other lines wait for what the socket and
adb hold and not for the file. On the Android 14 emulator a file of 95 MiB took
about 10 seconds this way, and 15 to 19 with an answer for each piece. `adb push`
took 1. No real phone was measured.

A notification moves from the phone to the host at these times:

- While the link is up, the companion sends each notification as soon as
  Android posts it.
- While the link is down, the companion holds up to 500 notifications and sends
  them after its next `hello`. Past 500, it drops the oldest and counts it in
  `dropped`.
- The companion forgets a notification once the owner's `ack` covers it, and
  not before, unless the 500 are full.
- If Android kills the companion's process, every notification that the
  companion held and the owner did not receive is lost, and no `dropped` count
  shows it, because the count lived in that process. When the listener starts
  again, it posts every notification that the phone still shows under a new
  session, so only those that the phone no longer shows stay lost.

The owner opens the link of a device while the phone is connected and one of
the device's apps declares `notifications`, or the device declares `sms` or
`calls`:

1. It picks a name, `puppetroid-` and 128 random bits in hex, listens on a
   socket of a random name under `companion/` in its runtime directory, and
   runs `adb reverse localabstract:<name> localfilesystem:<that socket>`. adb
   supports a `localfilesystem` socket on the host side of a reverse on every
   host but Windows, by `socket_spec.cpp`. When the reverse fails, the owner
   sends no token, so the companion connects only to the socket that adbd
   holds.
2. It starts the companion with a new random token and the name, through the
   shell's standard input, so neither is in the host's process list.
3. It accepts one connection and removes the reverse with `adb reverse
   --remove`, also when no connection came. Steps 1 to 3 have 15 seconds
   together. When they end while adb still makes the reverse, the owner waits
   for adb and removes the reverse then. The connection that adbd already
   passed on stays open, so while the link is up no socket of that name exists
   on the phone.
4. The first line must be `hello` with that token and `version` 15 within
   another 15 seconds. The token is good for that one connection. A companion
   of another version fails here, and the owner logs the version. Where the
   owner holds the APK, the next reconcile run installs the companion that
   matches. An owner that is older than the companion does not get that match,
   because the versionCode of an APK is a floor and Android refuses a lower
   one. Its link stays down until the owner is new again or the companion is
   uninstalled.
5. The `keys` lines must follow, up to the one with `last`, within another 15
   seconds. Until then the link is not up, and a reply gets `not_connected`.

A wrong token, a message of an unknown type, a line that is not a JSON object,
and a line longer than 262144 bytes before its newline each close the link.
After any break the owner tries again every 5 seconds while the phone stays
connected, with a new token and a new name. The companion never connects by
itself.

Either side sees a dead link within seconds:

- The owner sends `ping` every 2 seconds once it has read the companion's `calls`, and
  the companion answers each with `pong`. Any line counts as a sign of life, so a long stream of pieces does
  not need a `pong` to arrive on time.
- The owner closes a link that brings no line for 6 seconds. Its `link`
  record in the audit says `no line from the companion in 6 s`.
- The companion closes a link that brings no line for 6 seconds, through the
  receive timeout of its socket.
- When the companion drops a link, for a new start or an error, it shuts
  the socket down before it closes it. Android's `LocalSocket.close` alone
  does not end a read that waits on the socket, and Linux keeps the socket
  open while that read waits, so the owner saw no end until it next wrote to
  the link.

A reply has one of three outcomes:

| Outcome | Meaning |
| --- | --- |
| `executed` | Android accepted the reply action. It does not say that the app delivered the text |
| `failed` | The action did not run, for example because the `key` is unknown |
| `unknown` | The link broke, or 30 seconds passed, between the request and the result |

A `failed` reply has a `reason`, one of a fixed set of codes. An adapter
branches on the code:

| `reason` | Who decided | What happened | What the adapter does |
| --- | --- | --- | --- |
| `not_connected` | The owner | No link to the companion was up, so the owner sent nothing | It may send the same reply again later. The owner opens a new link every 5 seconds while the phone is connected. If the companion restarted in the meantime, the next try gets `session_ended` |
| `session_ended` | The owner | The link is up under another `session`, so the companion restarted and the owner sent nothing | It may send the same reply again, to a notification of the new session. The companion sends the notification again under the new session if the phone still shows it, and the adapter replies to that event |
| `unknown_key` | The owner | The link is up under this `session`, and the owner does not know the `key`, or its notification was removed and the companion could not run the reply action any more. The app got nothing | It may send the same reply again, to a newer notification |
| `rejected` | The companion | The companion received the reply and did not run the action. `detail` holds the companion's text, such as `unknown key`, `no action 1`, `action takes no text`, or `action canceled` | It does not repeat this reply, because the companion would give the same answer |

The owner never repeats a reply. An adapter must not repeat one whose outcome is
`unknown`, or a person may get the same message twice.

## What keeps the companion running

Android 14 freezes a process that it holds only as a cache, about 10 seconds
after the process last had work. A frozen companion answers no `ping`, so the
owner closes the link. Something must keep the companion out of the cache
while its link is up:

- **The notification listener.** Android binds an allowed listener as a
  foreground service, for as long as the listener is allowed. The owner allows
  it on a device that declares `notifications` or `lockOnUnplug`. Such a
  device needs nothing else.
- **A foreground service.** On a device with only `sms` or `calls`, the
  companion would get every app's notifications if the owner allowed the
  listener. The owner starts `.LinkService` instead. The service starts the
  link, and it stops when the link closes. A new link starts it again.

Android 12 and later let an app start a foreground service from the background
only in a few cases, and a broadcast from the shell is not one of them. A
start by the shell itself is allowed: `ActiveServices` in Android 14, 15 and
16 passes a caller with the shell's UID. The service requires
`android.permission.DUMP`, like the receiver, so no app can start it.

Its type is `specialUse`, which Android limits to no length of time.
`dataSync` may run for 6 hours a day on Android 15, `shortService` for 3
minutes, and `connectedDevice` asks for a permission over a radio or a USB
device that the companion has no use for.

A foreground service must carry a notification. The companion does not request
`POST_NOTIFICATIONS`, so Android 13 and later do not show it, and no
notification listener gets it. An older Android shows it. Android 13 and later
still list the companion among the active apps in the quick settings. When a
person stops it there, Android ends its process and the link closes. The owner
opens a new link after its usual 5 seconds, which starts the service again.

The `sms` and `calls` checks see that the service holds the link. The
`audio-bond` check leaves the phone idle for 15 seconds, about a minute after
the link came up, and sees no second link. Without the service, the owner
closed the link three times in 60 seconds. A real phone is not checked yet, and
a vendor's battery manager may treat the service in another way.

The APK contains only Java code and XML resources, the admin's policy and the
icon, so one build runs on every phone. nixpkgs has no
`aapt2` for ARM Linux. A configuration for an ARM host takes the unsigned APK
from the packages of `x86_64-linux`, so it needs a builder or a cache for that
system. The host signs the APK at start, as
[The companion's signing key](../guide/host-and-phone.md#the-companions-signing-key) describes.

## Locking on unplug

A phone that someone takes from its host should be locked. With
`lockOnUnplug`, the companion locks the phone when it loses USB power:

1. The companion holds a device admin, `puppetroid.companion/.Admin`, whose
   policy file lists only `force-lock`. The admin can lock the screen and
   nothing else.
2. The notification listener runs in a process that Android keeps alive
   while it is bound. When the listener starts, it registers a receiver for
   `ACTION_POWER_DISCONNECTED`. Android 8 and later deliver this broadcast
   only to receivers registered at run time, never to one that a manifest
   declares.
3. On the broadcast, the receiver calls `DevicePolicyManager.lockNow()` if the
   admin is active. Without the admin it only logs the broadcast.

The owner keeps the admin as the resource `admin`, which
[Observe commands](reconcile.md#observe-commands) and the actions under [Types](reconcile.md#types)
describe. The receiver that removes the admin requires
`android.permission.DUMP`, like the token's, so another app cannot make the
companion give up its admin.

`BatteryService` in Android 14 sends `ACTION_POWER_DISCONNECTED` when the plug
type goes from any charger to none. `cmd battery unplug` sets every charger
offline and runs the same code, so the emulator check `lock` uses it in place
of a cable. On the Android 14 emulator, with a PIN set, ten such unplugs
showed the keyguard after a median of 0.58 seconds, at most 0.64 seconds. A
notification still reached the test adapter, and a reply still reached the
test app, while the keyguard showed. A real phone is not checked yet.
