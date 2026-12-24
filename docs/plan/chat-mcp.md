# Plan: chats over MCP

Every chat service serves its chats to agents at `/mcp`.
[MCP](../design/chat.md#mcp) in the chat core's documentation describes the tools, who may
use them, and why. No agent has a token for it yet. This plan holds the task that
turns it on. See [the roadmap](roadmap.md) for its place among the others.

## M4: turn it on

M4 changes the host's configuration and nothing in this repository. The operator
deploys it and gives the agent its chats with `chats allow`.

- [ ] Builds: a token for the agent as a secret of the host, its hash in the
      configuration, `send` for the client, and network access to the service from
      the agent's machine.
- [ ] Live, after the operator deploys: Hermes still answers. The agent lists the
      chats that the operator gave it, and reads one. A chat that it was not
      given does not appear.

## Later

- **Tools of one app.** An app adds its own tools beside the five, such as one
  that fetches a file from a KakaoTalk chat. The first such tool settles how
  `App` takes them.

## Unproven

- Whether agents follow the rule to read again after a stale `after`, or give up.
  The check in the VM drives the protocol and no model.
- How an agent program shows a refused `send` to the person who runs it.
