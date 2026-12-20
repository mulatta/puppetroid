# Trust boundary

## Rules

1. puppetroid controls a phone without root. Android does not let an
   unprivileged party change an app's permissions or its sandbox, so the
   control has to come from outside the phone.
2. A host that is physically connected to the phone controls it. Every
   operation on the phone starts on the host and travels over USB.
3. There is no fallback path. A fallback acts when nobody expects it to, so
   a path that fails stays failed until the host is repaired. The trust
   boundary is what the host does to the phone.

These rules have consequences that the rest of the design follows.

- The phone has no network path other than the one the host gives it. It has
  no second Wi-Fi network and no mobile data.
- The host has no spare path to the phone. When USB is lost the phone locks,
  and screen control stops until USB is back.
- No server on the phone accepts requests from the network. The companion
  talks to the host over USB only.
- A write whose result is unknown is reported as unknown. Nothing retries it.
- Screen control uses the uiautomator server, which runs only during a lease.
  An accessibility service in an app would outlive the host's control and is
  visible to other apps by name, so the design does not use one.

## What the host does not control

Rule 1 cuts both ways. Without root the host cannot close everything, and
the items below stay outside its control. Each one says how the design
treats it. An item is added here when it is found.

### The phone acts without the host

- **The cellular radio.** Calls and text messages reach the phone and leave
  it through the carrier. The host can turn mobile data off, and it cannot
  turn the radio's voice and message service off without losing the calls
  and messages it wants.
- **RCS.** A phone's messaging app can send and receive RCS (Chat+ on
  Korean carriers) in place of SMS. RCS messages travel over the app's own
  connection and never reach the SMS store, so the [SMS ops](design.md#sms-ops)
  do not see them. A phone that uses the SMS ops keeps RCS off in its
  messaging app. That setting lives inside the app, so the host cannot
  declare it.
- **Push channels and vendor services.** Google and the phone's vendor keep
  their own connections for push delivery, remote configuration, remote lock
  and erase, and system updates. A declared setting can ask for no update
  download. It cannot remove the services.
- **App updates.** An app store may replace an app with a newer version. The
  declared version is a floor, not a pin.
- **Other radios.** Bluetooth, NFC, and Wi-Fi Direct stay available to the
  phone and to its apps unless a declared setting turns them off.
- **The time between two reconcile runs.** A setting that drifts stays
  wrong until the next run finds it.

### State the host cannot declare

- **State inside an app.** A login, an in-app setting, a sync interval, and
  an account all live in the app's own storage. They are set once by hand
  on the screen, and a factory reset loses them. An adapter may later check
  and set them through the screen.
- **State on an app's server.** Whatever an app has uploaded, such as a
  contact list, stays with its vendor.
- **A permission a person answers on the screen.** A declared permission
  wins at the next run. A permission that is not declared keeps whatever the
  person chose.

### What apps can see

- **That the phone is controlled.** An app needs no permission to ask the
  system the questions below. They were checked on one Android 14 phone with
  an app that holds no permission and can see no other package.

  | The app reads                         | No client | uiautomator server | Accessibility service |
  | ------------------------------------- | --------- | ------------------ | --------------------- |
  | Whether accessibility is in use       | no        | yes                | yes                   |
  | The enabled services, by name         | none      | none               | the service           |
  | The capabilities of each service      | none      | none               | all of them           |
  | The setting that lists the services   | empty     | empty              | the service           |
  | Whether USB debugging is on           | yes       | yes                | yes                   |
  | Whether developer options are on      | yes       | yes                | yes                   |

  The uiautomator server shows only that accessibility is in use, and only
  during a lease. An enabled accessibility service shows its package, its
  class, and what it can do. Package visibility does not hide it. A service
  that is installed and off is hidden from an app that cannot see its
  package, and it appears to every app once it is on.

  An app also sees whether a touch on its own screen was injected, and that
  a click or a text change arrived without a touch or a key. An app that
  refuses to run in any of these states cannot be used.
- **Traffic the host only carries.** The host sees where the phone connects.
  It does not see inside an encrypted connection.

### What apps can reach

- **The companion's socket.** The companion reaches the owner through
  `localabstract:puppetroid`, the socket that `adb reverse` opens on the
  phone. The policy of the Android 14 emulator image, with SELinux enforcing,
  holds `allow appdomain adbd:unix_stream_socket connectto`, so every app may
  connect to a socket that adbd listens on. An app may also bind an abstract
  name itself while adbd does not hold it. The phone stops neither, so the
  owner decides who holds the link. A real phone is not checked yet.

  The owner gives the link only to a peer whose `hello` carries the token of
  that connection. The token reaches the companion in a broadcast to a
  receiver that requires `android.permission.DUMP`, which the adb shell holds
  and apps cannot get. In the `notifications` check, the test app, an
  ordinary app, tries three things:

  | The app | What happens |
  | --- | --- |
  | Connects while the link is up, and sends a `hello` and a `posted` line | adbd accepts and closes the connection at once. The owner accepts one connection for each link and then stops listening, so the link stays up |
  | Connects again and again while the owner opens a link | The owner takes the app's connection first, reads a `hello` without the token, and closes it. The companion's connection is lost, and the link stays down until the app stops |
  | Binds `puppetroid` while no reverse exists, as after an unplug or a restart of the adb server | `adb reverse` fails with `Address already in use`. The owner sends no token, so the companion never connects to the app. The link stays down until the app lets go |

  An app can keep the link down. It cannot hold the link, so no line it
  sends reaches an adapter, and no reply or SMS send of an adapter reaches it.
  While the link is down, the companion keeps notifications, and a reply or
  an SMS send fails with `not_connected`.

### People and content

- **Physical access.** A person at the phone can use the screen and the
  buttons, remove the SIM, power the phone off, or boot it into recovery.
- **An operator's screen session.** While an operator views the screen the
  panel is on, and what the operator does is not declared.
- **Message content.** A message from someone else reaches the consumer as
  data. No boundary here stops that content from trying to instruct the
  consumer. The consumer has to treat it as data.
