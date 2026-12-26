# Reconcile

A reconcile run reads a phone, compares it with the declaration, and applies
what differs.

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
| Dialer role | `cmd role get-role-holders --user 0 android.app.role.DIALER`, when the device declares `calls` or the companion is on the phone | The packages that hold the role, joined by `;`, or an empty line. [If the command is unknown](call-service.md#android-versions), the owner checks that `am get-current-user` returns `0` and reads a package name or `null` from `telecom get-default-dialer`. Checked on API 30, 31, and 34 emulators, and the first command on one Android 14 phone |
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

1. Wait for the device's [write turn](write-turn.md#the-write-turn). The run then keeps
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
  when a count grows. See [The socket](owner.md#the-socket).
- `"audit": "unavailable"` and `auditError`, the error of the audit file,
  while the owner cannot write that file. The owner rewrites the file when
  the state starts and when it ends. See
  [When the file cannot be written](audit.md#when-the-file-cannot-be-written).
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
