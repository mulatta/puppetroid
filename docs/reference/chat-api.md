# The HTTP API of a chat adapter

This page is generated from [`contract/public/chat-api.json`](../../contract/public/chat-api.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## Routes

| Route | Needs a token | Answers |
| --- | --- | --- |
| [`GET /healthz`](#get-healthz) | no | 200 |
| [`GET /v1/health`](#get-v1health) | yes | 200 |
| [`GET /v1/events`](#get-v1events) | yes | 200 |
| [`GET /v1/messages`](#get-v1messages) | yes | 200 |
| [`POST /v1/outbox`](#post-v1outbox) | yes | 202 |
| [`GET /v1/outbox/{id}`](#get-v1outboxid) | yes | 200 |
| [`GET /v1/files/{id}`](#get-v1filesid) | yes | 200 |
| [`GET /v1/chats`](#get-v1chats) | yes | 200 |
| [`GET /v1/chats/{chat}`](#get-v1chatschat) | yes | 200 |

### `GET /healthz`

Answers 200 while the owner link is up and the account is not stopped, and 503 otherwise.

The request needs no token.

Answers 200 with a JSON object that has no fields.

### `GET /v1/health`

Returns the state of the service and the client's part of the store and the outbox.

The request needs `Authorization: Bearer <token>`.

Answers 200 with [`health`](#shape-health).

For example:

```json
{
  "owner": {
    "connected": true,
    "since_ms": 1800000000000,
    "device_ready": true,
    "last_event_ms": 1800000060000
  },
  "halted": false,
  "store": {
    "generation": "generation",
    "latest_seq": 14,
    "last_message_ms": 1800000060000
  },
  "outbox": {
    "queued": 0,
    "sending": 0,
    "executed": 1,
    "failed": 0,
    "unknown": 0,
    "oldest_queued_age_ms": null
  },
  "reported": {
    "parse_failures": {},
    "skipped": {
      "no_text": 1
    },
    "dropped": 0
  },
  "files": {
    "kept": 1,
    "bytes": 1024,
    "failed": {
      "gone": 1
    }
  }
}
```

### `GET /v1/events`

Streams the client's messages and the state changes of its items with a higher `seq` as server-sent events and stays open.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `after` | query | `integer` | no |  | The `seq` after which the stream starts. `after=0` starts at the client's first message. A request with neither `after` nor `Last-Event-ID` is refused with `invalid_request`. |
| `chat` | query | `chat_or_alias` | no |  | Keeps the `message` events of one chat, named by its chat ID or its alias. An `item` event reaches its client whatever the filters are, because a client that resumes relies on the state of each of its items. |
| `sender` | query | `string` | no |  | Keeps the `message` events of one sender, named by the whole `sender_key`. |
| `Last-Event-ID` | header | `integer` | no |  | The `seq` after which the stream starts. The header wins over `after`, because a browser's `EventSource` reconnects to the URL that it first opened, with its first `after`, and puts the `id` of the last event it read in the header. |

Answers 200 with server-sent events, as `text/event-stream`:

| Event | `data` |
| --- | --- |
| `message` | [`message`](#shape-message) |
| `item` | [`item_event`](#shape-item_event) |

The answer carries the header `Store-Generation`.

The `data` of the event `message`, for example:

```json
{
  "seq": 12,
  "chat_id": "2002",
  "chat_alias": null,
  "chat_name": "name",
  "chat_kind": "direct",
  "message_id": "3001",
  "sender": "sender",
  "sender_key": null,
  "text": "text",
  "message_kind": "text",
  "truncated": false,
  "time_ms": 1800000000000,
  "files": []
}
```

The `data` of the event `item`, for example:

```json
{
  "seq": 14,
  "id": 5,
  "chat_id": "2002",
  "client_key": "key",
  "state": "executed",
  "reason": null
}
```

### `GET /v1/messages`

Looks up the client's messages and returns them with the newest first. See [Lookups](../design/chat.md#lookups).

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `chat` | query | `chat_or_alias` | no |  | Keeps the messages of one chat, named by its chat ID or its alias. |
| `sender` | query | `string` | no |  | Keeps the messages of one sender, named by the whole `sender_key`. |
| `since` | query | `integer` | no |  | Keeps the messages whose `time_ms` is this number or a later one. |
| `until` | query | `integer` | no |  | Keeps the messages whose `time_ms` is before this number. |
| `q` | query | `string` | no |  | Keeps the messages whose text holds this text. |
| `limit` | query | `integer` | no | from 1 to 500, 50 by default | Keeps this many messages at most. |
| `cursor` | query | `string` | no |  | Keeps the page that follows the one whose `next` this value was. |

Answers 200 with a JSON object of these fields:

| Field | Kind |
| --- | --- |
| `messages` | list of [`message`](#shape-message) |
| `next` | `string` or `null` |

The answer carries the headers `Feed-Position` and `Store-Generation`.

For example:

```json
{
  "messages": [
    {
      "seq": 13,
      "chat_id": "2002",
      "chat_alias": "family",
      "chat_name": "name",
      "chat_kind": "group",
      "message_id": "3002",
      "sender": "sender",
      "sender_key": "key",
      "text": "text",
      "message_kind": "picture",
      "truncated": false,
      "time_ms": 1800000060000,
      "files": [
        {
          "state": "ready",
          "id": 42,
          "name": null,
          "mime": "image/jpeg",
          "size": 1024
        },
        {
          "state": "failed",
          "id": 43,
          "name": "report.pdf",
          "mime": null,
          "size": null,
          "reason": "not_carried"
        }
      ]
    },
    {
      "seq": 12,
      "chat_id": "2002",
      "chat_alias": "family",
      "chat_name": "name",
      "chat_kind": "group",
      "message_id": "3001",
      "sender": "sender",
      "sender_key": "key",
      "text": "text",
      "message_kind": "picture",
      "truncated": false,
      "time_ms": 1800000000000,
      "files": [
        {
          "state": "failed",
          "id": 41,
          "name": null,
          "mime": null,
          "size": null,
          "reason": "gone"
        }
      ]
    }
  ],
  "next": null
}
```

### `POST /v1/outbox`

Queues a reply and answers 202 with the item. `chat_id` is a chat ID or an alias.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `chat_id` | body | `chat_or_alias` | yes | at least 1 character | The chat of the reply, named by its chat ID or its alias. |
| `text` | body | `string` | yes | at least 1 character | The text of the reply. |
| `client_key` | body | `string` | yes | at least 1 character | The key that the client gives this reply. A repeated `client_key` with the same chat and text returns the existing item, and an alias counts as its chat's ID. The same `client_key` with another chat or text is refused with `idempotency_conflict`, so a client never takes the old item for its new text. |

Answers 202 with [`item`](#shape-item).

For example:

```json
{
  "id": 5,
  "chat_id": "2002",
  "client_key": "key",
  "state": "queued",
  "reason": null
}
```

### `GET /v1/outbox/{id}`

Returns an item of the client.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `integer` | yes |  | The `id` of the item, as `POST /v1/outbox` answered it. |

Answers 200 with [`item`](#shape-item).

For example:

```json
{
  "id": 5,
  "chat_id": "2002",
  "client_key": "key",
  "state": "failed",
  "reason": "expired"
}
```

### `GET /v1/files/{id}`

Returns a kept file by the `id` that its message lists. See [The files of a message](../design/chat.md#the-files-of-a-message).

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `id` | path | `integer` | yes |  | The `id` of the file, as its message lists it. |

Answers 200 with the bytes of a file, under the file's own content type.

### `GET /v1/chats`

Lists the chats that the client reads. `can_reply` is whether the client can answer there now, and it is false for a client that only reads the chat. A chat without a message is in the list only when `chats import` gave it a name. `last_message_ms` is the time of the last message that the client is served, and null while there is none, as in a chat that was just given to it.

The request needs `Authorization: Bearer <token>`.

Answers 200 with a JSON object of these fields:

| Field | Kind |
| --- | --- |
| `chats` | list of [`listed_chat`](#shape-listed_chat) |

For example:

```json
{
  "chats": [
    {
      "chat_id": "2002",
      "alias": "family",
      "name": "name",
      "chat_kind": "group",
      "can_reply": true,
      "restricted": false,
      "last_message_ms": 1800000060000
    }
  ]
}
```

### `GET /v1/chats/{chat}`

Returns one of the chats that the client reads, by chat ID or alias, without `can_reply` and `last_message_ms`.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `chat` | path | `chat_or_alias` | yes |  | The chat, named by its chat ID or its alias. |

Answers 200 with [`chat`](#shape-chat).

For example:

```json
{
  "chat_id": "2002",
  "alias": null,
  "name": "name",
  "chat_kind": "direct",
  "restricted": false
}
```

## Kinds

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `boolean` | a JSON boolean |
| `null` | the JSON null |
| `chat_or_alias` | a string that names a chat by its chat ID or its alias |

A linked name is a [shape](#shapes).

## Shapes

A shape is a JSON object with exactly the fields listed. A name with a dot is a field of the object that the part before the dot names.

### Shape `error`

| Field | Kind |
| --- | --- |
| `error` | `string` |

### Shape `message`

| Field | Kind |
| --- | --- |
| `seq` | `integer` |
| `chat_id` | `string` |
| `chat_alias` | `string` or `null` |
| `chat_name` | `string` |
| `chat_kind` | `string` |
| `message_id` | `string` |
| `sender` | `string` |
| `sender_key` | `string` or `null` |
| `text` | `string` |
| `message_kind` | `string` |
| `truncated` | `boolean` |
| `time_ms` | `integer` |
| `files` | list whose entries are each [`file_ready`](#shape-file_ready) or [`file_failed`](#shape-file_failed) |

### Shape `file_ready`

| Field | Kind |
| --- | --- |
| `state` | `string` |
| `id` | `integer` |
| `name` | `string` or `null` |
| `mime` | `string` |
| `size` | `integer` |

### Shape `file_failed`

| Field | Kind |
| --- | --- |
| `state` | `string` |
| `id` | `integer` |
| `name` | `string` or `null` |
| `mime` | `string` or `null` |
| `size` | `integer` or `null` |
| `reason` | `string` |

### Shape `item`

| Field | Kind |
| --- | --- |
| `id` | `integer` |
| `chat_id` | `string` |
| `client_key` | `string` |
| `state` | `string` |
| `reason` | `string` or `null` |

### Shape `item_event`

| Field | Kind |
| --- | --- |
| `seq` | `integer` |
| `id` | `integer` |
| `chat_id` | `string` |
| `client_key` | `string` |
| `state` | `string` |
| `reason` | `string` or `null` |

### Shape `chat`

| Field | Kind |
| --- | --- |
| `chat_id` | `string` |
| `alias` | `string` or `null` |
| `name` | `string` |
| `chat_kind` | `string` |
| `restricted` | `boolean` |

### Shape `listed_chat`

| Field | Kind |
| --- | --- |
| `chat_id` | `string` |
| `alias` | `string` or `null` |
| `name` | `string` |
| `chat_kind` | `string` |
| `can_reply` | `boolean` |
| `restricted` | `boolean` |
| `last_message_ms` | `integer` or `null` |

### Shape `health`

| Field | Kind |
| --- | --- |
| `owner` | object |
| `owner.connected` | `boolean` |
| `owner.since_ms` | `integer` |
| `owner.device_ready` | `boolean` |
| `owner.last_event_ms` | `integer` or `null` |
| `halted` | `boolean` |
| `store` | object |
| `store.generation` | `string` |
| `store.latest_seq` | `integer` |
| `store.last_message_ms` | `integer` or `null` |
| `outbox` | object |
| `outbox.queued` | `integer` |
| `outbox.sending` | `integer` |
| `outbox.executed` | `integer` |
| `outbox.failed` | `integer` |
| `outbox.unknown` | `integer` |
| `outbox.oldest_queued_age_ms` | `integer` or `null` |
| `reported` | object |
| `reported.parse_failures` | object with any names, whose values are each `integer` |
| `reported.skipped` | object with any names, whose values are each `integer` |
| `reported.dropped` | `integer` |
| `files` | object |
| `files.kept` | `integer` |
| `files.bytes` | `integer` |
| `files.failed` | object with any names, whose values are each `integer` |

## Errors

A request that fails has a status of 400 or more. Its body is `{"error": "<name>"}` with one of these errors. A malformed request and other failures of HTTP itself can have another status and no such body.

| Error | Status |
| --- | --- |
| `invalid_request` | 400 |
| `unauthorized` | 401 |
| `chat_not_allowed` | 403 |
| `not_found` | 404 |
| `method_not_allowed` | 405 |
| `idempotency_conflict` | 409 |
| `too_large` | 413 |
| `unavailable` | 503 |
