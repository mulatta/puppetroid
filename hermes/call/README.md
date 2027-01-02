# Hermes plugin for calls

With `puppetroid-call`, a person asks
[Hermes](https://github.com/NousResearch/hermes-agent) in a chat for a phone call.
Hermes asks back once, places the call, writes each answer itself, and tells the result
in the same chat. With the setting `incoming`, Hermes also answers the calls that come in.
It takes a message from whoever calls, and sends a short account of the call to one chat.

The plugin runs inside Hermes' gateway. It speaks
[the API of the voice program](../../docs/reference/voice-api.md) over a Unix socket, and
that program hears and speaks on the call. The plugin imports nothing of puppetroid.

## A call that a chat asks for

1. The model calls the tool `call_place` with a number, a purpose and the first words.
2. Hermes shows its approval prompt with the text `confirm`. The number stands there in
   groups of four digits, because Hermes masks a number in one piece. The plugin dials the
   number that the prompt shows. No answer within Hermes' `approvals.timeout` counts as a
   no. Each call asks again, also after "always".
3. The plugin opens a new session of Hermes for the call, with the text `brief` as its
   instruction and `call_end` as its tool. Then it dials. The chat goes on meanwhile.
4. The voice program says the first words when the other person has said hello, or after a
   short silence. No model is asked in between. The model's first turn begins with that
   hello.
5. What the model writes is spoken as it comes. When the other person interrupts, the
   turn stops, and the next one begins with the text `heard`. When the model had not
   written a word yet, the next turn repeats what the person said before.
6. The model hangs up with `call_end`. The words that it wrote before are still spoken,
   and then the text `goodbye`.
7. The chat's session gets the text `result`, and the model tells the outcome. The text holds
   the words of the other person, and the chat's model reads them with all the tools that it
   has in that chat. A `profile` of its own for calls does not change that.

A call ends after 300 seconds, or when nobody is heard for 30 seconds. When the
connection to the voice program or to the gateway breaks, the plugin hangs up and the
result says `lost`. When the gateway itself stops during a call, the voice program hangs
up and the chat gets no result.

With the vendor `openai`, the voice program checks your speech servers before it dials. It
has the first words spoken and written down again by the models of `speech`. When that
fails, the call is refused, nobody's phone rings, and the model reads whether it was
hearing or speaking. [A call that comes in](#a-call-that-comes-in) is checked in the same
way while the phone rings.

A second `call_place` during a call is refused, and the model reads why. In a group whose
members share one session, the yes of any member places the call.

## A call that comes in

Without the setting [`incoming`](#answering-calls), the plugin answers no call. With it,
one connection to the voice program stays open for as long as the gateway runs. Which
numbers may reach the phone is decided
[on the phone's host](../../docs/guide/call-service.md), and the plugin has no list of its
own.

1. The voice program checks the speech servers while the phone rings. Then it picks up and
   says `first`. When a server does not work, the phone rings on, so that a person can take
   the call, and the chat is told.
2. The plugin opens a new session in `profile`, with the text `answer` as its instruction
   and `call_end` as its only tool. With `tools.tool_search` on, Hermes offers the session
   `tool_search`, `tool_describe` and `tool_call` in its place, and only `call_end` runs
   through them. The talk goes on as in a call that a chat asked for, with the same limits.
3. When the call is over, the session gets the text `account` and writes a few sentences
   about it. When it cannot, the caller's own words take their place, each line behind
   a `>`.
4. The plugin puts the account into the text `report` and sends it to the chat.

`call_place` is refused while a caller is on the phone. A call from a chat uses the open
connection, also when the chat is in another profile.

### What a caller can do

Anybody can call, and a number can be forged. So a caller gets no more than a talk:

- The words of a caller start no turn of a chat. They reach the chat in
  [the message about the call](#what-reaches-the-chat), and through a memory as the next
  point says. No allowlist and no pairing of Hermes applies to them, and none opens.
- When `profile` is the chat's own and that profile has a `memory.provider`, Hermes gives
  each turn of the caller to the provider. The words can then come back in the owner's chat
  as remembered facts, and the chat's model reads them with all its tools.
  [A profile of its own](#a-profile-for-calls) without a `memory.provider` keeps them out.
- The setting `toolsets` is for the calls that a chat asks for. The session of a caller
  does not get them.
- A slash command or an `@file:` in the words stays text.
- The session knows `purpose` and what its profile holds, such as `SOUL.md` and a memory.
  Hermes also loads `AGENTS.md` or `HERMES.md` from the working directory of the gateway's
  user, which is the home directory by default, also in a profile of its own. The
  instruction holds the path of that home. The session can say all of that to a caller.
  Keep the owner's memory out of [this profile](#a-profile-for-calls).

### What reaches the chat

The chat gets the time at which the phone rang, the number, why the call ended, and the
account. The message says that these are the words of the caller and that nobody checked
them. For a call that the agent did not answer, the message has the time, the number and
the reason, and no session of Hermes starts.

- It is a text that the plugin sends, and no answer of the chat's model. It starts no turn,
  and the chat's session does not hold it. When you ask the chat about a call, paste the
  message.
- It cannot carry a file. A `MEDIA:` in it is text.
- When the chat cannot be reached, the plugin tries again after 5 seconds, 30 seconds,
  2 minutes, 10 minutes and 30 minutes. Then it writes one line into the log and tries
  again at the next start of the gateway.
- When the gateway dies in the moment after the chat took a message, the message can come
  a second time. The text is the same then, with the same time.

### Who called

The model of a chat reads the last 50 calls with the tool `call_list`: the number, the time,
whether the call is still on, and why it ended. Calls that the agent did not answer are in
it. The words of a caller are not. They stand only in the message about the call.

The tool is in a toolset of its own, `puppetroid-call-list`, and no platform has it until
you name it. Whoever may write to the agent on that platform can then ask for the numbers:

- Name it in `platform_toolsets` of the profile that has `incoming`, as in
  [the example](#answering-calls). Another profile has no such tool.
- A list in `platform_toolsets` replaces what the platform had. `hermes-cli` in the list
  keeps Hermes' usual tools.
- The session of a call never gets the tool.

### When a program stops

The plugin notes each call in `plugin-data` under the home of the profile, readable by the
user of Hermes alone. The note holds the number and the words of a call until the chat has
the account. After that it holds the number, the time and the end of the last 50 calls. The
voice program keeps a note of its own, with the number and the time of a call that rings,
until the plugin heard of the call.

Hermes keeps the words of a caller too, in `state.db` and `logs/agent.log` of the profile
that answers. They stay there after the chat has the account.

| What stops | What happens to the call |
| --- | --- |
| The connection, for less than 3 seconds | It goes on in the same session |
| The gateway, killed | The voice program says the goodbye after 3 seconds and hangs up. The chat gets the account when the gateway is back |
| The gateway, stopped cleanly | The plugin hangs up after about a second. The chat gets the account, and reads in it that the agent ended the call |
| The voice program | It is over. The chat reads that it broke off, and what was said until then, when the program is back or has been away for 60 seconds |
| The voice program, while the phone rings | When the phone still rings at its next start, the call is answered. Otherwise the chat reads then that the agent missed it. Nobody knows whether a person took the call |
| The gateway, while the phone rings | The voice program answers nothing without the gateway. When the phone still rings at the gateway's next start, the call is answered. Otherwise the chat reads then that the call was over before the agent answered it |
| Nothing, and a second caller rings during a call | The second caller is not answered while the first call is on. When the phone still rings after it, the call is answered. Otherwise the chat reads after the first call that the second one was over before the agent answered it |
| The session of Hermes, or none can be opened | The plugin hangs up, and the voice program says the goodbye. The chat gets the words of the caller |

While the voice program is away, the plugin tries again after half a second, and then
after longer waits of up to 5 seconds. The log has one line for each new reason.

## Install

Hermes loads the package `puppetroid-call-hermes` when a link to it lies in
`plugins/puppetroid-call` under a profile's home. `plugins.isolation` stays at its
default, `in_process`. The user of Hermes must be able to open the voice program's
socket. Hermes 1.1.1 is the version that the plugin was written for.

A chat keeps the tools that it began with. After you install the plugin, send `/new` in a
chat that is older than it.

## Settings

The settings are in the profile's `config.yaml`, under
`plugins.entries.puppetroid-call.settings`. When one that is required is missing or
cannot be used, the plugin registers no tool and names the setting in the log.

| Setting | Required | Value |
| --- | --- | --- |
| `socket` | yes | The path of the voice program's socket |
| `speech` | yes | Who hears and who speaks, as [the shape `cascade`](../../docs/reference/voice-api.md#shape-cascade) of the API |
| `keys` | yes | For each vendor in `speech`, the name of the variable in the profile's `.env` that holds its key |
| `toolsets` | no | The toolsets of Hermes that the session of a call has beside `call_end`. The default is none. The voice program hangs up when a tool takes longer than 15 seconds |
| `profile` | no | [The profile](#a-profile-for-calls) that the session of a call belongs to. The default is the chat's own |
| `confirm` | yes | What the person reads before the call. Takes `{number}`, `{first}` and `{purpose}` |
| `goodbye` | yes | What the voice program says before it hangs up |
| `incoming` | no | [How calls that come in are answered](#answering-calls). Without it, the plugin answers none |
| `opening.after` | no | How long the other person may be silent before the first words are said, such as `800ms` or `1.5s`. The default is `1s` |
| `texts` | no | Texts for the model, by name. Each one replaces the text that the plugin has under this name in [`texts.py`](texts.py) |

The plugin has these texts, in English. A name or a placeholder that is not in this table is
refused like a setting that cannot be used.

| Text | Takes | What the model reads |
| --- | --- | --- |
| `call_place` | | About the tool `call_place` |
| `purpose` | | About its argument `purpose` |
| `first` | | About its argument `first`, the first words |
| `call_end` | | About the tool `call_end` |
| `call_list` | | About the tool `call_list` |
| `brief` | `{number}`, `{purpose}`, `{first}` | The instruction of the call's session |
| `heard` | `{heard}` | After an interruption, with the words that the other person heard |
| `said` | `{said}` | In a new session that goes on with a call, an earlier answer |
| `answer` | `{number}`, `{purpose}`, `{first}` | The instruction of the session for a call that came in |
| `account` | `{record}` | After a call that came in, with the words of both sides |
| `result` | `{number}`, `{purpose}`, `{why}`, `{detail}`, `{record}` | In the chat after the call. `{why}` is [the reason of the API](../../docs/reference/voice-api.md#values-of-why) or `lost`, `{detail}` is a word more about it, and `{record}` is the words of both sides |

These texts are for the person in the chat that `incoming` names, and no model reads them:

| Text | Takes | What the person reads |
| --- | --- | --- |
| `report` | `{time}`, `{number}`, `{why}`, `{account}` | The message about a call |
| `unanswered` | `{time}`, `{number}`, `{why}` | The message about a call that the agent did not answer |
| `hidden` | | In place of a number that is hidden |
| `quoted` | `{words}` | In place of an account that the session did not write |
| `silent` | | In place of an account when the caller said nothing |
| `ended_hung_up`, `ended_agent`, `ended_time`, `ended_taken`, `ended_quiet`, `ended_agent_silent`, `ended_agent_gone`, `ended_voice_failed`, `ended_stopped`, `ended_phone`, `ended_not_answered`, `ended_missed` | `{detail}` | Why the call ended, for each [reason of the API](../../docs/reference/voice-api.md#values-of-why). `{detail}` is a word more about it |
| `ended_lost` | `{detail}` | The same, when a connection broke |

In a text that takes names, write `{{` for a brace.

Hermes hides the tools of plugins from the model when it has many, and the model searches
for them. That search reads only letters of the English alphabet and digits, so a
`call_place` in another language needs English words too.

`allow_gateway_injection` stands beside `settings`. Without it, Hermes refuses the result
and the chat does not get it.

This example hears and speaks through servers that answer the API of OpenAI. A server
that checks no key still needs a variable that is not empty:

```yaml
plugins:
  enabled: [puppetroid-call]
  entries:
    puppetroid-call:
      allow_gateway_injection: true
      settings:
        socket: /run/puppetroid-voice/agent.sock
        speech:
          kind: cascade
          language: en
          stt:
            vendor: openai
            name: Qwen/Qwen3-ASR-1.7B
          tts:
            vendor: openai
            name: Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
            voice:
              kind: preset
              name: Ryan
        keys:
          openai: OPENAI_API_KEY
        confirm: "Call {number}. First words: {first} Purpose: {purpose}"
        goodbye: "Thank you. Goodbye."
```

### Answering calls

The setting `incoming` holds these fields. Another field is refused.

| Field | Required | Value |
| --- | --- | --- |
| `first` | yes | The first words, which the voice program says to the caller |
| `purpose` | yes | For whom the session answers, and what it may tell a caller |
| `chat.platform` | yes | The platform of Hermes that gets the accounts, such as `puppetroid-kakaotalk` |
| `chat.chat_id` | yes | The chat on that platform, by its ID or its alias, as text |
| `goodbye` | no | What the voice program says before it hangs up on a caller. The default is the setting `goodbye` |

- Put `incoming` into the profile that holds the platform of the chat.
- `profile` is required with `incoming`. Name [a profile of its own](#a-profile-for-calls).
  The chat's profile works too, and then its memory and its `SOUL.md` are in the session of
  every caller. With a `memory.provider` in that profile, the words of every caller also
  go into the owner's memory, and the chat can read them back as remembered facts.
- One profile of a gateway can have `incoming`. A second one is refused, and the log says
  so.
- The platform has to offer a sender that works without a turn. Those of
  [puppetroid's chats](../README.md) do, and so do most of Hermes' own.
- Hermes starts and stops the connection with the gateway as the platform `puppetroid-call`.
  It needs no entry under `platforms`, and nobody can write to it.

This is the whole configuration of a gateway that answers calls and tells a KakaoTalk chat.
Leave out `platform_toolsets` when the chats need not [see who called](#who-called).
In the `config.yaml` of the profile that holds the chats:

```yaml
gateway:
  multiplex_profiles: true
platform_toolsets:
  puppetroid-kakaotalk: [hermes-cli, puppetroid-call-list]
plugins:
  enabled: [puppetroid-kakaotalk, puppetroid-call]
  entries:
    puppetroid-call:
      allow_gateway_injection: true
      settings:
        socket: /run/puppetroid-voice/agent.sock
        speech:
          kind: cascade
          language: en
          stt:
            vendor: openai
            name: Qwen/Qwen3-ASR-1.7B
          tts:
            vendor: openai
            name: Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
            voice:
              kind: preset
              name: Ryan
        keys:
          openai: OPENAI_API_KEY
        profile: phone
        confirm: "Call {number}. First words: {first} Purpose: {purpose}"
        goodbye: "Thank you. Goodbye."
        incoming:
          first: "Good morning, this is the phone of Kim. How can I help you?"
          purpose: "Kim is not at the phone. Take a message for Kim."
          chat:
            platform: puppetroid-kakaotalk
            chat_id: me
```

In `profiles/phone/config.yaml`, beside the model of this profile:

```yaml
tools:
  tool_search:
    enabled: "off"
plugins:
  enabled: [puppetroid-call]
  entries:
    puppetroid-call:
      settings:
        socket: /run/puppetroid-voice/agent.sock
        speech:
          kind: cascade
          language: en
          stt:
            vendor: openai
            name: Qwen/Qwen3-ASR-1.7B
          tts:
            vendor: openai
            name: Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
            voice:
              kind: preset
              name: Ryan
        keys:
          openai: OPENAI_API_KEY
        confirm: "Call {number}. First words: {first} Purpose: {purpose}"
        goodbye: "Thank you. Goodbye."
```

The `.env` of the first profile holds `OPENAI_API_KEY` and
[the variables of the chat](../README.md#settings). Both profiles have the link to the
plugin under `plugins/`.

### A profile for calls

The session of a call takes its model, its memory and its `SOUL.md` from its profile. In the
chat's profile, that costs time on the phone: Hermes looks into the memory before the first
answer, and the model has to ask for the description of `call_end` before it can hang up.
A profile of its own for calls, named in `profile`, does neither with this `config.yaml`:

- no `memory.provider`, and no memory of the owner when the profile answers calls. With a
  provider, Hermes gives it each turn of a caller
- `tools.tool_search.enabled: "off"`
- `puppetroid-call` with the same settings except `incoming`, because `call_end` exists only
  in a profile that has the plugin

Hermes loads `AGENTS.md` or `HERMES.md` from the working directory of the gateway's user
into the session of a call, in this profile too. That is the home directory by default.
Such a file must hold nothing that a caller may not hear.

The gateway has to serve both profiles, which is `gateway.multiplex_profiles`. The plugin
does not check what a profile holds. That is up to whoever writes its `config.yaml`.

A platform with `allow_admin_from` lets a person confirm only when
`user_allowed_commands` holds `approve` and `deny`. For a group, the settings are
`group_allow_admin_from` and `group_user_allowed_commands`.
