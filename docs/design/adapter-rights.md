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

- **The permission of a macro was built before an adapter needs it.** The first
  grant is the one of the KakaoTalk adapter, for
  [files](chat.md#an-app-that-takes-files). It lists no node to tap or fill.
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
  `puppetroid access` shows the rights that are in force, and `puppetroid-owner access --config`
  those of a config that is not deployed yet.
- **The IDs in the file stay short up to the owner.** The owner puts the app's
  package in front, because the fake owner of the tests reads the file without Nix.
- **An agent has a list of apps, and the CLI keeps the whole screen.** The
  operator decided this. Without the list, an agent could open the messenger and go
  around the allowlist of chats. The owner enforces the list, so a fault in
  [the gateway](gateway.md) opens no other app. The list limits which apps the
  agent reaches. What it does inside one is not limited, and the limit on
  dangerous actions stays deferred. See
  [The apps of an adapter](screen.md#the-apps-of-an-adapter).
- **A host has to write the list or `"all"`.** A default of the whole screen would
  open the messenger on a host that never thought of it.
- **The chat allowlist stays apart.** It changes while the adapter runs, and it
  names chats, which the owner does not know. See
  [the chat core](../guide/chat-service.md#chats-aliases-and-clients).

## Unproven

- Whether the IDs of an app's nodes stay the same after an update. A grant
  whose ID is gone fails closed: the tap finds no node.
- Whether an app draws a button without a resource ID that a macro needs. Such a
  button cannot be granted.
