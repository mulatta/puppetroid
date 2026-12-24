# The declaration

A host declares its phones under `puppetroid.devices` and the host's own
settings under `puppetroid`.
[Set up a host and a phone](../guide/host-and-phone.md) shows a whole
declaration and the secrets that it names.

## Device options

| Option | Rule |
| --- | --- |
| `unlistedApps` | What to do with apps that the declaration does not list. `keep`, the default, leaves them. `remove` uninstalls the third-party apps among them, the ones that `pm list packages -3` lists. It never touches a system app, and it keeps every package under `apps`, whatever its `state`, the package of the input method, and every package that `keepApps` matches |
| `keepApps` | A list of patterns of third-party apps that `unlistedApps = "remove"` leaves on the phone, such as apps that a person installs from the store. A pattern is a package name, such as `com.example.maps`, or a package name and `.*`, such as `com.example.shop.*`, which matches every package whose name starts with `com.example.shop.`. That pattern keeps `com.example.shop.app`, and it does not keep `com.example.shop` or `com.example.shopping`. Any other pattern fails evaluation and parsing. Wildcards elsewhere in a name would match apps whose names only look alike, while a prefix of whole name segments stays inside one reverse-domain name. A pattern never installs or removes an app, and an app under `apps` follows its `state`. Patterns beside `unlistedApps = "keep"` fail evaluation and parsing, because they would do nothing. An adapter that sets it in `requires` fails evaluation and parsing, because it narrows a removal that the device declares. An adapter that needs an app lists it under `apps` |
| `apps.<pkg>.state` | One of `installed`, `disabled`, or `absent`. A `disabled` app without `apk` that is not on the phone needs nothing. An `absent` app is uninstalled for user 0. `null`, the default, leaves the install alone, so an app listed only for its permissions, app ops, or notifications is neither installed nor removed |
| `apps.<pkg>.apk` | The APK to install. Its versionCode is a floor: an installed version that is equal or newer satisfies it. For an `installed` app without `apk`, puppetroid checks that the app is present and never installs it. An `apk` without a `state` fails evaluation and parsing |
| `apps.<pkg>.permissions.<perm>` | `grant` or `deny`. puppetroid leaves undeclared permissions alone. A granted install-time permission satisfies `grant`. A declaration that would change an install-time permission, or that names a permission the package does not request, gets the finding `NOT_RUNTIME`. When the package is not on the phone and this run does not install it, `deny` needs nothing and `grant` gets the finding `NO_PACKAGE` |
| `apps.<pkg>.appops.uid.<OP>`, `apps.<pkg>.appops.package.<OP>` | App op modes. The UID scope and the package scope are declared apart. `<OP>` is the name that `cmd appops get` prints, such as `RUN_IN_BACKGROUND`, not the `android:` form. When the package is not on the phone and this run does not install it, `ignore`, `deny`, and `default` need nothing, and `allow` and `foreground` get the finding `NO_PACKAGE`. An op that `cmd appops get` cannot read gets `COMMAND_FAILED`, and the rest of the run goes on |
| `apps.<pkg>.popups.<name>` | A popup the app is known to show, with `when`, a node that the popup shows, and `tap`, the node that closes it. Each is one step of a selector: `text`, `desc`, `res_id`, `class`, and `index`. The owner searches both in the app's package. See [Known popups](screen.md#known-popups). An adapter that sets it in `requires` fails evaluation and parsing, because a rule taps on the device for every writer |
| `apps.<pkg>.notifications` | `true` lets adapters receive the app's notifications. `false` is the default. One app with `true` makes the owner install the [companion](companion.md#the-companion) and allow it as a notification listener |
| `settings.<ns>.<key>` | A string value. `ns` is one of `global`, `secure`, or `system`. `global.zen_mode` fails evaluation and parsing, because it never converges. Declare `dnd` instead. See [Types](reconcile.md#types) |
| `inputMethod` | The component name of the default input method |
| `serialFile` | A file outside the store that holds the phone's serial, as `adb devices` prints it. The owner's unit loads it as the credential `serial-<name>`. Without it, the device gets the finding `NO_SERIAL`. An adapter that sets it in `requires` fails evaluation. See [Serial numbers](../guide/host-and-phone.md#serial-numbers) |
| `wifi.<label>.security` | A Wi-Fi network that the phone keeps as a network suggestion: `open`, `owe`, `wpa2`, or `wpa3`. A label matches `[a-z][a-z0-9_]*` |
| `wifi.<label>.ssidFile`, `wifi.<label>.passphraseFile` | Files outside the store that hold the SSID and the passphrase. The owner's unit loads them as the credentials `wifi-<name>-<label>-ssid` and `wifi-<name>-<label>-psk`, so neither enters the repository or the store. `wpa2` and `wpa3` without `passphraseFile` fail evaluation. A label whose credential is missing or empty gets the finding `NO_SECRET`, and then the run removes no network. Once any network is declared, every other network that adb suggested is removed, unless adding a declared one fails in the same run. Networks that a person saved in Settings are left alone |
| `panel` | `on` or `off`. `off` turns the display panel off while Android keeps running and drawing, so a phone that serves as a host's device does not burn in its screen. `null`, the default, leaves the panel alone |
| `dnd` | Do Not Disturb, as `cmd notification set_dnd` names its states: `off`, `priority`, `alarms`, or `none`. `none` silences every notification, alarm, and call, so a phone that only feeds adapters makes no sound. Notification listeners, the companion among them, still receive every notification, and a reply still runs. `null`, the default, leaves Do Not Disturb alone and does not read it |
| `idleScreen` | The screen the owner restores after each lease. `home` presses the home key. `null`, the default, restores nothing. An adapter may set it in `requires` |
| `leaseTimeout` | The longest time in seconds that an adapter may hold the phone with one lease, and the time of a lease that asks for none. The default is 60, and the most is 86400. It belongs to the device, because it bounds how long reconcile is held off. An adapter that sets it in `requires` fails evaluation and parsing |
| `cliLeaseTimeout` | The longest time in seconds that the CLI may ask for with one lease, as [`puppetroid run --lease`](cli.md#run) does. The default is 600, and the most is 86400. A value below `leaseTimeout` counts as `leaseTimeout`. A lease of the CLI that asks for no time still gets `leaseTimeout`. An operator is trusted with the turn, as with `device.shell`, so the CLI may hold it longer than an adapter. An adapter that sets it in `requires` fails evaluation and parsing |
| `audioLink.enable` | `true` gives the calls of the phone audio, over Bluetooth to the host. The owner then keeps the phone connected to the host [all the time](audio-link.md#why-the-link-stays-up), for a phone that nobody calls with by hand. The module then runs BlueZ, BlueALSA and the [helper](calls.md#the-audio-of-a-call), and takes over the host's bus policy for both. It needs `calls`, and one device of a host may set it, because one controller serves one phone. Nix evaluation fails otherwise. `false` is the default. An adapter's `requires` cannot set it |
| `audioLink.name` | The radio name of the host that the phone shows. `puppetroid` by default, so that the host's own name is not sent over the radio |
| `audioLink.wideband` | `true`, the default, lets a call have 16000 samples a second when the phone can. `false` leaves 8000 |
| `serverIdle` | The seconds that the [uiautomator server](screen.md#the-uiautomator-server) keeps running after a [phone op outside a lease](screen.md#a-phone-op-outside-a-lease), so that the next such op of any party skips the start. 0, the default, stops it after each op, as for a phone whose accessibility services must stay bound, because Android unbinds them while the server runs. The most is 86400. It belongs to the device, because one server serves every party, so an adapter that sets it in `requires` fails evaluation and parsing |
| `media.maxFileBytes`, `media.maxTotalBytes`, `media.maxAge` | The bounds on the files that the messages of notifications carry: the largest file that is read, 16777216 bytes by default, which also bounds a part that [`sms.media`](messages.md#sms-ops) reads, the bytes that are kept in all, 67108864 by default, and the seconds that the owner keeps a file, 86400 by default and at most. A file limit above the total fails evaluation and parsing. They belong to the device, because they bound the owner's memory and the phone's storage, so an adapter that sets one in `requires` fails evaluation and parsing. See [Media of a message](messages.md#media-of-a-message) |
| `lockOnUnplug` | `true` locks the phone when it loses USB power. The owner installs the companion, allows it as a notification listener, and makes it a device admin, which the companion uses to lock the screen. See [Locking on unplug](companion.md#locking-on-unplug). `false`, the default, removes that admin. A lock stops nobody unless the phone has a PIN, a pattern, or a password, and puppetroid does not set one |
| `sms` | `true` lets the adapters that require it read the phone's SMS store and send SMS through the [SMS ops](messages.md#sms-ops). The owner installs the [companion](companion.md#the-companion) and grants it `READ_SMS`, `RECEIVE_SMS`, and `SEND_SMS`. `false`, the default, revokes the three whenever the companion is on the phone and the device does not declare `calls`, so a companion keeps none that the declaration does not ask for. With `calls`, Android grants the three with the dialer role, and the owner leaves them. A companion that does not request them gets the finding `NOT_RUNTIME` for each, and a missing one gets `NO_PACKAGE`. Android grants the three only to an app whose installer exempted it from their restriction, and an install through `adb install` does that, so a companion that another installer put on the phone gets `COMMAND_FAILED`. Android ends the companion's process when it revokes one, and the owner opens the link again |
| `calls` | `true` lets the adapters that require it see, answer, and end the phone's calls through the [call ops](calls.md#call-ops). The owner installs the [companion](companion.md#the-companion) and gives it Android's default dialer role, so the phone shows no call screen and no dial pad of its own. Android grants the role's holder the SMS permissions that it requests, see [The dialer role](calls.md#the-dialer-role). `false`, the default, takes the role away from the companion whenever the companion holds it, and Android gives the role back to the phone's own dialer. A dialer role that another app holds is left alone. A companion that Android does not let hold the role gets `COMMAND_FAILED`, and a missing one gets `NO_PACKAGE` |
| `screen` | `true` lets the adapters that require it lease the phone and read and write its screen through `lease.open` and the [phone ops](screen.md#phone-ops). Any number of adapters may require it, and [the write turn](write-turn.md#the-write-turn) lets one of them write at a time. It changes nothing on the phone and needs no companion, and reconcile does not read it. `false` is the default. The CLI leases without it |

Setting values are strings because adb's `settings` stores every value as a
string. Typed options for common settings can come later. Each typed option
lowers to a string setting, the way typed NixOS options sit on top of
`boot.kernel.sysctl`.

A device name matches `[a-z][a-z0-9_]*`. The name is part of the names of the
device's credentials, so it has no hyphen. See
[Secrets and credentials](../guide/host-and-phone.md#secrets-and-credentials).

## Host options

| Option | Rule |
| --- | --- |
| `enable` | Turns on the owner, its socket, and the udev rule |
| `package`, `audioHelper.package` | The package of the owner and the CLI, and the one of the audio link's helper. The flake's module sets both |
| `adbKeyFile` | A file outside the store that holds the private key that the phones authorized, as `adb keygen` writes it. The owner's unit loads it as the credential `adb-key`, and the owner names it to the adb server alone. With `null`, the default, adb makes a key of its own in the owner's home. See [The adb key](../guide/host-and-phone.md#the-adb-key) |
| `audit.hashKeyFile` | A file outside the store that holds the key with which the owner hashes a number or a text in an [audit record](audit.md#the-audit). The owner's unit loads it as the credential `audit-hash-key`. With `null`, the default, the owner picks a random key each time it starts |
| `interval` | Seconds between scheduled reconcile runs. The default is 300 |
| `operators` | Users who work on the phones without root. The module adds them to the group `puppetroid-operators`, writes them to `config.json`, and puts `puppetroid` on the PATH. The owner counts them as [the CLI](owner.md#the-socket), and each chat adapter and the call service open [a CLI socket](adapters.md#adapter-options) to them. An adapter's user is no operator, or Nix evaluation fails |
| `companion.apk` | The unsigned APK of the [companion](companion.md#the-companion). The flake's module sets it to the `companion` package of `x86_64-linux` |
| `uiautomator.apk` | The APK of [the uiautomator server](screen.md#the-uiautomator-server). The flake's module sets it to the `uiautomator` package of `x86_64-linux`. The owner's unit gets its path in `PUPPETROID_UIAUTOMATOR_APK`, also on a machine without adapters, because [the CLI](owner.md#a-lease-of-the-cli) opens leases too |
| `companion.keystoreFile`, `companion.keystorePasswordFile` | The keystore that signs the companion and the file that holds its password. Both are strings outside the store, and both are set or both are `null`. See [The companion's signing key](../guide/host-and-phone.md#the-companions-signing-key). With `null`, the default, the owner has no companion to install, so a device that needs it, for an app's `notifications`, `lockOnUnplug`, `sms` or `calls`, must already have it, or it gets the finding `NOT_INSTALLABLE` |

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
