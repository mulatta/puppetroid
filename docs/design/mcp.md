# The MCP adapter

`puppetroid adapter-mcp` lets an agent read and drive the screen of one device over MCP.
It is an adapter like any other: it runs as its own user, says `hello` with its name,
and its host says in `screenMcp.apps` which apps it may use, or `"all"`, see [The apps
of an agent](#the-apps-of-an-agent). It opens no lease. Each tool call is one op, run
[outside a lease](screen.md#a-phone-op-outside-a-lease), and one audit record of
`adapter:<name>` whose `ref` is `<client>:<JSON-RPC id>`. Between two calls the owner
[keeps the screen for the adapter](#the-screen-between-two-calls).

The tools carry the names of the functions of [`puppetroid run`](cli.md#run), and
the selectors their keys: `text`, `description`, `resourceId`,
`className`, `packageName`, `instance`, and `within` for a selector of a
node around it.

| Tool | Op |
| --- | --- |
| `nodes` | `screen.read` with `all`, shown as lines, see below. `within` reads under a node |
| `click`, `long_click` | `input.tap`, by `ref` or by selector |
| `set_text` | `input.text`, by `ref` or by selector. `text` is what goes in, so a selector names the field by its other keys |
| `wait` | `screen.wait`, present or with `exists` false absent, for `timeout` seconds, 10 by default |
| `wait_idle` | `screen.wait` until `idle`, for `timeout` seconds, 10 by default. The answer is `at rest` or `still changing` |
| `scroll` | `screen.scroll`. `container` is the selector of the list, `direction` is `vertical` or `horizontal`, and the other keys name the target. The answer is `in view` or `not in view` |
| `swipe` | `input.swipe` with `direction`, by `ref` or by selector. The owner picks the points inside the node |
| `press` | `input.key` |
| `capture` | `screen.capture`, without arguments. The answer is `Screen <name> as a picture of <width>x<height> pixels, without the status bar.` and the picture as an image |
| `click_at` | `input.tap` with `at`, by `x` and `y` in the pixels of the picture that `screen` names |
| `info` | `screen.info`, shown as `<width>x<height>, rotation <n>, <package> in front`. It shows no screen |
| `app_start` | `app.start`, with `package_name` as `package` and `url` |
| `done` | `screen.done`, without arguments. The answer is `Others may use the phone now.` |

[The reference of the screen tools](../reference/mcp.md) lists each tool with its
input schema and the text that a call that worked answers. It does not list
the texts of a call that failed, which this page describes.

No answer shows a bound, and only `click_at` takes a point. A popup that
closes on its own does not move the version, and a tap at its old point
lands on what lies under it. A selector that no longer matches fails with
`no_match` and touches nothing. A point of a picture has no such name, so the owner
[checks the windows of the phone](screen.md#a-tap-at-a-point-of-a-picture) right before
the touch.
No tool reaches `device.shell`, and the owner refuses that op to every
adapter. No tool reads a toast, see [Phone ops](screen.md#phone-ops).

Each write tool, `click`, `long_click`, `set_text`, `scroll`, `swipe`, `press`
and `app_start`, sends `then` `read`, and its answer is `done`, or `in view` or
`not in view` for `scroll`, then the screen after it. When that screen is of an
app that the agent may not use, see [below](#the-apps-of-an-agent). The whole screen is
`Screen <name> after it, at rest:` or `Screen <name> after it, still
changing:` and the lines of `nodes`. A write that failed shows its reason and then the
whole screen. The tools have no way to turn the read off. An agent reads
after each write anyway, and the read inside the write saves it a tool
call and a model turn. Its price is the quiet second
at the end of each write, on a screen at rest too. When each call started the
server on the phone, a `click` that shows the screen after it took 2.3 s at the
median in the `mcp` check. The three calls `click`, `wait_idle` and `nodes` took 3.5
to 3.7 s, and `click` and `nodes` without the wait 1.8 to 1.9 s. With a server that
stayed from an earlier call, as it does in [a hold](screen.md#the-hold-of-an-agent),
a `click` took 1.4 s.

Every answer that shows a screen names it with five letters: `nodes` opens
with `Screen gvkqt:`, and a write answers `done. Screen mzhwp after it, at
rest:`. Each write tool requires the argument `screen`, the name of the
screen that the agent acts on. The adapter keeps, for each client, the last
64 screens it showed by their names: the owner's `version`, the `package`,
and the lines when the agent saw them all. A write sends the version of the
screen it names as [`seen`](screen.md#a-phone-op-outside-a-lease), and the owner
decides whether it still holds. An agent works so:

```text
nodes {}
  Screen gvkqt:
  text "장바구니"
  button "주문" [1]
click {"screen": "gvkqt", "ref": 1}
  done. Screen mzhwp after it, at rest:
  text "주문이 끝났습니다"
  button "확인" [2]
click {"screen": "mzhwp", "ref": 2}
```

The name goes through the agent because only the agent knows which answers
reached its conversation. The adapter kept the version of each client's last
read before, and passed it by itself. It moved that version when the owner
answered, not when the agent had the answer. An agent that gave up on a slow
tap and sent it again tapped twice, the second time on a screen it had never
seen, and a second conversation on the same token could write without a read.
MCP 2026-07-28 asks for the same: state that spans requests is named by an
identifier that the client passes on each request, and a server is ready for
requests of several conversations.

- A tap whose answer was lost leaves the agent with the old name. The same
  tap with that name is `stale` once the first one ran, so it is safe to
  repeat: two writes never run on one screen. The retry waits for the turn
  while the first one still runs.
- Conversations that share a client share its table, and none learns a name
  of another. A write of one makes the screens of the others `stale`.
- A name that is missing, mistyped, dropped from the table, of another
  client or from before a restart of the adapter fails in the adapter with a
  text that says to read with `nodes`. No op runs. The letters are random,
  from 19 consonants, about 2.5 million names. A counter would give an old
  name to a new screen after a restart, and an agent could guess the name in
  an answer it did not get.
- `wait`, `wait_idle` and `info` show no screen, so they give no name. The
  name the agent has stays good after them, because they write nothing.
- A `stale` answer without a `popup`, a write of `unknown` outcome and a write
  whose screen was not read give no name, and their text says to call `nodes`.
  A write that failed shows the screen and its new name.

A write that succeeded shows only the lines that changed since the screen it
names, as Playwright's MCP server and agent-browser do for a page. The
adapter compares the lines of the two screens by their text. The text of a
line holds its ref, and a node keeps its ref from read to read, so a line
that did not change reads the same. The answer is one of these:

- `Screen mzhwp after it, at rest, shows the same lines as screen gvkqt.`
  when no line changed.
- `Screen mzhwp after it, at rest, as changes since screen gvkqt (- gone,
  + new; 14 other lines unchanged):` and a line `- ` or `+ ` for
  each line gone or new, in the order of the screens, when that answer takes
  at most half the characters of the whole screen's answer.
- The whole screen in every other case.

The whole screen also comes back when the agent did not see all lines of the
screen it names: after `nodes` `within` a node, which showed only a part, and
after a screen that the budget cut, whose middle lines the agent never saw.
It comes back after a write that failed. Because the named screen fits the
budget and the changes take at most half of the answer, the changes are
shorter than the lines the two screens share, and they always fit the
budget too. It comes back when the app in
front changed, by the `package` of the read. The package costs nothing,
because the dump names it, where `screen.info` would be another op and
could see another window than the read. A write with `full` `true` shows the
whole screen too. On the shop screen of the unit tests, a tap on its switch
answers 148 characters in place of 380, and a tap that opens the notes screen
changes 23 lines and answers the whole screen, 149 characters.

A screen too large for the answer is not read, and the text says to read a
part with `nodes` `within`. A `stale` without `popup` fails with a text that
says that another write ran, maybe the agent's own whose answer it did not
get. A `stale` with `popup` says instead that the owner closed that known
popup and the write did not run, and shows the screen after the popup closed
under a new name. A failed op is a tool result with `isError`, so the model
reads it. The version stays inside the adapter.

`nodes` shows the screen the way browser agents show a page: Playwright's
AI snapshot, agent-browser and browser-use. Each line is a role, a name in
quotes, a ref in brackets, and the states that are not the default. Part of
the shop screen of the unit tests:

```text
text "가게"
button "장바구니" [1]
text "3"
button [2] hint=menu
textbox [4] hint=query
button "사과 한 상자 12,000원" [5]
button "찜" [6]
switch "알림" [8] checked
button "홈" [9] selected
button "결제" [11] disabled
image "오늘의 할인"
```

The adapter builds the lines from the nodes of `screen.read`, in document
order, and from their `parent`:

- A node of zero size has no line.
- A node acts when it is clickable, long-clickable or checkable, or its
  class ends in `EditText`. Such a node has a ref and a line with the role
  `textbox` for an `EditText`, `switch` for a class with `Switch` in its
  name, `checkbox` for another checkable node, and `button` for the rest.
- A node's own name is its text and its description, joined by a space when
  both are set and differ. A node that acts and has no name of its own is
  named by the names of the nodes inside it, up to the next node inside it
  that acts, and those nodes have no line of their own.
- A name inside a node that acts and has a name of its own keeps its line,
  as the `3` on the cart above does, unless the outer name holds it.
- Any other node with a name has a line with the role `image` for a class
  that ends in `ImageView` and `text` for the rest. A node with neither a
  name nor a way to act has no line.
- `hint=` gives the resource ID without its package, and only on a node
  that acts and has no name.
- A name longer than 80 characters is cut to 79 and `…`.
- The states are `checked`, `selected` and `disabled`.

A screen whose lines take more than 3000 characters keeps the lines of its first
2400 characters and of its last 600, as browser-use cuts a page at 3000
characters, and between them a line that says how many lines it left out and to
read them with `nodes` `within` a node that holds them. A read within a node has
the same budget. Three screens of a real phone were rendered: a map app's
booking page, a saved list in it, and a shopping app's home. The largest took
963 characters in 50 lines, so a screen of a native app fits with room; a long
web page or a dense list is cut.

While a dialog is up, a read shows the dialog alone, as agent-browser shows
only the topmost modal. This takes no call of its own. The server's
`dumpWindowHierarchy` with `rootInActive` dumps only the root of the active
window, the window that holds the input focus, and a dialog takes the focus
from the screen behind it. In the `mcp` check, the test app's notice dialog
read as two lines, `text "새 소식이 있습니다"` and `button "닫기"`, with no
line of the screen behind it, and a tap on `닫기` showed that screen again.
`dumpsys window` names the same focused window and took 155 to 177 ms on the
real phone, so the owner does not run it. A sheet or a menu that opens a
window of its own takes the focus the same way. One drawn inside the app's
window shows with the screen around it, and a popup that takes no focus, such
as a tooltip, does not show at all.

`click`, `long_click`, `set_text` and `swipe` take `ref` in place of a
selector, and a ref with any key of a selector fails. The adapter keeps a
table of node identities and refs for each client. A node's identity is a
selector with the screen's `package` and whichever of the node's `text`,
`desc`, `res_id` and `class` are set. It includes a `within` for each node
above it that has a text, a description or a resource ID, the nearest first.
Two apps can show the same Android dialog without a write through the owner
between them. A ref to the close button in one app matches only that app.
A screen without a package shows no refs.

A read gives each node that acts the ref of its identity, or the next number
when the table lacks it, so a node keeps its ref while later reads show the
same identity, and a number never goes to another identity. Numbers start at
1 for each client and only grow. A write by ref sends the identity as its
selector. The owner finds the node as it finds any selector and acts only on
one match, so a ref whose node left the screen fails with `no_match` and taps
nothing, and one whose identity now names two nodes fails with `ambiguous`.
A ref is a name for an identity and not for a place on one screen, so it is
kept per client and holds across the screens. The screen that a write names
decides whether the write runs, and the ref only which node it reaches: with
an old screen the write is `stale` and taps nothing, and with the newest one
the ref still names the identity that its line showed.

A node that acts and whose identity names more than one node of the screen
read takes its ref from a text inside it. This is the clickable row of a list
that the screen names by the texts inside it: its identity is no more than
its class and the named nodes above it, which every row of the list shares.
Its ref is the identity of the first node inside it, in document order, that
has a text or a description, whose identity names it alone on the screen,
and whose tap only the row receives: the node is not clickable,
long-clickable or checkable and is no `EditText`, no such node lies between
it and the row, it has a size, and its centre lies within the row. A write by
that ref sends the text's identity; the owner taps the centre of the text,
and Android hands a touch that the text does not take to the row, the
nearest node above it that takes touches. The line still names the row,
`button "1개 우유" [1]`, so the agent sees the row it taps. An `EditText` and
a disabled node take no ref from a text inside them: `set_text` would write
into the text, and the owner, which refuses a disabled node, would see only
the enabled text. A row with no such text gets no ref, and its line shows no
number, so the agent names it by a selector. When the text has left the
screen at the write, the owner answers `no_match`, and when another node now
has the same identity, `ambiguous`, so a row's ref taps nothing then, like
any other ref.

The adapter never sends `index` for a ref. It would count on the
screen the agent read, while the owner counts on the screen at the write; a
node that an app adds between them moves no version, shifts the count onto
another node, and leaves no second match for the owner to refuse. For the
same reason a read within a selector that has `instance` gives no refs. On
those three real screens, 62 of the 71 nodes that act have a ref: 29 by
their own identity and 33 by a text inside them. Of the other 9, 4 are a
second node of the same text and 5 are a row with no text inside it.

Within one screen, the owner and the server count `instance` in the same
order. The dump and the server's search both walk the visible nodes under
the root of the active window, depth first, and since u2-0.5.5 the server's
`instance` picks exactly the nth match, also of a `within`. The mcp VM check
taps the `instance` that an `ambiguous` answer lists and checks which node it
reached. The two differ only where the dump rewrites a text: a node with a
range shows its current value as its text, and a character that XML forbids
becomes a dot, so a selector by such a text matches in the dump but not on
the server.

A read within a node puts its `within` under each identity, so the identity
names the node on the whole screen too. The adapter does not see the nodes
above such a read, so the same node may have another ref in a read of the
whole screen.

The table holds 4096 identities. Each read moves the identities it shows to
the end, and the oldest leave first. A ref that the table lacks, one never
shown or one that left it, fails with a text that says to read again, and its
number is not given again. A node whose line the budget leaves out still
has its ref in the table, and the next read within a node shows it.

A selector that names several nodes fails with `ambiguous`, and the text
lists each match as such a line without a ref, led by the `instance` that
names it. The screen after the write follows, as after every write tool:

```text
input.tap failed: ambiguous: the selector names 2 nodes. Add instance, or within a node that holds only one.
instance=0: button "지우기"
instance=1: button "지우기"
Screen mzhwp after it, at rest:
text "장보기"
```

A simpler form, with a line for each node's class and fields, took 84 to 86
percent fewer tokens than `screen.read` on three screens of the emulator. The
lines above take 31 and 44 percent of its characters on the two screens of the
unit tests, and 21, 25 and 11 percent on the three real screens, 17 percent
together, with 0 of 99 visible names lost. The role and the ref of each node that
acts now weigh as much as the names.

The transport is MCP's Streamable HTTP, with one JSON answer per POST to
`/mcp` and no event stream and no session. It speaks 2026-07-28, where each
request stands alone, and the versions of the `initialize` handshake,
2024-11-05 to 2025-11-25. A request whose `_meta` names its protocol
version, or whose `MCP-Protocol-Version` header names no version of the
handshake, is of 2026-07-28. Its headers `MCP-Protocol-Version`,
`Mcp-Method` and, for `tools/call`, `Mcp-Name` must repeat its body, or it
is refused with 400 and runs nothing. `server/discover` gives such a client
the versions, the capabilities and the instructions that `initialize`
gives the others, and an `Mcp-Session-Id` header is ignored. The refs and
the screens of a client are kept under its token and not under a session, so
both kinds of client keep them across requests. Each client sends
a bearer token, and the adapter keeps only its SHA-256, as the chat API does.
A request with an `Origin` header is refused, so a web page cannot reach the
endpoint. It runs on Python's standard library.

The protocol is `puppetroid.adapter.mcp`, apart from the screen's tools, so
any adapter can serve MCP. A tool there is a name, a description, the schema of
its arguments, and a function that returns the result of a call. `answer`
takes the client, the headers and the body of one request, the instructions
and the tools, and returns the status and the JSON to send. It knows no HTTP
server, so an adapter with a server of its own calls it from a route, and it
may pass each client other tools. `Server` is the HTTP server for an adapter
that has none. The screen's tools are in the puppetroid package and use
`Server`.

These were not chosen:

- The official MCP Python SDK, `mcp` 2.3.0 in nixpkgs. It would bring
  starlette, uvicorn, pydantic, httpx2, pyjwt, cryptography and
  opentelemetry to a package that has no dependency, and its auth is shaped
  for OAuth, so the clients' token hashes would still be code of our own.
  The VM check `mcp` uses its client, which shows that the two agree.
- stdio over SSH, a process per session that the agent's host starts. It
  needs an SSH login for each agent, starts an owner connection per session,
  and has no service that the module declares, unlike the chat adapters.

## A picture for what no node names

`capture` is the one tool whose answer holds an image, and it runs only when the agent
calls it. Its text asks the agent to use `click` for anything that `nodes` names. A ref
finds its node wherever it moved, a picture costs the model more, and the owner does not
notice a change inside the window. So the text of `click_at` asks for a new picture when
the screen may have changed.

The picture is a screen like the others: its name goes into the client's table with the
owner's `version` and the ID of the capture. `click_at` takes that name, and the owner
does the rest, since it holds the window of the picture. So a tap whose answer was lost
taps once, and a name of a screen that is no picture fails in the adapter. After the tap
the answer shows the lines of the screen, not a picture.

A `stale` answer to `click_at` says to take a new picture, where another write says to
read the nodes. When no picture comes, the text says why and what to do: the host does
not name the app, the app forbids it, or the window changed meanwhile.

The host lists the apps in `screenMcp.capture`, which is empty by default, or writes
`"all"` there for every app that the agent may use. An app of the list has to be in
`screenMcp.apps` too, unless that is `"all"`. Both tools are listed to an agent whose
host names no app, since the adapter does not read the host's config, and `capture` then
answers that the host allows none.

## The screen between two calls

The first tool call of an agent begins [a hold](screen.md#the-hold-of-an-agent) of the
screen, a read too. Reconcile and other adapters then wait between two calls, so that a
write does not find another screen than the agent read. The owner keeps the hold, and
the adapter only passes `done` on.

The instructions ask the agent to call `done` when its task ends, and the tool's
description also names the pause for a person's answer. An agent that forgets it blocks
others for `holdIdle` seconds after its last call. The texts name no number, because the
host sets the times and the adapter does not read the host's config. They say that a
file for a chat fails meanwhile, since that is what the agent's delay costs a person.

A hold belongs to the adapter and not to a client or a conversation, because the owner
[knows neither](screen.md#decisions). Two clients of one adapter do not wait for each
other, and `done` of one ends the hold for both. The next call of the other begins a new
one. Each write still names the screen that it acts on, so none runs on a screen that a
conversation has not seen. Clients that have to wait for each other need an adapter
each.

## The apps of an agent

A host sets `screenMcp.apps` to a list of packages or to `"all"`. There is no default,
and evaluation fails without it. An agent with the whole screen can open a messenger
and read or write in a chat that [a chat adapter](chat.md) keeps from every
agent, so the host has to choose that. The list belongs to the adapter and holds for
each of its clients. A host with two lists declares two adapters. Each app of the
list becomes `apps.<package>.state = "installed"` in `requires`, as the app of
[the adapter's file](adapters.md#the-adapters-file) does.

The owner holds the adapter to [its list of apps](screen.md#the-apps-of-an-adapter),
and the adapter checks nothing itself. While an app is in front that the list
lacks, `nodes`, `wait`, `wait_idle` and `info` fail with this text:

```text
Screen gvkqt: an app is in front that you may not use, so nothing of it is shown. Go on from this screen with press and home, or with app_start and an app that you may use.
```

A write that led to such an app worked, so its answer is `done. Screen gvkqt after
it: ` and the same text. A write that the owner refused there says
`outside_grant` first. The name stands for the owner's `version`, which the owner
gives with the refusal. Without a name the agent could press no key and start no
app, because each write takes one, and the launcher is such an app on most hosts. The
text does not name the app.

The refusal of `app_start` for an app that the list lacks, or for a `url` without
`package_name`, names the packages of the list. The instructions tell the agent that a
list may exist, and not what is on it, because the adapter does not read the
host's config.

After such a screen the next answer shows the whole screen, because there are no
lines to compare with.
