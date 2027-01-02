# Design

puppetroid manages Android phones as part of a host's infrastructure. You
declare a phone's state in Nix. One process on the host owns each phone,
converges it to the declared state over adb, and is the only process that
talks to it. Adapters that know a specific app reach the phone through that
process. Consumers, such as bots, use the adapters and never touch the phone.

## Model

A managed phone is a host that cannot run our agent. puppetroid runs that
agent on the host at the other end of the USB cable. A phone holds three kinds
of state, and each needs a different kind of management:

| Kind | Examples | Can it be rebuilt? | Managed by |
| --- | --- | --- | --- |
| Declared state | Installed apps, permissions, app ops, settings, the input method | Yes, from the declaration | The owner converges it |
| Bootstrapped state | An account login, an SMS verification, app data | No. A person sets it up once | An adapter checks its health, and the owner reports it |
| Runtime state | The app on screen, an operation in progress | It changes within seconds | The owner serializes access to it |

The bootstrapped state makes a phone a pet, not cattle. It is closer to a
database server than to a stateless machine: its configuration is declared,
its data is protected, and its health is checked all the time.

Five roles use a phone:

| Role | What it is | Where it runs | Reaches the phone |
| --- | --- | --- | --- |
| Owner | `puppetroid-owner serve`, one process per host | The host with the USB cable | Directly, and it is the only one |
| Adapter | A program that knows one app on the phone, such as a messenger, and exposes that app's functions | The same host | Through the owner's socket only |
| Consumer | Business logic that uses an adapter, such as a bot | Anywhere | Never |
| Client | A person or an agent that works on the phone itself, with a token that [its host gave rights to](owner.md#the-client-socket) | Anywhere | Through [the gateway](gateway.md), which passes each request to the owner, with [`puppetroid`](cli.md#the-client), MCP or HTTP |
| Operator | A person who takes the phone over from an adapter, such as to pass an SMS verification | Anywhere | Through the owner's socket, with [`puppetroid-owner`](cli.md#the-program-of-the-host): `shell`, `run`, `observe`, `plan`, and `apply`. A [handoff](../plan/handoff.md#handoff), which is planned, will also give the screen to another machine |

The owner and its adapters work the way ModemManager and its clients do on
Linux. ModemManager owns the modem, and no client sends AT commands to it.

The owner has one writer per phone by construction. Reconcile and adapters
never write the phone at the same time, and no file lock or promise between
processes keeps them apart.

An app can revert declared state. For example, a keyboard app can make itself
the default input method again. A value that adb sets is not fixed the way a
device owner policy is, so the owner cannot prevent the revert. It detects the
revert, reports `REVERTED`, and applies that item less often.

## Scope

puppetroid does these things:

- Converge a phone to its declared apps, permissions, app ops, system
  settings, input method, Wi-Fi networks, Do Not Disturb, and panel.
- Record, for each phone, the items it could not converge and the reason for
  each, together with the health that adapters report.
- Run the operations that adapters request on a phone, one writer at a time,
  and return the screen to its idle state after each lease.
- Pass the notifications of chosen apps to adapters, with the files that their
  messages carry, and run a notification's reply action for them.
- Put a file of an adapter on the phone and share it to one conversation of an
  app.
- Let adapters read and send SMS, and see, answer and end calls, with the
  audio of a call over Bluetooth.
- Lock a phone when it loses USB power, if its declaration asks for that.
- Let an operator and an agent drive the screen, each through the same ops as
  an adapter.

One more is designed and [not built yet](../plan/not-built.md#not-built-yet): handing a phone over to an
operator who sees and controls its screen from another machine.

puppetroid does not do these things:

- Know any specific app in the owner, in `nixosModules.default`, or in the chat
  core. Adapters do, and an adapter can live in a repository of its own. This
  repository holds [the contract](#the-contract) that they build on, a test
  adapter and a test app for its own checks, the SMS adapter `puppetroid-sms`,
  [the call service](../guide/call-service.md) `puppetroid-calls`, and
  [the KakaoTalk adapter](../../src/puppetroid/adapter/kakaotalk/README.md)
  `puppetroid-kakaotalk`. Only the last one has app code.
- Serve consumers. An adapter opens whatever API its consumers need. The ops of the
  owner themselves go out over [the gateway](gateway.md), to clients with a token.
- Decide which operations to run in which order, such as exploring a phone
  with an LLM. Adapters and consumers decide. phone-harness covers
  exploration.
- Declare state inside apps, such as a login, in-app settings, or data.
- Wireless adb and a device owner agent. The first version leaves both out.

## The contract

An adapter depends on these things. Together they are the contract, and they
are all that an adapter repository needs from this one.

| Part | Defined in |
| --- | --- |
| The socket protocol and its ops | [The socket](owner.md#the-socket) |
| Notification events and replies | [The socket](owner.md#the-socket), [Media of a message](messages.md#media-of-a-message), [The companion](companion.md#the-companion) |
| SMS rows and sends | [SMS ops](messages.md#sms-ops) |
| Calls | [Call ops](calls.md#call-ops) |
| Phone ops | [Phone ops](screen.md#phone-ops) |
| The registration of an adapter | [Adapter options](adapters.md#adapter-options) |

Both sides name the protocol version in `hello`, 2 for now. A change that an
existing adapter could not read raises it, and the owner refuses a version
that it does not know.

The flake packages the contract:

| Output | Content |
| --- | --- |
| `nixosModules.default` | The owner's service, the device options, the adapter options, and the optional [access point](../guide/host-and-phone.md#access-point) |
| `packages.puppetroid` | The owner, the CLI and the gateway |
| `packages.puppetroid-sms`, `nixosModules.sms` | The [SMS adapter](chat.md#the-sms-channel) and a module that registers it as the adapter `sms` with the claim `sms` |
| `packages.puppetroid-kakaotalk`, `nixosModules.kakaotalk` | [The KakaoTalk adapter](../../src/puppetroid/adapter/kakaotalk/README.md) and a module that registers it as the adapter `kakaotalk` with the claim of KakaoTalk's notifications |
| `packages.puppetroid-calls`, `nixosModules.calls` | [The call service](../guide/call-service.md), which depends on `aiohttp`, and a module that registers it as the adapter `calls` with the claim `calls` |
| `packages.companion-test` | The test app of this repository's checks, which posts notifications and shows what it receives |
| `packages.companion`, `packages.uiautomator` | The two APKs. The module passes them to the owner, and an adapter never handles them |
| `packages.puppetroid-audio`, `packages.bluealsa` | The [helper](calls.md#the-audio-of-a-call) of the audio link, which depends on `dbus-fast`, and BlueALSA with the wideband codec. Both are for Linux |
| `packages.puppetroid-adapter` | The Python module `puppetroid.adapter`, which speaks the socket protocol, `puppetroid.adapter.notifications`, which subscribes to notifications and acknowledges them, `puppetroid.adapter.sms`, the [SMS ops](messages.md#sms-ops) as typed rows and outcomes, `puppetroid.adapter.calls`, the [call ops](calls.md#call-ops) as typed events and outcomes, `puppetroid.adapter.screen`, the functions of [a macro](adapters.md#a-macro) and their error `Failed`, `puppetroid.adapter.mcp`, which answers [MCP](mcp.md) requests with a list of tools, `puppetroid.adapter.stderr`, which writes a log line to standard error without waiting for its reader, `puppetroid.adapter.testing`, a [fake owner](../guide/write-an-adapter.md) for an adapter's tests, `puppetroid.adapter.chat`, the [chat core](chat.md), and `puppetroid.adapter.kakaotalk`, the [KakaoTalk adapter](../../src/puppetroid/adapter/kakaotalk/README.md). It has no dependencies. An adapter in Python imports it, and an adapter in another language reads [The socket](owner.md#the-socket) |

## Assumptions

The trust boundary and the things outside it are in
[the trust boundary](boundary.md).

- Each managed phone is a dedicated device, not a personal phone.
- Each phone is connected to the host over USB, and USB debugging is
  authorized for the host.
- The first version manages user 0 only.
- The owner and the CLI use the Python standard library only. An adapter may
  have dependencies.
- The unix user `puppetroid` is the security boundary on the host. Only the
  owner runs as that user. Each adapter runs as a user of its own and reaches
  the phone through the owner's socket alone.
- puppetroid does not depend on a secret manager or a deployment tool. Every
  secret reaches the owner as a file that its unit loads as a systemd
  credential.
- An adb command that the owner gives up on also stops on the phone. Checked
  on one Android 14 phone over USB. Killing the adb client stops the command
  within 2 seconds, so the owner waits that long after a timeout before it
  goes on. Unplugging the cable stops it within 1 second. Killing the
  adb server leaves it running until a new server connects, and it is gone
  before the first command over that connection.

## Prior art

- **Android Management API (AMAPI).** Google's declarative device management
  API. One Policy document declares apps, permissions, and settings. The
  device reports the policy version it applied and a list of non-compliant
  items. AMAPI needs a Google enterprise enrollment, a factory reset to enroll
  a fully managed device, and managed Google Play. It can change only the
  settings that have a named field.
- **Fleet.** Its Android support wraps AMAPI. A declaration is a fragment of
  AMAPI Policy JSON, and a companion app on the device wakes every 15 minutes.
- **Headwind MDM.** A self-hosted MDM. Its agent is a launcher that runs in
  device owner mode.
- **phone-harness.** A tool that drives a phone over adb. It runs one action
  for each call and then exits, so it keeps no state. Its operations form a
  named vocabulary, such as `input.tap` and `screen.text`, with one backend
  for each platform. It has no lock, so two processes can drive one phone at
  once.
- **nix-android.** Declares a phone's apps and Android state in Nix and
  converges the phone over adb from the host, with `plan`, `switch`, and
  `status`. It covers apps with version floors, runtime permissions and their
  flags, package app ops, settings, the input method, default roles,
  suspension, and battery optimization exemptions. A person reads each plan
  and runs each switch. It has no long-running process, no attach trigger,
  and no way for other programs to use the phone. Its engine is Bash and jq,
  it supports only Pixel phones on stock Android or GrapheneOS, and it does
  not build for ARM Linux because nixpkgs has no `aapt2` there.

Every MDM above uses a device owner agent on the phone that pulls a policy.
puppetroid uses the host to push state over adb. When the phone is a dedicated
device on a USB cable, adb needs no agent app and no factory reset, so adb
fits. nix-android pushes state over adb too, but a person runs every switch.
puppetroid converges without a person and lets adapters share the phone.

puppetroid takes four ideas from AMAPI:

- A state enum for each app.
- Permissions declared as values.
- Non-compliance reported as a path and a reason.
- A record of the config version that was applied.

puppetroid takes these rules from nix-android, which tested them on phones:

- A declared APK is a version floor. puppetroid installs it when the app is
  absent or older. A newer installed version satisfies the declaration.
  puppetroid never downgrades, because a downgrade can require wiping app
  data.
- An install or upgrade can reset an app's permissions and app ops, so
  reconcile reads them again after an install and applies them in the same
  run.
- `pm grant` and `pm revoke` change runtime permissions only. A declared
  change to an install-time permission is a finding, not an action.
- App ops are read one declared op at a time, not as a whole dump.

### When another tool fits better

Running a phone brings problems that an official API or a hosted service
does not have. The phone is a device to keep powered, paired and unlocked.
A vendor's update can move a screen that the owner taps. A service can
restrict an account that it finds automated, and its terms may forbid
automation. If one of the following covers what you need, use it, and keep
puppetroid for what only a real phone and its own number can do.

- **The KakaoTalk bot API.** Kakao's own API for a bot in a chat room, by
  partnership with Kakao. Kakao has announced that it stops taking new
  partners for the API on 24 January 2027, and that the API moves to a
  product named Bot Studio. It is the way that Kakao approves, and the
  KakaoTalk adapter of puppetroid is not.
- **Naver Bird.** Naver's agent app, which looks up, books and shops through
  Naver's own services, and asks the person before it pays or confirms. For
  those services it needs no phone to drive.
- **Pickle.** An agent app that does everyday tasks in a web browser as a
  person would, and places a call where a website does not reach. It pays
  and books only within what the person agreed to.
- **A hosted telephony API with a number of its own**, such as
  koreaaitel.com. It gives a new number over an API and carries the audio of a
  call to an agent. puppetroid answers and places calls on the number that a SIM
  already has.
- **DroidPod.** An MCP server that runs on the phone and reads the screen
  through an accessibility service. It needs no host and no cable. puppetroid
  takes the other side of that choice: nothing on the phone accepts requests
  from the network, and the host holds the policy.
- **uiautomator2.** A Python library that drives the screen through a
  uiautomator server on the phone. It is the closest relative of the screen
  operations here. It has no declaration of the phone's state, no turn for
  one writer at a time, and no audit.
