# The options of the NixOS module

This page is generated from the options that [`nix/modules`](../../nix/modules) declares. Do not edit it. Change an option there, then run `nix run .#reference` to write the page again.

## puppetroid\.enable



Whether to enable the puppetroid owner, its adb server, and the udev rule for Android phones\.



*Type:*
boolean



*Default:*

```nix
false
```



*Example:*

```nix
true
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.package



The puppetroid package\.



*Type:*
package

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.accessPoint\.enable



Whether to enable a Wi-Fi access point for one declared phone\. The phone also keeps its
mobile data, the networks that a person saved, and the networks that
its other ` wifi ` labels name\.
hostapd, systemd-networkd, dnsmasq, and an nftables table run the access
point, not the owner: the owner parses what the phone sends, so it gets
no network capability, and it only reads the SSID and passphrase as
credentials
\.



*Type:*
boolean



*Default:*

```nix
false
```



*Example:*

```nix
true
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.address

The address of this host on the access point, with its prefix length\.
The phone gets its address from the rest of that network, and this
address as its router and resolver\.



*Type:*
string



*Default:*

```nix
"10.203.0.1/24"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.channel



The 5 GHz channel, 20 MHz wide\. The list holds the channels outside the
radar bands\. Check that ` countryCode ` allows the one chosen\.



*Type:*
one of 36, 40, 44, 48, 149, 153, 157, 161, 165



*Example:*

```nix
36
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.countryCode



The regulatory domain that the access point runs under\.



*Type:*
string



*Example:*

```nix
"US"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.device



The declared device that joins the access point\. The module declares
` wifi.access_point ` for it, with the SSID and passphrase from
` ssidFile ` and ` passphraseFile `\.



*Type:*
string



*Example:*

```nix
"phone1"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.interface



The Wi-Fi interface that becomes the access point\.



*Type:*
string



*Example:*

```nix
"wlan0"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.logQueries



Write each DNS query of the phone and its answer to the journal of
` dnsmasq.service `\. The connection log holds addresses only, and this
gives the names that go with them\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.passphraseFile



A file outside the store that holds the WPA2 passphrase, 8 to 63
characters\. The passphrase is what identifies the phone, since a phone
that randomizes its MAC address has no other stable identity\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/puppetroid-ap/passphrase"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.resolvers



The resolvers that the phone’s queries are forwarded to\. They are named
here and not taken from the host, whose own resolvers may answer for
private zones\.



*Type:*
non-empty (list of string)



*Default:*

```nix
[
  "1.1.1.1"
  "8.8.8.8"
]
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.ssidFile



A file outside the store that holds the SSID\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/puppetroid-ap/ssid"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.uplink



The interface that the phone’s traffic leaves through, behind this
host’s address\. The host forwards nothing else: not from the phone to
another interface, and not between any other two interfaces\.



*Type:*
string



*Example:*

```nix
"eth0"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.adapters



Adapters by name\. The module runs an adapter whose
` chat.enable `, ` calls.enable `, or
` screenMcp.enable ` is set\. Any other
adapter’s own module defines its service\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/sms\.nix](../../nix/modules/sms.nix)
 - [nix/modules/mcp\.nix](../../nix/modules/mcp.nix)
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.package



The adapter’s program, which has ` bin/puppetroid-<name> `\.
` chat ` and ` calls ` run it\. Without one of
them, the module does nothing with it yet\.



*Type:*
null or package



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.calls\.enable



Whether to enable the adapter as the call service: the module runs
` puppetroid-‹name› serve ` from ` package ` as the service
` puppetroid-‹name› `, makes its user, and puts a command of the
same name on the PATH that runs the program as that user\. The
service answers no call of a number that
` puppetroid-‹name› allow <number> ` did not allow on this machine
\.



*Type:*
boolean



*Default:*

```nix
false
```



*Example:*

```nix
true
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients



The clients of the API, by name\. Each one sees the calls of the
allowed numbers and may answer them\. The one that answers a call
has it alone\. A name starts with a lower-case letter and has up
to 32 lower-case letters, digits and hyphens\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token, made as for
` chat.clients `\.



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.country



The calling code of the country whose numbers the phone shows
in the national form, with a single leading ` 0 `\. The service
puts it in place of that ` 0 ` before it looks the number up\.
With ` null `, a call that shows such a number reaches no client\.



*Type:*
null or string matching the pattern \\+\[1-9]\[0-9]{0,3}



*Default:*

```nix
null
```



*Example:*

```nix
"+82"
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.listen



The address and port of the API, as ` HOST:PORT `\. The API has no
TLS, and it carries tokens and the voices of a call, so use an
address that only the clients reach over a network that
encrypts\. The module opens no firewall port\.



*Type:*
string matching the pattern \.+:\[0-9]+



*Default:*

```nix
"127.0.0.1:7443"
```



*Example:*

```nix
"10.0.0.1:7443"
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.longestCall



The seconds after its answer at which the service ends a call\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
180
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.others



What happens to a call whose number is not allowed, is hidden,
or cannot be read as a number\. No client sees it\. With ` ring `,
it rings on\. With ` decline `, the service declines it as soon as
it hears of it, so nobody can reach a person at the phone
without being on the list, emergency services that call back
included\. ` decline ` needs ` calls.country `\.



*Type:*
one of “ring”, “decline”



*Default:*

```nix
"ring"
```

*Declared by:*
 - [nix/modules/calls\.nix](../../nix/modules/calls.nix)



## puppetroid\.adapters\.\<name>\.chat\.enable



Whether to enable the adapter as a chat adapter: the module runs
` puppetroid-‹name› serve ` from ` package ` as the service
` puppetroid-‹name› `, makes its user, and puts a command of the
same name on the PATH that runs the program as that user
\.



*Type:*
boolean



*Default:*

```nix
false
```



*Example:*

```nix
true
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients



The clients of the API, by name\. A client is served only the
chats that ` puppetroid-‹name› chats allow <chat-id> ` gave it on
this machine, with ` --client ` or ` --reader `\. A name starts with a lower-case letter
and has up to 32 lower-case letters, digits and hyphens\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients\.\<name>\.send



Whether the client may send\. It has no default, because a
message can carry instructions from a stranger, and a
program that follows them must not answer unless the host
says so\. With ` false `, the client only reads: it cannot
be the client that answers in a chat, and its replies are
refused also in a chat where it answered before\.



*Type:*
boolean

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token\. The token
stays out of the configuration, and its hash may be public
when the token has 256 random bits:

```sh
token=$(openssl rand -hex 32)
printf 'sha256:%s\n' "$(printf %s "$token" | sha256sum | cut -d ' ' -f 1)"
```



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.listen



The address and port of the API, as ` HOST:PORT `\. The API has no
TLS, so use an address that only the clients reach\. The module
opens no firewall port\.



*Type:*
string matching the pattern \.+:\[0-9]+



*Default:*

```nix
"127.0.0.1:7441"
```



*Example:*

```nix
"10.0.0.1:7441"
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.maxFileBytes



The bytes of the largest received file that the adapter keeps\.
A message with a larger one is stored without it and says
` too_large `\. The device’s ` media.maxFileBytes ` applies first\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
20971520
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.maxTotalBytes



The bytes of received files that the adapter keeps in all, in
` files ` under its state directory\. Over this total the oldest
files go, and their messages say ` evicted `\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
104857600
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.replyLifetime



The seconds that a queued reply may wait\. A reply that the
adapter could not hand to the phone within that time is not
sent\. It ends as ` failed ` with the reason ` expired `\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
600
```

*Declared by:*
 - [nix/modules/chat\.nix](../../nix/modules/chat.nix)



## puppetroid\.adapters\.\<name>\.claims



The channels of ` device ` that the adapter acts on:
` sms `, ` calls `, or ` notifications/<package> ` for the
notifications of one app\. Any number of adapters may read a
channel, and one adapter of a device may claim it, or
evaluation fails\. A claim adds its read requirement to
` requires `: ` sms = true `, ` calls = true `, or
` apps.<package>.notifications = true `\. The owner refuses an
op that acts on a channel to an adapter without its claim\.



*Type:*
list of string matching the pattern sms|calls|notifications/\[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "notifications/com.example.messenger"
]
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.device



The device that the adapter may use\. This machine must declare it\.



*Type:*
string

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.grants



What each macro of the adapter may do on the screen, by the
macro’s name\. ` rights ` sets them from the adapter’s
file, and an adapter without a file sets them here\. An
adapter has grants or the whole screen, so grants beside
` screen = true ` in ` requires ` fail evaluation\. The
owner holds each lease of such an adapter to one grant, and
refuses a tap or a text on any other ID\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  send = {
    app = "com.example.messenger";
    tap = [
      "submit_button"
    ];
    text = [
      "message"
    ];
  };
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.grants\.\<name>\.app



The package of the app that the macro works in\.



*Type:*
string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Example:*

```nix
"com.example.messenger"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.grants\.\<name>\.tap



The resource IDs of the nodes that the macro may tap, without ` <app>:id/ `\.



*Type:*
list of string matching the pattern \[A-Za-z_]\[A-Za-z0-9_\.]\*



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "submit_button"
]
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.grants\.\<name>\.text



The resource IDs of the nodes that the macro may fill, without ` <app>:id/ `\.



*Type:*
list of string matching the pattern \[A-Za-z_]\[A-Za-z0-9_\.]\*



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "submit_button"
]
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.requires



Device state that the adapter needs, in the shape of a device\.
It merges into the declaration of ` device `, and two
different values for one item fail evaluation\.



*Type:*
module



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  apps = {
    "com.example.messenger" = {
      notifications = true;
      state = "installed";
    };
  };
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.rights



The adapter’s ` puppetroid.toml `, a file beside its code that
states what the adapter may do: ` app `, the package that it
knows, ` claims `, a list of ` notifications ` for those of
` app `, ` sms ` and ` calls `, and ` macro.<name> ` with ` tap ` and
` text `, the resource IDs without ` <app>:id/ `\. It adds to
` claims ` and ` grants `, and to
` requires ` that ` app ` is installed\. What the host
sets there merges with it\. An unknown key fails evaluation\.



*Type:*
null or absolute path



*Default:*

```nix
null
```



*Example:*

```nix
./puppetroid.toml
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.enable



Whether to enable the adapter as an MCP server: the module runs
` puppetroid adapter-mcp ‹name› ` as the service
` puppetroid-‹name› `, makes its user, and sets ` screen ` in
` requires `\. An agent reads and drives the screen through
its tools without a lease
\.



*Type:*
boolean



*Default:*

```nix
false
```



*Example:*

```nix
true
```

*Declared by:*
 - [nix/modules/mcp\.nix](../../nix/modules/mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.clients



The clients of the endpoint, by name\. The adapter keeps the refs
and the screens it showed for each client\. Several conversations
may share a client: each write names a screen that its own
conversation got\. A name starts with a lower-case letter and has
up to 32 lower-case letters, digits and hyphens\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/mcp\.nix](../../nix/modules/mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token, made as for
` chat.clients `\.



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/mcp\.nix](../../nix/modules/mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.listen



The address and port of the MCP endpoint ` /mcp `, as
` HOST:PORT `\. It has no TLS, so use an address that only the
clients reach\. The module opens no firewall port\.



*Type:*
string matching the pattern \.+:\[0-9]+



*Default:*

```nix
"127.0.0.1:7442"
```



*Example:*

```nix
"10.0.0.1:7442"
```

*Declared by:*
 - [nix/modules/mcp\.nix](../../nix/modules/mcp.nix)



## puppetroid\.adapters\.\<name>\.sms\.country



The calling code of the country whose numbers the phone’s SMS store
holds in the national form, with a single leading ` 0 `\. The SMS
adapter puts it in place of that ` 0 `, so both forms of a number are
one chat\. With ` null `, they are two chats\. Only the adapter of
` nixosModules.sms ` reads it\. A change gives the later messages of
such a number another chat ID\.



*Type:*
null or string matching the pattern \\+\[1-9]\[0-9]{0,3}



*Default:*

```nix
null
```



*Example:*

```nix
"+82"
```

*Declared by:*
 - [nix/modules/sms\.nix](../../nix/modules/sms.nix)



## puppetroid\.adapters\.\<name>\.user



The unix user that the adapter’s service runs as\. The module
adds it to the group ` puppetroid-adapters `, whose members may
open the owner’s socket\. It is not ` root ` or ` puppetroid `, and
two adapters do not share one\.



*Type:*
string



*Default:*

```nix
"puppetroid-${name}"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adbKeyFile



A file outside the store that holds the private key that the phones
authorized for USB debugging, as ` adb keygen ` writes it\. The owner’s
unit gets it as a credential and names it to the adb server alone\.
With ` null `, adb makes a key of its own in the owner’s home\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/puppetroid-adbkey"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.audioHelper\.package



The helper that carries the audio of a phone’s calls between Bluetooth
and the owner\. A device with ` audioLink.enable ` runs it\.



*Type:*
package



*Default:*

```nix
puppetroid.packages.x86_64-linux.puppetroid-audio
```

*Declared by:*
 - [nix/modules/audio-link\.nix](../../nix/modules/audio-link.nix)



## puppetroid\.audit\.hashKeyFile



A file outside the store that holds the key with which the owner
hashes a number or a text in an audit record\. The owner’s unit gets it
as the credential ` audit-hash-key `\. With ` null `, the owner picks a
random key each time it starts, so a hash matches only records since
that start\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/puppetroid-audit-hash-key"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.companion\.apk



The unsigned APK of the companion app, which an app with
` notifications ` or a device with ` lockOnUnplug `, ` sms `, or ` calls `
needs\. The owner’s unit signs it each time it starts\.



*Type:*
absolute path



*Default:*

```nix
puppetroid.packages.x86_64-linux.companion
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.companion\.keystoreFile



A keystore outside the store that holds the one key that signs the
companion\. Android refuses an update that another key signed, so a
new key means uninstalling the companion from each phone\. With
` null `, the owner installs no companion, and a device must already
have it when it sets ` lockOnUnplug `, ` sms ` or
` calls `, or has an app with ` notifications `\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/puppetroid-companion.keystore"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.companion\.keystorePasswordFile



A file outside the store whose first line is the password of
` puppetroid.companion.keystoreFile ` and of its key\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/puppetroid-companion.password"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices



The phones plugged into this machine, by device name\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps



Apps by package name\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  "com.example.messenger" = {
    appops = {
      package = {
        RUN_IN_BACKGROUND = "allow";
      };
    };
    notifications = true;
    permissions = {
      "android.permission.POST_NOTIFICATIONS" = "grant";
    };
    state = "installed";
  };
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.apk



The APK to install\. Its versionCode is a floor\. It needs a ` state `\.



*Type:*
null or absolute path



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.appops\.package



App op modes by op name as ` cmd appops get ` prints it\.



*Type:*
attribute set of (one of “allow”, “ignore”, “deny”, “default”, “foreground”)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  RUN_IN_BACKGROUND = "allow";
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.appops\.uid



App op modes by op name as ` cmd appops get ` prints it\.



*Type:*
attribute set of (one of “allow”, “ignore”, “deny”, “default”, “foreground”)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  RUN_IN_BACKGROUND = "allow";
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.notifications



Let adapters receive the app’s notifications\. It makes the
owner install the companion that
` puppetroid.companion.keystoreFile ` signs and allow
it as a notification listener\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.permissions



Runtime permissions of the app by permission name\.



*Type:*
attribute set of (one of “grant”, “deny”)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  "android.permission.POST_NOTIFICATIONS" = "grant";
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups



Popups the app is known to show, by name\. Before each write of
a lease or of a ` screen ` adapter, the owner closes the popups
whose ` when ` is on the screen, one after another and each at
most once: it taps the popup’s ` tap `, records the tap with the
name, and moves the version\. A write with ` seen ` is then
refused with ` stale ` and the name of the last one\. An
adapter’s ` requires ` cannot set it\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  notice = {
    tap = {
      text = "Do not show for 7 days";
    };
    when = {
      text = "Do not show for 7 days";
    };
  };
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap



The node to tap that closes the popup, searched in the app\.



*Type:*
submodule

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.class



The node’s ` class `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.desc



The node’s ` desc `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.index



Which match in document order, from 0\.



*Type:*
null or (unsigned integer, meaning >=0)



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.res_id



The node’s ` res_id `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.text



The node’s ` text `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when



A node that the popup shows, searched in the app\.



*Type:*
submodule

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.class



The node’s ` class `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.desc



The node’s ` desc `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.index



Which match in document order, from 0\.



*Type:*
null or (unsigned integer, meaning >=0)



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.res_id



The node’s ` res_id `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.text



The node’s ` text `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.state



The state of the app for user 0\. ` null ` leaves the install
alone, and the app still counts as listed for
` unlistedApps `\.



*Type:*
null or one of “installed”, “disabled”, “absent”



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.audioLink\.enable



Carry the audio of the phone’s calls between the phone and this
host over Bluetooth\. An adapter that answered a call then gets its
audio, and the owner ends the call when the audio link drops\. The
phone stays connected to this host between calls, so declare this
for a phone on which nobody takes or places calls by hand\. The start
of such a call reaches the host\. Other users of this host can open
a Bluetooth socket of their own and try to reach the phone at any
time\. The module does not stop that\. ` docs/design/boundary.md ` names
settings of the host that narrow it and says what they leave open\.
If the bond is missing, the owner opens Bluetooth settings on the
unlocked phone and pairs it with this host\. Pairing replaces any old
bond on the host\. The module runs BlueZ as root, and BlueALSA and a helper
each as a user of its own\. Nobody but root and these two users can
call BlueZ\. It needs ` calls `,
one device of a host may set it, and an adapter’s ` requires ` cannot
set it\. With ` false ` the calls carry no audio\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.audioLink\.name



The name of this host that the phone shows\. It is sent over the radio\.



*Type:*
string matching the pattern \[A-Za-z0-9]\[A-Za-z0-9 \._-]{0,30}



*Default:*

```nix
"puppetroid"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.audioLink\.wideband



Offer the phone the codec mSBC, which carries 16000 samples a
second\. ` false ` leaves CVSD alone, which carries 8000\.



*Type:*
boolean



*Default:*

```nix
true
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.calls



Let adapters see, answer, and end the phone’s calls\. The owner
installs the companion and makes it Android’s default dialer, so
the phone shows no call screen and no dial pad\. Android gives the
holder of that role the SMS permissions as well\. ` false ` takes the
role away, and Android gives it back to the phone’s own dialer\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.cliLeaseTimeout



The longest time in seconds that the CLI, such as
` puppetroid run --lease `, may ask for with one lease\. A value below
` leaseTimeout ` counts as ` leaseTimeout `\. An adapter’s ` requires `
cannot set it\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
600
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.dnd



Do Not Disturb, as ` cmd notification set_dnd ` names its states\.
` none ` silences every notification, alarm, and call\. Notification
listeners such as the companion still receive every notification\.
` null ` leaves Do Not Disturb alone\.



*Type:*
null or one of “off”, “priority”, “alarms”, “none”



*Default:*

```nix
null
```



*Example:*

```nix
"none"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.idleScreen



The screen that the owner restores after each lease\. ` home ` presses
the home key\. ` null ` restores nothing\.



*Type:*
null or value “home” (singular enum)



*Default:*

```nix
null
```



*Example:*

```nix
"home"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.inputMethod



The component name of the default input method\.



*Type:*
null or string



*Default:*

```nix
null
```



*Example:*

```nix
"com.android.adbkeyboard/.AdbIME"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.keepApps



Third-party apps that ` unlistedApps ` = ` "remove" ` leaves on
the phone, such as apps that a person installs from the store\. A
pattern is a package name, or a package name and ` .* ` for every
package under it: ` com.example.shop.* ` keeps
` com.example.shop.app ` and not ` com.example.shop ` or
` com.example.shopping `\. A pattern never installs or removes an app,
and an app under ` apps ` follows its ` state `\.
Patterns beside ` unlistedApps ` = ` "keep" ` fail evaluation\.
An adapter’s ` requires ` cannot set it\.



*Type:*
list of string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*(\\\.\\\*)?



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "com.example.maps"
  "com.example.shop.*"
]
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.leaseTimeout



The longest time in seconds that an adapter may hold the phone with
one lease, and the time of a lease that asks for none\. Reconcile
waits for the lease to end\. An adapter’s ` requires ` cannot set it\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
60
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.lockOnUnplug



Lock the phone when it loses USB power\. The owner installs the
companion, allows it as a notification listener, and makes it a
device admin that may only lock the screen\. ` false ` removes that
admin\. A lock stops nobody unless the phone has a PIN, a pattern,
or a password\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.media\.maxAge



The most seconds that the owner keeps a file while an adapter that
reads it has not acknowledged its notification\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
86400
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.media\.maxFileBytes



The largest file in bytes that the companion reads from a
notification’s message or from an MMS\. A larger one is not read, and
its message says ` too_large `\. An adapter’s ` requires ` cannot set it\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
16777216
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.media\.maxTotalBytes



The bytes of such files that the companion keeps on the phone, and
that the owner keeps in memory, until adapters acknowledge their
notifications\. Past it the oldest file goes first\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
67108864
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.panel



The display panel\. ` off ` turns the panel off while Android keeps
drawing, and turns it off again within seconds when the phone wakes\.
` null ` leaves the panel alone\.



*Type:*
null or one of “on”, “off”



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.screen



Let adapters lease the phone and read and drive its screen\. Any
number of adapters may set it in ` requires `, and the write
turn lets one of them act at a time\. It changes nothing on the
phone\. The CLI leases without it\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.serialFile



A file outside the store that holds the serial of the phone, as
` adb devices ` prints it\. The owner’s unit gets it as a credential\.
Without it the device gets the finding ` NO_SERIAL `\. An adapter’s
` requires ` cannot set it\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/puppetroid-phone1-serial"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.serverIdle



The seconds that the uiautomator server keeps running after a phone
op outside a lease, so that the next such op of any adapter skips
its start\. A lease, a reconcile run, and ` device.shell ` stop it
first\. 0 stops it after each op, for a phone whose accessibility
services must stay bound, because Android unbinds them while the
server runs\. An adapter’s ` requires ` cannot set it\.



*Type:*
integer between 0 and 86400 (both inclusive)



*Default:*

```nix
0
```



*Example:*

```nix
10
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.settings\.global



Settings in the ` global ` namespace\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.settings\.secure



Settings in the ` secure ` namespace\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.settings\.system



Settings in the ` system ` namespace\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.sms



Let adapters read the phone’s SMS store and send SMS\. The owner
installs the companion and grants it ` READ_SMS `, ` RECEIVE_SMS `, and
` SEND_SMS `\. ` false ` revokes them, unless the device sets
` calls `, whose role brings them\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.unlistedApps



What to do with apps that the declaration does not list\.



*Type:*
one of “keep”, “remove”



*Default:*

```nix
"keep"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.wifi



Wi-Fi networks by label, which the owner keeps suggested to the phone\.
The owner’s unit gets both files as credentials\. Other networks that
adb suggested are removed, unless adding one of these fails in the
same run\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  home = {
    passphraseFile = "/run/secrets/wifi-home/passphrase";
    security = "wpa2";
    ssidFile = "/run/secrets/wifi-home/ssid";
  };
}
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.passphraseFile



A file outside the store that holds the passphrase, which ` wpa2 ` and ` wpa3 ` need\.



*Type:*
null or absolute path not in the Nix store



*Default:*

```nix
null
```



*Example:*

```nix
"/run/secrets/wifi-home/passphrase"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.security



The security type of the network\.



*Type:*
one of “open”, “owe”, “wpa2”, “wpa3”

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.ssidFile



A file outside the store that holds the SSID\. An SSID names a
place, so it stays out of the repository\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/wifi-home/ssid"
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.interval



Seconds between scheduled reconcile runs\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
300
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.operators



Users who work on the phones without root\. The module adds them to
the group ` puppetroid-operators `, which may open the owner’s socket
and the CLI socket of each chat adapter and of the call service, and
may start, stop and restart the services of these\. The owner counts
them as the CLI, and its audit records each of their requests:
` puppetroid observe `, ` plan `, and ` apply ` read the phone’s state,
show what a run would change, and run reconcile now;
` puppetroid shell [<device>] -- <argv> ` runs a command on the phone;
` puppetroid run ` reads and drives the screen with a script;
` puppetroid access ` prints the rights of the adapters;
` puppetroid audit verify ` and ` audit find ` check and search the
audit\. ` puppetroid <name> `, or ` puppetroid-<name> `, runs the CLI
of such an adapter as the adapter’s user, and the adapter’s relay logs
each command\. An adapter’s user is no operator\.



*Type:*
list of string



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "alice"
]
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.uiautomator\.apk

The APK of the uiautomator server, which the owner runs on a phone
to read and change its screen\.



*Type:*
absolute path



*Default:*

```nix
puppetroid.packages.x86_64-linux.uiautomator
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)


