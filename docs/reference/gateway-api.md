# The API of the gateway

This page is generated from [`contract/public/gateway-api.json`](../../contract/public/gateway-api.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## What a client does

1. Get the address of the gateway and a token from the host. Send `Authorization: Bearer <token>` with every request. The gateway reads a token nowhere else: not in the path, not in the query and not in the body. It speaks HTTP without TLS.
2. Send one op with each [`POST /v1/ops`](#post-v1ops). [The ops of the owner](owner.md) lists the ops, their arguments and their results. A client may call those with a peer that begins with `client`, as far as its rights go. Leave `hello` out, because the gateway says it with your token.
3. Read the lines as they come. Lines with `event` come first. The line with `ok` is the answer, and it is the last line.
4. To write on the screen, give the `name` of the screen that you got as `screen`. The name holds over every connection, see [The screens of a client](../design/owner.md#the-screens-of-a-client).
5. For the next op, use the same HTTP connection or open another one. Requests over one connection run one after the other.
6. To give up an op, close the connection.
7. An agent that speaks MCP sends the same token to `/mcp` at the same address, and gets [the tools of the screen](mcp.md).

## What became of an op

- A status other than 200 says that the op did not reach the owner, so nothing ran.
- The status 200 says that the owner knows the token and gets the op now. It comes before the op ends, also when the op waits for minutes behind another party. The gateway sets no time limit.
- A line with `ok` true has the `result`. An op on the screen that did not work has `ok` true as well, and its `outcome` and `reason` say so. A line with `ok` false has the `error` of the owner. After `the owner failed`, look before you act again, because a write may have run.
- When the body ends or breaks off without a line with `ok`, you do not know what became of the op. The gateway or the owner stopped, or the host changed the token or the phone of your client. Look before you act again. A write on the screen may be sent again as it was, because two writes never run on one `screen`.
- When you close the connection, an op that still waits for its turn never runs. An op that has begun goes on. The gateway takes a network that vanished without closing the connection for closed after about a minute. An op that comes to its turn before that runs as if you were there.

## How the API may grow

- `/v1` is the version of this page. The ops have a version of their own, [the protocol of the owner](owner.md). Send it as `protocol`, and an owner that speaks another one refuses the op instead of misreading it.
- Ignore a field and an event that you do not know.
- Take an error that you do not know by its status. After a status below 500, do not repeat the request unchanged.

## Routes

| Route | Needs a token | Answers |
| --- | --- | --- |
| [`POST /v1/ops`](#post-v1ops) | yes | 200 |

### `POST /v1/ops`

Passes one op to the owner and its lines back. The body is a JSON object, the request that the owner reads on its socket. The gateway changes nothing in it and nothing in the lines.

The request needs `Authorization: Bearer <token>`.

| Field | In | Kind | Required | Limits | Description |
| --- | --- | --- | --- | --- | --- |
| `op` | body | `string` | yes |  | The name of the op. |
| `args` | body | `object` | no |  | The arguments of the op. Without them, the op gets none. |
| `id` | body | `integer` | no |  | A number of your choice, which the answer repeats. |
| `ref` | body | `string` | no | at least 1 character | At most 128 characters that the owner copies into the audit record of the op and does not read, such as the ID of your task. |
| `protocol` | body | `integer` | no |  | The version of the owner's protocol that you speak. |

Answers 200 with a JSON object on each line, as `application/x-ndjson`:

| Line | When |
| --- | --- |
| [`event`](#shape-event) | Any number of them, for an op whose description names events |
| [`worked`](#shape-worked) | The last line, when the owner answered the op |
| [`refused`](#shape-refused) | The last line, when the owner refused the op or it failed |

For example:

```json
{"event": "record", "line": "{\"id\": 12, \"kind\": \"op\"}"}
{"id": null, "ok": true, "result": {"hash": "h:0f0f", "found": 1}}
```

## Kinds

| Kind | A value that is |
| --- | --- |
| `string` | a JSON string |
| `integer` | a JSON integer |
| `boolean` | a JSON boolean |
| `null` | the JSON null |
| `object` | a JSON object |

A linked name is a [shape](#shapes) or a string with one of the listed values.

## Shapes

### Shape `event`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `event` | `string` | yes |  | The name of the event. Its other fields stand beside it, as the description of the op says. |

### Shape `worked`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `id` | `integer` or `null` | yes |  | The `id` of the request, or null without one. |
| `ok` | `boolean` | yes |  | True. |
| `result` | `object` | yes |  | The result of the op. |

### Shape `refused`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `id` | `integer` or `null` | yes |  | The `id` of the request, or null without one. |
| `ok` | `boolean` | yes |  | False. |
| `error` | `string` | yes |  | A sentence for a person. |
| `reason` | `string` | no |  | A code that a program can branch on. The op lists its own. |

### Shape `error`

| Field | Kind | Always | Limits | Description |
| --- | --- | --- | --- | --- |
| `error` | `string` | yes |  | One of [the errors](#errors). |

## Errors

A request that fails has a status of 400 or more. Its body is an object of [the shape `error`](#shape-error) with one of these errors. A malformed request and other failures of HTTP itself can have another status and no such body.

| Error | Status | What it means |
| --- | --- | --- |
| `invalid_request` | 400 | The body is no JSON object in UTF-8, or the request does not say with one `Content-Length` where it ends. The gateway takes no body in chunks. |
| `unauthorized` | 401 | The request has no bearer token, or one that no client of the host has. The answer has the header `WWW-Authenticate: Bearer`. Do not repeat the request with the same token. |
| `origin_not_allowed` | 403 | The request has the header `Origin`, which a browser sends for a web page. No page may use the gateway. |
| `not_found` | 404 | There is no such path. A path with a query is none either. |
| `method_not_allowed` | 405 | The gateway takes `POST` only. |
| `too_large` | 413 | The body is longer than `body_bytes`. |
| `unavailable` | 503 | The owner does not run, or it does not take the gateway. Try again later. |

## Limits

The name of a limit ends with its unit, or says what the limit counts.

| Limit | Value | Meaning |
| --- | --- | --- |
| `body_bytes` | 262144 | The longest body of a request. |
| `line_bytes` | 524288 | The longest line of an answer. The owner answers an error, or leaves a part out and says so, when a line would be longer. |
| `idle_seconds` | 60 | How long the gateway waits for the next bytes of a request, and for the next request on a connection, before it closes the connection. |
