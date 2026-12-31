# Hermes plugin for calls

With `puppetroid-call`, a person asks
[Hermes](https://github.com/NousResearch/hermes-agent) in a chat for a phone call.
Hermes asks back once, places the call, writes each answer itself, and tells the result
in the same chat. The plugin places calls and answers none.

The plugin runs inside Hermes' gateway. It speaks
[the API of the voice program](../../docs/reference/voice-api.md) over a Unix socket, and
that program hears and speaks on the call. The plugin imports nothing of puppetroid.

## What happens

1. The model calls the tool `call_place` with a number, a purpose and the first words.
2. Hermes shows its approval prompt with the text `confirm`. No answer within Hermes'
   `approvals.timeout` counts as a no. Each call asks again, also after "always".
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
7. The chat's session gets the text `result`, and the model tells the outcome.

A call ends after 300 seconds, or when nobody is heard for 30 seconds. When the
connection to the voice program or to the gateway breaks, the plugin hangs up and the
result says `lost`. When the gateway itself stops during a call, the voice program hangs
up and the chat gets no result.

A second `call_place` during a call is refused, and the model reads why. In a group whose
members share one session, the yes of any member places the call.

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
| `brief` | `{number}`, `{purpose}`, `{first}` | The instruction of the call's session |
| `heard` | `{heard}` | After an interruption, with the words that the other person heard |
| `result` | `{number}`, `{purpose}`, `{why}`, `{detail}`, `{record}` | In the chat after the call. `{why}` is [the reason of the API](../../docs/reference/voice-api.md#values-of-why) or `lost`, `{detail}` is a word more about it, and `{record}` is the words of both sides |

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

### A profile for calls

The session of a call takes its model, its memory and its `SOUL.md` from its profile. In the
chat's profile, that costs time on the phone: Hermes looks into the memory before the first
answer, and the model has to ask for the description of `call_end` before it can hang up.
A profile of its own for calls, named in `profile`, does neither with this `config.yaml`:

- no `memory.provider`
- `tools.tool_search.enabled: "off"`
- `puppetroid-call` with the same settings, because `call_end` exists only in a profile that
  has the plugin

The gateway has to serve both profiles, which is `gateway.multiplex_profiles`.

A platform with `allow_admin_from` lets a person confirm only when
`user_allowed_commands` holds `approve` and `deny`. For a group, the settings are
`group_allow_admin_from` and `group_user_allowed_commands`.
