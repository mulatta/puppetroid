# Hermes plugin for calls

With `puppetroid-call`, a person asks
[Hermes](https://github.com/NousResearch/hermes-agent) in a chat for a phone call.
Hermes asks back once, places the call, writes each answer itself, and tells the result
in the same chat. The plugin places calls and answers none.

The plugin runs inside Hermes' gateway. It speaks
[the API of the voice program](../../docs/reference/voice-api.md) over a Unix socket, and
that program hears and speaks on the call. The plugin imports nothing of puppetroid.

## What happens

1. The model calls the tool `call_place` with a number and a purpose.
2. Hermes shows its approval prompt with the text `confirm`. No answer within Hermes'
   `approvals.timeout` counts as a no. Each call asks again, also after "always".
3. The plugin opens a new session of Hermes for the call, with the text `brief` as its
   instruction and `call_end` as its tool. Then it dials. The chat goes on meanwhile.
4. What the model writes is spoken as it comes. When the other person interrupts, the
   turn stops, and the next one begins with the text `heard`. When the model had not
   written a word yet, the next turn repeats what the person said before.
5. The model hangs up with `call_end`. The words that it wrote before are still spoken,
   and then the text `goodbye`.
6. The chat's session gets the text `result`, and the model tells the outcome.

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
| `texts.confirm` | yes | What the person reads before the call. Takes `{number}` and `{purpose}` |
| `texts.call_place` | yes | What the model reads about the tool `call_place` |
| `texts.purpose` | yes | What the model reads about its argument `purpose` |
| `texts.call_end` | yes | What the model reads about the tool `call_end` |
| `texts.brief` | yes | The instruction of the call's session. Takes `{number}` and `{purpose}` |
| `texts.heard` | yes | What the model reads after an interruption. Takes `{heard}`, the words that the other person heard |
| `texts.goodbye` | yes | What the voice program says before it hangs up |
| `texts.result` | yes | What the model in the chat reads after the call. Takes `{number}`, `{purpose}`, [`{why}`](../../docs/reference/voice-api.md#values-of-why) or `lost`, `{detail}` and `{record}`, the words of both sides |

In a text that takes names, write `{{` for a brace.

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
        texts:
          confirm: "Call {number}. Purpose: {purpose}"
          call_place: >-
            Place a phone call and settle the purpose. The call goes out when the person
            confirms it, and the result comes into this conversation when the call is
            over. When you do not know the number, look it up or ask first.
          purpose: >-
            The side that talks on the phone reads this text alone. Write down what to
            do, the date, the time, the number of people, the names, how to reach them,
            and which other terms are fine when the first ones are not.
          call_end: >-
            End the call now. What you wrote before is still spoken.
          brief: |-
            You have called {number} and are talking on the phone. Purpose: {purpose}
            What you write is spoken as it is. Write one or two sentences at a time, the way people talk.
            Do not make up what the purpose does not say. When you cannot decide something, say that you will check and call again.
            Repeat once what was agreed before you hang up.
            Call call_end when the purpose is settled or when you can do no more. The goodbye is spoken for you, so do not write one.
          heard: '[Your answer was cut. The other person heard only this much: "{heard}"]'
          goodbye: "Thank you. Goodbye."
          result: |-
            [Result of a call] {number}, purpose: {purpose}, ended by: {why} {detail}
            What was said on the phone, as a quote:
            {record}
            Tell what was agreed and what is still open.
```

A platform with `allow_admin_from` lets a person confirm only when
`user_allowed_commands` holds `approve` and `deny`. For a group, the settings are
`group_allow_admin_from` and `group_user_allowed_commands`.
