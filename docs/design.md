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

Four roles use a phone:

| Role | What it is | Where it runs | Reaches the phone |
| --- | --- | --- | --- |
| Owner | `puppetroid serve`, one process per host | The host with the USB cable | Directly, and it is the only one |
| Adapter | A program that knows one app on the phone, such as a messenger, and exposes that app's functions | The same host | Through the owner's socket only |
| Consumer | Business logic that uses an adapter, such as a bot | Anywhere | Never |
| Operator | A person who takes the phone over from an adapter, such as to pass an SMS verification | Anywhere | Through the owner's socket, as [the CLI](#cli): `shell`, `run`, `observe`, `plan`, and `apply`. A [handoff](#handoff), which is planned, will also give the screen to another machine |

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
- Let adapters read and send SMS, and see, answer and end calls, with the
  audio of a call over Bluetooth.
- Lock a phone when it loses USB power, if its declaration asks for that.
- Let an operator and an agent drive the screen, each through the same ops as
  an adapter.

Two more are designed and [not built yet](#not-built-yet): handing a file to an
app through a share, and handing a phone over to an operator who sees and
controls its screen from another machine.

puppetroid does not do these things:

- Know any specific app. Adapters do, and most live in their own
  repositories. This repository holds [the contract](#the-contract) that they
  build on, a test adapter and a test app for its own checks, the SMS
  adapter `puppetroid-sms`, and [the call service](calls.md)
  `puppetroid-calls`. The last two need no app code.
- Serve consumers. An adapter opens whatever API its consumers need. The MCP
  adapter for the screen is one of that kind, and it ships in this repository.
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
| The socket protocol and its ops | [The socket](#the-socket) |
| Notification events and replies | [The socket](#the-socket), [Media of a message](#media-of-a-message), [The companion](#the-companion) |
| SMS rows and sends | [SMS ops](#sms-ops) |
| Calls | [Call ops](#call-ops) |
| Phone ops | [Phone ops](#phone-ops) |
| The registration of an adapter | [Adapter options](#adapter-options) |

Both sides name the protocol version in `hello`, 1 for now. A change that an
existing adapter could not read raises it, and the owner refuses a version
that it does not know.

The flake packages the contract:

| Output | Content |
| --- | --- |
| `nixosModules.default` | The owner's service, the device options, the adapter options, and the optional [access point](#access-point) |
| `packages.puppetroid` | The owner and the CLI |
| `packages.puppetroid-sms`, `nixosModules.sms` | The [SMS adapter](chat.md#the-sms-channel) and a module that registers it as the adapter `sms` with the claim `sms` |
| `packages.puppetroid-calls`, `nixosModules.calls` | [The call service](calls.md), which depends on `aiohttp`, and a module that registers it as the adapter `calls` with the claim `calls` |
| `packages.companion-test` | The test app of this repository's checks, which posts notifications and shows what it receives |
| `packages.companion`, `packages.uiautomator` | The two APKs. The module passes them to the owner, and an adapter never handles them |
| `packages.puppetroid-audio`, `packages.bluealsa` | The [helper](#the-audio-of-a-call) of the audio link, which depends on `dbus-fast`, and BlueALSA with the wideband codec. Both are for Linux |
| `packages.puppetroid-adapter` | The Python module `puppetroid.adapter`, which speaks the socket protocol, `puppetroid.adapter.notifications`, which subscribes to notifications and acknowledges them, `puppetroid.adapter.sms`, the [SMS ops](#sms-ops) as typed rows and outcomes, `puppetroid.adapter.calls`, the [call ops](#call-ops) as typed events and outcomes, `puppetroid.adapter.screen`, the functions of [a macro](#a-macro) and their error `Failed`, `puppetroid.adapter.mcp`, which answers [MCP](#the-mcp-adapter) requests with a list of tools, `puppetroid.adapter.stderr`, which writes a log line to standard error without waiting for its reader, `puppetroid.adapter.testing`, a [fake owner](adapters.md) for an adapter's tests, and `puppetroid.adapter.chat`, the [chat core](chat.md). It has no dependencies. An adapter in Python imports it, and an adapter in another language reads [The socket](#the-socket) |

## Assumptions

The trust boundary and the things outside it are in
[boundary.md](boundary.md).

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

## Nix options

```nix
{ pkgs, ... }:
{
  puppetroid.enable = true;
  puppetroid.adbKeyFile = "/run/secrets/puppetroid-adbkey";

  puppetroid.devices.phone1 = {
    serialFile = "/run/secrets/phone1-serial";
    unlistedApps = "keep";
    apps = {
      "com.android.adbkeyboard" = {
        state = "installed";
        apk = pkgs.adbkeyboard;
      };
      "com.example.bloat".state = "disabled";
    };
    settings.global.stay_on_while_plugged_in = "3";
    inputMethod = "com.android.adbkeyboard/.AdbIME";
    wifi.home = {
      security = "wpa2";
      ssidFile = "/run/secrets/wifi-home/ssid";
      passphraseFile = "/run/secrets/wifi-home/passphrase";
    };
    panel = "off";
    dnd = "none";
    idleScreen = "home";
    lockOnUnplug = true;
  };

  puppetroid.adapters.messenger = {
    device = "phone1";
    package = pkgs.puppetroid-messenger;
    requires.apps."com.example.messenger" = {
      state = "installed";
      permissions."android.permission.POST_NOTIFICATIONS" = "grant";
      appops.package.RUN_IN_BACKGROUND = "allow";
      notifications = true;
    };
    claims = [ "notifications/com.example.messenger" ];
    chat = {
      enable = true;
      clients.first = {
        tokenHash = "sha256:<hex>";
        send = true;
      };
    };
  };
}
```

### Device options

| Option | Rule |
| --- | --- |
| `unlistedApps` | What to do with apps that the declaration does not list. `keep`, the default, leaves them. `remove` uninstalls the third-party apps among them, the ones that `pm list packages -3` lists. It never touches a system app, and it keeps every package under `apps`, whatever its `state`, the package of the input method, and every package that `keepApps` matches |
| `keepApps` | A list of patterns of third-party apps that `unlistedApps = "remove"` leaves on the phone, such as apps that a person installs from the store. A pattern is a package name, such as `com.example.maps`, or a package name and `.*`, such as `com.example.shop.*`, which matches every package whose name starts with `com.example.shop.`. That pattern keeps `com.example.shop.app`, and it does not keep `com.example.shop` or `com.example.shopping`. Any other pattern fails evaluation and parsing. Wildcards elsewhere in a name would match apps whose names only look alike, while a prefix of whole name segments stays inside one reverse-domain name. A pattern never installs or removes an app, and an app under `apps` follows its `state`. Patterns beside `unlistedApps = "keep"` fail evaluation and parsing, because they would do nothing. An adapter that sets it in `requires` fails evaluation and parsing, because it narrows a removal that the device declares. An adapter that needs an app lists it under `apps` |
| `apps.<pkg>.state` | One of `installed`, `disabled`, or `absent`. A `disabled` app without `apk` that is not on the phone needs nothing. An `absent` app is uninstalled for user 0. `null`, the default, leaves the install alone, so an app listed only for its permissions, app ops, or notifications is neither installed nor removed |
| `apps.<pkg>.apk` | The APK to install. Its versionCode is a floor: an installed version that is equal or newer satisfies it. For an `installed` app without `apk`, puppetroid checks that the app is present and never installs it. An `apk` without a `state` fails evaluation and parsing |
| `apps.<pkg>.permissions.<perm>` | `grant` or `deny`. puppetroid leaves undeclared permissions alone. A granted install-time permission satisfies `grant`. A declaration that would change an install-time permission, or that names a permission the package does not request, gets the finding `NOT_RUNTIME`. When the package is not on the phone and this run does not install it, `deny` needs nothing and `grant` gets the finding `NO_PACKAGE` |
| `apps.<pkg>.appops.uid.<OP>`, `apps.<pkg>.appops.package.<OP>` | App op modes. The UID scope and the package scope are declared apart. `<OP>` is the name that `cmd appops get` prints, such as `RUN_IN_BACKGROUND`, not the `android:` form. When the package is not on the phone and this run does not install it, `ignore`, `deny`, and `default` need nothing, and `allow` and `foreground` get the finding `NO_PACKAGE`. An op that `cmd appops get` cannot read gets `COMMAND_FAILED`, and the rest of the run goes on |
| `apps.<pkg>.popups.<name>` | A popup the app is known to show, with `when`, a node that the popup shows, and `tap`, the node that closes it. Each is one step of a selector: `text`, `desc`, `res_id`, `class`, and `index`. The owner searches both in the app's package. See [Known popups](#known-popups). An adapter that sets it in `requires` fails evaluation and parsing, because a rule taps on the device for every writer |
| `apps.<pkg>.notifications` | `true` lets adapters receive the app's notifications. `false` is the default. One app with `true` makes the owner install the [companion](#the-companion) and allow it as a notification listener |
| `settings.<ns>.<key>` | A string value. `ns` is one of `global`, `secure`, or `system`. `global.zen_mode` fails evaluation and parsing, because it never converges. Declare `dnd` instead. See [Types](#types) |
| `inputMethod` | The component name of the default input method |
| `serialFile` | A file outside the store that holds the phone's serial, as `adb devices` prints it. The owner's unit loads it as the credential `serial-<name>`. Without it, the device gets the finding `NO_SERIAL`. An adapter that sets it in `requires` fails evaluation. See [Serial numbers](#serial-numbers) |
| `wifi.<label>.security` | A Wi-Fi network that the phone keeps as a network suggestion: `open`, `owe`, `wpa2`, or `wpa3`. A label matches `[a-z][a-z0-9_]*` |
| `wifi.<label>.ssidFile`, `wifi.<label>.passphraseFile` | Files outside the store that hold the SSID and the passphrase. The owner's unit loads them as the credentials `wifi-<name>-<label>-ssid` and `wifi-<name>-<label>-psk`, so neither enters the repository or the store. `wpa2` and `wpa3` without `passphraseFile` fail evaluation. A label whose credential is missing or empty gets the finding `NO_SECRET`, and then the run removes no network. Once any network is declared, every other network that adb suggested is removed, unless adding a declared one fails in the same run. Networks that a person saved in Settings are left alone |
| `panel` | `on` or `off`. `off` turns the display panel off while Android keeps running and drawing, so a phone that serves as a host's device does not burn in its screen. `null`, the default, leaves the panel alone |
| `dnd` | Do Not Disturb, as `cmd notification set_dnd` names its states: `off`, `priority`, `alarms`, or `none`. `none` silences every notification, alarm, and call, so a phone that only feeds adapters makes no sound. Notification listeners, the companion among them, still receive every notification, and a reply still runs. `null`, the default, leaves Do Not Disturb alone and does not read it |
| `idleScreen` | The screen the owner restores after each lease. `home` presses the home key. `null`, the default, restores nothing. An adapter may set it in `requires` |
| `leaseTimeout` | The longest time in seconds that an adapter may hold the phone with one lease, and the time of a lease that asks for none. The default is 60, and the most is 86400. It belongs to the device, because it bounds how long reconcile is held off. An adapter that sets it in `requires` fails evaluation and parsing |
| `cliLeaseTimeout` | The longest time in seconds that the CLI may ask for with one lease, as [`puppetroid run --lease`](#run) does. The default is 600, and the most is 86400. A value below `leaseTimeout` counts as `leaseTimeout`. A lease of the CLI that asks for no time still gets `leaseTimeout`. An operator is trusted with the turn, as with `device.shell`, so the CLI may hold it longer than an adapter. An adapter that sets it in `requires` fails evaluation and parsing |
| `audioLink.enable` | `true` gives the calls of the phone audio, over Bluetooth to the host. The owner then keeps the phone connected to the host [all the time](audio-link.md#why-the-link-stays-up), for a phone that nobody calls with by hand. The module then runs BlueZ, BlueALSA and the [helper](#the-audio-of-a-call), and takes over the host's bus policy for both. It needs `calls`, and one device of a host may set it, because one controller serves one phone. Nix evaluation fails otherwise. `false` is the default. An adapter's `requires` cannot set it |
| `audioLink.name` | The radio name of the host that the phone shows. `puppetroid` by default, so that the host's own name is not sent over the radio |
| `audioLink.wideband` | `true`, the default, lets a call have 16000 samples a second when the phone can. `false` leaves 8000 |
| `serverIdle` | The seconds that the [uiautomator server](#the-uiautomator-server) keeps running after a [phone op outside a lease](#a-phone-op-outside-a-lease), so that the next such op of any party skips the start. 0, the default, stops it after each op, as for a phone whose accessibility services must stay bound, because Android unbinds them while the server runs. The most is 86400. It belongs to the device, because one server serves every party, so an adapter that sets it in `requires` fails evaluation and parsing |
| `media.maxFileBytes`, `media.maxTotalBytes`, `media.maxAge` | The bounds on the files that the messages of notifications carry: the largest file that is read, 16777216 bytes by default, which also bounds a part that [`sms.media`](#sms-ops) reads, the bytes that are kept in all, 67108864 by default, and the seconds that the owner keeps a file, 86400 by default and at most. A file limit above the total fails evaluation and parsing. They belong to the device, because they bound the owner's memory and the phone's storage, so an adapter that sets one in `requires` fails evaluation and parsing. See [Media of a message](#media-of-a-message) |
| `lockOnUnplug` | `true` locks the phone when it loses USB power. The owner installs the companion, allows it as a notification listener, and makes it a device admin, which the companion uses to lock the screen. See [Locking on unplug](#locking-on-unplug). `false`, the default, removes that admin. A lock stops nobody unless the phone has a PIN, a pattern, or a password, and puppetroid does not set one |
| `sms` | `true` lets the adapters that require it read the phone's SMS store and send SMS through the [SMS ops](#sms-ops). The owner installs the [companion](#the-companion) and grants it `READ_SMS`, `RECEIVE_SMS`, and `SEND_SMS`. `false`, the default, revokes the three whenever the companion is on the phone and the device does not declare `calls`, so a companion keeps none that the declaration does not ask for. With `calls`, Android grants the three with the dialer role, and the owner leaves them. A companion that does not request them gets the finding `NOT_RUNTIME` for each, and a missing one gets `NO_PACKAGE`. Android grants the three only to an app whose installer exempted it from their restriction, and an install through `adb install` does that, so a companion that another installer put on the phone gets `COMMAND_FAILED`. Android ends the companion's process when it revokes one, and the owner opens the link again |
| `calls` | `true` lets the adapters that require it see, answer, and end the phone's calls through the [call ops](#call-ops). The owner installs the [companion](#the-companion) and gives it Android's default dialer role, so the phone shows no call screen and no dial pad of its own. Android grants the role's holder the SMS permissions that it requests, see [The dialer role](#the-dialer-role). `false`, the default, takes the role away from the companion whenever the companion holds it, and Android gives the role back to the phone's own dialer. A dialer role that another app holds is left alone. A companion that Android does not let hold the role gets `COMMAND_FAILED`, and a missing one gets `NO_PACKAGE` |
| `screen` | `true` lets the adapters that require it lease the phone and read and write its screen through `lease.open` and the [phone ops](#phone-ops). Any number of adapters may require it, and [the write turn](#the-write-turn) lets one of them write at a time. It changes nothing on the phone and needs no companion, and reconcile does not read it. `false` is the default. The CLI leases without it |

Setting values are strings because adb's `settings` stores every value as a
string. Typed options for common settings can come later. Each typed option
lowers to a string setting, the way typed NixOS options sit on top of
`boot.kernel.sysctl`.

A device name matches `[a-z][a-z0-9_]*`. The name is part of the names of the
device's credentials, so it has no hyphen. See
[Secrets and credentials](#secrets-and-credentials).

### Adapter options

An adapter registers itself under `puppetroid.adapters.<name>`. For an
adapter built on the [chat core](chat.md), the registration
also runs it: with `chat.enable`, puppetroid's module makes the
adapter's user and its service. With `screenMcp.enable`, the module runs
[the MCP adapter](#the-mcp-adapter) as the adapter. With `calls.enable`, it runs
[the call service](calls.md). Any other adapter's own NixOS module defines
its systemd service, because such an adapter picks its own language, state
directory, and the API it opens to consumers.

`<name>` is not one of the CLI's own commands, which
`nix/modules/commands.json` lists, or Nix evaluation fails, because
`puppetroid <name>` runs the adapter's wrapper only for a name that is no
command. A unit test checks that file against the CLI's parser.

| Option | Rule |
| --- | --- |
| `device` | The device that the adapter may use. It names a device that the same machine declares, or Nix evaluation fails |
| `user` | The unix user that the adapter's service runs as, `puppetroid-<name>` by default. It is a fixed user, because the owner looks it up by name. With `chat.enable`, `screenMcp.enable` or `calls.enable` the module declares it, and otherwise the host does. The module adds it to the group `puppetroid-adapters`. It is not `root` or `puppetroid`, and two adapters do not share one, or Nix evaluation fails |
| `package` | The adapter's program, with `bin/puppetroid-<name>`. `chat` and `calls` run it. Without one of them, the module does nothing with it yet |
| `requires` | Device state in the shape of the device options, such as `apps.<pkg>.notifications = true`. The module system merges it into the declaration of `device`. When the device and an adapter, or two adapters, give one item different values, Nix evaluation fails. An adapter gets the whole screen only when it sets `screen = true` here, see [The socket](#the-socket) |
| `claims` | The channels of `device` that the adapter acts on, each a key: `sms`, `calls`, or `notifications/<package>`. Any number of adapters may read a channel, and two adapters of one device that claim one key fail Nix evaluation. Each claim adds its read requirement to `requires`, such as `apps.<package>.notifications = true`. The owner reads the claims, and refuses a config with a malformed key, a key that two adapters of one device claim, or a key without its read requirement. The owner's gate refuses an op that acts on a channel to an adapter that does not hold its claim, see [The socket](#the-socket) |
| `rights` | The adapter's `puppetroid.toml`, a path. `null` is the default. See [The adapter's file](#the-adapters-file) |
| `grants.<macro>` | What one macro of the adapter may do on the screen: `app`, the package that it works in, and `tap` and `text`, lists of the resource IDs that it may tap and fill, without the `<app>:id/` in front. Empty by default. `rights` sets it from the adapter's file, and an adapter without the file sets it here. Grants beside `screen = true` in `requires`, which `screenMcp.enable` sets too, fail Nix evaluation and parsing. The owner holds each lease of the adapter to one grant, see [The screen of a macro](#the-screen-of-a-macro) |
| `chat.enable` | Runs `bin/puppetroid-<name> serve` from `package` as the service `puppetroid-<name>`, see below |
| `chat.listen` | The address and port of the adapter's API, `127.0.0.1:7441` by default. The API has no TLS, and the module opens no firewall port |
| `chat.clients.<client>.tokenHash` | The SHA-256 of a client's bearer token, as `sha256:<hex>`. At least one client is declared. A client name matches `[a-z][a-z0-9-]{0,31}`, and two clients do not share a hash, or Nix evaluation fails |
| `chat.clients.<client>.send` | Whether the client may send. It has no default, so Nix evaluation fails with the client's name until the host states it. With `false` the client only reads, whatever `chats allow` said |
| `chat.replyLifetime` | The seconds that a queued reply may wait, 600 by default |
| `screenMcp.enable` | Runs `puppetroid adapter-mcp <name>` from the puppetroid package as the service `puppetroid-<name>`, and sets `screen = true` in `requires`. It and `chat.enable` both name that service, so one adapter that sets both fails evaluation |
| `screenMcp.listen` | The address and port of the MCP endpoint `/mcp`, `127.0.0.1:7442` by default. It has no TLS, and the module opens no firewall port |
| `screenMcp.clients.<client>.tokenHash` | As `chat.clients`. The adapter keeps the refs and the screens it showed for each client, and several conversations may share one |
| `calls.enable`, `calls.listen`, `calls.clients.<client>.tokenHash`, `calls.longestCall`, `calls.country`, `calls.others` | Run `bin/puppetroid-<name> serve` from `package` as [the call service](calls.md#declaring-it), with the service, the user and the command that a chat adapter gets. It needs the claim `calls`, and an adapter sets one of `chat`, `screenMcp` and `calls`, or Nix evaluation fails |
| `sms.country` | The calling code that the [SMS adapter](chat.md) puts in place of the leading `0` of a national number, such as `+82`. `null` by default. Evaluation warns when it is set without `chat.enable` |
| `chat.maxFileBytes`, `chat.maxTotalBytes` | The largest received file that the adapter keeps, 20971520 bytes by default, and the bytes that it keeps in all, 104857600 by default. A file limit above the total fails evaluation |

The options were called `conversation` before. A host that still sets
`conversation` sets the same `chat` options, and evaluation warns.

An adapter's service sets `After=` and `Requires=` on `puppetroid.service` and
runs as the adapter's `user`. For a chat adapter the module writes
that service:

- `ExecStart=` runs `puppetroid-<name> serve` with `--listen`,
  `--client <client>=<hash>` for each client that may send,
  `--reader <client>=<hash>` for each other client, `--reply-lifetime`,
  `--max-file-bytes`, and `--max-total-bytes`.
- `StateDirectory=puppetroid-<name>` with mode `0700`, the core's default
  state directory, and `UMask=0077`.
- The sandbox: no capabilities, `ProtectSystem=strict`, `ProtectHome`,
  `PrivateDevices`, `PrivateTmp`, `NoNewPrivileges`,
  `MemoryDenyWriteExecute`, the address families `AF_UNIX`, `AF_INET`, and
  `AF_INET6`, and the system calls of `@system-service` without
  `@privileged`, `@resources`, and `io_uring_setup`.
- For an MCP adapter, `ExecStart=` runs `puppetroid adapter-mcp <name>`
  with `--listen` and one `--client <client>=<hash>` for each client, with
  the same sandbox and no state directory.
- A command `puppetroid-<name>` on the PATH runs the program as the adapter's
  user, so `chats` and `account` read the same state directory as the
  service. Root and the adapter's user run the program directly. An
  operator's command sends its arguments to the socket
  `/run/puppetroid-<name>/cli.sock`, see below.

With `operators` set, the module adds a socket unit
`puppetroid-<name>-cli.socket` with `Accept=yes`, owned by the group
`puppetroid-operators` with mode 0660, and a template unit
`puppetroid-<name>-cli@.service` with the adapter's user, its state
directory, and the sandbox of `puppetroid-<name>.service`. Each connection
starts one instance of the template, which runs `puppetroid adapter-cli
serve` with the program. That command reads one line, a JSON list of the
arguments, runs the program with them, and writes one line,
`{"status", "stdout", "stderr"}`. `puppetroid adapter-cli call` is the other
end, and it prints what came back and exits with `status`.

The relay logs one JSON line for each connection to the journal, with the
identifier `puppetroid-<name>-cli`:

```json
{"uid": 1000, "command": "chats allow", "status": 0}
```

`uid` is the caller's, from `SO_PEERCRED`, and `status` is the program's exit
status, or 1 for a request that is no list of strings. Nothing logs the
arguments, because a chat ID can be a phone number. The relay does not take
the first words of the arguments as the command, because a word that follows
an option or a positional is an argument. The program names the command
itself: the relay opens a pipe, passes its end as the file descriptor in
`PUPPETROID_COMMAND_FD`, and the core's `main` writes the command there once
its parser accepted the arguments. The command is the names of the
subcommands that the parser chose, read from the parsed namespace and kept
only while each one is a name that its parser offers, so a positional that
shares the `dest` of a subcommand ends the command and is not logged. The
relay keeps what came back only when it is lower-case words, and logs `null`
otherwise, for arguments that the parser refused, and for a program that
names no command.

`journalctl -t puppetroid-<name>-cli` shows these lines. The line goes to the
journal and not to [the audit](#the-audit), because the audit records the ops
on the owner's socket and the adapter's CLI changes the adapter's store, which
the owner never sees.

An operator reaches the adapter's store through this socket and not through
the group of the store, for these reasons:

- The store is SQLite in WAL mode, and opening it writes. A copy of a store
  with files that the user can only read refuses `chats list` with `attempt
  to write a readonly database`. Reading the store needs write access to the
  database, its `-wal` and `-shm` files, and its directory.
- `chats allow`, `deny`, and `alias` write the store, and they are the
  everyday tasks.
- Write access to the store hands over every message and every received file
  in it. Through the socket an operator gets only what the CLI prints, and
  the store stays readable by the adapter's user alone.

With `operators` set, the module also turns on polkit and adds a rule that
lets the group `puppetroid-operators` start, stop and restart the
`puppetroid-<name>.service` of each chat adapter and of the call service with
`systemctl`. The rule names these services and the three verbs, so an operator
cannot stop the owner, another unit, or the CLI socket, and cannot `kill` the
adapter. An operator resets an account without root:

```sh
systemctl stop puppetroid-<name>.service
puppetroid-<name> account reset
systemctl start puppetroid-<name>.service
```

`account reset` refuses while the service runs, because the service holds
the store's lock. The reset runs through the socket in the instance of the
template, which takes the lock once the service has stopped. systemd asks
polkit whether a caller who is not root may manage a unit, so a polkit rule is
the smallest grant. A sudo rule would also
work, but it hands the operator a command that runs as root, and a host
without sudo would not have it.

The check `chat` runs such an adapter in a VM, and `module-eval`
holds its unit and assertions.

#### The adapter's file

[The reasons behind it](access-plan.md) stand on a page of their own. An adapter states its rights in `puppetroid.toml` beside its code, and its
Nix module names the file:

```nix
puppetroid.adapters.kakaotalk.rights = ./puppetroid.toml;
```

| Key | What it sets |
| --- | --- |
| `app` | `requires.apps.<app>.state = "installed"` |
| `claims` | `claims`. `notifications` becomes `notifications/<app>`, and `sms` and `calls` stay as they are |
| `macro.<name>.tap`, `macro.<name>.text` | `grants.<name>`, with `app` |

Nix reads the file during evaluation, and builds nothing for it. A key that
the table does not list, a value of the wrong type, and an ID that names its
app fail evaluation, and the message names the adapter and the key.
So do `notifications` and a macro in a file without `app`.

The values merge with the ones that a host sets for the same options.
Lists join, so a host can add a claim, or an ID to a macro, and
`lib.mkForce` replaces what the file states. Two different values for one
item, such as another `state` for `app`, fail evaluation. The file states no
runtime permission. An adapter whose app needs one sets
`requires.apps.<app>.permissions` in its Nix module beside `rights`.

### Host options

| Option | Rule |
| --- | --- |
| `enable` | Turns on the owner, its socket, and the udev rule |
| `package`, `audioHelper.package` | The package of the owner and the CLI, and the one of the audio link's helper. The flake's module sets both |
| `adbKeyFile` | A file outside the store that holds the private key that the phones authorized, as `adb keygen` writes it. The owner's unit loads it as the credential `adb-key`, and the owner names it to the adb server alone. With `null`, the default, adb makes a key of its own in the owner's home. See [The adb key](#the-adb-key) |
| `audit.hashKeyFile` | A file outside the store that holds the key with which the owner hashes a number or a text in an [audit record](#the-audit). The owner's unit loads it as the credential `audit-hash-key`. With `null`, the default, the owner picks a random key each time it starts |
| `interval` | Seconds between scheduled reconcile runs. The default is 300 |
| `operators` | Users who work on the phones without root. The module adds them to the group `puppetroid-operators`, writes them to `config.json`, and puts `puppetroid` on the PATH. The owner counts them as [the CLI](#the-socket), and each chat adapter and the call service open [a CLI socket](#adapter-options) to them. An adapter's user is no operator, or Nix evaluation fails |
| `companion.apk` | The unsigned APK of the [companion](#the-companion). The flake's module sets it to the `companion` package of `x86_64-linux` |
| `uiautomator.apk` | The APK of [the uiautomator server](#the-uiautomator-server). The flake's module sets it to the `uiautomator` package of `x86_64-linux`. The owner's unit gets its path in `PUPPETROID_UIAUTOMATOR_APK`, also on a machine without adapters, because [the CLI](#a-lease-of-the-cli) opens leases too |
| `companion.keystoreFile`, `companion.keystorePasswordFile` | The keystore that signs the companion and the file that holds its password. Both are strings outside the store, and both are set or both are `null`. See [The companion's signing key](#the-companions-signing-key). With `null`, the default, the owner has no companion to install, so a device that needs it, for an app's `notifications`, `lockOnUnplug`, `sms` or `calls`, must already have it, or it gets the finding `NOT_INSTALLABLE` |

A machine declares only the phones that are plugged into it, so a device has
no host field. The owner and the adapters of a phone run on the machine that
holds its USB cable. Consumers can run anywhere, because they reach only the
adapter's API. Which machine holds which phone is a decision of the
configuration that deploys puppetroid. puppetroid has no fleet layer.

The module writes the device and adapter options to
`/etc/puppetroid/config.json` with `pkgs.formats.json`. The JSON keeps the
shape that reconcile reads: `apps.<pkg>` holds `state` and `apk` alone, and
each app's permissions, app ops, and notifications go to the device's
`permissions.<pkg>`, `appops.<pkg>`, and `notifications` list. An app without
a `state` is `{}` under `apps`. The check `module-eval` holds this lowering.
An adapter with grants has `grants.<macro>`, with `app`, `tap` and `text` as
the option names them, and an adapter without grants has no such key. The
owner puts `<app>:id/` in front of each ID when it parses the config, and Nix
leaves the IDs as they are. The file has `"version": 1` at its top level, and
puppetroid refuses a version it does not know.

### Access point

`puppetroid.accessPoint` is optional and off by default. A host without a
usable Wi-Fi chip, or one that does not want to run a network, leaves it off,
declares `wifi.<label>` on the device for whatever network the phone joins,
with files that hold that network's SSID and passphrase. Off, the option adds nothing to the system: no
unit, package, kernel setting, firewall table, assertion, or credential.

On, the host's Wi-Fi interface serves one WPA2 network for one station. The
phone named by `device` is that station. It gets an address and this host as
its resolver, and its traffic to public addresses leaves through `uplink`
behind the host's address. The host logs these connections in the kernel log
with the prefix `puppetroid-ap new: `. It names a TCP or UDP destination, an
address with a port, again only after an hour. It logs about 20 new
destinations a second at most, and a connection past that limit passes without
a line. All other protocols get about one line a second at most. With
`logQueries` dnsmasq logs each query. The phone reaches no service of the host
other than DHCP and DNS, and no private address.

| Option | Rule |
| --- | --- |
| `enable` | Runs the access point. It needs `puppetroid.enable`, `networking.firewall.enable`, and `networking.nftables.enable` |
| `device` | The declared device that joins. The module declares `wifi.access_point` on it, with `security = "wpa2"` and the two files below |
| `interface`, `uplink` | The Wi-Fi interface that becomes the access point, and the interface that the phone's traffic leaves through. The host forwards nothing else |
| `address` | This host's address on the access point with its prefix length, `10.203.0.1/24` by default |
| `countryCode`, `channel` | The regulatory domain, and a 5 GHz channel outside the radar bands |
| `ssidFile`, `passphraseFile` | Files outside the store. hostapd reads both, and the owner gets them as the credentials `wifi-<device>-access_point-ssid` and `wifi-<device>-access_point-psk`, the way it gets any `wifi` label, so the SSID and passphrase are named once |
| `resolvers` | The resolvers that dnsmasq forwards the phone's queries to. They are not the host's own, which may answer for private zones. By default `1.1.1.1` and `8.8.8.8` |
| `logQueries` | `true` logs each query of the phone and its answer to the journal of `dnsmasq.service` |

The access point runs as hostapd, systemd-networkd, dnsmasq, and the nftables
table `puppetroid-access-point`, not as part of the owner. The owner parses
what the phone sends over adb, so a bug there runs with the owner's
privileges. Driving the access point would need `CAP_NET_ADMIN` and control
of the firewall, and then such a bug could open the host's network. With the
access point on, the owner keeps the same user, groups, capabilities, and
sandbox, and gains only the two credentials. The check
`access-point-privileges` compares the owner's unit with the access point on
and off.

What depends on the hardware stays in the host's configuration. A chip that
cannot run management frame protection as an access point, for example, turns
it off there with
`services.hostapd.radios.<interface>.networks.<interface>.settings.ieee80211w`.

## Secrets and credentials

puppetroid reads every secret from a file that the owner's unit loads with
`LoadCredential=`. The owner reads it from `$CREDENTIALS_DIRECTORY`, which only
the owner's user can read, and no secret enters the owner's environment, the
store, or the config JSON. puppetroid names no tool that writes the files.
sops-nix, agenix, clan vars, another secret manager, or a file written by hand
can write them. On macOS, the CLI in direct mode reads the same files from the
directory that `CREDENTIALS_DIRECTORY` names in the shell.

| Credential | Option | Holds | Read by |
| --- | --- | --- | --- |
| `serial-<name>` | `devices.<name>.serialFile` | The serial of device `<name>` | The owner, and the CLI in direct mode |
| `wifi-<name>-<label>-ssid`, `wifi-<name>-<label>-psk` | `devices.<name>.wifi.<label>.ssidFile`, `.passphraseFile` | The SSID and passphrase of the Wi-Fi network `<label>` of device `<name>`. An SSID names a place, so it stays out of the repository too. The [access point](#access-point) passes its own SSID and passphrase this way | The owner, and the CLI in direct mode |
| `adb-key` | `adbKeyFile` | The private key that the phones authorized | The adb server that the owner starts, which gets its path in `ADB_VENDOR_KEYS`. The owner reads no key and gives the variable to no other process |
| `audit-hash-key` | `audit.hashKeyFile` | The key of the hashes in [audit records](#the-audit). Its content without a trailing newline is the key | The owner |
| `companion-keystore`, `companion-keystore-password` | `companion.keystoreFile`, `companion.keystorePasswordFile` | The key that signs the companion | `apksigner` in `ExecStartPre=` |

The owner's other children, the adb clients that run each command, inherit
its environment, which holds the path of the credentials directory and no
secret. They run as the owner's user. Adapters receive no credential. They
name a device, and the owner resolves it.

### Serial numbers

A serial is a device identifier, not a credential. adb authenticates with the
RSA key that the phone authorized, so a serial alone does not connect to a
phone. On the host, every user can read the serial from
`/sys/bus/usb/devices/*/serial`. The place to keep the serial out of is the
source repository where the declaration is committed.

- The serial never enters Nix evaluation, the store, or the config JSON.
- puppetroid reads the credential `serial-<name>` at run time. A device whose
  credential is missing or empty gets the finding `NO_SERIAL`, and the other
  devices go on.
- puppetroid's own log lines and `status.json` name the device, never the
  serial. The adb server's log lines, which the journal also holds, name
  the serial, which every user on the host can read anyway.

### The adb key

The adb key is the credential. The adb server holds it and authenticates to
each phone with it. The key file may be readable by root alone, because the
unit loads it as a credential. adb reads `ADB_VENDOR_KEYS` only in its server,
when the server starts, so the owner sets it in the server's environment and
not in its own. Moving a phone to another host means authorizing that host's
key on the phone again. No declaration does that step.

### The companion's signing key

The flake builds the companion unsigned, so the key never enters the store or
the repository. The host signs it each time `puppetroid.service` starts:

1. `companion.keystoreFile` is a keystore with one key, and
   `companion.keystorePasswordFile` holds its password on the first line. The
   key's own password is the same. Both files may be readable by root only.
2. The unit passes both files with `LoadCredential=`, so the owner's user reads
   them only inside the unit's credentials directory.
3. A step in `ExecStartPre=` runs `apksigner` from nixpkgs, which builds on
   every Linux system, and writes the signed APK to
   `/var/lib/puppetroid/companion.apk`. The config JSON names that file as the
   companion. The owner reads it as any other APK and knows nothing of signing.

Android refuses an update that another key signed. A new key therefore means
uninstalling the companion from each phone, after which the owner installs the
newly signed one. Keep the key in the secret manager's backup.

`android/companion/test.keystore` is a key for the emulator checks only. Its
password is `android` and it is public, so a phone must never run a companion
that it signed.

## Library

### Observe commands

adb does not report state as JSON. Each command prints text in its own format.
The formats below were checked on a Samsung phone that runs Android 14
(SDK 34).

| Resource | Command | Format |
| --- | --- | --- |
| Apps and versions | `pm list packages --user 0 --show-versioncode` | `package:<pkg> versionCode:<n>`, one per line |
| Disabled apps | `pm list packages --user 0 -d` | `package:<pkg>`, one per line |
| Third-party apps | `pm list packages --user 0 -3` | `package:<pkg>`, one per line |
| Permissions | `dumpsys package <pkg>` | In the package's entry in the `Packages:` block, or for an app with a shared user ID in the `Shared users:` block, under `User 0:` and `runtime permissions:`, `<perm>: granted=<bool>, flags=[ ... ]`. Install-time permissions are under `install permissions:` in the same entry, `<perm>: granted=<bool>` |
| App ops | `cmd appops get --user 0 <pkg> <OP>`, for each declared op | `Uid mode: <OP>: <mode>` for the UID scope and `<OP>: <mode>` for the package scope. An op with neither prints `No operations.` and `Default mode: <mode>` |
| App op default | `cmd appops get --user 0 9999 <OP>`, only when one scope has a line and the other has none | `No operations.` and `Default mode: <mode>`. UID 9999 is Android's nobody UID, which no app runs as, so it holds no app op |
| Settings | `settings list <ns>` | `<key>=<value>`, one per line. Split at the first `=` only |
| Input method | `settings get secure default_input_method` | One component name, or `null` |
| Notification listeners | `settings get secure enabled_notification_listeners` | Full component names such as `puppetroid.companion/puppetroid.companion.Listener`, joined by `:`, or `null`. Read from the Android 14 source and checked on the emulator: `NotificationManagerService` keeps the approved listeners in its own policy file and copies them to this setting 250 ms after a change, so puppetroid waits 0.5 s after `cmd notification allow_listener` before it reads again |
| Wi-Fi | `cmd wifi list-suggestions` | A header line, then one line per network that adb suggested: the SSID, spaces, and the security types such as `wpa2-psk/wpa3-sae^`. The SSID is everything before the last run of spaces, so an SSID may hold spaces. With none, `No suggestions on this device` |
| Device admins | `dumpsys device_policy` | Under `Enabled Device Admins (User 0, provisioningState: <n>):`, one line `<component>:` for each active admin, such as `puppetroid.companion/.Admin`, followed by that admin's lines, which are indented deeper. A blank line ends the list. An admin that is being removed stays in the list until it has received `DEVICE_ADMIN_DISABLED`. Checked on the Android 14 emulator, not yet on a phone |
| Dialer role | `cmd role get-role-holders --user 0 android.app.role.DIALER`, when the device declares `calls` or the companion is on the phone | The packages that hold the role, joined by `;`, or an empty line. [If the command is unknown](calls.md#android-versions), the owner checks that `am get-current-user` returns `0` and reads a package name or `null` from `telecom get-default-dialer`. Checked on API 30, 31, and 34 emulators only |
| Do Not Disturb | `settings get global zen_mode` | One number: `0` off, `1` priority, `2` none, `3` alarms. Any other text is an error. Read from the Android 14 source and checked on the emulator, not yet on a phone |
| Panel | `dumpsys SurfaceFlinger --displays` | One block for each physical display, with a line `powerMode=<mode>`. A Samsung phone prints `ON`, `OFF`, or `DOZE`, and the Android 14 emulator prints `On` and `Off`. The panel is `off` when every display is off in either case, and `on` otherwise |
| Bluetooth, with an audio link | `settings get global bluetooth_on`, `settings get secure bluetooth_address`, `dumpsys bluetooth_manager` | Whether Bluetooth is on, the phone's own address, and its bonds with what each may reach. See [the bond](audio-link.md#the-bond) |
| Devices | `adb track-devices` | A stream of blocks. Each block is a 4-digit hex length and then one line per device: the serial, a tab, and the state |

The parsers must avoid four traps:

- `dumpsys package <pkg>` prints thousands of lines. The first part is the
  activity, receiver, and service resolver tables. An updated system app
  appears a second time, with its factory image version, in the
  `Hidden system packages:` block. The parser reads the package's entry in
  the `Packages:` block and the `Shared users:` block, and nothing else. An
  app with a shared user ID has no runtime permissions in its own entry. They
  are in its shared user's entry under `Shared users:`, which the dump of one
  package limits to that package's shared user. The parser reads
  `install permissions:` only to tell a granted install-time permission
  from one the package does not request.
- `cmd appops get <pkg>` with no op prints the UID scope block and then the
  package scope block, with no heading between them, and only the first line
  carries `Uid mode:`. puppetroid does not read that dump. Asked for one op,
  appops prefixes every UID scope line with `Uid mode:`, so each line says
  its own scope. The `; time=...` suffix is an access record.
- Setting a scope to the op's default mode deletes that scope's entry, so
  the scope prints no line afterwards. A scope without a line holds the
  op's default mode. The literal mode `default` is a different, stored
  value. The parser reads the default from `Default mode:` when neither
  scope has a line, and from the nobody UID otherwise.
- `dumpsys <service> --proto` prints binary protobuf, which the standard
  library cannot read. The appops service does not support the option at all.
  The parsers read text.

Parser tests do not use real phone output, because that output lists the
installed apps and their install times. The tests use short hand-written text
in the checked formats. The permission parser's test data must include a
`Hidden system packages:` block.

### Types

```python
Package = NewType("Package", str)
AppPattern = NewType("AppPattern", str)
Permission = NewType("Permission", str)
Namespace = Literal["global", "secure", "system"]
Scope = Literal["uid", "package"]

@dataclass(frozen=True)
class Desired:
    apps: Mapping[Package, AppSpec]
    unlisted: Literal["keep", "remove"]
    keep_apps: AbstractSet[AppPattern]
    permissions: Mapping[tuple[Package, Permission], Literal["grant", "deny"]]
    appops: Mapping[tuple[Package, Scope, str], str]
    settings: Mapping[tuple[Namespace, str], str]
    input_method: str | None
    panel: Literal["on", "off"] | None
    dnd: Literal["off", "priority", "alarms", "none"] | None
    wifi: Mapping[str, WifiNetwork]
    notifications: AbstractSet[Package]
    lock_on_unplug: bool
    idle_screen: Literal["home"] | None
    sms: bool
    calls: bool
    radio_name: str | None
    screen: bool

@dataclass(frozen=True)
class Observed:
    apps: Mapping[Package, AppState]
    permissions: Mapping[tuple[Package, Permission], bool]
    install_permissions: AbstractSet[tuple[Package, Permission]]
    appops: Mapping[tuple[Package, Scope, str], str]
    unreadable_appops: Mapping[tuple[Package, Scope, str], str]
    settings: Mapping[tuple[Namespace, str], str]
    input_method: str | None
    panel: Literal["on", "off"] | None
    dnd: Literal["off", "priority", "alarms", "none"] | None
    wifi: AbstractSet[str]
    listeners: AbstractSet[str]
    admin_active: bool
    bluetooth: bool | None
    dialers: AbstractSet[Package]

Action = Install | Uninstall | Enable | Disable | Grant | Revoke | SetAppOp | AllowListener | PutSetting | SetInputMethod | SetDnd | SetPanel | EnableBluetooth | AddWifi | RemoveWifi | ActivateAdmin | DeactivateAdmin | AddRoleHolder | RemoveRoleHolder

@dataclass(frozen=True)
class Finding:
    path: str
    reason: Reason
    current: str | None
    desired: str | None
    detail: str | None

def diff(desired: Desired, observed: Observed) -> tuple[list[Action], list[Finding]]: ...
def observe(phone: Phone, desired: Desired) -> Observed: ...
def apply(phone: Phone, action: Action) -> None: ...
```

- The config JSON, the environment, adb output, and requests on the owner's
  socket are each parsed once, at the boundary. Code inside the boundary uses
  only the parsed types.
- The config parser reads the package name and the versionCode of each
  declared APK from its binary `AndroidManifest.xml`, with `zipfile` and
  `struct`. nixpkgs builds `aapt2` for x86_64 Linux and Apple Silicon macOS
  only, so `aapt2` cannot run on an ARM Linux host. An APK whose package name
  differs from the declared package is a config error.
- `diff` is a pure function and never calls adb. It returns an `Action` for
  each difference it can fix and a `Finding` for each difference it cannot.
- `Action` is a closed union. `apply` handles every case with `match`, and ty
  reports a missing case.
- Actions apply in fixed phases: deactivating the companion's device admin
  first, because Android refuses to uninstall a package whose admin is
  active, then app actions (install, enable, disable, and uninstall), then
  the dialer role, then
  permissions, app ops, the notification listener, and activating the admin,
  then the input method, then settings and Do Not Disturb, then Bluetooth
  and Wi-Fi, then the panel. Each
  action type names its phase. When an app action or a role action ran,
  reconcile reads the state again and computes `diff` again before the next
  phase, because an install can reset the app's permissions and app ops, and
  a role grants and revokes permissions.
- Before it reads anything else, a run reads the panel and sets it when it
  differs. A phone that connects with its screen on goes dark after one read
  and the panel action, not after every other read and action of the run.
  The panel phase still comes last and reads the panel again, because an
  earlier action may wake the screen. A panel that failed at the start is
  not tried again in the same run.
- Install runs `adb install -r --user 0`, without `-d`, so the phone itself
  also refuses a downgrade. Disable runs `pm disable-user`.
- Setting an app op runs `cmd appops set`, with `--uid` for the UID scope,
  and then `cmd appops write-settings`, so the mode survives a reboot that
  comes before the service's delayed write.
- Activating the companion's admin runs
  `dpm set-active-admin --user 0 puppetroid.companion/.Admin`. The shell may
  remove only a `testOnly` admin, by `forceRemoveActiveAdmin` in Android 14,
  so deactivating sends
  `am broadcast --user 0 --include-stopped-packages -n puppetroid.companion/.DeactivateReceiver`,
  and the companion calls `removeActiveAdmin` on its own admin. Android
  removes the admin only after the admin has received
  `DEVICE_ADMIN_DISABLED`, so the action reads `dumpsys device_policy` every
  0.2 seconds until the admin is gone, for at most 5 seconds. The owner reads
  the admin on every run, even when nothing else is declared, so that a
  `lockOnUnplug` turned off still removes it.
- Giving the companion the dialer role runs
  `cmd role add-role-holder --user 0 android.app.role.DIALER puppetroid.companion`,
  and taking it away runs `remove-role-holder` with the same arguments. The
  item is `roles.android.app.role.DIALER`. Its current value is the holders
  that the phone printed, and its desired value is `puppetroid.companion`, or
  `released` when the companion gives the role up. Android refuses a package
  that does not qualify for the role with exit status 255 and the text
  `Error: see logcat for details.`, which was checked on the emulator with a
  package that is not installed.
- Setting the input method runs `ime enable` and then `ime set`, because
  `ime set` refuses an input method that is not enabled.
- Setting Do Not Disturb runs `cmd notification set_dnd <state>`. The
  action does not write `zen_mode` with `settings put`: in Android 14,
  `ZenModeHelper` keeps its own mode and writes it back to `zen_mode`
  whenever another writer changes the setting. A `settings.global.zen_mode`
  in a declaration is written back the same way, so it never converges
  unless it already matches. The Nix module and the config parser refuse it
  in a device and in an adapter's `requires`, with or without `dnd`, and
  `observe` prints the mode as `dnd` and leaves `zen_mode` out of the
  settings. `observe` also leaves out `global.zen_mode_config_etag`, a hash
  that `ZenModeHelper` writes each time Do Not Disturb changes. A declaration
  of it is not refused, because Android does not write it back over a
  `settings put`, so it converges.
- Adding a Wi-Fi network runs `cmd wifi add-suggestion <ssid> <security>
  [<passphrase>]`, and removing one runs `cmd wifi remove-suggestion`. The
  command goes to `adb shell` on standard input, not as arguments, because
  every user on the host can read the arguments of a running process. On
  Android 14, `cmd wifi add-network` and `connect-network` refuse the shell
  user, and `add-suggestion` is the command left to it. The phone treats the
  suggestions of `com.android.shell` as approved by the user, which was
  checked on the test phone and on the emulator, connects to a suggested
  network on its own, and keeps the suggestions across a reboot. adb cannot
  read a stored passphrase, so a changed passphrase does not show as a
  difference.
- Setting the panel runs scrcpy's server without the scrcpy client. The
  package carries the server jar of nixpkgs' `scrcpy`, alone, and the
  version string that the server requires of its client. puppetroid pushes
  the jar to `/data/local/tmp/puppetroid-panel.jar` and starts it with
  `video=false audio=false control=true tunnel_forward=true cleanup=false`
  and a random `scid`. It forwards a unix socket in a private temporary
  directory to the server's abstract socket `scrcpy_<scid>`, reads the one
  byte the server sends on connect, and sends the control message
  `SET_DISPLAY_POWER`: the byte 10, then 0 for off or 1 for on. When
  puppetroid closes the connection, the server exits. With `cleanup=false`
  the panel keeps its state after that, so no process stays on the phone.
  The push, the forward, the first byte, the message, and the server's exit
  share one limit of 20 seconds, and removing the forward may take 5 more.
  scrcpy's own client gives the server 10 seconds to answer. The limit is
  shorter than the 60 seconds of other adb commands, because the rest of the
  run waits for the panel. When the limit passes, the connection breaks, or
  the server exits with an error, only the panel gets `COMMAND_FAILED`.
  puppetroid then stops its `adb shell`, and the run goes on.
  scrcpy sets the power of every physical display. On the test phone,
  `screencap` returned the full screen while the panel was off. The panel
  came on when the power key woke the phone, and it stayed on: scrcpy holds a
  panel off only for a virtual display.

### Reasons

| Reason | Meaning |
| --- | --- |
| `DIFFERS` | The value differs, and this run did not fix it |
| `NOT_INSTALLABLE` | An `installed` app without `apk` is not on the phone |
| `COMMAND_FAILED` | An adb command exited with an error or ran out of time, the host refused something the command needs, such as a process or a temporary file, or the phone's answer was not readable |
| `REVERTED` | The item differed again on consecutive runs after a successful apply, or three consecutive pairing attempts failed |
| `UNAUTHORIZED` | The phone has not authorized USB debugging for this host |
| `DEVICE_GONE` | The phone is not connected |
| `NO_SERIAL` | The credential `serial-<name>` is missing or empty |
| `NO_SECRET` | A credential that an item needs, such as a Wi-Fi SSID or passphrase, is missing or empty |
| `NOT_RUNTIME` | The declaration would change a permission that is not a runtime permission of the installed package. It is an install-time permission or one the package does not request, and `pm` cannot change it |
| `NO_PACKAGE` | A permission is declared `grant`, or an app op `allow` or `foreground`, for a package that is not on the phone, and this run does not install it. For an app's `notifications`, `lockOnUnplug`, `sms` and `calls`, the companion is not on the phone and this run does not install it |
| `LOCKED` | The keyguard blocks pairing. The owner leaves the phone locked |
| `UNKNOWN_SCREEN` | The owner could not identify the expected Bluetooth page or dialog and tapped nothing on it |
| `OTHER_BOND` | A phone with an audio link has bonds with other devices. The current value counts them |
| `ACCESS` | The phone's profile policy allows the host to read contacts or messages |
| `NO_LINK` | The audio helper has not reported a controller, or the owner wants the audio link and it was not ready within 10 seconds of the run |
| `UNHEALTHY` | An adapter reported that state inside its app is not usable, such as a lost login |

## One reconcile run

1. Wait for the device's [write turn](#the-write-turn). The run then keeps
   the turn until it ends. An open lease holds the turn until the lease has
   ended and the phone is restored.
2. Check that the phone is connected and has finished booting. If the phone
   is missing or has not authorized the host, record that and stop. A phone
   that has just connected answers adb before its system services start, so
   the run waits for `sys.boot_completed`. The run reads the config only after
   this wait and the next step, because a reload may replace it meanwhile.
3. If a uiautomator server may still run on the phone, stop it. The first run
   after the owner starts always does this. If the stop cannot be confirmed,
   record `COMMAND_FAILED` for the device and stop, because the run would
   write while the server may write too.
4. If the device declares a panel, read the panel. If it differs, set the
   panel.
5. Read the state.
6. Compute `diff`. If there are no actions, skip to step 9.
7. Apply the actions in order. Record a failed action as `COMMAND_FAILED`,
   whether the phone or the host made it fail, and go on to the next action.
   After a failed `AddWifi`, skip every `RemoveWifi` of the run, so that the
   phone keeps the network it has.
8. Read the state again and compute `diff` again.
9. For a device with an audio link, [check the bond](audio-link.md#the-bond)
   and pair the phone if needed. Record what still differs. After the run gave back
   the write turn, [look at the link](audio-link.md#a-link-that-does-not-come-up).

A phone that connects while its lease is open keeps its panel lit until the
lease ends, because setting the panel is a write like any other. Its
`status.json` also keeps the result of the run before the lease. When a lease
ends on an unplugged phone and the owner still has to stop the server or
restore `idleScreen`, the turn is held until the phone is back. In that time
the owner writes `DEVICE_GONE` to `status.json` without a run.

When a read fails, the run ends with `COMMAND_FAILED` for the device. The
result also keeps the finding of each action that had already failed. Three
reads do not end the run. An app op, the state of Bluetooth and the list of
bonds each give a `COMMAND_FAILED` on their own item.

Each step acts on the phone's current state, not on the record of an earlier
run. So wherever an earlier run stopped, the next run finishes the work.

The owner writes the result to `/var/lib/puppetroid/<device>/status.json`. It
writes a temporary file and renames it into place, so no half-written file
remains. The owner is the only writer of the file. The file holds:

- The hash of the applied config JSON and the time of the run.
- The `Finding` list of the device.
- The last health report of each adapter of the device.
- `reverts`, a count of consecutive reverts for each item that has one. See
  [Reverts](#reverts).
- `dropped`, as `{"owner": <n>, "phone": <n>}`: the notifications of the
  device that were lost since the owner started. `owner` counts those that the
  owner dropped from its memory before every reading adapter acknowledged them,
  and `phone` counts those that the companion dropped before it sent them. The
  key appears once either count is above zero, and the owner rewrites the file
  when a count grows. See [The socket](#the-socket).
- `"audit": "unavailable"` and `auditError`, the error of the audit file,
  while the owner cannot write that file. The owner rewrites the file when
  the state starts and when it ends. See
  [When the file cannot be written](#when-the-file-cannot-be-written).
- `configError`, the error of a config that the owner could not load, until
  one loads.

### Reverts

An item reverts when a run applied it and the item no longer differed at
the end of that run, and the next run finds it differing again. The owner
counts consecutive reverts for each item of each device:

- A revert adds one. A run that finds a fixed item still in its declared
  state removes the item's count.
- A run that could not read the phone, because it is gone, unauthorized, or
  a command failed before the read, leaves every count alone.
- A count of 3 or more holds the item. A run started by the schedule or by
  the panel check does not apply a held item and reports it as `REVERTED`
  with its current and declared value. A run started by the owner's start,
  by a phone that connects, by a config reload, or by `device.reconcile`
  applies every item, so a held item gets one more try at those moments.
- A config that loads clears every count, because the declaration changed.
- The counts live in the owner's memory, so a restart clears them.
- For `audioLink.bond`, each failed attempt to pair adds one. A run that
  finds or makes a matching bond clears the count.
- The panel is never counted. The phone turns it on whenever it wakes, which
  is not an app fighting the declaration, and holding it would leave the
  panel lit.

## The owner

`puppetroid serve` is the owner. It runs as one systemd service for the host
and does these things:

- Starts one adb server as its child, on the unix socket
  `/run/puppetroid/adb/adb.sock`, in a directory that only the owner can
  open. No other process connects to adb. The server runs with
  `ADB_LIBUSB=1`. adb's own Linux USB code scans `/dev/bus/usb` once at
  start and then opens each new phone on the kernel's uevent, before udev
  gives the group `puppetroid` access, and never tries that phone again. A
  phone plugged in again was lost until a restart. libusb, built with
  libudev, reports a phone after udev has run its rules. This was checked
  on a real phone unplugged and plugged in while the owner ran.
- Reads `adb track-devices` and matches each serial against the
  `serial-<name>` credentials. A phone whose serial matches no declared device
  gets no run and no lease. The owner only logs how many such phones are
  connected.
- Runs reconcile when a phone connects, when the config changes, and every
  `interval` seconds, and when the CLI asks with `device.reconcile`. For
  each device with `panel = "off"`, it also reads
  the panel every 10 seconds and runs reconcile when the panel is on,
  because the phone turns the panel on again whenever it wakes. A device
  whose last run left the panel on waits for the next scheduled run. A request
  that arrives during a run or a lease of the same device adds one run after
  it, however many arrive. A config that fails to parse
  on `SIGHUP` leaves the last one in use, and each `status.json` names the
  error until a config parses. A config that gives one serial two names fails
  too, and a device that is renamed needs a restart of the owner, so one phone
  never has two write turns. A serial that is one of adb's selectors, such as
  `model:`, fails as well. On `nixos-rebuild switch`, systemd sends `SIGHUP`
  through `reloadTriggers`, and the owner reads the config again without a
  restart.
- Serves adapters on `/run/puppetroid/owner.sock`, and the helper of an
  [audio link](#the-audio-of-a-call) on `/run/puppetroid/audio.sock`.
- Opens the link to the companion of each connected device with an app that
  declares `notifications`, or that declares `sms` or `calls`, and opens it
  again after it breaks.
- Writes each device's `status.json`.
- Records each request on its socket, each lease, each companion link, each
  reconcile run, and each adb command it runs. See [The audit](#the-audit).

### The socket

The socket takes one JSON object per line in each direction. A request is
`{"id", "op", "args"}`, and a response is `{"id", "ok", "result"}` or
`{"id", "ok": false, "error"}`. An error that a caller handles by itself also
has `reason`, a fixed code, and `puppetroid.adapter.Refused` carries it.
[`sms.read` and `sms.media`](#sms-ops) have such codes. A request may also
carry `ref`, a string of 1 to 128 characters that the owner does not read and
copies into the request's [audit record](#the-audit). A caller
puts there the ID of the item in its own store that the request concerns, such as `outbox:57`. Any other `ref` is an
error. `call` of `puppetroid.adapter` sends it as `ref`, and
[the chat core](chat.md) sends `outbox:<id>` with each reply.
[`puppetroid run`](#run) sends `run:<id>`, the id of the record that holds
its script.

A request may also carry `protocol`, the version of the socket's contract
[`contract/public/owner.json`](../contract/public/owner.json). The CLI sends it
with each request.
A request whose `protocol` is not the owner's gets an error that names both
versions, whatever its op. A CLI request without `protocol` counts as
protocol 1, which the CLIs before the field spoke: such a CLI keeps working
while the owner speaks 1, and gets that error once the version moves on. An
adapter names its version in `hello` instead.

The owner reads the peer's uid with `SO_PEERCRED`. It accepts root, its own
user, the users in `operators`, and the `user` of each registered adapter.
The first request of an adapter is `hello` with its
registered name and the protocol version that it speaks. The owner refuses a
name whose `user` is not the peer's, a `hello` without a version, and a
version that it does not know. Root and the owner's user are not an adapter's
user, so they cannot say `hello` either. The connection can then act on that
adapter's device only. A connection without `hello` is the CLI, and only root,
the owner's user, and the operators may open one.

One gate decides who may call an op. At each request the owner works out
which peers of [`contract/public/owner.json`](../contract/public/owner.json)
the connection is: a
connection before its `hello`, an adapter, an adapter with `notifications`,
with `sms`, with `calls`, or with `screen`, or the CLI. It answers when the
op's `peers` names one of them. No handler checks the peer again, so the file
is the whole rule, and an op that the file does not list is refused to every
peer. An adapter is `screen` when its `requires` sets `screen` or when it has
[`grants`](#adapter-options), whether or not its device has a companion. The
lease and the [phone ops](#phone-ops) list `screen` and the CLI, so an adapter
with neither gets `adapter '<name>' requires no screen`, and nothing reaches
the phone. For an adapter with grants the gate then checks the op and its
arguments against the grant of the lease, see
[The screen of a macro](#the-screen-of-a-macro).

The gate is the function `decide` in
[`access.py`](../src/puppetroid/adapter/access.py) of the adapter package. It
takes the rules of the file, the peer, the op with its arguments, a lookup of
the posted notifications, and the macro of the connection's lease, and returns
an allowance or a refusal with its error. It does no I/O. The adapter package
ships the file and the function, because its
[fake owner](#testing-an-adapter) decides with them too, and no second list of
the rules exists.

Any number of adapters may read a channel, but only the adapter that holds
its claim, in [`claims`](#adapter-options), may act on it. The ops that act
carry `claim` in the file: `notifications.reply` and `notifications.act`
need `notifications/<package>`, `sms.send` needs `sms`, and `call.answer`,
`call.end` and `call.audio` need `calls`. After the check of the peers, the
gate refuses such an op to an adapter that lacks the claim, with
`adapter '<name>' holds no claim <key>`, and nothing reaches the phone. It
reads the claims at each request, so after a reload that moves a claim the
next op meets the new claims. The CLI is not subject to claims.

The screen is a capability and not a claim. A claim keeps two adapters from
acting on one inbound channel, so that one message does not get two answers. The
screen has no inbound channel, and [the write turn](#the-write-turn) orders its
writes, so several adapters may share it. A claim changes nothing on the phone,
and its rule is the opposite of the merge of `requires`, so it is an option of
its own.

For a notification the package is the one that the companion posted with
the request's `key` in its `session`. The owner keeps that package for the
500 keys that the companion posted last, for the session of the link that is
up, also after the notification was removed. The companion states the keys that
were not removed at the start of each link, and the owner starts its map from
them, so a reply to a notification that was
acknowledged long ago runs also after the owner restarted. It does not read the
package from the request or from the key. When the key is outside the map, the
link is down, or `session` is not the session of the link that is up, the
owner names no package and sends nothing. The op answers `unknown_key`,
`not_connected`, or `session_ended` to an adapter with the claim and to one
without it.

The owner turns each `user` and each operator into a uid when it reads the
config. A user that the host lacks, an adapter's user that is root or the
owner's own, one that two adapters share, and an operator who is an adapter's
user are config errors. The owner does not read the peer's groups. One table
of uids decides every peer, and a reload that drops an operator ends that
operator's ops at the next request, even when an old login of theirs still
holds the group.

The group `puppetroid-operators` lets an operator open the socket. The
socket's group is `puppetroid-adapters`, so after the owner signals that it is
ready, an `ExecStartPost=` step of the unit adds an ACL entry for
`puppetroid-operators` with `setfacl`. It checks the peer again on every request and every
event, so an adapter whose `user` changed at a reload loses its open
connections' ops at once.

An adapter cannot go around the owner. The adb server's socket and the
companion's socket lie in directories that only the owner's user can open, and
the udev rule gives the phone to the group `puppetroid`, which no adapter
joins.

| Op | What it does |
| --- | --- |
| `device.wait_ready` | Returns when the phone is connected and the adapter's `requires` items have no finding for the current config |
| `notifications.subscribe` | Streams the notifications of the apps with `notifications` in the adapter's `requires`, starting with those that this adapter has not acknowledged |
| `notifications.ack` | Says that the adapter stored every notification up to a number, so the companion can drop them |
| `notifications.reply` | Runs the reply action of one notification with a text. It needs no lease, because it does not touch the screen |
| `notifications.act` | Runs an action of one notification that takes no text, such as marking a chat as read. It needs no lease, and takes [the write turn](#the-write-turn), because an action may open an app. See [An action in the write turn](#an-action-in-the-write-turn) |
| `notifications.media` | Returns the bytes of a file that a message of one notification carries, a piece at a time. See [Media of a message](#media-of-a-message) |
| `sms.read`, `sms.media`, `sms.subscribe`, `sms.send` | Reads the phone's SMS store, reads a part of an MMS a piece at a time, follows the store's new rows, and sends an SMS. They need no lease. See [SMS ops](#sms-ops) |
| `call.subscribe`, `call.answer`, `call.end`, `call.audio` | Follows the phone's calls, answers one, ends or declines one, and carries the audio of one. They need no lease. See [Call ops](#call-ops) |
| `health.report` | Stores the adapter's findings about state inside its app. The owner writes them to `status.json` with the reason `UNHEALTHY` |
| `lease.open`, `lease.close` | Takes and gives back the device's write turn, with a timeout, for the CLI and for an adapter whose `requires` sets `screen` or that has `grants`. See [The write turn](#the-write-turn) and [A lease of the CLI](#a-lease-of-the-cli) |
| `device.info` | Planned. Reads the OS state of the phone: battery level and temperature, whether the screen is on, and the app in front. It needs no lease |
| `screen.capture` | Planned in [the control plan](control-plan.md#tasks). Returns an image of the screen with its `version`. Only an adapter whose `requires` sets `screen` calls it |
| `handoff.request`, `handoff.take`, `handoff.return` | Planned. Moves the write turn between an adapter and an operator. See [Handoff](#handoff) |
| `app.start`, `screen.read`, `screen.wait`, `screen.info`, `screen.toast`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` | Reads and writes on the screen inside a lease, for the peers of `lease.open`. An adapter whose `requires` sets `screen` may also run one of them outside a lease, a write with `seen`. See [Phone ops](#phone-ops), [A phone op outside a lease](#a-phone-op-outside-a-lease), and [The screen of a macro](#the-screen-of-a-macro) |
| `device.observe`, `device.plan`, `device.reconcile` | Reads the phone's state, reads what a run would change, and runs reconcile now, for the CLI only. See [Device ops for the CLI](#device-ops-for-the-cli) |
| `device.shell` | Runs one command in the phone's shell, for the CLI only. See [Maintenance ops](#maintenance-ops) |
| `access.list` | Returns the rights of each registered adapter, for the CLI only. See [The rights of the adapters](#the-rights-of-the-adapters) |
| `audit.verify`, `audit.find` | Checks the chain of the audit files and finds the records that name a number or a text, for the CLI only. See [Checking the audit](#checking-the-audit) |
| `status` | Returns a device's `status.json`. Deferred, see [Open decisions](#open-decisions) |

[`contract/public/owner.json`](../contract/public/owner.json) lists each op
with the peers that may
call it, whether it needs a lease or takes the write turn, and the kind and
the audit rule of each argument. The owner reads the audit rules from it, and
`tests/test_contract_owner.py` checks the owner's answers against the rest.

A request line is at most 262144 bytes before its newline. The owner answers
each request when it is done, so the responses to requests on one connection
may come in another order than the requests. A malformed request gets
`"ok": false` with `"id": null`, and the connection stays open. A result that
would make a response line longer than 524288 bytes becomes an error, because
a client reads no longer line. A `screen.read` of a screen with long texts can
be that large, and reading `within` a selector makes it smaller. A write
whose `screen` from `then` makes the line too long keeps its outcome: the
owner leaves `screen` out and sets `unread` to `too_large`, because the write
already ran and an error would hide that.

A request that breaks the owner's own code, such as an answer of the phone
that does not decode, gets the error `the owner failed:` and the name of the
exception's class. The exception's text goes only to the owner's log. A write
may have run before that error, so its caller reads the screen before it
repeats the write.

| Op | Arguments | Result |
| --- | --- | --- |
| `hello` | `adapter`: the registered name. `protocol`: the version that the adapter speaks | `device`: the adapter's device. `protocol`: the version that the owner speaks |
| `device.wait_ready` | None | `{}`, once the phone is connected and the last reconcile run for the current config left no finding on an item of the adapter's `requires` and none on the whole device |
| `health.report` | `findings`: a list of `{"path", "detail"}` | `{}`. The list replaces the adapter's last report, and an empty list clears it. `status.json` lists each finding with the path `adapters.<adapter>.<path>` and the reason `UNHEALTHY` |
| `notifications.subscribe` | None | `{}`, followed by events on the same connection |
| `notifications.ack` | `session`, `seq` | `{}`. The adapter stored every notification of `session` with a `seq` up to this one |
| `notifications.reply` | `session`, `key`, `action`: the `index` of one of the event's `actions`, `text` | `outcome`. A `failed` outcome also has `reason`, one of the codes in [The companion](#the-companion), and `detail` when the companion gave a text |
| `notifications.act` | `session`, `key`, `action`: the `index` of an action whose `inputs` is empty | The same result as `notifications.reply` |
| `notifications.media` | `session` and `seq` of the event. `media`: the `id` in the entry's `media`. `offset`: the byte to start at, from 0 to the file's size | `data`: at most 180000 bytes from `offset`, in base64. `last`: true when they end the file. An error when the owner holds no such file for the adapter |
| `lease.open` | `timeout`: seconds, at least 1 and at most the device's `leaseTimeout`, or `cliLeaseTimeout` from the CLI. The default is `leaseTimeout`. `wait`: the seconds to wait for the turn, from 0 to 86400. Without it the request waits with no limit. From the CLI only, `device` and `script`. See [A lease of the CLI](#a-lease-of-the-cli). From an adapter with grants only, and always, `grant`: the name of the macro | `timeout`: the seconds until the lease ends, counted from this response. `app`, when the request brought a `grant`: the grant's package. `record`, when the request brought a `script`: the id of its audit record. An error when the turn was not free within `wait` |
| `lease.close` | None | `{}`. The owner then restores the phone, and the next `lease.open` waits for that |

An event line has `event` and no `id`, so a client tells it from a response.
`notifications.subscribe` sends one event per notification:

```json
{"event": "posted", "session": "…", "seq": 12, "package": "com.example.messenger", "key": "…", "tag": null, "post_time": 0, "title": "…", "text": "…", "messages": [], "is_group": false, "shortcut_label": null, "shortcut_id": null, "truncated": 0, "extras": {}, "actions": []}
```

A messenger was seen to need four of these fields:

| Field | Content | Why |
| --- | --- | --- |
| `extras` in each entry of `messages` | The entry's own extras, under the same rule as the notification's | An app that lists every unread message in one notification puts each message's ID there. Without it an adapter cannot tell a repeated message from a new one |
| `sender_key` in each entry of `messages` | The key of the sender's `Person`, or null | A display name can change, so it cannot carry a permission |
| `shortcut_id` | The ID of the notification's conversation shortcut, or null | [A share](#files-and-shares) names its conversation by this ID |
| `truncated` | The number of entries that the companion removed from the front of `messages` to keep the line under its limit | Otherwise the oldest entries go without a trace |

`shortcut_id` and `shortcut_label` come from the conversation shortcut that
Android ranks the notification with. Both fields are null on API 30, where
Android does not expose the shortcut to the listener. They are also null
when the app names a shortcut without publishing it.

The stream also tells an adapter when a notification of its packages goes
away:

```json
{"event": "removed", "session": "…", "key": "…", "reason": "app"}
```

`reason` is `app` when the app took the notification away, `user` when a person
or a listener dismissed it, and `other` for the rest. A `removed` event has no
`seq` and is not kept. An adapter gets it only through a subscription that is
open when it happens, and a removal while the link is down is lost. A
reply through the `key` of a removed notification still runs until the link
closes, because an app may remove its notification when it takes the first
reply. When the app no longer takes it, the owner answers `unknown_key`.
`notifications.act` answers `unknown_key` as soon as the notification is
gone. An adapter learns from the event
that an app handled a reply whose outcome was only `executed`. An app also removes a notification
when its conversation opens on the screen, so an adapter that opened the
conversation itself must not read that as a deleted message.

Every field after `session` is the companion's `posted` message without its
`type`, except that the owner settles the `media` of each entry of `messages`.
See [Media of a message](#media-of-a-message). The stream starts with the notifications of the adapter's packages that
it has not acknowledged, in the order they arrived, and continues with new ones.
One connection holds one subscription, and closing the connection ends it. An
event line can be longer than 262144 bytes by the two fields that the owner
adds, so a client reads lines of up to 524288 bytes.

The stream also tells an adapter when notifications of its packages were lost:

```json
{"event": "dropped", "where": "owner", "session": "…", "count": 1}
```

- `where` is `owner` when the owner dropped them from its memory, and `phone`
  when the companion dropped them before it sent them.
- `session` is the companion session that the lost notifications belonged to.
- `count` is the number lost since the last `dropped` event that this adapter
  received for the same `where` and `session`. It is never a running total.
- The owner holds at most 500 notifications per device in memory, the same
  limit as the companion. When one more arrives, the owner drops the oldest and
  treats it as acknowledged, so its `ack` to the companion moves past it. Each
  adapter that reads that notification's package and has not acknowledged it
  gets a `dropped` event with `where` set to `owner` and `count` 1.
- The companion's `hello` carries `dropped`, the number it dropped so far in its
  session. When that number is higher than in the last `hello` of the same
  session, every adapter of the device that reads notifications gets a `dropped`
  event with `where` set to `phone` and the difference as `count`. The companion
  does not say which packages it dropped, so the owner tells every such adapter.
- An adapter that has no subscription when a loss happens gets the sum per
  `where` and `session` at the start of its next subscription, before the
  notifications that it has not acknowledged.

`status.json` keeps the device's totals under `dropped`. See
[One reconcile run](#one-reconcile-run). The ops on notifications
need `hello` with an adapter whose `requires` has an app with `notifications`,
the [SMS ops](#sms-ops) need one whose `requires` sets `sms`, and the
[call ops](#call-ops) need one whose `requires` sets `calls`.

A lease belongs to one connection, and a connection holds or awaits one lease
at a time. When the connection closes or the timeout passes, the owner ends the
lease and restores `idleScreen`. A crashed adapter cannot keep the phone. A
request that still waits when its connection closes never gets a lease.

An op that needs a lease gets an error without one. After a timeout, the error
says that the lease timed out. A config that no longer registers the adapter
ends its lease and refuses its waiting request. A lower `leaseTimeout` or `cliLeaseTimeout`
applies to every lease that has not started yet. The ops of one lease run one at a time, in the
order of their requests. An op that was running when the lease ended still gets
its result.

### Maintenance ops

An operator looks at a phone and fixes it by hand with `settings`, `dumpsys`,
and `getprop`. A maintenance op does that through the owner, so the operator
needs neither root nor the adb server's socket, and the audit records the
command.

| Op | Arguments | Result |
| --- | --- | --- |
| `device.shell` | `device`: a declared device, optional when the owner declares one device. `argv`: the command, a non-empty list of strings. `stdin`: optional text of at most 16 KiB in UTF-8, which the command reads on its standard input | `status`: the exit status. `stdout`, `stderr`: the output as text |

- Only a CLI peer gets an answer. An adapter gets an error, so no adapter has
  a shell on the phone.
- The op was named `phone.shell` before it joined the other `device.` ops.
  The owner no longer takes that name. Records written before the rename
  keep it, and `audit find` and `audit verify` read them as any other line.
- The command takes the device's [write turn](#the-write-turn), as
  `lease.open` does. It waits while a lease, a reconcile run, or the return
  to `idleScreen` holds the turn, and a lease or a run asked for meanwhile
  waits for the command. On a device whose uiautomator server may still run,
  the owner stops the server first, as a reconcile run does. A command that
  waits gives up its place when its CLI disconnects, and gets an error when
  the owner stops.
- The command takes the turn because it can write anything. Without the turn,
  the write turn model finds two writers on one device: a shell beside a
  lease's tap, beside a reconcile run, and beside the return to `idleScreen`.
  The module `as_today` of `spec/write_turn_test.qnt` keeps those traces. A
  shell waits up to a lease's timeout, which an operator who repairs a phone
  can afford.
- Output that is not UTF-8 is an error, and output longer than a response
  line is an error too. `dumpsys` without a service name is that long.
- Without `device`, the owner runs the command on its only device, and
  the record names that device. With several devices, or none, it refuses
  and its error names the declared devices. The owner picks the device and
  not the CLI, because the owner's config is the one in force, and the CLI
  then needs no config.
- `puppetroid shell [<device>] -- <argv>` sends the op and exits with
  `status`.
- A script goes on standard input. `puppetroid shell < check.sh`, or
  a here-document, runs `sh` on the phone with the script as its input,
  and `puppetroid shell -i -- sh -s arg1 < check.sh` gives the input to
  the command after `--`. Without a command, the CLI sends `argv` `["sh"]`.
  The CLI reads standard input only when it is not a terminal, and an
  empty input is no input. Without a command and without input, it stops
  with a hint instead of waiting. A command after `--` gets standard input
  only with `-i`, so a pipe that never closes, such as the one an agent's
  tool or the loop of `while read` leaves open, does not hold it back.
  Input over 16 KiB, or input that is not UTF-8, stops the CLI before it
  reaches the owner, and the owner refuses such input too.
- The `maintenance` record holds `stdin` as given, like `argv`, because the
  operator typed it. Its `adb` record holds only the command, such as
  `["shell", "sh"]`. The `maintenance` record lists that `adb` record's id,
  so the script is recorded once.
- A secret never goes through `puppetroid shell`. The audit file and the
  journal keep `argv` and `stdin` in clear, and the journal's copy leaves
  the host. A screen unlock that needs a password is planned as a path of
  its own, which reads the password on standard input and records only its
  keyed hash. See the tasks of [the control plan](control-plan.md#tasks).
  Until it lands, a person unlocks the phone by hand.

### A lease of the CLI

An operator drives the screen through the same ops as an adapter. The CLI
opens a lease and calls [the phone ops](#phone-ops) inside it.
[`puppetroid run`](#run) does this for a script.

- `lease.open` from the CLI takes `device`, as `device.shell` does: a
  declared device, or none when the owner declares one device. An adapter's
  lease is on its own device, so an adapter that names one is refused.
- The lease waits for the [write turn](#the-write-turn) in the same queue as
  an adapter's lease, a reconcile run, and a shell command, in the order in
  which they asked. It has no priority.
- It ends as an adapter's lease does: with `lease.close`, with its
  connection, or at its timeout. The owner then stops the server and restores
  `idleScreen`. A reload that drops the user from `operators` ends it too.
- Its `lease` records name the peer `cli:<uid>`, and the record of each op
  inside it names the lease's device.
- `script` is the text of the script that the lease is for, at most 16 KiB in
  UTF-8. A `lease.open` that brings one is written as a `maintenance` record
  that holds the script as given, like the `stdin` of `device.shell`, because
  the operator typed it. A script that types a message therefore puts that
  text into the audit, while the `input.text` record of the same text holds
  only its keyed hash and its length.
- The answer names that record's id in `record`. The caller sends
  `run:<id>` as the `ref` of each op that follows, so one value finds every
  record of a run.
- The owner does not run the script and does not check the ops against it.
  The op records say what happened on the phone.
- The CLI gets no notification op and no SMS op. Those ops read the
  adapter's name, which owns the acknowledgements of the notification feed,
  and its `requires`, which picks the packages. An operator has neither.
  Whether a run may reply to a notification or send an SMS is open in
  [the control plan](control-plan.md#open).

### Device ops for the CLI

`puppetroid observe`, `plan`, and `apply` send these ops, so an operator
checks and fixes drift on a host where the owner runs, and the audit records
who asked.

| Op | Arguments | Result |
| --- | --- | --- |
| `device.observe` | `device`, as in `device.shell`. `packages`: optional names of packages whose runtime permissions to read | The state in the shape of a declaration, as [the CLI](#cli) prints it for `observe` |
| `device.plan` | `device` | `device`. `actions`: each with `action`, `path`, `current`, and `desired`. `findings`: each with `path`, `reason`, `current`, `desired`, and `detail` |
| `device.reconcile` | `device` | `device`. `run`: the id of the run's `start` record in the audit. `findings`: what the run left, in the shape of `device.plan` |

- Only a CLI peer gets an answer, as with `device.shell`. Without `device`,
  the owner picks its only device.
- `device.observe` and `device.plan` only read the phone. They do not take
  the write turn, so they can run during a lease or a run. Their `op` record
  lists their `adb` records, which have no parent.
- `device.reconcile` asks for a run as the schedule does, through the
  device's [write turn](#the-write-turn), and answers when that run ends.
  The turn grants one run at a time, so the requested run and a scheduled one
  never overlap. A request during a run gets the next run, which starts when
  the current one ends. A request during a lease waits until the lease
  ends. Requests that wait for the same run share it, and so does a
  scheduled request that waits beside them.
- The run is recorded like any run: `run` records for its start and end, and
  `adb` records whose parent is the start. It writes `status.json` and
  applies held items, as a run after a reload does. The op's `op` record
  names the run's start in `run`.
- When the owner stops before the run ends, the op answers with an error.

### The rights of the adapters

`access.list` takes no argument and returns `adapters`, an object with one
entry for each adapter that the owner runs with. `puppetroid access` prints it.

| Field of an entry | Content |
| --- | --- |
| `device` | The device that the adapter may use |
| `reads` | The channels that it may read: `calls`, `sms`, and `notifications/<package>` |
| `claims` | The channels that it may act on |
| `screen` | Whether it has the whole screen |
| `grants` | For each macro, `app`, `tap` and `text`, with the IDs as [the adapter's file](#the-adapters-file) writes them |

The owner answers from the config that it runs with. The file on the host can
be newer than that, when the owner refused it at a reload.

### Phone ops

A phone op reads or changes the screen. Each one runs while its caller holds
the write turn, so that no other party moves the screen under it. [The
uiautomator server](#the-uiautomator-server) says when its server runs. The
CLI needs a lease. An adapter whose `requires` sets `screen` either opens a
lease or takes the turn for one op, see [A phone op outside a
lease](#a-phone-op-outside-a-lease). An adapter with grants needs a lease, and
its grant limits each op, see [The screen of a macro](#the-screen-of-a-macro).
The owner turns each op into calls to that server, except `app.start`, which
goes over adb. An adapter never sees those calls, so the server can change
without a new protocol version.

The screen of a phone op is the window in front. The status bar, a keyboard,
and a window of another app are not part of it. A node that is scrolled out of
view is not part of it either.

A selector names a node on the screen. It is a JSON object with at least one
of these fields:

| Field | Matches |
| --- | --- |
| `text`, `desc`, `res_id`, `class`, `package` | A node whose attribute equals the value |
| `within` | A selector. The node must lie under a node that it matches |
| `index` | Which match to take, in document order, from 0 |

A value is a string that is not empty. A field that the table lacks is an
error, because a misspelt field would otherwise widen the match. An `index`
inside `within` takes one of several containers.

`input.tap` and `input.text` write to the one node that their selector names.
A selector that matches no node fails the op with the reason `no_match`. A
selector that matches several nodes and has no `index` fails it with
`ambiguous`, and the result lists the matches as `nodes`. A selector whose one
match has `enabled` false fails it with `disabled`, and the result lists that
node as `nodes`: Android takes a touch on such a node, and the app ignores it.
Nothing is tapped or typed in any of these cases.

| Op | Arguments | Result |
| --- | --- | --- |
| `app.start` | `package`, `url`, or both. `seen`, outside a lease. `then` and `rest`, see below | `outcome`. With `package` alone, starts the app's launcher activity in a cleared task and brings it to the front. With `url`, opens the link with a `VIEW` intent of the category `BROWSABLE`, in the app of `package` when it is given, or else in the app that Android picks. `done` comes when Android reports the activity as started |
| `screen.read` | `within`: a selector, optional. `all`: a boolean, false by default | `nodes`, in document order, `package`, the package of the first node, which is the app of the window it read, or empty without a node, and `version`. With `within`, the nodes under each node that it matches. Without `all`, only the nodes that have a text, a description, or a resource ID |
| `screen.wait` | `selector` and `until`: `present` or `absent`, or `until`: `idle` without a selector. `timeout`: whole seconds, from 0 to the timeout of the lease, or outside a lease to the device's `leaseTimeout` | `met`: a boolean. `nodes`: the matches, when `until` is `present`. `version` |
| `screen.info` | None | `width` and `height` of the display in pixels, `rotation` in quarter turns from the natural orientation, `package`: the package of the window in front, and `version` |
| `screen.toast` | None | `text`: the text of the last toast since the server started, or null, and `version`. See below |
| `screen.scroll` | `container`: a selector of the node that scrolls. `target`: a selector of a node under it. `direction`: `vertical`, the default, or `horizontal` for a container that scrolls sideways. `seen`, outside a lease. `then` and `rest`, see below | `outcome`, and `found` when it is `done`: whether the target is in view at the end. The phone searches the container for the target and scrolls it in that direction, see below. A container that matches no node or several fails the op as a selector of `input.tap` does, and nothing scrolls |
| `input.tap` | `selector`, or `x` and `y`. `long`: a boolean, false by default, for a long press. `seen`, outside a lease. `then` and `rest`, see below | `outcome`. With a selector, the owner waits until the screen is at rest, and the touch goes to the centre of the node. A long press holds for 1 second |
| `input.text` | `selector`, `text`. `seen`, outside a lease. `then` and `rest`, see below | `outcome`. Replaces the content of the field. It does not use the keyboard, so it takes any text |
| `input.key` | `key`: `back`, `home`, or `enter`. `seen`, outside a lease. `then` and `rest`, see below | `outcome` |
| `input.swipe` | `from` and `to`, each a point `{"x", "y"}`, and `ms`: the duration, from 0 to 10000. Or `selector` and `direction`: `left`, `right`, `up` or `down`. `seen`, outside a lease. `then` and `rest`, see below | `outcome`. With a selector, the owner waits until the screen is at rest and resolves the node as `input.tap` does. The finger then moves the way `direction` names through the middle of the node, from a fifth of its width or height inside one edge to a fifth inside the other, in 300 ms |

Each write takes `then`, optional. With `then` `read`, the owner waits after
the write until the screen comes to rest, as `screen.wait` until `idle` does,
for `rest` whole seconds, from 0 to the timeout of the lease, or outside a
lease to the device's `leaseTimeout`. The default is 5, or that limit when it
is lower. It then reads every node, as `screen.read` with `all` does, before
it gives the turn back. The result holds, beside the outcome, `screen`:
`nodes`, `package`, `version`, and `rested`, which says whether the screen
came to rest within `rest`. A screen still changing at the end is read anyway,
because the caller would read it next. `version` is the count after the write,
the one that a `screen.read` right after it returns, so a caller outside a
lease sends it as `seen` with its next write. A failed write reads too:
nothing was written, and the screen shows why. A write whose outcome is
`unknown`, or that was refused with `stale`, reads nothing, except a `stale`
for a [known popup](#known-popups), which reads the screen after the popup
closed. When the wait or the read after the write gets no answer, the op still
answers its outcome, without `screen`, and the next op starts the server anew,
as after `unknown`. A `screen` too large for the response is left out with
`unread` `too_large`, see above. `rest` without `then` is an error.

The wait ends with a quiet second, so five seconds fit a screen that draws for
about four. A web view on a real phone showed all but two of its nodes 4.4
seconds after a tap. A screen that never comes to rest, such as a map that
animates, holds the turn up to five seconds longer for each write, and a caller
that knows it gives a shorter `rest`.

The `url` of `app.start` needs a scheme, and the owner refuses one with a
space or a control character, or of the schemes `file`, `content`,
`intent`, `android-app`, `javascript` and `data`, which reach the phone's
files or name a component. Any other scheme passes, `https` and an app's own
scheme alike, because each app names its own. The url reaches `am start` as
one word, never inside a shell string. The category `BROWSABLE` limits the
link to the activities that accept links from outside their app, as a link
tapped in a chat does.

A node is `{"class", "res_id", "text", "desc", "bounds", "clickable", "long_clickable", "enabled", "checkable", "checked", "selected", "parent"}`.
`bounds` is `[left, top, right, bottom]` in pixels, and covers the part of the
node that is visible. `res_id`, `text`, and `desc` are empty strings when the
node has none. `parent` is the place, from 0, of the nearest node above it in
the same list, or null when the list holds none. A reader rebuilds the tree
of the screen from `parent`, without the nodes the list leaves out, and so
tells which texts lie inside a clickable node. Without `all`, a node's
`parent` is the nearest node above it that has a text, a description or a
resource ID.

While a window opens or closes, `bounds` is not where the node comes to rest.
Android animates the window and reports each node where one frame of that
animation drew it. `app.start` answers `done` before the animation ends. On
the emulator of the `lease` check, the animation took about 0.4 seconds, and a
read during it gave `[38, 169, 282, 206]` for a button that rests at
`[0, 127, 320, 175]`. A touch at a point that an adapter computes from such
bounds can miss the node. A tap by selector waits for the animation.

`screen.read` returns the short form by default because a whole tree is large.
One screen of a messenger held about 100 nodes, and its full dump was over
80000 bytes, while about 30 of its nodes had a text, a description, or a
resource ID.

`screen.info` and `screen.toast` each make one call to the server and do
not dump the window. A toast is not part of the window, so no `screen.read`
shows one, and a toast such as one that says a slot is taken may be all
that answers a tap. The server learns of a toast only from the
accessibility event that Android sends when the toast shows, and keeps the
text of the last one while it runs. A lease keeps the server from its first
phone op to its end. So inside a lease `screen.toast` reads a toast back
after the write of the same lease that showed it. An op outside a lease
starts a server that has seen no toast, and `screen.toast` answers null there
unless a toast shows during that one op. With `serverIdle` above 0 the op may
find a server that an earlier op left running, and then it can read a toast
from the time of that op. It gives the last
toast, not a new one, so a script that wants the toast of one tap reads
before and after it.

`screen.wait` replaces a fixed sleep after a write. The owner asks the server
every half second whether a node matches and answers once, so no event stream
crosses the socket. Each ask is one search on the phone, not a dump. When
`present` holds, the owner reads the screen once for `nodes`. A `timeout` of 0
asks once.

With `until` `idle`, the wait ends when the screen comes to rest: no window,
the status bar and the keyboard included, has changed its content for one
second. `met` says whether that came within `timeout`. A wait gives up once
less than a second of it is left, because so short a time cannot show the
rest, and a `timeout` below one second never sees it. A list that an app
fetches, or a web view, can draw for seconds after `app.start` or a tap
answers, and on a real phone a read right after missed it. See below for how
the owner hears the changes.

A write has one of three outcomes, the same three as a reply:

| Outcome | Meaning |
| --- | --- |
| `done` | The phone took the action. It does not say that the app did what the adapter wanted |
| `failed` | The action did not run. `reason` says why |
| `unknown` | The request for the write, or for the tap on a [known popup](#known-popups) before it, left and no answer came in time, or the phone left before one came. The action may still run on the phone |

| Reason | Meaning |
| --- | --- |
| `no_match` | The selector matched no node |
| `ambiguous` | The selector matched several nodes and had no `index`. `nodes` lists them |
| `disabled` | The one node that the selector matched has `enabled` false. `nodes` lists it |
| `stale` | A write with `seen` met a device on which another write ran since that version, that was unplugged since then, or on which the owner just closed a [known popup](#known-popups). `version` is the current one, and `popup` names the popup the owner closed. With `popup` and `then` `read`, `screen` holds the screen after the popup closed, at that `version` |
| `no_launcher` | Android found no launcher activity in the package of `app.start`, or the phone lacks the package |
| `no_handler` | Android found no activity that opens the `url` of `app.start`, in its `package` when it is given |
| `outside_grant` | In a lease with a grant, another app than the grant's is in front, and the op needs that app there. Nothing was pressed, swiped, or scrolled. `screen.info` and `screen.toast` answer it too, with the outcome `failed` |
| `rejected` | The phone did not take the touch, the key, or the text. A field that cannot be edited rejects a text |
| `error` | The server answered with an error, or `am start` did not report that the activity started. `detail` has its text |

An op has no outcome and answers with an error when nothing that writes was
sent: the connection holds no lease, an argument has the wrong shape, the
server did not start, or the wait or the read of the screen before a write got
no answer.
A read that gets no answer is an error too. After that error, and after
`unknown`, the next op of the lease stops the server and starts a new one, as
[The write turn](#the-write-turn) describes.

The owner never repeats an op. An adapter must not repeat a write whose
outcome is `unknown` before it has read the screen again.

A read matches its selector in the owner, against one dump of the window in
front. A write and a wait let the server search that window. The server's
search and its dump walk the same visible nodes in the same document order,
so a read, a wait, and a write agree on what a selector means. The calls that
follow were chosen for what their answer says:

- A write first asks the server's `objInfoOfAllInstances` for every match.
  One match that is enabled is tapped at the centre of its visible bounds, and
  no match fails with `no_match`. Anything else goes to a dump, where the owner
  resolves the selector as a read does, so `ambiguous` and `disabled` list
  nodes with every field of `screen.read`. The server's answer cannot name
  them: it has no resource ID, and for a selector with `within` its entry for
  each container is the first match under that container. With one match, that
  entry is null when the match lies under a later container, and the dump
  finds it.
- A tap is a touch at that centre. The server's own click by selector answers
  whether an accessibility event followed within half a second, not whether
  the touch was injected, so its answer cannot tell `done` from `failed`.
- Before a tap by selector looks for its node, the owner calls the server's
  `waitForIdle` with a limit of 2 seconds. The call returns when no
  accessibility event has come for half a second. Without it, a tap right
  after `app.start` missed its node in most runs of the `lease` check on a
  busy builder. The dump had the bounds of one frame of the opening
  animation. Android injects a touch only after the window animations have
  ended, so the touch went to a place that the node had left. Android's
  `AccessibilityWindowsPopulator` refreshes the bounds of a moving window
  every 0.45 seconds at the latest, and its source gives the reason: a client
  that waits half a second for idle must not get stale bounds. A tap on a
  screen that was already at rest waits for nothing. A screen that sends
  events all the time never comes to rest, and its tap goes out after the
  2 seconds.
- A wait until `idle` calls the server's `waitForWindowUpdate` for every
  window with a limit of one second, calls it again after each change, and
  stops at the first call that hears none. On the emulator, three rules ran
  five times each against a screen that added a line every 0.3 seconds and
  one that added a line every 0.8 seconds: this quiet second, the
  `waitForIdle` above, and two dumps half a second apart that are equal. On
  the first screen all three returned after its last line. On the second
  only the quiet second did, and the others returned with one, none and
  two of its four lines. The price is that second on a screen at rest,
  where `waitForIdle` returns in about 0.01 seconds. A pause in drawing
  longer than a second still ends the wait early.
- A key goes by its key code, because the server's named keys answer the same
  way as its click.
- A text goes with the selector in the server's own form, because only the
  server can set the text of a field. The owner always names which match it
  means. The server then searches the visible nodes of the window in front in
  document order, the same nodes in the same order as its dump, and finds the
  node that the owner resolved.
- A scroll goes to the server's `scrollTo` with both selectors in the
  server's own form and whether the container scrolls vertically, after the
  owner resolved the container from its dump.
  The server wraps Android's `UiScrollable.scrollIntoView`, which searches on
  the phone and answers once. When the target is in view already, it does
  not scroll. Otherwise it scrolls the container back to its beginning, up to
  30 swipes, and then forward, up to 30 swipes, and checks after each swipe
  whether a visible node under the container matches the target. A target
  more than 30 swipes from the beginning is not found. The rewind cannot be
  turned off, so a target below the current place costs the swipes back to
  the beginning too. A target with an `index` takes that match among the
  nodes in view, not in the whole list. `found` false comes after the
  container stopped moving at its end, or after the 30th swipe. On the
  emulator of the `operators` check each swipe took about 1.24 seconds:
  0.9 seconds for the swipe's 55 steps and 0.3 seconds before the next
  one, so the longest search, 60 swipes, takes about 74 seconds. The owner
  waits 120 seconds for this call, where every other call gets 60, which
  leaves room for an app that takes longer to settle between swipes.
- A wait asks the server's `exist` and names an instance on the last step of
  its selector, as a text does. With an instance the server searches only the
  window in front. Without one, it searches every window for a selector of
  one step. The server's own waits, `waitForExists` and `waitUntilGone`, look
  once a second, a period that Android's `UiObject` and `UiDevice.wait` fix
  and the server does not let a caller change. In the `lease` check they
  answered about a quarter second later than the owner's poll of half a
  second.
- An app starts over adb, not through the server. The owner asks the package
  manager for the launcher activity of the package and starts that activity
  by name with `am start -W`, in a cleared task, so the app shows its first
  screen whatever it showed before. Three things were seen on the emulator of
  the `lease` check. The server's own method to start an app fails when the
  shell runs the server, because Android refuses a start that names the
  package `android` from the uid of the shell. `am start` cannot resolve a
  launcher activity from the package alone. And `am start` exits with 0 when
  it starts nothing, so the owner reads `Status: ok` in its output. The op
  still waits for the server like every phone op, so a lease whose server does
  not start runs no op at all.

The ops leave these things out on purpose: a shell command, a call to the
server by its own method names, and the clipboard. The planned
`screen.capture` will cover a picture of the screen.

### A phone op outside a lease

An agent thinks for seconds between two tool calls. A lease held across that
time would hold every other writer of the device with it, such as a chat
adapter that replies through the screen. So an adapter whose `requires` sets
`screen` may run a phone op without a lease. The owner takes the write turn
for that one op, in the same queue as a lease, starts the uiautomator server,
runs the op, answers, and stops the server before the next party gets the
turn. With the device option `serverIdle`, the owner leaves the server
running for that many seconds instead, and the next op outside a lease, of
any party, uses it and skips the start. See
[the uiautomator server](#the-uiautomator-server).

Each device counts the writes that ran on it. The count moves by one for each
write op of a lease (`app.start`, `screen.scroll` and the `input.*` ops), each reconcile run,
each `device.shell`, each `notifications.act`, each return to `idleScreen` after a lease, each
[known popup](#known-popups) that the owner closes, each write with
`seen`, and each time the phone goes away. A read moves nothing. A phone that
is unplugged may be touched or rebooted before it comes back, so a `seen`
from before the unplug is `stale` even when the write waited for the turn
the whole time and runs ahead of the reconcile run that the reconnect asks
for. `screen.read`, `screen.wait`, `screen.info` and `screen.toast` return
the count as `version`. The owner takes it while the op holds the turn and
before the op reads the phone, so a `version` is never newer than the screen
it names. The count
starts at a random number each time the owner starts, so a version from an
earlier owner does not match. The count is the owner's: a change that the
phone makes on its own, such as a dialog or a popup that closes, does not
move it. A selector, which the owner resolves at the time of the op, covers
that case. A point does not, so the MCP adapter offers no tap by point.

A read outside a lease needs nothing more. A write outside a lease carries
`seen`, the version of the screen that the caller acted on. When the turn
comes, the owner compares `seen` with the count, and again after it started
a server for the op. When they differ, it runs
nothing and answers `failed` with the reason `stale` and the current
`version`. Otherwise it runs the op, which moves the count, so the caller's
next write needs a new read. Only an adapter with `screen` may send `seen`,
and only outside a lease; the CLI gets
`seen is for an adapter with the screen`, and a write with `seen` inside a
lease gets `an op inside a lease takes no seen`. A write with neither a lease
nor `seen` gets `this op needs lease.open first`, as before. The record of
the op keeps `seen` as given.

### An action in the write turn

An action of a notification can open an app, so it writes the screen like a
tap. `notifications.act` therefore waits for the write turn, holds it until
the companion answers, for at most 30 seconds, and moves the count of writes
before it sends the action. A write with `seen` that waited beside it is
`stale`. Before the action the owner stops a server that may still run an
abandoned call. A warm server runs no call, so it stays.

- During another party's lease the action waits until that lease ends and the
  parties that asked before it are done, which can take as long as the
  longest lease of the device. An adapter that must handle events meanwhile
  awaits the answer in a task of its own. The owner holds back nothing else:
  the events, `notifications.ack` and `notifications.reply` go on, on the
  same connection too.
- An action of the adapter that holds the lease runs as one op of that lease,
  whichever of its connections asks. Otherwise an adapter that awaits the
  action before it closes its lease would wait for its own lease to time out.
- When the link is down or up under another `session`, or the `key` is gone,
  the op answers `not_connected`, `session_ended`, or `unknown_key` at once. The owner checks again when the
  turn comes. When the phone leaves in between, it may answer an error, and
  sent nothing.
- An action that waits gives up its place when its connection closes, and
  gets an error when the owner stops.

An action whose outcome is `unknown` may still run after the turn went on.
The owner cannot stop the companion as it stops the server. The companion
runs an action as soon as it reads the request, so only a link that breaks at
that moment leaves one behind.

Without the turn, an agent's read could return the nodes from before the action
with the count from after it, and a write with `seen` would pass while the action
runs. That is why a chat adapter's action waits even behind an agent's lease.

`notifications.reply` still takes no turn, because a reply action is meant to
work without the app's screen. An app whose reply action opens a screen
anyway writes beside the turn, and the count does not move.

### Known popups

Some apps show a dialog of their own on a screen that a script or an agent
expects, such as a notice with a button that closes it. A device declares
these under `apps.<pkg>.popups.<name>`, each with a `when` and a `tap`.

Before each write of a lease, and each write with `seen`, the owner asks the
server's `exist` for the `when` of each rule of the device, searched in the
rule's package in the window in front. At the first match it taps the rule's
`tap` the way `input.tap` taps a selector, waits until the popup is gone,
waits for idle with the 2 seconds of a tap, and asks again with the rules
left, so each rule closes at most once before one write. Each tap moves the
count and writes a `popup` record with the rule's name. Then the write runs
and finds its node on the screen that the popup covered. A write with `seen`
does not run: the count moved, so the owner answers `stale` with the rule's
name in `popup`, and the caller reads the screen again. With `then` `read`,
the owner rests and reads in the same turn after the popup closed, as after
a write, and the `stale` holds that `screen` at its `version`, so the caller
acts on it without another read. When that read gets no answer, the `stale`
comes without `screen`.

The popup is gone when `exist` answers false for its `when` twice in a row.
The wait for idle cannot tell this. It returns once half a second has passed
since the last accessibility event, and the tap goes out on a screen that
was already at rest, so it returns at once when the app has not handled the
touch yet. One false is not enough either. The server reads the window node
by node, and a window that closes in the middle of that lacks the `when`
while it is still the window in front. A later read of a closed window gets
no root, and the server then waits for the next window. The owner stops
asking at the first answer after 5 seconds that still shows the popup, and
asks every 0.1 seconds until then. A popup that stays costs a write those 5
seconds, and more on a screen that never comes to rest, where the server is
slow to answer. The write then runs on the screen as it is and answers what it
finds, such as `no_match`. The `popup` record is written after the tap and
before this wait, so it stands also when the wait fails.

A tap on the popup that gets no answer may still run on the phone, so the
owner treats it like any write without an answer: it sends the server
nothing more, and stops it before the next write or read of the device.
The caller's write does not run. In a lease its outcome is `unknown`, since
a write left for the phone and may still run there, so the holder reads the
screen before it tries again. With `seen` the answer is the same `stale`
with the rule's name in `popup`, and without `screen` even with `then`.

A device without rules asks the phone nothing more. Reads close nothing,
and a person who uses the phone is never in a lease, so a rule acts only
for a lease or a `screen` adapter. The server's watchers, which click on the
phone when a lookup of its own fails, stay unused: the owner's writes never
fail a lookup on the server, and the watchers' clicks would happen outside
the turn, the audit and the count.

### The screen of a macro

An adapter with [`grants`](#adapter-options) drives the screen in macros, and
each lease that it opens belongs to one. `lease.open` names the macro in
`grant`, and the lease keeps that grant until it ends. The owner refuses a
lease without `grant` to such an adapter, and a `grant` to the CLI and to an
adapter with the whole screen. An adapter with grants runs no phone op outside
a lease and sends no `seen`.

| Op | What the grant allows |
| --- | --- |
| `app.start` | `package` with the grant's app, and no `url`, because a link can open any app |
| `input.tap` | A selector whose innermost step has a `res_id` in `tap`. No point and no long press |
| `input.text` | A selector whose innermost step has a `res_id` in `text` |
| `input.key` | `home`, and `back` while the app is in front. No `enter`, because an app can send on it |
| `input.swipe`, `screen.scroll` | By selector only, while the app is in front |
| `screen.read`, `screen.wait` | The nodes of the app, whichever app is in front. A wait until `idle` hears every window and names none |
| `screen.info`, `screen.toast` | While the app is in front |
| `lease.close` | Always, unless a reload took the adapter's last grant. See below |

Each write may carry `then` and `rest`, and the `screen` that it returns holds
the nodes of the app only.

The owner checks a macro in two places, and only the second one asks the
phone.

**The gate** decides from the request alone. `GRANTED` in
[`access.py`](../src/puppetroid/adapter/access.py) lists the arguments of each
op that a grant allows, with a rule for each. An op that it does not list, an
argument that it does not list, and a value that breaks its rule are refused
with `adapter '<name>' has no grant for <op>`, and nothing reaches the phone.
An op or an argument that is new in the contract is therefore refused until
somebody writes its rule. A unit test fails until a new op has an entry in
`GRANTED` and the test's own tables name a new argument.

The gate parses a selector with the parser of the phone ops and compares the
`res_id` of its innermost step, the one that names the node. The IDs of the
steps in `within` name nodes around it and grant nothing. The comparison is
equality of the whole `<app>:id/<name>`, so a pattern, a short ID, and an ID
of another package match nothing. A step that names another `package` is
refused.

**`Confined`** in [`phone.py`](../src/puppetroid/phone.py) carries every call
of such a lease to the uiautomator server, and checks what only the live
screen shows:

- It adds the app's package to each step of each selector that it sends. A
  node of another app that has the same ID is no match, and a wait cannot ask
  whether another app shows a text.
- It drops the nodes of other packages from each dump. The candidates of
  `ambiguous`, the node of `disabled`, and the `screen` after a write come
  from the same dump, so they show the app's nodes only. `parent` counts in
  the list that is left.
- For an op that needs the app in front, it asks the server for the package
  of the window in front before each call of the op, so the last such question
  comes right before the touch or the key. `screen.info` checks the package in
  its own answer. When another app is there, the op ends with
  `outside_grant`.
- It replaces the text of a server error, and a failed write has no `detail`,
  because the owner cannot tell whether such a text names another app.

The owner still taps the [known popups](#known-popups) of the device before a
write of a macro. The operator declared them. The adapter does not learn of
the popup, because only a `stale` names one, and a macro sends no `seen`.

These gaps remain between the check and the phone:

- The question for the window in front and the act after it are two calls. An
  app that comes to the front between them gets the key or the swipe. On the
  emulator of the `lease` check the question took 9 ms.
- `scrollTo` runs on the phone for up to 60 swipes after one question. Before
  each swipe it looks for the container again, with the app's package, in the
  window in front.
- A tap goes to a point. A keyboard, a floating window, or another view of
  the app that covers the node takes the touch.
- The server keeps the text of the last toast and not its app. A toast that
  another app showed during the lease is read like one of the grant's app.

A grant does not stop these at all:

- **The wrong row.** Two rows of a chat list have the same `res_id`, and the
  owner cannot tell whether a tap picks the right chat. The adapter checks that
  before it sends.
- **A button that shares its `res_id` with another.** Before an ID enters the
  adapter's file, a person looks at where the app uses it.
- **What a swipe does.** A swipe may start on any node of the app, and an app
  can answer, archive or confirm on a swipe.
- **A line break in a text.** An app may send when its field gets one, as it
  does on `enter`.
- **What the app shows.** Within its app, the adapter reads every screen that
  it can reach.

The gate compares the grant that the lease holds with the one in the config at
each request. After a reload that changed or removed the grant, each op of the
open lease is refused except `lease.close`, and the adapter opens a new one.
When the reload took the adapter's last grant and gave it no `screen`, the
owner refuses `lease.close` too, and the lease ends when its connection closes
or at its timeout. When it gave the adapter `screen`, the open lease goes on,
limited to the app of its old grant.

### Media of a message

A messenger was seen to put a picture into its notification as a content URI
on the `MessagingStyle` message, with the MIME type `image/` and nothing after
the slash. The message's text was a fixed phrase, so the picture itself has to
reach the adapter. An emoticon came with a URI of the same provider. Three
facts shape how the file reaches the adapter:

- Android lets only a notification listener read such a URI. `adb shell
  content read` was refused on the phone, and
  [the trust boundary](boundary.md) allows no second path, so the owner never
  reads the phone's storage through adb in place of the companion.
- The access ends with the notification. `NotificationManagerService` of
  Android 14 grants a listener the URIs of a notification before it tells the
  listener of the post, and destroys the grant right after it told the
  listeners of the removal. Read from the source, not checked on a phone.
- The messenger removes its notification as soon as a reply or a mark-read
  goes out.

So the companion reads the file when the notification arrives, and sends the
bytes to the owner ahead of the `posted` line. The owner holds the bytes
before any adapter hears of the notification, and so before an adapter can
make the app remove it. The bytes are never part of the `posted` event, which
stays small.

Each entry of `messages` has a `media` field. It is null when the message
carries no URI, and otherwise one of these two objects:

```json
{"state": "ready", "id": "m7", "uri": "content://…", "mime": "image/jpeg", "size": 48213, "sha256": "…"}
```

```json
{"state": "failed", "uri": "content://…", "mime": "image/", "reason": "unreadable", "detail": "SecurityException"}
```

| Field | Content |
| --- | --- |
| `state` | `ready` when the owner holds the bytes, and `failed` when it does not |
| `id` | The name of the file within its session, which `notifications.media` takes |
| `uri` | The URI as the notification gave it, or null when it is longer than 1024 characters |
| `mime` | The MIME type as the notification gave it, or null. The owner completes a type that has no subtype, which is null or ends in `/` or `/*`, from the first bytes of a ready file when they are those of a JPEG, a PNG, a GIF, or a WebP of the same main type. Every other type passes as given. The owner uses the bytes because it holds them, and a resolver would only repeat what the app says |
| `size`, `sha256` | The number of bytes and their SHA-256 in hex, as the companion read them. The owner keeps a file only when the bytes that arrived match both |
| `reason` | Why there are no bytes. See the next table |
| `detail` | With `unreadable`, the companion's text: the class of the exception such as `SecurityException` or `FileNotFoundException`, `timeout`, or `not a content URI` |

| `reason` | Who decided | What happened |
| --- | --- | --- |
| `unreadable` | The companion | The resolver refused the URI, the read broke, or the URI has another scheme than `content`. Also when the files of one notification were not all read within 10 seconds, for each file that was not |
| `too_large` | The companion, or the owner | The file is larger than `media.maxFileBytes`. The companion stops reading at the limit and sends nothing |
| `dropped` | The companion, or the owner | The file was read, and it was the oldest when the kept files passed `media.maxTotalBytes` |
| `lost` | The owner | The bytes did not arrive whole. A piece was missing, or the size or the hash differed |
| `expired` | The owner | The owner kept the file for longer than `media.maxAge` |

A file that fails never drops its event or holds it back for longer than the
10 seconds, and no reason is worth another try. An entry is true at the time
its event is sent. When the owner drops a file of a notification that it still
holds, it changes the entry, so an adapter that subscribes later reads
`failed`. It sends no event for that. An adapter that already has the event
learns of it when `notifications.media` is refused.

An adapter reads a ready file with `notifications.media`, in the table of
[The socket](#the-socket). The op keeps nothing between two calls, so an
adapter may ask for a piece again. A response with 180000 bytes is a line of
about 240000 bytes. `Connection.media` of `puppetroid.adapter` reads every
piece and raises `Mismatch` unless the size and the hash match the entry.

The owner serves an adapter the files of its own packages only, and only until
that adapter acknowledges the notification. `notifications.ack` says that the
adapter stored what it needs, so an adapter reads a file before it
acknowledges its event.

The bytes are kept in two places:

| Where | How | Until |
| --- | --- | --- |
| The phone | A file in the companion's cache directory | The owner's `ack` covers the notification, the notification is dropped as the oldest of 500, or the file is dropped as the oldest past `media.maxTotalBytes`. A new process of the companion deletes what an earlier one left when it reads its first file |
| The owner | In memory, with the notification. Never on disk | This notification and each older one of the session, of any package, was acknowledged by every adapter that reads its package, the notification is dropped as the oldest of 500, the file is the oldest past `media.maxTotalBytes`, or it is older than `media.maxAge` when the owner next looks: when a notification arrives, an adapter subscribes or reads a file, or the limits change |

An adapter that connects later gets the event with its file for as long as
both rows hold. The total counts the files of one device. The companion
applies it to the files of its session, and the owner to those of every
session of the device that it still holds. The companion keeps its copy until
the `ack`, so a link that breaks midway, or an owner that restarts, gets the
file whole again with its notification. The owner throws away the pieces of a
link that broke.

The owner tells the companion the device's `media.maxFileBytes` and
`media.maxTotalBytes` with `limits`, after each `hello` and after a reload that
changes them. Until its first `limits` a companion uses the defaults.

On one host and one Android 14 phone, 10 MiB in base64 crossed a unix socket
in about 0.2 seconds and USB in about 0.4 seconds. The encoding is not the
limit, so the design has no binary framing and no compression. In the flake
check `notifications`, 1 MiB took 0.33 to 0.34 seconds in three runs, from the
post on the emulator to the last byte at the test adapter. A file of 4096
bytes took 0.27 to 0.28 seconds on the same path in two of those runs, so the
megabyte costs about 0.06 seconds. The rest is what every notification costs
there, most of it the time that Android holds a notification for its
assistant. The check fails above 5 seconds, the time after which the owner
opens a new link, so a transfer that only ends on a second link fails it.

These things are not covered:

- A notification that its app removes right after posting it never reaches a
  listener, so no file of it is read. Android holds a notification for its
  assistant before listeners get it, and a removal in that time ends it there.
  On the Android 14 emulator none of ten such notifications arrived.
- The same messenger gave no URI for a message with several pictures and for
  a video, only a phrase, and downloaded nothing. Their entries have a null
  `media`.
- An app that lists every unread message in one notification names the same
  picture again in each later notification of the chat. The companion reads it
  again under a new `id`. An adapter that keeps the `sha256` need not read it
  again.
- The companion reads the files of every app's notifications, as it sends
  their texts, and the owner drops those of a package that no adapter reads.
- A picture on the notification itself, such as the one of a big picture
  style, is a bitmap and not a URI. The companion does not send it.

### SMS ops

A message that reaches an adapter only through its notification is lost when
the phone removes the notification first, or never shows it. The phone's SMS
store keeps every SMS and MMS that the phone received or sent, so the SMS ops
read that store through [the companion](#the-companion) and send through
Android's SMS manager. They need no lease, because they do not touch the
screen. They need `hello` with an adapter whose `requires` sets `sms`. Any
other adapter gets the error `adapter '<name>' requires no sms` from each of
them, the same kind of refusal that the ops on notifications give. Several
adapters may read the store, but only the adapter that claims `sms` may call
`sms.send`. Another one gets `adapter '<name>' holds no claim sms`, and
nothing is sent.

| Op | Arguments | Result |
| --- | --- | --- |
| `sms.read` | `after`: `{"sms": id, "mms": id}`, the last row of each table that the adapter holds, 0 for none. `limit`: from 1 to 1000, which is also the default | `rows`, oldest first. An error when the link is down or closes before the answer, with the `reason` `not_connected`. An error without a `reason` when the companion gave no answer within 30 seconds, or when it could not read, such as `SecurityException` without `READ_SMS` |
| `sms.media` | `part`: the `part` of an entry in a row's `media`. `offset`: the byte to start at, from 0 to the part's size | `data`: at most 180000 bytes from `offset`, in base64. `last`: true when they end the part. An error when the phone gave no bytes, see below |
| `sms.subscribe` | None | `{}`, followed by a `row` event each time the companion sees a new row, and one for each table that has a row each time the link comes up |
| `sms.send` | `address`, `text`. Neither is empty | `outcome`, see below |

A row is one SMS or one MMS:

```json
{"table": "sms", "id": 7, "thread_id": 2, "address": "…", "date": 1000, "type": "inbox", "body": "…", "media": []}
```

| Field | Content |
| --- | --- |
| `table` | `sms` or `mms`. Each table of the store numbers its rows on its own |
| `id` | The row's `_id` in its table |
| `thread_id` | The conversation that Android files the row under. The SMS and MMS of one conversation share it |
| `address` | The other party: the sender of a received row, the recipient of a sent SMS, and the first recipient of a sent MMS. Null when the store has none |
| `date` | Milliseconds since the epoch. The store keeps the date of an MMS in seconds, and the companion multiplies it |
| `type` | `inbox` or `sent` |
| `body` | The text. For an MMS, its `text/plain` parts joined by line breaks, or null when it has none. A text past 30000 characters is cut there, so that one row always fits on a line of the link |
| `media` | For an MMS, its parts other than `text/plain` and SMIL, each `{"part", "mime", "name"}`: the part's `_id`, its content type, and its file name or null. Empty for an SMS |

The companion reads each table in the order of its ids and merges the two by
date. The rows of one read are therefore the first rows of each table after
its id, and the last `id` of each table among them is where the next read
starts. A read returns fewer rows than `limit` when more would not fit on one
line of the link, so an adapter reads again until a read returns none.

Android writes an MMS in steps. `PduPersister` of Android 14 and of the AOSP
app Messaging inserts the row, then moves the parts to it in one update, then
inserts the addresses. The provider tells an observer of the row only. A read
between two steps would return the MMS without its sender or its parts, and the
adapter's cursor would then pass it for good. So a read returns an MMS once it
has its address and a part other than SMIL. Before that it leaves out this row
and every later MMS, and no SMS. The companion looks at the row again every 250
milliseconds and sends `row` once the MMS is whole. An MMS may truly have no
sender or no part, so after 30 seconds the companion gives up: a read then
returns this row and each MMS that was in the store when the wait began as they
are. The companion logs the wait with the row's id. An app that writes the
address before the last part would still get its MMS read too early. None of the
writers whose source was read does that: the two above, Android's backup agent,
and the import of Fossify Messages.

A read returns rows of the types inbox and sent only. A draft, a row in the
outbox or queued to leave, a failed row, and an MMS that the phone has not
downloaded are left out. Android writes an SMS that `sms.send` sent only after
the radio's result, as sent. The phone's own SMS app writes a message that a
person sends on the phone to the outbox first and marks it sent afterwards. A
reader that a later row moved past its id by then never reads it.

`sms.media` returns the bytes of a part that `media` names, in the form of
`notifications.media`. The phone's SMS store keeps the part, so the companion
opens it for each piece and holds no copy, and the owner passes the piece on.
Nothing is held between two calls. A read that a closed link ended therefore
goes on from its `offset` on the next link. The op needs no claim, because it
changes nothing on the phone. A refused read has one of these as its `reason`:

| `reason` | What happened |
| --- | --- |
| `not_connected` | The link is down, or it closed before the answer |
| `gone` | The store has no such part, or the part belongs to a row that `sms.read` leaves out, such as a draft |
| `too_large` | The part is larger than `media.maxFileBytes`. The companion reads none of it |
| `unreadable` | Android refused the part or the read broke. The error names the class of the exception, such as `SecurityException` without `READ_SMS` |
| `lost` | The bytes did not arrive whole |

An error without a `reason` means that the companion did not answer within 30
seconds.

Android lets the companion read a part, though it is not the default SMS app.
The provider of the SMS store asks for `READ_SMS` alone to open one. It gives
an app that is not the default one a view of the rows without drafts, but it
opens the part of any row, so the companion checks the row by itself. Both are
read from the source of Android 14. In the VM the companion read a part whole
while another app was the default SMS app.

`sms.subscribe` sends an event when the newest row of a table changes:

```json
{"event": "row", "table": "sms", "id": 8}
```

The companion watches `content://sms`, `content://mms`, and `content://mms-sms`
with a content observer, because Android announces an MMS that was sent only on
the last one. It checks both tables on each change, and again a second after
Android's `SMS_RECEIVED` broadcast. Each time the highest id of a table rises, it
sends that id. It also sends the highest id of
each table when a link comes up, because a row may have come while no link was
up, or on a link that was already dead. It sends the highest id of the MMS table
again when an MMS that a read left out can be read. So an event may name a row
that the adapter holds. The event carries no content,
and the adapter reads from its own ids with `sms.read`. An event is not kept,
so an adapter subscribes first and then reads what it missed. One connection
holds one SMS subscription, beside its notification subscription.

`sms.send` has one of three outcomes, as a reply does:

| Outcome | Meaning |
| --- | --- |
| `executed` | The radio accepted every part of the SMS, or the carrier's MMS server (MMSC) accepted the MMS. A text that leaves as a multipart SMS waits for its last part. It does not say that the message arrived |
| `failed` | `reason` is `no_service`, `radio_off`, `null_pdu`, or `generic_failure` when the radio refused a part or Android refused the send, and the owner's `not_connected` when no link was up. A failure from the companion has `detail`: `result <code>` with the radio's result code, or the class of the exception that Android raised. Every code other than the three named ones, and every exception, is `generic_failure`. For the codes of an MMS, see below |
| `unknown` | The link broke, or 180 seconds passed, before the result, or Android could not tell whether the MMSC took the MMS. The message may still leave |

The owner never repeats a send. An adapter must not repeat one whose outcome is
`unknown`, or a person may get the same text twice.

A long text leaves as a multipart SMS or as one MMS, as the phone's carrier
asks. The companion reads `SmsManager.getCarrierConfigValues()` for each send
and follows the rule of the AOSP app Messaging, in its `MessageTextStats`. With
`enabledMMS`, a text leaves as an MMS when one of these is true:

- It needs more segments than `smsToMmsTextThreshold`. If the value is not
  above 0, the number of segments does not matter. A carrier that sets both
  `enableMultipartSMS` and `sendMultipartSmsAsSeparateMessages` to false takes
  one segment at most.
- It is longer than `smsToMmsTextLengthThreshold`, if that value is above 0.
  The length counts the code units of the whole text: septets when the GSM
  alphabet holds the text, and otherwise UTF-16 units. For UTF-16 units half of
  the value applies, so with 80 a Korean text of 41 characters is an MMS.
  Messaging does not halve the value for a text of three segments or more, and
  the companion follows it there too.

The companion logs the values and the choice under the tag `puppetroid`. The
MMS has one text part in UTF-8, no subject, and no SMIL. A send that fails as an
MMS is not repeated as an SMS.

An app that is not the default SMS app may send an MMS. `MmsServiceBroker` of
Android 14 asks for the permission `SEND_SMS` and its app op, which the
companion has for SMS. Android's `MmsService` then reads the message from a
provider of the companion, brings up the carrier's MMS network, and posts the
message. The outcome of an MMS follows its result:

| Result | Outcome |
| --- | --- |
| `RESULT_OK` with the response status Ok from the MMSC | `executed` |
| `RESULT_OK` with another response status | `failed`, `generic_failure`, and `response status <status>` as `detail` |
| `RESULT_OK` without a response status | `unknown` |
| `MMS_ERROR_NO_DATA_NETWORK`, `MMS_ERROR_DATA_DISABLED` | `failed`, `no_service`, and `result <code>` as `detail` |
| `MMS_ERROR_INVALID_APN`, `MMS_ERROR_IO_ERROR`, `MMS_ERROR_CONFIGURATION_ERROR`, `MMS_ERROR_INVALID_SUBSCRIPTION_ID`, `MMS_ERROR_INACTIVE_SUBSCRIPTION`, `RESULT_NO_DEFAULT_SMS_APP` | `failed`, `generic_failure`, and `result <code>` as `detail` |
| Any other code, such as `MMS_ERROR_HTTP_FAILURE` or `MMS_ERROR_UNABLE_CONNECT_MMS` | `unknown` |

Those two codes are `unknown` because `MmsService` posts the same message up to
three times when a request breaks. The MMSC may have taken the first one before
its answer was lost, and a later try may then find no network. The three
requests carry one transaction ID, by which the MMSC can tell that they are one
message.

`MmsService` gives the connection and the answer 60 seconds each by default,
after the network is up, so the owner waits 180 seconds for a result. The
service itself waits up to 30 minutes for the network. An MMS that was sent
without coverage is therefore `unknown` after 180 seconds, and leaves when
coverage returns within that time. In the emulator, an MMS sent in airplane mode
left as soon as the mode ended. Android offers no call that takes it back. A
send that waits for its result holds back the later sends of the same outbox.

`MmsService` writes the MMS to the store after the result, because the companion
is not the default SMS app. It files it as sent first and moves a refused one to
the failed messages after that. So a read holds back the row of an MMS whose
result the companion does not have yet, as it does with one that Android still
writes, and a refused MMS never reads as sent.

`puppetroid.adapter.sms` wraps the four ops for an adapter in Python. `read`
returns a `Batch` of typed `Row`s with the `Cursor` past them, the pair of ids
to store with the rows. `media` reads every piece of a part and returns its
bytes. `follow` subscribes, reads from a cursor, and reads again
after each `row` event, so it yields every row once in the order of the reads.
A read that is refused with `not_connected` waits for the `row` event
of the next link and starts from the same cursor, and any other refusal is
raised. `next_rows` is one such step, for an adapter that keeps the cursor in
its own store. Both take the events of the connection, so it subscribes to
nothing else. `send` returns `Executed`, `Failed`, or `Unknown`.
The module imports nothing of a chat, so an adapter that only reads a
verification code uses it alone.

In the companion check on the Android 14 emulator, whose carrier values turn MMS
off, a text of 200 Korean characters left in parts and came back `executed`, and
its row reached the store as sent. With invented carrier values and a test
server as the MMSC, texts on both sides of each threshold left as the rule says,
and Android's own parser read the MMS back as one sent message with the whole
text. On one real phone, a long text left as one MMS. Only that phone was
tried, and another vendor's `MmsService` may give other codes or keep no row.

An SMS in airplane mode, and one while the emulator's modem reported no voice
and data registration, both came back `generic_failure`
with `SecurityException`: Android raised the exception before the radio
could refuse, so the emulator never gave `no_service` or `radio_off`. On a
real phone these codes are not checked yet. In the check `sms`, an SMS sent
to the emulator reached the test adapter through the store 1.1 seconds after
the console sent it. RCS messages never reach the SMS store, see
[the trust boundary](boundary.md).

### Call ops

An adapter sees the phone's calls, answers one, and ends one through
[the companion](#the-companion), which holds Android's default dialer role
while the device declares `calls`. They need no lease and take no write turn, because a call does not touch the screen, so a
lease or a reconcile run goes on beside a call. They need `hello` with an
adapter whose `requires` sets `calls`. Any other adapter gets the error
`adapter '<name>' requires no calls` from each of them. Several adapters may
follow the calls, but only the adapter that claims `calls` may call
`call.answer`, `call.end`, and `call.audio`. Another one gets
`adapter '<name>' holds no claim calls`, and the call does not change. No op
places a call.

| Op | Arguments | Result |
| --- | --- | --- |
| `call.subscribe` | None | `{}`, followed by an event each time a call rings, becomes active, or ends. The calls that are on when the adapter subscribes come first, each as its current state |
| `call.answer` | `call`: the ID from a `ringing` event | `outcome`, see below. The adapter then holds the call |
| `call.end` | `call`, and `held`, a boolean that is false when absent | `outcome`. On a ringing call that nobody answered it declines the call. On a call that an adapter answered it hangs up. The call of a person goes on. With `held` it declines nothing |
| `call.audio` | `call` | `outcome`: `executed`, or `failed` with a reason. After `executed` the connection carries frames, see [The audio of a call](#the-audio-of-a-call) |

The events:

```json
{"event": "ringing", "call": "c7", "number": "5550100"}
{"event": "active", "call": "c7"}
{"event": "ended", "call": "c7", "why": "adapter"}
```

| Field | Content |
| --- | --- |
| `call` | An ID that the companion gives the call when Android hands it over. It holds no number, and a later call never has it again |
| `number` | The other party's number as Android shows it, or null when the call has none, such as a withheld number |
| `why` | Who ended the call. `adapter` after `call.end`, `remote` when the other party hung up or gave up ringing, `link` when an answered call ended because the link between the companion and the owner was down for the grace time, `audio_link` when the owner ended a call that [had lost its audio](#the-audio-of-a-call), `unattended` when the owner ended a call that [no adapter had the audio of](#the-audio-of-a-call), and `other` for any other end, such as a person at the phone or a call that a new link no longer lists |

Every adapter of the device that requires `calls` gets the events. No event tells
of a call that a person dials on the phone, or of a call in an app such as a
messenger, and `call.answer`, `call.end` and `call.audio` know neither. A call that
goes on hold and comes off it stays `active` for the adapters. One
connection holds one call subscription, beside its other subscriptions. An
event is not kept, so an adapter that subscribes late learns of a call that
is on from the first events of its subscription and of nothing that ended
before.

`call.answer` and `call.end` have the outcomes of a reply: `executed` when
Android took the request, `failed` with a `reason`, and `unknown` when the
link broke, or 30 seconds passed, before the companion's result. `executed`
does not say that the call is active or ended. The adapter waits for the
event.

With `audioLink`, the owner reserves one ringing call and sends the answer once the
helper has reported `idle` or `carrying`. The link is up between calls, so that is
usually at once. When the link is down, the owner waits up to 10 seconds for it, and
the phone keeps ringing.
A second answer gets `busy`, even for the same call. If the adapter disconnects
before the owner sends the answer, the owner withdraws it. A `call.end` for the
reserved call also withdraws the answer. With `held`, the end gets `not_holder`
and the call keeps ringing. Without `held`, the owner asks the phone to decline it.
[The wait for the link](audio-link.md#an-adapter-answers) lists the outcomes.
Without `audioLink`, the owner sends the answer at once.

An adapter holds a call once its `call.answer` was not refused. A person may
pick up on the phone while the answer is on its way. The companion then refuses
it, the call has no holder, and the owner carries none of its audio. The answer
goes on when the adapter that asked closes its connection, so the owner learns
of a call that the phone took for an adapter that died.

After `unknown` the adapter holds the call, because the phone may have taken the
answer. When the link broke, the owner carries no audio of the call until the
next link says who answered it. If a person did, the adapter does not hold the
call any more, and `call.audio` answers `not_holder`. A companion that stays
silent for 30 seconds on a link that is up counts as one that took the answer.

`call.end` ends no call that a person answered on the phone. An adapter that takes
a call for its own sends `held`, so that it does not decline one whose answer
never reached the phone. The op waits for an answer of the same call that is on
its way. When the link broke before the answer's result, it gets `not_connected`
until the next link says who answered.

A person may also pick up while an `end` that means to decline is on its way. The
owner says in its request that it declines, and the companion does nothing when
the call does not ring any more or has an answer of the owner. The adapter gets
`not_holder`.

| `reason` | Who decided | What happened |
| --- | --- | --- |
| `not_connected` | The owner | No link to the companion was up, or the link that is up has not said yet who answered the call |
| `unknown_call` | The owner | The owner knows no call of that ID that rang for the adapters, or the call ended. A repeated `call.end` gets this, so it ends nothing else |
| `not_ringing` | The owner | `call.answer` named a call that is already active |
| `not_holder` | The owner | `call.end` named a call that a person answered, or with `held` one that rings and that nobody answered. No call ends |
| `busy` | The owner | `call.answer` named a call while the device has another call that does not only ring, or while another answer is on its way. A call that a person dials, one on hold, and one of an app count. The owner sends nothing |
| `no_audio_link` | The owner | The helper stayed absent, the two ends do not report a matching bond, or the link took too long |
| `rejected` | The owner | A `call.end` withdrew the answer before the owner sent it. The `detail` is `withdrawn` |
| `rejected` | The companion | The companion got the request and did not act. `detail` holds its text, such as `unknown call` or `not ringing` |

A call ends whatever happens to the owner. The companion ends a call that an
adapter answered once its link to the owner has been down for 30 seconds,
`call_grace` in
[`contract/internal/companion.json`](../contract/internal/companion.json). A link that
comes back within that time keeps the call. The companion asks Android again
every 30 seconds while such a call is still on. A call that ended while the link
was down reaches the owner when the next link comes up, with its `why`. The
companion keeps up to 16 such ends. When a new link lists the calls that are
on, the owner ends each call that it knew and that the list leaves out, with
`why` set to `other`. The list also says of each call whether the phone took an
answer of the owner for it, in `answered`.

`puppetroid.adapter.calls` wraps the call ops for an adapter in Python.
`event` returns a `Ringing`, an `Active`, or an `Ended`, and `answer` and
`end` return `Executed`, `Failed`, or `Unknown`. `events` subscribes and
yields the events. `audio` opens the audio of a call, see
[The audio of a call](#the-audio-of-a-call). The module knows nothing of a
model.

In the check `calls` on the Android 14 emulator, a call that the
emulator's console placed reached the adapter as `ringing` 0.187 seconds
later, and a call became `active` 0.145 seconds after the adapter sent
`call.answer`, each the median of 5 calls. With Do Not Disturb at `none`, a
call still reached the adapter. While a call rang and while it was active,
the taps of another adapter's lease reached the app under the lease. A call
that the adapter answered ended 30.8 seconds after the owner began to stop,
and its record says `link`. The real phone's vendor build is not checked,
and neither is what number a call that the carrier forwarded shows.

### The audio of a call

The audio of a call crosses connections as frames. A frame is one byte of
kind, two bytes of length in network order, and the payload:

| Kind | Byte | Payload |
| --- | --- | --- |
| `start` | 1 | The rate as JSON, `{"rate": 8000}`, at most 48000. The audio link carries audio from now on |
| `audio` | 2 | 1 to 32767 samples, 16-bit little-endian, one channel |
| `mark` | 3 | A name of at most 64 bytes of UTF-8 |
| `clear` | 4 | Empty |
| `stop` | 5 | Empty. The audio link carries no audio any more |

`puppetroid.adapter.frames` holds the codec. A frame that breaks this table
ends the connection that carried it, and the error names no byte of its
payload.

The audio link is whatever carries the audio between the phone and the
owner. The owner holds it and speaks the same frames with it: `start` when it
begins to carry audio, `audio` both ways, and `stop` when it carries none any
more. Without the device option `audioLink` there is no audio link, a call
keeps the rules of [Call ops](#call-ops), and `call.audio` answers
`no_audio_link`.

An adapter that answered a call opens a second connection to the socket, says
`hello`, and sends `call.audio`. After the answer `executed` that connection
carries frames and no JSON lines. A connection that holds a lease, a
subscription, or a request without an answer gets an error instead. The first
frame is `start`, and it comes with the first audio of the active call.
`audio` then goes both ways. The adapter may send `mark` and `clear`:

- The owner sends a `mark` back when the audio before it has left for the
  audio link. A mark with no audio before it comes back at once.
- `clear` drops the audio that has not left, and sends back each mark in it.

| `reason` | What happened |
| --- | --- |
| `unknown_call` | The owner knows no call of that ID |
| `not_holder` | Another adapter answered the call, or nobody did through the owner |
| `busy` | The call has an audio connection already |
| `no_audio_link` | The device has no audio link, the link is not connected, or the call has lost its audio |

The audio link is the clock. For each chunk that it brings, the owner sends one
of the same size back, with silence where the adapter gave nothing, so the
owner keeps no timer for audio. The owner is the only place that holds audio
that has not left.

An adapter loses its audio connection when it does one of these things. The
log names the reason, and the call goes on as long as the adapter opens another
one in time:

- It sends more than 60 seconds of audio that has not left, or more than 1000
  marks. No audio is dropped in silence.
- It leaves more than 160000 bytes of frames unread in the owner. That is 5
  seconds at 16 kHz, beside what the kernel holds.
- It sends a frame before `start`, or one that is not `audio`, `mark` or
  `clear`.
- A reload takes the claim `calls` from it, moves it to another device, or gives
  it another user. The owner asks [the gate](#the-socket) for each open audio
  connection when it takes a new config. The audio that has not left is dropped
  at once.

An adapter that closes the connection drops its audio that has not left, so it
waits for a `mark` first. It may open another connection to the call.

The owner ends a call that an adapter holds once the call has had no audio
connection for 10 seconds, so that no call goes on after its adapter died. The
time counts from the moment the call became active, or from the moment its last
audio connection closed. The `ended` event and the audit then say `unattended`.
The rule needs an audio link: a device without `audioLink` keeps such a call.
A call that a person answered on the phone has no holder and is left alone.

An owner that starts during a call learns from the companion's list that the
last owner answered it, and not for which adapter. No adapter can hold that call
again, so it ends after the same 10 seconds. The owner does not give the call
back to the adapter: its audio connection broke with the last owner, and
[the call service](calls.md#who-ends-a-call) ends such a call by itself.

The audio of a call is in one of three states, which
[`audio.py`](../src/puppetroid/audio.py) holds:

| State | Meaning | Left when |
| --- | --- | --- |
| No audio yet | The call is not active, or the link brought nothing since it became active | The first `audio` of the link in the active call, a link that drops while the call is active, 10 seconds after the call became active, 10 seconds that it is [left on hold](#a-call-of-a-person-beside-a-held-one), 10 seconds without an audio connection, 30 seconds without the companion's link, or the end of the call |
| Carrying | Audio goes both ways, unless the call waits for a person's call or is on hold | The link drops or brings no `audio` for 10 seconds, the call is left on hold for 10 seconds, 10 seconds pass without an audio connection, the companion's link stays away for 30 seconds, or the call ends |
| Ended | The call ended, or lost its audio for good | Never |

The other end of the audio link is a helper, a process of its own that connects
to `/run/puppetroid/audio.sock`. In the owner's config file `audioLink` names
its user, `puppetroid-audio`, and `radioName` names the host in Settings.
The owner compares the peer's uid with that user
when the helper connects, and closes a connection of any other user, and a
second one of the helper. A helper that breaks the rules of the frames, or that
leaves more than 160000 bytes of frames unread, loses its connection, which
drops the link. A reload that names another user or none drops it too.
[`helper.py`](../src/puppetroid/helper.py) holds the socket and the check, and
the rest of the owner sees a link that takes and gives frames.
[audio-link.md](audio-link.md) describes the helper, with the Bluetooth stack
behind it and the bond.

The owner wants the link up for as long as both ends have the bond, the companion has
listed the calls, and no call is a person's, also when nobody calls.
[Why the link stays up](audio-link.md#why-the-link-stays-up) has the reason, and says
what happens when somebody uses the phone by hand.

A run turns on Bluetooth for a phone with an audio link. With Bluetooth already
on, it reads the phone's address and bonds. The owner compares them with the
current helper's report each time it checks the bond. It needs the host in the
phone's list and the phone's own address in the report. A list or an address
that the owner cannot read gives `COMMAND_FAILED`. When a bond is missing and
the companion has listed no calls, [pairing](audio-link.md#pairing) is the
last action in the write turn. If the companion has yet to list calls or a
call is present, the next run checks again.

After it returns the write turn, a run [looks at the link](audio-link.md#a-link-that-does-not-come-up).
When the owner wants the link and it is not ready within 10 seconds, the run reports
`NO_LINK`. The next run that finds the link ready reports none.

The owner and the helper have one more frame, which no adapter sends or gets:
`tell`, byte 6, with a JSON object of at most 1024 bytes. The helper tells the
state of the link with it, the two addresses, and the passkey of a pairing.
It reports each unconfirmed bond that BlueZ removes. The owner records
`stranger removed` in the audit without the addresses or passkey.
The owner tells which link it wants, and answers a passkey. It repeats the wish for a
link every 3 seconds, and the helper takes the link down after 10 seconds without
one, so an owner that hangs leaves no radio on.
[`tell.py`](../src/puppetroid/tell.py) holds each object. The owner checks
[whether a call keeps the link down](audio-link.md#when-the-link-is-up) each time the
list changes and before each repeat.

A link drops when it sends `stop` or closes. The owner then closes the audio
connection and ends the call through the companion, as `call.end` does. It does
so only for a call that an adapter holds, so a call that a person answered on
the phone goes on, and not while the call [waits for a person's
call](#a-call-of-a-person-beside-a-held-one). A link that stays up and brings no
`audio` for 10 seconds during a call counts as dropped. Bluetooth sends silence as
packets too, so a gap is a fault and no pause of a speaker. The limit is the one for
the start of a call: it leaves the link time to come back by itself, and the other party hears
nothing for no longer than after an adapter died.

At most one `end` of a call is on its way. A `call.end` of the adapter and the
owner's own end share it while it runs, and for 5 seconds after it was sent when
the phone `executed` it. An `end` may also be refused, get no answer, or be
`executed` without an effect. The owner asks again 5 seconds after each answer,
for as long as its own rules want the call to end and the call is still there.
It does not repeat a `call.end` of an adapter, which learns the outcome and may
ask again. An adapter that asks no more and closes its audio connection leaves
the call to the rule above. When the companion's link closed before the call
ended, the owner goes on over the next link that still lists the call.

The owner's own share was measured on a Linux machine with a 24-core AMD
Ryzen Threadripper PRO 5965WX, in 5 calls of 60 seconds with a chunk every 20
milliseconds at 16 kHz. Python processes stood in for the helper and the
adapter. The numbers are not from the phone's host, a Raspberry Pi.

| What | Median | 99th percentile | Longest |
| --- | --- | --- | --- |
| A chunk from the helper to the adapter, through the owner | 0.35 to 0.37 ms | 0.73 ms | 2.4 ms |
| The same chunk with no owner between the two processes | 0.14 to 0.15 ms | 0.39 ms | 0.72 ms |
| A chunk of the helper to the chunk that answers it | 0.27 to 0.30 ms | 0.58 ms | 2.1 ms |

So the owner adds about 0.2 milliseconds towards the adapter. In the other
direction the audio waits for the next chunk of the link, so audio that an
adapter sends as soon as it hears a chunk leaves 20 milliseconds later. The
owner used 1.02 to 1.05 seconds of CPU time in a call of 60 seconds, which is
1.7 percent of a core. With chunks that follow each other without a pause, a
chunk took 0.06 milliseconds from the helper and back, so waking three idle
processes for each chunk takes most of the time above, and not the work on
the frames.

`audio` of `puppetroid.adapter.calls` takes a connection that said `hello`,
opens a second one, and returns a `CallAudio`, or `Failed` with the reason.
`read` of the `CallAudio` returns the next frame, or `None` once the owner
closed the connection. `play` takes samples of any length, and `mark` and
`clear` send their frames. A write to a closed connection raises
`ConnectionError`.

#### A call of a person beside a held one

A person may have a call of his own on the phone while an adapter holds one. He
picks up a second call, dials one, or takes one in an app. The phone then sends the
audio of that call over the same link. A call counts as a person's when it does not
only ring and the owner knows of no adapter that answered it. The companion reports
each kind as soon as Android tells it, see [Calls of a person](#calls-of-a-person).

The owner does one of three things with the call that an adapter holds:

| The held call | When | Audio | What ends it for want of audio |
| --- | --- | --- | --- |
| Carries | The owner knows the calls, none is a person's, the two ends have a bond, and the held call is not on hold | Both ways | A link that drops, or 10 seconds without a chunk |
| Waits | The companion's link is down, a call of a person explains the hold, a person has a call and the held one is not on hold, or the owner knows of no bond that both ends share, because the last run found none or could not read them, or because the helper no longer reports it | None. The holder hears nothing, the link gets silence, and what the adapter sent waits with its marks | Nothing. A link that stops or drops ends no call |
| Is left on hold | It is on hold, and no call of a person explains it any more, also beside an app that only the audio mode shows | None. A chunk does not count, because Android sends some for a call on hold too | 10 seconds in this state |

The 10 seconds begin anew each time the held call goes from one row to another. So a
call that comes off hold has 10 seconds for its first chunk. The lack of an audio
connection ends a held call in each row. The `ended` event says `audio_link` for a
call that was left on hold.

A link that stopped may come back at another rate. The owner then closes the audio
connection, and the adapter opens another one and gets a new `start`.

While the companion's link is down, the owner cannot know whose call is active,
and the audio link may bring the call of a person. So the held call waits from the
moment the owner loses the link until the next link has listed the calls. A short
break leaves the held call up. After 30 seconds without that list, when the companion
ends the call by itself, the owner takes the audio of the call for lost and closes its
audio connection. The adapter then gets `no_audio_link` when it opens another one. If
the next link still lists the call as one that the phone took for an adapter, the
owner ends it, with `why` set to `link`.

The owner knows less than the phone in four cases:

- A link that falls silent counts as down after 6 seconds. The owner carries audio
  until then.
- A line about a call passes the files of messages that wait in the companion, and
  not what is on its way already: the `piece` that the companion writes, and what
  the sockets and adb hold. The owner carries audio until the line arrives. On the
  emulator, with a file of 16 MiB in the queue and a host that read 2 MiB a second,
  2.9 MB came before the line about a call, in 1.4 seconds. USB to a phone is not
  measured.
- An app may use no Telecom and play its voice as another kind of sound than a
  call's. The companion does not see such a call.
- A person's tap comes before Android says that the call is active. A `call.end`
  that arrives in between still finds a ringing call and declines it.

### Files and shares

Some apps take a file only through Android's share, and a share to one
conversation needs no tap to pick it. The companion serves the file and sends
the share. Both ops need a lease, because the app comes to the front and may
open the conversation. Neither is built yet.

| Op | Arguments | Result |
| --- | --- | --- |
| `files.put` | `file`: a name that the adapter picks. `data`: base64. `last`: a boolean | `{}`. Each call appends to the file, and `last` closes it. A call carries at most 180000 bytes, and the owner passes it on as one `piece` of [the companion's link](#the-companion), the same message that carries [the media of a message](#media-of-a-message) the other way |
| `share.send` | `package`. `shortcut`: a `shortcut_id` from a notification of that package. `files`: a list of `{"file", "mime"}` | `outcome` |

1. The companion keeps each file in its own storage and offers it through its
   own content provider, which gives read access to the receiving app for that
   one share. The receiving app needs no storage permission.
2. Since Android 10 an app without a screen may not start another app's
   screen. The owner starts a screen of the companion with `am start`, and
   that screen sends the share and closes.
3. The share is Android's `ACTION_SEND` with `EXTRA_SHORTCUT_ID`, or
   `ACTION_SEND_MULTIPLE` for several files. It carries nothing that belongs
   to one app.
4. The companion deletes every file when the lease ends.

`done` says that Android started the share. It does not say that the app sent
the file. The app stays in front afterwards, so the adapter reads the screen
to confirm, and leaves it before it closes the lease.

This was checked on one Android 14 phone with a test app and one messenger. The
share opened the conversation at once and posted the picture. A content URI of
the media store that the shell passed, with read access granted by the shell,
failed, because the messenger could not read it.

### The companion

adb cannot run a notification's reply action with a text, so a small app on the
phone does it. The companion is an Android app in `android/companion/`. It
holds a notification listener and knows no specific app. It also reads the SMS
store and sends SMS for the [SMS ops](#sms-ops), and holds the default dialer
role for the [call ops](#call-ops).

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
| Phone to host | `rows` | `id`, and `rows` or `error`. See [SMS ops](#sms-ops) |
| Phone to host | `part` | `id`, and `size`, the bytes of the whole part, or `reason` and maybe `detail`. With `size` it names the stream whose name is `id`. See [SMS ops](#sms-ops) |
| Phone to host | `row` | `table`, `id`: the newest row of a table of the SMS store, when it is newer than the last that the companion sent on this link, or when an MMS that a read left out can be read |
| Phone to host | `sent` | `id`, `outcome`, and when it failed `reason` and maybe `detail` |
| Phone to host | `call` | `call`, `state` (`ringing`, `dialing`, `active`, `held`, or `ended`), `number` or null, `dialed`, `app`, on `held` `explained`, and on `ended` `cause` (`host`, `remote`, `link`, or `other`) and `ms`, the time since the call became active or null. See [Calls of a person](#calls-of-a-person) |
| Phone to host | `calls` | `calls`: each call that is on, with the fields of a `call` line and `answered`, which is true when the companion took an `answer` for it. Sent once on each link, after the ends that the companion kept while the link was down |
| Phone to host | `pong` | None. The answer to each `ping` |
| Host to phone | `ack` | `seq` |
| Host to phone | `reply` | `id`, `key`, `action`, `text` |
| Host to phone | `act` | `id`, `key`, `action` |
| Host to phone | `limits` | `file`, `total`: the device's `media.maxFileBytes` and `media.maxTotalBytes` |
| Host to phone | `read` | `id`, `after`, `limit`, as `sms.read` takes them |
| Host to phone | `part` | `id`, `part`, `offset`, as `sms.media` takes them |
| Host to phone | `send` | `id`, `address`, `text` |
| Host to phone | `answer`, `end` | `id`, `call`, and on an `end` that must only decline, `decline` as `true`. The companion answers each with one `result` |
| Host to phone | `ping` | None. Every 2 seconds |
| Host to phone | `piece`, `share` | See [Files and shares](#files-and-shares). Not built yet |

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
  a `dropped` event. See [The socket](#the-socket). Its `ack` names the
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
  `calls`, `call`, and the `result` of an `answer` or an `end`. It empties the one
  ahead before each line, so news of a call waits for one line at most and not for
  the files.
- A stream means nothing alone. A later message names it and says what the
  bytes are. For [the media of a message](#media-of-a-message) that is the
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

`files.put` will send the same pieces from the host to the phone.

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
4. The first line must be `hello` with that token and `version` 10 within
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

- The owner sends `ping` every 2 seconds, and the companion answers each with
  `pong`. Any line counts as a sign of life, so a long stream of pieces does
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

#### What keeps the companion running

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

The `sms` and `calls` checks leave the phone idle for 60 seconds with the
service and see the link stay up. Without the service, the owner closed the
link three times in that time. A real phone is not checked yet, and a vendor's
battery manager may treat the service in another way.

The APK contains only Java code and XML resources, the admin's policy and the
icon, so one build runs on every phone. nixpkgs has no
`aapt2` for ARM Linux. A configuration for an ARM host takes the unsigned APK
from the packages of `x86_64-linux`, so it needs a builder or a cache for that
system. The host signs the APK at start, as
[The companion's signing key](#the-companions-signing-key) describes.

### The dialer role

With `calls`, the companion holds `android.app.role.DIALER`, so Android
hands it every call through Telecom. Android 14 gives the role only to an app
that has these, by `roles.xml` and `DialerRoleBehavior` of PermissionController
on the branch `android14-release`:

- An activity with an intent filter for `android.intent.action.DIAL`, and one
  for `DIAL` with the data scheme `tel`. The companion's `.Dial` has both. It
  uses the theme `Theme.NoDisplay` and finishes at once, so a dial request
  shows nothing.
- A service that requires `android.permission.BIND_INCALL_SERVICE`, handles
  the action `android.telecom.InCallService`, and carries the meta-data
  `android.telecom.IN_CALL_SERVICE_UI` set to true. The role asks this of an
  app that targets SDK 33 or later. The meta-data
  `android.telecom.IN_CALL_SERVICE_CAR_MODE_UI` must not be true. The
  companion's `.Calls` is that service. It draws no call screen.
- A phone that can place voice calls, by `TelephonyManager.isVoiceCapable`.
  Without it, the role does not exist on the phone.

The role does more than hand over calls:

- One app holds it. Giving it to the companion takes it from the phone's own
  dialer. Taking it from the companion gives it back to the package that the
  build names in `config_defaultDialer`, because the role falls back to its
  default holder. On the emulator that is `com.android.dialer`.
- Android grants the holder each permission that it requests from the sets
  phone, contacts, SMS, microphone, camera, and notifications. The companion
  requests `READ_SMS`, `RECEIVE_SMS`, and `SEND_SMS` only, so it gets these
  three, with the flag `GRANTED_BY_ROLE`, and loses them when the role goes.
  On the emulator, a `pm revoke` of the three held after another app was
  installed and one removed.
- Android allows the app op `RUN_ANY_IN_BACKGROUND` for the holder, and makes
  its `DIAL` activities the preferred ones.
- Telecom binds the companion's service for each call. On the emulator,
  `dumpsys telecom` showed Telecom holding the system dialer's in-call
  service apart, as the connection for an emergency call.

Whether a person can still place a call on the phone, an emergency call
among them, and whether a vendor's build gives the role back to its own
dialer, is not checked.

#### Calls of a person

The companion reports every call of the phone, so that the owner can keep the audio
of a person's call away from an adapter. It answers, ends, mutes and reroutes none
of an app's, and shows nothing for it.

| Call | How the companion learns of it | What it reports |
| --- | --- | --- |
| Rings, or a person picked it up | Telecom hands it over | `ringing`, then `active` |
| A person dials it | Telecom hands it over when he dials | `dialing`, then `active`, with `dialed` |
| Of an app that uses Telecom, which most apps for calls do | Telecom hands it over, because the companion declares `INCLUDE_SELF_MANAGED_CALLS` | The same states, with `app` |
| Of an app that hides its calls from dialers, or uses no Telecom | The audio mode is `MODE_IN_COMMUNICATION`, or a player with the usage `USAGE_VOICE_COMMUNICATION` plays | One call for all of them, `active` with `app` and no number, until neither holds |

The companion looks at the mode and the players only while it is the dialer. Beside a
call that Telecom lists they show the same app a second time, as a call of its own.
Android plays a tone of its own with that usage for about a second after a phone
call. A voice that begins within 2 seconds after one therefore counts only when it
still plays after them.

A `held` line says in `explained` whether a call of a person explains the hold: another
call of Telecom that does not only ring, or a voice that plays. The audio mode does
not, because Android leaves it at the app's while a phone call is on hold.

Android takes a call off hold by itself after a dialed one. After the call of an app,
and after a second incoming one of another account, it did not on the emulator. The
companion then does it with `Call.unhold()`, for a call that it answered for the
owner, when all of this holds for 2 seconds:

- The call that put it on hold was in Telecom's list, and no other call is there.
- No voice plays.
- The audio mode did not change since that call ended. It changes when the call of an
  app that hides begins to ring, and to take the held call off hold would then put
  the app's call on hold, or end it. The companion tries it once and not again.

Android tells of a change of the mode since version 12. On Android 11 the companion
leaves each hold alone.

In the check `companion` on the Android 14 emulator, the answered call was active
2.07 seconds after the call of an app that Telecom listed. The call of an app that
hides, which a person took within the 2 seconds, went on.

A phone whose Do Not Disturb silences the ring keeps the audio mode of an app until a
phone call beside it stops ringing. A `call.answer` for a call that rang during an
app's call therefore gets `busy` until it stops ringing, also when the app's call is
over. This was tried on the emulator with Do Not Disturb at `none`.

### Locking on unplug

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
[Observe commands](#observe-commands) and the actions under [Types](#types)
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

### The uiautomator server

The package `uiautomator` is an APK that holds the device-side server of
[uiautomator2](https://github.com/openatx/uiautomator2). It reads the elements
on the screen, and taps and types, Korean included, over JSON-RPC.

Upstream's entry point listens on TCP port 9008 of every network interface
and asks for no credentials, and one of its methods runs shell commands. An
app with the `INTERNET` permission, or a machine that reaches the phone over
the network, could act as the shell user.
The package builds upstream's source unchanged and adds its own entry point,
`puppetroid.uiautomator.Main`, which opens no port:

- It takes one argument, the name of an abstract unix socket, and listens
  there. `adb forward localfilesystem:<path> localabstract:<name>` reaches it
  through a unix socket on the host. A forward from a TCP port would let in
  every user of the host, because the server sees adbd as the peer.
- It serves only peers whose uid is root or shell. adbd runs as shell.
- It exits with 1 when the name is taken. Any app can bind an abstract name,
  so the caller passes a new random name on each start, and it sends nothing
  before the server prints `listening`. Since Android 10, an app cannot list
  the names in use.
- It drops an accessibility event that upstream's code fails on. Upstream's
  listener for toasts throws on a notification event without a class name. Any
  app can send such an event, and it ended upstream's server.
- It answers one request on each connection and closes it. NanoHTTPD runs a
  request again and again when its headers are longer than 8192 bytes. Only
  `/stop` gets no answer, because the server closes every connection first.

The APK is not installed. The shell user runs it from a file:

```
CLASSPATH=/data/local/tmp/puppetroid-uiautomator.apk exec app_process / puppetroid.uiautomator.Main <name>
```

The server runs while a party holds the write turn, and for `serverIdle`
seconds after a phone op outside a lease. The first phone op of a lease
starts it, and the end of the lease always stops it. A reconcile run that
[pairs an audio link](audio-link.md#pairing) starts one and stops it. A
[phone op outside a lease](#a-phone-op-outside-a-lease) starts it unless one
runs, and with `serverIdle` at 0, the default, stops it before it gives the
turn back.

With `serverIdle` above 0, a server whose last call was answered stays after
the op, warm, and the owner starts a timer of that many seconds. Any party
that takes the turn cancels the timer. The next op outside a lease uses the
warm server and starts the timer again when it ends. A lease does not use
it: its first op stops it and starts a new one, and when the lease runs no
op, its end stops it, so no toast or state from before the lease reaches the
lease. A reconcile run, `device.shell` and the return to `idleScreen` stop it
first, as they stop any server that may run. A server whose last call got no
answer, or half of one, may still run that call, so the owner stops it before
it gives the turn back, whatever `serverIdle` says. When the timer ends while
nobody holds the turn, the owner takes the turn, stops the server, and
records a `server` record. An owner that stops stops a warm server too.

A start goes this way:

1. The owner pushes the APK and runs the command above through `adb shell` with
   a new random name. It sends nothing before the server prints `listening`,
   for at most 60 seconds.
2. It forwards a unix socket in a new private directory to that name.
3. Each call is one HTTP request on its own connection. A call has 60 seconds
   for everything, however slowly the answer arrives, and `scrollTo` has 120. An answer that holds a
   JSON-RPC error ends the call, and the server stays. No answer, or half of
   one, means that the call may still run on the phone. A call that cannot
   connect to the forwarded socket was not sent.

[The write turn](#the-write-turn) describes the stop.

The server takes the one place that Android has for a test client, and that
has three effects. They were checked on one Android 14 phone:

- A second client of the same kind cannot attach. `uiautomator dump` from the
  shell is killed while the server runs.
- Android unbinds every accessibility service on the phone while the server is
  attached, and binds them again when it stops.
- Notification listeners stay bound, so the companion keeps receiving
  notifications during a lease.

[The trust boundary](boundary.md) says why screen control uses this server and
not an accessibility service in an app.

Gradle builds the APK in the Nix sandbox from the dependencies that
`nix/packages/uiautomator/deps.json` pins. To move to another upstream
release, run this command, which rewrites the version, the source hash, and
that file:

```
nix run nixpkgs#nix-update -- --flake uiautomator --version <version>
```

Nothing updates it automatically. Update it for a security fix, for a new
Android version, or for a bug in a method that puppetroid calls.

### The write turn

Each device has one write turn, held by at most one party at a time. The
owner keeps it as a state machine per device, and every state other than
`idle` has an exit for success and an exit for failure, so no crash, timeout,
or unplugged cable can leave a phone held forever. The owner has the states
`idle`, `reconciling`, `leased`, `draining`, and `single`. The states
`handoff` and `returning`, and every exit that names a handoff, are planned
with [Handoff](#handoff). `spec/write_turn.qnt` already models them.

| State | Who may write | Entered by | Left by |
| --- | --- | --- | --- |
| `idle` | Nobody | Start, or the end of any other state | A reconcile run, `lease.open`, `device.shell`, `notifications.act`, a phone op outside a lease, or the end of `serverIdle`. Planned: `handoff.request` or `handoff.take` |
| `reconciling` | Reconcile | A scheduled or triggered run while `idle` | The run ends or fails: `idle` |
| `leased` | The holder of the lease, an adapter or a CLI peer, one op or `notifications.act` at a time | `lease.open` while `idle` | `lease.close`, the connection closes, the lease timeout, or a new config that drops the operator or no longer registers the adapter on the device: `draining` toward `idle`. Planned: `handoff.request` from the holder, or `handoff.take`, leads to `draining` toward `handoff`, and the adapter loses its lease |
| `draining` | The adapter's commands that were already running, and no new one | The end of a lease | The last running command ends or reaches its timeout: `idle`, after the server is stopped and `idleScreen` is restored. Planned: `handoff` after a drain toward it, and `handoff.take` turns a drain toward `idle` into one toward `handoff` |
| `handoff`, planned | One operator, through the relay | `handoff.request`, or `handoff.take` from `idle`, `leased`, or `draining` | `handoff.return` or the handoff timeout: `returning` |
| `returning`, planned | Reconcile | The end of a handoff | One reconcile run ends or fails: `idle`, without restoring `idleScreen` |
| `single` | One `device.shell` command, one `notifications.act`, one [phone op outside a lease](#a-phone-op-outside-a-lease), or the stop of a warm server | `device.shell` while `idle`, after the server is stopped, `notifications.act`, after an abandoned call is stopped, the op, which starts the server unless a warm one runs, or the end of `serverIdle` while `idle` | The command, the action, the op or the stop ends or fails: `idle`, after the op's server is stopped, unless it stays warm |

A request that the state does not allow waits for `idle`, up to its own
limit. The planned `handoff.take` is the exception, because it preempts a
lease. The turn goes to the
parties in the order in which they asked. An adapter that leases again at once
therefore waits behind a reconcile run that was requested during its first
lease. [A lease of the CLI](#a-lease-of-the-cli) waits in the same order.

A command that the owner stops waiting for may still run on the phone. Closing
a request to [the uiautomator server](#the-uiautomator-server) does not stop
its tap or swipe. So after a timeout, a lost connection, or a restart of the
owner, nobody starts to write the device, whatever its state, until the owner
has stopped the server:

1. It ends the `adb shell` that runs the server. adbd then sends the server
   `SIGHUP`.
2. It waits until the phone lists no process of the server. After 5 seconds it
   kills one that stays with `SIGKILL`, and waits 5 seconds more. This also
   finds a server that an earlier owner started. The owner searches the output
   of `ps -A -o PID,ARGS` on the host. A `pgrep -f` on the phone could find the
   shell that runs it.
3. It sends `input motionevent CANCEL 0 0`. A server that dies during a swipe
   leaves the touch down, and the home key does not release it. Without a touch
   down, the event changes nothing on the screen.
4. It removes the forward.

A device is unconfirmed from the owner's start, from each disconnect, and from
each start of a server, until this stop succeeds. A phone that reconnects
during the stop or the start of a server is stopped again. A reconcile run, a
phone op that has no server from its own lease and finds no warm one, and the
return to `idleScreen` each do the stop first on an unconfirmed device. When a step fails, they write
nothing. A reconcile run then records `COMMAND_FAILED`, and an op returns an
error.

A reconcile run that has passed the stop and read the config goes on when the
phone disconnects and reconnects, without another stop. It still holds the
turn, and no server has started since the last stop, so no tap or swipe can run
beside it. The same holds for a return to `idleScreen`, which the owner then
does again after a new stop. The device stays unconfirmed, so the next writer
does the stop first.

The lease may go on after an op that timed out. Its next op stops the old
server and starts a new one.

The end of a lease waits for the op that runs on the phone, even when the
connection that asked for it is closed. The op's own timeout bounds that wait.
When the stop or the home key fails on a connected phone, the owner logs it and
the turn goes to `idle`. The device stays unconfirmed if the stop failed, so
the next writer tries the stop again.

These failures have fixed exits:

- **The owner restarts.** An owner that stops starts no new run, op, or
  return home, and leaves the phone to the first run of the next owner. A run
  that already writes may finish. systemd starts the next owner only after it
  ended every process of the last one. Leases end with their connections.
  The planned handoff stores a handoff, a drain toward one, and `returning`
  in the state directory with their deadlines, so the owner resumes them
  after a restart. An adapter then does not write while an operator works,
  and does not get a lease before the reconcile after a handoff. The relay
  socket opens again, and the operator's `view` reconnects.
- **The phone is unplugged.** The state stays, and its timeouts keep running.
  A lease, or a planned handoff, whose timeout passes while the phone is away
  ends as usual. The reconcile of the planned `returning` waits for the phone
  and starts again each time the phone reconnects, until one run ends. A drain
  toward `idle` waits for the phone too, so `idleScreen` is restored before
  anyone else gets the turn. A config without the device ends that wait, and
  so will the planned `handoff.take`. Nothing waits when the lease ran no op,
  no warm server ran when it opened, and the device has no `idleScreen`.
- **An adapter dies.** Its connection closes and its lease ends. With the
  planned handoff, a handoff that it requested continues, and the adapter,
  once restarted, reads the state and waits.

The owner keeps one state machine per device, so these properties must hold
for every order of events:

- At most one party writes a device. A party writes while one of its commands
  runs on the phone, not while it holds the turn, so a lease that ends waits in
  `draining` for the commands that it started. Restoring `idleScreen` is a
  write too.
- A write with `seen` runs only when no write ran on the device, and the
  phone did not go away, since the read that returned that version.
- After a handoff, no adapter gets a lease before one reconcile run ends.
  The owner has no handoff yet, and the model holds this for the planned one.
- A warm server runs only while nobody holds the turn, on a connected phone
  whose last stop succeeded, and while no write runs on the phone.
- Every state other than `idle` reaches `idle`, provided that each timeout
  passes, each running adb command ends, the uiautomator server can be stopped,
  and an unplugged phone comes back and stays long enough for one return to
  `idleScreen`.
- A party that waits gets the turn before every party that asked after it, or
  gives up its place, provided that each party before it gives the turn back.

`spec/write_turn.qnt` models the write turn in Quint: reconcile runs, the
scheduled ones and those `device.reconcile` asks for, adapters' leases and
their ops, `device.shell`, `notifications.act`, a handoff, an operator who
holds a lease as an adapter does, an agent that reads outside a lease and
writes with `seen`, and the warm server. A write
of a lease or with `seen` may first tap a [known popup](#known-popups). An
action in the adapter's own lease is one of its ops there.

The model keeps the owner's count as whether the agent's version is still
current, and apart from it whether any write started, or still ran on the
phone, or the phone went away, since the agent's read. A read has a start and
an end, so that something can happen in between. The invariant
`seenOnItsVersion` says that no write with `seen` starts after such a write
or unplug, and `warmOnlyWhenIdle` holds the property of the warm server.
Which ops take the turn comes from `spec/owner.qnt`, and a unit test compares
that set with the ops whose `turn` is `takes` in `contract/public/owner.json`.

The flake check `spec` checks every property but the last two with TLC for
two devices, two adapters, an operator and an agent per device, in 46189
distinct states. It checks that every state reaches `idle` for one device,
two adapters and an operator, because the check did not end within 10 minutes
for two devices. It also fails when the simulator cannot reach a state that a
`reached…` value of the model names, because an invariant holds for free over
states that no step reaches.

`spec/wait_queue.qnt` models the queue alone, with a run and four other
parties in 1238 states, and holds the last property. The order of five
waiting parties would multiply the states of the write turn by up to 326.

`spec/shown_screen.qnt` models what lies between an agent and that count:
two conversations on one client of [the MCP adapter](#the-mcp-adapter), its
table of named screens, calls that overlap, answers that never arrive,
another writer, and a restart of the adapter. `writesOnAGottenScreen` says
that a write runs only when its conversation got a screen of the current
version, so no other write followed that screen. TLC checks it in 784566
distinct states, with three writes and four screens.
`spec/shown_screen_test.qnt` shows the traces that break it when the adapter
keeps one last read per client, as it did, and when the names are a counter
that starts again with the adapter.

`spec/write_turn_test.qnt` shows the traces that break the properties when
`draining`, the stored `returning`, the stop of the server, or the turn of
`device.shell` or `notifications.act` is left out, and when a read does not
wait for the stop of an abandoned op, or when a warm server whose call got no
answer serves the next op. It shows them too when the owner goes on after a
popup tap without an answer, when an unplug does not move the count, and when
a read takes its version after it read the phone. With the count left out of
the return to `idleScreen`, TLC finds a write with `seen` over the restored
screen.

The model leaves these out: an action that still runs on the phone after the
owner stopped waiting for it, a version that a read inside a lease returned,
the start of a server, the owner's check of `seen` after it, and every op
that takes no turn, such as `notifications.reply` and the call ops.

`spec/call.qnt` models [the audio of a call](#the-audio-of-a-call): a call
that rings, is active, and ends, two adapters, a claim that a reload moves, an
answer and a decline that travel while a person picks up, an end that the phone
refuses or that has no effect, an audio link that drops or falls silent, a second
call that a person picks up or dials, also while the companion link is down, a hold
that nothing ends, a companion link that breaks, and an owner that starts anew.
With an audio link, the owner reserves the call while it rings. In the model's
`linkIdle` step, the helper reports that the link is ready and the owner sends
the answer. This step covers both `idle` and `carrying`, since SCO can carry
the ring tone before the answer. The model does not say whether the link was up
before the call, so it holds for a link that stays up and for one that comes up.
Without an audio link, the owner sends the answer at once.

TLC verified the following properties across 103729 distinct states.

- While the owner waits for the link, the call still rings and the owner has
  sent no answer.
- Only the adapter that holds an active call hears it, and only while it has the
  claim does it speak.
- Neither the owner nor an adapter ends a call that a person answered, and the
  owner does not carry it.
- The holder of a call hears nothing of the second call, nor of the time that it is
  dialed.
- No audio link that drops or falls silent during the second call ends the first.
- If the first call stays on hold after the second ends, the owner ends the
  first call even if audio keeps arriving.
- An audio connection does not stay open over a companion link that stays away.
- An answer on its way has its holder.
- At most one end is on its way.
- A call that the phone took for an adapter ends when it has no audio link or no
  audio connection and gets none, also when the owner never comes back.

`spec/call_test.qnt` leaves out one rule at a time and shows the trace that
breaks a property without it. That each call ends assumes four things: the phone
ends a call at some point when it is asked without end, it decides about each
answer, the companion ends the call after its grace time, and the second call is
over at some point. That a person's call is left alone does not hold after a
companion gave no result on a link that stayed up. At most two breaks of the
companion link or starts of the owner happen in one call. The model leaves out the
frames, the length of each wait, a third call, and a companion whose process Android
kills during the call: it then forgets that it answered.

`spec/call_service.qnt` models [the call service](calls.md#the-model) on top of
these rules.

`spec/audio_link.qnt` models when the audio link is up, and
`spec/pairing.qnt` how its bond is made.
[The models](audio-link.md#the-models) has their properties and what they assume.

### Several phones

A host owns every phone that its configuration declares, through one owner
and one adb server. Everything else is per device: the declaration, the
serial, the write turn, `status.json`, and the findings.

- Reconcile runs per device, in parallel, and each adb command has a timeout,
  so a phone that stops responding does not hold up the others. A timeout
  kills the adb client, which stops the command on the phone. A request to the
  uiautomator server is not an adb command. See [The write turn](#the-write-turn).
- Each planned handoff gets its own scrcpy port, which `handoff.take`
  returns and `view` forwards, so two handoffs on one host do not both want
  port 27183.
- A connected phone whose serial matches no declared device is reported in
  the log as unmanaged, without its serial. The owner does not touch it.
- An adapter uses one device. Two accounts on two phones are two adapter
  registrations, and an adapter module may create one service per instance.
- A Raspberry Pi cannot supply enough current to charge several phones from
  its own ports. Use a powered USB hub.

### The audit

The owner records who did what to which phone, when, and with which result.
A record holds no message text and no phone number, because the hosts' log
stack is readable by every member of the monitoring group. What was sent
where stays in the store of the adapter that sent it, and `ref` points there.

Each record is one JSON object on one line:

```json
{"id":1042,"time":1797750116.653,"prev":"sha256:…","kind":"op","peer":"adapter:sms","device":"phone","op":"sms.send","args":{"address":"h:a3f9…","text":"h:77c1…","text_len":42},"ref":"outbox:57","result":"executed","ms":812,"claim":"sms"}
```

| Field | Content |
| --- | --- |
| `id` | Counts up by one for each record. When the owner starts, it continues from the last record in the newest file |
| `time` | Seconds since the epoch, to the millisecond |
| `prev` | `sha256:` and the SHA-256 of the line of the record before, without its newline. `null` in the first record |
| `kind` | `op`, `maintenance`, `lease`, `link`, `call`, `run`, `popup`, `server`, `adb`, `audio_link`, or `pairing` |

A field that has no value is left out, except `call` in an `audio_link` record
with `event` `audio`, which is null without a call. The other fields depend on
`kind`:

| Kind | When | Fields |
| --- | --- | --- |
| `op` | The owner answers a request on its socket, refuses it, or drops it because its connection closed | `peer`, `device`, `op`, `args`, `ref`, `result`, `ms`, `count`, `adb`, `run`, `claim` |
| `maintenance` | The same, for a [maintenance op](#maintenance-ops), and for a `lease.open` that brings a `script` | The fields of `op` |
| `lease` | A lease gets the write turn, and when that lease ends | `peer`, `device`, `event` (`opened` or `ended`), `timeout` when it opened, and `grant`, the name of the macro, when it opened with one, `why` when it ended |
| `link` | The companion link comes up, and when a link that was up closes | `device`, `event` (`up` or `closed`), `session` when it came up, `why` when it closed |
| `call` | A call of the phone rings or is dialed, becomes active, and ends, as the companion reports it. A call of an app has no record | `device`, `event` (`ringing`, `dialed`, `answered`, or `ended`), `call`, `number`, `peer`, `why` and `ms` when it ended, `audio_in` and `audio_out` when an audio link was declared. See below |
| `run` | A reconcile run starts and ends | `device`, `event` (`start` or `end`), `findings` (their count) and `ms` at the end. An end without `findings` is a run that the owner stopped, or one whose device left the config before its turn |
| `popup` | The owner tapped a [known popup](#known-popups) before a write | `device`, `app`, `popup` (the rule's name), `result` (`done`, `failed: <reason>`, or `unknown`), `ms` |
| `server` | The owner stops a warm uiautomator server, one that stayed after a phone op outside a lease | `device`, `event` (`stopped`), `why` (`idle` when `serverIdle` ran out, `stopping` when the owner stops). The `adb` records of the stop name it as their `parent` |
| `adb` | An adb command that the owner ran ends, or a long-running one starts. Repeats of a command are counted on one record | `device`, `argv`, `status`, `ms`, `parent`, and `count`, `first`, `last` on a record of repeats |
| `audio_link`, `pairing` | The audio link changes, and a pairing starts or ends | See [the audio link](audio-link.md#what-the-audit-holds) |

The fields of an `op` record:

- `peer` is `adapter:<name>` for an adapter's user, `cli:<uid>` for root, the
  owner's user, or an operator, and `uid:<uid>` for a user whose adapter or
  operator entry left the config while its connection was open.
- `device` is the device of the peer's adapter. For a CLI peer it is the
  request's `device` argument, or the only device of the owner when an op that
  needs one names none. Any other request without the argument has none. An op
  inside [a lease of the CLI](#a-lease-of-the-cli) names the lease's device.
- `op` is the requested op. A request for an op that the owner does not know
  has no `op`, and its result is `error: unknown op`, because the name is
  whatever the caller sent.
- `args` holds the arguments that the op's entry in
  [`contract/public/owner.json`](../contract/public/owner.json) names, and drops
  the others. The
  audit rule of each argument there says how to record it:

  | Rule | Recorded as | Arguments |
  | --- | --- | --- |
  | Plain | The value as given | Every argument not below, such as the `argv` of `device.shell` and the `script` of `lease.open`, which a person typed, and the `grant` of `lease.open` |
  | Private | `h:` and the keyed hash | The `key` of `notifications.reply` and `notifications.act`, which can hold a chat's ID, the `address` of `sms.send`, the `url` of `app.start`, which can hold a token or the place or chat that a shared link names, and the `value` of `audit.find` |
  | Text | The keyed hash, and the length in `<name>_len` | The `text` of `notifications.reply`, `sms.send`, and `input.text` |
  | Selector | The selector, with `text` and `desc` at every depth as keyed hashes | The `selector` of `screen.wait`, `input.tap`, `input.text`, and `input.swipe`, the `container` and `target` of `screen.scroll`, and the `within` of `screen.read` |
  | Count | The number of entries | The `findings` of `health.report` |
  | Device | Nothing in `args`, because the record's `device` holds it | The `device` of `lease.open`, `device.observe`, `device.plan`, `device.reconcile`, and `device.shell` |

  A test fails when an op of the socket has no entry.
- `result` is the outcome, such as `done` or `executed`, with the reason
  after a colon, such as `failed: no_match`. `screen.wait` gives `met` or
  `not met`, a `screen.scroll` that is `done` gives `found` or `not found`,
  `device.shell` gives `exit` and the status, `audit.verify` gives `intact` or
  `broken: id` and the ID, `audit.find` gives `found` or `not found`, and an op
  without an outcome gives `ok`. A refusal is `error:` and the error that the
  caller got. A request whose connection closed before its answer is
  `cancelled`.
- `count` is the number of nodes of `screen.read` and `screen.wait`, the
  number of rows of `sms.read`, and the number of findings of `device.plan`
  and `device.reconcile`. What a read returned is never recorded, and
  neither is the output of `device.shell`. A toast can name a person or a
  booking, so the record of `screen.toast` is `ok` with or without one.
- `ms` is the time from the request to its answer.
- `adb` lists the ids of the `adb` records of the commands that the op ran,
  such as the start of the uiautomator server or the commands of
  `app.start`. The op record comes after them, because it is written when
  the op ends.
- `run` is the id of the `start` record of the run that `device.reconcile`
  asked for. That run's commands are listed by their `parent`, not in `adb`.
- `claim` is the key of the claim that an op which acts needed, such as
  `sms` or `notifications/com.kakao.talk`, whether the op ran or was
  refused. The package is recorded in clear, as `app.start` records its
  package, because it names an app and not a person. An op for which the
  owner named no package, such as one with a stale session, has no `claim`.

The fields of a `call` record:

```json
{"id":2051,"time":1800000000.000,"prev":"sha256:…","kind":"call","device":"phone","event":"ended","call":"c7","number":"h:a3f9…","peer":"adapter:calls","why":"adapter","ms":184200,"audio_in":2947200,"audio_out":2947200}
```

- `call` is the ID that the [call ops](#call-ops) use.
- `number` is the other party's number as its keyed hash, the hash that
  `audit.find` computes. A call without a number has none. The number in
  clear reaches neither the files nor the journal, and the owner logs no
  line that holds it.
- `peer` is the adapter whose `call.answer` holds the call. A call that
  nobody answered through the owner has none, and neither does an
  `answered` record of a call that a person answered on the phone. When a
  person picks up while an adapter's answer is on its way, `answered` names the
  adapter, its `call.answer` is recorded as refused, and `ended` names nobody.
  A call that the last owner answered names nobody either.
- `why` says who ended the call, as the `ended` event of
  [the call ops](#call-ops) says it.
- `ms` is the time from the moment the call became active to its end, as the
  companion measured it. A call that never became active has none.
- `audio_in` counts the bytes of audio that came from the phone while an
  adapter held the active call, and `audio_out` the bytes that went to it. The
  owner sends silence where the adapter gave nothing, and counts it, so the
  two are equal. Bytes that came while no adapter had the audio open count
  too. A call on a device without an audio link has neither, and so has a
  call that no adapter held while it was active. No record and no log line
  holds audio.
- `call.answer`, `call.end` and `call.audio` are ops, so each also leaves an
  `op` record, whose `args` hold the `call` in plain.

The fields of an `adb` record:

- `argv` is the command after `adb -s <serial>`, so the serial is never
  recorded. A shell command is recorded as its words before the owner joins
  them into one line for the phone's shell, and a command that the owner
  writes to the shell's standard input, which keeps a Wi-Fi passphrase out of
  the host's process list, is recorded the same way. The input of
  `device.shell` is not a command line but the operator's script, which the
  op's `maintenance` record holds, so the `adb` record of `run_shell` leaves
  it out. The commands that start the uiautomator server and the panel's
  scrcpy server, and the one that waits for the boot, are recorded as one
  line. None of them holds a private word.
- `status` is the exit status. A command that ran past its timeout gives
  `timed out`, one that adb could not start gives `error:` and the error, and
  one that keeps running, such as the uiautomator server or the panel's
  scrcpy server, gives `started` when it starts.
- `ms` is the time the command took, or the time it took to start.
- `parent` is the id of the earlier record that the command ran under: the
  `start` of its reconcile run, the `opened` record of the lease whose op ran
  it, the `ended` record of the lease whose end stopped the uiautomator
  server and pressed home, or the `server` record of the stop of a warm
  server. A command that opens the companion link, checks
  the panel between runs, or runs for a request outside a lease, such as
  `device.shell` or `device.plan`, has no parent. The
  `maintenance` record of a `device.shell` lists its commands in `adb`, and
  they are never counted as repeats.

  Which words of a shell command are private is in `COMMANDS` of
  `src/puppetroid/audit.py`, by the words the command starts with. A private
  word is recorded as its keyed hash:

  | Command | Private words |
  | --- | --- |
  | `cmd wifi add-suggestion` | The network's name and passphrase |
  | `cmd wifi remove-suggestion` | The network's name |
  | `am broadcast`, `am start-foreground-service` | The value of the extras `--es token` and `--es address`: the token that the companion answers with and the address of the link's socket, wherever they stand among the extras |
  | `am start`, `cmd package resolve-activity` | The word after `-d`: the `url` of `app.start` |

  `ADB` names each method of `Adb` that runs a command, `run_shell` of
  `device.shell` among them, and says whether its words are plain, looked up
  in `COMMANDS`, or private by position. `reverse` and `unreverse` record the
  link's address as its keyed hash, the same hash as in the start, so a
  reverse can be tied to its link. A test fails when a method has no row.
  The owner never types text with `input text`, so no command carries a
  message.
- `count`, `first` and `last` are on a record of repeats. A command is a
  repeat when the last command of the device with the same `argv` ran under
  the same parent and gave the same `status`, and since then the device ran no
  command under another parent outside an op. A repeat has no record of its
  own. The owner counts the repeats and writes one record for them, with their
  number in `count`, the time of the first and the last in `first` and `last`,
  and the longest time one of them took in `ms`. Its `time` is when the owner
  wrote it. So a record with no `count` stands for one command, and a record
  of repeats for `count` of them. The owner writes the record of repeats when
  the command gives another status, when a command of the device outside an op
  runs under another parent, before the next `run` or `lease` record of the
  device, an hour after the first repeat at the latest, and when it stops. The
  first command is written at once, so a poll whose result changes shows the
  change in the record after it, and every record of repeats follows a record
  of the same command. The panel check every 10 seconds runs `get-state` and
  `dumpsys` again and again this way, and so does the wait for the uiautomator
  server to stop, which asks `ps` every 0.2 seconds. The commands of an op are
  never counted, so each id in an op's `adb` names one command.

A keyed hash is the first 32 hex digits of the HMAC-SHA256 of the value with
the host's key. The same number gives the same hash on one host, so an
operator who holds the key finds every record that names it. Someone without
the key cannot hash a list of numbers to find one. With no
`audit.hashKeyFile`, the owner picks a random key at each start and logs
that a hash matches only records since that start.

The owner writes each record before it answers the request, so an answer that
a caller saw always has its record. The adb commands run in threads, so the
owner numbers and chains one record at a time. It writes the record to two
places:

- `/var/lib/puppetroid/audit/metadata-YYYY-MM.jsonl`, by the month of
  `time` in UTC. Only the owner's user can read it. One thread writes the
  file. It appends the records that wait for it, in the order of their ids,
  with one write, and then calls `fsync` once. When the write or the
  `fsync` fails, the thread cuts the file back to its size before the
  write, so a full disk leaves no part of a record in the file. The answer
  to a request waits until that thread has written the request's record.
  The owner's event loop does not wait for the disk, so the record of one
  adapter does not delay the op of another. The first record of a month
  deletes the files of months more than three months before it, so in
  December the files of September to December remain. `prev` links the
  first record of a month to the last one of the month before.
- journald, as `MESSAGE` with `SYSLOG_IDENTIFIER=puppetroid-audit`. The
  hosts' fluent-bit forwards `MESSAGE` and a few other fields, so the whole
  record must sit in `MESSAGE`. The owner writes one datagram to
  `/run/systemd/journal/socket` in journald's native protocol. That needs
  neither a process per record, as `systemd-cat` would, nor a library. The
  owner does not wait for journald. A datagram that journald's queue has no
  room for is a record that could not be written there.

The owner does not wait for journald with its log lines either, and neither do
the services of the chat adapters, the call service and the audio helper. Each
of them writes a log line to its standard error, which journald reads from a
stream socket, in one `pwritev2` call with `RWF_NOWAIT`. A line that the
socket has no room for is dropped. The next line that the socket takes follows
a line that says how many lines were dropped. When the socket takes only a
part of a line, the rest of that line goes out before any later line, and a
line that arrives before then is dropped. Three kinds of output on the same
standard error still wait for journald: a traceback that Python prints, an
exception that asyncio reports because no code handled it, and the output of
the adb server, which inherits the owner's standard error. Only a socket or a
pipe is written without waiting. A regular file or a terminal gets a write
that waits, since a file system may answer `RWF_NOWAIT` with "try again" for a
write it would only delay, and the line would be lost. So does every file on a
system without `RWF_NOWAIT`, such as macOS.

A line that is removed or changed breaks the chain at the record after it.
The last line of the newest file has no record after it, so only the owner,
which holds the last record it wrote, sees its removal, and only until it
restarts. A power loss can cut the last record short. When the newest file
ends in a line that is not a record, the owner cuts that line off, logs how
many bytes it dropped, and goes on from the record before it, so a lost power
supply does not keep the phone's adapters down. Root on the host can still
reach the adb server's socket and stop the owner, and the records show such
an act only as a gap. [What the host's operator adds](#what-the-hosts-operator-adds)
says what closes that gap from outside.

#### When the file cannot be written

A record that journald does not take is still written to the file, and the
owner logs the failure. The owner never waits for journald, and a full
journal refuses nothing.

While the month's file takes no record, for example on a full disk, the owner
refuses each new request for an op that takes the write turn, writes the
screen, or acts on a channel:

| Kind | Ops |
| --- | --- |
| Takes the write turn | `lease.open`, `device.reconcile`, `device.shell`, `notifications.act` |
| Writes the screen, inside a lease or with `seen` | `app.start`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` |
| Acts on a channel | Every op with a claim: `notifications.reply`, `notifications.act`, `sms.send`, `call.answer`, `call.end`, `call.audio` |

The error is `audit unavailable:` and the error of the file, and the owner
refuses the op before it takes the turn or sends anything to the phone. The
refusal writes its record like any other refusal. Every other op stays open,
`screen.read`, `screen.wait`, `screen.info`, `screen.toast` and
`lease.close` among them, so a lease that
was open can still read the screen and give the turn back. An op that the
owner admitted before the file failed cannot be undone. It runs to its end
and gets its answer.

The state starts when a write to the file fails, and it ends at the next
record that the file takes. Every request writes a record, a refused one
included, so the record of the first request after the disk has room again
ends the state. That request is still answered by the state that it met. The
owner logs one line when the state starts and one when it ends, and each
device's `status.json` shows the state. The file takes no record while its
file system has no free block, even one that would fit in the free end of
the file's last block, so a short record cannot end the state on a full disk
and let an op that acts run without room for its own record. The periodic
reconcile run and the return to `idleScreen` after a lease are not
requests, and they still run while the file fails.

A record that the file did not take is missing from it, and the ids go on in
the owner. `audit.verify` names the first missing id as the break, and the
journal holds the missing records when journald took them.

#### What the host's operator adds

The owner records what goes through it and writes the record to two places on
the host. It does not decide where a record goes from there, how long it
stays, or who reads it, and it cannot see what does not go through it. A host
keeps the audit's promises only when its operator adds these:

- **A copy on another host.** Root on the phone's host can rewrite the files
  and the chain with them, since the chain has no key. Ship the journal, at
  least the lines with `SYSLOG_IDENTIFIER=puppetroid-audit`, to a log store on
  another host that root on the phone's host cannot change, and keep it as
  long as the audit must answer for. Match the owner's unit as well as the
  identifier: any process on the host may log under that identifier, and only
  the unit, which journald sets, tells the owner's lines apart.
- **The hash key.** Without `puppetroid.audit.hashKeyFile`, the owner picks a
  new key at each start, so a number's hash before a restart does not match
  its hash after, and `audit find` finds only records since the last start.
- **The paths around the owner.** Root's logins and sudo, and any use of the
  adb server's socket by root, never reach the owner. The host's own logs of
  logins and sudo are the record of them; keep them with the audit's copy.
  Give the people who look at the phone the operators' role, so their work
  goes through the owner and needs no root.
- **Watching the record itself.** A host that keeps the copy can tell when the
  owner runs but writes nothing, since each reconcile run writes two records,
  and when ids are missing from the copy.

#### Checking the audit

Only the owner's user reads the files, and the hash key is a credential of
the owner's unit. Two ops let root and the operators check the files and
search them through the owner, so the files and the key stay closed to
everyone else. A group that could read them would let an operator read
every record and the key itself, and hash numbers without a record of it.
Through the owner, each check and each search is a record. Only a CLI peer
gets an answer, and an adapter gets an error.

| Op | Arguments | Result |
| --- | --- | --- |
| `audit.verify` | None | `intact`: whether the chain holds. When it holds, `first` and `last`, the first and the last id in the files, and `deleted_before`, whether the first record follows a month that the retention deleted. When it does not, `id`, the first id that was removed or changed, and `why` |
| `audit.find` | `value`: a number or a text | `hash`: the keyed hash of `value`. `found`: the number of records that name it. Before the result, an event `{"event": "record", "line": …}` for each record, with its line as the file holds it |

- `audit.verify` reads the files of the months kept, in order, up to the
  record that the owner wrote last when the request came, and checks that line
  against that record too. A record whose `prev` is not the hash of the line
  before it shows that the line before it was changed, when the two ids follow
  each other, or else that the ids between them are missing. A line that is
  not a JSON record is named by the id after the last good one. When it is the
  first line of the files, no good one comes before it, and `id` is null.
- The first record in the files points to a line that the retention deleted.
  That is no break when the record lies in the oldest month that the
  retention keeps, the third month before the newest file. In a later month
  it is a break, because the retention keeps the month of the line that it
  points to. So when the owner wrote nothing in the oldest month that the
  retention keeps, the start of the files shows a break until that month
  ages out. A cut of the first lines of the
  oldest file looks the same as the retention, and `audit.verify` cannot
  tell the two apart.
- `audit.find` hashes `value` as a record does and returns each line in
  which that hash stands as a JSON string, in any field: the `address` of
  `sms.send`, the `text` of a reply or of typed text, a selector, or a word of
  an adb command. A number finds the `sms.send` records to it and the `call`
  records of its calls. A reply
  through a notification names the notification's `key` and the text, not
  the chat, so its text finds it and a chat ID does not.
- The record of `audit.find` holds `value` as its keyed hash, like a private
  argument of any op, so a later search for the same value lists the searches
  before it. `puppetroid audit find` reads the value on standard input, so it
  stays out of shell history and the process list.
- Both ops read the files in a thread, and the socket goes on serving while
  they run.

### Adapters

An adapter is a separate process, not a plugin of the owner. App parsers break
when the app changes its format, and a break in one adapter must not stop
reconcile or another adapter. As a separate process, an adapter also picks its
own language and dependencies, restarts alone, and can reach only its own
device.

An adapter has these duties:

- It declares the device state it needs in `requires` and never changes that
  state itself, because the owner would revert the change.
- It calls `device.wait_ready` before it uses the phone.
- It checks the state inside its app, such as a login, and sends the result
  with `health.report`.
- It changes the screen only inside a lease, which it keeps short, or with
  `seen` outside one. A [macro](#a-macro) opens its own lease.
- It acknowledges a notification only after it stored what it needs.

What an adapter offers its consumers is not part of this design. The contract
names operations of a phone, not of a messenger. A messenger that replies through
notifications and an SMS adapter that can write to any number share no useful
send operation.

An adapter of an app lives in its own repository, which holds its own
design and its parser for that app. The SMS adapter `puppetroid-sms` needs
no parser, so it lives in this repository. `puppetroid-adapter` gives an
adapter these libraries beside [macros](#a-macro):

- `puppetroid.adapter.notifications` subscribes to the notifications of the
  adapter's packages, connects again after a lost link, and acknowledges a
  notification when the adapter says it stored it.
- `puppetroid.adapter.sms` reads the phone's SMS store, follows its new
  rows, and sends an SMS. See [SMS ops](#sms-ops).
- `puppetroid.adapter.calls` follows the phone's calls, answers one, ends
  one, and carries its audio. See [Call ops](#call-ops) and
  [The audio of a call](#the-audio-of-a-call).
- `puppetroid.adapter.mcp` serves a list of tools over MCP. See
  [the MCP adapter](#the-mcp-adapter).
- `puppetroid.adapter.stderr` writes a log line to standard error without
  waiting for its reader.
- `puppetroid.adapter.testing` has a fake owner for the adapter's tests. See
  [Testing an adapter](#testing-an-adapter).

The libraries know nothing of chats, so an adapter that only records
notifications uses one alone. An adapter that serves chats can take its
store, its API, and its CLI from [the chat core](chat.md), which
`puppetroid-adapter` also holds. The core's notification channel sits on
the notifications library, and its SMS channel on the SMS library.

#### A macro

An adapter with [`grants`](#adapter-options) writes a macro as a function that
opens the grant's lease with `screen` of its connection:

```python
phone = await puppetroid.adapter.connect("messenger")
async with phone.screen("send") as d:
    await d.app_start("com.example.messenger")
    await d(resourceId="message").set_text("...")
    await d(resourceId="submit_button").click()
```

`d` has the functions of [`puppetroid run`](#run), and each one is awaited,
`count`, `info`, `last_toast` and `exists` too. One implementation,
[`adapter/screen.py`](../src/puppetroid/adapter/screen.py), serves both. It
puts `<app>:id/` in front of each `resourceId` without a colon, so a macro
names an ID as the adapter's file does. An ID with its package, such as
`android:id/content`, stays as it is.

`screen` takes `timeout` and `wait` of `lease.open`. It connects to the owner
again for each block, so the lease ends with the block in every case: after an
error, after a cancellation, and when the adapter dies. A task that is
cancelled while it waits for the turn gives up its place. Two blocks of one
adapter wait for each other, and the adapter's own connection keeps its
events.

An op that the grant does not cover raises `puppetroid.adapter.Refused` with
the owner's error. A write whose outcome is not `done`, and a read that ended
with `outside_grant`, raise `puppetroid.adapter.screen.Failed`. The functions
that a grant never covers, such as `d.click(x, y)` and `d.swipe`, are there
and are refused.

#### Testing an adapter

[adapters.md](adapters.md) leads from an empty directory to an adapter with one
macro and one test. `FakeOwner` of
[`adapter/testing.py`](../src/puppetroid/adapter/testing.py) listens on a unix
socket, so a test runs the adapter as it is, also as a process of its own. It
reads the adapter's `puppetroid.toml`, and it shares these parts with the owner:

| Part | Module of the adapter package |
| --- | --- |
| The decision and its errors | `access.py`, with the peers and claims of `contract/public/owner.json` |
| The checks of a request and its arguments, with their errors | `request.py` |
| The search for a node, and `no_match`, `ambiguous` and `disabled` | `nodes.py` |
| The rules for a package, a resource ID and a grant | `rights.py` |

The rest is the fake's own: the turn, the timeout of a lease, the rule for the
app in front, and the screens, which a test writes. `tests/test_adapter_testing.py`
sends the requests of the grant's tests to the fake and to an owner over a fake
phone, and compares the answers.

The fake serves an adapter whose rights stand in the file. It has no call ops, no
whole screen, no `seen`, no popups and no audit. The errors of a companion link
that is down and of a part that cannot be read have the owner's `reason` and a
text of their own.

### The MCP adapter

`puppetroid adapter-mcp` lets an agent read and drive the screen of one
device over MCP. It is an adapter like any other: it runs as its own user,
says `hello` with its name, and its `requires` sets `screen`. It holds no
lease. Each tool call is one op, run [outside a lease](#a-phone-op-outside-a-lease),
and one audit record of `adapter:<name>` whose `ref` is
`<client>:<JSON-RPC id>`.

The tools carry the names of the functions of [`puppetroid run`](#run), and
the selectors their keys: `text`, `description`, `resourceId`,
`className`, `packageName`, `instance`, and `within` for a selector of a
node around it.

| Tool | Op |
| --- | --- |
| `nodes` | `screen.read` with `all`, shown as lines, see below. `within` reads under a node |
| `click`, `long_click` | `input.tap`, by `ref` or by selector |
| `set_text` | `input.text`, by `ref` or by selector. `text` is what goes in, so a selector names the field by its other keys |
| `wait` | `screen.wait`, present or with `exists` false absent, for `timeout` seconds, 10 by default |
| `wait_idle` | `screen.wait` until `idle`, for `timeout` seconds, 10 by default. The answer is `at rest` or `still changing` |
| `scroll` | `screen.scroll`. `container` is the selector of the list, `direction` is `vertical` or `horizontal`, and the other keys name the target. The answer is `in view` or `not in view` |
| `swipe` | `input.swipe` with `direction`, by `ref` or by selector. The owner picks the points inside the node |
| `press` | `input.key` |
| `info` | `screen.info`, shown as `<width>x<height>, rotation <n>, <package> in front`. It shows no screen |
| `app_start` | `app.start`, with `package_name` as `package` and `url` |

No tool taps or swipes by point, and no answer shows a bound. A popup that
closes on its own does not move the version, and a tap at its old point
lands on what lies under it. A selector that no longer matches fails with
`no_match` and touches nothing.
No tool reaches `device.shell`, and the owner refuses that op to every
adapter. No tool reads a toast. The server that a tool call starts has seen
none, see [Phone ops](#phone-ops).

Each write tool, `click`, `long_click`, `set_text`, `scroll`, `swipe`, `press`
and `app_start`, sends `then` `read`, and its answer is `done`, or `in view` or
`not in view` for `scroll`, then the screen after it. The whole screen is
`Screen <name> after it, at rest:` or `Screen <name> after it, still
changing:` and the lines of `nodes`. A write that failed shows its reason and then the
whole screen. The tools have no way to turn the read off. An agent reads
after each write anyway, and the read inside the write saves it a tool
call, a model turn and a start of the server. Its price is the quiet second
at the end of each write, on a screen at rest too. In the `mcp` check, a `click`
that shows the screen after it took 2.3 s at the median. The three calls `click`,
`wait_idle` and `nodes` took 3.5 to 3.7 s, and `click` and `nodes` without the
wait 1.8 to 1.9 s. With `serverIdle` at 10, a `click` took 1.4 s.

Every answer that shows a screen names it with five letters: `nodes` opens
with `Screen gvkqt:`, and a write answers `done. Screen mzhwp after it, at
rest:`. Each write tool requires the argument `screen`, the name of the
screen that the agent acts on. The adapter keeps, for each client, the last
64 screens it showed by their names: the owner's `version`, the `package`,
and the lines when the agent saw them all. A write sends the version of the
screen it names as [`seen`](#a-phone-op-outside-a-lease), and the owner
decides whether it still holds. An agent works so:

```text
nodes {}
  Screen gvkqt:
  text "장바구니"
  button "주문" [1]
click {"screen": "gvkqt", "ref": 1}
  done. Screen mzhwp after it, at rest:
  text "주문이 끝났습니다"
  button "확인" [2]
click {"screen": "mzhwp", "ref": 2}
```

The name goes through the agent because only the agent knows which answers
reached its conversation. The adapter kept the version of each client's last
read before, and passed it by itself. It moved that version when the owner
answered, not when the agent had the answer. An agent that gave up on a slow
tap and sent it again tapped twice, the second time on a screen it had never
seen, and a second conversation on the same token could write without a read.
MCP 2026-07-28 asks for the same: state that spans requests is named by an
identifier that the client passes on each request, and a server is ready for
requests of several conversations.

- A tap whose answer was lost leaves the agent with the old name. The same
  tap with that name is `stale` once the first one ran, so it is safe to
  repeat: two writes never run on one screen. The retry waits for the turn
  while the first one still runs.
- Conversations that share a client share its table, and none learns a name
  of another. A write of one makes the screens of the others `stale`.
- A name that is missing, mistyped, dropped from the table, of another
  client or from before a restart of the adapter fails in the adapter with a
  text that says to read with `nodes`. No op runs. The letters are random,
  from 19 consonants, about 2.5 million names. A counter would give an old
  name to a new screen after a restart, and an agent could guess the name in
  an answer it did not get.
- `wait`, `wait_idle` and `info` show no screen, so they give no name. The
  name the agent has stays good after them, because they write nothing.
- A `stale` answer without a `popup`, a write of `unknown` outcome and a write
  whose screen was not read give no name, and their text says to call `nodes`.
  A write that failed shows the screen and its new name.

A write that succeeded shows only the lines that changed since the screen it
names, as Playwright's MCP server and agent-browser do for a page. The
adapter compares the lines of the two screens by their text. The text of a
line holds its ref, and a node keeps its ref from read to read, so a line
that did not change reads the same. The answer is one of these:

- `Screen mzhwp after it, at rest, shows the same lines as screen gvkqt.`
  when no line changed.
- `Screen mzhwp after it, at rest, as changes since screen gvkqt (- gone,
  + new; 14 other lines unchanged):` and a line `- ` or `+ ` for
  each line gone or new, in the order of the screens, when that answer takes
  at most half the characters of the whole screen's answer.
- The whole screen in every other case.

The whole screen also comes back when the agent did not see all lines of the
screen it names: after `nodes` `within` a node, which showed only a part, and
after a screen that the budget cut, whose middle lines the agent never saw.
It comes back after a write that failed. Because the named screen fits the
budget and the changes take at most half of the answer, the changes are
shorter than the lines the two screens share, and they always fit the
budget too. It comes back when the app in
front changed, by the `package` of the read. The package costs nothing,
because the dump names it, where `screen.info` would be another op and
could see another window than the read. A write with `full` `true` shows the
whole screen too. On the shop screen of the unit tests, a tap on its switch
answers 148 characters in place of 380, and a tap that opens the notes screen
changes 23 lines and answers the whole screen, 149 characters.

A screen too large for the answer is not read, and the text says to read a
part with `nodes` `within`. A `stale` without `popup` fails with a text that
says that another write ran, maybe the agent's own whose answer it did not
get. A `stale` with `popup` says instead that the owner closed that known
popup and the write did not run, and shows the screen after the popup closed
under a new name. A failed op is a tool result with `isError`, so the model
reads it. The version stays inside the adapter.

`nodes` shows the screen the way browser agents show a page: Playwright's
AI snapshot, agent-browser and browser-use. Each line is a role, a name in
quotes, a ref in brackets, and the states that are not the default. Part of
the shop screen of the unit tests:

```text
text "가게"
button "장바구니" [1]
text "3"
button [2] hint=menu
textbox [4] hint=query
button "사과 한 상자 12,000원" [5]
button "찜" [6]
switch "알림" [8] checked
button "홈" [9] selected
button "결제" [11] disabled
image "오늘의 할인"
```

The adapter builds the lines from the nodes of `screen.read`, in document
order, and from their `parent`:

- A node of zero size has no line.
- A node acts when it is clickable, long-clickable or checkable, or its
  class ends in `EditText`. Such a node has a ref and a line with the role
  `textbox` for an `EditText`, `switch` for a class with `Switch` in its
  name, `checkbox` for another checkable node, and `button` for the rest.
- A node's own name is its text and its description, joined by a space when
  both are set and differ. A node that acts and has no name of its own is
  named by the names of the nodes inside it, up to the next node inside it
  that acts, and those nodes have no line of their own.
- A name inside a node that acts and has a name of its own keeps its line,
  as the `3` on the cart above does, unless the outer name holds it.
- Any other node with a name has a line with the role `image` for a class
  that ends in `ImageView` and `text` for the rest. A node with neither a
  name nor a way to act has no line.
- `hint=` gives the resource ID without its package, and only on a node
  that acts and has no name.
- A name longer than 80 characters is cut to 79 and `…`.
- The states are `checked`, `selected` and `disabled`.

A screen whose lines take more than 3000 characters keeps the lines of its first
2400 characters and of its last 600, as browser-use cuts a page at 3000
characters, and between them a line that says how many lines it left out and to
read them with `nodes` `within` a node that holds them. A read within a node has
the same budget. Three screens of a real phone were rendered: a map app's
booking page, a saved list in it, and a shopping app's home. The largest took
963 characters in 50 lines, so a screen of a native app fits with room; a long
web page or a dense list is cut.

While a dialog is up, a read shows the dialog alone, as agent-browser shows
only the topmost modal. This takes no call of its own. The server's
`dumpWindowHierarchy` with `rootInActive` dumps only the root of the active
window, the window that holds the input focus, and a dialog takes the focus
from the screen behind it. In the `mcp` check, the test app's notice dialog
read as two lines, `text "새 소식이 있습니다"` and `button "닫기"`, with no
line of the screen behind it, and a tap on `닫기` showed that screen again.
`dumpsys window` names the same focused window and took 155 to 177 ms on the
real phone, so the owner does not run it. A sheet or a menu that opens a
window of its own takes the focus the same way. One drawn inside the app's
window shows with the screen around it, and a popup that takes no focus, such
as a tooltip, does not show at all.

`click`, `long_click`, `set_text` and `swipe` take `ref` in place of a
selector, and a ref with any key of a selector fails. The adapter keeps, for each client, a
table from the identity of a node to its ref. The identity is a selector: the
node's `text`, `desc`, `res_id` and `class` that are set, `within` each node
above it that has a text, a description or a resource ID, the nearest first.
A read gives each node that acts the ref of its identity, or the next number
when the table lacks it, so a node keeps its ref while later reads show the
same identity, and a number never goes to another identity. Numbers start at
1 for each client and only grow. A write by ref sends the identity as its
selector. The owner finds the node as it finds any selector and acts only on
one match, so a ref whose node left the screen fails with `no_match` and taps
nothing, and one whose identity now names two nodes fails with `ambiguous`.
A ref is a name for an identity and not for a place on one screen, so it is
kept per client and holds across the screens. The screen that a write names
decides whether the write runs, and the ref only which node it reaches: with
an old screen the write is `stale` and taps nothing, and with the newest one
the ref still names the identity that its line showed.

A node that acts and whose identity names more than one node of the screen
read takes its ref from a text inside it. This is the clickable row of a list
that the screen names by the texts inside it: its identity is no more than
its class and the named nodes above it, which every row of the list shares.
Its ref is the identity of the first node inside it, in document order, that
has a text or a description, whose identity names it alone on the screen,
and whose tap only the row receives: the node is not clickable,
long-clickable or checkable and is no `EditText`, no such node lies between
it and the row, it has a size, and its centre lies within the row. A write by
that ref sends the text's identity; the owner taps the centre of the text,
and Android hands a touch that the text does not take to the row, the
nearest node above it that takes touches. The line still names the row,
`button "1개 우유" [1]`, so the agent sees the row it taps. An `EditText` and
a disabled node take no ref from a text inside them: `set_text` would write
into the text, and the owner, which refuses a disabled node, would see only
the enabled text. A row with no such text gets no ref, and its line shows no
number, so the agent names it by a selector. When the text has left the
screen at the write, the owner answers `no_match`, and when another node now
has the same identity, `ambiguous`, so a row's ref taps nothing then, like
any other ref.

The adapter never sends `index` for a ref. It would count on the
screen the agent read, while the owner counts on the screen at the write; a
node that an app adds between them moves no version, shifts the count onto
another node, and leaves no second match for the owner to refuse. For the
same reason a read within a selector that has `instance` gives no refs. On
those three real screens, 62 of the 71 nodes that act have a ref: 29 by
their own identity and 33 by a text inside them. Of the other 9, 4 are a
second node of the same text and 5 are a row with no text inside it.

Within one screen, the owner and the server count `instance` in the same
order. The dump and the server's search both walk the visible nodes under
the root of the active window, depth first, and since u2-0.5.5 the server's
`instance` picks exactly the nth match, also of a `within`. The mcp VM check
taps the `instance` that an `ambiguous` answer lists and checks which node it
reached. The two differ only where the dump rewrites a text: a node with a
range shows its current value as its text, and a character that XML forbids
becomes a dot, so a selector by such a text matches in the dump but not on
the server.

A read within a node puts its `within` under each identity, so the identity
names the node on the whole screen too. The adapter does not see the nodes
above such a read, so the same node may have another ref in a read of the
whole screen.

The table holds 4096 identities. Each read moves the identities it shows to
the end, and the oldest leave first. A ref that the table lacks, one never
shown or one that left it, fails with a text that says to read again, and its
number is not given again. A node whose line the budget leaves out still
has its ref in the table, and the next read within a node shows it.

A selector that names several nodes fails with `ambiguous`, and the text
lists each match as such a line without a ref, led by the `instance` that
names it. The screen after the write follows, as after every write tool:

```text
input.tap failed: ambiguous: the selector names 2 nodes. Add instance, or within a node that holds only one.
instance=0: button "지우기"
instance=1: button "지우기"
Screen mzhwp after it, at rest:
text "장보기"
```

A simpler form, with a line for each node's class and fields, took 84 to 86
percent fewer tokens than `screen.read` on three screens of the emulator. The
lines above take 31 and 44 percent of its characters on the two screens of the
unit tests, and 21, 25 and 11 percent on the three real screens, 17 percent
together, with 0 of 99 visible names lost. The role and the ref of each node that
acts now weigh as much as the names.

The transport is MCP's Streamable HTTP, with one JSON answer per POST to
`/mcp` and no event stream and no session. It speaks 2026-07-28, where each
request stands alone, and the versions of the `initialize` handshake,
2024-11-05 to 2025-11-25. A request whose `_meta` names its protocol
version, or whose `MCP-Protocol-Version` header names no version of the
handshake, is of 2026-07-28. Its headers `MCP-Protocol-Version`,
`Mcp-Method` and, for `tools/call`, `Mcp-Name` must repeat its body, or it
is refused with 400 and runs nothing. `server/discover` gives such a client
the versions, the capabilities and the instructions that `initialize`
gives the others, and an `Mcp-Session-Id` header is ignored. The refs and
the screens of a client are kept under its token and not under a session, so
both kinds of client keep them across requests. Each client sends
a bearer token, and the adapter keeps only its SHA-256, as the chat API does.
A request with an `Origin` header is refused, so a web page cannot reach the
endpoint. It runs on Python's standard library.

The protocol is `puppetroid.adapter.mcp`, apart from the screen's tools, so
any adapter can serve MCP. A tool there is a name, a description, the schema of
its arguments, and a function that returns the result of a call. `answer`
takes the client, the headers and the body of one request, the instructions
and the tools, and returns the status and the JSON to send. It knows no HTTP
server, so an adapter with a server of its own calls it from a route, and it
may pass each client other tools. `Server` is the HTTP server for an adapter
that has none. The screen's tools are in the puppetroid package and use
`Server`.

These were not chosen:

- The official MCP Python SDK, `mcp` 2.3.0 in nixpkgs. It would bring
  starlette, uvicorn, pydantic, httpx2, pyjwt, cryptography and
  opentelemetry to a package that has no dependency, and its auth is shaped
  for OAuth, so the clients' token hashes would still be code of our own.
  The VM check `mcp` uses its client, which shows that the two agree.
- stdio over SSH, a process per session that the agent's host starts. It
  needs an SSH login for each agent, starts an owner connection per session,
  and has no service that the module declares, unlike the chat adapters.

### Handoff

The handoff is planned. The owner has no handoff ops, no `handoff` or
`returning` state, and no relay yet.

Some work on the phone needs a person: a login that expired, an SMS
verification, a captcha, a dialog that no adapter knows. A handoff moves the
write turn from an adapter to an operator and back. It is a lease whose
holder is a person.

1. An adapter calls `handoff.request` with a reason, or an operator runs
   `puppetroid handoff take <device>` without one. An operator's take
   revokes the adapter's lease, the same way a timeout does.
2. The owner records the handoff and its reason in `status.json`. Telling a
   person about it is the job of a consumer that watches the status, such as
   an alert. The owner sends no notifications.
3. While the handoff lasts, reconcile does not write the device, and the
   owner opens the relay socket of [Remote view](#remote-view). The owner
   turns the panel on and stops checking it, so a person at the phone sees
   what the operator sees.
4. The operator runs `puppetroid handoff return <device>`, or the handoff
   timeout passes. The owner closes the relay and every connection through
   it, stops any scrcpy server left on the phone, and runs reconcile once,
   because the operator may have changed declared state.
5. The adapter gets its turn back. It reads the screen again before it acts,
   because it cannot know what the operator did. The owner does not restore
   `idleScreen` on a return, because the operator may have left the screen
   where the adapter must continue.

`handoff.take` and `handoff.return` are accepted from the users in
`operators`, by `SO_PEERCRED`. The start and the end of the relay of
[Remote view](#remote-view) are audit records, like a maintenance op.

### Remote view

Remote view is planned with the handoff.

An operator sees and controls the screen with scrcpy, unchanged, from another
machine. scrcpy needs an adb server: it pushes its server to the phone and
opens a tunnel through adb. The owner's adb server is private, so during a
handoff the owner opens a relay socket,
`/run/puppetroid/handoff/<device>.sock`, owned by the group
`puppetroid-operators`. The relay copies bytes to the owner's adb server and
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

## Package

The package `puppetroid` holds the owner, the CLI and the MCP adapter of the
screen. The owner runs every effect on the phone: it starts adb, reads and
writes the phone, schedules reconcile, serves the socket, and writes
`status.json`. The other adapters, the call service and the helper of the
audio link are packages of their own, see [the contract](#the-contract). The
Nix module writes what the owner needs, and [systemd and
udev](#systemd-and-udev) lists the rest:

- `/etc/puppetroid/config.json`
- the `puppetroid.service` unit, whose `ExecStart` runs `puppetroid serve`,
  and whose `ExecStartPre` applies the udev rule to the phones that are
  plugged in and signs the companion when a keystore is set
- the udev rule that gives the owner's user access to Android USB devices

The package wraps its executable so that `PATH` starts with the external tools
it calls. On the phone's host it needs no other tool. On an operator's
machine, [Hosts](#hosts) needs that machine's own `ssh`.

One Python source builds the package `puppetroid`. A second package,
`puppetroid-client`, is planned for [Remote view](#remote-view). The two
differ only in the tools on `PATH`, because the host and the operator's
machine run different commands:

| Package | Tools on `PATH` | Used on |
| --- | --- | --- |
| `puppetroid` | adb | The phone's host, where the NixOS module uses it, and the operator's machine, for [Hosts](#hosts) |
| `puppetroid-client`, planned | adb, scrcpy, ssh | The operator's machine, often macOS |

scrcpy brings SDL and FFmpeg, which a headless host does not need. The
host package carries only scrcpy's server jar, for the panel. The planned
`puppetroid view` in the host package fails with a message that names
`puppetroid-client`. The host and the client can run different versions, so
the planned `handoff.take` carries a protocol version and the owner refuses
one it does not know.

## CLI

| Command | What it does |
| --- | --- |
| `puppetroid observe [<device>]` | Prints the current state as JSON in the shape of a declaration: apps with their state, the input method, the panel, Do Not Disturb, and every setting except `global.zen_mode`, which it prints as `dnd`, and `global.zen_mode_config_etag`, which changes with it. Use it as a first draft of a declaration. Runtime permissions cost one `dumpsys package` each, so it prints them only for the packages named with `--package`. It prints no app ops, because adb lists an app's ops only as the whole dump that puppetroid does not read |
| `puppetroid plan [<device>]` | Prints actions and findings. Exits 0 when nothing differs, 2 when something differs, and 1 on error |
| `puppetroid apply [<device>]` | Asks the owner for a reconcile run now, waits for it, and prints its findings. Exits 0 when it converged, 2 when findings are left, and 1 on error |
| `puppetroid access` | Asks the owner for the rights of the adapters and prints one right on each line, such as `messenger on phone1: macro send taps submit_button`. The lines are sorted by adapter, so `diff` compares two outputs. `--config <file>` prints the rights of a `config.json` on this machine, such as one that is not deployed yet, and asks no owner. It reads the rights alone, so the APKs and the credentials that the config names need not exist here. It refuses rights that the owner would refuse |
| `puppetroid status [<device>]` | Planned with the deferred `status` op of [Open decisions](#open-decisions). Prints `status.json` |
| `puppetroid serve` | Runs the owner |
| `puppetroid shell [<device>] -- <argv>`, `puppetroid shell [<device>] < <script>`, `puppetroid shell [<device>] -i -- <argv> < <input>` | Runs one command in the phone's shell through the owner, prints its output, and exits with its status. Without a command, `sh` runs standard input as a script, and with `-i` standard input goes to the command. Without `<device>`, the owner picks its only device. See [Maintenance ops](#maintenance-ops). `--socket` names another socket than `/run/puppetroid/owner.sock` |
| `puppetroid run [<device>] -c <code>`, `puppetroid run [<device>] -f <file>`, `puppetroid run [<device>] < <script>` | Runs a Python script whose functions drive the phone's screen through the owner, inside one lease. Exits 0 when the script ends, 1 when it fails, and with the script's own status when it exits. See [Run](#run) |
| `puppetroid audit verify` | Asks the owner to check the chain of the audit files. Prints the ids that are intact, or the first bad id and why, and exits 0 when the chain holds and 2 when it breaks. `--json` prints the op's result. See [Checking the audit](#checking-the-audit) |
| `puppetroid audit find` | Reads a number or a text on standard input, without echo on a terminal, and asks the owner for the records that name its keyed hash. Prints each record as a line of JSON, and the hash and the number of records on standard error |
| `puppetroid adapter-cli serve <program>`, `puppetroid adapter-cli call <socket> -- <arguments>` | The two ends of an adapter's CLI socket. See [Adapter options](#adapter-options) |
| `puppetroid adapter-mcp <name> --listen <host:port> --client <client>=sha256:<hex>` | Runs [the MCP adapter](#the-mcp-adapter) as the adapter `<name>` |
| `puppetroid <name> <arguments>` | Runs `puppetroid-<name> <arguments>`, the adapter's CLI wrapper that the module puts on the host's PATH, such as `puppetroid kakaotalk chats list`. Any name that is not one of the commands above counts as an adapter's name, so the CLI knows no adapter names, and a name without a wrapper on PATH stops with a message that names `puppetroid-<name>` |
| `puppetroid handoff take <device>`, `puppetroid handoff return <device>` | Planned. Starts and ends a handoff. See [Handoff](#handoff) |
| `puppetroid view <host> <device>` | Planned. Takes a handoff on `<host>` over SSH, which returns the serial, opens the SSH forwards, checks them, and runs scrcpy. When scrcpy exits, it returns the handoff and closes the forwards. If the operator's machine goes away, the handoff timeout returns it. See [Remote view](#remote-view) |

`observe`, `plan`, and `apply` send [device ops](#device-ops-for-the-cli) to
the owner, which reads its own config and records each request in the audit.
Without `<device>` they work on the one device that the owner declares. With
several devices they stop and name them, and with none they say so.

With `--direct`, the CLI talks to the phone itself through the adb server on
adb's default port, which adb starts if none runs, reads the config itself,
and nothing reaches the audit. Direct mode is for macOS, for development, and
for repairing the owner, so it runs only while the owner is stopped:

- Before it reads the config or opens adb, the CLI connects to the owner's
  socket, `/run/puppetroid/owner.sock` or the one `--socket` names. It goes
  on only when the socket is missing or refuses the connection, which means
  that no process listens on it.
- When the connection succeeds, it stops and says to leave out `--direct`.
  When the connection fails another way, such as a permission the user
  lacks, it stops and names the error.
- Only the owner's user and root can create or remove a file in
  `/run/puppetroid`, so a user without those rights cannot make a running
  owner look stopped. A lock the owner holds would tell the same, but the
  owner holds none, and the socket needs no new state.

`--config` defaults to `$PUPPETROID_CONFIG`, then `/etc/puppetroid/config.json`.
`observe`, `plan`, and `apply` take it only with `--direct`, because the
owner reads its own.

`observe`, `plan`, `apply`, `access`, `shell`, `run`, `audit verify`, and
`audit find` take `--socket`. When no owner
answers on the socket, they say that the owner is not running and exit 1.
There is no command that lists records, because the log stack does that.

When the phone answers with text that puppetroid cannot read, such as a
`zen_mode` of `null` or a SurfaceFlinger dump with no display, `observe` and
`plan` print one line and exit 1. `apply` prints the finding `COMMAND_FAILED`
and exits 2, and with `--direct` it prints one line and exits 1.

`plan`, `apply`, and `audit verify` print for people by default and print
JSON with `--json`. `observe` always prints JSON, and with `--json` on one
line.

`puppetroid --help` says what each command and option does and lists the
adapter CLIs it finds on PATH, the executables named `puppetroid-<name>`,
the way `git help` lists external commands. It hides `adapter-cli` and
`adapter-mcp`, which only units and wrappers run. Help reads no `hosts.json`, so it works when
that file is broken. A name that is neither a command nor a wrapper on PATH
stops with a message that lists the commands.

### Run

`puppetroid run` gives an operator the screen, as `shell` gives them the
phone's shell. The script is Python. It runs in the CLI's process, as the
operator, on the host of the owner. The owner runs no one's code: it gets one
`lease.open` and then one op for each function that the script calls.

```sh
puppetroid run -c 'd.app_start("com.example.notes"); d(text="New").click()'
puppetroid run phone -f tap.py
puppetroid run <<'EOF'
d.app_start("com.example.notes")
if d(text="New").wait(timeout=5):
    d(text="New").click()
print(d(className="android.widget.EditText").get_text())
EOF
```

- The script comes from `-c`, from the file of `-f`, or from standard input
  when that is not a terminal. It is at most 16 KiB of UTF-8, the limit of a
  `shell` script. Without a script the CLI stops with a hint, and a script
  that does not parse stops before any lease.
- One run holds [one lease](#a-lease-of-the-cli). It opens the lease with
  the script, which the owner keeps in one `maintenance` record, and sends
  each op with the `ref` `run:<id>` of that record. It closes the lease when
  the script ends, raises, or exits. When the CLI dies, its connection
  closes, and the owner ends the lease.
- The run waits for the write turn without a limit, and an interrupt gives up
  its place. The lease lasts the device's `leaseTimeout`, or the seconds of
  `--lease`, which the owner refuses above the device's `cliLeaseTimeout`. The
  lease's record keeps the length, and the run's record keeps it when
  `--lease` gave it. A run that takes longer loses the lease, and its next
  function fails.
- `d` is the phone. Its functions have the names of
  [uiautomator2](https://github.com/openatx/uiautomator2)'s client, so a
  script written for that client reads the same. The client itself is not
  used, because it reaches the phone through adb, outside the owner.
- Each function sends one op and waits for nothing first. uiautomator2's
  `click` waits up to 20 seconds for its node, which would be two ops. A
  script calls `wait` before a tap on a screen that still loads.
- There is no `d.shell`. A function that would need a shell command is an
  op that the owner lacks, and
  [the control plan](control-plan.md#ops-that-scripts-miss) lists those.

| Function | Op | Result |
| --- | --- | --- |
| `d.app_start(package_name=None, url=None)` | `app.start`, with `package`, `url`, or both | None |
| `d.press(key)` | `input.key` | None. The keys are those of the op |
| `d.click(x, y)`, `d.long_click(x, y)` | `input.tap` at a point in pixels, the second with `long` | None |
| `d.swipe(fx, fy, tx, ty, duration=0.275)` | `input.swipe`, with `duration` in seconds | None |
| `d.nodes(all=False)` | `screen.read` | The nodes, as the op returns them. uiautomator2's `dump_hierarchy` returns XML, so this function has a name of its own |
| `d.info` | `screen.info` | A dict with uiautomator2's keys `displayWidth`, `displayHeight`, `displayRotation` and `currentPackageName`, and no others |
| `d.window_size()` | `screen.info` | `(width, height)` |
| `d.app_current()` | `screen.info` | `{"package": ...}`. uiautomator2 adds `activity`, which the server does not report |
| `d.last_toast` | `screen.toast` | The text of the last toast of this lease, or None |
| `d.wait_idle(timeout=10)` | `screen.wait` until `idle` | Whether the screen came to rest. `timeout` is rounded up to whole seconds. A script calls it after a write where it would sleep |
| `d(...).click()`, `d(...).long_click()` | `input.tap` with the selector | None |
| `d(...).set_text(text)` | `input.text` | None |
| `d(...).wait(exists=True, timeout=10)`, `d(...).wait_gone(timeout=10)` | `screen.wait` until `present` or `absent` | Whether the condition was met. `timeout` is rounded up to whole seconds and is at most the lease's timeout |
| `d(...).exists`, `d(...).exists(timeout=3)` | `screen.wait` until `present`, with a `timeout` of 0 unless one is given | True when a node matches |
| `d(...).count`, `d(...).get_text()` | `screen.wait` until `present` with a `timeout` of 0 | The number of matches, and the text of the first one. `get_text` fails with `no_match` when there is none |
| `d(...).nodes(all=False)` | `screen.read` with the selector as `within` | The nodes under the matches |
| `d(...).child(...)` | None | A selector for a node under this one, which the op gets as `within` |
| `d(...).scroll.to(...)`, `d(...).scroll.horiz.to(...)`, `d(...).scroll.vert.to(...)` | `screen.scroll` with this selector as `container`, the keys of `to` as `target`, and `direction` `horizontal` after `horiz` and `vertical` otherwise | Whether the target is in view at the end |

`d(...)` takes the keys of uiautomator2 and sends the owner's:

| Key of `d(...)` | Field of [a selector](#phone-ops) |
| --- | --- |
| `text` | `text` |
| `description` | `desc` |
| `resourceId` | `res_id` |
| `className` | `class` |
| `packageName` | `package` |
| `instance` | `index` |

Any other key, such as `textContains`, `clickable`, or uiautomator2's
`index`, raises `puppetroid.script.Unsupported` with the key's name before
any op is sent, because the ops match by none of them.

No function sends `then`. uiautomator2's writes return no screen, so a
script written for it reads with `d.nodes()` where it needs one, and a
script that reads nothing after a write would pay the wait for rest on
each of them.

A write whose outcome is not `done` raises `puppetroid.script.Failed`, with
the reason in `reason` and the op's answer in `result`. A request that the
owner refuses, such as a key that `input.key` does not know or an op after
the lease timed out, raises `puppetroid.adapter.Refused`. A script may catch
both. An exception that it does not catch ends the run: the CLI prints the
traceback with the script's line, closes the lease, and exits 1.

### Hosts

An operator runs the same commands on their own machine, such as a Mac
with no phone, and the CLI runs each one on the phone's host over SSH.
Every command then goes through that host's owner, so the audit records it
as the operator's user on that host.

Two files configure the CLI, and they have different owners:

| File | Whose | What it holds |
| --- | --- | --- |
| `/etc/puppetroid/config.json` | The owner's, written by the Nix module | The devices, adapters and operators of this host. `serve` reads it, and so do `observe`, `plan` and `apply` with `--direct` |
| `$XDG_CONFIG_HOME/puppetroid/hosts.json`, by default `~/.config/puppetroid/hosts.json` | The operator's | The hosts the CLI forwards commands to. Only the CLI reads it |

The second file has its own name and shape, so an owner that runs without
NixOS can keep its config under `~/.config/puppetroid/config.json` without
the two being confused:

```json
{ "default": "phone-host", "hosts": { "phone-host": { "ssh": "operator@phone-host.example" } } }
```

- `hosts` maps a name to an object with only `ssh`, the destination that
  `ssh` takes, such as `user@host` or a `Host` of `~/.ssh/config`. A
  destination that starts with `-` is refused, so it cannot pass as an
  option of `ssh`.
- `default`, optional, names one of `hosts`.
- The CLI checks the shape when it reads the file and stops with the path
  and the problem. A missing file is no hosts and no default.

The CLI picks where a command runs before anything else:

1. `--host <name>`, which comes before the command, names a host of the
   file. A name the file lacks stops the CLI with the names it has.
2. Without `--host`, the file's `default`.
3. Without either, or with `--local`, the command runs here, as on the
   phone's host itself.

`access --config` always runs here, because it reads a file of this machine, and
it takes no `--host`. `serve`,
`adapter-cli` and `adapter-mcp` always run here too. The host's units and the
adapters' wrappers start them, and an operator's `hosts.json` on the host
must not send them elsewhere.

On a host, the CLI runs `ssh <destination> puppetroid --local <arguments>`,
with the arguments quoted for the remote shell, so `puppetroid shell --
sh -c 'echo $HOME'` reaches the phone unchanged. `--local` keeps the host
from forwarding the command again when the operator's `hosts.json`
reaches the host too, such as through shared dotfiles. Standard output,
standard error and the exit status of `ssh` are the CLI's own, and `ssh`
exits with 255 when it cannot reach the host. The CLI parses the command
here first, so a usage error stops it before `ssh` runs. It also reads the
input of the commands that take one here, with the same rules as on the
host, and sends it on standard input:

- `shell` sends the script, the input of `-i`, or nothing. Input over
  16 KiB, and a terminal without a command, stop the CLI before `ssh`
  runs.
- `run` reads the script here, from `-c`, from the file of `-f`, or from
  standard input, and sends it on standard input, never as an argument. The
  host runs it against its own owner, so the script reads no file of the
  operator's machine. A script over 16 KiB, and a terminal without a
  script, stop the CLI before `ssh` runs.
- `audit find` reads the value here, without echo on a terminal, and sends
  it on standard input, never as an argument.
- Every other command, and an adapter's name, passes standard input as it
  is.

There is no environment variable for the host, so the file is the one
place that says where commands go.

## systemd and udev

| Piece | What it does |
| --- | --- |
| `puppetroid.service` | Runs `puppetroid serve` as the user `puppetroid`, with `PUPPETROID_UIAUTOMATOR_APK`, `Type=notify`, `RuntimeDirectory=puppetroid`, `StateDirectory=puppetroid`, and `reloadTriggers` on the config JSON. `LoadCredential=` loads each file of [Secrets and credentials](#secrets-and-credentials). Before each start, an `ExecStartPre=` step runs `udevadm trigger` as root for the Android devices that are plugged in, so that the udev rule below holds for them too. With a companion keystore, another one signs the companion |
| `puppetroid-<name>.service` | Runs a chat adapter, an MCP adapter or the call service as its user, after and with `puppetroid.service`. See [Adapter options](#adapter-options) |
| udev rule | Gives the group `puppetroid` access to every Android USB device. The serial is unknown at build time, so one rule matches every Android device, and the owner matches serials at run time. It matches `ID_DEBUG_APPLIANCE=="android"`, which systemd's `70-uaccess.rules` sets from the adb, fastboot and DbC interface classes since systemd 258, so the module keeps no vendor list. The rule goes in `services.udev.extraRules`, which lands after that file. An assertion fails evaluation when `systemd.package` is older than 258 |
| `/run/puppetroid/owner.sock` | Owned by `puppetroid:puppetroid-adapters` with mode 0660. The group holds the adapters' users and nothing else. The owner sets the group itself, from `serve --adapters-group`, and holds it as a supplementary group. With `operators`, an ACL entry also gives the group `puppetroid-operators` read and write. The runtime directory has mode 0751, so a member of either group can pass through it and cannot list it |
| `/run/puppetroid/audio.sock` | Owned by `puppetroid:puppetroid` with mode 0600. With `audioLink.enable`, an `ExecStartPost=` step of the unit adds an ACL entry that gives the helper's user read and write. See [The audio of a call](#the-audio-of-a-call) |
| `puppetroid-audio.service`, `puppetroid-bluealsa.service` | With `audioLink.enable`, the helper and BlueALSA, each with a user of its name, the sandbox of an adapter without the internet, and no capability. BlueALSA also gets the address family `AF_BLUETOOTH`. The helper keeps the controller on while the owner wants the link, which is most of the time, and off otherwise and when it starts. An `ExecStopPost=` step turns it off when the helper ends in any way. Without a controller it waits for one. When BlueZ answers only that it is busy, the helper exits with the status 75, and one more step then restarts BlueZ. Neither unit nor `bluetooth.service` writes a core dump. A deployment that changes BlueZ or BlueALSA restarts the helper too, which would otherwise start them again from their old units |
| `bluetooth.service` | With `audioLink.enable`, on. The controller is not powered at boot, because the helper turns it on. BlueZ runs without Low Energy, with every plugin excluded, `Restart=on-failure` and a watchdog. BlueZ does not search the services of a phone by itself, and an `ExecStopPost=` step turns off each controller that is there. The bus policy lets root, BlueALSA and the helper call BlueZ, and only the helper call BlueALSA, beside the calls of BlueZ to its profile. The same users hear the signals, and nobody else does: root and BlueALSA those of BlueZ, the helper those of both. The build fails when another package of the host names either in a bus policy |
| `puppetroid-<name>-cli.socket`, `puppetroid-<name>-cli@.service` | With `operators`, the CLI socket of a chat adapter or of the call service, and the unit that serves one connection as the adapter's user. It logs each command to the journal as `puppetroid-<name>-cli`. See [Adapter options](#adapter-options) |
| polkit rule | With `operators`, lets the group `puppetroid-operators` start, stop and restart the `puppetroid-<name>.service` of each chat adapter and of the call service, and nothing else |
| `/run/puppetroid/handoff/<device>.sock` | Planned. Exists only during a handoff. Owned by `puppetroid:puppetroid-operators` with mode 0660 |

## Not built yet

These parts are designed above, and no code of them exists:

| Part | Done when |
| --- | --- |
| `device.info` | An adapter reads the battery and the state of the screen without a lease |
| `screen.capture` | See the tasks of [the control plan](control-plan.md#tasks) |
| [Handoff](#handoff), the relay socket, and `puppetroid view` | From another machine, an operator takes a handoff from a test adapter, sees and controls the screen, and returns it. The adapter waits during the handoff and continues after it, and reconcile runs once after the return |
| [Files and shares](#files-and-shares) | A test adapter puts a file of 1 MiB within 10 seconds and shares it to a conversation of the test app, and the app shows the same bytes. A share without a lease and a piece after `last` are refused, and the file is gone after the lease |

[The roadmap](roadmap.md) says what comes next.

## Open decisions

| Decision | Recommendation |
| --- | --- |
| One turn per kind of work | A device has one write turn, which orders reconcile, leases, `device.shell`, `notifications.act`, phone ops outside a lease, and the stop of a warm server. The call ops and the SMS ops take no turn, so a call or a text message does not wait for a screen lease. Another kind of work that needs a turn of its own changes the order rules of [the write turn](#the-write-turn), so the Quint model changes first. Not decided |
| What an adapter may touch | An adapter with [`grants`](#the-screen-of-a-macro) acts in one app, on the IDs that its file lists. Every adapter whose `requires` sets `screen`, such as the MCP adapter, and the CLI can act on the whole screen of its device. A run on a real phone found actions that cannot be taken back: a map app's "전화" button on a place calls the number outside the `calls` claim and its records, and shopping apps have "구매". The operator keeps the capability open for now and has deferred a limit |
| Matching by part of a text | A selector matches whole values. Add a field for a prefix or a pattern when an adapter cannot do without one |
| The number of items in a list | A list can report how many items it holds, which would let an adapter count new rows whose texts are equal. Whether apps report it is not checked. Add a field to a node if they do |
| Media that a notification does not carry | A message with several pictures and a video came without a URI, so [the media of a message](#media-of-a-message) has nothing to read for them. Getting them needs the screen, inside a lease, or a share out of the app. An adapter can tell its client that such a file came, with `not_carried`. Whether to fetch them waits for [KakaoTalk's screen](roadmap.md#kakaotalks-screen) |
| Runs while the audit file fails | The periodic reconcile run and the return to `idleScreen` still write to the phone then, because the owner refuses only requests. Whether they wait too is not decided |
| Finding a reply by its chat | The record of `notifications.reply` holds the notification's `key` and the text, so `audit find` with a chat ID finds nothing. A field that the owner records as a keyed hash would close that. Not decided |
| Handing a claim over at run time | A claim moves only with the config, through a deploy or a reload. Whether a second adapter takes over when the claimant is down is not decided |
| Which apps' media the companion reads | It reads the files of every notification, and the owner drops those that no adapter reads. Sending the companion the packages of `notifications` would save those reads. It would also lose the files that arrive before the first link of a companion that just started. Add it when a phone runs an app that posts large files to no adapter |
| One file in several notifications | An app that lists every unread message posts the same picture again with each new message, and each copy counts toward `media.maxTotalBytes` until its notification is acknowledged. Keeping one copy per URI needs a count of the notifications that name it. Add it if adapters lose files to the total |
| A version floor against an adapter's supported versions | A newer app version satisfies a floor, but an adapter's parser may not read it yet. An adapter may need to declare the range it supports. Not decided |
| What the relay lets through | The relay passes the whole adb server, so an operator in a handoff can reach every phone on the host, and any local user can connect to the handoff's scrcpy port while scrcpy runs. Accept both for now: operators are trusted, and the host serves no other users. Filtering adb requests by serial is possible later. The write turn model assumes that an operator writes only the device of its handoff |
| The handoff timeout | Long enough for an SMS verification. Start with 30 minutes; no number has evidence behind it yet |
| A browser view | An operator with only a phone cannot run scrcpy. A web viewer that the owner runs during a handoff would cover that. Add it if handoffs from a phone become common |
| The default of `leaseTimeout` | 60 seconds, short enough that reconcile is not held off for long. The number has no evidence behind it yet |
| The default of `cliLeaseTimeout` | 600 seconds. A run of one flow in a real app took 58 seconds, so ten times that leaves room for longer flows and still ends a forgotten run within minutes |
| Permissions that overlap app ops | Fail Nix evaluation when one item is declared on both sides. The list of overlapping items does not exist yet |
| adb and uiautomator timeouts | 60 seconds for an adb command, for a call to the uiautomator server, and for its start, 120 for the server's `scrollTo`, and 300 for `install` and for the wait for boot. The numbers have no evidence behind them yet |
| The numbers of the phone ops | A long press holds for 1 second, a wait asks the server every half second, and a swipe lasts at most 10 seconds. The numbers have no evidence behind them yet |
| The package of a node | A selector can match on `package`, and a node in a result does not say its package. `screen.read` names only the package of the first node, which is the app of the window it read. Add the field to a node when an adapter needs it for each |
| The `REVERTED` threshold | Start with 3 consecutive runs. The number has no evidence behind it yet |
| The udev rule | systemd sets `ID_DEBUG_APPLIANCE=android` on a real phone with USB debugging on, and on a host the rule gives the phone the group `puppetroid`. No person joins the group `puppetroid`, so only the owner opens the phone. A person logged in at the host's seat still gets access through uaccess. Closing that needs a rule that runs before `73-seat-late.rules`, which a file in `services.udev.packages` can do. Not decided |
| A person at the phone | With `panel = "off"`, a person who wakes the phone with its power key sees the screen for at most 10 seconds. Using the phone by hand then takes a handoff or `panel = "on"`. Leaving a panel on until the phone sleeps again, or until a time without input, would let a person use it. Not decided |
| A changed Wi-Fi passphrase | adb cannot read it back. Applying every declared network on a start, a connect, or a reload would pick up a new passphrase without storing anything. Not decided |
| Resources that nix-android has and puppetroid lacks | Battery optimization exemptions, default roles, and suspension. Add each when an adapter needs it |
| `status` over `owner.sock` | Deferred. `device.plan` reads the drift now, and `status.json` holds the last run's findings for a reader with access to the owner's state directory. Add the op when an operator needs the last run without reading the phone |
| Fixing values against reverts | This needs a device owner. Installing a small device owner app over adb and running `dpm set-device-owner` is not yet tested |
