# CLI

| Command | What it does |
| --- | --- |
| `puppetroid observe [<device>]` | Prints the current state as JSON in the shape of a declaration: apps with their state, the input method, the panel, Do Not Disturb, and every setting except `global.zen_mode`, which it prints as `dnd`, and `global.zen_mode_config_etag`, which changes with it. Use it as a first draft of a declaration. Runtime permissions cost one `dumpsys package` each, so it prints them only for the packages named with `--package`. It prints no app ops, because adb lists an app's ops only as the whole dump that puppetroid does not read |
| `puppetroid plan [<device>]` | Prints actions and findings. Exits 0 when nothing differs, 2 when something differs, and 1 on error |
| `puppetroid apply [<device>]` | Asks the owner for a reconcile run now, waits for it, and prints its findings. Exits 0 when it converged, 2 when findings are left, and 1 on error |
| `puppetroid access` | Asks the owner for the rights of the adapters and of the clients and prints one right on each line, such as `messenger on phone1: macro send taps submit_button` and `client agent on phone1: the screen of com.example.shop`. The lines are sorted by adapter and then by client, so `diff` compares two outputs. `--config <file>` prints the rights of a `config.json` on this machine, such as one that is not deployed yet, and asks no owner. It reads the rights alone, so the APKs and the credentials that the config names need not exist here. It refuses rights that the owner would refuse |
| `puppetroid status [<device>]` | Planned with the deferred `status` op of [Open decisions](../plan/open-decisions.md#open-decisions). Prints `status.json` |
| `puppetroid serve` | Runs the owner |
| `puppetroid shell [<device>] -- <argv>`, `puppetroid shell [<device>] < <script>`, `puppetroid shell [<device>] -i -- <argv> < <input>` | Runs one command in the phone's shell through the owner, prints its output, and exits with its status. When the audit could not keep the output, it prints none of it, says so with the status, and exits 1. Without a command, `sh` runs standard input as a script, and with `-i` standard input goes to the command. Without `<device>`, the owner picks its only device. See [Maintenance ops](owner.md#maintenance-ops). `--socket` names another socket than `/run/puppetroid/owner.sock` |
| `puppetroid run [<device>] -c <code>`, `puppetroid run [<device>] -f <file>`, `puppetroid run [<device>] < <script>` | Runs a Python script whose functions drive the phone's screen through the owner, inside one lease. Exits 0 when the script ends, 1 when it fails, and with the script's own status when it exits. See [Run](#run) |
| `puppetroid audit verify` | Asks the owner to check the chain of the audit files. Prints the ids that are intact, or the first bad id and why, and exits 0 when the chain holds and 2 when it breaks. `--json` prints the op's result. See [Checking the audit](audit.md#checking-the-audit) |
| `puppetroid audit find` | Reads a number or a text on standard input, without echo on a terminal, and asks the owner for the records that name its keyed hash. Prints each record as a line of JSON, and the hash and the number of records on standard error |
| `puppetroid audit show <id>` | Asks the owner for the record `<id>` of a screen op, a `puppetroid shell` or a `puppetroid run`, and for what its caller got to see, touched, typed and ran in it, and prints both as JSON, with the output of a shell command. `--picture` prints an SVG instead: the picture that the record gave, or the one that it acted on with the touch drawn over it. When the place of the touch is no longer kept, it says so on standard error and in the drawing. When there is no content, it says why and exits 1. See [The content of an op](audit.md#the-content-of-an-op) |
| `puppetroid adapter-cli serve <program>`, `puppetroid adapter-cli call <socket> -- <arguments>` | The two ends of an adapter's CLI socket. See [Adapter options](adapters.md#adapter-options) |
| `puppetroid adapter-mcp <name> --listen <host:port> --client <client>=sha256:<hex>` | Runs [the MCP adapter](mcp.md#the-mcp-adapter) as the adapter `<name>` |
| `puppetroid <name> <arguments>` | Runs `puppetroid-<name> <arguments>`, the adapter's CLI wrapper that the module puts on the host's PATH, such as `puppetroid kakaotalk chats list`. Any name that is not one of the commands above counts as an adapter's name, so the CLI knows no adapter names, and a name without a wrapper on PATH stops with a message that names `puppetroid-<name>` |
| `puppetroid handoff take <device>`, `puppetroid handoff return <device>` | Planned. Starts and ends a handoff. See [Handoff](../plan/handoff.md#handoff) |
| `puppetroid view <host> <device>` | Planned. Takes a handoff on `<host>` over SSH, which returns the serial, opens the SSH forwards, checks them, and runs scrcpy. When scrcpy exits, it returns the handoff and closes the forwards. If the operator's machine goes away, the handoff timeout returns it. See [Remote view](../plan/handoff.md#remote-view) |

`observe`, `plan`, and `apply` send [device ops](owner.md#device-ops-for-the-cli) to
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

`observe`, `plan`, `apply`, `access`, `shell`, `run`, `audit verify`,
`audit find`, and `audit show` take `--socket`. When no owner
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

## Run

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
- One run holds [one lease](owner.md#a-lease-of-the-cli). It opens the lease with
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
  [the control plan](../plan/screen.md#ops-that-scripts-miss) lists those.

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

| Key of `d(...)` | Field of [a selector](screen.md#phone-ops) |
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

## Hosts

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
