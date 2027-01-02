# CLI

| Program | Package | For |
| --- | --- | --- |
| `puppetroid` | `puppetroid-client` | A person or an agent with a token, from any machine. It reaches the phone through [the gateway](gateway.md) and nothing else |
| `puppetroid-owner` | `puppetroid` | The host. It runs the owner and the gateway, and an operator repairs the owner with it. See [The program of the host](#the-program-of-the-host) |

## The client

`puppetroid` is Python without a dependency. Its machine needs no account on the host, no
adb and no Nix. `services.json` names each service with its address and the place of its
token. It lies in `$XDG_CONFIG_HOME/puppetroid`, by default `~/.config/puppetroid`:

```json
{ "services": { "phone": { "kind": "screen", "url": "http://10.0.0.1:7442", "token": { "file": "~/.config/puppetroid/phone.token" } } } }
```

- The kind `screen` is a phone behind a gateway, and `chat` is [a chat service](chat.md). The
  name is free, except that it is no command of a phone.
- The token is in a file, or a command prints it with `{"command": ["PROGRAM", "WORD"]}`.
  The program refuses a file that its group or others can read. No command takes a token as an argument. The
  token is in no environment of a child, no message and no output.
- `puppetroid services` lists the services, and says for each whether it answers the token.

| Command | What it does | Right |
| --- | --- | --- |
| `read` | Prints the screen: a line for each node that acts or says something, with the number of each node that acts | `apps` |
| `tap ELEMENT`, `tap --text TEXT`, `tap --at X,Y` | Taps the node of this number, the one node that a selector names, or a point of the picture that `capture` wrote. `--long` holds it | `apps` |
| `type ELEMENT TEXT` | Replaces the text of a field. A selector can name it too | `apps` |
| `press home`, `press back`, `press enter` | Presses a key | `apps` |
| `swipe ELEMENT up` | Swipes once across a node. `up`, `down`, `left` and `right` say where the finger goes | `apps` |
| `open PACKAGE`, `open LINK` | Opens an app or a link | `apps` |
| `wait --text TEXT`, `wait --idle` | Waits for a node, for its end with `--gone`, or for rest. Exits 1 when it did not come | `apps` |
| `info` | Prints the app in front and the size of its window | `apps` |
| `capture FILE` | Writes a picture of the screen as JPEG | `capture` |
| `done` | Ends [the hold](screen.md#the-hold-of-an-agent), so that others get the phone now | `apps` |
| `take` | [Takes the phone](write-turn.md#a-person-takes-the-phone) at once and says what was cut off. It goes back after 5 minutes without an action | `take` |
| `give-back` | Gives back the phone that `take` took | `take` |
| `run -c CODE`, `run -f FILE`, `run < SCRIPT` | Runs a script. See [Run](#run) | `apps` |
| `shell -- ARGV`, `shell < SCRIPT`, `shell -i -- ARGV < INPUT` | Runs one command in the phone's shell, prints its output, and exits with its status. Without a command, `sh` runs standard input. See [Maintenance ops](owner.md#maintenance-ops) | `shell` |
| `observe` | Prints the current state as JSON in the shape of a declaration: apps with their state, the input method, the panel, Do Not Disturb, and every setting except `global.zen_mode`, which it prints as `dnd`, and `global.zen_mode_config_etag`, which changes with it. Use it as a first draft of a declaration. Runtime permissions cost one `dumpsys package` each, so it prints them only for the packages named with `--package`. It prints no app ops, because adb lists an app's ops only as the whole dump that puppetroid does not read | `configure` |
| `plan` | Prints actions and findings. Exits 0 when nothing differs, 2 when something differs, and 1 on error | `configure` |
| `apply` | Asks the owner for a reconcile run now, waits for it, and prints its findings. Exits 0 when it converged, 2 when findings are left, and 1 on error | `configure` |
| `access` | Prints one right of an adapter or a client of the phone on each line, such as `messenger on phone1: macro send taps submit_button`. The lines are sorted, so `diff` compares two outputs | `audit` |
| `audit verify` | Asks the owner to check the chain of the audit files. Prints the ids that are intact, or the first bad id and why, and exits 0 when the chain holds and 2 when it breaks. See [Checking the audit](audit.md#checking-the-audit) | `audit` |
| `audit find` | Reads a number or a text on standard input, without echo on a terminal. Prints each record that names its keyed hash as a line of JSON, and the hash and the number of records on standard error | `audit` |
| `audit show ID` | Prints the record of an op and what its caller got to see, touched, typed and ran in it. `--picture` prints an SVG instead: the picture that the record gave, or the one that it acted on with the touch drawn over it. When there is no content, it says why and exits 1. See [The content of an op](audit.md#the-content-of-an-op) | `audit` |
| `admin SERVICE COMMAND` | Runs a command of a service of the host, such as `admin kakaotalk chats allow 3`, and exits with its status. See [The commands of a service](owner.md#the-commands-of-a-service) | `services` |

A command needs no name of a phone while `services.json` has one service of the kind `screen`. With
several, the name comes first, as in `puppetroid phone2 read`. The commands of a chat
service always have the name first, as in `puppetroid talk messages 3`.

`observe`, `plan`, `apply` and `audit verify` print JSON with `--json`, and `observe` then
prints it on one line. `puppetroid --help` lists every command.

| Exit status | Meaning |
| --- | --- |
| 0 | Done |
| 1 | Not done. Standard error says why |
| 2 | The command or the configuration cannot be read, or `plan`, `apply` or `audit verify` found a difference |
| 3 | The answer did not come, or the phone did not say whether it did it. Look before you repeat it |
| any | `shell`, `admin` and `run` exit with the status of what ran |

An op waits for its turn without a limit, as long as the connection holds. When the other side is silent for a
minute, the client gives up with 3.

### The screen that a command acts on

An answer that shows a screen begins with its name. A write shows the lines that changed, or
with `--full` the whole screen after it:

```text
$ puppetroid read
Screen gvkqt, org.example.notes:
text "Groceries"
textbox "Milk" [1]
button "Send" [2]
$ puppetroid tap 2
Screen hwmnd, org.example.notes, changes since gvkqt:
+ text "Milk"
```

[Each write names the screen](owner.md#the-screens-of-a-client) that it acts on. When
something else wrote to the phone since, the owner runs nothing, and the command exits 1.

- **In a terminal**, a command takes the last screen that this terminal printed. The client
  keeps the name only when its standard output is the terminal. So `puppetroid read | grep x`
  never replaces the screen that the person looks at.
  Another terminal has its own last screen. The name is in
  `$XDG_STATE_HOME/puppetroid/terminals`, by default under `~/.local/state`, in a file for
  the first process of the terminal. The file holds the time when that process began, so a later terminal
  with the same process ID does not take it.
- **Everywhere else**, the command needs `--screen NAME`. An agent that runs each command by
  itself has no terminal, so it always says which screen it means.
- `tap --at` takes the last picture, and every other write the last screen. An element is thus
  never tapped on a picture in place of the lines.

The owner does not notice an app that redraws its own window.

## Run

`puppetroid run` gives a client the screen in a script. The script is Python. It runs in
the client's process, on the client's machine, with the files of that machine. The owner
runs no one's code. It keeps the text and gets one op for each function that the script calls.

```sh
puppetroid run -c 'd.app_start("com.example.notes"); d(text="New").click()'
puppetroid run -f tap.py
puppetroid run <<'EOF'
d.app_start("com.example.notes")
if d(text="New").wait(timeout=5):
    d(text="New").click()
print(d(className="android.widget.EditText").get_text())
EOF
```

- The script comes from `-c`, from the file of `-f`, or from standard input
  when that is not a terminal. It is at most 16 KiB of UTF-8, the limit of a
  `shell` script. Without a script the client stops with a hint, and a script
  that does not parse stops before any op.
- Before the first function, [`script.open`](owner.md#a-script-of-a-client) gives the owner the
  text. When the owner cannot keep it, nothing runs. Each op then has the `ref` `run:<id>` of
  that record, so the audit tells two scripts of one token apart.
- Nobody else writes to the phone between two functions without the script noticing. Each
  write answers the name of the state that it left, and the next write names it. When another
  party, another script of the same token or a person in a terminal wrote in between, the
  next write fails with `stale`. `d.nodes()` shows the script the new screen, and it can go on from there.
  The library reads once by itself before the first function, so a change after that
  is noticed too.
- While the script goes on, [the hold](screen.md#the-hold-of-an-agent) of the client keeps
  other parties waiting. Two functions may be `holdIdle` seconds apart, and the whole hold lasts `holdTimeout`
  seconds. The client ends the hold when the script ends. When the client dies, or its network goes away, the
  hold ends by its time.
- Two scripts of one token share that hold, so the one does not wait for the other, and the
  end of one ends the hold for both. Give two scripts
  that both write a token each.
- When the owner closed a [known popup](screen.md#known-popups) in place of a write, the library sends the
  write again.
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
| `d(...).wait(exists=True, timeout=10)`, `d(...).wait_gone(timeout=10)` | `screen.wait` until `present` or `absent` | Whether the condition was met. `timeout` is rounded up to whole seconds and is at most the device's `leaseTimeout` |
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
`index`, raises `puppetroid_client.device.Unsupported` with the key's name before
any op is sent, because the ops match by none of them.

No function returns the screen after a write. uiautomator2's writes return no screen, so a
script written for it reads with `d.nodes()` where it needs one, and a
script that reads nothing after a write would pay the wait for rest on
each of them.

A write whose outcome is not `done` raises `puppetroid_client.device.Failed`, with
the reason in `reason` and the op's answer in `result`. A request that the
owner refuses, such as a key that `input.key` does not know, raises
`puppetroid_client.phone.Refused`. An answer that did not come raises
`puppetroid_client.phone.Cut`. A script may catch each of them. An exception that it does
not catch ends the run: the client prints the traceback with the script's line, ends the
hold, and exits 1.

## The program of the host

`puppetroid-owner` is on the PATH of the host. Its unit files start the owner, the gateway and the
commands of the services with it. Root and the users in `operators` also run commands of a phone with it,
over the owner's socket and without a token:

| Command | What it does |
| --- | --- |
| `puppetroid-owner observe [<device>]`, `plan`, `apply` | As `puppetroid observe`, `plan` and `apply` |
| `puppetroid-owner access` | Asks the owner for the rights of the adapters and of the clients and prints one right on each line, such as `messenger on phone1: macro send taps submit_button` and `client agent on phone1: the screen of com.example.shop`. The lines are sorted by adapter and then by client, so `diff` compares two outputs. `--config <file>` prints the rights of a `config.json` on this machine, such as one that is not deployed yet, and asks no owner. It reads the rights alone, so the APKs and the credentials that the config names need not exist here. It refuses rights that the owner would refuse |
| `puppetroid-owner status [<device>]` | Planned with the deferred `status` op of [Open decisions](../plan/open-decisions.md#open-decisions). Prints `status.json` |
| `puppetroid-owner serve` | Runs the owner |
| `puppetroid-owner gateway --listen <host:port>` | Runs [the gateway](gateway.md). `--socket` names another socket than `/run/puppetroid/client.sock` |
| `puppetroid-owner shell [<device>] -- <argv>`, `puppetroid-owner shell [<device>] < <script>`, `puppetroid-owner shell [<device>] -i -- <argv> < <input>` | Runs one command in the phone's shell through the owner, prints its output, and exits with its status. When the audit could not keep the output, it prints none of it, says so with the status, and exits 1. Without a command, `sh` runs standard input as a script, and with `-i` standard input goes to the command. Without `<device>`, the owner picks its only device. See [Maintenance ops](owner.md#maintenance-ops). `--socket` names another socket than `/run/puppetroid/owner.sock` |
| `puppetroid-owner run [<device>] -c <code>`, `puppetroid-owner run [<device>] -f <file>`, `puppetroid-owner run [<device>] < <script>` | Runs a Python script whose functions drive the phone's screen through the owner, inside one lease. Exits 0 when the script ends, 1 when it fails, and with the script's own status when it exits. See [A script inside a lease](#a-script-inside-a-lease) |
| `puppetroid-owner audit verify`, `audit find`, `audit show <id>` | As `puppetroid audit`, for the records of every phone |
| `puppetroid-owner adapter-cli serve <program>`, `puppetroid-owner adapter-cli call <socket> -- <arguments>` | The two ends of an adapter's CLI socket. See [Adapter options](adapters.md#adapter-options) |
| `puppetroid-owner <name> <arguments>` | Runs `puppetroid-<name> <arguments>`, the adapter's CLI wrapper that the module puts on the host's PATH, such as `puppetroid-owner kakaotalk chats list`. Any name that is not one of the commands above counts as an adapter's name, so the CLI knows no adapter names, and a name without a wrapper on PATH stops with a message that names `puppetroid-<name>` |
| `puppetroid-owner handoff take <device>`, `puppetroid-owner handoff return <device>` | Planned. Starts and ends a handoff. See [Handoff](../plan/handoff.md#handoff) |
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

`puppetroid-owner --help` says what each command and option does and lists the
adapter CLIs it finds on PATH, the executables named `puppetroid-<name>`,
the way `git help` lists external commands. It hides `adapter-cli`, which
only units and wrappers run. Help reads no `hosts.json`, so it works when
that file is broken. A name that is neither a command nor a wrapper on PATH
stops with a message that lists the commands.

### A script inside a lease

`puppetroid-owner run` runs the same functions in the process of an operator on the host, inside
[one lease](owner.md#a-lease-of-the-cli):

- It opens the lease with the script, which the owner keeps in one `maintenance` record, and sends
  each op with the `ref` `run:<id>` of that record. It closes the lease when
  the script ends, raises, or exits. When the program dies, its connection
  closes, and the owner ends the lease.
- It waits for the write turn without a limit, and an interrupt gives up
  its place. The lease lasts the device's `leaseTimeout`, or the seconds of
  `--lease`, which the owner refuses above the device's `cliLeaseTimeout`. The
  lease's record keeps the length, and the run's record keeps it when
  `--lease` gave it. A run that takes longer loses the lease, and its next
  function fails.
- The exceptions are `puppetroid.script.Unsupported`, `puppetroid.script.Failed` and
  `puppetroid.adapter.Refused`.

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
it takes no `--host`. `serve`, `gateway` and
`adapter-cli` always run here too. The host's units and the
adapters' wrappers start them, and an operator's `hosts.json` on the host
must not send them elsewhere.

On a host, the CLI runs `ssh <destination> puppetroid-owner --local <arguments>`,
with the arguments quoted for the remote shell, so `puppetroid-owner shell --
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
