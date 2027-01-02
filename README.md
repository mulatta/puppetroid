<p align="center"><img src="assets/logo.svg" alt="" width="160"></p>

# puppetroid

> **Status: pre-alpha.**
> The options, the socket protocol, and the APIs can change without notice.

Run an Android phone as infrastructure. You declare the phone in Nix, and you
reach it as an API over a CLI, MCP, or HTTP. puppetroid needs no root on the
phone, and it installs no accessibility service.

A NixOS host holds the phone on a USB cable. One process on the host, the
owner, brings the phone to the declared apps, permissions, and settings over
adb. While the owner runs, every other program of puppetroid reaches the
phone through the owner. Only the audio of a call takes another way, over
Bluetooth.

| You reach the phone over | What you get | Described in |
| --- | --- | --- |
| A command line | `puppetroid read` and `puppetroid tap` for the screen, `puppetroid run` for a script that drives it, `puppetroid shell`, and `puppetroid plan` and `puppetroid apply` for the declaration, from any machine with a token | [CLI](docs/design/cli.md) |
| MCP | Tools that read and drive the screen, and tools for the chats that you allow | [The screen tools](docs/reference/mcp.md), [the chat tools](docs/reference/chat-mcp.md) |
| HTTP | SMS and KakaoTalk as a chat API, calls with their audio over a WebSocket, and the ops of the owner for a client with a token | [The chat API](docs/reference/chat-api.md), [Run the call service](docs/guide/call-service.md), [The API of the gateway](docs/reference/gateway-api.md) |

This repository holds the adapters for SMS, for
[KakaoTalk](src/puppetroid/adapter/kakaotalk/README.md), and for calls. An adapter for another app can live in a repository of its own.
[Write an adapter with a macro](docs/guide/write-an-adapter.md) builds a
small one that drives an app's screen. A chat adapter starts from
[the chat core](docs/design/chat.md) and serves the same chat API as the SMS
adapter and the KakaoTalk adapter.

The KakaoTalk adapter is unofficial. Kakao did not make or approve it, and
puppetroid is not affiliated with Kakao. KakaoTalk is a trademark of Kakao
Corp. You follow Kakao's terms and policies for the account that you use, and
Kakao can restrict an account that it finds automated.

## Before you use puppetroid

puppetroid drives a real phone. That means a device to keep powered and
paired, screens that a vendor's update moves, and accounts that a service
may restrict. Look at these first:

- A bot in a KakaoTalk chat room: Kakao's bot API.
- An agent that books, shops, or calls for you: Naver Bird, Pickle.
- A number that an agent answers and calls from: a hosted telephony API such
  as koreaaitel.com.
- The screen of a phone alone: DroidPod, uiautomator2.

[When another tool fits better](docs/design/overview.md#when-another-tool-fits-better)
says how each differs.

## Tested on

| Part | Tested on |
| --- | --- |
| Phone | A Samsung Galaxy A23 with Android 14, used as a dedicated phone |
| Host | A Raspberry Pi 5 with NixOS. No other board's kernel or Bluetooth chip has been tried |
| Checks | The unit checks run on every system of the flake. The VM checks run on `x86_64-linux` only, with the Android emulator or a fake phone, and with virtual Bluetooth controllers |

Some parts have not run on the phone yet. The device admin, Do Not Disturb,
and the result codes of an SMS send were checked on the emulator only. The
dialer role and the audio link, which carries the audio of a call over
Bluetooth, have carried calls on the tested phone and host. How the link
holds over hours, and what a vendor's power saving does to it, is not
measured. The design pages say for each part what was checked on the phone.

Another phone or another host may work, and a vendor's build may report
findings that the tested phone does not. To try your own phone, declare it as
[Quick start](#quick-start) shows. `puppetroid-owner observe` then prints the state
of the phone as JSON in the shape of a declaration. When something fails,
expect to read [the documentation](docs/README.md) and the source.

## Prerequisites

- **A host.** The host is a machine that runs NixOS from a flake, with
  systemd 258 or later, on `x86_64-linux` or `aarch64-linux`. Use a machine
  that does nothing else, because whoever controls the host controls the
  phone.
- **A dedicated phone.** puppetroid assumes that nobody uses the phone for
  anything else. Do not declare a personal phone.
- **A USB cable between the host and the phone.** Every operation on the
  phone travels over USB, and the phone has USB debugging on.
- **A builder for `x86_64-linux`.** The module takes two APKs from the
  flake's `x86_64-linux` packages. Every host needs the uiautomator server.
  SMS, calls, notifications, and the lock on an unplugged cable need the
  companion app. An `aarch64-linux`
  host therefore needs a way to build for that system, such as a remote
  builder. The build downloads the Android SDK, and the flake accepts the
  license of the SDK for it.
- **Bluetooth on the host, for calls only.** The audio of a call travels over
  a Bluetooth link between the phone and the host. A board may need a setting
  of its own before that audio reaches the host, such as a device tree
  overlay, and that setting stays in the configuration of the host. A host
  that answers no calls needs no Bluetooth.
- **A Wi-Fi chip on the host, for the access point only.** See
  [Trust boundary](#trust-boundary).

## Quick start

The declaration below names one phone and nothing else, so the first run
installs nothing, removes nothing, and changes no permission or setting. It
lists no app and no setting, and `puppetroid.devices.<name>.unlistedApps` is
`"keep"`, which leaves every app that the declaration does not list.

1. On the phone, tap the build number in the settings seven times to show
   the developer options. Then turn on USB debugging in the developer
   options.
2. In the flake of the host, add the input
   `inputs.puppetroid.url = "github:mulatta/puppetroid";`. Add the module to
   the host with `modules = [ puppetroid.nixosModules.default ];`.
3. Find the serial of the phone. On the host, run
   `cat /sys/bus/usb/devices/*/serial` before you connect the phone with the
   USB cable, and run it again after. The command prints the serial of every
   USB device, and the phone's serial is the line that only the second run
   prints.
4. As root on the host, write the serial to a file outside the Nix store:

   ```sh
   install -d -m 700 /var/lib/secrets
   echo '<serial>' > /var/lib/secrets/phone1-serial
   ```

5. Add the declaration to the configuration of the host:

   ```nix
   {
     puppetroid.enable = true;
     puppetroid.devices.phone1 = {
       serialFile = "/var/lib/secrets/phone1-serial";
       unlistedApps = "keep";
     };
   }
   ```

6. Switch the host to the new configuration, for example with
   `nixos-rebuild switch`. On an `aarch64-linux` host, this step needs the
   builder for `x86_64-linux`, because it builds the uiautomator server for
   that system.
7. Unlock the phone. The phone asks whether to allow USB debugging from this
   computer. Allow it, and tick the box that always allows this computer.
   Until then, a run reports the finding `UNAUTHORIZED`.
8. As root on the host, ask the owner what differs from the declaration:

   ```sh
   puppetroid-owner plan
   ```

   The command prints `phone1: no changes`.
9. Make a token for yourself, and work on the phone from your own machine.
   [A person with a token](docs/guide/host-and-phone.md#a-person-with-a-token) has the steps.

Without `puppetroid.adbKeyFile`, adb makes a key of its own in the owner's
home, and the phone allows that key.
[Set up a host and a phone](docs/guide/host-and-phone.md) shows a whole
declaration with apps, settings, Wi-Fi, and an adapter, and it says how the
owner gets its secrets. [The options reference](docs/reference/options.md)
lists every option.

## How it is put together

```text
consumer --MCP or HTTP--> adapter --+
client --CLI, MCP, HTTP--> gateway ----+
                                    +--> owner --adb over USB--> phone
operator --CLI----------------------+

owner <--> audio helper <--> BlueALSA <--Bluetooth, the audio of a call--> phone
```

| Role | What it is |
| --- | --- |
| Owner | `puppetroid-owner serve`, one process for each host. While it runs, every operation of puppetroid on the phone goes through it. It lets one party at a time write the phone, and it records each request in the audit |
| Audio helper | `puppetroid-audio`, on a host that answers calls. It keeps the Bluetooth link to the phone as the owner wants it, and moves the audio of a call between the owner and BlueALSA, which holds the audio connection to the phone |
| Adapter | A program that knows one app or one channel, such as SMS, and serves it as an API. It runs as a user of its own and reaches the phone through the owner's socket only |
| Gateway | `puppetroid-owner gateway`, which opens one network port for the clients and passes each request with its token to the owner |
| Consumer | A bot or an agent that uses the API of an adapter. It never reaches the phone |
| Client | A person or an agent that works on the phone itself, with a token. The host says which apps and ops the token opens |
| Operator | A person who works on the phone on its host, with `puppetroid-owner` |

The owner reads the phone at an interval, compares it with the declaration,
and applies what differs. It reports what it could not apply as a finding
with a reason. For the screen, the owner starts a uiautomator server from the
adb shell and stops it again. No app with an accessibility service takes
part.

The design documents say how each part works and why:

- [The overview](docs/design/overview.md) has the model, the scope, and the
  prior art.
- [Reconcile](docs/design/reconcile.md) says what a run reads and applies.
- [The owner](docs/design/owner.md) and
  [the write turn](docs/design/write-turn.md) say who may call which
  operation, and how one party at a time writes a phone.
- [The screen](docs/design/screen.md) has the operations that read and drive
  the screen.
- [Adapters](docs/design/adapters.md) says what an adapter has to do, and
  [the contracts](contract/README.md) hold what an adapter and the owner
  agree on.

[The documentation](docs/README.md) lists every guide, design page,
reference page, and plan.

## Trust boundary

The host is the trust base. It holds both the control of the phone and the
policy that limits that control, so whoever controls the host controls the
phone. The phone is operated, and it is not trusted. Every operation starts
on the host and travels over USB, and no server on the phone accepts requests
from the network.

Treat content from the phone as data. A message or the voice of a caller
reaches a consumer as it came, and nothing in puppetroid stops that content
from trying to instruct an agent.

The design gives the phone one network path, the one through the host. For
that path, the module can run a Wi-Fi access point on the host for the phone
alone. The host then forwards the phone's traffic to public addresses only
and logs each new destination.
[Access point](docs/guide/host-and-phone.md#access-point) has the declaration,
and says what the access point allows and what it logs.

puppetroid leaves mobile data and the Wi-Fi networks that a person saved as
they are. Turn them off on the phone yourself, or the phone keeps those
paths.

Without root on the phone, the host cannot close everything. An app can see
that USB debugging is on and, while the owner drives the screen, that
accessibility is in use. The cellular radio, the state inside an app, and
other users of the host who reach the Bluetooth link also stay outside the
owner's control. [The trust boundary](docs/design/boundary.md) has the rules,
and
[What the host does not control](docs/design/boundary.md#what-the-host-does-not-control)
lists each such item with how the design treats it.

## Audit

The owner records who did what to which phone, when, and with which result.
Each record holds the SHA-256 hash of the record before it, so a line that is
changed, or removed from the middle, breaks the chain, and
`puppetroid audit verify` names the break. A record of a message or a call
holds a keyed hash of the text and of the number, and never the text or the
number. A command or a script that an operator types is recorded as typed.

The audit detects, and it does not prevent. It records what goes through the
owner. Root on the host can drive the phone without the owner and can rewrite
the audit file, so
[keep a copy of the journal on another host](docs/guide/host-and-phone.md#what-the-hosts-operator-adds-to-the-audit).
[The audit](docs/design/audit.md) describes each record and how to check the
chain.

## Responsible use

You are responsible for what you do with puppetroid.

- Check that your law allows what you do, and that you may operate the phone
  and the accounts.
- You answer for the accounts that you automate and for the terms of the
  services behind them. The terms of a service may forbid automated use.
- A call or a message has a person at the other end. Get the consent that
  your law requires before a program answers a call or reads and answers
  messages.

These points are advice. They add no condition to the license.

puppetroid comes with no warranty, to the extent that the law permits.
Sections 15 and 16 of the license have the terms.

## License

Copyright (C) 2026 Seungwon Lee

puppetroid is free software. You can redistribute it and modify it under the
terms of the GNU Affero General Public License, version 3 or, at your option,
any later version. The file [`LICENSE`](LICENSE) holds the text. In short, if
you pass puppetroid on, you pass on its source under the same license. If you
change puppetroid and let other people use your version over a network, you
must offer those people the source of your version at no charge. The license
text counts, not this summary.

Some files hold material of other projects. [Logo](#logo) has the terms of
the Android robot. The patches under `nix/` change source files of BlueALSA,
which are under the MIT license, and a source file of BlueZ, which is under
LGPL-2.1-or-later.

## Logo

The [logo](assets/logo.svg) and the launcher icon of the companion app
contain the Android robot. The Android robot is reproduced or modified from
work created and shared by Google and used according to terms described in
the Creative Commons 3.0 Attribution License. Android is a trademark of
Google LLC. puppetroid is not affiliated with Google.

## Contributing

Issues are welcome. For a large change, open an issue and agree on the
approach there before you send a pull request. `nix flake check` runs the
checks, and the VM checks among them run on `x86_64-linux` only.

## Security

Report a vulnerability in private, and do not open a public issue for it.
[The security policy](SECURITY.md) says how.
