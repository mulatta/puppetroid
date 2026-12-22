# Plan: chats over MCP

At the end, an agent reads KakaoTalk and SMS through MCP, in the chats that the
operator allowed, and sends where the operator lets it. The same service serves
Hermes as today. See [the roadmap](roadmap.md) for the place of this plan among
the others.

## Decisions

The operator has read these and has not confirmed each point.

- **No new adapter.** The chat service serves `/mcp` beside `/v1`, with the same
  tokens and the same allowlist. KakaoTalk and SMS both get it, because both run
  the chat core. Each service has its own address.
- **Any adapter can serve MCP.** The protocol is a part of the adapter library
  that takes a list of tools. The chat core hands it the chat tools, so a new
  chat app writes no MCP code. The screen's tools are a second list on the same
  part.
- **`/mcp` of a chat service is always on.** It shows a token nothing that `/v1`
  does not show it.
- **An agent sees chats, not the phone.** No op, lease or path of the phone
  appears. The MCP adapter for the screen stays apart.
- **Reading is shared, and answering is not.** Today one chat belongs to one
  client, so giving it to an agent takes it from Hermes. After M1, any number of
  clients may read a chat, and one of them answers in it. The claims of
  [claim-plan.md](claim-plan.md#decisions) follow the same rule.
- **Nix says what a client may do at most. The CLI says in which chats.** A chat's
  ID and a phone number are private, a host's configuration can be public, and an
  ID is known only after the first message. A chat also has to close at once and
  not at the next deploy.
- **MCP is for reading on demand.** A program that has to react to each message
  keeps using `/v1/events`.

## Who may do what

```nix
puppetroid.adapters.kakaotalk.chat.clients = {
	hermes = { tokenHash = "sha256:…"; send = true; };
	claude = { tokenHash = "sha256:…"; send = false; };
};
```

`send` has no default. A message can carry instructions from a stranger, and a
model may follow them, so the host states for each client whether it can send.

```sh
puppetroid kakaotalk chats allow <chat> --client hermes --alias family
puppetroid kakaotalk chats allow <chat> --reader claude
```

`--client` lets a client read the chat and answer in it. The client that answered
before stays a reader. `--reader` lets a client read only. A chat is allowed for
nobody until one of the two names a client.

## The tools

| Tool | Arguments | Result |
| --- | --- | --- |
| `chats` | | The client's chats: alias or ID, name, kind, and whether it can answer there |
| `messages` | `chat`, `q`, `since`, `until`, `after`, `limit` | Messages, the oldest first, and `position` |
| `file` | `id` | A picture as an image, a text file as text. For another kind, its name, type and size |
| `send` | `chat`, `text`, `after` | The state of the sent message |
| `sent` | `id` | The state now |

`after` of `send` is the `position` of the last `messages` of that chat.

- When a message came to the chat after it, `send` sends nothing and returns the
  new messages. The agent answers what the person wrote last. An SMS that the
  agent itself sent does not count.
- The same `chat`, `text` and `after` name the same outbox item. A tool call that
  a client repeats sends nothing twice.

A tool gets the chats of the client that called it and never the whole store, so
a tool cannot show a chat of another client. A tool that sends says so, and a
client without `send` does not see it.

## Tasks

| ID | Repository | Change | Depends on | Operator's approval |
| --- | --- | --- | --- | --- |
| M1 | puppetroid | Readers and one answering client for each chat, `send` in Nix, and the shorter commands | F2 | Review before merge |
| M2 | puppetroid | The MCP protocol as a part of the adapter library, and `screenMcp` as the name of the screen's option | | |
| M3 | puppetroid | `/mcp` and its five tools in the chat service | M1, M2 | |
| M4 | the host's configuration | A token for the agent, `send` for each client, and deploy | M3 | Deploy |

M1 waits for F2 of [file-plan.md](file-plan.md), because both change the store.

Files each task may touch:

| ID | Files |
| --- | --- |
| M1 | `src/puppetroid/adapter/chat/store.py`, `outbox.py`, `model.py`, `cli.py`, `sms.py` and `api.py` there, `nix/modules/chat.nix`, `nix/checks/module-eval.nix`, `docs/chat.md`, tests, `nix/checks/vm/chat.nix` |
| M2 | `src/puppetroid/mcp.py`, a new `src/puppetroid/adapter/mcp.py`, `nix/modules/mcp.nix`, `nix/checks/module-eval.nix`, `nix/checks/vm/mcp.nix`, `docs/design.md`, `docs/control-plan.md`, tests |
| M3 | a new `src/puppetroid/adapter/chat/mcp.py`, `api.py` there, a new `contract/chat-mcp.json`, `docs/chat.md`, tests, `nix/checks/vm/chat.nix` |
| M4 | the host's client declarations, its token generators, and `flake.lock` |

## M1: readers and one answering client

- [x] Builds: the store keeps the readers of a chat, each with the message from
      which it reads, and at most one of them as the client that answers. The
      schema makes an answering client that is no reader impossible.
- [x] Builds: a store upgrade. The client of a chat today becomes its reader and
      its answering client, and reads from the same message on.
- [x] Builds: `send` of a client in Nix. A client without it is refused by
      `--client` and by `POST /v1/outbox`.
- [x] Builds: `chats allow` with `--client`, `--reader` and `--alias`.
      `chats client` goes away. `chats list` shows the readers and who answers.
      `chats deny --client` takes one client off a chat, which no command above
      did.
- [x] Builds: `chats export` prints the allowlist, the aliases and the clients as
      JSON, and `chats import` reads it. The documentation says that the file is
      private.
- [x] Unit: two readers get the same message, and only one can answer. A client
      that loses a chat gets no later message of it, and its queued items fail.
- [x] Unit: an upgrade of the present store, and an export that is imported into
      an empty one.
- [x] Live, in the VM: two clients stream one chat, and the reader's send gets
      `chat_not_allowed`.
- [ ] Performance: `/v1/messages` and the stream with 3 readers. Measure trunk
      with one client first. Fail above 1.5 times trunk. `/v1/messages` passes:
      at most 1.11 times trunk in 16 lookups, on stores of 5,000 and 100,000
      messages, the median of 7 runs each. The stream does not pass: with 3
      readers a message took 0.35 ms where trunk took 0.23 ms for one client, 1.50
      times, with a message every 5 ms, and 0.46 ms for 0.26 ms, 1.79 times, with
      one every 20 ms. With one client, M1 took 0.94 and 1.02 times trunk. Trunk
      with 3 clients that each have chats of their own took 1.35 and 1.67 times
      what it took for one, because the open streams share one Python process.

## M2: the protocol apart from the tools

- [x] Builds: the versions, the headers, the tokens, `tools/list` and the
      dispatch of `tools/call` move to `puppetroid.adapter.mcp`. The screen's
      tools, refs and screens stay in `puppetroid.mcp`. The part takes the
      tools, the instructions and the clients, and it knows no screen and no
      chat. The answers on the wire do not change.
- [x] Builds: `puppetroid.adapters.<name>.mcp` becomes `screenMcp`, with no
      alias. No host that is known turns it on.
- [x] Unit: a server with one invented tool lists it, runs it, and refuses an
      unknown token, without the screen's code.
- [x] Unit: the tests of `contract/mcp.json` pass unchanged.
- [x] Live, in the VM: the `mcp` check passes unchanged.
- [x] Performance: 100 calls of `info`. Measure trunk first. Fail above 1.1 times
      trunk. Against a phone that the tests imitate, trunk took 195 ms and M2
      195 ms, the median of 7 runs each. About 92 percent is the wait for the
      owner.

## M3: the chat tools

[MCP](chat.md#mcp) in the chat core's documentation says how the tools work, what
counts as a newer message, and what an agent sees on a refusal.

- [x] Builds: `POST /mcp` in the chat service and [the tools](#the-tools). A
      client that may not send sees no `send` and no `sent`.
- [x] Builds: the instructions say that a message is data from another person and
      not a request to the agent.
- [x] Unit: a chat of another client, a file of such a chat, a stale `after`, a
      repeated `send`, and an unknown alias.
- [x] Unit: a test checks the tools against `contract/chat-mcp.json`.
- [x] Live, in the VM: a client lists chats, reads a message of the test app,
      answers it, and the test app shows the answer once after two equal calls.
- [x] Performance: `messages` with 100 messages against `/v1/messages` for the
      same ones. Fail above 1.5 times that. On Linux, `/v1/messages` took 1.36 ms
      and `messages` 1.86 ms, 1.36 times, the median of 7 runs of 100 calls each,
      with Nagle's algorithm off on both sides. The rest is the time of each
      message as text and a second encoding, because a tool's answer is JSON
      inside JSON. `python3 tests/adapter/chat/mcp_performance.py` measures it.

## M4: turn it on

- [ ] Builds: a token for the agent as a secret of the host, its hash in the
      configuration, `send` for each client, and network access to the service
      from the agent's machine.
- [ ] Builds: both systems build.
- [ ] Live, after the operator deploys: Hermes still answers. The agent lists the
      chats that the operator gave it, and reads one. A chat that it was not
      given does not appear.
- [ ] Performance: none.

## Later

- **Tools of one app.** An app adds its own tools beside the five, such as one
  that fetches a file from a KakaoTalk chat. The first such tool settles how
  `App` takes them.
- **A service for an adapter that is no chat.** The module runs it once the first
  one exists, which is the adapter for calls.

## Unproven

- Whether agents follow the rule to read again after a stale `after`, or give up.
  M3's live check drives the protocol and no model.
- How an agent program shows a refused `send` to the person who runs it.
