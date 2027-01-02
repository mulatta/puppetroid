# The screen

Adapters, scripts and agents read and drive the screen of a phone through
the owner's phone ops. [The write turn](write-turn.md) orders the parties
that write.

## Phone ops

A phone op reads or changes the screen. Each one runs while its caller holds
the write turn, so that no other party moves the screen under it. [The
uiautomator server](#the-uiautomator-server) says when its server runs. The
CLI needs a lease. An adapter whose `requires` sets `screen` either opens a
lease or takes the turn for one op, see [A phone op outside a
lease](#a-phone-op-outside-a-lease). So does an adapter with a list of apps, and
the list limits each op, see [The apps of an adapter](#the-apps-of-an-adapter).
An adapter with grants needs a lease, and its grant limits each op, see
[The screen of a macro](#the-screen-of-a-macro).
The owner turns each op into calls to that server, except `app.start`, which
goes over adb. An adapter never sees those calls, so the server can change
without a new protocol version.

The screen of a phone op is the window in front. The status bar, a keyboard,
and a window of another app are not part of it. A node that is scrolled out of
view is not part of it either.

A selector names a node on the screen. It is a JSON object with at least one
of these fields:

| Field | Matches |
| --- | --- |
| `text`, `desc`, `res_id`, `class`, `package` | A node whose attribute equals the value |
| `within` | A selector. The node must lie under a node that it matches |
| `index` | Which match to take, in document order, from 0 |

A value is a string that is not empty. A field that the table lacks is an
error, because a misspelt field would otherwise widen the match. An `index`
inside `within` takes one of several containers.

`input.tap` and `input.text` write to the one node that their selector names.
A selector that matches no node fails the op with the reason `no_match`. A
selector that matches several nodes and has no `index` fails it with
`ambiguous`, and the result lists the matches as `nodes`. A selector whose one
match has `enabled` false fails it with `disabled`, and the result lists that
node as `nodes`: Android takes a touch on such a node, and the app ignores it.
Nothing is tapped or typed in any of these cases.

[The reference of the owner's ops](../reference/owner.md) lists each phone op:
who may call it, its claim, its write turn, its arguments and its result.

Each write takes `then`, optional. With `then` `read`, the owner waits after
the write until the screen comes to rest, as `screen.wait` until `idle` does,
for `rest` whole seconds, from 0 to the timeout of the lease, or outside a
lease to the device's `leaseTimeout`. The default is 5, or that limit when it
is lower. It then reads every node, as `screen.read` with `all` does, before
it gives the turn back. The result holds, beside the outcome, `screen`:
`nodes`, `package`, `version`, and `rested`, which says whether the screen
came to rest within `rest`. A screen still changing at the end is read anyway,
because the caller would read it next. `version` is the count after the write,
the one that a `screen.read` right after it returns, so a caller outside a
lease sends it as `seen` with its next write. A failed write reads too:
nothing was written, and the screen shows why. A write whose outcome is
`unknown`, or that was refused with `stale`, reads nothing, except a `stale`
for a [known popup](#known-popups), which reads the screen after the popup
closed. When the wait or the read after the write gets no answer, the op still
answers its outcome, without `screen`, and the next op starts the server anew,
as after `unknown`. A `screen` too large for the response is left out with
`unread` `too_large`, see above. The `screen` of an app that the adapter may not
use is left out with `unread` `outside_grant`, see [The apps of an
adapter](#the-apps-of-an-adapter). A `screen` that the audit could not take is left out
with `unread` `not_recorded`. `rest` without `then` is an error.

The wait ends with a quiet second, so five seconds fit a screen that draws for
about four. A web view on a real phone showed all but two of its nodes 4.4
seconds after a tap. A screen that never comes to rest, such as a map that
animates, holds the turn up to five seconds longer for each write, and a caller
that knows it gives a shorter `rest`.

The `url` of `app.start` needs a scheme, and the owner refuses one with a
space or a control character, or of the schemes `file`, `content`,
`intent`, `android-app`, `javascript` and `data`, which reach the phone's
files or name a component. Any other scheme passes, `https` and an app's own
scheme alike, because each app names its own. The url reaches `am start` as
one word, never inside a shell string. The category `BROWSABLE` limits the
link to the activities that accept links from outside their app, as a link
tapped in a chat does.

A node is `{"class", "res_id", "text", "desc", "bounds", "clickable", "long_clickable", "enabled", "checkable", "checked", "selected", "parent"}`.
`bounds` is `[left, top, right, bottom]` in pixels, and covers the part of the
node that is visible. `res_id`, `text`, and `desc` are empty strings when the
node has none. `parent` is the place, from 0, of the nearest node above it in
the same list, or null when the list holds none. A reader rebuilds the tree
of the screen from `parent`, without the nodes the list leaves out, and so
tells which texts lie inside a clickable node. Without `all`, a node's
`parent` is the nearest node above it that has a text, a description or a
resource ID.

While a window opens or closes, `bounds` is not where the node comes to rest.
Android animates the window and reports each node where one frame of that
animation drew it. `app.start` answers `done` before the animation ends. On
the emulator of the `lease` check, the animation took about 0.4 seconds, and a
read during it gave `[38, 169, 282, 206]` for a button that rests at
`[0, 127, 320, 175]`. A touch at a point that an adapter computes from such
bounds can miss the node. A tap by selector waits for the animation.

`screen.read` returns the short form by default because a whole tree is large.
One screen of a messenger held about 100 nodes, and its full dump was over
80000 bytes, while about 30 of its nodes had a text, a description, or a
resource ID.

`screen.info` and `screen.toast` each make one call to the server and do
not dump the window. A toast is not part of the window, so no `screen.read`
shows one, and a toast such as one that says a slot is taken may be all
that answers a tap. The server learns of a toast only from the
accessibility event that Android sends when the toast shows, and keeps the
text of the last one while it runs. A lease keeps the server from its first
phone op to its end. So inside a lease `screen.toast` reads a toast back
after the write of the same lease that showed it. [The hold of an
agent](#the-hold-of-an-agent) keeps the server in the same way, so an op
outside a lease reads back a toast from the time of an earlier op of its hold.
The first op of a hold starts a server that has seen no toast. With
`serverIdle` above 0 it may find a server that an earlier op of any party left
running, and then it can read a toast from the time of that op. `screen.toast`
gives the last toast, not a new one, so a script that wants the toast of one tap
reads before and after it.

`screen.wait` replaces a fixed sleep after a write. The owner asks the server
every half second whether a node matches and answers once, so no event stream
crosses the socket. Each ask is one search on the phone, not a dump. When
`present` holds, the owner reads the screen once for `nodes`. A `timeout` of 0
asks once.

With `until` `idle`, the wait ends when the screen comes to rest: no window,
the status bar and the keyboard included, has changed its content for one
second. `met` says whether that came within `timeout`. A wait gives up once
less than a second of it is left, because so short a time cannot show the
rest, and a `timeout` below one second never sees it. A list that an app
fetches, or a web view, can draw for seconds after `app.start` or a tap
answers, and on a real phone a read right after missed it. See below for how
the owner hears the changes.

A write has one of three outcomes, the same three as a reply:

| Outcome | Meaning |
| --- | --- |
| `done` | The phone took the action. It does not say that the app did what the adapter wanted |
| `failed` | The action did not run. `reason` says why |
| `unknown` | The request for the write, or for the tap on a [known popup](#known-popups) before it, left and no answer came in time, or the phone left before one came. The action may still run on the phone |

| Reason | Meaning |
| --- | --- |
| `no_match` | The selector matched no node |
| `ambiguous` | The selector matched several nodes and had no `index`. `nodes` lists them |
| `disabled` | The one node that the selector matched has `enabled` false. `nodes` lists it |
| `stale` | A tap by picture met [another window than the one of the picture](#a-tap-at-a-point-of-a-picture), or a write with `seen` met a device on which another write ran since that version, that was unplugged since then, or on which the owner just closed a [known popup](#known-popups). `version` is the current one, and `popup` names the popup the owner closed. With `popup` and `then` `read`, `screen` holds the screen after the popup closed, at that `version` |
| `no_launcher` | Android found no launcher activity in the package of `app.start`, or the phone lacks the package |
| `no_handler` | Android found no activity that opens the `url` of `app.start`, in its `package` when it is given |
| `outside_grant` | An app is in front that the adapter's [list of apps](#the-apps-of-an-adapter) lacks, or, in a lease with a grant, another app than the grant's, and the op needs its app there. Nothing was pressed, typed, swiped, or scrolled. `version` is the current one. The reads answer it too, with the outcome `failed` |
| `capture_not_allowed` | The adapter may use the app in front, and the host does not let it capture that app. `version` is there after `screen.capture` |
| `capture_blocked` | `screen.capture` met a window that forbids screenshots |
| `moved` | The window in front changed, or the phone turned, while `screen.capture` took its shot |
| `rejected` | The phone did not take the touch, the key, or the text. A field that cannot be edited rejects a text |
| `error` | The server answered with an error, or `am start` did not report that the activity started. `detail` has its text |

An op has no outcome and answers with an error when nothing that writes was
sent: the connection holds no lease, an argument has the wrong shape, the
server did not start, or the wait or the read of the screen before a write got
no answer.
A read that gets no answer is an error too. After that error, and after
`unknown`, the next op of the lease stops the server and starts a new one, as
[The write turn](write-turn.md#the-write-turn) describes.

The owner never repeats an op. An adapter must not repeat a write whose
outcome is `unknown` before it has read the screen again.

A read matches its selector in the owner, against one dump of the window in
front. A write and a wait let the server search that window. The server's
search and its dump walk the same visible nodes in the same document order,
so a read, a wait, and a write agree on what a selector means. The calls that
follow were chosen for what their answer says:

- A write first asks the server's `objInfoOfAllInstances` for every match.
  One match that is enabled is tapped at the centre of its visible bounds, and
  no match fails with `no_match`. Anything else goes to a dump, where the owner
  resolves the selector as a read does, so `ambiguous` and `disabled` list
  nodes with every field of `screen.read`. The server's answer cannot name
  them: it has no resource ID, and for a selector with `within` its entry for
  each container is the first match under that container. With one match, that
  entry is null when the match lies under a later container, and the dump
  finds it.
- A tap is a touch at that centre. The server's own click by selector answers
  whether an accessibility event followed within half a second, not whether
  the touch was injected, so its answer cannot tell `done` from `failed`.
- Before a tap by selector looks for its node, the owner calls the server's
  `waitForIdle` with a limit of 2 seconds. The call returns when no
  accessibility event has come for half a second. Without it, a tap right
  after `app.start` missed its node in most runs of the `lease` check on a
  busy builder. The dump had the bounds of one frame of the opening
  animation. Android injects a touch only after the window animations have
  ended, so the touch went to a place that the node had left. Android's
  `AccessibilityWindowsPopulator` refreshes the bounds of a moving window
  every 0.45 seconds at the latest, and its source gives the reason: a client
  that waits half a second for idle must not get stale bounds. A tap on a
  screen that was already at rest waits for nothing. A screen that sends
  events all the time never comes to rest, and its tap goes out after the
  2 seconds.
- A wait until `idle` calls the server's `waitForWindowUpdate` for every
  window with a limit of one second, calls it again after each change, and
  stops at the first call that hears none. On the emulator, three rules ran
  five times each against a screen that added a line every 0.3 seconds and
  one that added a line every 0.8 seconds: this quiet second, the
  `waitForIdle` above, and two dumps half a second apart that are equal. On
  the first screen all three returned after its last line. On the second
  only the quiet second did, and the others returned with one, none and
  two of its four lines. The price is that second on a screen at rest,
  where `waitForIdle` returns in about 0.01 seconds. A pause in drawing
  longer than a second still ends the wait early.
- A key goes by its key code, because the server's named keys answer the same
  way as its click.
- A text goes with the selector in the server's own form, because only the
  server can set the text of a field. The owner always names which match it
  means. The server then searches the visible nodes of the window in front in
  document order, the same nodes in the same order as its dump, and finds the
  node that the owner resolved.
- A scroll goes to the server's `scrollTo` with both selectors in the
  server's own form and whether the container scrolls vertically, after the
  owner resolved the container from its dump.
  The server wraps Android's `UiScrollable.scrollIntoView`, which searches on
  the phone and answers once. When the target is in view already, it does
  not scroll. Otherwise it scrolls the container back to its beginning, up to
  30 swipes, and then forward, up to 30 swipes, and checks after each swipe
  whether a visible node under the container matches the target. A target
  more than 30 swipes from the beginning is not found. The rewind cannot be
  turned off, so a target below the current place costs the swipes back to
  the beginning too. A target with an `index` takes that match among the
  nodes in view, not in the whole list. `found` false comes after the
  container stopped moving at its end, or after the 30th swipe. On the
  emulator of the `operators` check each swipe took about 1.24 seconds:
  0.9 seconds for the swipe's 55 steps and 0.3 seconds before the next
  one, so the longest search, 60 swipes, takes about 74 seconds. The owner
  waits 120 seconds for this call, where every other call gets 60, which
  leaves room for an app that takes longer to settle between swipes.
- A wait asks the server's `exist` and names an instance on the last step of
  its selector, as a text does. With an instance the server searches only the
  window in front. Without one, it searches every window for a selector of
  one step. The server's own waits, `waitForExists` and `waitUntilGone`, look
  once a second, a period that Android's `UiObject` and `UiDevice.wait` fix
  and the server does not let a caller change. In the `lease` check they
  answered about a quarter second later than the owner's poll of half a
  second.
- An app starts over adb, not through the server. The owner asks the package
  manager for the launcher activity of the package and starts that activity
  by name with `am start -W`, in a cleared task, so the app shows its first
  screen whatever it showed before. Three things were seen on the emulator of
  the `lease` check. The server's own method to start an app fails when the
  shell runs the server, because Android refuses a start that names the
  package `android` from the uid of the shell. `am start` cannot resolve a
  launcher activity from the package alone. And `am start` exits with 0 when
  it starts nothing, so the owner reads `Status: ok` in its output. The op
  still waits for the server like every phone op, so a lease whose server does
  not start runs no op at all.

The ops leave these things out on purpose: a shell command, a call to the
server by its own method names, and the clipboard. [A picture of the
screen](#a-picture-of-the-screen) serves an app that draws its content without
nodes.

## A phone op outside a lease

An agent thinks for seconds between two tool calls. A lease held across that time would
hold every other writer of the device with it until its timeout, also when the agent had
nothing more to do. So an adapter whose `requires` sets `screen` may run a phone op
without a lease. The owner takes the write turn for that one op, in the same queue as a
lease, starts the uiautomator server unless one runs, runs the op and answers. The op
also begins [the hold of its adapter](#the-hold-of-an-agent), which keeps other parties
out until the next op. The server stays for as long as the hold lasts, so the next op of
the hold skips the start. The owner stops it when the hold ends, before the next party
gets the turn. A lease that ends the hold is the exception. It stops the server at its
first op, or at its end when it runs none. With the device option `serverIdle`, the
server stays for that many seconds after the op, also when the hold ends earlier, unless
a lease, a reconcile run or a `device.shell` stops it first. The next op outside a lease,
of any party, then uses it. See [the uiautomator server](#the-uiautomator-server).

Each device counts the writes that ran on it. The count moves by one for each
write op of a lease (`app.start`, `screen.scroll` and the `input.*` ops), each reconcile run,
each `device.shell`, each `notifications.act`, each return to `idleScreen` after a lease, each
[known popup](#known-popups) that the owner closes, each write with
`seen`, and each time the phone goes away. A read moves nothing. A phone that
is unplugged may be touched or rebooted before it comes back, so a `seen`
from before the unplug is `stale` even when the write waited for the turn
the whole time and runs ahead of the reconcile run that the reconnect asks
for. `screen.read`, `screen.wait`, `screen.info` and `screen.toast` return
the count as `version`. The owner takes it while the op holds the turn and
before the op reads the phone, so a `version` is never newer than the screen
it names. The count
starts at a random number each time the owner starts, so a version from an
earlier owner does not match. The count is the owner's: a change that the
phone makes on its own, such as a dialog or a popup that closes, does not
move it. A selector, which the owner resolves at the time of the op, covers
that case. A point does not, so an agent taps a point only [on a
picture](#a-tap-at-a-point-of-a-picture).

A read outside a lease needs nothing more. A write outside a lease carries
`seen`, the version of the screen that the caller acted on. When the turn
comes, the owner compares `seen` with the count, and again after it started
a server for the op. When they differ, it runs
nothing and answers `failed` with the reason `stale` and the current
`version`. Otherwise it runs the op, which moves the count, so the caller's
next write needs a new read. Only an adapter with the whole screen or with a list of
apps may send `seen`, and only outside a lease. The CLI gets
`seen is for an adapter with the screen`, and a write with `seen` inside a
lease gets `an op inside a lease takes no seen`. An adapter that writes with neither
a lease nor `seen` gets `this op needs lease.open first`. The record of the op keeps
`seen` as given.

A client sends no `seen` and gets no `version`. Each of its writes names a screen, and
the owner compares the version of that screen with the count. See [The screens of a
client](owner.md#the-screens-of-a-client).

## The hold of an agent

An agent reads the screen, thinks, and then writes. When another party wrote in
between, that write is `stale` and the agent has to look again. So a phone op outside a
lease also keeps the screen for its adapter after the op. This is a hold. It belongs to
the adapter on its device. The owner keeps it and not the adapter's process, so an
adapter that hangs cannot keep the phone. [A client](owner.md#the-client-socket) has a
hold as an adapter has, and what this section says of an adapter holds for it, except
that no connection of a client keeps its hold or ends it.

A hold begins with an op, a read too, when the adapter has none. The next ops of the
adapter belong to the same hold. It ends when the first of these happens:

| What ends it | `why` in [the audit](audit.md#the-audit) |
| --- | --- |
| `holdIdle` seconds passed since the end of its last op, 30 unless the host sets another number. While an op runs, this time does not count | `idle` |
| The adapter sent `screen.done` | `done` |
| `holdTimeout` seconds passed since it began, 300 unless the host sets another number. An op that runs then goes on to its end | `timeout` |
| A lease of the CLI or of the same adapter opened | `lease` |
| The last connection of the adapter closed. Not for a client | `gone` |
| A reload took the adapter or the client from the device, or left it neither the whole screen nor a list of apps | `unregistered` |
| [A client took the phone](write-turn.md#a-person-takes-the-phone), which also cuts off the op that runs | `taken` |

During a hold:

- A reconcile run, a `device.shell`, and a lease, a phone op or a `notifications.act` of
  another adapter wait for its end.
- The ops, the actions and the leases of the holder pass those who wait. So does the
  `device.shell` of a client that holds. Its `device.reconcile` waits for the end of its
  own hold too, so it sends `screen.done` first.
- A lease of the CLI does not wait for the hold, because a person asked for it. It waits
  only for the op that runs. When it wrote, the agent's next write is `stale`.
- What takes no turn waits for nothing, as without a hold: replies, SMS, calls and
  the files that an adapter puts on the phone.
- The uiautomator server that an op started stays, whatever `serverIdle` says. Android
  keeps the accessibility services of the phone unbound for that time, see [the
  uiautomator server](#the-uiautomator-server).

When a hold ends, whoever waited goes before the ops that the holder had asked for
meanwhile. An op that comes later waits behind them as any party does, and begins a new
hold when it gets the turn.

The outcome of an op does not matter. A write that ends as `stale` and a read of a phone
that is away begin a hold too, and so does an op whose connection broke or whose adapter
lost the screen in a reload while the op waited. Without another op, such a hold
ends `holdIdle` seconds after that one.

The hold saves the agent a second look and is no protection. `seen` still decides
whether a write runs.

### A lease that does not wait

`lease.open` with `unless_in_use` is refused with the reason `screen_in_use` while
another party uses the screen. The owner decides this in the step that would open the
lease or put it in the queue. A lease that already waits is refused as soon as another
party's hold begins or another party's lease opens. So the refusal says two things for
certain: another party used the screen, and nothing was done under this lease. No other
refusal has this reason.

Another party uses the screen while one of these stands:

- a hold of another adapter, also between two of its ops
- an open lease of the CLI or of another adapter
- a client that [took the phone](write-turn.md#a-person-takes-the-phone)

The lease waits for these, as one without the argument does:

- a reconcile run
- the end of a lease, which stops the server and returns to `idleScreen`
- one `device.shell`, one `notifications.act`, or the stop of a warm server
- an open lease of the same adapter

None of them is another party that keeps the screen for its own work. Most end within
seconds. The end of a lease on a phone that is away waits until the phone is back. Were
they a use too, an adapter that shares two files in a row would have the second one
refused while the phone returns to `idleScreen` after the first.

These limits remain:

- **A person who touches the phone by hand.** The owner does not see it. The reason is
  right when it comes, and a lease that opens does not say that nobody uses the phone.
- **An agent that never rests.** After each `holdTimeout` whoever waits goes first, and
  then the next hold begins. A lease with `unless_in_use` does not wait, so it is refused
  for as long as the agent works.
- **Several conversations of one client.** They share its hold, and `screen.done` of one
  ends it for all of them.

## An action in the write turn

An action of a notification can open an app, so it writes the screen like a
tap. `notifications.act` therefore waits for the write turn, holds it until
the companion answers, for at most 30 seconds, and moves the count of writes
before it sends the action. A write with `seen` that waited beside it is
`stale`. Before the action the owner stops a server that may still run an
abandoned call. A warm server runs no call, so it stays.

- During another party's lease or [hold](#the-hold-of-an-agent) the action waits until
  that ends and the parties that asked before it are done, which can take as long as the
  longest lease of the device, or its `holdTimeout`. An adapter that must handle events
  meanwhile awaits the answer in a task of its own. The owner holds back nothing else:
  the events, `notifications.ack` and `notifications.reply` go on, on the same
  connection too.
- An action of the adapter that holds the lease runs as one op of that lease,
  whichever of its connections asks. Otherwise an adapter that awaits the
  action before it closes its lease would wait for its own lease to time out.
- When the link is down or up under another `session`, or the `key` is gone,
  the op answers `not_connected`, `session_ended`, or `unknown_key` at once. The owner checks again when the
  turn comes. When the phone leaves in between, it may answer an error, and
  sent nothing.
- An action that waits gives up its place when its connection closes, and
  gets an error when the owner stops.

An action whose outcome is `unknown` may still run after the turn went on.
The owner cannot stop the companion as it stops the server. The companion
runs an action as soon as it reads the request, so only a link that breaks at
that moment leaves one behind.

Without the turn, an agent's read could return the nodes from before the action
with the count from after it, and a write with `seen` would pass while the action
runs. That is why a chat adapter's action waits even behind an agent's lease.

`notifications.reply` still takes no turn, because a reply action is meant to
work without the app's screen. An app whose reply action opens a screen
anyway writes beside the turn, and the count does not move.

## Known popups

Some apps show a dialog of their own on a screen that a script or an agent
expects, such as a notice with a button that closes it. A device declares
these under `apps.<pkg>.popups.<name>`, each with a `when` and a `tap`.

Before each write of a lease, and each write with `seen`, the owner asks the
server's `exist` for the `when` of each rule of the device, searched in the
rule's package in the window in front. At the first match it taps the rule's
`tap` the way `input.tap` taps a selector, waits until the popup is gone,
waits for idle with the 2 seconds of a tap, and asks again with the rules
left, so each rule closes at most once before one write. Each tap moves the
count and writes a `popup` record with the rule's name. Then the write runs
and finds its node on the screen that the popup covered. A write with `seen`
does not run: the count moved, so the owner answers `stale` with the rule's
name in `popup`, and the caller reads the screen again. With `then` `read`,
the owner rests and reads in the same turn after the popup closed, as after
a write, and the `stale` holds that `screen` at its `version`, so the caller
acts on it without another read. When that read gets no answer, the `stale`
comes without `screen`.

The popup is gone when `exist` answers false for its `when` twice in a row.
The wait for idle cannot tell this. It returns once half a second has passed
since the last accessibility event, and the tap goes out on a screen that
was already at rest, so it returns at once when the app has not handled the
touch yet. One false is not enough either. The server reads the window node
by node, and a window that closes in the middle of that lacks the `when`
while it is still the window in front. A later read of a closed window gets
no root, and the server then waits for the next window. The owner stops
asking at the first answer after 5 seconds that still shows the popup, and
asks every 0.1 seconds until then. A popup that stays costs a write those 5
seconds, and more on a screen that never comes to rest, where the server is
slow to answer. The write then runs on the screen as it is and answers what it
finds, such as `no_match`. The `popup` record is written after the tap and
before this wait, so it stands also when the wait fails.

A tap on the popup that gets no answer may still run on the phone, so the
owner treats it like any write without an answer: it sends the server
nothing more, and stops it before the next write or read of the device.
The caller's write does not run. In a lease its outcome is `unknown`, since
a write left for the phone and may still run there, so the holder reads the
screen before it tries again. With `seen` the answer is the same `stale`
with the rule's name in `popup`, and without `screen` even with `then`.

A device without rules asks the phone nothing more. Reads close nothing,
and a person who uses the phone is never in a lease, so a rule acts only
for a lease or a `screen` adapter. The server's watchers, which click on the
phone when a lookup of its own fails, stay unused: the owner's writes never
fail a lookup on the server, and the watchers' clicks would happen outside
the turn, the audit and the count.

## A picture of the screen

Some apps draw their content without nodes. A map names no street and no pin, so no
selector reaches one. `screen.capture` returns a picture of the screen as a JPEG, and
`input.tap` with `at` taps a point of that picture.

The host names each app that a client may capture, in
`puppetroid.clients.<name>.capture`, or writes `"all"` for every app that the client
may use: each app of its list, or any app when it has the whole screen. The default is
the empty list, and the right to use an app does not add the app to it. A picture
shows more than the nodes do, and it goes to the provider of the agent's model. An
adapter with grants and the CLI capture nothing.

A capture goes this way, in one write turn:

1. The owner asks for the window in front: its app, the size and the rotation of the
   display, and the type, the bounds and the title of each window on it. When the host
   does not name the app, no shot is taken.
2. It takes one shot.
3. It asks for the window in front again. When the app is another one that the host does
   not name, the answer is `capture_not_allowed`, and after any other change `moved`.
4. It answers the shot, scaled so that the longer side is at most 1200 pixels, with
   an ID.

The picture starts below the status bar, whether the app shows the bar or not. The phone
cuts and scales it in [the uiautomator server](#the-uiautomator-server), with classes
of this repository beside upstream's, because the owner has no library for images. The
shot is Android's own screenshot, and Android says with it whether a window on the screen
forbids screenshots. Then the answer is `capture_blocked`, and the owner tries no other
way. The method that says so is not part of Android's public interface. It was checked on
Android 14 only, and on a version that lacks it the op is an error.

The owner keeps the picture in
[the content of the audit](audit.md#the-content-of-an-op), as the adapter got it.
For a later tap it keeps the ID, the
version, the window in front, and the cut and the size of the picture, for the newest
capture of each adapter. A client gets a name in place of the ID, and the owner keeps the
same for each picture among [the screens of the
client](owner.md#the-screens-of-a-client).

### A tap at a point of a picture

`at` names the capture and a pixel of its picture. The owner converts the pixel to the
phone's pixels with the cut and the scale, and refuses one outside the picture. The tap
carries `seen`, as each write outside a lease does. In the write turn, right before the
touch, the owner asks for the window in front once more. It answers `stale` and touches
nothing when one of these holds:

- the count of writes moved since the capture
- the adapter took a newer picture, or the owner started again. For a client, a newer
  picture changes nothing, and a name from before the start is `unknown_screen`
- the app in front, the size, the rotation, or a window differs

When the host no longer names the app, the answer is `capture_not_allowed`. A tap moves
the count, so the next one needs a new capture.

The owner does not notice a change inside the same window, such as a popup that the app
draws itself. It takes no second shot to look for one, because a map that moves differs
in every shot, and then no point of it could be tapped. The tool text of `click_at` tells
the agent to take a new picture when the screen may have changed.

These limits remain:

- **A wrong point.** The owner cannot tell whether the point is the one that the agent's
  task needs, or whether the content of the window moved under it.
- **What lies over the app.** A notification that slides over the app, a second app in a
  split screen, and a picture in picture are in the picture, although the host named
  only the app in front.
- **Where the picture goes.** The agent's program sends it to the provider of the model.

## The screen of a macro

An adapter with [`grants`](adapters.md#adapter-options) drives the screen in macros, and
each lease that it opens belongs to one. `lease.open` names the macro in
`grant`, and the lease keeps that grant until it ends. The owner refuses a
lease without `grant` to such an adapter, and a `grant` to the CLI and to an
adapter with the whole screen or with a list of apps. An adapter with grants runs
no phone op outside a lease and sends no `seen`.

| Op | What the grant allows |
| --- | --- |
| `app.start` | `package` with the grant's app, and no `url`, because a link can open any app |
| `input.tap` | A selector whose innermost step has a `res_id` in `tap`. No point and no long press |
| `input.text` | A selector whose innermost step has a `res_id` in `text` |
| `input.key` | `home`, and `back` while the app is in front. No `enter`, because an app can send on it |
| `input.swipe`, `screen.scroll` | By selector only, while the app is in front |
| `screen.read`, `screen.wait` | The nodes of the app, whichever app is in front. A wait until `idle` hears every window and names none |
| `screen.info`, `screen.toast` | While the app is in front |
| `files.put`, `files.fetched` | Always, also outside a lease |
| `share.send` | `package` with the grant's app, when the adapter also holds the claim of that app. See [Who may share](share.md#who-may-share) |
| `lease.close` | Always, unless a reload took the adapter's last grant. See below |
| `screen.done` | Always, and it does nothing, because an adapter with grants has no [hold](#the-hold-of-an-agent) |

Each write may carry `then` and `rest`, and the `screen` that it returns holds
the nodes of the app only.

The owner checks a macro in two places, and only the second one asks the
phone.

**The gate** decides from the request alone. `GRANTED` in
[`access.py`](../../src/puppetroid/adapter/access.py) lists the arguments of each
op that a grant allows, with a rule for each. An op that it does not list, an
argument that it does not list, and a value that breaks its rule are refused
with `adapter '<name>' has no grant for <op>`, and nothing reaches the phone.
An op or an argument that is new in the contract is therefore refused until
somebody writes its rule. A unit test fails until a new op has an entry in
`GRANTED` and the test's own tables name a new argument.

The gate parses a selector with the parser of the phone ops and compares the
`res_id` of its innermost step, the one that names the node. The IDs of the
steps in `within` name nodes around it and grant nothing. The comparison is
equality of the whole `<app>:id/<name>`, so a pattern, a short ID, and an ID
of another package match nothing. A step that names another `package` is
refused.

**`Confined`** in [`phone.py`](../../src/puppetroid/phone.py) carries every call
of such a lease to the uiautomator server, and checks what only the live
screen shows:

- It adds the app's package to each step of each selector that it sends. A
  node of another app that has the same ID is no match, and a wait cannot ask
  whether another app shows a text.
- It drops the nodes of other packages from each dump. The candidates of
  `ambiguous`, the node of `disabled`, and the `screen` after a write come
  from the same dump, so they show the app's nodes only. `parent` counts in
  the list that is left.
- For an op that needs the app in front, it asks the server for the package
  of the window in front before each call of the op, so the last such question
  comes right before the touch or the key. `screen.info` checks the package in
  its own answer. When another app is there, the op ends with
  `outside_grant`.
- It replaces the text of a server error, and a failed write has no `detail`,
  because the owner cannot tell whether such a text names another app.

The owner still taps the [known popups](#known-popups) of the device before a
write of a macro. The operator declared them. The adapter does not learn of
the popup, because only a `stale` names one, and a macro sends no `seen`.

These gaps remain between the check and the phone:

- The question for the window in front and the act after it are two calls. An
  app that comes to the front between them gets the key or the swipe. On the
  emulator of the `lease` check the question took 9 ms.
- `scrollTo` runs on the phone for up to 60 swipes after one question. Before
  each swipe it looks for the container again, with the app's package, in the
  window in front.
- A tap goes to a point. A keyboard, a floating window, or another view of
  the app that covers the node takes the touch.
- The server keeps the text of the last toast and not its app. A toast that
  another app showed during the lease is read like one of the grant's app.

A grant does not stop these at all:

- **The wrong row.** Two rows of a chat list have the same `res_id`, and the
  owner cannot tell whether a tap picks the right chat. The adapter checks that
  before it sends.
- **A button that shares its `res_id` with another.** Before an ID enters the
  adapter's file, a person looks at where the app uses it.
- **What a swipe does.** A swipe may start on any node of the app, and an app
  can answer, archive or confirm on a swipe.
- **A line break in a text.** An app may send when its field gets one, as it
  does on `enter`.
- **What the app shows.** Within its app, the adapter reads every screen that
  it can reach.

The gate compares the grant that the lease holds with the one in the config at
each request. After a reload that changed or removed the grant, each op of the
open lease is refused except `lease.close`, and the adapter opens a new one.
When the reload took the adapter's last grant and gave it no `screen`, the
owner refuses `lease.close` too, and the lease ends when its connection closes
or at its timeout. When it gave the adapter `screen`, the open lease goes on,
limited to the app of its old grant.

## The apps of an adapter

An adapter or [a client](owner.md#the-client-socket) with a list of `apps` in the owner's
config reads and drives those apps and no other. The NixOS module writes such a list for
clients only, from `puppetroid.clients.<name>.apps`. What follows says adapter and holds for
a client too, which names its screen in place of `seen` and opens no lease. It may run each phone op outside a lease with `seen`, as an
adapter with the whole screen does, and it may open a lease, which names no
grant. The status bar's shade, the settings, the launcher, a permission dialog and
the dialog in which Android asks for an app to open a link are apps too. The
adapter may use them only when the list names their package.

| Op | What the list allows |
| --- | --- |
| `app.start` | A listed `package`, whatever is in front. A `url` only beside such a `package` |
| `input.key` | `home` always. `back` and `enter` while a listed app is in front |
| `input.tap`, `input.text`, `input.swipe`, `screen.scroll` | By selector only, while a listed app is in front. A tap also at a point of a picture |
| `screen.capture` | While an app is in front that the host names in [a list of its own](#a-picture-of-the-screen) |
| `screen.read`, `screen.wait`, `screen.info` | While a listed app is in front. A read shows the nodes of listed apps |
| `screen.toast` | Never. See below |
| `lease.open`, `lease.close`, `screen.done`, `files.put`, `files.fetched` | Always |
| `share.send` | A listed `package`, when the adapter also holds the claim of that app. See [Who may share](share.md#who-may-share) |

The two places that hold a macro to its grant hold such an adapter to its list,
see [The screen of a macro](#the-screen-of-a-macro).

**The gate** has a second table, `LISTED`, with a rule for each argument of each
op. What it does not list is refused with
`adapter '<name>' may use only <the listed packages>, and this <op> asks for more`.
A selector may name a `package` when it is listed.

**`Confined`** asks for the package of the window in front before each call of
the op, so the last such question comes right before the touch or the key. A
read asks nothing: the dump shows by its first node which app was in front when
the owner read it. A selector step without a `package` gets the app in front, on
the server and in the owner's own search. Nodes of another listed app inside the
window in front are in a read, and a selector reaches one when it names that
`package`.

While an app is in front that the list lacks, the op ends with `outside_grant` and
the current `version`, and with nothing else. The adapter sends that `version` as
`seen` to press `home` or to start a listed app. A write that led to such an app
is `done`: the phone took it. With `then` `read` its result has `unread`
`outside_grant` and `version` in place of `screen`. Neither says which app it is.

The owner reads the list again at each question, so a reload that changes it counts
at the next request, in an open lease and with a warm server too. An op that
waited for the turn meanwhile goes by the new list. An op that the owner
took before the reload replaced `"all"` by a list still runs with the whole screen.

The owner taps the [known popups](#known-popups) of the device before a write of
such an adapter as before any other. The adapter learns the rule's name only when
the popup's app is listed. Otherwise the `stale` holds the `version` alone.
A server error on the way to a popup tells no adapter more than that it failed.

A toast has no app. It is no part of the window in front, any app can show one over a
listed app, and the server keeps the text of the last toast and not its app. The
owner cannot tell whose text it is, so it refuses `screen.toast` to an adapter with
a list. No MCP tool reads a toast.

The list does not stop these:

- **An app that a listed app opens.** It comes to the front, although the adapter
  can neither read nor touch it. A tap on a link or on a button to share can bring
  any app there, and the app may act on what it was given.
- **What a listed app does.** The adapter reaches every screen of it. A browser
  on the list reaches every web page, also the web page of an app that the list lacks.
- **A listed app that shows what another app sent it**, such as a widget, a
  preview of a file, or a web view. Its nodes carry the package of the listed app
  when that app draws them.
- **The moment between the question and the act.** They are two calls. An app that
  comes to the front between them gets the touch or the key. On the emulator
  of the `lease` check the question took 9 ms. `scrollTo` runs for up to 60
  swipes after one question. It looks for the container before each swipe, with
  the package that the question found.
- **What covers a node.** A tap goes to a point. A keyboard or a floating window
  of another app over that point takes the touch.
- **Time.** An answer tells when an app that is not listed is in front, and a wait
  until `idle` hears the changes of every window.

`spec/screen_apps.qnt` models an op that looks for a node, touches it and reads the
screen, while the app in front changes at any moment and a reload changes the list.
What the op touches and shows belongs to the app that was in front, and on the list,
at the owner's last question. TLC checks it in 4284 distinct states with three apps.
`spec/screen_apps_test.qnt` shows the traces that break it when the owner:

- decides from the request alone,
- asks once at the start of the op,
- reads after a write without a question, or
- keeps the list of the time of the request.

The model takes the question and the act as one step. A last trace shows what the
moment between them leaves open: the touch lands in an app that came in it, and the
read after it still shows nothing.

## The uiautomator server

The package `uiautomator` is an APK that holds the device-side server of
[uiautomator2](https://github.com/openatx/uiautomator2). It reads the elements
on the screen, and taps and types, Korean included, over JSON-RPC.

Upstream's entry point listens on TCP port 9008 of every network interface
and asks for no credentials, and one of its methods runs shell commands. An
app with the `INTERNET` permission, or a machine that reaches the phone over
the network, could act as the shell user.
The package builds upstream's source unchanged and adds its own entry point,
`puppetroid.uiautomator.Main`, which opens no port:

- It takes one argument, the name of an abstract unix socket, and listens
  there. `adb forward localfilesystem:<path> localabstract:<name>` reaches it
  through a unix socket on the host. A forward from a TCP port would let in
  every user of the host, because the server sees adbd as the peer.
- It serves only peers whose uid is root or shell. adbd runs as shell.
- It exits with 1 when the name is taken. Any app can bind an abstract name,
  so the caller passes a new random name on each start, and it sends nothing
  before the server prints `listening`. Since Android 10, an app cannot list
  the names in use.
- It serves two methods beside upstream's, `front` and `capture`, for
  [a picture of the screen](#a-picture-of-the-screen).
- It drops an accessibility event that upstream's code fails on. Upstream's
  listener for toasts throws on a notification event without a class name. Any
  app can send such an event, and it ended upstream's server.
- It answers one request on each connection and closes it. NanoHTTPD runs a
  request again and again when its headers are longer than 8192 bytes. Only
  `/stop` gets no answer, because the server closes every connection first.

The APK is not installed. The shell user runs it from a file:

```
CLASSPATH=/data/local/tmp/puppetroid-uiautomator.apk exec app_process / puppetroid.uiautomator.Main <name>
```

The first phone op of a lease starts the server, and the end of the lease
always stops it. A reconcile run that [pairs an audio
link](audio-link.md#pairing) starts one and stops it. A
[phone op outside a lease](#a-phone-op-outside-a-lease) starts it unless one
runs. A server whose last call was answered then stays, warm, until [the
hold](#the-hold-of-an-agent) has ended and `serverIdle` seconds have passed
since the op. `serverIdle` is 0 by default, so the end of the hold stops the
server. With `holdIdle` at 0 too, the server stops after each op, except that
ops of one adapter that overlap share a hold and its server.

With `serverIdle` above 0 the owner starts a timer of that many seconds after
the op. Any party that takes the turn cancels the timer. The next op outside a
lease uses the warm server and starts the timer again when it ends. A lease
does not use it: its first op stops it and starts a new one, and when the lease runs no
op, its end stops it, so no toast or state from before the lease reaches the
lease. A reconcile run, `device.shell` and the return to `idleScreen` stop it
first, as they stop any server that may run. A server whose last call got no
answer, or half of one, may still run that call, so the owner stops it before
it gives the turn back, also during a hold. To stop a warm server, the owner
takes the turn and writes a `server` record. Whoever waited for the end of the
hold gets the turn after that. An owner that stops waits for the op that runs and
then stops the server too, also the one of a lease. An op that still runs after
10 seconds keeps its server until the first run of the next owner. Once the owner
began to stop a server, it waits until the phone answered or an adb command
reached its time limit.

A start goes this way:

1. The owner pushes the APK and runs the command above through `adb shell` with
   a new random name. It sends nothing before the server prints `listening`,
   for at most 60 seconds.
2. It forwards a unix socket in a new private directory to that name.
3. Each call is one HTTP request on its own connection. A call has 60 seconds
   for everything, however slowly the answer arrives, and `scrollTo` has 120. An answer that holds a
   JSON-RPC error ends the call, and the server stays. No answer, or half of
   one, means that the call may still run on the phone. A call that cannot
   connect to the forwarded socket was not sent.

[The write turn](write-turn.md#the-write-turn) describes the stop.

The server takes the one place that Android has for a test client, and that
has three effects. They were checked on one Android 14 phone:

- A second client of the same kind cannot attach. `uiautomator dump` from the
  shell is killed while the server runs.
- Android unbinds every accessibility service on the phone while the server is
  attached, and binds them again when it stops. So while an agent works, they
  stay unbound for the whole hold and not for each op. With `serverIdle` at 0
  that lasts at most `holdTimeout` seconds at a stretch, and longer in two
  cases. An op that runs when this time is over goes on to its end. A lease
  that ends the hold stops the server only at its own first op, or at its end
  when it runs none. After the stop, the next op unbinds the services again.
  With `serverIdle` above 0 there is no longest time, because each op that
  finds the server warm keeps it.
- Notification listeners stay bound, so the companion keeps receiving
  notifications during a lease.

[The trust boundary](boundary.md) says why screen control uses this server and
not an accessibility service in an app.

Gradle builds the APK in the Nix sandbox from the dependencies that
`nix/packages/uiautomator/deps.json` pins. To move to another upstream
release, run this command, which rewrites the version, the source hash, and
that file:

```
nix run nixpkgs#nix-update -- --flake uiautomator --version <version>
```

Nothing updates it automatically. Update it for a security fix, for a new
Android version, or for a bug in a method that puppetroid calls.

## Decisions

- **Scripts and agents never send shell commands.** What they need and the ops
  lack becomes an op. `puppetroid shell` is the operator's tool for looking at
  the phone and for repairs.
- **The network gets the ops as they are.** [The gateway](gateway.md) passes them on over HTTP,
  and MCP is another form of the same ops. The chat API exists for chats.
- **One function, one op.** No op runs several steps. A batch would be one record
  for many actions, and the permission of its weakest step would cover all.
- **Two names for one thing.** Ops are `group.verb` on the wire (`app.start`,
  `input.tap`). The client functions have the names of
  [uiautomator2](https://github.com/openatx/uiautomator2)'s client
  (`d.app_start`, `d(text=...).click()`) and translate. uiautomator2's client
  itself is not used, because it reaches the phone outside the owner.
- **The owner knows no agent and no session.** It keeps what belongs to the
  device: the turn, the hold of an adapter, the `version`, and how long the
  server runs. It also keeps [the screens of a
  client](owner.md#the-screens-of-a-client), because a client may come over a new
  connection with each request. It does not tell two conversations of one client apart.
- **The MCP tools take a point only of a picture.** A popup that closes on its own does
  not move the `version`, so a tap at its old point lands on what lies under it. That
  happened on a real phone and opened a web page. So a point counts the pixels of one
  picture, and the owner taps it only while
  [the windows are those of that picture](#a-tap-at-a-point-of-a-picture). For anything
  that a node names, the tools ask for the node.
- **A number names a node by its identity.** An earlier version of this
  plan had node IDs in `screen.read`, valid for one `version`. The `element` of a client,
  which MCP shows as a ref, holds across the screens that show its node.

## What real apps do

These were seen on one real phone in a shopping app, a map app and its web
views. They hold for scripts and for agents.

- A web view and a list of search results draw for seconds after the screen that
  holds them. A read right after a tap misses them. Call `d.wait_idle` first.
- A web view lists only what is on the screen. Scroll to a node below the fold.
- A web view does not say what is selected. No node had `selected` or `checked`
  after a choice, so read the next step that the choice opens.
- A Jetpack Compose screen may leave out `clickable`. A button with neither a
  name nor that flag has no line in the answer of the MCP tool `nodes`.
- A name can end in U+FFFD where the app drew an image. The app writes it.
- A dialog can come seconds after the app started.
- A flow can end at a login. A password must not go through `input.text`.
- A link is not always what the request names. Read what it opened before you
  act.
