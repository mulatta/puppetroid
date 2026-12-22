# Plan: scripts and agents on the phone

At the end, an operator drives a phone from a script on their own machine, and
an agent drives it through MCP, and both go through the owner's ops as an
adapter does: each call is one op and one audit record, inside a lease or
against the screen it read. The owner runs no one's code. The ops are a
written contract with a version, and a model checks that writes to one device
never overlap, whoever sends them.

```text
 operator: puppetroid run ──┐
 operator: puppetroid shell ─┤  (device.shell: maintenance only)
 adapter library ────────────┼─▶ owner.sock ─▶ owner ─▶ phone
 MCP adapter ────────────────┘        one op = one record
```

`puppetroid shell` stays the operator's tool for looking at the phone and for
repairs. Scripts and agents never send shell commands: what they need and the
ops lack becomes an op. There is no separate HTTP API for the screen: the chat
API exists for chats, and MCP serves the screen.

This plan follows [audit-plan.md](audit-plan.md). S6 and S7 of
[chat-plan.md](chat-plan.md) may run beside it once R1 lands.

## Decisions

- **Op names stay as they are on the wire.** Ops are `group.verb`
  (`app.start`, `input.tap`); the client functions are named the way
  [uiautomator2](https://github.com/openatx/uiautomator2)'s client is
  (`d.app_start`, `d(text=...).click()`) and translate. The two layers do not
  need the same names. `phone.shell` becomes `device.shell`.
- **uiautomator2's client is not used.** It reaches the phone through adb and
  its server's shell method, outside the owner and its lease. Its device-side
  server is already the one the owner drives.
- **One function, one op.** No op runs several steps: a batch would be one
  record for many actions, and the permission of its weakest step would cover
  all. Ops on one device already run one at a time.
- **Selectors keep the owner's keys** (`text`, `desc`, `res_id`, `class`,
  `package`, `index`); the client maps uiautomator2's (`description`,
  `resourceId`, `className`, `packageName`, `instance`) onto them and refuses
  what the ops do not support.
- **`puppetroid run`** is the name: one line with `-c`, a script on standard
  input, or a file. `shell` runs in the phone's shell; `run` runs puppetroid's
  functions.

## Order

| ID | Change | Depends on |
| --- | --- | --- |
| R0 | observe, plan and apply through the owner; help text; `device.shell` | |
| R1 | The owner socket's contract, its version, and a model of the ops on one device | R0 |
| R2 | Operator leases and `puppetroid run` | R1 |
| R3 | The ops scripts miss | R2 |
| R4 | An MCP adapter over the same ops | R2 |
| R5 | A screen read in parts: regions, items, and their nodes, each opened by ID | R4 |
| R6 | The agent's view: a warm server, a compact screen, refs, budgets, deltas | R4 |

R3 and R4 do not wait for each other. A gap R4 finds goes to R3.

## R0: every operator command through the owner

- [x] CLI-only ops `device.observe`, `device.plan` and `device.reconcile`;
      `observe`, `plan` and `apply` use them, and `--direct` runs only while the
      owner is stopped.
- [x] A reconcile asked for and the periodic one never run at once on a
      device.
- [x] `phone.shell` renamed `device.shell`.
- [x] Help for every command and option; `adapter-cli` hidden; adapter
      wrappers found on `PATH` listed; an adapter named like a built-in command
      refused by the module.

## R1: the contract and the model

Before R1 the ops lived in `socket.py` and `audit.py`, and who may call each
one was spread over checks in their handlers (`bound`, `cli_only`,
`listening`, `texting`). `contract/` held contracts for the companion and the
uiautomator server, not for `owner.sock`.

- [x] Builds: `contract/owner.json`, one entry per op: its arguments and types,
      which peers may call it (adapter, adapter with a `requires` entry, CLI),
      whether it needs a lease or the device's write turn, and the audit rule of
      each argument. A test fails when the handlers, the `ARGS` table or the
      permission checks disagree with it.
- [x] Builds: a protocol version in the contract; `hello` already carries the
      adapter's. A CLI request carries it too, so an old CLI against a new
      owner fails with a message, not with a missing op.
- [x] Builds: `spec/write_turn.qnt` grows to the peers of today and of R2:
      adapters with leases, the periodic and the requested reconcile,
      `device.shell`, and operator leases. The invariant stays "one write on a
      device at a time". The model reads the contract's table of which op needs
      the turn.
- [x] Result: the model decides whether `device.shell`, which today takes no
      turn, may interleave with a lease's taps. If not, it takes the turn.
      It may not: the model found a shell beside a lease's op, a run and a
      restore, so `device.shell` now waits for the turn.
- [x] Unit: contract and code agree; a new op without an entry fails.

## R2: operator leases and `puppetroid run`

- [x] Builds: a CLI peer opens a lease and calls the screen ops inside it.
      One gate now reads who may call an op from the contract, so this was an
      edit of `contract/owner.json`. An operator has no `requires`; `device.shell`
      already gives more. An operator lease waits its turn like an adapter's
      and has no priority. The notification and SMS ops stay with adapters,
      and [Open](#open) says why.
- [x] Builds: `puppetroid run` with `-c`, `-f` for a file, or standard
      input, and the functions over the adapter library's connection. A run
      opens one lease, writes one `maintenance` record with the script as
      typed, sends each op with `ref: run:<record id>`, and closes the lease
      when the script ends or fails. The record is the one of the run's
      `lease.open`, which brings the script and answers with the record's id.
- [x] Builds: no `d.shell`. A function that needs a shell command is a missing
      op.
- [x] Measure first, on the emulator: the time of one selector op, which reads
      the whole window before it acts, and how much of it the read takes. Then
      decide between leaving it, resolving the selector on the phone's server,
      and keeping the last read of a lease until the next write.
      The read stays as it is, once for each op. A tap by selector took 170
      to 185 ms, and the read was 4 to 15 percent of that, so a selector
      resolved on the phone's server would save little. After a write, the
      next selector op took about 520 ms, and about 485 ms of that was the
      wait for the screen to come to rest, so a kept read would not shorten
      it.
- [x] Live: in a VM, a one-line run and a heredoc run open an app, wait, tap
      and read; every op carries the run's ref; a run that fails midway closes
      its lease. The flake check `operators` runs it.
- [x] Builds: `puppetroid run --lease <seconds>` asks for a lease longer
      than `leaseTimeout`, which stays the default. `lease.open` from the
      CLI takes a `timeout` up to the device's `cliLeaseTimeout`, 600 s by
      default, and an adapter's stays bounded by `leaseTimeout`. The
      argument existed, so the protocol stays.

The measure of the bytes and tokens of a read is under R4, which hands the
read to agents.

## R3: the ops scripts miss

Candidates, from uiautomator2's client and from what scripts did with the
shell. Each lands only when a script needs it.

| Op | uiautomator2 | Note |
| --- | --- | --- |
| `app.start` with `activity` and `stop` | `app_start` | `url` landed: `app.start` opens a link, in a package when it is given |
| `app.stop` | `app_stop` | |
| `app.current` | `app_current` | landed as the `package` of `screen.info`, and `d.app_current()` in `run` |
| `screen.capture` | `screenshot` | planned in [R4](#r4-an-mcp-adapter), with its `version` |
| more keys for `input.key` | `press` | today home, back and enter |
| `screen.scroll` to a selector | `scroll.to` | the server already has it: its JSON-RPC `scrollTo` wraps `UiScrollable.scrollIntoView`, so the op adds the method to `contract/uiautomator.json` and maps the selectors. It first scrolls the container back to its beginning, then forward up to 30 swipes, and answers only whether the node came into view. It needs the selector of the container that scrolls |
| contains and regex matches in selectors | `textContains`, `textMatches` | private in the audit like `text` |
| ratios for points | `click(0.5, 0.5)` | the client may convert, no op change, once an op gives the window's size |
| the window's size | `window_size`, `info` | landed: `screen.info` gives `width`, `height` and `rotation`, and `run` has `d.window_size()` and `d.info` |
| `input.tap` twice, and a drag | `double_click`, `drag`, `drag_to` | |
| the length of a long press | `long_click(duration=...)` | today 1 second |
| the states of a node in selectors | `clickable`, `checked`, `enabled`, `selected` | a node of `screen.read` already has them |
| a node beside or by its place among its siblings | `sibling`, `index` | today only `within` |
| an empty field | `clear_text` | whether `input.text` with an empty text clears is not checked |
| a wait until the screen comes to rest | none: scripts called `time.sleep` | landed as `screen.wait` until `idle`, `d.wait_idle` and the MCP tool `wait_idle`, below; R4's `then: "read"` builds on it |

`run` has none of these functions today but `scroll.to`, `window_size`,
`app_current` and `wait_idle`, and a selector key from this table raises
before any op.

`send_keys`, which types through an input method, is not a candidate while
`input.text` covers the fields scripts fill.

- [x] Builds: `screen.scroll` with `container` and `target`, a write with
      `seen`, `d(...).scroll.to(...)` in `run`, and the MCP tool `scroll`.
      The server rewinds the container only when the target is out of
      view, and the rewind cannot be turned off, so the op keeps it.
- [x] Measure, on the emulator, against a script that swipes the same
      span and reads the screen until the line shows, five runs of each,
      alternating. To a line about 2, 5 and 10 screens down, the scroll
      took 3.9, 7.6 and 13.8 s at the median, and the loop 2.7, 6.4 and
      13.6 s, each run within 0.35 s of its median. The scroll makes one swipe more,
      backwards at the top, and is no faster: both spend about 0.9 s of
      each swipe in its 55 steps and 0.3 s between swipes. What it saves
      is round trips: one op and one record where the loop sent 23 for 11
      swipes, each read a screen of nodes. A line the list lacks took
      19.8 s, 16 swipes to the end of 100 lines.
- [x] Builds: the record of `screen.scroll` says whether the target came
      into view, `found` or `not found` where it said `done` either way,
      because a scroll that misses still moved the screen.
- [x] Builds: `screen.wait` with `until` `idle` and no selector, which ends
      when no window has changed its content for one second and answers
      `met` and `version`, `d.wait_idle(timeout=10)` in `run`, and the MCP
      tool `wait_idle`, which is no read, so the agent's next write still
      needs `nodes`. The owner calls the server's `waitForWindowUpdate`
      for every window, one second at a time, until a call hears no change.
- [x] Measure, on the emulator, before the rule was chosen: three rules,
      five runs each, against a test screen that added a line every 0.3 s
      up to 2.1 s, one that added a line every 0.8 s up to 3.2 s, and each
      screen 1.5 s later at rest. The rules: the server's `waitForIdle`,
      which ends after half a second without any accessibility event; no
      window update for 0.5 s and for 1 s; and two dumps 0.5 s apart that
      are equal. On the 0.3 s screen every rule returned after the last
      line, and a tap right after it came 0.61, 0.62, 1.12 and 0.65 s
      after that line at the median. The first three stayed within 10 ms
      of their median: the quiet time plus about 0.12 s for the change to
      reach the server, the answer and the tap, whose op took 0.14 s at
      the client. The dumps spread from 0.54 to 1.03 s with the phase of
      their polls. On the 0.8 s screen only the quiet second returned
      after all four lines; the others returned with 1, 0 and 2 of them.
      At rest the waits took 0.01, 0.52, 1.02 and 0.53 s at the median.
      The quiet second won: it waits through the pause that ended the
      others, and costs a second on a screen at rest. The flake check
      `operators` runs it against the 0.3 s screen and against one that
      draws for 6 s with a timeout of 2 s, and the check `mcp` through
      the tool.
- [x] Builds: `screen.scroll` ends within the owner's wait for a server
      call. The server rewinds up to 30 swipes and goes forward up to 30,
      about 74 s at worst on the emulator, past the wait of 60 s for a
      call: the op would answer `unknown` and the server restart. The owner
      waits 120 s for `scrollTo` and keeps the server's 30 swipes each way,
      so a target up to 30 swipes down stays reachable.
- [x] Builds: `screen.scroll` with `direction` `horizontal` for a list
      that scrolls sideways, such as a row of cards or a pager. The server
      takes the direction as the third argument of `scrollTo` and swipes
      from right to left. `run` has `scroll.horiz.to(...)` and
      `scroll.vert.to(...)` as in uiautomator2, and the MCP tool `scroll`
      takes `direction`. The flake checks `operators` and `mcp` scroll a
      row of 40 cells and a pager of three pages in the test app, and a
      vertical scroll of the row finds nothing.

### Found in the first live tests

The operator drove a shopping app, a map app's search and directions, and
a booking in a map app's web view through `puppetroid run` on the real
phone, while watching through scrcpy. Each finding names the change it
asks for.

- **A web view draws for seconds.** The first read of a booking screen, a
  web view, missed most of it, and a full read right after showed more.
  A later check read both kinds in turn every 2.5 seconds after the tap:
  at 1.8 s the full read named 11 nodes that the default read had not, at
  4.4 s 2, and from 6.8 s on both named the same 39. The filter of the
  default read keeps a web view's named nodes; the reads only raced the
  page. Waiting until the screen is at rest, below, covers it.
- **A web view lists only what is on the screen.** A button of the booking
  form below the fold failed with `no_match` until a swipe brought it up.
  A script that looks for a node swipes and reads the whole screen each
  time: five swipes took about 20 seconds and returned 150 to 200 nodes a
  page. `screen.scroll` to a selector, above, does the search on the
  phone and answers once.
- **A tap on a disabled node succeeds.** A day that the calendar marked as
  not bookable, `enabled` false, answered `done` and changed nothing. The
  owner refuses a tap on a node whose `enabled` is false, as it refuses an
  ambiguous selector, and names the node. Built: a tap, a long tap and a
  text by selector on such a node fail with `disabled` and list the node
  as `nodes`.
- **A web view does not report what is selected.** After a day, a time and
  a menu were chosen, which the operator saw on the screen, no node had
  `selected` or `checked`. A script cannot read back a choice in a web
  view; it reads the next step that the choice opens.
- **A list draws after its screen.** A list of search results came a few
  seconds after the screen that holds it, so a read right after a tap
  missed it. A wait until the screen is at rest, `wait_idle` for scripts,
  goes beside R4's `then: "read"`. Both have landed, `wait_idle` above.
- **The operator's own touches are changes the owner does not see.** A
  scroll by hand through scrcpy moved the page between two runs. A tap by
  point after such a change hits whatever is there now, as R4's Open list
  says.
- **A consent dialog can come late.** After the account signed in, the map
  app showed a dialog that asks to allow advertising notices, a few seconds
  after it started, so a check for it three seconds in missed it. Declining
  it is a known popup of the kind below.
- **A flow can end at a login.** The booking's next step was the
  service's login page, because the phone's account is not signed in to
  that service. A credential must not go through `input.text`, which the
  audit records, as the unlock with a password must not.

- **A run of one flow outlived its lease.** A script that searched, opened
  a booking, picked a day, a time and a menu, scrolling to each, took 58
  seconds and lost its lease of 60 seconds before the last tap. Each
  screen change spends up to 2 seconds in `waitForIdle` and each search
  below the fold a few swipes, so flows in real apps are longer than the
  default `leaseTimeout`. Built: a run asks for a longer lease with
  `--lease`, under R2.
- **A tap on the wrong screen can open a login.** A tap meant for a search
  field, on a tab where that field leads elsewhere, opened the service's
  account chooser. The run backed out with the back key. A write checks the
  app and window in front, as R4's Open list asks for taps by point.
- **`puppetroid shell` waits for standard input.** With a command after
  `--` and an input that stays open, as in an agent's tool or a pipe that
  never closes, the shell waited more than two minutes for input that
  never came. With `</dev/null` it ran at once. The shell now reads
  standard input for a command only with `-i`.
- **A link opens only through the shell.** A shared map link arrived by
  KakaoTalk. Tapping it in the chat would have opened the chat and cleared
  its notifications, which the KakaoTalk adapter reads, so the run opened
  the link with `am start -a android.intent.action.VIEW` through
  `device.shell`. `app.start` now takes `url`, so a script and an MCP
  agent, which cannot reach `device.shell`, open a link without the shell.
- **A name can end in U+FFFD.** A place name read back with U+FFFD where
  the screen showed an emoji. On the test app every emoji, from one outside
  the BMP to a ZWJ sequence, came through the server's dump, the owner's
  parse and `puppetroid run` intact, so nothing in puppetroid breaks it.
  The likely source is the app: Jetpack Compose's `appendInlineContent`
  puts U+FFFD in the text when an inline image has no alternate text. On
  the phone, a plain `uiautomator dump`, which skips the owner and its
  server, showed the same U+FFFD at the end of four names of the list, so
  the app writes it. A read keeps the character as the app gave it.
- **A link is not always what the request names.** A link sent as "an
  address" opened a saved list of places. An agent reads what a link opened
  before it picks the action, here "save the list".

### The server's own methods

The owner calls nine of the server's methods: `dumpWindowHierarchy`,
`waitForIdle`, `click` by point, `setText`, `pressKeyCode`, `swipe`,
`scrollTo`, `deviceInfo` and `getLastToast`.
Every op on a selector dumps the whole window and finds the node in the
owner, which keeps three rules: an ambiguous selector taps nothing, the
record names the node that was tapped, and each write moves R4's
`version`. The server's `click` by selector takes the first match in
silence and breaks the first two, so writes keep resolving in the owner.

Measured on the real phone, on a map app's home screen at rest, five reads
and three taps each: a read took 0.37 s at the median, a tap by point
0.17 s, and a tap by selector 0.63 s, which is the dump, the click, and
about 0.1 s of `waitForIdle`. The taps of 2 to 3 seconds earlier in the
tests came right after a screen changed, while `waitForIdle` waited up to
its 2 seconds for the screen to load. That wait does useful work; the dump
is what a tap by selector can lose.

| Methods | Decision | Why |
| --- | --- | --- |
| `objInfoOfAllInstances` | adopted for the check before a write | it returns every match with its bounds and `enabled`, so the owner keeps the ambiguity check, names the node, and refuses a disabled one, without the dump |
| `exist` | adopted for `screen.wait` | it searches on the phone once, where the owner dumped the window every 0.5 s |
| `count`, `getText` | adopt, for the reads of `run` | each searches on the phone once |
| `waitForExists`, `waitUntilGone` | refuse | they look once a second, which the server does not let a caller change, so a wait answered later than the owner's poll of half a second |
| `waitForWindowUpdate` | adopted for `screen.wait` until `idle`; `then: "read"` builds on it | a list that draws late is the case it covers |
| `getLastToast` | adopted as `screen.toast` | a toast, such as one that says a slot is taken, is not in the tree. The server hears a toast only while it runs, so the op reads one back only inside a lease, and the MCP adapter has no tool for it |
| `deviceInfo` | adopted as `screen.info` | the window's size, its rotation and the app in front, for R3's rows and R4's Open list |
| `takeScreenshot` | adopt, as R4's `screen.capture` | |
| `scrollTo`, `scrollForward`, `scrollToEnd`, `clearTextField`, `dragTo`, `longClick` with a length | adopt as writes | each takes the turn, moves `version`, and records the container and the target |
| `click` by selector | refuse | it breaks the ambiguity check and the record of the node |
| `executeShellCommand` | refuse | it goes around `device.shell` and its record |
| `getClipboard`, `setClipboard` | refuse | the clipboard can hold a secret |
| the watchers | refuse; see below | |

Built: a write asks `objInfoOfAllInstances` for its node and reads the dump
only when the server finds no single enabled match, and `screen.wait` asks
`exist` every half second. [Phone ops](design.md#phone-ops) says why the dump
stays for `ambiguous` and `disabled`, and why a wait does not use
`waitForExists`.

### Known popups

The server's watchers, such as `registerClickUiObjectWatcher`, click a
node when a condition matches. They run only when a lookup through
`UiObject` fails, which the owner's dumps never are, and their click
happens on the phone, outside the turn, the record and `version`.

The same idea fits the owner. A device's app declares the popups it is
known to show, from a flow the operator has met:

```nix
puppetroid.devices.phone.apps."com.example.shop".popups = [
  { when = { text = "Do not show for 7 days"; }; tap = { text = "Do not show for 7 days"; }; }
];
```

The owner dumps the window before each write anyway. When the app in
front matches a declared `when`, the owner taps its `tap` as an op of its
own, recorded with the rule and moving `version`, and the write it was
about to run finds its node on the screen after. A write with R4's `seen`
is refused with `stale` and the name of the popup. The rules act only in a
lease or for a `screen` adapter, never while a person uses the phone. A
popup that stops a script leaves its screen in the record, so the
operator can add a rule for it.

- [x] Builds: `apps.<pkg>.popups.<name>` with a `when` and a `tap` on a
      device, not in `requires`; the check before each write of a lease
      and each write with `seen`; the `popup` record; `popup` in `stale`.
      The rules are named in an attribute set, not a list, so the record
      and `stale` can name one. Writes stopped dumping the window with
      `objInfoOfAllInstances`, so the check asks the server's `exist` for
      each `when` in the app's package instead of a dump, and a device
      without rules asks nothing. After the tap the owner waits for idle,
      so the write does not resolve its node while the popup fades out.
      The `lease` check opens a notice in the test app and types behind it.
      With `then: "read"`, the `stale` holds the screen after the popup
      closed; see R4's follow-ups of `then: "read"`.
- [ ] Measure: the tap by selector with `objInfoOfAllInstances` in place
      of the dump, on the same screen as above.
      Emulator, partial; the real phone measure follows. Every run below
      is the `lease` check on the build host psi. A tap by selector at rest
      took 0.246 s with `objInfoOfAllInstances` and 0.235 s with the dump,
      the median of 5 runs of 7 taps each, with run medians of 0.237 to
      0.258 s and 0.230 to 0.247 s: no measurable difference. The test
      app's dump took about 0.1 s, so it had little to save there, and
      where the rest of the tap goes is not profiled.
      A wait for a node that shows 1.5 s after a tap, begun at seven points
      of a second so that the node meets every phase of the poll, answered
      after the node showed in 0.32 s with `exist` every half second (3
      runs, run medians 0.32 to 0.38 s, samples 0.13 to 0.61 s), in 0.50 s
      with the dump every half second (2 runs, 0.47 to 0.53 s, samples
      0.18 to 0.67 s), and in 0.62 s with `waitForExists` (2 runs, 0.61 to
      0.63 s, samples 0.18 to 1.07 s). The range of each follows its period:
      `waitForExists` looks once a second.


## R4: an MCP adapter

An agent thinks for seconds between two tool calls, while a model answers.
A lease held across that time would hold every other writer of the device
with it, such as a chat adapter that replies through the screen. So the MCP
adapter holds no lease. Each tool call that writes takes the device's turn
for its one op, as `device.shell` does, and names the screen it acted on.
The owner refuses the op when another writer acted since, and the agent reads
again. This is the check an HTTP `If-Match` makes, on the device's writes.

- **The version.** Each device counts the writes it ran: every op that holds
  or takes the turn adds one. `screen.read` and `screen.wait` return the count
  as `version`. The count is the owner's, so it moves only for writes through
  the owner. A change the phone makes on its own, such as a new message or a
  dialog, does not move it. A selector, which the owner resolves against the
  window at the time of the op, covers that case. An agent acts by selector
  and uses points only on a screen it just read.
- **A write outside a lease.** `app.start` and the `input.*` ops take `seen`,
  a version, in place of a lease. The owner waits for the turn, compares
  `seen` with the count, and refuses with `stale` and the current count when
  they differ. Otherwise it runs the op and gives the turn back. An op with
  neither a lease nor `seen` is refused as today.
- **Who may.** Only an adapter whose `requires` sets `screen` calls a
  write with `seen`, as only such an adapter may open a lease since L5 of
  [claim-plan.md](claim-plan.md). R2's `run` keeps its lease: a script runs its ops one
  after another without a model between them, and holds the turn for
  seconds, not for a conversation.

- [x] Builds: the count per device, `version` in `screen.read` and
      `screen.wait`, and `seen` on `app.start` and the `input.*` ops, in the
      contract and the handlers.
      The count moves for each write op of a lease, each reconcile run,
      each `device.shell`, each return to `idleScreen`, and each write
      with `seen`. It starts at a random number, so a version from an
      earlier owner does not match. A screen adapter reads outside a
      lease in the same way, taking the turn for the one read, and the
      owner stops the uiautomator server after each op outside a lease.
      `tests/test_seen.py` and `tests/test_contract_owner.py` cover it.
- [x] Builds: `spec/write_turn.qnt` adds a party that takes the turn for one
      op with `seen`. The invariant stays one writer at a time, and a new one:
      an op with `seen` runs only when no write ran since that version.
      The invariant is `seenOnItsVersion`. The model keeps whether a write
      started since the agent's read apart from the owner's count, and
      TLC finds the trace when one kind of write does not move the count.
- [x] Builds: an adapter, with its own user and `requires`, that serves R2's
      functions as MCP tools under the same names. It holds no lease. A tool
      that writes passes the version of the screen the agent names; a `stale`
      answer tells the agent to read the screen again.
      `puppetroid adapter-mcp`, run by `puppetroid.adapters.<name>.screenMcp`.
      It serves `nodes`, `click`, `long_click`, `set_text`, `wait`,
      `press` and `app_start`, and no tool by point, see below.
- [x] Builds: its records are `adapter:<name>`; the agent's request id rides in
      `ref`, as `<client>:<JSON-RPC id>`.
- [x] Measure: for the same screen, the bytes and tokens of `screen.read`
      against uiautomator2's `dump_hierarchy`, and of a read without empty
      fields and without bounds. On three screens of the emulator,
      uiautomator2's dump took 5333, 10650 and 8407 tokens, `screen.read` 959,
      3942 and 1678, and a list of lines without bounds 153, 551 and 268, which
      is 84 to 86 percent less than `screen.read`. The tokens were counted
      with `o200k_base`, not with the model's own tokenizer.
- [x] Builds: the MCP tool reads the screen as that list: one line for each
      node that has a text, a description or a resource ID, or that can be
      clicked, edited or checked, in document order, without empty fields,
      with the short name of the class, and without bounds. `screen.read`
      leaves out a node that can be clicked and has no name, and this form
      keeps it. Bounds are an option of the tool, for a tap or a swipe by
      point.
      Bounds stay an option for information only, since the tools take no
      point. "Checked" is the node's `checked` state and "edited" a class
      that ends in `EditText`, because a node of `screen.read` says
      neither `checkable` nor `editable`.
- Decided by the operator, from a run on a real phone: the MCP adapter
  serves no tap or swipe by point until the owner can tell that the screen
  changed without a write. During a `puppetroid run` in a shopping app, a
  popup closed between the read and the write, and no write went through
  the owner, so the version did not move. A tap by selector then failed
  with `no_match` and touched nothing, while a tap at the popup's old
  point hit a banner of the screen below and opened a web page that nobody
  asked for. Points wait for the open decision on what "the screen
  changed" means and for `screen.capture`. The owner still takes `seen` on
  `input.tap` by point and on `input.swipe`, so this is a choice of the
  adapter's tools, not of the contract.
- [x] Builds: the MCP tool `swipe`, which swipes once across the node of
      a ref or a selector, `left`, `right`, `up` or `down`, the way the
      finger moves, for a pager or a list where no target can be named.
      `input.swipe` takes `selector` and `direction` in place of `from` and
      `to`, so the owner keeps the turn, `seen`, the read after and the
      record, and the agent sees no point. The owner resolves the node as
      a tap does and moves the finger through its middle from a fifth
      inside one edge to a fifth inside the other in 300 ms: the start
      stays inside the node and clear of the system's edge gestures, and
      three fifths of a pager's width turns one page however slow the
      finger. The check `mcp` swipes the test app's pager to its next page
      and back and its row of cells once.
- Known gap of the compact form, from a run on a real phone: a Jetpack
  Compose screen may leave out `clickable`. A map app's search field was a
  `ComposeView` whose clickable parent had no clickable flag, and only its
  `TextView` carried a name, so the line of that name was enough. A Compose
  button with no name and no clickable flag would have no line at all. The
  form adds no guess for it.
- Measured on a real phone, not explained: a tap by selector on a map
  screen took 3.01 s, and a text 0.65 s. A tap by selector first calls the
  server's `waitForIdle` with 2 seconds, `SETTLE_MS` in `phone.tap`, and a
  map that animates may never come to rest within it. That guess is not
  checked. The latency of every MCP tool that taps by selector carries it.

The next items come from DroidPod
([github.com/HyunSeob/droidpod](https://github.com/HyunSeob/droidpod), MIT),
an MCP server that runs as an app on the phone. Its `docs/tools.md` and
`contract/mcp-tools.json` describe them. DroidPod returns the settled tree
after every input unless `return_tree` is false, gives each node a
`node_id` that is valid only for the latest tree, answers several matches
with `ambiguous_selector` and `candidates[]`, and refuses a tap at the
coordinates of an older screenshot with `stale_screenshot`. None of the
items is built in puppetroid.

- [x] Builds: `then`, an optional argument of `app.start` and the
      `input.*` ops. With `then: "read"`, the result holds, beside the
      outcome, the screen after it comes to rest, in the form of
      `screen.read`, with its `version`. The agent then needs no second
      call to see what its tap did. Without `then`, the op answers as
      today.
      `screen.scroll` takes it too. The result's `screen` holds every
      node, as `screen.read` with `all`, the `version` after the write,
      and `rested`. The wait is `rest` seconds, 5 by default and at most
      the turn's longest wait, chosen so that a screen drawing for about
      four seconds still ends at rest while a map that never rests costs
      five seconds a write. A screen still changing is read anyway with
      `rested` false. A failed write reads too; `unknown` and `stale`
      read nothing. The read runs inside the write's turn, so its
      `version` is the one a `screen.read` right after names. The MCP
      write tools always send it and keep that version as the next
      `seen`, so the agent's next write needs no `nodes`. `run` sends no
      `then`: uiautomator2's writes return nothing to put it in.
- Measured in the check `mcp`, on the emulator under KVM: an agent's step
  that taps a button and then has the screen, five steps a run after one
  to warm up, three runs of each side on the same host, the last pair on
  the phone-side search of writes, while other VM checks ran beside them.
  A `click` that shows the screen after it took 2.32, 2.31 and 2.29 s at
  the median, every step from 2.24 to 2.34 s. Before this change, `click`
  then `nodes` took 1.82, 1.93 and 1.94 s, from 1.78 to 2.19 s, and
  `click`, `wait_idle` and `nodes`, which also waits for the rest, 3.52,
  3.70 and 3.58 s, from 3.43 to 4.39 s. The owner spent 2.19 to 2.28 s of
  the new click in its op, against 1.11 to 1.30 s for a tap without
  `then`, and the difference of about 1.1 s is the quiet second that ends
  the wait on a screen at rest, plus the read. So a step with the screen
  at rest costs 1.2 to 1.4 s less than the three calls, which start the
  server three times, and 0.35 to 0.5 s more than the two calls that read
  without waiting. The model's turn between two tool calls, which the
  second call costs an agent and which takes seconds, is not in these
  numbers. On the screen that draws 7 lines over 2.1 s, `app_start` with
  the screen answered in 3.79 to 3.91 s, and on one that draws for 9 s in
  4.87 to 4.97 s, still changing.
- [x] Builds: three follow-ups of `then: "read"` and the known popups.
      A write whose screen made the response line longer than its limit
      became an error, so the caller lost the outcome of a write that had
      run and could write twice; the owner now leaves `screen` out, sets
      `unread` to `too_large` and keeps the outcome. A `stale` for a known
      popup now holds, with `then: "read"`, the screen after the popup
      closed, read in the same turn, so the agent needs no `nodes`. The
      MCP adapter's text for that `stale` names the popup instead of
      another writer. `tests/test_then.py`, `tests/test_popups.py` and
      `tests/test_mcp.py`.
- [x] Built for the phone ops: a selector that matches several nodes and
      has no `index` fails the op with `ambiguous`, lists the matches as
      `nodes`, and taps and types nothing. See
      [Phone ops](design.md#phone-ops).
- [x] Built: the MCP tool shows the candidates of `ambiguous` as lines of
      the compact read with bounds, each led by the `instance` that names
      it, so the agent picks one without another read. A node ID waits for
      the next item. See [the MCP adapter](design.md#the-mcp-adapter).
- [ ] Builds: a node ID on each node of `screen.read`, and a node ID in
      place of a selector on `input.tap` and `input.text`. An ID is valid
      only for the `version` that the read returned. An op with the ID of
      an older version is refused with `stale` and the current version.
- [ ] Builds: `screen.capture` returns an image of the screen with its
      `version`. `input.tap` by `x` and `y` carries that version as `seen`,
      and the owner refuses it with `stale` when the screen changed since
      the capture. This serves apps whose accessibility tree is incomplete,
      such as a map, where no node names the place to tap. Only an adapter
      with the `screen` capability of L5 in [claim-plan.md](claim-plan.md)
      calls `screen.capture`. Its audit rule is the keyed hash of the image
      and its size in bytes.
- [x] Unit: an op with `then: "read"` returns the screen after it, and
      the `version` that a `screen.read` right after it returns.
      `tests/test_then.py`, and for the tools `tests/test_mcp.py`.
- [ ] Unit: a tap by the node ID of an
      older version, and a tap at the point of an older capture, are
      refused with `stale` and touch nothing. `screen.capture` from an
      adapter without `screen` is refused, and its record holds a hash and
      a size and no image.
- [x] Unit: a write with a current `seen` runs; one after another writer's
      op is refused with `stale`; a write with `seen` waits while a lease
      holds the turn and runs after it; neither a lease nor `seen` is refused.
      `tests/test_seen.py`, and for the tools `tests/test_mcp.py`.
- [x] Live: an agent reads, taps and types in the emulator through MCP; the
      records show each tool call; the agent cannot reach `device.shell`.
      The flake check `mcp` drives the adapter with the official MCP SDK's
      client, which connects at 2026-07-28 after its `server/discover`
      probe, and lists the tools once more with the 2025-11-25 handshake.
      Each tool call that reached the owner is one
      record of `adapter:agent` with its own `ref`. `tools/call` of
      `device.shell` is no tool, and the adapter's user gets
      `device.shell is for the CLI only` from the owner.
- [x] Live: while the agent waits for a model's answer, a chat adapter's
      lease opens and closes without waiting for the agent; the agent's next
      tap is refused with `stale` and succeeds after it reads again.
      In the check, a screen adapter opens its lease with `wait` 0 while
      the agent sleeps 25 seconds after a read, types into the field and
      closes. The agent's tap answers `stale` with no adb command, and after
      a read its tap sends the text that the other adapter typed.
- Measured in the check `mcp`, on the emulator under KVM, as the time of
  each tool call at the client: `nodes` 0.59 s median of 5, `click` 1.25 s
  of 2, `set_text` 0.77 s, `wait` 0.80 s of 3, `app_start` 1.38 s. The
  prediction was 2.5 s for `nodes` and 3 s for `click`, from a guess of 1 to
  2 s to start the server; the start took about 0.3 s: a push of 70 to 85 ms,
  the spawn and its `listening`, and a forward of about 40 ms. The owner
  answers before it stops the server, so the stop adds nothing to the call
  but holds the turn a moment longer. A tap waits for `waitForIdle` before
  its dump, and that wait may be most of the 0.5 s between `nodes` and
  `click`; the check does not split it. In the check `lease` on the same
  host, a `screen.read` inside a lease, with the server running, took a
  median of 0.027 s, so the start of the server is most of a `nodes` call.
- [x] Builds: the MCP adapter closes its event loop when it stops.
      `Link.close` stops the loop and joins its thread but never closes the
      loop, and a run of the unit tests under `-X dev` warns of the unclosed
      loop. A unit test that stops the adapter and finds the loop closed
      proves it. With the loop closed, the unit tests under `-X dev -W
      error::ResourceWarning` leak nothing, and the version test no longer
      collects garbage before it captures stderr.
- [x] Builds: `notifications.act` moves the `version`. It can open an app
      without the turn and so change the screen, but the count does not
      move, and an agent's write with an older `seen` passes after it.
      The act adds one to the count once it answers, and takes no turn: the
      turn would make a chat adapter's action wait behind an agent's lease.
      A write with `seen` that starts while the action runs may still pass.
      Later the act took the turn after all, because a read beside it could
      also name the count from after the action. See
      [An action in the write turn](design.md#an-action-in-the-write-turn).

## R5: a screen read in parts

This step is a draft. Its items will change as the screens of real apps
show what they need.

`screen.read` returns a flat list of nodes. Each node has its text, its
description, its resource ID, its class, its bounds and its flags, and no
node says which node holds it. On a list of search results in a map app,
the read is one run of lines: a place's name, its distance, its address,
a button "call", a button "directions", then the next place's name. Which
"call" belongs to which place shows only in the bounds, and an agent reads
the whole list to pick one place.

R5 reads a screen in parts, as a page shows collapsed sections that open
on demand. The first read names the screen's regions, each with its node
ID and a one-line summary. Opening a region lists its items, each as one
line. Opening an item lists its nodes and the actions they offer.

```text
read             [r1] search bar: "<query>"
                 [r2] tabs: places, buses, stops
                 [r3] list, 3 items, scrolls
                 [r4] map
open r3          [i1] <place> · <kind> · open now      4 actions
                 [i2] <place> · <kind>                 3 actions
open i1          [n7] address   [n8] call   [n9] directions
```

The parts come from the tree, not from any app:

- An item is one child of a container that scrolls, such as a
  RecyclerView or a LazyColumn.
- A region is a direct part of the window: a bar, a tab row, a list, or a
  view without children that the tree describes, such as a map.
- The summary of a part follows the order in which TalkBack, Android's
  screen reader, announces a node. A part with a description is
  summarized by that description. A part without one joins the texts and
  descriptions under it in document order. The summary is cut to one
  line, and it counts the nodes under it that can be clicked, edited or
  checked.
- A node that can be clicked is one item with everything under it, as
  TalkBack makes it one stop of its focus.

The rule leans on Android's accessibility conventions and not on any app.
Apps follow them to different degrees, as the screens of the first live
tests showed:

| Screen | How an item named itself |
| --- | --- |
| A route in a map app's directions | Its container had a description that sums up the route, step by step |
| A place in the same app's search results | A button that can be clicked held the joined texts of its name and kind |
| The search field of the same app | A Jetpack Compose view: only a child text carried the name, and no node said it could be clicked |
| A popup of a shopping app | A button with an English description and no text |

The live tests also showed what a read in parts must cope with:

- A list of results drew a few seconds after the screen that holds it, so
  a read right after a tap missed it. A read in parts answers after the
  screen comes to rest, as R4's `then: "read"` does.
- A search for a place named several of them, such as the campuses of one
  university. The parts make such a choice one line per candidate, and the
  agent asks the person when the request does not decide it.

The node IDs are those of R4: valid only for the `version` of the read
that returned them. Opening a part with the ID of an older version is
refused with `stale`, as a tap by such an ID is.

- [ ] Depends on: R4's node IDs.
- [ ] Builds: `screen.read` returns, for each node, the index of the node
      that holds it and whether it scrolls, in the contract and the
      uiautomator server's dump.
- [ ] Builds: the MCP tools `read` and `open`, which return the parts as
      lines, and `tap` and `type` by the ID of a node they returned.
- [ ] Measure: for the screens of R4's measure and a list of search
      results, the tokens of the first read and of the reads that reach one
      item's action, against the compact read of R4.
- [ ] Unit: a list of three items under a scrolling container gives one
      region with three items, each with its texts and its count of
      actions; an item with a description is summarized by it, and one
      without by its children's texts; an ID of an older version is
      refused with `stale`.

Open questions of the draft:

- How screens that are no list, such as a form or a settings page, break
  into parts.
- Whether the rule finds the items of a Jetpack Compose list. A Compose
  screen can leave out `clickable` on a node that acts, as the search
  field of a map app did.
- Whether the uiautomator dump shows a Compose node that merges its
  children, through `mergeDescendants` or `clearAndSetSemantics`, as one
  node, or shows the children as well.
- How often an app's description of a part disagrees with what the part
  shows, such as a description that was not updated.
- Whether `open` reads the screen again or answers from the read it
  refines, and so how a part stays current while the screen moves.

## R6: the agent's view

Measured on the real phone after the deploy of R4 and its follow-ups, with
`puppetroid run` on the phone's host: the start of the uiautomator server
cost 1.2 to 1.3 s (the first `nodes` of a lease took 1.94 to 2.04 s, the
next ones 0.59 to 0.85 s, three leases), against 0.3 to 0.5 s on the
emulator. A read of a screen at rest took 0.14 to 0.26 s, `screen.info`
0.02 to 0.05 s, `wait_idle` on a screen at rest 1.02 s every time, and
after a tap 1.18 to 1.59 s. A tap by selector took 0.87 to 1.06 s. `dumpsys
window` took 155 to 177 ms. An MCP step outside a lease, a start, a tap, the
wait and the read, adds up to about 4 s, and the start and the wait are more
than half of it.

A prototype rendered three real screens, a map app's booking page, a saved
list and a shopping app's home, the way browser agents render a page
(Playwright's AI snapshot, agent-browser, browser-use): a role instead of a
class, a ref only on a node that acts, a clickable wrapper folded into one
line named by the text inside it, a `resourceId` only as a hint where a node
has no name, and no node of zero size. The screens took 23, 28 and 11 % of
the characters of today's compact form (4609, 1628 and 5298 characters), with
30, 15 and 26 refs. One visible name of 25 was lost, a label inside a named
button. A delta of the list before and after a swipe was larger than the
whole screen, because the prototype numbered refs anew on each read.

The layers stay as they are. The owner keeps what belongs to the device: the
turn, the `version`, and how long the server runs. The MCP adapter, which
authenticates each agent by its token, keeps what belongs to an agent: its
refs and the screens it showed, by their names. The owner has no session
and no op to open one; an agent never says it is done, and the adapter, not
the owner, knows who the agent is. Appium keeps sessions in its server
because its server is both the layer that takes clients and the driver, and
its session owns the device; puppetroid has split those layers.

- [x] Builds: a device option `serverIdle`, seconds, default 0. After an op,
      the owner leaves the server running that long, and the next screen op
      of any party within it skips the start. A lease that takes the turn
      stops a warm server first, so nothing from before the lease reaches it.
      A server whose last call ended `unknown` is never reused. 0 keeps
      today's behavior, for a phone with accessibility services that the
      server unbinds while it runs. Measured on the emulator in the `mcp`
      check, two rounds of each setting, six steps a round: a click step
      outside a lease took a median of 2.29 and 2.33 s with `serverIdle` 0
      and 1.42 and 1.40 s with 10, and a `nodes` step 0.53 s against 0.12
      to 0.13 s. With 0 each round started the server 15 times, once per
      op; with 10 it started once. The owner's own time for the tap fell
      from 2.16 to 2.34 s to 1.29 to 1.39 s (one outlier of 1.96 s), and
      for the read from 0.46 to 0.57 s to 0.05 to 0.10 s. A warm click step
      is now the owner's tap, its wait for the screen to rest and the read
      after it, about 50 ms of it the adapter and the MCP client.
- [x] Builds: the MCP form of a screen. A role (`button`, `textbox`,
      `checkbox`, `switch`, `text`, `image`); a ref only on a node that is
      clickable, long-clickable, checkable or editable and has a size; a
      clickable node with no name of its own named by the texts inside it,
      and those texts not repeated; a `resourceId` without its package, and
      only as a hint on a node with no name; names cut at 80 characters;
      states only when not the default. `contract/mcp.json` changes with it.
      Each node of `screen.read` now carries `checkable` and `parent`, the
      place of the nearest node above it in the same list, and the adapter
      builds the lines from that tree. A label inside a button that has its
      own name keeps its own line, and a test checks that every text and
      description of a node with a size shows. `click`, `long_click` and
      `set_text` take `ref`, numbered anew on each read: the adapter keeps,
      per client, a table from a ref to a selector that names that node
      alone on the screen it showed, and selectors still work. `bounds`
      left the tools. Measured: the two screens of the unit tests went from
      370 and 817 characters in 8 and 20 lines to 114 and 356 in 8 and 15
      (31 and 44 %); the three real screens above went from 11535
      characters in 282 lines to 1942 in 100 (17 % of the characters, 35 %
      of the lines), with 71 refs and 0 of 99 visible names lost. The role
      and the ref of each node that acts now take 826 of those characters,
      and the names with their quotes 808.
- [x] Builds: refs that last. The adapter keeps, per agent, a table from a
      ref to the identity of its node: class, `resourceId`, name and the path
      of its ancestors. A ref keeps its number while a later read shows the
      same identity, and a number is never given to another node. A write by
      ref sends that identity as a selector; the owner finds it on the phone
      and acts only on exactly one match, as with any selector, so "the
      screen changed" needs no definition of its own. The identity holds each
      ancestor that has a text, a description or a resource ID, and the table
      keeps the 4096 identities read last. A ref no longer falls back to
      `index`: the owner and the server count `instance` in the same order
      on one screen, but the adapter counted on the screen the agent read and
      the owner on the screen at the write, and a node an app adds between
      them moves no version. A node that no identity names alone shows no
      ref. Measured on the three real screens above, with five or six reads
      of each: the identities name 29 of the 71 nodes that act alone, and
      each keeps its number over all the reads of its screen. 38 of the 42
      left without a ref are a clickable row with no field of its own under
      no named node, named by the texts inside it. Computing the identities
      of a screen took 5 to 23 ms.
- [x] Builds: a row's ref through a text inside it. A node that acts and
      that its identity does not name alone takes the identity of the first
      text inside it that is named alone and whose tap only the row
      receives; the owner taps the text, and Android hands the touch to the
      row. The line still names the row. On the same reads, 62 of the 71
      nodes that act have a ref, all 15 of the list screen among them, and
      each keeps its number over all the reads of its screen. Of the 9
      left, 4 are a second node of the same text and 5 a row with no text
      inside it. Computing the identities of a screen took up to 25 ms.
- [x] Builds: a budget and the dialog first. A screen over a budget of
      3000 characters keeps its first 80 % and last 20 % with a line that
      names `nodes within`. browser-use cuts a page at the same number, and
      the largest of the three real screens above takes 963. A dialog on top
      is shown alone without `dumpsys window`: the server already dumps only
      the active window, which holds the focus, so a read pays nothing for
      it, where `dumpsys window` would name the same window for 155 to 177
      ms more. The `mcp` check reads the test app's notice dialog as its two
      lines alone.
- [x] Builds: deltas. After a write with `then: "read"`, the adapter shows
      the lines added and removed since the screen this agent last saw, and
      the whole screen when the app changed or the delta is over half of it.
      The adapter keeps, per agent, the lines of the screens it showed with
      the package of their reads, and compares lines by their text, refs
      included. The base is the screen that the write names, see below. A write that changed nothing says so in one line.
      `screen.read` and the screen of a write now carry `package` from the
      dump, which costs nothing, where `screen.info` is another op. The whole
      screen also comes after `nodes within`, after a write that failed, and
      with `full` true. A screen that the budget cut is no base, since the
      agent never saw its middle. The head of the
      changes takes about 100 characters and counts toward the half, or three
      new lines on the notes screen of the unit tests would answer more than
      its 182 characters. Measured on the fixtures of the unit tests: a tap on the
      shop screen's switch answers 150 characters against 378, and a tap that
      opens the notes screen changes 23 lines in 520 characters and answers
      the whole screen, 147. In the `mcp` check the send tap, which adds one
      line to a screen of 12, answered 133 characters against 273 for the
      whole screen, and of the 27 answers `done` 8 were the same screen, 2
      changes and 17 whole screens. Between consecutive dumps of the saved
      list and the map home of the prototype above, 9 of 10 pairs showed the
      same lines, 71 characters against 440 to 963, and the swipe of the list
      changed 17 of 18 lines and answered the whole screen. Changes pay on a
      screen of 20 lines or more where a step changes a few; a swipe or a new
      screen gets the whole screen.
- [x] Builds: a write names the screen it acts on. The adapter kept one last
      read per client and moved it when the owner answered. So an agent that
      gave up on a slow tap and sent it again tapped twice, a second
      conversation on the same token wrote without a read, and a `wait`,
      which shows nothing, opened the way to a write. Now each answer that
      shows a screen gives it a name of five random letters, and each write
      tool requires that name as `screen`. A screen's name costs 14
      characters in `nodes` and 2 in a write's answer, and the argument about
      17 in each write. See [the MCP adapter](design.md#the-mcp-adapter).
      `tests/test_mcp.py`, `spec/shown_screen.qnt`, and the check `mcp`,
      whose client gives up on a tap and sends it again.
- [ ] Measure: an MCP step on the real phone with `serverIdle` set, against
      the 4 s above.

Not now: an owner session, a toast history (the server keeps only the last
toast, so two equal toasts look like one), operator attach, and R5, whose
parts the budget and `nodes within` mostly cover.

## Open

- Whether the operator may also call `notifications.reply` and `sms.send`
  from a run, and how a script asks the person before it sends. R2 left them
  with adapters: the notification ops go by the adapter's name, which owns
  the acknowledgements of the feed, and by its `requires`, which picks the
  packages, and an operator has neither.
- Whether `run` scripts are Python only. They are Python today.
- A screen unlock that needs a password. `device.shell` records its `argv`
  and `stdin` in clear, so a password must not go through
  `puppetroid shell`. The planned path reads the password on standard
  input, enters it on the phone, and records only its keyed hash. Until it
  lands, a person unlocks the phone by hand.
- What "the screen changed" means for a node ID and a capture. The `version`
  moves only for writes through the owner, and a change that the phone makes
  on its own, such as a dialog, does not move it. DroidPod also refuses a
  screenshot's coordinates after a change of the screen's size, its
  orientation, the app in front, or the active window. `screen.info` now
  reads the first three in one server call. Whether the owner compares those
  at the op as well, and how a node ID finds its node in a window that
  changed without a write, is not decided.
  Measured on the real phone, with plain dumps about 4 s apart and no
  input: a map app's home (108 named or clickable nodes, 6 dumps), a saved
  list of places in it (39 nodes, 4 dumps) and a shopping app's home (44
  nodes, 6 dumps) never changed, so a node ID checked by its node alone, by
  its node with its ancestors and the siblings of its row, or by the whole
  tree stayed valid on every screen at rest. A short swipe on the list moved
  the bounds of 37 of its 39 nodes, so every check refused them alike. The
  three checks differ only where one part of a screen moves while the rest
  stays, and none of these screens did that within the 20 s of the dumps.
- What a `screen` adapter may reach. It acts on the whole screen of its
  device, and a real phone showed actions that cannot be taken back: a
  map app's "전화" button on a place calls the number outside the `calls`
  claim and its records, and shopping apps have "구매". The operator keeps
  the capability open for now and has deferred a limit.
  [Open decisions](design.md#open-decisions) has the same item.
- Whether the server may stay between the ops of an agent. Each op outside a
  lease starts and stops the uiautomator server, about 0.5 s of each tool
  call, because Android unbinds every accessibility service while the
  server is attached. Keeping it until another party takes the turn, or for
  a few idle seconds, would save that time and leave those services unbound
  for as long.
- How the operator watches and takes over a device, as `puppetroid attach
  [device]` with `--view`, `--hold` and `--control` and keys behind a
  prefix. The video goes through the owner, which starts scrcpy's server
  for a client whose adb calls a stand-in turns into owner ops, so it is
  recorded and needs no tunnel to the adb socket. One gap must close
  first: scrcpy's touches reach the phone over its control socket, not
  through owner ops, so they do not move the `version`, and an agent's
  write with an older `seen` would still pass after the operator's hand
  changed the screen. The owner relays the control socket and counts each
  touch, or moves the `version` once when a `--control` lease ends. The
  operator takes this up again once the items above are built.
