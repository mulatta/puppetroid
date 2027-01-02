# The options of the NixOS module

This page is generated from the options that [`nix/modules`](../../nix/modules) declares. Do not edit it. Change an option there, then run `nix run .#reference` to write the page again.

## puppetroid\.enable



Whether to enable the puppetroid owner, its socket, its adb server, and the udev rule for Android phones\.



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



The package of the owner and the CLI\. The flake’s module sets it\.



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
credentials\. It needs ` puppetroid.enable `,
` networking.firewall.enable `, and
` networking.nftables.enable `, or evaluation fails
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



The declared device that joins the access point\. It names a device
that this machine declares, or evaluation fails\. The module declares
` wifi.access_point ` for it, with ` security = "wpa2" ` and the SSID and
passphrase from ` ssidFile ` and ` passphraseFile `\.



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



` true ` writes each DNS query of the phone and its answer to the journal
of ` dnsmasq.service `\. The connection log holds addresses only, and this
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
characters\. hostapd reads it, and the owner gets it as the credential
` wifi-<device>-access_point-psk `, the way it gets any ` wifi ` label, so
the passphrase is named once\. The passphrase is what identifies the
phone, since a phone that randomizes its MAC address has no other
stable identity\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/puppetroid-ap/passphrase"
```

*Declared by:*
 - [nix/modules/access-point\.nix](../../nix/modules/access-point.nix)



## puppetroid\.accessPoint\.resolvers



The resolvers that dnsmasq forwards the phone’s queries to\. They are named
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



A file outside the store that holds the SSID\. hostapd reads it, and
the owner gets it as the credential ` wifi-<device>-access_point-ssid `,
the way it gets any ` wifi ` label, so the SSID is named once\.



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
 - [nix/modules/adapters/sms\.nix](../../nix/modules/adapters/sms.nix)
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)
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



Whether to enable the adapter as
[the call service](\.\./guide/call-service\.md\#declaring-it): the
module runs ` bin/puppetroid-‹name› serve ` from ` package `
as the service ` puppetroid-‹name› `, makes its user, and puts a
command of the same name on the PATH that runs the program as
that user\. The service has a state directory of its own and the
sandbox of a chat adapter\. Clients get the calls of each number
that ` puppetroid-‹name› allow <number> ` allowed on this
machine, and ` calls.others ` says what happens to the
rest\. It needs the claim ` calls ` in ` claims `, and an
adapter sets one of ` chat `, ` screenMcp ` and
` calls `, or evaluation fails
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
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients



The clients of the API, by name\. Each one sees the calls of the
allowed numbers, and with ` calls.others ` set to ` serve `
those of strangers, and may answer them\. The one that answers a call
has it alone, until a client with
` calls.clients.<name>.take ` takes it\. At least one client is declared, and a name
matches ` [a-z][a-z0-9-]{0,31} `, or evaluation fails\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients\.\<name>\.dial



Whether this client may place calls\. With ` listed `, it
calls each number that ` allow ` allowed, when it is one of
` calls.country ` or has no country code\. With
` any `, it calls each number of ` calls.country `
that is not blocked\. Neither calls a number that
` calls.neverDial ` names\. A value other than
` none ` needs ` calls.country `, or evaluation
fails, and the device needs
` puppetroid.devices.<name>.dial.enable `\.
See [Placing a call](\.\./guide/call-service\.md\#placing-a-call)\.



*Type:*
one of “none”, “listed”, “any”



*Default:*

```nix
"none"
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients\.\<name>\.record



What the service records of a call while this client
holds it\. With ` sent `, the audio that the client sent,
as the other party got it\. With ` both `, also the audio
of the other party, as the second channel of the same
file\. With ` off `, nothing\. The files are FLAC, stay in
the state directory of the service for
` calls.keepRecordings ` days, and leave it only
through ` puppetroid-<name> recordings export `\. No route
of the API serves one\. Recording both sides of a call
can need the consent of the other party, depending on
where the call takes place\.
See [Recordings](\.\./guide/call-service\.md\#recordings)\.



*Type:*
one of “sent”, “both”, “off”



*Default:*

```nix
"sent"
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients\.\<name>\.take



Whether this client may take a call from the client that
holds it, while the other party stays connected\. It may
take each call that a client answered, also from a client
that has the same right\. See
[Taking a call over](\.\./guide/call-service\.md\#taking-a-call-over)\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token, made as for
` chat.clients `, as
[the chat API](\.\./design/chat\.md\#api) has it\. Two clients
do not share a hash, or evaluation fails\.



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.country



The calling code of the country whose numbers the phone shows
in the national form\. The service puts it in place of
` calls.nationalPrefix ` before it looks the number up\.
With ` null `, a call that shows such a number reaches no client\.
It is also the one country whose numbers a client with
` calls.clients.<name>.dial ` may call\.
See [Numbers](\.\./guide/call-service\.md\#numbers)\.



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
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.dialsPerDay



The most calls that the clients together place in 24 hours\. A
dial that failed does not count\. It matters only when a client
has ` calls.clients.<name>.dial `\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
20
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.keepRecordings



The days after its end at which the service deletes a recording
of a call, its file and its row\. The hashes of the recording
stay in the owner’s audit for as long as the audit keeps its
records\. See [Recordings](\.\./guide/call-service\.md\#recordings)\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
30
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.listen



The address and port of the API, as ` HOST:PORT `\. The API has no
TLS, and it carries tokens and the voices of a call, so the
network has to encrypt\. Use an address that only the clients
reach\. The module opens no firewall port\.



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
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.longestCall



The seconds after its answer at which the service ends a call\.
It cuts off whatever is said then\. The voice program says its
goodbye at least 15 seconds before, so for a longer talk raise
this along with ` end.seconds ` of the brief\.
For a call that a client took, ` calls.longestTaken ` is
the limit when it is longer\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
200
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.longestTaken



The seconds after its answer at which the service ends a call
that a client took from another one\. It counts from the answer
and not from the take, so a later take adds nothing\. A value
below ` calls.longestCall ` has no effect, because a take
shortens no call\. It matters only when a client has
` calls.clients.<name>.take `\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
3600
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.nationalPrefix



The digits that a number of ` calls.country ` starts
with in the national form, in place of the country code\. The
service takes them off a number that has no ` + `, and puts
` calls.country ` there\. With ` "" `, the country has no
such digits, and the service gives the country code to no
number\. With ` null `, the service uses ` 0 ` for the 102 calling
codes of which it knows that their numbers have it, and ` "" `
for each other one\. A value that is not 0 to 3 digits fails
evaluation, and so does a value without
` calls.country `\.
See [Numbers](\.\./guide/call-service\.md\#numbers)\.



*Type:*
null or string matching the pattern \[0-9]{0,3}



*Default:*

```nix
null
```



*Example:*

```nix
"1"
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.neverDial



How the numbers start that no client dials: a ` + `, the country
code and the digits after it, without
` calls.nationalPrefix `\. With ` +8260 `, no client dials
060 in South Korea\. A number that starts with an entry is
refused for each
client with ` calls.clients.<name>.dial `, also when
` allow ` allowed it\. The list is empty by default, so the service
keeps no number of ` calls.country ` from a client by
itself\. An entry that is not a ` + ` and 1 to 15 digits fails
evaluation, and the service does not start with an entry that
keeps a ` 0 ` that no number has after its calling code, such as
` +82060 `\. See
[Placing a call](\.\./guide/call-service\.md\#placing-a-call)\.



*Type:*
list of string matching the pattern \\+\[1-9]\[0-9]{0,14}



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "+8260"
]
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.calls\.others



What happens to a call whose number is neither allowed nor
blocked, is hidden, or cannot be read as a number\. With ` ring `,
it rings on and no client sees it\. With ` decline `, the service
declines it as soon as it hears of it, so nobody can reach a
person at the phone without being on the list, emergency
services that call back included\. With ` serve `, each client sees
it with ` stranger ` as its ` caller ` and may answer it\. The call
of a blocked number is declined with each of the three\.
` decline ` and ` serve ` need ` calls.country `, or
evaluation fails\. See
[Calls of others](\.\./guide/call-service\.md\#calls-of-others)\.



*Type:*
one of “ring”, “decline”, “serve”



*Default:*

```nix
"ring"
```

*Declared by:*
 - [nix/modules/adapters/calls\.nix](../../nix/modules/adapters/calls.nix)



## puppetroid\.adapters\.\<name>\.chat\.enable



Whether to enable the adapter as a chat adapter: the module runs
` bin/puppetroid-‹name› serve ` from ` package ` as the service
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
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients



The clients of the API, by name\. A client is served only the
chats that ` puppetroid-‹name› chats allow <chat-id> ` gave it on
this machine, with ` --send ` or ` --read `, unless its ` read ` is
` any `\. At least one
client is declared, and a name matches ` [a-z][a-z0-9-]{0,31} `,
or evaluation fails\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients\.\<name>\.read



Which chats the client reads\. With ` listed `, those that
` chats allow <chat-id> ` gave it\. With ` any `, every chat
that ` chats deny ` did not close, also one that a stranger
begins, from its first message on\. The client is served
nothing that the service stored before it first started
with ` any `\.
Messages can hold codes to sign in and the business of
other people, so give ` any ` only to a client that may see
all of it\.



*Type:*
one of “listed”, “any”



*Default:*

```nix
"listed"
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients\.\<name>\.send



Where the client may send\. With ` none `, nowhere: the
client only reads, whatever ` chats allow ` said, and its
replies are refused also in a chat where it answered
before\. With ` listed `, in each chat where
` chats allow <chat-id> --send ` named it as the client that
answers\. With ` any `, in every chat that it reads, also
where another client answers\. That client goes on
answering, and the adapter does not tell it of the
message\. See
[Two clients that send to one chat](\.\./design/chat\.md\#two-clients-that-send-to-one-chat)\.
The option has no default, so evaluation fails with the
client’s name until the host states it\. A message can
carry instructions from a stranger, and a program that
follows them must not answer unless the host says so\.



*Type:*
one of “none”, “listed”, “any”

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token, as
` sha256:<hex> `\. Two clients do not share a hash, or
evaluation fails\. The token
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
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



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
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.maxFileBytes



The bytes of the largest received file that the adapter keeps\.
A message with a larger one is stored without it and says
` too_large `\. The device’s ` media.maxFileBytes ` applies first\.
A value above ` chat.maxTotalBytes ` fails evaluation\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
20971520
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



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
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.replyLifetime



The seconds that a queued reply may wait\. A reply that the
adapter could not hand to the phone within that time is not
sent\. It ends as ` failed ` with the reason ` expired `\. For a
reply in several pieces, the time of each later piece counts
from the send of the piece before it\.



*Type:*
positive integer, meaning >0



*Default:*

```nix
600
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.sendFiles



Whether clients can send files\. Each file brings the app to the
front and opens the conversation, so a host turns this on itself\.
The adapter tells a file as ` executed ` when the app has read it to
its end and a sent file is on the screen, and otherwise as
` unknown `\. An older file on the screen can stand for one that the
app read and did not send\.
The adapter shares to the app of the grant ` share ` in
` grants `, and evaluation fails without it\.
` nixosModules.kakaotalk ` sets that grant itself\. The adapter of
` nixosModules.sms ` takes no files, and does not start with this
option\. See
[An app that takes files](\.\./design/chat\.md\#an-app-that-takes-files)\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.chat\.sendsPerMinute



At most how many messages the service sends in a minute, for
all chats and all clients together, the operator’s ` send `
included\. With ` null `, the service has no limit\. The phone
takes one message at a time, so the pace is what the phone
and the app take\. The adapter knows no limit of the app\. A
host that wants to slow the service sets a number from 1 to
60000, as ` serve --sends-per-minute ` takes it\. A reply of a
client that waits longer than ` chat.replyLifetime `
is not sent\. With a number, the service sends at most
that many messages in any 60 seconds, so of the replies that
start to wait at the same moment no more than that are sent
for each minute of ` chat.replyLifetime ` that has
begun\. A later piece of a reply in several
pieces starts to wait when the piece before it is sent, so
the number does not bound one reply\. An item of the
operator’s ` send ` does not read
` chat.replyLifetime `\. It always waits up to 600
seconds\.



*Type:*
null or integer between 1 and 60000 (both inclusive)



*Default:*

```nix
null
```



*Example:*

```nix
20
```

*Declared by:*
 - [nix/modules/adapters/chat\.nix](../../nix/modules/adapters/chat.nix)



## puppetroid\.adapters\.\<name>\.claims



The channels of ` device ` that the adapter acts on:
` sms `, ` calls `, or ` notifications/<package> ` for the
notifications of one app\. Any number of adapters may read a
channel, and one adapter of a device may claim it, or
evaluation fails\. A claim adds its read requirement to
` requires `: ` sms = true `, ` calls = true `, or
` apps.<package>.notifications = true `\. The owner reads the
claims, and refuses a config with a malformed key, a key
that two adapters of one device claim, or a key without its
read requirement\. The owner’s gate refuses an op that acts
on a channel to an adapter that does not hold its claim, see
[The socket](\.\./design/owner\.md\#the-socket)\.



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



The device that the adapter may use\. It names a device that
this machine declares, or evaluation fails\.



*Type:*
string

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.adapters\.\<name>\.grants



What each macro of the adapter may do on the screen, by the
macro’s name\. ` rights ` sets them from the adapter’s
file, and an adapter without a file sets them here\. An
adapter has grants, a list of apps or the whole screen, so
grants beside ` screenMcp.apps ` or beside
` screen = true ` in ` requires ` fail evaluation and
parsing\. The owner holds each lease of such an adapter to
one grant, and refuses a tap or a text on any other ID, see
[The screen of a macro](\.\./design/screen\.md\#the-screen-of-a-macro)\.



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



Device state that the adapter needs, in the shape of the
device options, such as
` apps.<package>.notifications = true `\. The module system
merges it into the declaration of ` device `\. When the
device and an adapter, or two adapters, give one item
different values, evaluation fails\. An adapter gets the
whole screen only when it sets ` screen = true ` here, as
` screenMcp.apps ` does with ` "all" `, see
[The socket](\.\./design/owner\.md\#the-socket)\.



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
See
[The adapter’s file](\.\./design/adapters\.md\#the-adapters-file)\.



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
` puppetroid adapter-mcp ‹name› ` from the puppetroid package as
the service ` puppetroid-‹name› `, and makes its user\. An agent
reads and drives the ` screenMcp.apps ` through its tools
without a lease, and keeps the screen between two calls, see
` puppetroid.devices.<name>.holdIdle `\. It and
` chat.enable ` both name that service, so one adapter
that sets both fails evaluation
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
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.apps



The packages of the apps that the agent may open, read and act
on, or ` "all" ` for the whole screen\. The host has to choose,
because an agent with the whole screen can read and write in a
messenger whose chats another adapter keeps from it\. So
evaluation fails while this is not set or is an empty list\. The
settings, the launcher, the notification shade and a permission dialog
are apps too\. While an app is in front that the list lacks, the
agent can go home or open an app of the list, and it is not
told which app that is\. The owner holds the adapter to the
list, see
[The apps of an adapter](\.\./design/screen\.md\#the-apps-of-an-adapter),
which also says what a list does not stop\. Each app of the list
adds ` apps.<package>.state = "installed" ` to
` requires `, and ` "all" ` adds ` screen = true `\. The list
holds for every client\. Two lists need two adapters\.



*Type:*
null or value “all” (singular enum) or list of string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Default:*
none, and evaluation fails until it is set



*Example:*

```nix
[
  "com.example.shop"
]
```

*Declared by:*
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.capture



The packages of the apps that the agent may take a picture of
and tap by a point of that picture, for an app that draws its
content without nodes, such as a map\. ` "all" ` is every app
that ` screenMcp.apps ` lets the agent use\. None by
default, whatever ` screenMcp.apps ` holds,
because a picture shows more than the nodes and goes to the
provider of the agent’s model\. A notification that covers the
app is in the picture too\. An app that
` screenMcp.apps ` lacks fails evaluation\. See
[A picture of the screen](\.\./design/screen\.md\#a-picture-of-the-screen)\.



*Type:*
value “all” (singular enum) or list of string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "com.example.map"
]
```

*Declared by:*
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.clients



The clients of the endpoint, by name\. The adapter keeps the refs
and the screens it showed for each client\. Several conversations
may share a client: each write names a screen that its own
conversation got\. At least one client is declared, and a name
matches ` [a-z][a-z0-9-]{0,31} `, or evaluation fails\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



## puppetroid\.adapters\.\<name>\.screenMcp\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s bearer token, made as for
` chat.clients `\. Two clients do not share a hash,
or evaluation fails\.



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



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
 - [nix/modules/adapters/screen-mcp\.nix](../../nix/modules/adapters/screen-mcp.nix)



## puppetroid\.adapters\.\<name>\.sms\.country



The calling code of the country whose numbers the phone’s SMS store
holds in the national form, with a single leading ` 0 `\. The
[SMS adapter](\.\./design/chat\.md) puts it in place of that ` 0 `,
so both forms of a number are one chat\. It does so for the
[102 calling codes](\.\./guide/call-service\.md\#numbers) whose
numbers drop the ` 0 `\. With any other code, such as ` +39 `, and
with ` null `, the two forms are two chats\. Only the adapter of
` nixosModules.sms ` reads it, and evaluation warns when it is set
without ` chat.enable `\. A change gives the later messages of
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
 - [nix/modules/adapters/sms\.nix](../../nix/modules/adapters/sms.nix)



## puppetroid\.adapters\.\<name>\.user



The unix user that the adapter’s service runs as\. It is a
fixed user, because the owner looks it up by name\. With
` chat.enable `, ` screenMcp.enable ` or
` calls.enable ` the module declares it, and otherwise
the host does\. The module adds it to the group
` puppetroid-adapters `, whose members may open the owner’s
socket\. It is not ` root `, ` puppetroid ` or ` puppetroid-gateway `, and two adapters do
not share one, or evaluation fails\.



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
unit loads it as the credential ` adb-key `, and the owner names it to
the adb server alone\. With ` null `, adb makes a key of its own in the
owner’s home\. See
[The adb key](\.\./guide/host-and-phone\.md\#the-adb-key)\.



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
and the owner\. A device with ` audioLink.enable ` runs it\. The flake’s
module sets it\.



*Type:*
package



*Default:*

```nix
puppetroid.packages.x86_64-linux.puppetroid-audio
```

*Declared by:*
 - [nix/modules/audio-link\.nix](../../nix/modules/audio-link.nix)



## puppetroid\.audit\.contentDays



For how many days the owner keeps
[what a caller got to see of a screen, touched, typed and ran](\.\./design/audit\.md\#the-content-of-an-op)\.
The records themselves stay for as long as the audit keeps its months\.



*Type:*
integer between 1 and 3650 (both inclusive)



*Default:*

```nix
30
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.audit\.hashKeyFile



A file outside the store that holds the key with which the owner
hashes a number or a text in an
[audit record](\.\./design/audit\.md\#the-audit)\. The owner’s unit loads it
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



## puppetroid\.audit\.outputBytes



How many bytes the outputs of ` puppetroid shell ` in
[the content](\.\./design/audit\.md\#the-content-of-an-op) may take
together\. Over it, the owner deletes the oldest outputs, also before
` contentDays ` have passed, and leaves a record of how many\. One output
takes about 512 KiB at most, and no less than 4 KiB counts for it\.



*Type:*
integer of at least 10000000



*Default:*

```nix
500000000
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.audit\.pictureBytes



How many bytes the pictures of
[the content](\.\./design/audit\.md\#the-content-of-an-op) may take
together\. Over it, the owner deletes the oldest pictures, also before
` contentDays ` have passed, and leaves a record of how many\. One picture
takes at most 300 kB\.



*Type:*
integer of at least 10000000



*Default:*

```nix
2000000000
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.clients



The persons and agents that work on a phone with a token, by name\. The
owner holds each to its rights, see
[The client socket](\.\./design/owner\.md\#the-client-socket)\. Only the
user ` puppetroid-gateway ` can open that socket, and no service runs as
that user yet\. A name matches ` [a-z][a-z0-9-]{0,31} `, or evaluation
fails\.



*Type:*
attribute set of (submodule)



*Default:*

```nix
{ }
```



*Example:*

```nix
{
  agent = {
    device = "phone";
    tokenHash = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
    apps = [ "com.example.shop" ];
  };
}

```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.apps



The packages of the apps that the client may open, read and act
on, ` "all" ` for the whole screen, or ` [ ] ` for a client that only
has other rights\. The host has to choose, because a client with
the whole screen can read and write in every messenger\. The
owner holds the client to the list as it holds an adapter, see
[The apps of an adapter](\.\./design/screen\.md\#the-apps-of-an-adapter)\.
Each app of the list adds ` apps.<package>.state = "installed" `
to ` device `, and ` "all" ` adds ` screen = true `\.



*Type:*
null or value “all” (singular enum) or list of string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Default:*
none, and evaluation fails until it is set



*Example:*

```nix
[
  "com.example.shop"
]
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.audit



Whether the client may read the audit of its phone\. The audit holds what every other party saw on that phone, typed
and ran, with its pictures and outputs\. This right also opens
` access.list `, the rights of each party of that phone\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.capture



The packages of the apps that the client may take a picture of
and tap by a point of that picture\. ` "all" ` is every app that
` apps ` lets it use\. A picture shows more than the nodes\.
An app that ` apps ` lacks fails evaluation\. See
[A picture of the screen](\.\./design/screen\.md\#a-picture-of-the-screen)\.



*Type:*
value “all” (singular enum) or list of string matching the pattern \[A-Za-z]\[A-Za-z0-9_]\*(\\\.\[A-Za-z]\[A-Za-z0-9_]\*)\*



*Default:*

```nix
[ ]
```



*Example:*

```nix
[
  "com.example.map"
]
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.configure



Whether the client may compare the phone with its declaration and run reconcile\. It opens ` device.observe `, ` device.plan ` and ` device.reconcile `\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.device



The phone of the client\. Each request runs on it, and a request
that names another phone is refused\. Two phones need two clients\.
It names a device that this machine declares, or evaluation
fails\.



*Type:*
string

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.readOnly



Whether the client may only look\. It then starts no app, and it
taps, types, swipes, scrolls and presses nothing\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.services



Whether the client may run the commands of a service, such as ` chats allow `\. Nothing uses this right yet\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.shell



Whether the client may run a command in the phone’s shell with ` device.shell `\. No list of ` apps ` binds a command, so this right reaches
everything that the shell user of the phone does\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.take



Whether the client may take the phone from another party\. Nothing uses this right yet\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.clients\.\<name>\.tokenHash



The SHA-256 hash of the client’s token, made as for
` puppetroid.adapters.<name>.chat.clients `\. A token does
not end by itself\. Another hash, or a config without the client,
ends it at the next reload, closes its connections, and refuses its
ops that wait\. Two clients do not share a hash, or evaluation
fails\.



*Type:*
string matching the pattern sha256:\[0-9a-f]{64}



*Example:*

```nix
"sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
```

*Declared by:*
 - [nix/modules/clients\.nix](../../nix/modules/clients.nix)



## puppetroid\.companion\.apk



The unsigned APK of the
[companion](\.\./design/companion\.md\#the-companion) app, which an app
with ` notifications ` or a device with ` lockOnUnplug `, ` sms `, or
` calls ` needs\. The owner’s unit signs it each time it starts\. The
flake’s module sets it to the ` companion ` package of
` x86_64-linux `\.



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
` null `, the owner has no companion to install, so a device that
needs it, for an app’s ` notifications `, ` lockOnUnplug `,
` sms ` or ` calls `, must already have it, or it gets
the finding ` NOT_INSTALLABLE `\. It and
` puppetroid.companion.keystorePasswordFile ` are both set or
both ` null `, or evaluation fails\. See
[The companion’s signing key](\.\./guide/host-and-phone\.md\#the-companions-signing-key)\.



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
` puppetroid.companion.keystoreFile ` and of its key\. Both
are set or both are ` null `, or evaluation fails\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.apk



The APK to install\. Its versionCode is a floor: an installed
version that is equal or newer satisfies it\. For an
` installed ` app without an APK, puppetroid checks that the
app is present and never installs it\. An APK without a
` state ` fails evaluation and parsing\.



*Type:*
null or absolute path



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.appops\.package



App op modes by op name\. The UID scope and the package
scope are declared apart\. A name is the one that
` cmd appops get ` prints, such as ` RUN_IN_BACKGROUND `,
not the ` android: ` form\. When the package is not on the
phone and this run does not install it, ` ignore `,
` deny `, and ` default ` need nothing, and ` allow ` and
` foreground ` get the finding ` NO_PACKAGE `\. An op that
` cmd appops get ` cannot read gets ` COMMAND_FAILED `, and
the rest of the run goes on\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.appops\.uid



App op modes by op name\. The UID scope and the package
scope are declared apart\. A name is the one that
` cmd appops get ` prints, such as ` RUN_IN_BACKGROUND `,
not the ` android: ` form\. When the package is not on the
phone and this run does not install it, ` ignore `,
` deny `, and ` default ` need nothing, and ` allow ` and
` foreground ` get the finding ` NO_PACKAGE `\. An op that
` cmd appops get ` cannot read gets ` COMMAND_FAILED `, and
the rest of the run goes on\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.notifications



` true ` lets adapters receive the app’s notifications\. One
app with ` true ` makes the owner install the
[companion](\.\./design/companion\.md\#the-companion) that
` puppetroid.companion.keystoreFile ` signs and allow
it as a notification listener\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.permissions



Runtime permissions of the app by permission name, each
` grant ` or ` deny `\. puppetroid leaves undeclared permissions
alone\. A granted install-time permission satisfies ` grant `\.
A declaration that would change an install-time permission,
or that names a permission the package does not request,
gets the finding ` NOT_RUNTIME `\. When the package is not on
the phone and this run does not install it, ` deny ` needs
nothing and ` grant ` gets the finding ` NO_PACKAGE `\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups



Popups the app is known to show, by name\. A popup has ` when `, a
node that the popup shows, and ` tap `, the node that closes it\.
Each is one step of a selector: ` text `, ` desc `, ` res_id `,
` class `, and ` index `\. The owner searches both in the app’s
package\. Before each write of
a lease or of a ` screen ` adapter, the owner closes the popups
whose ` when ` is on the screen, one after another and each at
most once: it taps the popup’s ` tap `, records the tap with the
name, and moves the version\. A write with ` seen ` is then
refused with ` stale ` and the name of the last one\. See
[Known popups](\.\./design/screen\.md\#known-popups)\. An adapter
that sets it in ` requires ` fails evaluation and parsing,
because a rule taps on the device for every writer\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap



The node to tap that closes the popup, searched in the app\.



*Type:*
submodule

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.class



The node’s ` class `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.desc



The node’s ` desc `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.index



Which match in document order, from 0\.



*Type:*
null or (unsigned integer, meaning >=0)



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.res_id



The node’s ` res_id `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.tap\.text



The node’s ` text `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when



A node that the popup shows, searched in the app\.



*Type:*
submodule

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.class



The node’s ` class `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.desc



The node’s ` desc `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.index



Which match in document order, from 0\.



*Type:*
null or (unsigned integer, meaning >=0)



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.res_id



The node’s ` res_id `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.popups\.\<name>\.when\.text



The node’s ` text `, as ` screen.read ` names it\.



*Type:*
null or non-empty string



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.apps\.\<name>\.state



The state of the app for user 0\. A ` disabled ` app without
` apk ` that is not on the phone needs nothing\. An
` absent ` app is uninstalled for user 0\. ` null ` leaves the
install alone, so an app listed only for its permissions,
app ops, or notifications is neither installed nor removed\.
The app still counts as listed for ` unlistedApps `\.



*Type:*
null or one of “installed”, “disabled”, “absent”



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.audioLink\.enable



` true ` carries the audio of the phone’s calls between the phone and
this host over Bluetooth\. An adapter that answered a call then gets its
audio, and the owner ends the call when the audio link drops\. The
phone stays connected to this host
[all the time](\.\./design/audio-link\.md\#why-the-link-stays-up), except
during the call of an app\. Other users of this host can open
a Bluetooth socket of their own and try to reach the phone at any
time\. The module does not stop that\. ` docs/design/boundary.md ` names
settings of the host that narrow it and says what they leave open\.
If the bond is missing, the owner opens Bluetooth settings on the
unlocked phone and pairs it with this host\. Pairing replaces any old
bond on the host\. The module runs BlueZ as root, and BlueALSA and the
[helper](\.\./design/calls\.md\#the-audio-of-a-call)
each as a user of its own, and takes over the host’s bus policy for
BlueZ and BlueALSA\. Nobody but root and these two users can
call BlueZ\. It needs ` calls `, and
one device of a host may set it, because one controller serves one
phone\. Evaluation fails otherwise\. An adapter’s ` requires ` cannot
set it\. With ` false ` the calls carry no audio\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.audioLink\.name



The radio name of this host that the phone shows\. It is
` puppetroid ` by default, so that the host’s own name is not sent
over the radio\.



*Type:*
string matching the pattern \[A-Za-z0-9]\[A-Za-z0-9 \._-]{0,30}



*Default:*

```nix
"puppetroid"
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.audioLink\.wideband



` true ` offers the phone the codec mSBC, which carries 16000 samples
a second, and a call has them when the phone can\. ` false ` leaves
CVSD alone, which carries 8000\.



*Type:*
boolean



*Default:*

```nix
true
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.calls



` true ` lets the adapters that require it see, answer, and end the
phone’s calls through the
[call ops](\.\./design/calls\.md\#call-ops)\. The owner installs the
[companion](\.\./design/companion\.md\#the-companion) and gives it
Android’s default dialer role, so the phone shows no call screen
and no dial pad of its own\. Android grants the role’s holder the
SMS permissions that it requests, see
[The dialer role](\.\./design/calls\.md\#the-dialer-role)\. ` false `
takes the role away from the companion whenever the companion
holds it, and Android gives the role back to the phone’s own
dialer\. A dialer role that another app holds is left alone\. A
companion that Android does not let hold the role gets
` COMMAND_FAILED `, and a missing one gets ` NO_PACKAGE `\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.cliLeaseTimeout

The longest time in seconds that the CLI may ask for with one lease,
as [` puppetroid run --lease `](\.\./design/cli\.md\#run) does\. A value
below ` leaseTimeout ` counts as ` leaseTimeout `\. A
lease of the CLI that asks for no time still gets
` leaseTimeout `\. An operator is trusted with the turn, as
with ` device.shell `, so the CLI may hold it longer than an adapter\.
An adapter that sets it in ` requires ` fails evaluation and parsing\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
600
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.dial\.enable



` true ` lets the adapter that claims ` calls ` place a call with
[` call.dial `](\.\./design/calls\.md\#dialing)\. The companion places it,
so no screen shows, and a call costs what the carrier charges\. The
owner checks the shape of the number and that the phone has no
other call\. It knows no list of numbers and counts no calls, so
the adapter decides whom it calls and how often\. It needs
` audioLink.enable `, because the other party of a call
without audio hears nothing\. Evaluation fails otherwise\. An
adapter’s ` requires ` cannot set it\. With ` false ` the owner
refuses each ` call.dial ` with ` not_declared `\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.dial\.longest



The longest time in seconds that a call that an adapter placed may
last from the moment Android reports it ` active `\. The owner then
ends it with the reason ` limit `\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
3600
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.dial\.ring



The longest time in seconds that a call that an adapter placed may
stay ` dialing `\. The owner then ends it with the reason ` limit `\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
60
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.dnd



Do Not Disturb, as ` cmd notification set_dnd ` names its states\.
` none ` silences every notification, alarm, and call, so a phone
that only feeds adapters makes no sound\. Notification listeners,
the companion among them, still receive every notification, and a
reply still runs\. ` null ` leaves Do Not Disturb alone, and a
reconcile run does not read it\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.holdIdle



The seconds that an adapter with the screen or with a list of apps,
such as ` puppetroid.adapters.<name>.screenMcp `, keeps the
screen after its last
[phone op outside a lease](\.\./design/screen\.md\#a-phone-op-outside-a-lease),
so that no other party writes to the phone between two of its ops\.
[The hold of an agent](\.\./design/screen\.md\#the-hold-of-an-agent)
says who waits meanwhile\. A file that a chat adapter would share then
fails with ` screen_in_use `\. With 0 the hold ends with an
op when no other op of the adapter waits, so ops that overlap still
keep it, up to ` holdTimeout `\. It belongs to the device, because it holds off reconcile and every other adapter,
so an adapter that sets it in ` requires ` fails evaluation and
parsing\.



*Type:*
integer between 0 and 86400 (both inclusive)



*Default:*

```nix
30
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.holdTimeout



The longest time in seconds that such a hold lasts from the start of its
first op, however many ops follow\. Whoever waits then goes first, and
the next op waits behind them\. It belongs to the device, as
` holdIdle ` does, and an adapter that sets it in ` requires `
fails evaluation and parsing\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
300
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.idleScreen



The screen that the owner restores after each lease\. ` home ` presses
the home key\. ` null ` restores nothing\. An adapter may set it in
` requires `\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.keepApps



Patterns of third-party apps that ` unlistedApps = "remove" ` leaves
on the phone, such as apps that a person installs from the store\. A
pattern is a package name, or a package name and ` .* ` for every
package under it: ` com.example.shop.* ` keeps
` com.example.shop.app ` and not ` com.example.shop ` or
` com.example.shopping `\. Any other pattern fails evaluation and
parsing\. Wildcards elsewhere in a name would match apps whose names
only look alike, while a prefix of whole name segments stays inside
one reverse-domain name\. A pattern never installs or removes an app,
and an app under ` apps ` follows its ` state `\.
Patterns beside ` unlistedApps = "keep" ` fail evaluation and parsing,
because they would do nothing\. An adapter that sets it in ` requires `
fails evaluation and parsing, because it narrows a removal that the
device declares\. An adapter that needs an app lists it under
` apps `\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.leaseTimeout



The longest time in seconds that an adapter may hold the phone with
one lease, and the time of a lease that asks for none\. Reconcile
waits for the lease to end\. It belongs to the device, because it
bounds how long reconcile is held off\. An adapter that sets it in
` requires ` fails evaluation and parsing\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
60
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.lockOnUnplug



` true ` locks the phone when it loses USB power\. The owner installs
the companion, allows it as a notification listener, and makes it
a device admin that may only lock the screen\. See
[Locking on unplug](\.\./design/companion\.md\#locking-on-unplug)\.
` false ` removes that admin\. A lock stops nobody unless the phone
has a PIN, a pattern, or a password, and puppetroid does not set
one\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.media\.maxAge



The most seconds that the owner keeps a file while an adapter that
reads it has not acknowledged its notification\. An adapter that
sets it in ` requires ` fails evaluation and parsing, as with
` maxFileBytes `\.



*Type:*
integer between 1 and 86400 (both inclusive)



*Default:*

```nix
86400
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.media\.maxFileBytes



The largest file in bytes that the companion reads from a
notification’s message or from an MMS\. It also bounds a part that
[` sms.media `](\.\./design/messages\.md\#sms-ops) reads\. A larger one is
not read, and its message says ` too_large `\. A value above
` maxTotalBytes ` fails evaluation and parsing\. This option,
` maxTotalBytes ` and ` maxAge ` belong to the device,
because they bound the owner’s memory and the phone’s storage, so
an adapter that sets one in ` requires ` fails evaluation and
parsing\. See
[Media of a message](\.\./design/messages\.md\#media-of-a-message)\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
16777216
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.media\.maxTotalBytes



The bytes of such files that the companion keeps on the phone, and
that the owner keeps in memory, until adapters acknowledge their
notifications\. Past it the oldest file goes first\. An adapter that
sets it in ` requires ` fails evaluation and parsing, as with
` maxFileBytes `\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
67108864
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.panel



The display panel\. ` off ` turns the display panel off while Android
keeps running and drawing, so a phone that serves as a host’s
device does not burn in its screen\. It turns the panel off again
within seconds when the phone wakes\. ` null ` leaves the panel alone\.



*Type:*
null or one of “on”, “off”



*Default:*

```nix
null
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.screen



` true ` lets the adapters that require it lease the phone and read
and write its screen through ` lease.open ` and the
[phone ops](\.\./design/screen\.md\#phone-ops)\. Any number of adapters
may require it, and
[the write turn](\.\./design/write-turn\.md\#the-write-turn) lets one
of them write at a time\. It changes nothing on the phone and needs
no companion, and reconcile does not read it\. The CLI leases
without it\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.serialFile



A file outside the store that holds the serial of the phone, as
` adb devices ` prints it\. The owner’s unit loads it as the credential
` serial-<name> `\. Without it the device gets the finding ` NO_SERIAL `\.
An adapter that sets it in ` requires ` fails evaluation\. See
[Serial numbers](\.\./guide/host-and-phone\.md\#serial-numbers)\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.serverIdle



The seconds that the
[uiautomator server](\.\./design/screen\.md\#the-uiautomator-server)
keeps running after a
[phone op outside a lease](\.\./design/screen\.md\#a-phone-op-outside-a-lease),
so that the next such op of any party skips the start\. The server
also stays until
[the hold of an agent](\.\./design/screen\.md\#the-hold-of-an-agent)
ends, and with 0 it stops then\. After the hold, a lease, a reconcile
run, and ` device.shell ` stop it before these seconds are over\. A
lease does so at its first op, or at its end when it runs none\.
Android unbinds the accessibility services of the phone while the
server runs\. To have them bound again after each op, set this option
and ` holdIdle ` to 0\. Ops of one adapter that overlap still
share one server\. It
belongs to the device, because one server serves every party, so an
adapter that sets it in ` requires ` fails evaluation and parsing\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.settings\.global



Settings in the ` global ` namespace by key, each a string
value\. ` global.zen_mode ` fails evaluation and parsing, because it
never converges\. Android writes its own ` zen_mode ` back over
a settings put\. Declare ` dnd ` instead\.
See [Types](\.\./design/reconcile\.md\#types)\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.settings\.secure



Settings in the ` secure ` namespace by key, each a string
value\. See [Types](\.\./design/reconcile\.md\#types)\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.settings\.system



Settings in the ` system ` namespace by key, each a string
value\. See [Types](\.\./design/reconcile\.md\#types)\.



*Type:*
attribute set of string



*Default:*

```nix
{ }
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.share\.maxBytes



The bytes of the files that one adapter has on the phone at once, to
share them to an app\. A piece beyond it is refused with ` too_large `\.
The phone keeps a file until the connection that put it closes, and the
owner keeps no copy, so it bounds the phone’s storage and not the owner’s memory\. The
app that gets a file may take less\. A chat adapter refuses a larger file at
the request of its client\. It belongs to the device, so an
adapter that sets it in ` requires ` fails evaluation and parsing\. See
[Files and shares](\.\./design/share\.md)\.



*Type:*
unsigned integer, meaning >=0



*Default:*

```nix
104857600
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.sms



` true ` lets the adapters that require it read the phone’s SMS store
and send SMS through the
[SMS ops](\.\./design/messages\.md\#sms-ops)\. The owner installs the
[companion](\.\./design/companion\.md\#the-companion) and grants it
` READ_SMS `, ` RECEIVE_SMS `, and ` SEND_SMS `\. ` false ` revokes the
three whenever the companion is on the phone and the device does
not declare ` calls `, so a companion keeps none that the
declaration does not ask for\. With ` calls `, Android grants
the three with the dialer role, and the owner leaves them\. A
companion that does not request them gets the finding
` NOT_RUNTIME ` for each, and a missing one gets ` NO_PACKAGE `\.
Android grants the three only to an app whose installer exempted
it from their restriction, and an install through ` adb install `
does that, so a companion that another installer put on the phone
gets ` COMMAND_FAILED `\. Android ends the companion’s process when
it revokes one, and the owner opens the link again\.



*Type:*
boolean



*Default:*

```nix
false
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.unlistedApps



What to do with apps that the declaration does not list\. ` keep `
leaves them\. ` remove ` uninstalls the third-party apps among them,
the ones that ` pm list packages -3 ` lists\. It never touches a
system app, and it keeps every package under ` apps `,
whatever its ` state `, the package of the input method, and every
package that ` keepApps ` matches\.



*Type:*
one of “keep”, “remove”



*Default:*

```nix
"keep"
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.wifi



Wi-Fi networks by label, which the owner keeps suggested to the phone\.
A label matches ` [a-z][a-z0-9_]* `, or evaluation and parsing fail\.
The owner’s unit loads both files of a label as credentials, so
neither the SSID nor the passphrase enters the repository or the
store\. A label whose credential is missing or empty gets the finding
` NO_SECRET `, and then the run removes no network\. Once any network
is declared, every other network that adb suggested is removed,
unless adding a declared one fails in the same run\. Networks that a
person saved in Settings are left alone\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.passphraseFile



A file outside the store that holds the passphrase\. The
owner’s unit loads it as the credential
` wifi-<name>-<label>-psk `\. ` wpa2 ` and ` wpa3 ` without it
fail evaluation\.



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
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.security



The security type of the network, which the phone keeps as
a network suggestion\.



*Type:*
one of “open”, “owe”, “wpa2”, “wpa3”

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



## puppetroid\.devices\.\<name>\.wifi\.\<name>\.ssidFile



A file outside the store that holds the SSID\. An SSID names a
place, so it stays out of the repository\. The owner’s unit
loads it as the credential ` wifi-<name>-<label>-ssid `\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/wifi-home/ssid"
```

*Declared by:*
 - [nix/modules/device\.nix](../../nix/modules/device.nix)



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
the group ` puppetroid-operators `, writes them to ` config.json `, and
puts ` puppetroid ` on the PATH\. The group may open the owner’s socket
and [the CLI socket](\.\./design/adapters\.md\#adapter-options) of each
chat adapter and of the call service, and
may start, stop and restart the services of these\. The owner counts
them as [the CLI](\.\./design/owner\.md\#the-socket), and its audit
records each of their requests:
` puppetroid observe `, ` plan `, and ` apply ` read the phone’s state,
show what a run would change, and run reconcile now;
` puppetroid shell [<device>] -- <argv> ` runs a command on the phone;
` puppetroid run ` reads and drives the screen with a script;
` puppetroid access ` prints the rights of the adapters;
` puppetroid audit verify ` and ` audit find ` check and search the
audit, and ` audit show ` prints what an adapter with the screen read,
touched and typed\. ` puppetroid <name> `, or ` puppetroid-<name> `, runs the CLI
of such an adapter as the adapter’s user, and the adapter’s relay logs
each command\. An adapter’s user is no operator, or evaluation fails\.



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



The APK of
[the uiautomator server](\.\./design/screen\.md\#the-uiautomator-server),
which the owner runs on a phone to read and change its screen\. The
flake’s module sets it to the ` uiautomator ` package of
` x86_64-linux `\. The owner’s unit gets its path in
` PUPPETROID_UIAUTOMATOR_APK `, also on a machine without adapters,
because [the CLI](\.\./design/owner\.md\#a-lease-of-the-cli) opens
leases too\.



*Type:*
absolute path



*Default:*

```nix
puppetroid.packages.x86_64-linux.uiautomator
```

*Declared by:*
 - [nix/modules/default\.nix](../../nix/modules/default.nix)



## puppetroid\.voice\.enable



Whether to enable the voice program as the service ` puppetroid-voice `\. It hears and speaks
on the calls of a call service for an agent that writes the words\. The
agent speaks [the API of the voice program](voice-api\.md) over the socket
` /run/puppetroid-voice/agent.sock `, so the agent runs on this machine\. The call
service and the phone can be on another one, and
` puppetroid.enable ` is not needed here\. The directory of the
socket stays while the service restarts, so a container can bind it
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
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.package



The package of the voice program\. The flake’s module sets it\.



*Type:*
package

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.calls



The address at which this machine reaches the call service, without a
path\. The service listens on
` puppetroid.adapters.<name>.calls.listen `\.



*Type:*
string matching the pattern https?://\[^/]+



*Example:*

```nix
"http://10.0.0.1:7443"
```

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.group



The group whose members may open the socket, and with it place calls
and hear them\. The module declares it\. In a container, the group of the
agent needs the same GID as this one\.



*Type:*
string



*Default:*

```nix
"puppetroid-voice"
```



*Example:*

```nix
"hermes"
```

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.openai\.stt



The address of a server that writes speech down through the API of OpenAI, such as
vLLM with Qwen3-ASR, without a path\. With ` null `,
the vendor ` openai ` does not hear, and the program refuses an agent
that asks for it\.



*Type:*
null or string matching the pattern https?://\[^/]+



*Default:*

```nix
null
```



*Example:*

```nix
"http://127.0.0.1:8000"
```

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.openai\.tts



The address of a server that speaks through the API of OpenAI, such as
vLLM-Omni with Qwen3-TTS, without a path\. With ` null `,
the vendor ` openai ` does not speak, and the program refuses an agent
that asks for it\.



*Type:*
null or string matching the pattern https?://\[^/]+



*Default:*

```nix
null
```



*Example:*

```nix
"http://127.0.0.1:8091"
```

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)



## puppetroid\.voice\.tokenFile



A file outside the store that holds the token of the program’s client
in ` puppetroid.adapters.<name>.calls.clients `\. That client needs
` dial ` for an agent that places calls\.



*Type:*
absolute path not in the Nix store



*Example:*

```nix
"/run/secrets/puppetroid-voice-token"
```

*Declared by:*
 - [nix/modules/voice\.nix](../../nix/modules/voice.nix)


