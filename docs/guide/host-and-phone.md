# Set up a host and a phone

A host is a NixOS machine with the phone on a USB cable. The phone is a
dedicated device, and it has authorized USB debugging for the host. On a phone that
declares `calls` nobody uses the dialer, because the owner ends every call that no
adapter holds after 10 seconds, an emergency call included. You
declare the host and the phone in Nix, and you give the owner its secrets as
files. [The design](../design/overview.md) says what the owner then does
with the phone.

## Declare the host and the phone

Import `nixosModules.default` of this flake. It holds the owner's service
and the options. [The options reference](../reference/options.md) lists every
option.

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
        send = "listed";
      };
    };
  };
}
```

## Secrets and credentials

puppetroid reads every secret from a file that the owner's unit loads with
`LoadCredential=`. The owner reads it from `$CREDENTIALS_DIRECTORY`, which only
the owner's user can read, and no secret enters the owner's environment, the
store, or the config JSON. puppetroid names no tool that writes the files.
sops-nix, agenix, clan vars, another secret manager, or a file written by hand
can write them. On macOS, `puppetroid-owner` with `--direct` reads the same files from the
directory that `CREDENTIALS_DIRECTORY` names in the shell.

| Credential | Option | Holds | Read by |
| --- | --- | --- | --- |
| `serial-<name>` | `devices.<name>.serialFile` | The serial of device `<name>` | The owner, and `puppetroid-owner` with `--direct` |
| `wifi-<name>-<label>-ssid`, `wifi-<name>-<label>-psk` | `devices.<name>.wifi.<label>.ssidFile`, `.passphraseFile` | The SSID and passphrase of the Wi-Fi network `<label>` of device `<name>`. An SSID names a place, so it stays out of the repository too. The [access point](#access-point) passes its own SSID and passphrase this way | The owner, and `puppetroid-owner` with `--direct` |
| `adb-key` | `adbKeyFile` | The private key that the phones authorized | The adb server that the owner starts, which gets its path in `ADB_VENDOR_KEYS`. The owner reads no key and gives the variable to no other process |
| `audit-hash-key` | `audit.hashKeyFile` | The key of the hashes in [audit records](../design/audit.md#the-audit). Its content without a trailing newline is the key | The owner |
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

### A new companion and a call

Android stops the old companion when the owner installs one with a higher
versionCode, and a call that is on would lose its adapter. So the owner installs no
companion while the phone has a call, or within 60 seconds after a dial. Its run then
reports `COMMAND_FAILED` for `apps.puppetroid.companion`, and the next run installs the
companion. An adapter that answers or dials during the install gets `busy`. A call that
the phone reports only after the install began is lost with the old companion, because
the owner [cannot know of it](../design/calls.md#no-install-beside-a-call) in time.

## Access point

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

This declaration adds the access point to a phone that is declared as
`phone1`:

```nix
{
  networking.nftables.enable = true;
  networking.useNetworkd = true;
  puppetroid.accessPoint = {
    enable = true;
    device = "phone1";
    interface = "wlan0";
    uplink = "eth0";
    countryCode = "US";
    channel = 36;
    ssidFile = "/var/lib/secrets/access-point-ssid";
    passphraseFile = "/var/lib/secrets/access-point-passphrase";
  };
}
```

`wlan0`, `eth0`, and `US` are examples. Use the Wi-Fi interface, the uplink,
and the country code of your host, and a 5 GHz channel that the country
allows. Before you switch, write the SSID and a passphrase of 8 to 63
characters to the two files. With the access point on, the owner adds this
network to the phone as a Wi-Fi network.

The access point filters with nftables and runs on systemd-networkd, so the
declaration turns both on for the whole host. With the access point on, the
host forwards nothing but the phone's IPv4 traffic. Without
`networking.useNetworkd`, NixOS warns that networkd and dhcpcd may manage the
same interface.

[The options reference](../reference/options.md) lists each option of
`puppetroid.accessPoint` with its type, its default and its rule.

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

## A person with a token

A person or an agent works on the phone from their own machine with the program `puppetroid`.
The host gives each of them a token and says what it opens.

1. On the person's machine, make the token and print its hash. The token stays there. Only
   the hash goes to the host:

   ```sh
   umask 077
   mkdir -p ~/.config/puppetroid
   openssl rand -hex 32 > ~/.config/puppetroid/phone.token
   tr -d '\n' < ~/.config/puppetroid/phone.token | sha256sum
   ```

2. In the configuration of the host, turn the gateway on and name the client. The gateway has no
   TLS, so its address is one that only the clients reach, such as one of a VPN:

   ```text
   puppetroid.gateway.enable = true;
   puppetroid.gateway.listen = "10.0.0.1:7442";
   networking.firewall.interfaces.wg0.allowedTCPPorts = [ 7442 ];
   puppetroid.clients.alice = {
     device = "phone1";
     tokenHash = "sha256:<hex>";
     apps = "all";
     capture = "all";
     shell = true;
     configure = true;
     audit = true;
     services = true;
   };
   ```

3. Install the package `puppetroid-client` of the flake on the person's machine, for example with
   `nix profile install github:mulatta/puppetroid#puppetroid-client`. Without Nix, the directory
   `src/puppetroid_client` of the source runs on Python 3.12 or later, as
   `python3 -m puppetroid_client` from `src`.
4. Write `~/.config/puppetroid/services.json`:

   ```json
   { "services": { "phone": { "kind": "screen", "url": "http://10.0.0.1:7442", "token": { "file": "~/.config/puppetroid/phone.token" } } } }
   ```

5. `puppetroid services` says `ok` beside the phone. `puppetroid read` prints its screen.
   [The client](../design/cli.md#the-client) describes each command.

The rights that fit:

| Right | For a person | For an agent |
| --- | --- | --- |
| `apps` | `"all"` | A list |
| `capture` | `"all"` | None, or a list |
| `shell` | When needed. No list of `apps` binds a command | No |
| `configure` | Yes | No |
| `audit` | Yes | No. It shows what everybody else saw |
| `services` | Yes | No. It can open a chat to another client |

Give an agent a token, a Unix user and a home of its own. An agent that runs as the person's user reads the
person's token file. A token does not end by itself. Take the client out of the configuration, or
change its hash, and switch the host. The token then opens nothing.

## What the host's operator adds to the audit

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
- **What a program saw.** The journal holds only a hash of
  [what a caller got to see of a screen, touched, typed and ran](../design/audit.md#the-content-of-an-op).
  The text, the pictures and the outputs are on the phone's host alone, for `puppetroid.audit.contentDays`
  days, so a copy of the log store does not bring it back.
- **The paths around the owner.** Root's logins and sudo, and any use of the
  adb server's socket by root, never reach the owner. The host's own logs of
  logins and sudo are the record of them; keep them with the audit's copy.
  Give the people who look at the phone [a token](#a-person-with-a-token), so their work
  goes through the owner and needs no root.
- **Watching the record itself.** A host that keeps the copy can tell when the
  owner runs but writes nothing, since each reconcile run writes two records,
  and when ids are missing from the copy.

## Look at the result

`puppetroid plan` prints what differs from the declaration, and
`puppetroid apply` asks the owner for a reconcile run now and prints what
the run left. [The CLI](../design/cli.md) describes each command.
