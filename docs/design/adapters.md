# Adapters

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

An adapter of an app can live in a repository of its own, with its design and
its parser for that app. [The KakaoTalk adapter](../../src/puppetroid/adapter/kakaotalk/README.md)
lives in this repository, in a folder that no other module imports. The SMS
adapter `puppetroid-sms` lives here too and needs no parser.

`puppetroid-adapter` gives an adapter these libraries beside
[macros](#a-macro):

- `puppetroid.adapter.notifications` subscribes to the notifications of the
  adapter's packages, connects again after a lost link, and acknowledges a
  notification when the adapter says it stored it.
- `puppetroid.adapter.sms` reads the phone's SMS store, follows its new
  rows, and sends an SMS. See [SMS ops](messages.md#sms-ops).
- `puppetroid.adapter.calls` follows the phone's calls, answers one, ends
  one, and carries its audio. See [Call ops](calls.md#call-ops) and
  [The audio of a call](calls.md#the-audio-of-a-call).
- `puppetroid.adapter.mcp` serves a list of tools over MCP. See
  [the MCP adapter](mcp.md#the-mcp-adapter).
- `puppetroid.adapter.stderr` writes a log line to standard error without
  waiting for its reader.
- `puppetroid.adapter.testing` has a fake owner for the adapter's tests. See
  [Testing an adapter](#testing-an-adapter).

The libraries know nothing of chats, so an adapter that only records
notifications uses one alone. An adapter that serves chats can take its
store, its API, and its CLI from [the chat core](chat.md), which
`puppetroid-adapter` also holds. The core's notification channel sits on
the notifications library, and its SMS channel on the SMS library.

## Adapter options

An adapter registers itself under `puppetroid.adapters.<name>`. For an
adapter built on the [chat core](chat.md), the registration
also runs it: with `chat.enable`, puppetroid's module makes the
adapter's user and its service. With `screenMcp.enable`, the module runs
[the MCP adapter](mcp.md#the-mcp-adapter) as the adapter, held to the apps of
`screenMcp.apps`. With `calls.enable`, it runs
[the call service](../guide/call-service.md). Any other adapter's own NixOS module defines
its systemd service, because such an adapter picks its own language, state
directory, and the API it opens to consumers.

`<name>` is not one of the CLI's own commands, which
`nix/modules/commands.json` lists, or Nix evaluation fails, because
`puppetroid <name>` runs the adapter's wrapper only for a name that is no
command. A unit test checks that file against the CLI's parser.

[The options reference](../reference/options.md) lists each option of
`puppetroid.adapters.<name>` with its type, its default and its rule.

The options were called `conversation` before. A host that still sets
`conversation` sets the same `chat` options, and evaluation warns.

An adapter's service sets `After=` and `Requires=` on `puppetroid.service` and
runs as the adapter's `user`. For a chat adapter the module writes
that service:

- `ExecStart=` runs `puppetroid-<name> serve` with `--listen`,
  `--client <client>=<hash>`, `--read <client>=listed|any` and
  `--send <client>=none|listed|any` for each client, `--reply-lifetime`,
  `--max-file-bytes`, `--max-total-bytes`, `--max-sent-file-bytes` with the
  `share.maxBytes` of the device, one `--sent-file-shown` for each node of
  `chat.sentFileShown`, and `--sends-per-minute` when the host sets
  `chat.sendsPerMinute`.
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
journal and not to [the audit](audit.md#the-audit), because the audit records the ops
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

### The adapter's file

[The reasons behind it](adapter-rights.md) stand on a page of their own. An adapter states its rights in `puppetroid.toml` beside its code, and its
Nix module names the file:

```nix
puppetroid.adapters.messenger.rights = ./puppetroid.toml;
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

## A macro

An adapter with [`grants`](#adapter-options) writes a macro as a function that
opens the grant's lease with `screen` of its connection:

```python
phone = await puppetroid.adapter.connect("messenger")
async with phone.screen("send") as d:
    await d.app_start("com.example.messenger")
    await d(resourceId="message").set_text("...")
    await d(resourceId="submit_button").click()
```

`d` has the functions of [`puppetroid run`](cli.md#run), and each one is awaited,
`count`, `info`, `last_toast` and `exists` too. One implementation,
[`adapter/screen.py`](../../src/puppetroid/adapter/screen.py), serves both. It
puts `<app>:id/` in front of each `resourceId` without a colon, so a macro
names an ID as the adapter's file does. An ID with its package, such as
`android:id/content`, stays as it is.

`d` also has `share`, which `puppetroid run` has not. It
[shares a file](share.md) that `put_file` of the connection put on the phone.

`screen` takes `timeout`, `wait` and
[`unless_in_use`](screen.md#a-lease-that-does-not-wait) of `lease.open`. It
connects to the owner again for each block, so the lease ends with the block in
every case: after an error, after a cancellation, and when the adapter dies. A
task that is cancelled while it waits for the turn gives up its place. Two
blocks of one adapter wait for each other, and the adapter's own connection
keeps its events.

An op that the grant does not cover raises `puppetroid.adapter.Refused` with
the owner's error. A write whose outcome is not `done`, and a read that ended
with `outside_grant`, raise `puppetroid.adapter.screen.Failed`. The functions
that a grant never covers, such as `d.click(x, y)` and `d.swipe`, are there
and are refused.

## Testing an adapter

[Write an adapter with a macro](../guide/write-an-adapter.md) leads from an empty directory to an adapter with one
macro and one test. `FakeOwner` of
[`adapter/testing.py`](../../src/puppetroid/adapter/testing.py) listens on a unix
socket, so a test runs the adapter as it is, also as a process of its own. It
reads the adapter's `puppetroid.toml`, and it shares these parts with the owner:

| Part | Module of the adapter package |
| --- | --- |
| The decision and its errors | `access.py`, with the peers and claims of `contract/public/owner.json` |
| The checks of a request and its arguments, with their errors | `request.py` |
| The search for a node, and `no_match`, `ambiguous` and `disabled` | `nodes.py` |
| The rules for a package, a resource ID and a grant | `rights.py` |

The rest is the fake's own: the turn, the timeout of a lease, the rule for the
app in front, whether another party uses the screen, and the screens, which a test
writes. `tests/test_adapter_testing.py`
sends the requests of the grant's tests to the fake and to an owner over a fake
phone, and compares the answers.

The fake serves an adapter whose rights stand in the file. It has no call ops, no
whole screen, no `seen`, no popups and no audit. The errors of a companion link
that is down and of a part that cannot be read have the owner's `reason` and a
text of their own.
