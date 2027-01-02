# The API of the voice program

This page is generated from [`contract/public/voice-api.json`](../../contract/public/voice-api.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

This page is version 1 of the API.

## What an agent does

1. Speak HTTP/1.1 over the Unix socket of the voice program. There is no token. Whoever may open the socket is trusted, so its directory belongs to the agent and the program alone.
2. Send `PUT /v1/agent` with the version of this API that you speak, the key of each vendor, and the brief for incoming calls. Keep `run` and `seq` from the answer.
3. Open `GET /v1/events` with that `run` and keep it open. Give the `seq` of the last event that you handled as `after` when you handled it in the same `run`, and the `seq` of the answer otherwise. While the stream is open, you are the agent. The program takes no call without you.
4. For each event `turn`, send your answer in pieces with `POST /v1/calls/{id}/say` as you make it. The program reads each sentence out as soon as it is whole. End the answer with `then` set to `end`, also when you have nothing to say.
5. When you will be busy before you go on, such as with a tool, send what you have with `then` set to `pause`. The program then reads it out at once, and the other person does not wait in silence.
6. When an event `heard` for a turn says `whole` false, stop making that answer. Keep in your memory of the call only the `text` that the event brings, because the other person heard no more.
7. To place a call, make up a `client_key` and send `POST /v1/dials` with the number and a brief. When no reply reaches you, send the same request again.
8. When an event `closing` comes, bring the talk to its end in the seconds that it names. After them the program cuts your answer, says the goodbye of the brief and hangs up.
9. To hang up, send `POST /v1/calls/{id}/end`. A call is over when an event `call` shows it as `ended`. That event says why, and brings the record of the call.
10. When the stream ends, wait half a second and begin again with `PUT /v1/agent`.

## How the API may grow

- `version` names this API. A program and an agent of two versions do not work together, and the program refuses the agent with `wrong_version`. Install both from one release of puppetroid.
- The version rises when an agent of the last version would be refused or misread: a route, a field or an event that goes away or gets another meaning, or a field that a request must have from now on.
- The version stays when an older agent reads over the change. So ignore an event and a field that you do not know. Take a `why` that you do not know for `phone`, and an error that you do not know by its status.
- The program ignores a field of a request that it does not know.

## Places

- `run` names one start of the program. The events of a run are counted in `seq` from 1, and the count has no gap.
- The stream brings each event after your place once and in order, and then goes on with new ones. A stream that ended loses nothing, as long as you open it again in the same run before [`kept_events`](#limits) more events came.
- The `seq` in the answer to `PUT /v1/agent` stands before the first event of the call that is on, or after the last event when no call is on. So an agent that has no place in this run reads the whole of the call that it comes into.
- Events and calls are kept in memory alone. A new `run` says that the program started again. The calls of the run before are over, and no event tells of their end. Drop them.
- A call that rings is the exception. The program notes the number and the time of each ring on its disk until an agent was told of the call. A ring that is over before the program answered it is told once, by an event `call` that is `ended` with `missed`: when no agent was there, when another call was on, and when the program stopped meanwhile. After a start, the program compares the note with the calls that the call service offers, and one that rings on is answered as any other. The event comes when the stream of an agent with a brief for incoming calls is open and no call is on, also when that agent comes much later.

## Answers

- An answer is one text. `at` is the number of Unicode characters of this answer before the piece, so the first piece has 0. Count characters, not bytes and not UTF-16 units.
- A piece whose place the program knows already brings only what is new. So you may send a piece again when no reply reached you, and you may send the whole text at the end to bring what was lost on the way.
- A piece past the end, and a piece that puts another text in the place of the first, are refused with `out_of_place`. `at` of the error is the number of characters that the program has. Send the text from there on, or end the answer there with an empty `text`.
- The person can speak before your answer is over. The program then stops its sound within a fraction of a second, drops the rest of the answer, and sends the event `heard`. Pieces that you had under way get `over`. That is no error, because the two cross each other.
- Each `turn` gets one `heard`, and it comes before the next `turn`. The first sentence of the brief is the answer to turn 0, so it gets a `heard` without a `turn`.
- With `first_ms` in the `patience` of the brief, the first sentence waits for the other person. When they greet first, it answers their greeting: an event `call` brings the greeting in its `record`, and no `turn` comes for it. When they are silent for `first_ms`, it is said then. When they still speak at that time, it waits until they are done. In each case a `heard` for turn 0 follows, and your first `turn` comes after the other person has spoken again.
- `text` of `heard` is the start of your answer as you sent it. A sentence that was played to its end counts in full. A sentence that was cut counts by the share of its sound that was played, down to a whole word, so the end can be a word or two off.
- A `turn` with an empty `text` says that a noise cut your answer and that nobody understood a word. Go on where the other person stopped hearing you.

## Who is there

- One agent at a time. While the event stream is open, a second `PUT /v1/agent` or `GET /v1/events` is refused with `taken`, and the first agent and its call go on. The stream of a process that ended is closed at once, so an agent that starts again is not refused for long.
- When the stream ends during a call, the program says what it has of your answer. When you are not back after `gone_s` of the brief, it says the goodbye and hangs up, with `agent_gone`. When you are back in time, the call goes on, and the stream brings what you missed.
- While no agent is there, the program answers no call. A call that rings then can still be answered when an agent comes, for as long as it rings. One that is over by then is told as `missed`, see [Places](#places).
- While the phone rings, the program checks the speech servers of the operator as it does [for a dial](#post-v1dials). When they work, it answers. When one does not, it neither answers nor declines, so that the phone rings on for a person. One event `call` then shows the call as `ended` with `not_answered`, and the program does not check that call again, also after a restart. When the call is over before the check is, one event `call` shows it as `ended` with an empty `record`: with `hung_up` when the servers work and the caller gave up, and with `missed` when a server does not work.
- When you do not go on with an answer for `answer_s` of the brief, the program says the goodbye and hangs up, with `agent_silent`.
- When the program is told to stop, it hangs up at once. When it dies, the call service ends the call after some seconds. In both cases the stream ends.
- A dial outlives a restart of the program, because the call service knows its `client_key`. A dial that you send again to a new run does not ring the other person twice.

## Routes

| Route | Answers |
| --- | --- |
| [`PUT /v1/agent`](#put-v1agent) | 200 |
| [`GET /v1/events`](#get-v1events) | 200 |
| [`POST /v1/dials`](#post-v1dials) | 202 |
| [`POST /v1/calls/{id}/say`](#post-v1callsidsay) | 200 |
| [`POST /v1/calls/{id}/end`](#post-v1callsidend) | 200 |

### `PUT /v1/agent`

Says who the agent is: its version, the keys of its vendors, and what the program does with incoming calls. The program keeps all of it in memory until the next `PUT /v1/agent`, and never writes a key to a disk, a log, an answer or an event. A call that is on keeps the brief that it began with.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `version` | body | `integer` | yes |  | The version of this API that you speak. This page is version 1. |
| `keys` | body | object with any names, whose values are each `string` | yes |  | The key of each vendor, by the name of the vendor. A brief that names a vendor without a key here is refused. |
| `incoming` | body | [`brief`](#shape-brief) or `null` | yes |  | The brief for each call that comes in, or null to answer none. |

Answers 200 with [`welcome`](#shape-welcome).

For example:

```json
{
  "version": 1,
  "run": "9f2c61d04b7e4d0b8a53c1f7e2d49a10",
  "seq": 41
}
```

### `GET /v1/events`

Streams the events after a place as server-sent events and stays open. `id` of an event is its `seq`. See [Places](#places).

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `run` | query | `string` | yes |  | The run in which `after` is a place, as `PUT /v1/agent` answered it. A place of another run is refused with `lost_place`. |
| `after` | query | `integer` | no | at least 0 | The `seq` after which the stream starts. A request with neither `after` nor `Last-Event-ID` is refused with `invalid_request`. |
| `Last-Event-ID` | header | `integer` | no | at least 0 | The `seq` after which the stream starts. The header wins over `after`, because a client that opens the same URL again puts its newer place here. |

Answers 200 with server-sent events, as `text/event-stream`:

| Event | `data` |
| --- | --- |
| `call` | [`call`](#shape-call) |
| `guess` | [`guess`](#shape-guess) |
| `turn` | [`turn`](#shape-turn) |
| `heard` | [`heard`](#shape-heard) |
| `closing` | [`closing`](#shape-closing) |

The `data` of the event `call`, for example:

```json
{
  "seq": 42,
  "id": "5d1f0c",
  "direction": "incoming",
  "state": "on",
  "number": "+821000000001",
  "caller": "listed",
  "client_key": null,
  "time": 1798765200,
  "why": null,
  "detail": null,
  "record": []
}
```

The `data` of the event `guess`, for example:

```json
{
  "seq": 44,
  "call": "5d1f0c",
  "text": "A table"
}
```

The `data` of the event `turn`, for example:

```json
{
  "seq": 45,
  "call": "5d1f0c",
  "turn": 1,
  "text": "A table for four."
}
```

The `data` of the event `heard`, for example:

```json
{
  "seq": 46,
  "call": "5d1f0c",
  "turn": 1,
  "text": "Seven o'clock and",
  "whole": false
}
```

The `data` of the event `closing`, for example:

```json
{
  "seq": 90,
  "call": "5d1f0c",
  "seconds_left": 30
}
```

### `POST /v1/dials`

Places a call and answers before the phone has dialed. When a speech server of the operator is to hear or speak in the call, the program first checks it with your key and the models of the brief. It has the first words of the brief spoken and gives the sound to the server that hears. That takes 20 seconds at most. When a request fails or brings nothing, the dial is refused with `unavailable`, so that no phone rings for a call without a voice. `elevenlabs` is not checked. The event `call` says what became of it. A call that was not placed is `ended` with `not_placed`, and `detail` says why in the word of [the call API](calls-api.md#errors).

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `client_key` | body | `string` | yes | at least 1 character | The name that you make up for this dial, at random, such as a UUID. The same request with the same key returns the same call and dials once. The same key with another number or another brief is refused with `idempotency_conflict`. |
| `number` | body | `string` | yes | at least 1 character | The number to dial, as [the call API](calls-api.md#post-v1dials) takes it. |
| `brief` | body | [`brief`](#shape-brief) | yes |  | What the program needs for this call. |

Answers 202 with [`call`](#shape-call).

For example:

```json
{
  "seq": 47,
  "id": "5d1f0c",
  "direction": "outgoing",
  "state": "dialing",
  "number": "+821000000001",
  "caller": null,
  "client_key": "key",
  "time": 1798765200,
  "why": null,
  "detail": null,
  "record": []
}
```

### `POST /v1/calls/{id}/say`

Brings a piece of the answer to a turn. See [Answers](#answers).

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |
| `turn` | body | `integer` | yes | at least 0 | The turn that this answers. A turn that the call did not have is refused with `not_found`. |
| `at` | body | `integer` | yes | at least 0 | The number of characters of this answer before the piece. |
| `text` | body | `string` | yes |  | The piece. It may be empty, such as to end an answer. |
| `then` | body | [`then`](#values-of-then) | yes |  | What follows the piece. |

Answers 200 with [`taken`](#shape-taken).

For example:

```json
{
  "turn": 1,
  "at": 14,
  "state": "open"
}
```

### `POST /v1/calls/{id}/end`

Hangs up after the last words. The program says what it has of your answer, then the goodbye of the brief, and then ends the call. An answer that is still not over at `end.seconds` of the brief is cut there. The program takes no more text and tells of no more turns. A call that has not been picked up is given up at once. The request reads no body, and it does nothing to a call that is over.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `string` | yes |  | The `id` of the call. |

Answers 200 with [`call`](#shape-call).

For example:

```json
{
  "seq": 47,
  "id": "5d1f0c",
  "direction": "incoming",
  "state": "on",
  "number": "+821000000001",
  "caller": "listed",
  "client_key": null,
  "time": 1798765200,
  "why": null,
  "detail": null,
  "record": [
    {
      "who": "agent",
      "text": "Good evening."
    }
  ]
}
```

## Kinds

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `boolean` | a JSON boolean |
| `null` | the JSON null |

A linked name is a [shape](#shapes) or a string with one of the listed values.

## Shapes

### Shape `welcome`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `version` | `integer` | yes |  | The version of this API that the program speaks. |
| `run` | `string` | yes |  | The name of this start of the program. |
| `seq` | `integer` | yes | at least 0 | The place at which an agent begins that has none in this run. |

### Shape `brief`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `model` | [`cascade`](#shape-cascade) | yes |  | Who hears and who speaks. |
| `announcement` | `string` or `null` | yes |  | What the program says before anything else, or null for nothing. The other person cannot interrupt it. |
| `first` | `string` or `null` | yes |  | The first sentence, or null when the other person speaks first. `first_ms` of `patience` says how long it waits for a greeting. |
| `goodbye` | `string` or `null` | yes |  | What the program says before it hangs up, or null for nothing. The other person cannot interrupt it. |
| `end` | [`end`](#shape-end) | no |  | When the call ends by itself. Left out, each number has its default. |
| `patience` | [`patience`](#shape-patience) | no |  | How long the program waits for whom. Left out, each number has its default. |

### Shape `cascade`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `kind` | `string` | yes | one of `cascade` | One vendor writes down what it hears, the agent thinks, and one vendor speaks. |
| `language` | `string` or `null` | yes |  | The language of the call as a BCP 47 tag, such as `ko`, or null when the vendors shall find it out. |
| `stt` | [`stt`](#shape-stt) | yes |  | The vendor that writes down what the other person says. |
| `tts` | [`tts`](#shape-tts) | yes |  | The vendor that speaks. |

### Shape `stt`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `vendor` | `string` | yes | at least 1 character | The name of the vendor: `elevenlabs`, or `openai` when the operator started the program with `--openai-stt` and the address of a server that writes speech down through the API of OpenAI, such as vLLM with Qwen3-ASR. The server gets the language of the brief, and a call ends when the server does not take it. The program refuses one that it has no adapter for, and names those that it has. |
| `name` | `string` | yes | at least 1 character | The model of the vendor. |

### Shape `tts`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `vendor` | `string` | yes | at least 1 character | The name of the vendor: `elevenlabs`, or `openai` when the operator started the program with `--openai-tts` and the address of a server that speaks through the API of OpenAI, such as vLLM-Omni with Qwen3-TTS. The program refuses another one, as in [`stt`](#shape-stt). |
| `name` | `string` | yes | at least 1 character | The model of the vendor. |
| `voice` | [`preset_voice`](#shape-preset_voice) or [`custom_voice`](#shape-custom_voice) | yes |  | The voice of the vendor. |

### Shape `preset_voice`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `kind` | `string` | yes | one of `preset` | A voice that the vendor offers to everyone. |
| `name` | `string` | yes | at least 1 character | The name of the voice, or its ID where the vendor asks for a voice by ID. |

### Shape `custom_voice`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `kind` | `string` | yes | one of `custom` | A voice of the operator's own account. |
| `id` | `string` | yes | at least 1 character | The ID that the vendor gave the voice. |

### Shape `end`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seconds` | `integer` | no | at least 1, 180 by default | The longest time of the talk, from when the call carries audio. The program then cuts what it is saying, says the goodbye and hangs up. Without a goodbye it hangs up at once. When the call service ends the call at about that time or before, the program does all of it sooner, 15 seconds before the service does. A goodbye that takes longer than that can be cut off. |
| `notice_s` | `integer` | no | at least 1, 30 by default | How many seconds before the end of the talk the event `closing` comes. When the talk is no longer than this, it comes at the start. |

### Shape `patience`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `answer_s` | `integer` | no | at least 1, 15 by default | The seconds in which something of an answer that is due must move: a piece of text from the agent, or a sound from the vendor. |
| `quiet_s` | `integer` | no | at least 1, 120 by default | The seconds in which nobody is heard before the call ends. |
| `gone_s` | `integer` | no | at least 1, 3 by default | The seconds for which a call goes on without the agent. |
| `first_ms` | `integer` | no | at least 0, 0 by default | The milliseconds of silence, from when the call carries audio, after which the program says `first`. A greeting that ends sooner is answered with `first` at once. A sound in which no word is understood can hold it back for 5 seconds. With 0, `first` does not wait. See [Answers](#answers). |

### Shape `call`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seq` | `integer` | yes | at least 1 | The place of the newest event of the call. For an event, that is the event itself. |
| `id` | `string` | yes |  | The name of the call in this API. The call service has another. |
| `direction` | [`direction`](#values-of-direction) | yes |  | Who placed the call. |
| `state` | [`state`](#values-of-state) | yes |  | What the call is doing. |
| `number` | `string` or `null` | yes |  | The number of the other person as the call API gives it to the program, or null when it gives none. |
| `caller` | [`caller`](#values-of-caller) or `null` | yes |  | What the operator's list says of the number, as the call API gives it. It is null until the program holds the call. |
| `client_key` | `string` or `null` | yes |  | The key of the dial that placed the call, or null for an incoming call. |
| `time` | `integer` | yes |  | When the phone rang or you placed the call, in seconds since 1970-01-01 00:00 UTC. |
| `why` | [`why`](#values-of-why) or `null` | yes |  | What ended the call, or null until it is over. |
| `detail` | `string` or `null` | yes |  | A word about `why` for a log or a person: the word of the call API, or `stt` or `tts` for the vendor that failed. |
| `record` | list of [`line`](#shape-line) | yes |  | What was said so far, in order. The lines of the agent hold only what was heard, with the announcement and the goodbye. The last line of the person can be a guess, when the call ended in the middle of the words. |

### Shape `line`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `who` | [`who`](#values-of-who) | yes |  | Who spoke. |
| `text` | `string` | yes | at least 1 character | The words. |

### Shape `guess`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seq` | `integer` | yes | at least 1 | The place of the event. |
| `call` | `string` | yes |  | The `id` of the call. |
| `text` | `string` | yes | at least 1 character | What the other person has said of the turn so far, as the vendor hears it now. Later words can change it. Do not answer it. You may use it to get ready. `elevenlabs` guesses while the person speaks. `openai` writes words down only when the person pauses, so its guess comes after each pause and holds all words up to there. |

### Shape `turn`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seq` | `integer` | yes | at least 1 | The place of the event. |
| `call` | `string` | yes |  | The `id` of the call. |
| `turn` | `integer` | yes | at least 1 | The number of the turn in the call. Give it with each piece of your answer. |
| `text` | `string` | yes |  | What the other person said since the last turn. It does not change any more. It is empty when a noise cut your answer. |

### Shape `heard`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seq` | `integer` | yes | at least 1 | The place of the event. |
| `call` | `string` | yes |  | The `id` of the call. |
| `turn` | `integer` | yes | at least 0 | The turn whose answer is over, or 0 for the first sentence. |
| `text` | `string` | yes |  | What the other person heard of the answer, from its start. |
| `whole` | `boolean` | yes |  | Whether the other person heard all of the text that the program had. False when the answer was cut, by the other person or by the end of the call. |

### Shape `closing`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `seq` | `integer` | yes | at least 1 | The place of the event. |
| `call` | `string` | yes |  | The `id` of the call. |
| `seconds_left` | `integer` | yes | at least 0 | The whole seconds until the program ends the talk by itself. |

### Shape `taken`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `turn` | `integer` | yes | at least 0 | The turn of the piece. |
| `at` | `integer` | yes | at least 0 | The number of characters that the program has of the answer. The next piece goes there. |
| `state` | [`answer_state`](#values-of-answer_state) | yes |  | Whether the answer takes more text. |

### Shape `error`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `error` | `string` | yes |  | The name of the error. |
| `message` | `string` | yes |  | What is wrong and what to do, in a sentence for a person. It never repeats a value of the request. |
| `field` | `string` or `null` | yes |  | The field that is missing or wrong, such as `incoming.model.stt.vendor`, for `invalid_request`. |
| `at` | `integer` or `null` | yes |  | The place at which the answer goes on, for `out_of_place`. |

### Values of `direction`

| Value | Meaning |
| --- | --- |
| `incoming` | The other person called. |
| `outgoing` | You placed the call. |

### Values of `state`

| Value | Meaning |
| --- | --- |
| `dialing` | You placed the call, and the other person has not picked up. |
| `ringing` | The program is answering the call. |
| `on` | The two sides are connected. |
| `ended` | The call is over. It does not change any more. |

### Values of `caller`

| Value | Meaning |
| --- | --- |
| `listed` | The operator allowed the number. |
| `stranger` | The operator did not allow the number, or the call service cannot read it. |

### Values of `who`

| Value | Meaning |
| --- | --- |
| `person` | The other person. |
| `agent` | The program, with your words or with those of the brief. |

### Values of `then`

| Value | Meaning |
| --- | --- |
| `more` | More text follows soon. The program waits for it to finish a sentence that may go on. |
| `pause` | More text follows later. The program reads out all that it has now. The answer is still due, so `answer_s` runs. |
| `end` | The answer is complete. |

### Values of `answer_state`

| Value | Meaning |
| --- | --- |
| `open` | The answer takes more text. |
| `over` | The answer takes no more text, and the piece was dropped unless it ended the answer. You ended the answer, the other person interrupted it, or the call is ending. |

### Values of `why`

| Value | Meaning |
| --- | --- |
| `hung_up` | The other person hung up. |
| `agent` | You ended the call. |
| `time` | The call was as long as the brief or the operator lets it be. |
| `no_answer` | The other person did not take the call that you placed. |
| `not_placed` | The call was not placed. `detail` says why. Look at it before you dial again. |
| `taken` | Someone else took the call, such as the operator on the phone. |
| `missed` | The call rang and was over before the program answered it: no agent was there, another call was on, the program was stopped, or a speech server did not work. Nobody knows whether a person took it on the phone. See [Places](#places). |
| `not_answered` | A speech server of the operator did not work, so the program left the call that came in to ring. `detail` is `stt` or `tts`. A person can have taken the call on the phone. Tell the operator. |
| `quiet` | Nobody was heard for `quiet_s`. |
| `agent_silent` | You owed an answer and nothing came for `answer_s`. |
| `agent_gone` | Your event stream was closed for `gone_s`. |
| `voice_failed` | A vendor failed. `detail` is `stt` or `tts` when the program knows which one. Tell the operator, because the next call can fail in the same way. |
| `stopped` | The program was told to stop. |
| `phone` | The phone, its link or the call service ended the call. `detail` is the word of the call API. |

## Errors

A request that fails has a status of 400 or more. Its body is an object of [the shape `error`](#shape-error) with one of these errors. A malformed request and other failures of HTTP itself can have another status and no such body.

| Error | Status | What it means |
| --- | --- | --- |
| `invalid_request` | 400 | A field is missing or is not what the route takes. `field` names it. The program fills in nothing, so give the value. Do not send the request again unchanged. |
| `not_found` | 404 | There is no such path, no call of this `id` in this run, or no such turn in the call. |
| `method_not_allowed` | 405 | The path has no such method. |
| `wrong_version` | 409 | You and the program speak two versions of this API. Tell the operator to install both from one release of puppetroid. Trying again does not help. |
| `taken` | 409 | Another client reads the events and is the agent. When it is your own earlier connection, close it and try again after half a second. |
| `no_agent` | 409 | No event stream is open, so nobody would answer in the call. Open `GET /v1/events` first. |
| `lost_place` | 409 | The program does not know the place. It started again, or the place is older than the events that it keeps. Send `PUT /v1/agent` and begin at the `seq` of the answer. |
| `busy` | 409 | A call is on. Dial again when it is over. |
| `idempotency_conflict` | 409 | You used this `client_key` before for another number or another brief. Make up a new one for a new call. |
| `out_of_place` | 409 | The piece does not continue the text that the program has of the answer. Nothing of it was taken. Go on at `at`. |
| `too_large` | 413 | The body is larger than `body_bytes`. |
| `failed` | 500 | The program made a mistake. Its log says where. |
| `unavailable` | 503 | The program does not reach the call service, or a speech server of the operator does not work. `message` says which. Nothing was dialed. Try again later, or tell the operator. |

## Limits

The name of a limit ends with its unit, or says what the limit counts.

| Limit | Value | Meaning |
| --- | --- | --- |
| `body_bytes` | 65536 | The largest body of a request. |
| `client_key_characters` | 200 | The most characters in a `client_key`. |
| `number_characters` | 40 | The most characters in the `number` of a dial. |
| `kept_events` | 10000 | The newest events that the program keeps for a stream that begins at an earlier place. |
| `kept_calls` | 100 | The newest calls that the program knows by their `id` and their `client_key`. |
| `keep_alive_seconds` | 15 | The time without an event after which the stream sends the comment line `: keep-alive`. |
