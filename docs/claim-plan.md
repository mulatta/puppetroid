# Plan: one adapter acts on each channel

At the end, several adapters of a device may read the same inbound channel,
and only one of them may act on it. The channels are the notifications of one
app, the SMS of the device, and the calls of the device. An adapter that
answers KakaoTalk and an adapter that only summarises KakaoTalk both read its
notifications. Only the first may reply to one. The right to act on a channel
is a claim. An adapter declares its claims in Nix, beside its `requires`.

Two places enforce a claim, and the adapter library is neither of them. Nix
evaluation fails when two adapters of one device claim the same channel. The
owner's gate refuses an op that acts on a channel from an adapter that does
not hold the claim, and the audit records the refusal. A rule in the library
would not stop an adapter that does not use the library.

```text
 adapter kakaotalk ─┐  claims notifications/com.kakao.talk
                    ├─▶ owner.sock ─▶ gate ─▶ reply runs
 adapter summary ───┘  claims nothing      └─▶ reply refused, and recorded
   both read the notifications of com.kakao.talk
```

L1, L2 and L5 are built. L3 and L4 are planned, and so is every part of
them that this document describes as the owner's, the module's or the
contract's behaviour.

## Decisions

The operator made these. The plan does not reopen them.

- **Reading stays shared.** Any number of adapters of a device may read a
  channel, as they do today. Only the right to act on a channel is
  exclusive, and that right is a claim.
- **Three kinds of claim.** The notifications of one app are claimed per
  package. The SMS of a device and the calls of a device are each one claim.
  A claim is therefore the pair of a device and a channel, or for
  notifications the triple of a device, `notifications` and a package.
- **One rule for every channel.** One mechanism covers all three kinds. A
  new channel adds a kind of claim and the ops that need it, not a new
  mechanism.
- **Nix and the owner enforce it.** Nix evaluation fails when two adapters
  of one device claim the same channel. The owner's gate, the function
  `decide` in `src/puppetroid/adapter/access.py`, refuses an op that acts
  from an adapter that does not hold its claim. The owner passes it who may
  call each op, from `contract/owner.json`.
- **The operator's CLI is not subject to claims.** A person who sends by
  hand means to, even when an agent covers the same chat. Claims bind
  adapter peers only. See [The operator's send](#the-operators-send) for
  what that covers today.
- **The screen is a capability, not a claim.** An adapter drives the
  screen only when its `requires` sets `screen = true`. Any number of
  adapters of a device may set it, and the write turn orders them. The CLI
  keeps the screen ops without it. See
  [L5](#l5-only-an-adapter-with-the-screen-capability-leases).

The plan adds these from the code, and the operator has not confirmed them.

- **A claim is a key, written the same way everywhere.** The keys are
  `sms`, `calls`, and `notifications/<package>`, such as
  `notifications/com.kakao.talk`. The device is the adapter's own
  `device`. The module option, the owner's config, the gate's error and
  the audit record all use this one form. See [The claim](#the-claim).
- **A claim implies the matching read requirement.** See
  [A claim implies its read requirement](#a-claim-implies-its-read-requirement).
- **`notifications.act` needs the claim, as `notifications.reply` does.**
  An action such as "mark as read" changes the app's state, and the sender
  of a KakaoTalk message may see it. See [Which ops act](#which-ops-act).
- **The owner learns a notification's package from the feed.** It keeps,
  for the session of the companion link that is up, the package of each
  key that the companion posted and has not removed. It does not read the
  package from the request, and it does not parse it from the key.
  Android's key format holds the package today, and it is no part of the
  contract.
- **The protocol version stays.** A claim changes no request and no
  result on the wire. An adapter built for this version is refused or
  admitted by the host's config, which the version cannot describe. A
  version bump would make every adapter fail at `hello` until it is
  rebuilt, including the adapters that act on nothing. L2 adds this
  reasoning to the version rule in `contract/README.md`.

## What the code does today

Read at `7d9eb1a`, the merge of K1. G0 of
[access-plan.md](access-plan.md#g0-one-function-decides) has since moved
`Connection.roles` and `Connection.admit` into the function `decide`.

- `requires` is a NixOS module in the shape of a device. The module merges
  every adapter's `requires` into the declaration of its device, so two
  adapters that give one item the same value pass, and two that give
  different values fail. `requires.sms = true` from two adapters is
  therefore legal, and the merge cannot express "only one of them".
- The owner's config, written by `nix/modules/default.nix`, holds each
  adapter's `requires` as a device of its own: `notifications` is a list
  of packages, and `sms` and `calls` are booleans. `config.py` parses it
  into `Desired` of `model.py`, and `Adapter` holds `device`, `user` and
  `requires`.
- `Connection.roles` gives an adapter the role `notifications` when its
  `requires` names any app with `notifications`, `sms` when it sets `sms`,
  and `calls` when it sets `calls`, if its device has a companion.
  `admit` compares the roles with the op's `peers` in the contract. No
  handler checks the peer again.
- The roles are per channel kind, not per package. An adapter that reads
  the notifications of one app may call `notifications.reply` with the key
  of another app's notification, and the companion runs it. The feed sends
  an adapter only the packages it reads, so the adapter has to guess the
  key. Claims close this as well.
- `notifications.reply` and `notifications.act` name a notification by
  `session` and `key`. The owner forwards both to the companion. The feed
  holds an event until every reader acknowledged it, and then drops it, so
  the owner today keeps no package for a key that an adapter replies to
  later.
- `call.answer` makes the caller the holder of the call. `call.end` checks
  no holder, so any adapter with `requires.calls` ends any call.
  [call-plan.md](call-plan.md) says that Nix evaluation fails on a second
  adapter that requires `calls`. K1 did not build that check.
- A refused request answers `{"id": …, "ok": false, "error": "<text>"}`,
  and `Connection.handle` writes an `op` record whose `result` is
  `error: <text>`. The adapter library raises `Refused` with the text, and
  the chat core ends an outbox item that met `Refused` as `failed` with the
  reason `refused`.
- The adapters that act today:
  - In this repository, the adapter `sms` of `nixosModules.sms`, which
    sets `requires.sms` and calls `sms.send`.
  - In the VM checks, the test adapters of `notifications` and `lock`,
    which reply to the test app with `nix/checks/vm/helpers/test-adapter.py`,
    the chat adapter `invented` of `operators`, which replies to the test
    app, the adapter `agent` of `calls` with
    `nix/checks/vm/helpers/calls-adapter.py`, and the adapter `texts` of
    `sms` with `nix/checks/vm/helpers/sms-adapter.py`. The check `sms`
    runs `texts` and the adapter `sms` on one device, and both send.
  - In puppetroid-adapters, the adapter `kakaotalk`, whose `nix/module.nix`
    sets `requires.apps."com.kakao.talk".notifications`. Its Hermes plugin
    is a client of the adapter's API and no adapter of the owner.

## The claim

An adapter declares its claims in a new option, `claims`, a list of keys.

```nix
puppetroid.adapters.kakaotalk = {
  device = "phone";
  claims = [ "notifications/com.kakao.talk" ];
};
puppetroid.adapters.sms.claims = [ "sms" ];
puppetroid.adapters.agent.claims = [ "calls" ];
```

- The option's type accepts `sms`, `calls`, and `notifications/` followed
  by a package name. Any other string fails evaluation by type.
- For each device, the module groups the claims of the adapters of that
  device. A key that two adapters claim fails an assertion that names both
  adapters, the key and the device. The same key on two devices passes.
- The module writes each adapter's claims into the owner's config as a
  sorted list, `"claims": ["notifications/com.kakao.talk"]`, beside
  `requires`.
- `config.py` parses the list into `Adapter.claims`, a frozen set of keys.
  It refuses a key outside the three forms, a key that two adapters of one
  device claim, and a key whose read requirement the adapter's `requires`
  lacks. The module never writes such a config. The owner checks it
  because a config can be written by hand, and it keeps the last good
  config on any `ConfigError`, as it does today.

`requires` stays as it is. A claim is not device state: it changes nothing
on the phone, and its rule is the opposite of the merge. So it is an option
of the adapter, next to `requires`, and not a field inside it.

### A claim implies its read requirement

A claim of `sms` sets `requires.sms = true`, a claim of `calls` sets
`requires.calls = true`, and a claim of `notifications/<package>` sets
`requires.apps.<package>.notifications = true`. The module adds these to
the adapter's `requires` before it merges `requires` into the device, so
the owner's config shows them in both places.

The alternative is an evaluation failure for a claim without its
requirement. The plan prefers the implication for these reasons:

- The ops that act already need the read role. A claim without
  `requires.sms` would pass evaluation and be refused by every `sms.send`,
  which helps no one.
- A claimant has to read the channel to know what to act on: the key of a
  notification, the number of an SMS, the ID of a call.
- The adapter writes one line per channel. With the failure, every
  claimant would write the same fact twice.

The implication sets no `state` for an app. An adapter that needs the app
installed says so in `requires`, as today. A `requires` that sets the same
item to `false` fails the merge, as two different values do today.

## Which ops act

The contract gains one field, `claim`, on each op that acts. Its value is
the kind of claim: `sms`, `calls`, or `notifications`. For `notifications`
the key is `notifications/<package>`, where the package is the one of the
notification that the request's `session` and `key` name, as the owner saw
it posted. An op without `claim` needs no claim.

| Op | Acts | `claim` | Why |
| --- | --- | --- | --- |
| `hello`, `device.wait_ready`, `health.report` | No | | They touch no channel |
| `notifications.subscribe` | No | | Reads |
| `notifications.ack` | No | | Moves the adapter's own place in the feed. The companion hears an acknowledgement only once every reader has given one |
| `notifications.media` | No | | Reads |
| `notifications.reply` | Yes | `notifications` | Sends a text into the app |
| `notifications.act` | Yes | `notifications` | Runs an action of the app, such as marking a chat as read |
| `sms.read`, `sms.subscribe` | No | | Read |
| `sms.send` | Yes | `sms` | Sends an SMS |
| `call.subscribe` | No | | Reads |
| `call.answer` | Yes | `calls` | Takes a call |
| `call.end` | Yes | `calls` | Ends or declines a call |
| `lease.open`, `lease.close`, `app.start`, `screen.*`, `input.*` | On the screen | | The write turn orders the screen, and from L5 the capability `screen` decides who may lease it. See [L5](#l5-only-an-adapter-with-the-screen-capability-leases) |
| `device.*`, `audit.*` | For the CLI only | | The CLI is not subject to claims |

`call.audio` of K4a of [call-plan.md](call-plan.md) goes to the adapter that
holds a call, and needs the claim `calls` too, because it speaks to the other
party. The gate then also refuses an adapter that held the call and lost the
claim at a reload.

### The gate

The gate is the function `decide` in `src/puppetroid/adapter/access.py`,
which `Connection.answer` in `src/puppetroid/socket.py` calls for each
request. It takes the request's arguments as well as its op. After the check
of the roles, for an adapter peer and an op with `claim`, it works out the key
and refuses the op unless the adapter's `claims` hold it. It does no I/O, and
the owner passes in the lookup of the packages.

- For `sms` and `calls` the key is the kind itself.
- For `notifications`, `decide` refuses a `session` or a `key` that is no
  string, and looks up the package of that key in the map of the device's
  companion.
  - When the companion link is down, `session` is not the session of the
    link that is up, or the map does not hold the key, the owner cannot name
    a package. `decide` lets the op through and names no claim. The handler
    answers `not_connected`, `session_ended`, or `unknown_key`, and sends
    nothing to the phone. An adapter that holds the claim gets the same
    answer.
- A `cli` peer passes without a check of claims. No op that acts lists
  `cli` today.

The companion object keeps the package of each posted key in a map for the
session of the link that is up. A `removed` event deletes the key, and a
link with a new session starts an empty map. The map holds at most the
notifications that the phone shows.

The owner gives the gate the adapter's claims at each request. After a
reload that moves a claim, the next op meets the new claims. An op that
already passed the gate runs to its end.

### The refusal on the wire

A refusal is an error, as a refused role is today. The text names the
adapter and the key, so an operator who reads an outbox item or a journal
line knows what is missing.

```json
{"id": 12, "ok": false, "error": "adapter 'summary' holds no claim notifications/com.kakao.talk"}
{"id": 13, "ok": false, "error": "adapter 'texts' holds no claim sms"}
```

The error does not name the adapter that holds the claim. The refused
adapter does not need it, and the operator reads it from the config.

The library raises `Refused` with this text, as it does for a refused role.
The chat core already ends such an outbox item as `failed` with the reason
`refused`, so a chat adapter needs no change to report it.

### The record of a refusal

Each record of an op with `claim` gains a field `claim`, the key that the
op needed. A refused op's record also carries the error in `result`. An op
for which the owner could not name a package, such as one with a stale
session, has no `claim` field. The values below are made by hand.

```json
{"id":3120,"time":1800000000.000,"prev":"sha256:…","kind":"op","peer":"adapter:summary","device":"phone","op":"notifications.reply","args":{"session":"s1","key":"h:5be0…","action":0,"text":"h:91aa…","text_len":12},"result":"error: adapter 'summary' holds no claim notifications/com.kakao.talk","ms":0,"claim":"notifications/com.kakao.talk"}
{"id":3121,"time":1800000000.412,"prev":"sha256:…","kind":"op","peer":"adapter:kakaotalk","device":"phone","op":"notifications.reply","args":{"session":"s1","key":"h:5be0…","action":0,"text":"h:0c47…","text_len":9},"ref":"outbox:88","result":"executed","ms":398,"claim":"notifications/com.kakao.talk"}
```

The package is recorded in clear. It names an app, not a person, and
`app.start` records its package in clear today. The key and the text keep
their audit rules.

### The operator's send

`puppetroid <adapter> send` puts an item with the client `@cli` in the
adapter's outbox, and the adapter's service sends it over the adapter's
own connection. The owner sees the adapter as the peer and `outbox:<id>`
as the `ref`, as [chat-plan.md](chat-plan.md) describes. The adapter writes
both the client and the `ref`, so the owner cannot trust them to exempt an
item from a claim.

So, once L2 lands:

- Through an adapter that holds the claim, the operator's send works as
  today.
- Through an adapter that reads the channel without the claim, the
  operator's send is refused like the adapter's own, and the item ends
  `failed` with the reason `refused`.
- A request that reaches the owner as a `cli` peer is never refused for a
  claim. No op that acts accepts a `cli` peer yet. Whether one should is
  the open question of [control-plan.md](control-plan.md#open), and
  [Open](#open) carries it.

## Order

| ID | Repository | Change | Depends on | Operator's approval |
| --- | --- | --- | --- | --- |
| L1 | puppetroid | The `claims` option, its evaluation check, the config, and the claims of this repository's adapters | | No |
| L2 | puppetroid | The gate, the contract's `claim`, the record's `claim`, and the VM scenarios | L1 | Review before merge: it changes what adapters may do |
| L3 | puppetroid-adapters | `kakaotalk` claims `notifications/com.kakao.talk` | L2 | Yes: every push to puppetroid-adapters |
| L4 | dots | Lock puppetroid at L2 or later and puppetroid-adapters at L3, and deploy | L2, L3 | Yes: the operator locks and deploys |
| L5 | puppetroid | The peer `screen`, `requires.screen`, and the test adapters that lease | L2 | Review before merge: it changes what adapters may do |

```text
 trunk ─▶ L1 ─▶ L2 ─┬────────▶ L4 (dots: lock both, deploy once)
                    ├─▶ L3 ──┘
                    └─▶ L5 (the screen as a capability)
```

L1 branches from trunk. L2 waits for L1, because the gate reads the claims
that L1 parses. L3 needs the option of L1 to evaluate. It waits for L2 as
well, so that its VM check runs under the gate and the lock it moves to
already enforces claims. L4 waits for both. L5 waits for L2, because it
adds a peer to the gate that L2 changes, and it does not wait for L3 or L4.

Nothing that is deployed stops replying at any step:

- L1 alone changes no answer of the owner. A host that deploys it gets the
  option and the check, and no adapter is refused.
- L2 refuses the KakaoTalk adapter until that adapter claims its channel.
  The host therefore takes L2 only in L4, in the same deploy as L3.
- The SMS adapter of this repository gets its claim in L1, before the gate
  exists.
- L5 refuses `lease.open` to an adapter without `requires.screen`. No
  adapter that a host runs opens a lease: the KakaoTalk adapter never calls
  `lease.open`, and neither do the SMS adapter and the chat core of this
  repository. A host can therefore take L5 with any later lock.

Files each PR may touch:

| ID | Files |
| --- | --- |
| L1 | `nix/modules/default.nix`, `nix/checks/module-eval.nix`, `flake.nix`, `src/puppetroid/config.py`, a new `tests/test_claims_config.py`, the adapter declarations of `nix/checks/vm/notifications.nix`, `lock.nix`, `operators.nix`, `calls.nix` and `sms.nix`, `docs/design.md` |
| L2 | `src/puppetroid/socket.py`, `src/puppetroid/companion.py`, `src/puppetroid/audit.py`, `contract/owner.json`, `contract/README.md`, `tests/test_contract_owner.py`, a new `tests/test_claims.py`, `nix/checks/vm/notifications.nix`, `sms.nix`, `calls.nix`, `nix/checks/vm/helpers/test-adapter.py`, `sms-adapter.py`, `calls-adapter.py`, `docs/design.md`, `docs/call-plan.md`, this plan |
| L3 | in puppetroid-adapters: `nix/module.nix`, `nix/module-eval.nix`, `nix/module-test.nix`, `flake.lock`, `kakaotalk/docs/design.md` |
| L4 | in dots: `flake.lock`, and the host's adapter declarations if one of them acts without a claim |
| L5 | `nix/modules/default.nix`, `nix/checks/module-eval.nix`, `src/puppetroid/model.py`, `src/puppetroid/config.py`, `src/puppetroid/socket.py`, `contract/owner.json`, `contract/README.md`, `tests/test_contract_owner.py`, the tests that lease as an adapter, `nix/checks/vm/lease.nix`, `calls.nix`, `docs/design.md`, `docs/control-plan.md`, this plan |

## L1: claims in Nix and in the config

L1 proves that a claim can be declared, that two claims of one key fail
evaluation, and that the owner reads the claims. It does not change what
the owner answers, so it proves nothing about the gate.

- [x] Depends on: nothing.
- [x] Builds: the option `puppetroid.adapters.<name>.claims`, a list of
      keys as [The claim](#the-claim) describes, empty by default.
- [x] Builds: the read requirement of each claim, added to the adapter's
      `requires` before the merge into the device.
- [x] Builds: an assertion per device and key that fails when two adapters
      claim the key. Its message names the device, the key and both
      adapters.
- [x] Builds: `claims` of each adapter in the owner's config, sorted and
      without duplicates.
- [x] Builds: `Adapter.claims` in `config.py`, with a `ConfigError` for a
      malformed key, a key that two adapters of one device claim, and a
      key without its read requirement.
- [x] Edits: `nixosModules.sms` in `flake.nix` claims `sms`, in place of
      its `requires.sms = true`.
- [x] Edits: the test adapters that act claim their channel: `test` of
      `notifications` and of `lock` claim `notifications/<the test app>`,
      `invented` of `operators` claims the same, and `agent` of `calls`
      claims `calls`. In `sms`, the adapter `sms` claims `sms` through its
      module, and `texts` keeps `requires.sms` without a claim.
- [x] Edits: `docs/design.md`, the `claims` row of
      [Adapter options](design.md#adapter-options), marked as enforced by
      evaluation only until L2.
- [x] Unit: `config.py` reads the claims of a hand-written config, and
      refuses each of the three bad configs with a message that names the
      adapter and the key.
- [x] Unit, in `nix/checks/module-eval.nix`:
  - Two adapters of `phone1` that claim `notifications/com.example.messenger`
    fail with the one expected assertion message.
  - The same claim by adapters of two devices passes.
  - Two adapters that claim different packages of one device pass.
  - Two adapters with `requires.sms = true`, one of which claims `sms`,
    pass.
  - A claim of `sms` alone gives `requires.sms = true` in the adapter's
    config and `sms = true` on the device. A claim of
    `notifications/com.example.messenger` puts the package in both
    `notifications` lists.
  - A claim of `calls` beside `requires.calls = false` fails evaluation.
  - `claims = [ "mail" ]` fails evaluation.
- [x] Live: none. L1 changes no answer of the owner. The VM checks that L1
      edits still pass unchanged, which shows that the implied requirements
      equal the ones the checks wrote by hand.
- [x] Measure: none.

## L2: the gate refuses an adapter without the claim

L2 proves, on the Android 14 emulator, that two adapters read one channel
and only the claimant acts on it, for each of the three kinds. It does not
prove anything on the real phone, and it does not cover the screen.

- [x] Depends on: L1.
- [x] Builds: `claim` on `notifications.reply`, `notifications.act`,
      `sms.send`, `call.answer` and `call.end` in `contract/owner.json`, and
      the field's description in `contract/README.md`, with the sentence on
      the protocol version from [Decisions](#decisions).
- [x] Builds: the package map of the companion object, filled by `posted`,
      emptied by `removed` and by a new session.
- [x] Builds: the claim check in the gate, as [The gate](#the-gate)
      describes, with the errors of
      [The refusal on the wire](#the-refusal-on-the-wire).
- [x] Builds: the field `claim` of `OpRecord`, and its rule in the audit
      section of `docs/design.md`.
- [x] Edits: `docs/design.md`, the sections on the socket, the SMS ops and
      the call ops, to say who may act. The `claims` row loses "evaluation
      only".
- [x] Edits: `docs/call-plan.md`, the lines that point to this plan, to
      say that the gate enforces one claimant, and this plan, to mark L1
      and L2 built.
- [x] Unit, against the fake companion: an adapter that reads
      `com.example.messenger` without the claim gets the claim error from
      `notifications.reply` and `notifications.act`, and the fake
      companion receives no message for either. The claimant's reply
      reaches it.
- [x] Unit: a key that the companion never posted in the current session,
      and a key that it removed, are refused with the second error. A stale
      session answers `session_ended`, and a link that is down answers
      `not_connected`, to the claimant and to the other adapter alike.
- [x] Unit: `sms.send`, `call.answer` and `call.end` refuse an adapter with
      the read requirement and without the claim. `notifications.subscribe`,
      `notifications.ack`, `notifications.media`, `sms.read`,
      `sms.subscribe` and `call.subscribe` still answer it.
- [x] Unit: a reload that moves a claim from one adapter to another
      applies to the next request of each.
- [x] Unit, in `tests/test_contract_owner.py`: each op with `claim` refuses
      its example from a peer that has the role and lacks the claim, and
      answers it from a peer that holds the claim. Each refusal writes one
      record with `claim` and the error. A `claim` value outside the three
      kinds fails the test.
- [x] Live, in the VM check `notifications`: a second adapter `reader`
      requires the test app's notifications and claims nothing. The test
      app posts one notification. Both adapters receive it. `reader` sends
      `notifications.reply` with the text `reader-reply` and gets the claim
      error. `test` replies with its Korean text `답장 확인` and gets
      `executed`. Passes when the test app's log holds that reply once and
      no other, and the audit holds one refused record of
      `adapter:reader` and one executed record of `adapter:test`, both with
      `claim` set to `notifications/<the test app>`.
- [x] Live, in the VM check `sms`: `texts` keeps reading and its
      `sms.send` gets `adapter 'texts' holds no claim sms`. Passes when no
      row with the text `puppetroid sent` reaches the phone's store within
      10 seconds, the refused record names `adapter:texts`, and the reply
      through the API of the adapter `sms` is still `executed`. The first
      subtest of the check changes to this scenario, and its read-back of
      a sent row moves to the reply through the API.
- [x] Live, in the VM check `calls`: a second adapter `listener` requires
      `calls` and claims nothing. The console places a call. Both adapters
      get `ringing`. `listener`'s `call.answer` gets the claim error, and
      `agent`'s answer gets `executed` and then `active`. `listener`'s
      `call.end` on the active call gets the claim error. Passes when the
      call is still off hook and has no `ended` record 5 seconds after
      that refusal, the call ends with `why` `adapter` after `agent`'s own
      `call.end`, and the audit holds the two refused records of
      `adapter:listener`.
- [x] Live: every other VM check passes unchanged.
- [ ] Measure: the `ms` of `notifications.reply` records of the claimant
      in the check `notifications`, over 20 replies, first on trunk and
      then on L2. L2 fails when the median grows by more than 10 ms.

## L3: the KakaoTalk adapter claims its app

L3 proves that the KakaoTalk adapter still replies under the gate. It needs
the operator's approval to push, as every change to puppetroid-adapters does.

- [ ] Depends on: L2, and the operator's approval to push.
- [ ] Edits: `nix/module.nix` sets `claims` of the adapter `kakaotalk`
      to `[ "notifications/com.kakao.talk" ]`. Its `requires.apps."com.kakao.talk"` keeps `state` and the
      permission, and may drop `notifications = true`, which the claim
      implies.
- [ ] Edits: `flake.lock` moves the input `puppetroid` to L2's merge or
      later.
- [ ] Edits: `kakaotalk/docs/design.md` says that the adapter holds the
      claim and that a second adapter may read KakaoTalk without it.
- [ ] Unit, in `nix/module-eval.nix`: the owner's config holds
      `claims = [ "notifications/com.kakao.talk" ]` for `kakaotalk`, and a
      second adapter that claims the same key fails evaluation.
- [ ] Live, in the VM check `module-vm`: a reply through the adapter's
      API reaches the owner, and its record carries the claim. If that
      check has no phone and cannot reach `executed`, the live box moves to
      L4.
- [ ] Measure: none.

## L4: lock both and deploy once

L4 proves that the deployed host still replies with claims enforced. The
operator does it, because it changes dots and deploys the phone's host.

- [ ] Depends on: L2 and L3.
- [ ] Edits, in dots: `flake.lock` moves puppetroid to L2's merge or later
      and puppetroid-adapters to L3's merge, in one commit. The input
      `puppetroid` of puppetroid-adapters follows dots' own `puppetroid`,
      or both name the same revision, so one owner and one adapter library
      run on the host.
- [ ] Builds: the host's configuration evaluates. A failure that names two
      adapters is a duplicate claim in dots, and the operator picks the
      claimant.
- [ ] Live, on the host after the deploy, with the operator's approval:
      the operator sends a KakaoTalk message to the phone from another
      account, and the KakaoTalk adapter's reply arrives. Its record
      carries `claim` `notifications/com.kakao.talk`.
- [ ] Live: `puppetroid audit find` and the log stack show no refused
      record for `adapter:kakaotalk` or `adapter:sms` in the first day.
- [ ] Measure: none.

## L5: only an adapter with the screen capability leases

Today every adapter may open a lease and drive the whole screen of its
device: `lease.open`, `lease.close`, `app.start`, `screen.read`,
`screen.wait`, `input.tap`, `input.text`, `input.key` and `input.swipe`
list the peers `adapter` and `cli` in `contract/owner.json`. An adapter that
only reads notifications therefore has the screen as well. L5 moves these
nine ops from the peer `adapter` to a new peer `screen`. The peer `cli`
keeps them, so an operator's lease and `puppetroid run` do not change.

An adapter is the peer `screen` when its `requires` sets `screen = true`:

```nix
puppetroid.adapters.agent = {
  device = "phone";
  requires.screen = true;
};
```

The screen is a capability and not a claim, for these reasons:

- A device has one screen, and the write turn already lets one writer act
  on it at a time. Two adapters that both need the screen, such as a chat
  adapter that replies through it and the MCP adapter of R4 in
  [control-plan.md](control-plan.md#r4-an-mcp-adapter), take turns. A
  claim would let only one of them hold the screen at all.
- A claim keeps two adapters from acting on one inbound channel, so that
  one message does not get two answers. The screen has no inbound channel,
  and the turn orders its writes.
- `requires` merges two `true` values without a failure, which is the rule
  of a shared capability. A claim needs the opposite rule, which is why it
  is an option of its own.

`screen` is a boolean of `requires` and so of the device, as `sms` and
`calls` are. It changes nothing on the phone, and reconcile does not read
it. Unlike the roles `sms` and `calls`, the peer `screen` does not need a
companion, because the screen ops go through
[the uiautomator server](design.md#the-uiautomator-server) and adb. A
refused op gets the error of a missing role, as `sms.send` does today:

```json
{"id": 7, "ok": false, "error": "adapter 'reader' requires no screen"}
```

The protocol version stays, for the reason that
[Decisions](#decisions) gives for claims: no request and no result
changes, and the host's config decides who is refused.

Limiting the screen to the packages that an adapter may touch is not part
of L5. The grants of [access-plan.md](access-plan.md) limit an adapter's
macros since then, and "What an adapter may touch" in the
[open decisions](design.md#open-decisions) of the design holds the rest.

- [x] Depends on: L2.
- [x] Builds: the option `screen` of a device and of `requires`, a
      boolean, false by default, in `nix/modules/default.nix`, and in the
      owner's config.
- [x] Builds: `screen` in `Desired` of `model.py`, read by `config.py`,
      and the role `screen` of `Role` in `socket.py`, which
      `Connection.roles` gives an adapter whose `requires` sets it.
- [x] Builds: the peers of the nine ops in `contract/owner.json` change from
      `adapter` and `cli` to `screen` and `cli`. `contract/README.md` names the
      peer `screen`.
- [x] Edits: the test adapters that lease set `requires.screen = true`:
      `test` of the VM checks `lease` and `calls`. The unit tests that open
      a lease as an adapter give that adapter the same.
- [x] Edits: `docs/design.md`, the `requires` row of
      [Adapter options](design.md#adapter-options), the gate in
      [The socket](design.md#the-socket), and
      [Phone ops](design.md#phone-ops), to say that an adapter needs
      `screen`. `docs/control-plan.md`, the line of R4 that says which
      adapter writes with `seen`.
- [x] Unit: an adapter without `requires.screen` gets
      `adapter '<name>' requires no screen` from each of the nine ops, and
      the owner opens no lease and sends nothing to the phone. An adapter
      with it leases, reads and taps as today. A CLI peer leases without
      it. Each refusal writes one `op` record with the error.
- [x] Unit, in `nix/checks/module-eval.nix`: two adapters of one device
      that both set `requires.screen = true` pass, and the owner's config
      holds `screen = true` for each of them and for the device.
- [x] Unit, in `tests/test_contract_owner.py`: each of the nine ops refuses its
      example from an adapter without `screen` and answers it from one with
      `screen`.
- [x] Live, in the VM check `lease`: a second adapter `reader` requires the
      test app and not the screen. Its `lease.open` gets
      `adapter 'reader' requires no screen`, and the audit holds one
      refused `op` record of `adapter:reader` and no `lease` record of it.
      The adapter `test`, with `requires.screen = true`, then opens a
      lease, starts the test app and taps as today. Passes when both hold
      and every other subtest of the check passes unchanged.
- [x] Live: every other VM check passes unchanged, the check `calls` with
      `requires.screen` on its adapter `test`.
- [x] Measure: none. The gate reads one more boolean.

## Open

- **The operator's send through an adapter without the claim.** It is
  refused, as [The operator's send](#the-operators-send) explains. Letting
  it pass needs the send to reach the owner as a `cli` peer: the CLI asks
  the adapter for the reply target, and sends `notifications.reply` or
  `sms.send` itself. That is the open item of
  [control-plan.md](control-plan.md#open) about these ops from a run.
  Until then the operator sends through the claimant.
- **The screen within an app.** After L5, an adapter with
  `requires.screen` can still open KakaoTalk in a lease and type a reply,
  and no claim stops it. Claims cover the ops that act on a channel, and
  the capability covers the whole screen. Limiting an adapter's taps to
  the packages it may touch is "What an adapter may touch" in the
  [open decisions](design.md#open-decisions) of the design.
- **Handing a claim over at run time.** A claim moves only with the
  config, through a deploy or a reload. Whether a second adapter should
  take over when the claimant is down is not decided.
- **A claim on a channel nobody reads yet.** A future channel, such as
  the media of a share, adds a kind of claim and its ops in the contract.
  Which channels come next is not part of this plan.
