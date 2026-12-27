# Hermes plugin

The plugin lets [Hermes](https://github.com/NousResearch/hermes-agent) answer
through puppetroid's chat adapters. Its code, `chat/`, speaks only
[the chat API](../docs/design/chat.md#api) that every chat adapter serves: the stream, the
outbox, a chat's details, and its files. One code base therefore gives one Hermes
platform for each adapter. A platform is a `plugin.yaml` beside that code.

The plugin runs inside Hermes and is a client of an adapter over HTTP. It imports
nothing of puppetroid, and puppetroid imports nothing of it. Only its tests use the
package `puppetroid-adapter`, to serve the API that they talk to.

| Platform | Label | Variables | Package | Adapter |
| --- | --- | --- | --- | --- |
| `puppetroid-kakaotalk` | KakaoTalk | `PUPPETROID_KAKAOTALK_*` | `puppetroid-kakaotalk-hermes` | [`puppetroid-kakaotalk`](../src/puppetroid/adapter/kakaotalk/README.md) |
| `puppetroid-sms` | SMS | `PUPPETROID_SMS_*` | `puppetroid-sms-hermes` | `puppetroid-sms` |

Hermes loads the package when a link to it lies in `plugins/<platform>` under a
profile's home and `plugins.enabled` in the profile's `config.yaml` names the
platform. `plugins.isolation` stays at its default, `in_process`. Two platforms in
one profile are two links, and Hermes imports the code once for each.

## Names

The plugin reads `name`, `label` and `max_message_length` from the `plugin.yaml` beside
its code. The last one is the default of [the setting](#settings) of that name, and a
manifest without it splits nothing.
The name is the platform's key in `config.yaml` and the folder of its
position under `plugin-data`. The label stands in what the plugin tells
Hermes and the model, such as "You are chatting through SMS". Each variable
is the name in capitals, with `_` for `-`, then the setting, so the prefix of
`puppetroid-sms` is `PUPPETROID_SMS`. The manifest lists every variable, because
Hermes gives a profile only the variables that its loaded platforms declare.
A test checks each manifest against the names the plugin reads.

The SMS platform is `puppetroid-sms` and not `sms`, because Hermes ships a Twilio
platform named `sms`. A plugin with that name would replace Hermes' own or be
replaced by it, depending on the order of loading, and Hermes treats `sms` as
a platform that binds a port of its own.

## Adding a platform

An adapter in another repository needs a `plugin.yaml` like
`puppetroid-sms/plugin.yaml`, with its own name, label, and variables, a
`max_message_length` when its app folds a long message, and a package:

```nix
pkgs.callPackage "${puppetroid}/nix/packages/hermes-chat.nix" {
  inherit (puppetroid.packages.${system}) puppetroid-adapter;
  channel = "puppetroid-notes";
  manifest = ./hermes/puppetroid-notes/plugin.yaml;
}
```

`puppetroid` is the flake input. `channel` is the `name` in the manifest. The tests
of the package then check that manifest too.

## Settings

`<platform>` is the platform's name and `<PREFIX>` the prefix of its variables. A
variable of the profile's `.env` wins over the line in `config.yaml`.

| Setting | Where | Value |
| --- | --- | --- |
| The API's address | `platforms.<platform>.url` in `config.yaml`, or `<PREFIX>_URL` | Such as `http://10.0.0.1:7442` |
| The token | `<PREFIX>_TOKEN` in the profile's `.env` | The token whose hash the adapter holds for this [client](../docs/guide/chat-service.md#chats-senders-aliases-and-clients). The client needs `send = true` on the host, and each chat needs `chats allow <chat> --client <client>`. In a chat that the client only reads, Hermes still works on each message, and the adapter refuses its answer |
| `<PREFIX>_ALLOW_ALL_USERS`, `<PREFIX>_ALLOWED_USERS` | The profile's `.env` | `true` for the first, or a list of sender keys for the second. Hermes answers only senders that it was told about. The adapter's allowlist already chose the chats |
| `unauthorized_dm_behavior` | `platforms.<platform>` in `config.yaml` | `ignore`. With the default, a profile that allows no sender posts a pairing code into the chat |
| `allow_admin_from`, `group_allow_admin_from` | `platforms.<platform>` in `config.yaml` | An ID that no sender has. Without the two lists, every person in a chat can run Hermes' slash commands, and Hermes posts a notice about a home channel into the first chat that writes |
| `gateway.delivery_ledger` | `config.yaml` | Leave the default, `true`. See what it costs under [Sending](#sending) |
| `max_message_length` | `platforms.<platform>` in `config.yaml`, or `<PREFIX>_MAX_MESSAGE_LENGTH` | The length above which a reply leaves as [several messages](#a-long-reply): a number above 1, or `off`, `false`, `no` or `0`. `puppetroid-kakaotalk` has 500 by default, because KakaoTalk shows only the beginning of a longer message. `puppetroid-sms` has it off by default. A long text then leaves as one long SMS or as one MMS, [as the settings of the carrier say](../docs/design/messages.md#sms-ops), and an MMS needs mobile data. With a number, each piece leaves as an SMS or MMS by that same rule |
| `require_mention` | `platforms.<platform>` in `config.yaml`, or `<PREFIX>_REQUIRE_MENTION` | The default is `true`: a group message must match a pattern. `false` answers every group message |
| `mention_patterns` | `platforms.<platform>` in `config.yaml`, or `<PREFIX>_MENTION_PATTERNS` | The regular expressions that call the bot in a group, such as `["^bot,", "@invented bot"]`. The default is none, and then no group gets an answer |
| `free_response_chats` | `platforms.<platform>` in `config.yaml`, or `<PREFIX>_FREE_RESPONSE_CHATS` | The groups that get an answer to every message, each named as Hermes knows it: by its alias, or by its chat ID when it has none. The default is none |
| `strip_markdown` | `platforms.<platform>` in `config.yaml`, or `<PREFIX>_STRIP_MARKDOWN` | The default is `true`: the plugin takes [Markdown](#markdown) out of a reply. `false`, `0`, `no` and `off` send the text as the model wrote it |
| `platform_hints.<platform>.append` | `config.yaml`, at the top level | What you want the model to know on this platform, such as how long a reply may be. Hermes adds it after the plugin's hint. The plugin splits a long reply and never shortens it |

Under a gateway that serves several profiles, Hermes reads some of these
lines from another profile than the one that holds the platform. See
[Profile routes](#profile-routes).

The last three settings before `strip_markdown` have the names and the meaning that Hermes' own
adapters for Telegram and WhatsApp give them:

- A direct chat is never gated.
- A pattern is searched anywhere in the text that the channel delivered, without
  regard to case. A channel
  may deliver a mention of a person as plain text, so a pattern is the only way
  to call the bot. The fixed phrase that a channel sends for a photo is text like
  any other here.
- The matched words stay in the text that Hermes gets.
- A slash command in a group is a message like any other. It needs a match
  too, and it must still start with the slash to be a command. Telegram's
  adapter also holds back a command that does not address the bot.
  WhatsApp's lets every command through.
- `mention_patterns` is a list in `config.yaml`. In the variable it is a JSON
  list, or one pattern on each line. `free_response_chats` is a list in
  `config.yaml` and a list with commas in the variable.
- A pattern that is no regular expression is left out, and the log names its
  place in the list.
- `require_mention` is off only for `false`, `0`, `no`, and `off`. Hermes'
  adapters differ on the default. The plugin requires a match, because an
  account in a group otherwise answers every message of every person.
- With `require_mention` on and no usable pattern, the plugin writes one
  warning into the log when it first holds back a group message.

## Receiving

The plugin decides by what the API reports, never by the platform's name. A message
is a group's when its `chat_kind` is `group`, and only then can the mention gate hold
it back. The SMS adapter reports no group, so its messages always pass. It gives
each JPEG, PNG, GIF, or WebP picture of an MMS as a ready file, and a part of another
type as `failed` with `unsupported_type`.

- The plugin reads `GET /v1/events` from its stored `seq`. It never counts on
  the next number, because `seq` has gaps. When the stream ends or the adapter
  does not answer, it asks again after 5 seconds.
- The file `plugin-data/<platform>/seq` under the profile's Hermes home holds
  one line: the `seq` and the generation of the adapter's store. Hermes keeps
  that folder for plugin state, one for each profile, and it outlives the
  plugin's own folder.
- When the stream names another generation than the file, the adapter's store
  was reset or replaced. The plugin logs one warning and starts at 0 in the
  new store. A file with a `seq` alone, as an older plugin wrote it, counts
  as no position.
- The plugin stores a `seq` after Hermes took the message. Hermes takes a
  message when it started a task for it, not when it answered. When Hermes
  stops during a reply, that reply is lost.
- `disconnect` stops the reading. A `seq` or a picture that the plugin is
  writing to disk at that moment is written to its end first, so no thread of
  the plugin still works after `disconnect` has returned.
- A message whose `time_ms` is more than 10 minutes old is skipped, and its
  `seq` is stored. The rule compares the phone's clock with the host's clock.
- Without a stored `seq`, and in a new store, the plugin starts at 0, and the
  same rule skips the history.
- A group message that the settings above do not let through is skipped in
  the same way: Hermes gets no event, so it starts no session and calls no
  model, and the message's `seq` is stored.
- A message whose sender is `me` and that has no `sender_key` is skipped in
  the same way. The API names so what the phone itself sent, and a channel
  that reads it, as the SMS channel does, hands on Hermes' own replies.
- A photo, several photos, a video, and an emoticon reach Hermes with a note
  in square brackets in place of the channel's phrase. Hermes writes its own
  notes about a picture in that form. The note for several photos names
  their count, which the plugin reads from the phrase:
  `[The user sent 3 photos. …]`.
- The plugin fetches the bytes of every ready picture in `files` with
  `GET /v1/files/<id>`, in the order of the list. It hands them over as
  Hermes' own adapters for Signal and LINE hand over an inbound image.
  `cache_image_from_bytes_async`
  writes them into Hermes' image cache, `cache/images` under the profile's
  Hermes home, and checks their first bytes again. The event names that path
  in `media_urls` and the file's type in `media_types`. Hermes gives the
  picture to a model with vision, and describes it for a model without. The
  note of a photo is then `[The user sent a photo.]`.
- The type is the one that the adapter read from the bytes. A file whose type
  does not start with `image/` is not handed over as an image, whatever the
  message's kind is. So the file of an emoticon is an image only when its
  bytes are one.
- A message whose one file is missing keeps a note that says which case it is:

  | Case | The note ends with |
  | --- | --- |
  | `files` is empty and the kind is not `text` | `<label> passed on only this notice, not the picture.` |
  | The file is `failed` | `The picture did not arrive:` and the reason in words: `it is too large`, `its type is not supported`, `the adapter no longer keeps it`, `this channel reports that it came but cannot fetch it` for `not_carried`, or `it could not be read from the phone` for the others |
  | The file has a state that the plugin does not know | `The picture did not arrive: it is not ready.` |
  | The plugin could not get the bytes, or Hermes refused them | `The picture did not arrive: it could not be loaded.` |

- When the message has several files, the note has a line for each one that is
  missing, after `[The user sent 3 photos.]`:
  `[File 2 of 3 did not arrive: this channel reports that it came but cannot fetch it.]`.
  The word is `Picture` or `Video` when the file has such a type.
- A name stands in quotes after the noun, as in
  `The file "report.pdf" did not arrive`. The plugin puts it on one line,
  without its directories and without a quote that could close it, and cuts it at
  255 characters. Hermes expands no `@` reference in it.
- The plugin asks for a file once. A failure makes the note and never holds
  the message back. The log gets the kind of the failure and nothing of the
  message.
- Hermes' limit for inbound media, `gateway.max_inbound_media_bytes`, is
  128 MiB by default. The plugin does not fetch a file above it. The
  adapter's own limit of 20 MiB is lower.
- A message of the kind `text` that has a picture keeps its words and gets
  the image beside them. A document has this kind too, so its phrase stays.
  When a file did not arrive, the note follows the
  words, two lines down, and names the file by its MIME type: `a picture` and
  `PHOTO` for `image/`, `a video` and `VIDEO` for `video/`, and `a file` and
  `DOCUMENT` for the others, such as
  `[The user sent a picture. The picture did not arrive: it could not be read from the phone.]`.
- The event's `message_type` is `PHOTO` for one photo and for several, `VIDEO`
  for a video, and `STICKER` for an emoticon. Hermes queues a photo behind a
  running turn and does not interrupt it, and it joins two photo events that
  wait in one chat into one request.
- A truncated text keeps its words and gets a note after them, two lines
  down: `[<label> cut this message off here. The rest did not arrive.]`.
- A message of a kind that the plugin does not know passes as text.
- The chat ID for Hermes is the event's `chat_alias`, or its `chat_id` when the
  chat has no
  [alias](../docs/guide/chat-service.md#chats-senders-aliases-and-clients).
  Hermes therefore knows a chat with an alias by the alias alone: in its
  sessions, in `free_response_chats`, and in a [profile route](#profile-routes).
  The channel's own ID of such a chat appears nowhere in Hermes.
- The sender's ID for Hermes is `sender_key`. When the key is null, the ID is
  `chat:` and the chat ID for Hermes, because Hermes drops a message without
  a sender ID and a display name is no identity.

## Sending

- `send` succeeds when the adapter stored the outbox item, whatever the
  item's state becomes. An `unknown` outcome never reaches Hermes as a
  failure.
- Before a text goes out, the plugin takes the Markdown out of it, and cuts it into pieces
  after that. Every platform of this plugin shows plain text only, and a model writes
  Markdown also when the hint forbids it. See [Markdown](#markdown).
- Each `send` makes one key. The `client_key` of a piece is that key and the place of
  the piece. When the adapter does not answer, the plugin repeats the request once with
  the same `client_key`, so a lost response gives one item while the adapter keeps its
  store. A store that was replaced between the two requests, as after `account reset`,
  knows no key of before and takes the repeat as a new item, so the person gets the
  text twice. That holds until the plugin sends the store's generation with
  [each request](../docs/reference/chat-api.md#post-v1outbox).
- After two requests without an answer, `send` fails with a text that Hermes
  reads as a timeout. Hermes then neither repeats the call at once nor sends a
  plain-text copy.
- Hermes' delivery ledger is on by default, in `gateway.delivery_ledger`. It
  sends a failed reply again after about 30 seconds and once more after about
  2 minutes, each time behind a notice that says the message may be a
  duplicate. The ledger has an ID for each delivery and does not hand it to
  `send`. A copy has only the chat and the text of the first `send`, behind
  one of three fixed notices.
- The plugin therefore remembers the key of each `send` that got no answer,
  by chat and text, for the last 64 of them. A text that starts with one of
  the ledger's notices and continues with a remembered text goes out under
  that key, without the notice and in the same pieces. The adapter keeps one item
  for a `client_key`, so the person gets each piece once, whether the adapter had
  stored its first request or not. A text without a notice is always a new reply.
- That memory is in the gateway's process. After a restart of the gateway,
  the ledger sends a reply that it still owes as a new item with its notice.
  With one store, a person gets a reply or its first pieces twice only when the gateway
  stopped after the adapter stored a piece and before it had answered for the last one,
  or when both responses were lost and the gateway restarted before a copy went through.
  `gateway.delivery_ledger: false` removes that case, and a reply whose
  `send` failed is then lost.
- A copy that arrives after the first item expired returns that item and is
  not sent. A reply is so never sent later than its lifetime after the
  adapter first stored it, ten minutes by default.
- Hermes answers to the chat ID that it was given, so to the alias of a chat
  that has one. The API finds the chat by either name. The `client_key` and
  the stored `seq` hold no name of a chat.
- The API takes at most 65536 bytes in one request. A longer piece, or a longer reply
  that is not split, is refused.
- A chat cannot run Hermes' update command.

anyio before 4.16.0 can lose the cancellation that stops the stream
(agronholm/anyio#1214). The plugin therefore checks before each connection
whether its task was cancelled. Hermes 1.0.3 has anyio 4.15.1.

### A long reply

The adapter sends one text as one message. When `max_message_length` is on, the plugin
cuts a longer reply into pieces and stores each one as an item of its own. It says so to
Hermes (`splits_long_messages`), which would otherwise cut the output of a scheduled job
at 4000 characters. Hermes gets no `MAX_MESSAGE_LENGTH`, because it shortens some texts to
that length and does not split them.

- A piece has at most `max_message_length` UTF-16 units. A character outside the Basic
  Multilingual Plane counts as two.
- A paragraph that fits into a piece is never cut, also when the reply then takes a piece
  more. Paragraphs that fit together share a piece. A blank line ends a paragraph.
- A longer paragraph takes as few pieces as can hold it. Among the cuts that keep to that
  number, a piece ends at the last line break that fits, then at the last end of a
  sentence, or the last space. It ends inside a word only without any of these. A line of
  code is cut like any other line.
- The whitespace at a cut goes, and so does the whitespace around a reply that is split.
  The line after a cut keeps its indentation. An indentation of half the length or more
  goes too, and so does one that leaves no room for the character after it.
- A character that is made of several code points, such as a family emoji, a letter with
  an accent, or a syllable of Hangul jamo, is cut only when it does not fit into a piece
  alone. Python has no data for the exact boundaries, so the plugin knows these common
  forms and no others. It can cut a conjunct of an Indic script, such as `क्ष`.
- The number of pieces has no limit, and no piece carries a number such as `(1/3)`.

The plugin stores the pieces in their order and takes the next reply to that chat only
after the last one, so two replies do not mix. The adapter keeps that order. Other chats
do not wait for it.

- When the adapter refuses a piece or does not answer, the plugin stores no later one.
- The adapter knows no reply, only its items. When the phone fails to send a piece, the
  later ones still leave, and the reply has a gap.
- The pieces are not stored in one step. When the gateway stops between two of them, the
  chat has the beginning. After the restart Hermes sends the whole reply behind its
  notice, or nothing when `gateway.delivery_ledger` is off.
- When the adapter stored a piece and the plugin got neither answer, the rest of that
  reply comes later with Hermes' copy, behind any reply that the chat got meanwhile. When
  a `send` is cancelled after the adapter read its request, that piece can land behind the
  next reply, and the pieces after it are never stored. Two replies that Hermes sends to
  one chat at the same time, one under its alias and one under its chat ID, do not wait
  for each other.
- Among the items that can leave, the adapter sends the one it got first, for all its
  chats together. An item for a chat that cannot take a send does not hold back the
  items of other chats. When
  the host sets [`chat.sendsPerMinute`](../docs/reference/options.md), it sends no more
  than that in a minute, so a long reply delays the later replies to other chats. An item
  that waits longer than [`chat.replyLifetime`](../docs/reference/options.md), 10 minutes
  by default, fails as `expired`.

## Markdown

Unless [`strip_markdown`](#settings) is off, the plugin takes Markdown out of a reply.
It removes a mark only when it can be nothing else. A mark that stays is
ugly, and a file name, an expression, or code that changes is wrong.

| Markdown | Goes out as |
| --- | --- |
| `**bold**`, `***both***`, `__two words__`, one inside another | The words |
| `# Title`, `## Title ##` | `Title` |
| The two lines of a code fence, of backticks or tildes | Nothing. What stands behind the opening marks stays as a line when it holds a letter outside ASCII, since that is a title and not the name of a language |
| `[title](https://example.com)`, `[title](./guide.md)` | `title (https://example.com)`, `title (./guide.md)` |

The plugin changes nothing inside code. Code is what stands between the two lines of a
fence, in an indented block, or between two rows of backticks of the same length.

These stay as they are:

- Inline code with its backticks, such as `` `f(**kwargs)` ``, also inside bold. Any two
  rows of backticks of the same length in one paragraph count as code, so the plugin does
  not guess which backticks a person meant as apostrophes.
- Emphasis with a single `*` or `_`, such as `*two words*` or `_중요_를`. The same marks
  stand in `ls *cache*`, `2*3*4` and `_draft_.txt`, and no rule tells them apart.
- `**` without words right inside it, such as a row of asterisks, and `**` that touches a
  Latin letter or a digit outside it, as in `2**10`, or a slash, as in `**/build/**`.
  Beside Korean it goes: `이것은**중요**합니다` loses its marks.
- `__` around one ASCII word, such as `__init__` or `__main__.py`, and `__` that touches a
  letter or a digit outside it, as in `__결과__는`.
- Outside a list, a line that is indented by four spaces or more, with the indented lines
  after it. A line that begins with a list mark, as in an example of YAML, is code only
  behind a blank line.
- Inside a list, a line behind a blank one that is indented by four spaces more than the
  text of its item, and the lines of the same depth after it. A nested item is no code.
- Marks inside more than seven others.
- A fence of tildes that never closes, a URL, and bold over more than 500 characters or
  over a line break.
- List marks, quotes, and tables.

The plugin reads code by a few rules and not by the whole grammar of Markdown, so
some rare shapes of code lose a mark, and `strip_markdown: false` is the way out:

- A row of backticks that is indented by four spaces inside a fence ends that fence, and a
  fence line inside an indented block goes.
- An indented block that begins the reply and starts with a list mark is read as a list.
- Inline code over several lines, and inline code behind a backtick that a backslash
  escapes.

A text of which nothing would be left goes out unchanged.

## Profile routes

One gateway of Hermes can serve several profiles. A profile route then sends
a chat to another profile than the one that holds the platform. The routes
are the list `gateway.profile_routes` in the `config.yaml` of the default
profile. A route names a chat as Hermes knows it, so a chat with an alias by
the alias:

```yaml
gateway:
  multiplex_profiles: true
  profile_routes:
    - name: me
      platform: puppetroid-sms
      chat_id: me
      profile: default
      bot_profile: friends
```

Here the profile `friends` holds the platform and answers every chat. The
default profile answers the chat with the alias `me`, with its own model,
tools, memory, and sessions. Each answer leaves through the one plugin of
`friends`.

- `bot_profile` names the profile whose plugin received the message. A route
  without it applies only to a platform of the default profile.
- `profile` is the name that Hermes has for a profile. The profile whose
  folder is the Hermes home itself is `default`, whatever a deployment calls
  it. Hermes answers no message of a route whose profile it does not serve,
  and logs a warning.
- A chat that no route names goes to the profile that holds the platform.
  The same happens to a routed chat when the alias is cleared or the route is
  lost. Hold the platform in the profile with the fewer rights, so that such
  a mistake costs rights and gives none.

Hermes 1.0.3 reads the settings of a routed chat from three places.
`chat/tests/test_routing.py` repeats the runs that showed the model, the sessions,
the toolsets, the allowed users, the mention gate, and the display settings. The
others were seen once by hand.

| Setting | Read from |
| --- | --- |
| `gateway.multiplex_profiles`, `gateway.profile_routes` | The default profile |
| The API's address, the token, `max_message_length`, `require_mention`, `mention_patterns`, `free_response_chats`, `strip_markdown` | The profile that holds the platform. Its one plugin reads every chat of its client, before Hermes routes a message |
| `<PREFIX>_ALLOW_ALL_USERS`, `<PREFIX>_ALLOWED_USERS` | The `.env` of the profile that holds the platform, also for a routed chat |
| `allow_admin_from`, `group_allow_admin_from` | The profile that holds the platform, also for a routed chat |
| `unauthorized_dm_behavior` | The default profile, for every chat: `gateway.unauthorized_dm_behavior`, or the line in `platforms.<platform>` there when the default profile enables the plugin. Hermes does not read the line of another profile that holds the platform |
| The model, `platform_toolsets.<platform>`, `display`, memory, and sessions | The profile that answers |
| `plugins.enabled` and the link in `plugins` | Each profile that answers a chat. Without them the model of a routed chat gets no tools and not the plugin's line about plain text |

Hermes keeps one session for each chat ID that it knows, inside one profile.
An alias that changes is therefore another chat for Hermes:

| Change | What Hermes does with the next message |
| --- | --- |
| A chat gets an alias | It starts a session under the alias, in the profile that a route gives the alias. The session under the chat ID stays where it was and gets no more messages |
| A chat loses its alias | It continues the session under the chat ID, in the profile that holds the platform. A route that names the alias no longer applies |
| An alias moves to another chat | It continues the session of the alias, with its history and its route, for the people of the other chat |

Nothing moves a session from one name to the other. A new alias for a chat
that takes another's place avoids the last row.

## Tests

The flake check `hermes-unit` runs the tests that need no Hermes. The tests of
`test_adapter.py`, `test_channels.py`, `test_pictures.py`, and `test_routing.py`
import Hermes and skip without it. The last three start a real gateway with a stub in
place of the model. They run when the package is given the Hermes that will load it:

```nix
(puppetroid-sms-hermes.override { hermes-agent = hermes; }).overrideAttrs { doCheck = true; }
```

`hermes` is a package of llm-agents.nix's `hermes-agent`. No check of this repository
runs them, so run them by hand after a change of the plugin or of Hermes. The code was
written against Hermes 1.0.3, and its tests pass with 1.0.7.
