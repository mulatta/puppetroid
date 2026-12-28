# KakaoTalk adapter

The adapter lets a program read and answer the KakaoTalk chats of a phone that
puppetroid manages. It reads the notifications that the official KakaoTalk app
posts, and it answers through the reply action of a notification. It opens no
chat on the phone.

Programs reach it through [the chat API](../../../../docs/reference/chat-api.md),
and agents through [the chat tools over MCP](../../../../docs/reference/chat-mcp.md).
Both come from [the chat core](../../../../docs/design/chat.md), which this
adapter shares with the SMS adapter. [The Hermes plugin](../../../../hermes/README.md)
is one such program.

## This adapter is unofficial

Kakao did not make or approve this adapter, and the project is not affiliated
with Kakao. KakaoTalk is a trademark of Kakao Corp. You follow Kakao's terms and
policies for the account that you use. Kakao can restrict an account that it
finds automated.

## What the phone needs

The adapter reads only what a notification of KakaoTalk shows. Before you turn the
adapter on, make sure of the notifications and of the account:

- **KakaoTalk's notifications and the message preview in them are on.** A
  message that posts no notification never reaches the adapter. Without the
  preview a notification does not show what the message says, and the adapter has
  no other source for the text.
- **The account is one that you made for the adapter.** KakaoTalk signs an
  account in on one phone at a time. An account that you move to this phone is
  signed out of the phone that it was on. Kakao can also
  [restrict an account](#this-adapter-is-unofficial) that it finds automated.

## Turn it on

First [set up the host and the phone](../../../../docs/guide/host-and-phone.md).
The adapter gets the notifications through the companion, an app that puppetroid
installs on the phone. The host therefore needs
[a key that signs the companion](../../../../docs/guide/host-and-phone.md#the-companions-signing-key).
Then install KakaoTalk on the phone and log in by hand with
[that account](#what-the-phone-needs).

1. Make a token for the program that will use the adapter, and print the hash of
   the token:

   ```sh
   token=$(openssl rand -hex 32)
   printf 'sha256:%s\n' "$(printf %s "$token" | sha256sum | cut -d ' ' -f 1)"
   ```

   The token itself is only in the shell variable `token`. Keep it in your secret
   manager, because the program sends it with each request. The host's
   configuration holds only the hash.

2. Pass the input `puppetroid` of your flake to the host's modules, with
   `specialArgs = { inherit puppetroid; }` in the call of `nixosSystem`. Then
   import the two modules and declare the adapter. Replace the zeros with the
   hash, and the paths with those of your secrets:

   ```nix
   { puppetroid, ... }:
   {
     imports = [
       puppetroid.nixosModules.default
       puppetroid.nixosModules.kakaotalk
     ];

     puppetroid = {
       enable = true;
       adbKeyFile = "/run/secrets/puppetroid-adbkey";
       companion = {
         keystoreFile = "/run/secrets/puppetroid-companion.keystore";
         keystorePasswordFile = "/run/secrets/puppetroid-companion.password";
       };
       devices.phone1.serialFile = "/run/secrets/phone1-serial";
       adapters.kakaotalk = {
         device = "phone1";
         chat = {
           enable = true;
           clients.first = {
             tokenHash = "sha256:0000000000000000000000000000000000000000000000000000000000000000";
             send = "listed";
           };
         };
       };
     };
   }
   ```

   The module installs the program, claims the notifications of KakaoTalk, and
   asks the owner to grant the app its permission to post them. The API listens
   on `127.0.0.1:7441` unless you set `chat.listen`.

3. Deploy the host. A chat shows in the list after its first notification. As
   root, find its ID there, and let the program read the chat and answer in it:

   ```sh
   puppetroid-kakaotalk chats list
   puppetroid-kakaotalk chats allow <chat> --send first
   ```

   The program gets the messages that arrive from then on. It
   [looks them up](../../../../docs/reference/chat-api.md#get-v1messages) or
   [follows the stream](../../../../docs/reference/chat-api.md#get-v1events).

[Run a chat service](../../../../docs/guide/chat-service.md) describes the other
commands, such as a client that only reads and a chat that is open to chosen
senders.

## How many messages it sends

By default the adapter has no limit on the messages that it sends in a
minute. The phone takes one message at a time, so the pace is what the phone
and KakaoTalk take. The adapter knows no limit of KakaoTalk. To slow the
adapter for the account, set a number with `chat.sendsPerMinute`:

```nix
puppetroid.adapters.kakaotalk.chat.sendsPerMinute = 20;
```

The adapter then sends at most 20 messages a minute, for all chats and all
programs together. An answer that waits for longer than its lifetime fails
with the reason `expired`. The lifetime is 10 minutes by default, and
`chat.replyLifetime` sets another one, so about 200 messages can wait at 20
a minute and the default lifetime.
[Setting how many messages the service sends](../../../../docs/guide/chat-service.md#setting-how-many-messages-the-service-sends)
says how the two numbers work together.

## What it cannot do

The adapter sees the notifications and nothing else of the chats. These limits
follow:

- **It cannot start a conversation.** It answers a chat only after the chat
  posted a notification. After puppetroid's companion app on the phone restarts,
  the adapter first needs a notification of the chat again. One that the phone
  still shows is enough. An answer waits for it for 10 minutes by default, and
  then fails with the reason `expired`.
- **It misses a chat that posts no notification.** KakaoTalk posts none for a chat
  whose notifications are off, or for the chat that is open on the phone's screen.
- **It has no history.** The messages from before the first notification stay on
  the phone. A program gets no message from before you allowed the chat for it.
- **It sends text only.**
- **It receives a single photo and no other file that people send.** Several
  photos, a video, or a document arrive as a notice. The message lists each of
  these files as `failed` with the reason `not_carried`.
- **A long text arrives cut.** A notification holds about 500 characters of it, and
  the API marks such a message as `truncated`.
- **An answer marks the chat as read.** The adapter marks no chat as read
  otherwise.
- **A sender key belongs to one chat.** The same person has another key in another
  chat, so you allow a sender for each chat.

## When the phone changes to another account

The store belongs to the first account that the adapter sees. When a notification
names another account, the adapter stops storing and sending. It reports this to
the owner as a finding, and `GET /healthz` answers 503.

To go on with the new account, empty the store as root:

```sh
systemctl stop puppetroid-kakaotalk
puppetroid-kakaotalk account reset
systemctl start puppetroid-kakaotalk
```

The reset deletes the messages, the files, and the list of allowed chats. It prints
the IDs of the chats that were allowed. Allow the chats of the new account
afterwards.
