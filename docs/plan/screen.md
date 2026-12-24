# Plan: scripts and agents on the phone

An operator drives a phone from a script, and an agent drives it through MCP.
Both go through the owner's ops as an adapter does: each call is one op and one
audit record. The design describes what is built: [Run](../design/cli.md#run),
[the MCP adapter](../design/mcp.md#the-mcp-adapter),
[Phone ops](../design/screen.md#phone-ops), and the contract in `contract/public/owner.json`.
[The decisions behind it](../design/screen.md#decisions) stand with the design.
This plan holds the ops that scripts still miss and the tasks that are left. See [the roadmap](roadmap.md) for its place among the
others.

## Ops that scripts miss

Each lands only when a script needs it. A selector key of this table raises in
`run` before any op.

| Missing | uiautomator2 | Note |
| --- | --- | --- |
| `app.start` with an activity | `app_start` | |
| `app.stop` | `app_stop` | |
| `screen.capture` | `screenshot` | See [Tasks](#tasks) |
| More keys for `input.key` | `press` | Today home, back and enter |
| Matches by part of a text or by a pattern | `textContains`, `textMatches` | Private in the audit, like `text` |
| Points as ratios of the window | `click(0.5, 0.5)` | The client can convert them with `screen.info`, without a new op |
| A double tap and a drag | `double_click`, `drag`, `drag_to` | |
| The length of a long press | `long_click(duration=...)` | Today 1 second |
| The states of a node in a selector | `clickable`, `checked`, `enabled`, `selected` | A node of `screen.read` already has them |
| A node beside another, or by its place among its siblings | `sibling`, `index` | Today only `within` |
| An empty field | `clear_text` | Whether `input.text` with an empty text clears a field is not checked |

`send_keys`, which types through an input method, is not a candidate while
`input.text` covers the fields that scripts fill.

These methods of the server on the phone stay unused:

| Method | Why |
| --- | --- |
| `click` by selector | It takes the first match in silence, so it breaks the check for `ambiguous` and the record of the node |
| `executeShellCommand` | It goes around `device.shell` and its record |
| `getClipboard`, `setClipboard` | The clipboard can hold a secret |
| The watchers | They click outside the turn, the record and the `version`. [Known popups](../design/screen.md#known-popups) take their place |

## Tasks

- [ ] Builds: `screen.capture` returns an image of the screen with its
      `version`. `input.tap` by `x` and `y` carries that version as `seen`. This
      serves apps whose accessibility tree is incomplete, such as a map, where no
      node names the place to tap. Only an adapter whose `requires` sets `screen`
      calls it. Its record holds the keyed hash of the image and its size, and no
      image.
- [ ] Unit: a tap at the point of an older capture is refused with `stale` and
      touches nothing. `screen.capture` from an adapter without `screen` is
      refused.
- [ ] Measure, on the real phone: an agent's step over MCP with `serverIdle` set.
      Without it, a start of the server, a tap, the wait and the read added up to
      about 4 s, and the start was 1.2 to 1.3 s of that.
- [ ] Measure, on the real phone: a tap by selector on a screen at rest. When the
      owner still read the whole window for each tap, it took 0.63 s, and a tap
      by point 0.17 s. The search on the phone that replaced the read made no
      measurable difference on the emulator.
- [ ] Builds: an unlock of the phone that needs a password. It reads the password
      on standard input, enters it on the phone, and records only its keyed hash.
      `device.shell` records its `argv` and `stdin` in clear, and `input.text`
      records the length as well. Until then a person unlocks the phone by hand.

## Open

- **What "the screen changed" means for a capture.** The `version` moves only for
  writes through the owner. A change that the phone makes on its own, such as a
  dialog, does not move it. Whether the owner also compares the window's size,
  its rotation and the app in front, which `screen.info` reads in one call, is
  not decided.
- **Replies and SMS from a run.** The notification ops and `sms.send` stay with
  adapters. They go by the adapter's name, which owns the acknowledgements of the
  feed, and by its `requires`, which picks the packages. An operator has neither.
  How a script would ask the person before it sends is open too.
- **How an operator watches and takes over a device.** One idea is `puppetroid
  attach` with scrcpy's server started by the owner. scrcpy's touches do not
  move the `version`, so an agent's write with an older `seen` would pass after
  the operator's hand changed the screen. The owner would have to count them.
  [Handoff](handoff.md#handoff) and [Remote view](handoff.md#remote-view) are the
  other design. To be discussed again.
- **A limit on dangerous actions.** See "What an adapter may touch" in the
  [open decisions](open-decisions.md#open-decisions).
- **A screen read in parts.** A read could name the regions of a screen, and a
  second one open a region or a list item. The budget of the MCP adapter's answer
  and `nodes` `within` cover most of it, so nobody plans it now.
