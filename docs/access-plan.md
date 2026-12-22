# Plan: rights of an adapter

At the end, an adapter states what it may do in one file beside its code. The
owner decides on every op in one place, and a macro may tap only what its grant
lists. A macro is written with the same functions as a script of
`puppetroid run`, and it is tested without a phone. See
[the roadmap](roadmap.md) for the place of this plan among the others.

## What it costs today

A chat app that posts notifications is cheap to add. The KakaoTalk adapter is
149 lines of Python and 9 lines of Nix, and the chat core does the rest. A macro
is not cheap:

- `d(...)` works in `puppetroid run` only. An adapter sends `lease.open` and
  `input.tap` by hand.
- `requires.screen` gives an adapter the whole screen or nothing.
- The fake owner lives in this repository's tests. Another repository cannot
  use it.
- With grants in Nix alone, each button's ID would stand in Nix and in Python.
  A change of only one of them would show on a real phone first.

## Decisions

The operator made the first two.

- **The permission of a macro is built now**, before an adapter needs it.
- **The screen is a capability, not a claim**, as
  [claim-plan.md](claim-plan.md#decisions) says. A claim is exclusive, and
  several adapters may share the screen. A grant is therefore not a claim.

The operator has read the rest and has not confirmed each point.

- **The owner enforces, and the adapter composes.** A macro is a Python function
  that calls the ops one by one. This keeps "one function, one op" of
  [control-plan.md](control-plan.md#decisions). A permission on the macro alone
  would not say what it taps.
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
  `puppetroid access` shows the rights before and after a deploy.
- **MCP and the CLI keep the whole screen.** The limit on dangerous actions stays
  deferred for them.
- **The chat allowlist stays apart.** It changes while the adapter runs, and it
  names chats, which the owner does not know. See
  [chat-mcp-plan.md](chat-mcp-plan.md).

## The file

```toml
app = "com.kakao.talk"
claims = ["notifications"]

[macro.fetch]
tap = ["circle_progress_layout"]

[macro.send]
tap = ["submit_button"]
text = ["message"]
```

The example shows the shape. This plan gives KakaoTalk no macro.

| Key | Meaning |
| --- | --- |
| `app` | The package that the adapter knows. It has to be installed. Left out by an adapter that knows no app, such as the one for SMS |
| `claims` | `notifications` for those of `app`, `sms`, and `calls` |
| `macro.<name>.tap`, `.text` | The resource IDs that the macro may tap or fill, without the `<app>:id/` in front |

The file is `puppetroid.toml` in the adapter's source, and the option
`puppetroid.adapters.<name>.rights` takes its path. Nix reads it with
`builtins.fromTOML`, so evaluation starts no build. It fills `claims`,
`requires` and the new option `grants` of the same adapter. An adapter that is
not in Python can set those options without the file. What a host sets by hand
merges with the file: lists join, two different values for one item fail
evaluation, and `lib.mkForce` replaces.

`grants` has the same shape in Nix and in the owner's config, and an adapter
without a macro has no such key in the config:

```json
"grants": {
  "send": {
    "app": "com.kakao.talk",
    "tap": ["submit_button"],
    "text": ["message"]
  }
}
```

The IDs stay short up to the owner, whose parser puts `<app>:id/` in front with
`resource_id` of `access.py`. The fake owner of G3 reads the file without Nix,
so Nix is not the place for it. An ID that names its app is refused.

The file has no key for a runtime permission, and a claim implies none. An app
that does not request `android.permission.POST_NOTIFICATIONS` would get the
finding `NOT_RUNTIME`, and `device.wait_ready` would not answer its adapter. An
adapter whose app needs the permission sets it in its Nix module.

## The macro

```python
async with phone.screen("fetch") as d:
    await d(resourceId="circle_progress_layout").click()
```

`lease.open` takes `grant` and answers with the grant's `app`. The library puts
the package in front of each ID. It closes the lease at the end of the block,
also after an error.

## What the owner checks

In a lease with a grant:

| Op | Allowed |
| --- | --- |
| `app.start` | Only the grant's app. A `url` is refused, because a link can open any app |
| `input.tap` | Only a selector whose innermost step has a `res_id` of `tap`. The owner adds the app's package to the selector. A point is refused, and so is a long tap |
| `input.text` | The same, against `text` |
| `input.key` | `home` always. `back` only while the app is in front. `enter` is refused, because an app can send on it |
| `input.swipe`, `screen.scroll` | Only by a selector, while the app is in front |
| `screen.read`, `screen.wait` | Only the nodes of the app's package |
| `screen.info`, `screen.toast` | Only while the app is in front |

- An op that the grant never covers is refused with
  `adapter '<name>' has no grant for <op>`, and nothing reaches the phone.
- An op that only the app in front rules out returns the outcome `failed` with
  the reason `outside_grant`. That is a state of the phone, not a mistake of
  the adapter.
- An adapter with grants gets the screen ops only in a lease, and none with
  `seen`. It has to name a grant, and an adapter with the whole screen may not.
- The lease's audit record holds the grant's name.
- The owner still taps the popups that a device declares. The operator wrote
  them, not the adapter.

### What a grant does not stop

- **The wrong row.** Two rows of a chat list have the same `res_id`. The owner
  cannot tell whether a tap picks the right chat. The adapter checks that
  before it sends.
- **A button that shares its `res_id` with another.** Before an ID enters the
  file, a person looks at where the app uses it.
- **A window that appears between the lookup and the tap.** The owner finds the
  node and then taps its centre, as it does today.
- **A view over the button.** The tap goes to the centre of the node. A button
  inside the node, another view of the app, a keyboard, or a floating window at
  that point takes it.
- **What a swipe does.** A swipe may start on any node of the app. An app can
  answer, archive or confirm on a swipe.
- **A line break in a text.** An app may send when its field gets one, as it does
  on `enter`.
- **A toast of another app.** The server on the phone keeps the text of the last
  toast and not its app.
- **What the app shows.** Within its app, the adapter reads every screen that
  it can reach.

## Tasks

| ID | Repository | Change | Depends on | Operator's approval |
| --- | --- | --- | --- | --- |
| G0 | puppetroid | One function decides on roles and claims, with no change of behavior | | |
| G1 | puppetroid | `puppetroid.toml`, and `grants` in Nix and in the owner's config | | |
| G2 | puppetroid | The owner enforces a grant, and `phone.screen` uses one | G0, G1 | Review before merge |
| G3 | puppetroid | The fake owner for adapters, and `puppetroid access` | G2 | |
| G4 | puppetroid-adapters | KakaoTalk states its rights in `puppetroid.toml` | G3 | Merge |

Files each task may touch:

| ID | Files |
| --- | --- |
| G0 | a new `src/puppetroid/adapter/access.py`, `src/puppetroid/socket.py`, `docs/design.md`, tests |
| G1 | `nix/modules/default.nix`, `nix/checks/module-eval.nix`, `src/puppetroid/config.py`, `src/puppetroid/adapter/access.py`, `src/puppetroid/socket.py`, `docs/design.md`, tests |
| G2 | `src/puppetroid/adapter/`, `src/puppetroid/socket.py`, `src/puppetroid/turn.py`, `src/puppetroid/phone.py`, `src/puppetroid/script.py`, `src/puppetroid/audit.py`, `contract/owner.json`, `contract/README.md`, `docs/design.md`, `docs/claim-plan.md`, tests, `nix/checks/vm/lease.nix` |
| G3 | new `testing.py`, `request.py`, `nodes.py` and `rights.py` in `src/puppetroid/adapter/`, the modules of the owner that their code came from, `src/puppetroid/cli.py`, `contract/owner.json`, `nix/modules/commands.json`, `nix/packages/`, `nix/checks/vm/chat.nix`, `nix/checks/vm/operators.nix`, tests, a new `docs/adapters.md`, `docs/design.md` |
| G4 | `kakaotalk/puppetroid.toml`, `nix/module.nix`, `nix/module-eval.nix`, `kakaotalk/docs/design.md`, `flake.lock` |

`access.py` is part of the adapter package, so the owner and the fake owner run
the same decision.

## G0: one function decides

- [x] Builds: `decide(rules, who, op, args, state)` returns an allowance or a
      refusal with its reason. `Connection.admit` and `Connection.hold` move
      into it. It does no I/O, and it refuses an op without a rule. The owner
      passes the rules of `contract/owner.json`, which the adapter package does
      not ship.
- [x] Unit: every kind of peer against every op of the contract, as one table.
      The table passes on trunk's checks first and on `decide` after.
- [x] Unit: the error texts and the audit records stay the same.
- [x] Live, in the VM: the `lease`, `sms` and `notifications` checks pass
      unchanged.
- [x] Performance: the median of 20 taps in a lease. Measure trunk first. Fail
      above 1.1 times trunk. Measured 1.00 times trunk, between 0.97 and 1.03,
      over 12 rounds of 20 taps on each side in one VM.

## G1: the file and the config

- [x] Builds: the module option `rights`, which takes the file, and `grants`.
      Evaluation fails for an unknown key, for `notifications` or a macro
      without `app`, and for `grants` beside `requires.screen = true`. The
      message names the adapter and the key.
- [x] Builds: `config.py` parses the screen right of an adapter into one type
      with three cases: none, whole, and grants. It is `Screen` of `access.py`,
      and `decide` gets it as `Adapter.screen`.
- [x] Unit: until G2, the owner refuses every op on the screen to an adapter
      with grants. The table of G0 has a row for it, at `decide` and at the
      socket.
- [x] Unit: each form, and each failure above. The file of an adapter without
      macros gives the same config as the options that it replaces.
- [x] Live: the config of a host with a chat adapter and an MCP adapter does not
      change. The derivation of the config is the one of trunk.
- [x] Performance: none. The owner reads the config at the start and on a
      reload.

## G2: the owner enforces the grant

- [x] Builds: `lease.open` takes `grant`, the lease holds it, and `decide`
      applies [the table](#what-the-owner-checks) before the phone is touched.
- [x] Builds: `phone.screen(<macro>)` in the adapter library, with the functions
      of `puppetroid run`. The two share one implementation of the selectors.
- [x] Unit: each row of the table, allowed and refused. A test walks the
      contract and fails when a screen op has no rule for a grant.
- [x] Unit: a selector that nests, with the allowed `res_id` on the outer step
      only, is refused.
- [x] Unit: an error inside the block closes the lease.
- [x] Live, in the VM: an adapter runs a macro of three ops on the test app. Its
      tap on another button, its tap at a point, its start of the settings app,
      and its read while the settings app is in front show nothing of the other
      app and change nothing. The audit holds each refusal.
- [x] Performance: the median of 20 taps in a lease with a grant. Measure a lease
      without one first. Fail above 1.1 times that. Measured 1.01 times a lease
      without one, between 0.96 and 1.05, over 12 rounds of 20 taps on each side
      in one VM.

## G3: tests without a phone, and a view of the rights

- [x] Builds: `puppetroid.adapter.testing` has a fake owner. It reads
      `puppetroid.toml`, serves screens that a test gives it, and refuses by
      `decide`. The chat core's own tests move to it, and `fakeowner.py` goes
      away.
- [x] Builds: `puppetroid access` prints one line for each adapter and right of
      the running owner. `--config <file>` prints those of a config that is not
      deployed yet. The running owner answers through the new op `access.list`,
      because its file can be newer than the config that it runs with.
- [x] Builds: `docs/adapters.md`, the steps from an empty directory to an adapter
      with one macro and one test. A test runs the files that it shows.
- [x] Unit: a macro that taps an ID missing from its file fails against the fake
      owner with the owner's own error text. The fake and an owner over a fake
      phone give the same answers to the requests of G2's tests.
- [x] Live: a person or an agent who follows `docs/adapters.md` in an empty
      directory ends with a passing test and reads nothing else.
- [x] Performance: none.

## G4: KakaoTalk's file

- [ ] Builds: `kakaotalk/puppetroid.toml` with `app` and `claims`, and no macro.
      `nix/module.nix` sets `rights` to it and sets no claim itself. It keeps
      the line that grants `android.permission.POST_NOTIFICATIONS`.
- [ ] Unit: the owner's config is the same as before.
- [ ] Live: the VM check `module-vm` passes unchanged.
- [ ] Performance: none.

## Unproven

- Whether the IDs of KakaoTalk's nodes stay the same after an update. A grant
  whose ID is gone fails closed: the tap finds no node.
- Whether an app draws a button without a resource ID that a macro needs. Such a
  button cannot be granted. KakaoTalk's `더보기` in its share menu had no
  checked ID.

G2 settled how long the package check of the app in front takes. It adds 9 ms to
`screen.toast` on the emulator, which makes one such check. A tap makes none.
