# Trust boundary

## Rules

1. puppetroid controls a phone without root. Android does not let an
   unprivileged party change an app's permissions or its sandbox, so the
   control has to come from outside the phone.
2. A host that is physically connected to the phone controls it. Every
   operation on the phone starts on the host and travels over USB. Call
   audio alone travels over a Bluetooth link that the owner holds, declares
   and audits, and no operation is sent over it. That link, the audio link,
   is described in [The audio link](audio-link.md). Its checks run in VMs, and it has
   carried calls on one real phone.
3. There is no fallback path. A fallback acts when nobody expects it to, so
   a path that fails stays failed until the host is repaired. The trust
   boundary is what the host does to the phone.

These rules have consequences that the rest of the design follows.

- The phone has no network path other than the one the host gives it. The
  access point provides that path. puppetroid leaves mobile data and the Wi-Fi
  networks that a person saved as they are, so a person turns them off.
- The host has no spare path to the phone. When USB is lost, screen control
  stops until USB is back, and a phone with `lockOnUnplug` locks. The audio
  link is no spare path, because the owner sends no operation over it. A lost
  USB cable ends an agent's call too. The companion ends a call that an
  adapter answered, once its link to the owner has been down for a grace time.
- No server on the phone accepts requests from the network. The companion
  talks to the host over USB only.
- A write whose result is unknown is reported as unknown, and nothing retries
  it. The end of a call is the exception. The owner and the call service ask
  again until the call is gone when they end it themselves. The `call.end` of
  an adapter and the HTTP request of a client are sent once, and the caller
  may ask again, because an end names one call and can end no other.
- Screen control uses the uiautomator server. It runs from the first screen op
  of a lease to the end of the lease, from a screen op outside a lease to the
  end of [the hold](screen.md#the-hold-of-an-agent), and while the owner pairs
  the phone. With `serverIdle` it stays for that many seconds after an op
  outside a lease, unless another party stops it first. An
  accessibility service in an app would outlive the host's control and is
  visible to other apps by name, so the design does not use one.

## The host is the trust base

The host holds both the control of the phone and the policy that limits
that control. The owner, its config, the gate that decides who may call an
op, and the audit all run on the host. Whoever controls the host therefore
controls the phone, whatever the policy says.

Root on the host can reach the adb server's socket and drive the phone
without the owner. Such use never reaches the audit. Root can also stop the
owner and rewrite the audit file. The audit detects and traces what goes
through the owner, and it does not prevent anything. A copy of the journal
on another host, and the host's own records of root logins and sudo, are
what show a use of root afterwards. See
[What the host's operator adds](../guide/host-and-phone.md#what-the-hosts-operator-adds-to-the-audit).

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
  connection and never reach the SMS store, so the [SMS ops](messages.md#sms-ops)
  do not see them. A phone that uses the SMS ops keeps RCS off in its
  messaging app. That setting lives inside the app, so the host cannot
  declare it.
- **Push channels and vendor services.** Google and the phone's vendor keep
  their own connections for push delivery, remote configuration, remote lock
  and erase, and system updates. A declared setting can ask for no update
  download. It cannot remove the services.
- **Another computer that the phone trusts.** A computer whose key the phone
  authorized once can use adb over USB, and over Wi-Fi while wireless debugging
  is on. Nothing that it does reaches the owner or the audit. Declare
  `settings.global.adb_wifi_enabled = "0"`, so reconcile reverts and reports
  wireless debugging. Revoke the USB debugging authorizations on the phone by
  hand once, and accept only the host's key again.
- **App updates.** An app store may replace an app with a newer version. The
  declared version is a floor, not a pin.
- **Other radios.** Bluetooth, NFC, and Wi-Fi Direct stay available to the
  phone and to its apps unless a declared setting turns them off. A phone
  that declares the audio link has Bluetooth on, because the audio
  link of [The audio link](audio-link.md) is a Bluetooth link. The phone's radio
  and the host's then stay on day and night, and the two are connected except
  during the call of an app.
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
  while it runs. An enabled accessibility service shows its package, its
  class, and what it can do. Package visibility does not hide it. A service
  that is installed and off is hidden from an app that cannot see its
  package, and it appears to every app once it is on.

  An app also sees whether a touch on its own screen was injected, and that
  a click or a text change arrived without a touch or a key. An app that
  refuses to run in any of these states cannot be used.
- **Traffic the host only carries.** The host sees where the phone connects.
  It does not see inside an encrypted connection.

### What apps can reach

- **The companion's socket.** The companion reaches the owner through an
  abstract socket that `adb reverse` opens on the phone. The policy of the
  Android 14 emulator image, with SELinux enforcing, holds
  `allow appdomain adbd:unix_stream_socket connectto`, so every app may
  connect to a socket that adbd listens on. An app may also bind an abstract
  name itself while adbd does not hold it. The phone stops neither, so the
  owner decides who holds the link. A real phone is not checked yet.

  The owner gives the link only to a peer whose `hello` carries the token of
  that connection, and it hides the socket. The socket's name is
  `puppetroid-` and 128 random bits, new for each link, and the owner removes
  the reverse as soon as the companion connected. The token and the name
  reach the companion through a receiver or a service that requires
  `android.permission.DUMP`, which the adb shell holds and apps cannot get.
  An app cannot list the abstract sockets in `/proc/net/unix` or read the
  arguments of another process, which the `uiautomator` check shows on the
  emulator, so it has no way to learn the name.

  Until the name was random, the socket was `localabstract:puppetroid` for
  every link, and an app could keep the link down. In the `notifications`
  check, the test app, an ordinary app, tries the three things that did so:

  | The app | What happens now | What happened with the fixed name |
  | --- | --- | --- |
  | Connects to `puppetroid` while the link is up, and sends a `hello` and a `posted` line | The connection is refused. The link stays up | adbd accepted and closed the connection. The link stayed up |
  | Connects to `puppetroid` again and again for 30 seconds while the owner restarts | Every connection is refused. The link comes up while the app goes on | The owner took the app's connection first, read a `hello` without the token, and closed it. The link stayed down until the app stopped |
  | Binds `puppetroid` for 30 seconds while the owner restarts | Nobody connects to the app. The link comes up while the app holds the name | `adb reverse` failed with `Address already in use`, and the link stayed down until the app let go |

  No line an app sends reaches an adapter, and no reply or SMS send of an
  adapter reaches it. The link stays down only while the phone is gone or
  the companion is not running. Then the companion keeps notifications, and
  a reply or an SMS send fails with `not_connected`.

- **A dead link.** A link that breaks is seen within seconds on both sides.
  The companion shuts its socket down when it drops a link, and in the
  `notifications` check the owner saw the end 0.08 seconds later. A phone
  that stops answering without closing, which the check makes by pausing
  the emulator, is seen once 6 seconds pass without a line, by the heartbeat
  of [the companion link](companion.md#the-companion). In the check that took
  5.5 seconds from the pause, because the last line had come before it. Before the shutdown and the
  heartbeat, a link that the companion dropped looked up to the owner until
  the owner next wrote to it. On the emulator that took more than 90
  seconds.

### Who can reach the audio link

The audio link is a Bluetooth hands-free link. Whoever holds a hands-free
link to a phone can place a call, answer one, and end one, each with one AT
command. The phone does not know which process sent the command. No such
command is an op of the owner, and none reaches the audit.
[Who can reach the link](audio-link.md#who-can-reach-the-link) has the trials behind this
section.

The phone trusts the host as one device. It knows no users of the host, and it
serves whichever process reaches it over the bond. The bond says which host may
connect, and nothing about who on that host.

The link is up all the time, except while an app has a call on the phone, while
the owner does not know the calls, or while the bond is missing. It used to be up
only around a call. The time in which somebody on the host can try to reach the
phone grew with it, from the seconds before and during a call to all day.
[Why the link stays up](audio-link.md#why-the-link-stays-up) says why that was
accepted: the phone serves adapters only, and a call no longer depends on a link
that has to come up while the phone rings.

The module closes these ways:

- **The bus.** The bus policy lets only root, BlueALSA's user and the helper's user
  call BlueZ, and only the helper call BlueALSA. So no other user pairs, connects, or
  sends an AT command through them.
- **The units that the module makes for adapters.** Their sandbox denies the address
  family of Bluetooth, and `io_uring`, which opens a socket past that filter. An
  adapter whose own module defines its service has to set the same sandbox there.

The kernel closes one more. It gives no Bluetooth socket outside the first network
namespace, so a unit with `PrivateNetwork=yes` or a container with a network of its
own gets none.

These stay open:

- **A local user or a service outside a sandboxed unit.** The kernel creates a
  Bluetooth socket for any user and asks for no capability. An operator, or a
  service of the host that may open such a socket, can try to reach the phone at any
  time. What he gets depends on the moment:

  | Moment | What he gets |
  | --- | --- |
  | The link is ready, which is most of the time | No channel for commands, because BlueALSA holds the only one. He can open an L2CAP channel below it. Whether he can dial over that one was not tried, so count it as open. A SCO socket, which carries the audio of a call, and the phone's other Bluetooth services, such as contacts and messages, were not tried either. The module sets nothing that stops his socket from asking for them, and the phone decides what it grants the host. Count them as open too |
  | The link comes up, or a part of it dies, until the radio is off | The channel for commands. In a VM a user with no privilege placed a call each time. A user who keeps the channel open keeps the link from coming up, and only the helper's clock takes it from him. In a VM he held it for 30 seconds, had it again within 0.1 seconds after each restart of the radio, and held it for 60, 120 and 240 seconds more. The limit is 300 seconds from then on. Before the link stayed up, 10 seconds were the most |
  | The phone's Bluetooth is off or does not answer | Nothing, until it answers again. Then he races BlueALSA for the channel |
  | The link is down, also because the phone is off | Nothing. The host's radio is off, and he cannot turn it on |

  puppetroid does not close this, because it does not own the sessions and the other
  services of the host. The module applies none of the settings that follow, and no
  check runs with them. The operator can narrow it with
  `RestrictAddressFamilies=~AF_BLUETOOTH` on `sshd.service`, `user@.service` and the
  other services that run other people's code, and `kernel.io_uring_disabled=2`.

  **These settings do not close a NixOS host.** With them on `sshd.service` and
  `user@.service` and with the sysctl, a user still placed a call from the build of a
  derivation with a fixed output, which the Nix daemon starts for him. The setting on
  `nix-daemon.service` was not tried.
  [Closing it on the host](audio-link.md#closing-it-on-the-host) has what each setting
  covers and what it does not. On a host with other users the operator should set
  them, and count the phone as within reach of those users until he has tried each
  service that runs their code.
- **Root on the host.** Root can open a Bluetooth socket to the phone, as it
  can reach the adb server.
- **The bond key on the host's disk.** Whoever reads it can pose as the host
  to the phone.
- **Anyone in radio range.** The host's radio is on day and night, so a person in
  range can see that the host and the phone are connected, and may try to connect to
  either. The host opens the hands-free channel itself and refuses each one that
  somebody else opens. A person in range may bond first while a pairing window is
  open. The host is not pairable and not discoverable outside a window that the owner
  opens for a limited time when the declared bond is missing. The owner confirms a
  pairing only when both sides show the same passkey, and drops every other bond that
  is made meanwhile. Attacks that weaken the session key of classic Bluetooth are
  published, and a connection that stays open gives them more time. Whether the phone
  and the chip's firmware are patched against them is unverified.
- **Another hands-free device bonded to the phone.** It has the same
  commands. Reconcile reads the phone's list of bonds and reports
  each other device. It removes none.

### People and content

- **Physical access.** A person at the phone can use the screen and the
  buttons, remove the SIM, power the phone off, or boot it into recovery.
- **An operator's screen session.** While an operator views the screen the
  panel is on, and what the operator does is not declared.
- **Who calls.** The operator allows the numbers whose calls reach a client of
  [the call service](../guide/call-service.md#numbers). The network tells the phone the number,
  and a caller can forge it, so an allowed number does not prove who speaks.
- **What a caller says.** The voice reaches the client that answered, on whatever
  machine it runs. The client has to treat it as data, as it treats a message.
- **Message content.** A message from someone else reaches the consumer as
  data. No boundary here stops that content from trying to instruct the
  consumer. The consumer has to treat it as data.
