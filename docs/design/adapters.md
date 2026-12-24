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

An adapter of an app lives in its own repository, which holds its own
design and its parser for that app. The SMS adapter `puppetroid-sms` needs
no parser, so it lives in this repository. `puppetroid-adapter` gives an
adapter these libraries beside [macros](#a-macro):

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
[the MCP adapter](mcp.md#the-mcp-adapter) as the adapter. With `calls.enable`, it runs
[the call service](../guide/call-service.md). Any other adapter's own NixOS module defines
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
| `requires` | Device state in the shape of the device options, such as `apps.<pkg>.notifications = true`. The module system merges it into the declaration of `device`. When the device and an adapter, or two adapters, give one item different values, Nix evaluation fails. An adapter gets the whole screen only when it sets `screen = true` here, see [The socket](owner.md#the-socket) |
| `claims` | The channels of `device` that the adapter acts on, each a key: `sms`, `calls`, or `notifications/<package>`. Any number of adapters may read a channel, and two adapters of one device that claim one key fail Nix evaluation. Each claim adds its read requirement to `requires`, such as `apps.<package>.notifications = true`. The owner reads the claims, and refuses a config with a malformed key, a key that two adapters of one device claim, or a key without its read requirement. The owner's gate refuses an op that acts on a channel to an adapter that does not hold its claim, see [The socket](owner.md#the-socket) |
| `rights` | The adapter's `puppetroid.toml`, a path. `null` is the default. See [The adapter's file](#the-adapters-file) |
| `grants.<macro>` | What one macro of the adapter may do on the screen: `app`, the package that it works in, and `tap` and `text`, lists of the resource IDs that it may tap and fill, without the `<app>:id/` in front. Empty by default. `rights` sets it from the adapter's file, and an adapter without the file sets it here. Grants beside `screen = true` in `requires`, which `screenMcp.enable` sets too, fail Nix evaluation and parsing. The owner holds each lease of the adapter to one grant, see [The screen of a macro](screen.md#the-screen-of-a-macro) |
| `chat.enable` | Runs `bin/puppetroid-<name> serve` from `package` as the service `puppetroid-<name>`, see below |
| `chat.listen` | The address and port of the adapter's API, `127.0.0.1:7441` by default. The API has no TLS, and the module opens no firewall port |
| `chat.clients.<client>.tokenHash` | The SHA-256 of a client's bearer token, as `sha256:<hex>`. At least one client is declared. A client name matches `[a-z][a-z0-9-]{0,31}`, and two clients do not share a hash, or Nix evaluation fails |
| `chat.clients.<client>.send` | Whether the client may send. It has no default, so Nix evaluation fails with the client's name until the host states it. With `false` the client only reads, whatever `chats allow` said |
| `chat.replyLifetime` | The seconds that a queued reply may wait, 600 by default |
| `screenMcp.enable` | Runs `puppetroid adapter-mcp <name>` from the puppetroid package as the service `puppetroid-<name>`, and sets `screen = true` in `requires`. It and `chat.enable` both name that service, so one adapter that sets both fails evaluation |
| `screenMcp.listen` | The address and port of the MCP endpoint `/mcp`, `127.0.0.1:7442` by default. It has no TLS, and the module opens no firewall port |
| `screenMcp.clients.<client>.tokenHash` | As `chat.clients`. The adapter keeps the refs and the screens it showed for each client, and several conversations may share one |
| `calls.enable`, `calls.listen`, `calls.clients.<client>.tokenHash`, `calls.longestCall`, `calls.country`, `calls.others` | Run `bin/puppetroid-<name> serve` from `package` as [the call service](../guide/call-service.md#declaring-it), with the service, the user and the command that a chat adapter gets. It needs the claim `calls`, and an adapter sets one of `chat`, `screenMcp` and `calls`, or Nix evaluation fails |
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
app in front, and the screens, which a test writes. `tests/test_adapter_testing.py`
sends the requests of the grant's tests to the fake and to an owner over a fake
phone, and compares the answers.

The fake serves an adapter whose rights stand in the file. It has no call ops, no
whole screen, no `seen`, no popups and no audit. The errors of a companion link
that is down and of a part that cannot be read have the owner's `reason` and a
text of their own.
