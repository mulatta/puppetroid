# The rights of an adapter: why it works this way

An adapter states what it may do in one file beside its code, and the owner
holds each lease of a macro to what the file grants.
[The adapter's file](adapters.md#the-adapters-file) describes the file,
[A macro](adapters.md#a-macro) the functions, and
[The screen of a macro](screen.md#the-screen-of-a-macro) what the owner checks
and what a grant does not stop. [Write an adapter with a macro](../guide/write-an-adapter.md)
leads through it. This page holds the reasons and what nobody has proved.

## Decisions

The operator made the first two.

- **The permission of a macro was built before an adapter needs it.** No
  adapter has a macro yet.
- **The screen is a capability, not a claim.** A claim is exclusive, and several
  adapters may share the screen. A grant is therefore not a claim.

The operator has read the rest and has not confirmed each point.

- **The owner enforces, and the adapter composes.** A macro is a Python function
  that calls the ops one by one, so
  [one function is one op](screen.md#decisions). A permission on the macro
  alone would not say what it taps.
- **One function decides, and it is plain Python.** Roles, claims and grants are
  allowlists already. A policy language would state the same rights a second
  time, and the owner would still have to read the phone to answer its
  questions. Look at one again when rights must change without a deploy, or when
  they depend on time or counts.
- **A lease uses one grant.** A macro that fetches a file cannot tap the send
  button that another macro of the same adapter may tap.
- **The adapter's file states the rights, and the host's configuration puts them
  in force.** The owner reads its own config only. A running adapter cannot
  change what it may do. An update of an adapter can ask for more, so
  `puppetroid access` shows the rights that are in force, and with `--config`
  those of a config that is not deployed yet.
- **The IDs in the file stay short up to the owner.** The owner puts the app's
  package in front, because the fake owner of the tests reads the file without Nix.
- **MCP and the CLI keep the whole screen.** The limit on dangerous actions stays
  deferred for them.
- **The chat allowlist stays apart.** It changes while the adapter runs, and it
  names chats, which the owner does not know. See
  [the chat core](../guide/chat-service.md#chats-senders-aliases-and-clients).

## Unproven

- Whether the IDs of KakaoTalk's nodes stay the same after an update. A grant
  whose ID is gone fails closed: the tap finds no node.
- Whether an app draws a button without a resource ID that a macro needs. Such a
  button cannot be granted. KakaoTalk's `더보기` in its share menu had no
  checked ID.
