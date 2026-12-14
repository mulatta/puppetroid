# Design

puppetroid does for Android phones what NixOS does for machines. You declare
a phone's state in Nix. puppetroid converges the phone to that state over adb
and reports every item it could not converge. A service that uses a converged
phone is a workload. puppetroid defines how a workload attaches to a phone.
The logic that drives apps belongs to each workload.

## Scope

puppetroid does these things:

- Converge a phone to its declared apps, permissions, app ops, system
  settings, and input method.
- Record, for each phone, the items it could not converge and the reason for
  each.
- Attach workloads to converged phones. This covers state requirements, start
  order, connection details, and exclusive access.

puppetroid does not do these things:

- Run a server that drives a specific app. A workload does that.
- Serve an HTTP API. A workload that needs HTTP opens its own.
- Explore a phone with an LLM agent. Use phone-harness for that.
- Declare state inside apps, such as a login, in-app settings, or data.
- Wireless adb and a device owner agent. The first version leaves both out.

## Assumptions

- Each managed phone is a dedicated device, not a personal phone.
- Each phone is connected to the host over USB, and USB debugging is
  authorized for the host.
- The first version manages user 0 only.
- The code uses the Python standard library only.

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
  for each call and then exits, so it keeps no state.

Every MDM above uses a device owner agent on the phone that pulls a policy.
puppetroid uses the host to push state over adb. When the phone is a dedicated
device on a USB cable, adb needs no agent app and no factory reset, so adb
fits. No existing tool declares phone state over adb.

puppetroid takes four ideas from AMAPI:

- A state enum for each app.
- Permissions declared as values.
- Non-compliance reported as a path and a reason.
- A record of the config version that was applied.

## Three kinds of phone state

| Kind | Examples | Enforced by | puppetroid |
| --- | --- | --- | --- |
| State that the OS owns | Installed apps, permissions, app ops, system settings | Android system services | Converges it |
| Coupling between OS states | Install before grant, permissions that overlap app ops | The OS | Handles it with apply order and checks at evaluation |
| State inside apps | Login, in-app settings, data | The app | Leaves it alone. A workload checks it |

An app can revert OS state. For example, a keyboard app can make itself the
default input method again. A value that adb sets is not fixed the way a
device owner policy is, so puppetroid cannot prevent the revert. puppetroid
detects it, reports `REVERTED`, and applies that item less often.

## Two layers

The options use two namespaces:

| Layer | Namespace | NixOS counterpart |
| --- | --- | --- |
| Device state | `puppetroid.devices.<name>` | `systemd.services`, `users.users` |
| Services that use a device | `puppetroid.workloads.<name>` | `services.nginx` |

A workload declares the state it needs in `requires`. The module system merges
that state into the declaration of the target device. The device state layer
does not know about workloads. When two workloads require different values for
one item, Nix evaluation fails.

## Nix options

```nix
{ config, pkgs, ... }:
{
  puppetroid.devices.phone1 = {
    serialFile = config.clan.core.vars.generators.puppetroid-phone1.files.serial.path;
    unlistedApps = "keep";
    apps = {
      "com.android.adbkeyboard" = {
        state = "installed";
        apk = pkgs.adbkeyboard;
      };
      "com.example.messenger".state = "installed";
      "com.example.bloat".state = "disabled";
    };
    permissions."com.example.messenger"."android.permission.POST_NOTIFICATIONS" = "grant";
    appops."com.example.messenger".package.RUN_IN_BACKGROUND = "allow";
    settings.global.stay_on_while_plugged_in = "3";
    inputMethod = "com.android.adbkeyboard/.AdbIME";
  };

  puppetroid.workloads.bridge = {
    device = "phone1";
    command = "${pkgs.some-bridge}/bin/bridge";
    requires.apps."com.example.messenger".state = "installed";
  };
}
```

| Option | Rule |
| --- | --- |
| `serialFile` | Path to a file that holds the serial. The value never enters Nix evaluation or the store |
| `unlistedApps` | What to do with apps that the declaration does not list. `keep`, the default, leaves them. `remove` uninstalls them |
| `apps.<pkg>.state` | One of `installed`, `disabled`, or `absent` |
| `apps.<pkg>.apk` | The APK to install. For an `installed` app without `apk`, puppetroid checks that the app is present and never installs it |
| `permissions.<pkg>.<perm>` | `grant` or `deny`. puppetroid leaves undeclared permissions alone |
| `appops.<pkg>.uid.<OP>`, `appops.<pkg>.package.<OP>` | App op modes. The UID scope and the package scope are declared apart |
| `settings.<ns>.<key>` | A string value. `ns` is one of `global`, `secure`, or `system` |
| `inputMethod` | The component name of the default input method |

Setting values are strings because adb's `settings` stores every value as a
string. Typed options for common settings can come later. Each typed option
lowers to a string setting, the way typed NixOS options sit on top of
`boot.kernel.sysctl`.

The module writes these options to `/etc/puppetroid/config.json` with
`pkgs.formats.json`. The file starts with `"version": 1`, and puppetroid
refuses a version it does not know. The flake also exposes the same options
through `lib.evalModules`. On macOS, `nix eval --json` then produces the same
JSON for the CLI.

## Serial numbers

A serial is a device identifier, not a credential. adb authenticates with the
RSA key that the phone authorized, so a serial alone does not connect to a
phone. On the host, every user can read the serial from
`/sys/bus/usb/devices/*/serial`. The place to keep the serial out of is the
source repository where the declaration is committed.

- The serial is a secret clan var. The config JSON holds only the file path.
- puppetroid reads the file at run time.
- Logs and `status.json` name the device, never the serial.

## Library

### Observe commands

adb does not report state as JSON. Each command prints text in its own format.
The formats below were checked on a Samsung phone that runs Android 14
(SDK 34).

| Resource | Command | Format |
| --- | --- | --- |
| Apps and versions | `pm list packages --show-versioncode -U` | `package:<pkg> versionCode:<n> uid:<n>`, one per line |
| Disabled apps | `pm list packages -d` | `package:<pkg>`, one per line |
| Permissions | `dumpsys package <pkg>` | In the `Packages:` block, under `User 0:` and `runtime permissions:`, `<perm>: granted=<bool>, flags=[ ... ]` |
| App ops | `cmd appops get <pkg>`, `cmd appops get <uid>` | `<OP>: <mode>`, one per line. Only the first line has a `Uid mode:` prefix |
| Settings | `settings list <ns>` | `<key>=<value>`, one per line. Split at the first `=` only |
| Input method | `settings get secure default_input_method` | One component name, or `null` |
| Android version | `getprop ro.build.version.sdk` | One number |

The parsers must avoid three traps:

- `dumpsys package <pkg>` prints thousands of lines. The first part is the
  activity, receiver, and service resolver tables. An updated system app
  appears a second time, with its factory image version, in the
  `Hidden system packages:` block. The parser reads the `Packages:` block only.
  It skips `install permissions:`, which are fixed at install time.
- `cmd appops get <pkg>` prints the UID scope block and then the package scope
  block, with no heading between them. The `; time=...` suffix is an access
  record and does not separate the blocks. The parser counts the lines of
  `cmd appops get <uid>` and splits the package output at that count.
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
Permission = NewType("Permission", str)
Namespace = Literal["global", "secure", "system"]
Scope = Literal["uid", "package"]

@dataclass(frozen=True)
class Desired:
    apps: Mapping[Package, AppSpec]
    unlisted: Literal["keep", "remove"]
    permissions: Mapping[tuple[Package, Permission], Literal["grant", "deny"]]
    appops: Mapping[tuple[Package, Scope, str], str]
    settings: Mapping[tuple[Namespace, str], str]
    input_method: str | None

@dataclass(frozen=True)
class Observed:
    sdk: int
    apps: Mapping[Package, AppState]
    permissions: Mapping[tuple[Package, Permission], bool]
    appops: Mapping[tuple[Package, Scope, str], str]
    settings: Mapping[tuple[Namespace, str], str | None]
    input_method: str | None

Action = Install | Uninstall | Enable | Disable | Grant | Revoke | SetAppOp | PutSetting | SetInputMethod

@dataclass(frozen=True)
class Finding:
    path: str
    reason: Reason
    current: str | None
    desired: str | None

def diff(desired: Desired, observed: Observed) -> tuple[list[Action], list[Finding]]: ...
def observe(device: Device) -> Observed: ...
def apply(device: Device, action: Action) -> None: ...
```

- The config JSON, the serial file, and adb output are each parsed once, at
  the boundary. Code inside the boundary uses only the parsed types.
- `diff` is a pure function and never calls adb. It returns an `Action` for
  each difference it can fix and a `Finding` for each difference it cannot.
- `Action` is a closed union. `apply` handles every case with `match`, and ty
  reports a missing case.
- Actions apply in fixed phases: install and enable first, then permissions
  and app ops, then the input method, then settings.

### Reasons

| Reason | Meaning |
| --- | --- |
| `DIFFERS` | The value differs, and this run did not fix it |
| `NOT_INSTALLABLE` | An `installed` app without `apk` is not on the phone |
| `UNSUPPORTED` | This Android version cannot do the action |
| `COMMAND_FAILED` | An adb command exited with an error |
| `REVERTED` | The item differed again on consecutive runs after a successful apply |
| `LOCKED` | Another process held the device lock, so nothing was applied |
| `UNAUTHORIZED` | The phone has not authorized USB debugging for this host |
| `DEVICE_GONE` | The phone is not connected |

## One reconcile run

1. Check that the phone is connected. If the phone is missing or has not
   authorized the host, record that and stop.
2. Read the state, without the lock.
3. Compute `diff`. If there are no actions, record the result and stop.
4. Take the device lock. If the lock is held, record `LOCKED` and stop. Do not
   wait.
5. Apply the actions in order. Record a failed action as `COMMAND_FAILED` and
   go on to the next action.
6. Read the state again and compute `diff` again. Record what still differs.

Each step acts on the phone's current state, not on the record of an earlier
run. So wherever an earlier run stopped, the next run finishes the work.

The result goes to `/var/lib/puppetroid/<name>/status.json`. puppetroid writes
a temporary file and renames it into place, so no half-written file remains.
The file holds:

- The hash of the applied config JSON and the time of the run.
- The `Finding` list.
- A count of consecutive reverts for each item. When a count passes a limit,
  puppetroid reports `REVERTED` and applies that item less often.

## CLI

| Command | What it does |
| --- | --- |
| `puppetroid observe <device>` | Prints the current state as JSON in the shape of a declaration. Use it as a first draft of a declaration |
| `puppetroid plan --config <file> <device>` | Prints actions and findings. Exits 0 when nothing differs, 2 when something differs, and 1 on error |
| `puppetroid apply --config <file> <device>` | Runs reconcile once |
| `puppetroid status [<device>]` | Prints `status.json` |

Every command prints for people by default and prints JSON with `--json`.

## systemd and the workload contract

| Unit | What it does |
| --- | --- |
| `puppetroid-adb.service` | Runs one adb server for the host on a fixed port |
| `puppetroid-attach@<kernel name>.service` | udev starts it when an Android USB device connects. It matches the device's serial against each `serialFile` and starts the reconcile unit of the matching device |
| `puppetroid-reconcile@<name>.service`, `.timer` | Converges one device once. The timer's default interval is 5 minutes |
| `puppetroid-workload-<name>.service` | Runs one workload |

The module does not write a udev rule for each serial, because the serial is
unknown at build time. One rule matches every Android USB device, and the
attach unit matches the serial at run time.

The module gives each workload unit four things:

1. **State requirements.** `requires` is merged into the declaration of the
   target device.
2. **Start order.** The workload starts after the reconcile unit of its
   device.
3. **Connection details.** A small wrapper reads `serialFile`, sets
   `ANDROID_SERIAL`, and runs the command with `ANDROID_ADB_SERVER_PORT`. The
   serial value never appears in the unit definition.
4. **Exclusive access.** Each device has one `/run/puppetroid/<name>.lock`.
   Reconcile holds a `flock` on it while it applies actions. A workload holds
   it while it drives the phone.

A workload checks the state inside apps. At start, the workload checks its own
preconditions, such as a login. If a precondition fails, the workload exits
with an error, and systemd shows the failure.

## Build order

| Step | Content | Done when |
| --- | --- | --- |
| 1 | The `serialFile` and `settings` device options, the types, the `settings` resource, and the CLI | On a real phone, `plan` exits 0 after a second `apply`, and `plan` reports a setting that someone changed on the phone |
| 2 | The app, input method, permission, and app op resources | Each resource passes the same check as step 1. The permission parser passes a test with a `Hidden system packages:` block |
| 3 | The reconcile unit and timer, the attach unit, and `status.json` | A setting that someone changed on the phone returns to the declared value at the next timer run |
| 4 | The `workloads` options, start order, the wrapper, and the lock | A test workload makes an app install through `requires` and starts only after reconcile finishes |
| When needed | A Python helper for workloads: the lock, ADBKeyBoard input, and UI dump parsing | The first real workload shows that it needs the helper |

## Open decisions

| Decision | Recommendation |
| --- | --- |
| When to reinstall after `apk` changes | Read the versionCode with `aapt2` at Nix build time and put it in the config JSON. Reconcile compares numbers only |
| An installed version newer than the declared one | Do not downgrade. Report `DIFFERS`. A downgrade can require wiping app data |
| A workload that holds the lock for a long time | Reconcile does not wait and records `LOCKED` |
| Permissions that overlap app ops | Fail Nix evaluation when one item is declared on both sides. The list of overlapping items does not exist yet |
| The `REVERTED` threshold | Start with 3 consecutive runs. The number has no evidence behind it yet |
| udev and the attach unit | Not yet checked on Android devices |
| Fixing values against reverts | This needs a device owner. Installing a small device owner app over adb and running `dpm set-device-owner` is not yet tested |
