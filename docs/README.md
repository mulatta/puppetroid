# Documentation

puppetroid manages Android phones as part of a host's infrastructure. A guide
says how to do one thing. The design says how puppetroid works and why. A plan
says what is left.

## Guides

- [Set up a host and a phone](guide/host-and-phone.md)
- [Pair the audio link](guide/audio-link.md)
- [Run a chat service](guide/chat-service.md)
- [Read and answer KakaoTalk chats](../src/puppetroid/adapter/kakaotalk/README.md)
- [Run the call service](guide/call-service.md), with
  [an example client](guide/calls-client.py)
- [Write a program that talks on calls](guide/calls-line.md), with
  [an example program](guide/calls-line.py)
- [Write an adapter with a macro](guide/write-an-adapter.md)

## Design

Start with [the overview](design/overview.md) and
[the trust boundary](design/boundary.md).

| Page | Subject |
| --- | --- |
| [The declaration](design/declaration.md) | The options of a device and of a host |
| [Reconcile](design/reconcile.md) | What a run reads from the phone, how it applies the difference, and what it records |
| [The owner](design/owner.md) | The process that owns the phones, its socket, and who may call which op |
| [The write turn](design/write-turn.md) | How one party at a time writes a phone |
| [The screen](design/screen.md) | The phone ops, the grants of a macro, the apps of an adapter, and the uiautomator server |
| [Media and SMS](design/messages.md) | The files of a notification's message, and the SMS ops |
| [Files and shares](design/share.md) | How an adapter hands a file to an app, and what it has to wait for |
| [Calls](design/calls.md) | The call ops, the audio of a call, and the dialer role |
| [The audio link](design/audio-link.md) | The Bluetooth link that carries the audio of a call, and its bond |
| [The companion](design/companion.md) | The app on the phone, and locking on unplug |
| [The audit](design/audit.md) | What the owner records, and how to check the record |
| [Adapters](design/adapters.md) | The duties of an adapter, its registration, and its tests |
| [The rights of an adapter](design/adapter-rights.md) | Why a macro's rights work as they do |
| [The gateway](design/gateway.md) | The network port of the persons and agents with a token |
| [MCP through the gateway](design/mcp.md) | How an agent reads and drives the screen |
| [The chat core](design/chat.md) | The store, the API and the MCP tools of a chat adapter |
| [How the call service works](design/call-service.md) | Who ends a call, and how the service is built |
| [What each step of the calls proved](design/call-trials.md) | The finished steps of the calls, with their checks |
| [CLI](design/cli.md) | The program for a person or an agent with a token, and the program of the host |
| [Package](design/package.md) | The packages, the units and the udev rule |

## Reference

The reference is generated from the contract files and from the NixOS module.

- [The NixOS options](reference/options.md)
- [The owner's ops](reference/owner.md)
- [The API of the gateway](reference/gateway-api.md)
- [The call API](reference/calls-api.md)
- [The API of the voice program](reference/voice-api.md)
- [The chat API](reference/chat-api.md)
- [The chat tools over MCP](reference/chat-mcp.md)
- [The screen tools over MCP](reference/mcp.md)

## Plans

- [The roadmap](plan/roadmap.md) gives the order of what is left.
- [Not built yet](plan/not-built.md) and [Handoff](plan/handoff.md) hold the
  parts that are designed and not built.
- [Open decisions](plan/open-decisions.md)
- [Calls answered by an agent](plan/calls.md) and
  [an API for calls](plan/call-api.md)
- [Chats over MCP](plan/chat-mcp.md)
- [Scripts and agents on the phone](plan/screen.md)
- [A token for every client](plan/client-tokens.md)

## Beside this directory

- [`contract/`](../contract/README.md) holds what the two sides of each link
  agree on.
- [`hermes/`](../hermes/README.md) holds the Hermes plugin for the chat API, and
  [`hermes/call/`](../hermes/call/README.md) the one that places and answers calls.
